"""Real browser execution in the sandbox (headless Chromium), against the built-in Demo Shop or a local server.

Nothing here contacts the internet: the Demo Shop is served by the sandbox itself on 127.0.0.1, and the
"external" hosts used for blocking tests are never resolved.
"""

from __future__ import annotations

import http.server
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from sqlalchemy import select, update

from app import jobs
from app.db import session_scope
from app.models import Artifact, Job, Run
from tests.conftest import Account, run_jobs

pytestmark = pytest.mark.browser


def _demo_case(account: Account, pid: str, *steps: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return account.case(pid, automation=[{"action": "goto", "value": "/index.html"}, *steps], **fields)


def _run_cases(account: Account, pid: str, env_id: str, *case_ids: str) -> dict[str, Any]:
    run = account.start_run(pid, environment_id=env_id, case_ids=list(case_ids))
    run_jobs()
    return account.run(run["id"])


def test_demo_suite_real_results(account: Account) -> None:
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    suite = account.get(f"/projects/{pid}/suites").json()[0]
    run = account.start_run(pid, environment_id=env["id"], suite_id=suite["id"])
    assert run["status"] == "queued"
    # Before execution nothing is marked as passed.
    assert all(c["last_result"] is None for c in account.get(f"/projects/{pid}/cases").json()["items"])
    run_jobs()
    done = account.run(run["id"])
    assert done["status"] == "failed", done
    assert (done["total"], done["passed"], done["failed"]) == (8, 7, 1)
    assert done["runner_log"][0].startswith("chromium ")
    failed = next(r for r in done["results"] if r["status"] == "failed")
    assert failed["case_key"] == "TC-5"  # the Demo Shop's intentional quantity bug
    detail = account.get(f"/results/{failed['id']}").json()
    assert detail["error_type"] == "assertion" and detail["failed_step"] is not None
    assert detail["screenshots"] and detail["screenshots"][0]["label"] == "At failure"
    shot = account.get(f"/artifacts/{detail['screenshots'][0]['id']}")
    assert shot.status_code == 200 and shot.headers["content-type"] == "image/jpeg"
    assert shot.content[:3] == b"\xff\xd8\xff"
    assert "no-store" in shot.headers["cache-control"]
    cases = {c["key"]: c for c in account.get(f"/projects/{pid}/cases").json()["items"]}
    assert cases["TC-5"]["last_result"] == "failed" and cases["TC-1"]["last_result"] == "passed"
    dash = account.get("/dashboard").json()
    assert (
        dash["results"]["passed"] == 7
        and dash["results"]["failed"] == 1
        and dash["results"]["pass_rate"] == 87.5
    )
    assert dash["recent_runs"][0]["id"] == run["id"]


def test_unreviewed_automation_cannot_run(account: Account) -> None:
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    r = account.post(
        f"/projects/{pid}/cases/bulk",
        json={
            "source": "ai",
            "cases": [{"title": "Gen", "automation": [{"action": "goto", "value": "/index.html"}]}],
        },
    )
    case = r.json()[0]
    r = account.post(f"/projects/{pid}/runs", json={"environment_id": env["id"], "case_ids": [case["id"]]})
    assert r.status_code == 422 and "not been reviewed" in r.json()["detail"]


def test_step_timeout_and_screenshot(account: Account) -> None:
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    account.patch(f"/projects/{pid}/environments/{env['id']}", json={"step_timeout_ms": 800})
    tc = _demo_case(account, pid, {"action": "click", "selector": "[data-testid=does-not-exist]"})
    t0 = time.monotonic()
    run = _run_cases(account, pid, env["id"], tc["id"])
    assert time.monotonic() - t0 < 60
    res = run["results"][0]
    assert res["status"] in ("failed", "timed_out") and res["error_type"] == "timeout"
    assert account.get(f"/results/{res['id']}").json()["screenshots"]


def test_per_test_time_limit(account: Account) -> None:
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    account.patch(f"/projects/{pid}/environments/{env['id']}", json={"test_timeout_seconds": 5})
    tc = _demo_case(account, pid, *[{"action": "wait", "value": "2000"}] * 6)
    run = _run_cases(account, pid, env["id"], tc["id"])
    assert run["results"][0]["status"] == "timed_out", run["results"][0]


def test_whole_run_wall_clock_limit(account: Account, settings_env: Callable[..., None]) -> None:
    settings_env(RUN_TIMEOUT_SECONDS="12")
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    slow = [
        _demo_case(account, pid, *[{"action": "wait", "value": "3000"}] * 3, title=f"Slow {i}")["id"]
        for i in range(4)
    ]
    t0 = time.monotonic()
    run = _run_cases(account, pid, env["id"], *slow)
    assert time.monotonic() - t0 < 40
    assert run["status"] == "timed_out", run
    statuses = [r["status"] for r in run["results"]]
    assert "timed_out" in statuses and statuses.count("passed") < 4


def test_cancel_running_run(account: Account) -> None:
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    ids = [
        _demo_case(account, pid, *[{"action": "wait", "value": "2000"}] * 4, title=f"Long {i}")["id"]
        for i in range(3)
    ]
    run = account.start_run(pid, environment_id=env["id"], case_ids=ids)
    worker = threading.Thread(target=run_jobs, daemon=True)
    worker.start()
    deadline = time.monotonic() + 30
    while account.run(run["id"])["status"] != "running" and time.monotonic() < deadline:
        time.sleep(0.2)
    assert account.post(f"/runs/{run['id']}/cancel").status_code == 200
    worker.join(timeout=60)
    assert not worker.is_alive()
    done = account.run(run["id"])
    assert done["status"] == "cancelled", done
    assert done["passed"] < 3


def test_cancel_queued_run(account: Account) -> None:
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    tc = _demo_case(account, pid)
    run = account.start_run(pid, environment_id=env["id"], case_ids=[tc["id"]])
    assert account.post(f"/runs/{run['id']}/cancel").json()["status"] == "cancelled"
    run_jobs()
    assert account.run(run["id"])["status"] == "cancelled"


def test_navigation_to_other_hosts_is_blocked(account: Account) -> None:
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    tc = account.case(
        pid,
        automation=[
            {"action": "goto", "value": "/index.html"},
            {"action": "goto", "value": "http://169.254.169.254/latest/meta-data/"},
        ],
    )
    run = _run_cases(account, pid, env["id"], tc["id"])
    res = account.get(f"/results/{run['results'][0]['id']}").json()
    assert res["status"] == "error" and res["error_type"] == "blocked_request"
    assert any("169.254.169.254" in b for b in res["blocked_requests"])


def test_secret_values_are_redacted(account: Account) -> None:
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    tc = _demo_case(
        account, pid,
        {"action": "fill", "selector": "[data-testid=password]", "value": "{{demo_password}}"},
        {"action": "expect_value", "selector": "[data-testid=password]", "value": "something-else"},
    )  # fmt: skip
    run = _run_cases(account, pid, env["id"], tc["id"])
    res = account.get(f"/results/{run['results'][0]['id']}").json()
    assert res["status"] == "failed"
    dumped = str(res)
    assert "Demo-Pass-123" not in dumped
    assert "{{demo_password}}" in dumped or "•" in dumped or "[secret]" in dumped


def test_missing_variable_reported(account: Account) -> None:
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    tc = _demo_case(account, pid, {"action": "fill", "selector": "[data-testid=email]", "value": "{{nope}}"})
    r = account.post(f"/projects/{pid}/runs", json={"environment_id": env["id"], "case_ids": [tc["id"]]})
    assert r.status_code == 422 and "nope" in r.json()["detail"]


def test_active_run_limit(account: Account, settings_env: Callable[..., None]) -> None:
    settings_env(MAX_ACTIVE_RUNS_PER_WORKSPACE="1")
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    tc = _demo_case(account, pid)
    account.start_run(pid, environment_id=env["id"], case_ids=[tc["id"]])
    account.start_run(pid, expect=429, environment_id=env["id"], case_ids=[tc["id"]])


def test_stale_job_is_requeued_and_run_still_completes(
    account: Account, settings_env: Callable[..., None]
) -> None:
    """A worker that died mid-run leaves a 'running' job without heartbeats; it is picked up again."""
    from datetime import UTC, datetime, timedelta

    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    tc = _demo_case(account, pid, {"action": "expect_title", "value": "Demo Shop", "match": "contains"})
    run = account.start_run(pid, environment_id=env["id"], case_ids=[tc["id"]])
    with session_scope() as db:
        db.execute(
            update(Job).values(
                status="running",
                attempts=1,
                locked_by="dead-worker",
                heartbeat_at=datetime.now(UTC) - timedelta(hours=1),
            )
        )
        db.execute(update(Run).values(status="running"))
    with session_scope() as db:
        assert jobs.requeue_stale(db) == 1
    run_jobs()
    done = account.run(run["id"])
    assert done["status"] == "passed", done


# --------------------------------------------------------------------------- a user site on 127.0.0.1


class _Site(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b"<html><head><title>Local App</title></head><body><h1 id=t>Hello</h1><img src='http://localhost:9/x.png'><img src='http://127.0.0.1:9/same-host-other-port.png'></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def local_site() -> Iterator[str]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_allowlisted_local_site(account: Account, local_site: str, settings_env: Callable[..., None]) -> None:
    settings_env(TARGET_ALLOWLIST="127.0.0.1")
    pid = account.project()["id"]
    env = account.post(f"/projects/{pid}/environments", json={"name": "Local", "base_url": local_site}).json()
    assert (
        account.post(
            f"/projects/{pid}/environments/{env['id']}/verify", json={"method": "allowlist"}
        ).status_code
        == 200
    )
    tc = account.case(
        pid,
        automation=[
            {"action": "goto", "value": "/"},
            {"action": "expect_title", "value": "Local App", "match": "equals"},
            {"action": "expect_text", "selector": "#t", "value": "Hello"},
            {"action": "screenshot", "value": "Home page"},
        ],
    )
    run = _run_cases(account, pid, env["id"], tc["id"])
    res = account.get(f"/results/{run['results'][0]['id']}").json()
    assert res["status"] == "passed", res
    assert [s["label"] for s in res["screenshots"]] == ["Home page"]
    # The image on another host (localhost:9) was not loaded.
    assert any("localhost" in b for b in res["blocked_requests"])
    # Another port on the allowlisted host is not part of the target either.
    assert any("port not allowed" in b and "127.0.0.1:9/" in b for b in res["blocked_requests"]), res[
        "blocked_requests"
    ]
    with session_scope() as db:
        assert db.scalar(select(Artifact).where(Artifact.id == res["screenshots"][0]["id"])) is not None


def test_demo_run_cannot_reach_other_local_ports(account: Account, local_site: str) -> None:
    """The Demo Shop runs on 127.0.0.1 inside the sandbox; other services on 127.0.0.1 (the API, a database)
    must stay out of reach of demo tests."""
    pid = account.demo()["id"]
    env = account.demo_environment(pid)
    tc = account.case(
        pid,
        automation=[
            {"action": "goto", "value": "/index.html"},
            {"action": "goto", "value": local_site + "/"},
        ],
    )
    run = _run_cases(account, pid, env["id"], tc["id"])
    res = account.get(f"/results/{run['results'][0]['id']}").json()
    assert res["status"] == "error" and res["error_type"] == "blocked_request", res
    assert "Local App" not in str(res)
