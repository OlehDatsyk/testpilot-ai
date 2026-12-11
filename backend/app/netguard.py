"""Target URL validation and SSRF protection.

Every URL a test may touch goes through here twice: when an environment is saved/verified (``check_url``) and
inside the browser sandbox, where every request is filtered (see runner/sandbox.py) and, on Chromium, DNS is
pinned to the addresses validated here (``--host-resolver-rules``), which defeats DNS rebinding.

Blocked always: non-HTTP(S) schemes, credentials in URLs, cloud metadata and link-local addresses, multicast,
unspecified and reserved ranges, and database/cache ports. Loopback and private networks are blocked unless
the host is in TARGET_ALLOWLIST, or ALLOW_PRIVATE_TARGETS=true outside production.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app.config import get_settings

ALLOWED_SCHEMES = ("http", "https")
# Database, cache, mail, remote-shell and similar service ports. Browsers refuse some of these as well.
BLOCKED_PORTS = frozenset(
    {
        21, 22, 23, 25, 53, 110, 111, 135, 139, 143, 389, 445, 465, 587, 636, 873, 993, 995, 1433, 1521,
        2049, 2375, 2376, 2379, 2380, 3306, 3389, 4369, 5432, 5672, 5984, 6379, 6443, 7001, 8500,
        9042, 9092, 9200, 9300, 10250, 11211, 15672, 25565, 27017, 27018, 28017,
    }
)  # fmt: skip
_HOST_RE = re.compile(r"^(?=.{1,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))*$")
# Always blocked, even when private targets are allowed.
_ALWAYS_BLOCKED = [
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",
        "169.254.0.0/16",  # link-local, incl. 169.254.169.254 cloud metadata
        "100.100.100.200/32",  # Alibaba metadata
        "192.0.0.0/24",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "255.255.255.255/32",
        "::/128",
        "fe80::/10",
        "fd00:ec2::254/128",  # AWS IPv6 metadata
        "ff00::/8",
    )
]


class TargetError(ValueError):
    """The URL may not be used as a test target. The message is safe to show to the user."""


@dataclass
class Target:
    url: str
    scheme: str
    host: str
    port: int
    ips: list[str] = field(default_factory=list)

    @property
    def origin(self) -> str:
        default = 443 if self.scheme == "https" else 80
        return f"{self.scheme}://{self.host}" + ("" if self.port == default else f":{self.port}")


def _unwrap(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return ip.ipv4_mapped
        if ip.sixtofour:
            return ip.sixtofour
        if ip.teredo:
            return ip.teredo[1]
    return ip


def private_allowed(host: str) -> bool:
    s = get_settings()
    if host in s.allowlisted_hosts:
        return True
    return s.allow_private_targets and not s.is_production


def blocked_reason(ip_text: str, allow_private: bool) -> str | None:
    try:
        ip = _unwrap(ipaddress.ip_address(ip_text.split("%", 1)[0]))
    except ValueError:
        return "not an IP address"
    if any(ip in net for net in _ALWAYS_BLOCKED if net.version == ip.version):
        return "a link-local, metadata, multicast or reserved address"
    if ip.is_global:
        return None
    if allow_private and (ip.is_loopback or ip.is_private):
        return None
    return "a private, loopback or internal address"


def normalise_host(raw: str) -> str:
    host = raw.strip().lower().rstrip(".")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise TargetError("The host name is not valid.") from exc
    if not _HOST_RE.match(host):
        raise TargetError("The host name is not valid.")
    if re.fullmatch(r"[0-9.x]+", host) or re.fullmatch(r"0x[0-9a-f]+", host):
        raise TargetError("Numeric host names must be written as a normal IP address.")
    return host


def parse_url(url: str) -> Target:
    url = (url or "").strip()
    if len(url) > 500:
        raise TargetError("The URL is too long (500 characters at most).")
    if any(c in url for c in "\r\n\t\\ ") or any(ord(c) < 32 for c in url):
        raise TargetError("The URL contains characters that are not allowed.")
    parts = urlsplit(url)
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise TargetError("Only http:// and https:// URLs can be tested.")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise TargetError("Credentials in the URL are not allowed. Use environment variables instead.")
    if not parts.hostname:
        raise TargetError("The URL needs a host name.")
    try:
        port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
    except ValueError as exc:
        raise TargetError("The port is not valid.") from exc
    if port in BLOCKED_PORTS:
        raise TargetError(f"Port {port} belongs to a non-web service and cannot be tested.")
    return Target(url=url, scheme=parts.scheme.lower(), host=normalise_host(parts.hostname), port=port)


def resolve(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError) as exc:
        raise TargetError(f"The host {host} could not be resolved.") from exc
    ips = sorted({str(info[4][0]) for info in infos})
    if not ips:
        raise TargetError(f"The host {host} could not be resolved.")
    return ips


def check_url(url: str, *, resolve_dns: bool = True) -> Target:
    """Validate a URL and its DNS answers. Every resolved address must be allowed (no mixed answers)."""
    target = parse_url(url)
    if not resolve_dns:
        return target
    allow_private = private_allowed(target.host)
    target.ips = resolve(target.host, target.port)
    for ip in target.ips:
        reason = blocked_reason(ip, allow_private)
        if reason:
            raise TargetError(f"{target.host} resolves to {reason}, which cannot be tested from here.")
    return target


def check_host(host: str, port: int = 443) -> list[str]:
    """Validate an extra (sub-resource) host. Returns its validated addresses."""
    host = normalise_host(host)
    allow_private = private_allowed(host)
    ips = resolve(host, port)
    for ip in ips:
        reason = blocked_reason(ip, allow_private)
        if reason:
            raise TargetError(f"{host} resolves to {reason}.")
    return ips
