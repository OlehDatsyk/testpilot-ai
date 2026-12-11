"""Test environments: variables (secret values encrypted at rest) and target authorisation.

A run may only open a site that the workspace is authorised to test. An environment becomes "verified" by one
of three methods, and verification is bound to the exact host (changing the base URL's host clears it):

  * ``demo``      - the built-in Demo Shop, served inside the sandbox itself;
  * ``allowlist`` - the host is in the server operator's TARGET_ALLOWLIST;
  * ``well_known``- the site serves ``/.well-known/testpilot-verification.txt`` containing the workspace's
                    token, which proves the user controls the site (same idea as ACME http-01).
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

import httpx

from app import netguard
from app.models import Environment, Workspace, utcnow
from app.services import crypto

VAR_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")
WELL_KNOWN_PATH = "/.well-known/testpilot-verification.txt"
MASK = "••••••"

# Tests swap this for an httpx.MockTransport.
verification_transport: httpx.BaseTransport | None = None


def public_variables(env: Environment) -> list[dict[str, Any]]:
    out = []
    for v in env.variables or []:
        secret = bool(v.get("secret"))
        if secret:
            readable = crypto.decrypt(str(v.get("value", ""))) is not None
            out.append(
                {
                    "name": v["name"],
                    "value": "",
                    "secret": True,
                    "is_set": readable,
                    "needs_reentry": not readable,
                }
            )
        else:
            out.append(
                {
                    "name": v["name"],
                    "value": v.get("value", ""),
                    "secret": False,
                    "is_set": True,
                    "needs_reentry": False,
                }
            )
    return out


def merge_variables(env: Environment, incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply an update. A secret sent with an empty value keeps its stored value."""
    existing = {v["name"]: v for v in env.variables or []}
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in incoming:
        name = str(item.get("name", "")).strip()
        if not VAR_NAME.match(name):
            raise ValueError(
                f"Variable name '{name}' is not valid (letters, digits and _; start with a letter)."
            )
        if name in seen:
            raise ValueError(f"Variable '{name}' is defined twice.")
        seen.add(name)
        value = str(item.get("value") or "")
        if len(value) > 1000:
            raise ValueError(f"Variable '{name}' is too long (1000 characters at most).")
        secret = bool(item.get("secret"))
        if secret:
            old = existing.get(name)
            if not value and old and old.get("secret"):
                result.append({"name": name, "value": old["value"], "secret": True})
            else:
                result.append({"name": name, "value": crypto.encrypt(value), "secret": True})
        else:
            result.append({"name": name, "value": value, "secret": False})
    if len(result) > 50:
        raise ValueError("An environment can have at most 50 variables.")
    return result


def runtime_variables(env: Environment) -> tuple[dict[str, str], list[str], list[str]]:
    """(values, secret values for redaction, names of secrets that cannot be decrypted)."""
    values: dict[str, str] = {}
    secrets: list[str] = []
    broken: list[str] = []
    for v in env.variables or []:
        if v.get("secret"):
            plain = crypto.decrypt(str(v.get("value", "")))
            if plain is None:
                broken.append(v["name"])
                continue
            values[v["name"]] = plain
            secrets.append(plain)
        else:
            values[v["name"]] = str(v.get("value", ""))
    return values, secrets, broken


def clear_verification(env: Environment) -> None:
    env.verified_host = None
    env.verified_at = None
    env.verification_method = None


def is_verified(env: Environment) -> bool:
    if env.kind == "demo":
        return True
    if not env.verified_at or not env.verified_host:
        return False
    try:
        return netguard.parse_url(env.base_url).host == env.verified_host
    except netguard.TargetError:
        return False


class VerificationError(Exception):
    pass


def _fetch_token_file(target: netguard.Target) -> str:
    """GET the well-known file from one of the validated addresses only, with a 4 KB cap and no redirects."""
    url = target.origin + WELL_KNOWN_PATH
    try:
        with httpx.Client(
            timeout=httpx.Timeout(8.0), follow_redirects=False, transport=verification_transport,
            headers={"User-Agent": "TestPilot-AI-verification/1.0"},
        ) as client, client.stream("GET", url) as response:  # fmt: skip
            peer = _peer_ip(response)
            if peer is not None and peer not in {str(ipaddress.ip_address(ip)) for ip in target.ips}:
                raise VerificationError("The site's address changed during verification. Try again.")
            if response.status_code != 200:
                raise VerificationError(
                    f"{WELL_KNOWN_PATH} returned HTTP {response.status_code} (expected 200)."
                )
            body = b""
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > 4096:
                    break
            return body[:4096].decode("utf-8", errors="replace")
    except httpx.HTTPError as exc:
        raise VerificationError(f"Could not fetch {url}: {type(exc).__name__}.") from exc


def _peer_ip(response: httpx.Response) -> str | None:
    stream = response.extensions.get("network_stream")
    if stream is None:
        return None
    try:
        addr = stream.get_extra_info("server_addr")
    except Exception:
        return None
    if not addr:
        return None
    try:
        return str(ipaddress.ip_address(str(addr[0])))
    except ValueError:
        return None


def verify(env: Environment, workspace: Workspace, method: str) -> str:
    """Verify the environment's host. Returns a human-readable confirmation or raises VerificationError."""
    if env.kind == "demo":
        env.verified_host, env.verified_at, env.verification_method = "demo", utcnow(), "demo"
        return "The built-in Demo Shop is always authorised."
    try:
        target = netguard.check_url(env.base_url)
    except netguard.TargetError as exc:
        raise VerificationError(str(exc)) from exc
    from app.config import get_settings

    if method == "allowlist":
        if target.host not in get_settings().allowlisted_hosts:
            raise VerificationError(
                f"{target.host} is not in this server's TARGET_ALLOWLIST. Use the verification file instead."
            )
        env.verified_host, env.verified_at, env.verification_method = target.host, utcnow(), "allowlist"
        return f"{target.host} is authorised by the server operator's allowlist."
    if method != "well_known":
        raise VerificationError("Unknown verification method.")
    content = _fetch_token_file(target)
    expected = f"testpilot-verification={workspace.verification_token}"
    if expected not in content:
        raise VerificationError(f"{WELL_KNOWN_PATH} does not contain this workspace's verification line.")
    env.verified_host, env.verified_at, env.verification_method = target.host, utcnow(), "well_known"
    return f"Verified: {target.host} serves this workspace's verification token."
