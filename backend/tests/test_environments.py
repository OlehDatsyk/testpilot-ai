"""Environments: URL validation, target authorisation (verification), secret variables."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import select

from app.db import session_scope
from app.models import Environment
from tests.conftest import Account, HttpRecorder, automation


def _env(account: Account, pid: str, expect: int = 201, **fields: Any) -> dict[str, Any]:
    body = {"name": "Staging", "base_url": "https://shop.example.com", **fields}
    r = account.post(f"/projects/{pid}/environments", json=body)
    assert r.status_code == expect, r.text
    return dict(r.json())


def test_url_validation_on_create(account: Account) -> None:
    pid = account.project()["id"]
    for url in (
        "ftp://shop.example.com",
        "http://admin:pw@shop.example.com",
        "https://shop.example.com:22",
        "not a url",
    ):
        _env(account, pid, expect=422, base_url=url)
    env = _env(account, pid)
    assert env["verified"] is False


def test_blocked_ip_literals_refused_on_save(account: Account) -> None:
    pid = account.project()["id"]
    for url in ("http://169.254.169.254/latest", "http://127.0.0.1:8000", "http://10.0.0.5", "http://[::1]/"):
        r = account.post(f"/projects/{pid}/environments", json={"name": "x", "base_url": url})
        assert r.status_code == 422 and "cannot be tested" in r.json()["detail"], (url, r.text)
    _env(account, pid, expect=422, extra_hosts=["169.254.169.254"])
    env = _env(account, pid)
    r = account.patch(f"/projects/{pid}/environments/{env['id']}", json={"base_url": "http://192.168.1.1"})
    assert r.status_code == 422


def test_run_refused_until_verified(account: Account) -> None:
    pid = account.project()["id"]
    env = _env(account, pid)
    tc = account.case(pid, automation=automation())
    r = account.post(f"/projects/{pid}/runs", json={"environment_id": env["id"], "case_ids": [tc["id"]]})
    assert r.status_code == 409 and "not verified" in r.json()["detail"]


def test_well_known_verification(
    account: Account, fake_dns: dict[str, list[str]], verification_site: HttpRecorder
) -> None:
    fake_dns["shop.example.com"] = ["93.184.216.34"]
    pid = account.project()["id"]
    env = _env(account, pid)
    token = account.get("").json()["verification_token"]
    instructions = account.get(f"/projects/{pid}/environments/{env['id']}/verification").json()
    assert token in str(instructions)
    url = f"/projects/{pid}/environments/{env['id']}/verify"
    verification_site.responses = [(404, "not found")]
    assert account.post(url, json={"method": "well_known"}).status_code == 422
    verification_site.responses = [(200, "testpilot-verification=someone-elses-token")]
    assert account.post(url, json={"method": "well_known"}).status_code == 422
    verification_site.responses = [(200, f"# TestPilot\ntestpilot-verification={token}\n")]
    r = account.post(url, json={"method": "well_known"})
    assert r.status_code == 200, r.text
    assert r.json()["environment"]["verified"] is True
    req = verification_site.requests[-1]
    assert str(req.url) == "https://shop.example.com/.well-known/testpilot-verification.txt"
    # Changing the host removes the authorisation.
    r = account.patch(
        f"/projects/{pid}/environments/{env['id']}", json={"base_url": "https://other.example.com"}
    )
    assert r.json()["verified"] is False
    # Changing only the path keeps it.
    account.patch(f"/projects/{pid}/environments/{env['id']}", json={"base_url": "https://shop.example.com"})
    assert account.post(url, json={"method": "well_known"}).status_code == 200
    r = account.patch(
        f"/projects/{pid}/environments/{env['id']}", json={"base_url": "https://shop.example.com/app"}
    )
    assert r.json()["verified"] is True


def test_redirects_are_not_followed(
    account: Account, fake_dns: dict[str, list[str]], verification_site: HttpRecorder
) -> None:
    fake_dns["shop.example.com"] = ["93.184.216.34"]
    pid = account.project()["id"]
    env = _env(account, pid)
    verification_site.responses = [(302, "")]
    r = account.post(f"/projects/{pid}/environments/{env['id']}/verify", json={"method": "well_known"})
    assert r.status_code == 422 and "302" in r.json()["detail"]
    assert len(verification_site.requests) == 1


def test_private_target_cannot_be_verified(
    account: Account, fake_dns: dict[str, list[str]], verification_site: HttpRecorder
) -> None:
    fake_dns["intranet.example.com"] = ["10.1.2.3"]
    pid = account.project()["id"]
    env = _env(account, pid, base_url="https://intranet.example.com")
    r = account.post(f"/projects/{pid}/environments/{env['id']}/verify", json={"method": "well_known"})
    assert r.status_code == 422
    assert verification_site.requests == []  # never contacted


def test_allowlist_verification(
    account: Account, fake_dns: dict[str, list[str]], settings_env: Callable[..., None]
) -> None:
    fake_dns["qa.internal.example"] = ["93.184.216.40"]
    pid = account.project()["id"]
    env = _env(account, pid, base_url="https://qa.internal.example")
    url = f"/projects/{pid}/environments/{env['id']}/verify"
    assert account.post(url, json={"method": "allowlist"}).status_code == 422
    settings_env(TARGET_ALLOWLIST="qa.internal.example")
    assert account.post(url, json={"method": "allowlist"}).status_code == 200


def test_secret_variables_encrypted_and_masked(account: Account) -> None:
    pid = account.project()["id"]
    env = _env(
        account, pid,
        variables=[{"name": "user", "value": "qa@example.com"}, {"name": "password", "value": "S3cret-Value!", "secret": True}],
    )  # fmt: skip
    shown = {v["name"]: v for v in env["variables"]}
    assert shown["user"]["value"] == "qa@example.com"
    assert shown["password"]["value"] != "S3cret-Value!" and shown["password"]["is_set"] is True
    with session_scope() as db:
        stored = db.scalar(select(Environment).where(Environment.name == "Staging"))
        assert stored is not None
        raw = next(v["value"] for v in stored.variables if v["name"] == "password")
        assert raw.startswith("enc:v1:") and "S3cret" not in raw
    # Saving without a new value keeps the secret.
    r = account.patch(
        f"/projects/{pid}/environments/{env['id']}",
        json={
            "variables": [
                {"name": "user", "value": "qa@example.com"},
                {"name": "password", "value": "", "secret": True},
            ]
        },
    )
    assert next(v for v in r.json()["variables"] if v["name"] == "password")["is_set"] is True
    _env(account, pid, expect=422, name="Bad", variables=[{"name": "bad name!", "value": "x"}])


def test_unknown_browser_rejected(account: Account) -> None:
    pid = account.project()["id"]
    _env(account, pid, expect=422, browser="netscape")
