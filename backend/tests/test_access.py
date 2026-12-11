"""Authentication, workspace isolation and role-based access."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.conftest import STRONG_PASSWORD, Account, add_member, as_member


def test_register_login_refresh_logout(client: TestClient) -> None:
    r = client.post("/api/auth/register", json={"email": "a@example.com", "password": STRONG_PASSWORD})
    assert r.status_code == 201
    assert (
        client.post(
            "/api/auth/register", json={"email": "A@example.com", "password": STRONG_PASSWORD}
        ).status_code
        == 409
    )
    bad = client.post("/api/auth/login", json={"email": "a@example.com", "password": "wrong-password-1"})
    assert bad.status_code == 401
    ok = client.post("/api/auth/login", json={"email": "a@example.com", "password": STRONG_PASSWORD})
    assert ok.status_code == 200 and "tp_refresh" in ok.cookies
    # Refresh needs the CSRF header as well as the cookie.
    assert client.post("/api/auth/refresh").status_code in (401, 403)
    refreshed = client.post("/api/auth/refresh", headers={"X-TP-Client": "web"})
    assert refreshed.status_code == 200, refreshed.text
    assert client.post("/api/auth/logout", headers={"X-TP-Client": "web"}).status_code == 204
    assert client.post("/api/auth/refresh", headers={"X-TP-Client": "web"}).status_code == 401


def test_weak_password_rejected(client: TestClient) -> None:
    r = client.post("/api/auth/register", json={"email": "b@example.com", "password": "short"})
    assert r.status_code == 422


def test_requests_without_token_are_rejected(client: TestClient, account: Account) -> None:
    assert client.get(account.url("/projects")).status_code == 401
    assert (
        client.get(account.url("/projects"), headers={"Authorization": "Bearer not-a-token"}).status_code
        == 401
    )


def test_workspace_isolation(make_account: Callable[..., Account]) -> None:
    alice, mallory = make_account(), make_account()
    project = alice.demo()
    pid = project["id"]
    case = alice.get(f"/projects/{pid}/cases").json()["items"][0]
    env = alice.demo_environment(pid)
    # Mallory cannot open Alice's workspace at all ...
    assert mallory.client.get(alice.url("/projects"), headers=mallory.headers).status_code in (403, 404)
    # ... and IDs from Alice's workspace are unknown inside Mallory's own workspace.
    assert mallory.get(f"/projects/{pid}").status_code == 404
    assert mallory.get(f"/projects/{pid}/cases/{case['id']}").status_code == 404
    assert mallory.patch(f"/projects/{pid}/cases/{case['id']}", json={"title": "x"}).status_code == 404
    assert mallory.get(f"/projects/{pid}/environments/{env['id']}").status_code == 404
    own = mallory.project()
    # A foreign environment or case cannot be smuggled into a run of Mallory's own project.
    r = mallory.post(
        f"/projects/{own['id']}/runs", json={"environment_id": env["id"], "case_ids": [case["id"]]}
    )
    assert r.status_code == 404
    # Bulk delete with foreign IDs deletes nothing.
    mallory.post(f"/projects/{own['id']}/cases/bulk-delete", json={"ids": [case["id"]]})
    assert alice.get(f"/projects/{pid}/cases/{case['id']}").status_code == 200


def test_viewer_is_read_only(make_account: Callable[..., Account]) -> None:
    owner, viewer = make_account(), make_account()
    add_member(owner, viewer, "viewer")
    pid = owner.demo()["id"]
    v = as_member(owner, viewer)
    assert v.get(f"/projects/{pid}/cases").status_code == 200
    assert v.post(f"/projects/{pid}/cases", json={"title": "x"}).status_code == 403
    assert v.post("/projects", json={"name": "x"}).status_code == 403
    env = owner.demo_environment(pid)
    suite = owner.get(f"/projects/{pid}/suites").json()[0]
    assert (
        v.post(
            f"/projects/{pid}/runs", json={"environment_id": env["id"], "suite_id": suite["id"]}
        ).status_code
        == 403
    )


def test_member_cannot_manage_environments_or_verify(make_account: Callable[..., Account]) -> None:
    owner, member = make_account(), make_account()
    add_member(owner, member, "member")
    pid = owner.demo()["id"]
    m = as_member(owner, member)
    env = owner.demo_environment(pid)
    assert (
        m.post(
            f"/projects/{pid}/environments", json={"name": "x", "base_url": "https://example.com"}
        ).status_code
        == 403
    )
    assert m.post(f"/projects/{pid}/environments/{env['id']}/verify", json={}).status_code == 403
    assert m.patch(f"/projects/{pid}/environments/{env['id']}", json={"name": "y"}).status_code == 403
    # Members can see environments but never secret values.
    listed = m.get(f"/projects/{pid}/environments").json()
    secret = next(v for v in listed[0]["variables"] if v["secret"])
    assert secret["value"] != "Demo-Pass-123"
    # The workspace verification token is for admins only.
    assert "verification_token" not in m.get("").json() or m.get("").json()["verification_token"] in (
        None,
        "",
    )
    assert owner.get("").json()["verification_token"]


def test_admin_cannot_grant_owner(make_account: Callable[..., Account]) -> None:
    owner, admin, other = make_account(), make_account(), make_account()
    add_member(owner, admin, "admin")
    a = as_member(owner, admin)
    assert a.post("/members", json={"email": other.email, "role": "owner"}).status_code in (403, 422)
    assert a.post("/members", json={"email": other.email, "role": "admin"}).status_code in (403, 422)
    assert a.post("/members", json={"email": other.email, "role": "member"}).status_code == 201
