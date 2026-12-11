"""Run executor (worker side): validates the target again, starts the browser sandbox as a separate process,
supervises it, and stores the results.

The API process never runs a browser. The worker never runs a browser in its own process either: each run gets
a child process (``python -m app.runner.sandbox``) with

  * a scrubbed environment (no DATABASE_URL, JWT secret or AI keys) and a private temp/home directory;
  * a wall-clock limit (RUN_TIMEOUT_SECONDS) and a memory limit (RUNNER_MEMORY_MB, whole process tree);
  * cancellation: the API sets ``runs.cancel_requested``; this loop sees it within ~2 s and kills the tree;
  * cleanup: the temp directory (browser profile, screenshots) is deleted whatever happens.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import psutil

from app import netguard
from app.config import get_settings
from app.db import session_scope
from app.models import (
    Environment,
    ResultStatus,
    Run,
    RunResult,
    RunStatus,
    TestCase,
    utcnow,
)
from app.runner.parser import ParsedRun, fill_missing, parse_lines
from app.services import environments, storage
from app.services.redaction import redact_text

log = logging.getLogger("testpilot.runner")
DEMO_DIR = Path(__file__).resolve().parent.parent / "demo_site"
MAX_OUTPUT_LINES = 5000


class TargetGone(Exception):
    pass


def default_browsers_path() -> str | None:
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return os.environ["PLAYWRIGHT_BROWSERS_PATH"]
    home = Path.home()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        return str(Path(base) / "ms-playwright") if base else None
    if sys.platform == "darwin":
        return str(home / "Library" / "Caches" / "ms-playwright")
    return str(home / ".cache" / "ms-playwright")


def sandbox_env(tmp: Path) -> dict[str, str]:
    """Only what a browser needs. Secrets of the server are deliberately absent."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(tmp),
        "TMPDIR": str(tmp),
        "TEMP": str(tmp),
        "TMP": str(tmp),
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    browsers = default_browsers_path()
    if browsers:
        env["PLAYWRIGHT_BROWSERS_PATH"] = browsers
    for name in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "LOCALAPPDATA", "PYTHONPATH", "VIRTUAL_ENV"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    if sys.platform == "win32":
        env["USERPROFILE"] = str(tmp)
        env["APPDATA"] = str(tmp)
    return env


def _limits() -> None:  # pragma: no cover - runs in the child on POSIX only
    if sys.platform != "win32":
        import resource

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (256 * 1024 * 1024, 256 * 1024 * 1024))


def kill_tree(proc: subprocess.Popen[str]) -> None:
    with contextlib.suppress(psutil.Error):
        parent = psutil.Process(proc.pid)
        for child in parent.children(recursive=True):
            with contextlib.suppress(psutil.Error):
                child.kill()
        parent.kill()
    with contextlib.suppress(Exception):
        proc.wait(timeout=10)


def tree_rss_mb(pid: int) -> float:
    try:
        parent = psutil.Process(pid)
        procs = [parent, *parent.children(recursive=True)]
    except psutil.Error:
        return 0.0
    total = 0
    for p in procs:
        with contextlib.suppress(psutil.Error):
            total += p.memory_info().rss
    return total / (1024 * 1024)


# --------------------------------------------------------------------------- spec


def build_spec(run: Run, env: Environment | None, tmp: Path) -> tuple[dict[str, Any], list[str]]:
    """Returns the sandbox job spec and notes for the run log. Raises TargetError when not authorised."""
    s = get_settings()
    snap = run.environment_snapshot
    notes: list[str] = []
    shots = tmp / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    spec: dict[str, Any] = {
        "browser": run.browser,
        "viewport": [snap.get("viewport_width", 1280), snap.get("viewport_height", 720)],
        "step_timeout_ms": min(int(snap.get("step_timeout_ms", s.step_timeout_ms)), 60_000),
        "test_timeout_ms": min(
            int(snap.get("test_timeout_seconds", s.test_timeout_seconds)), s.test_timeout_seconds
        )
        * 1000,
        "max_requests": s.max_requests_per_test,
        "screenshot_dir": str(shots),
        "cases": [{"id": c["id"], "steps": c["automation"]} for c in snap.get("cases", [])],
        "variables": {},
        "secret_values": [],
    }
    if env is None:
        raise netguard.TargetError("The environment of this run was deleted.")
    values, secrets, broken = environments.runtime_variables(env)
    if broken:
        notes.append("Secret variables that must be entered again: " + ", ".join(broken))
    spec.update(variables=values, secret_values=secrets)
    if snap.get("kind") == "demo":
        spec.update(demo=True, demo_dir=str(DEMO_DIR), nav_hosts={}, sub_hosts={})
        return spec, notes
    if not environments.is_verified(env):
        raise netguard.TargetError("The environment is not verified any more. Verify the site again.")
    target = netguard.check_url(env.base_url)
    if target.host != env.verified_host:
        raise netguard.TargetError("The environment's host changed since it was verified.")
    nav = {target.host: target.ips}
    sub: dict[str, list[str]] = {}
    for host in env.extra_hosts or []:
        try:
            sub[netguard.normalise_host(host)] = netguard.check_host(host)
        except netguard.TargetError as exc:
            notes.append(f"Extra host skipped: {exc}")
    allow_private = [h for h in [target.host, *sub] if netguard.private_allowed(h)]
    # Pin ports: the verified site's own port (plus 80/443 for http->https redirects on public hosts); private
    # or allowlisted hosts only on exactly the ports given, so other services on them stay unreachable.
    ports: dict[str, list[int]] = {
        target.host: [target.port] if target.host in allow_private else sorted({target.port, 80, 443})
    }
    for host in sub:
        if host in allow_private:
            ports[host] = [80, 443]
    spec.update(
        demo=False,
        base_url=env.base_url.rstrip("/"),
        nav_hosts=nav,
        sub_hosts=sub,
        allow_private_hosts=allow_private,
        ports=ports,
    )
    return spec, notes


# --------------------------------------------------------------------------- supervision


def _reader(stream: Any, sink: queue.Queue[str | None]) -> None:
    count = 0
    try:
        for line in stream:
            count += 1
            if count > MAX_OUTPUT_LINES:
                continue  # keep draining so the child never blocks on a full pipe
            sink.put(line[:2_000_000])
    finally:
        sink.put(None)


def _cancel_requested(run_id: uuid.UUID) -> bool:
    with session_scope() as db:
        run = db.get(Run, run_id)
        return run is None or run.cancel_requested


def _set_stage(run_id: uuid.UUID, stage: str) -> None:
    with contextlib.suppress(Exception), session_scope() as db:
        run = db.get(Run, run_id)
        if run is not None:
            run.stage = stage[:200]


def supervise(
    run_id: uuid.UUID, spec: dict[str, Any], tmp: Path, case_labels: dict[str, str]
) -> tuple[list[str], str]:
    """Run the sandbox; returns (output lines, stop reason: done|cancelled|timeout|memory|crash)."""
    s = get_settings()
    cmd = [sys.executable, "-m", "app.runner.sandbox"]
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs.update(start_new_session=True, preexec_fn=_limits)
    backend_dir = Path(__file__).resolve().parent.parent.parent
    env = sandbox_env(tmp)
    env["PYTHONPATH"] = os.pathsep.join(p for p in [str(backend_dir), env.get("PYTHONPATH", "")] if p)
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell, no user input in the command
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(tmp),
        env=env,
        **kwargs,
    )
    out: queue.Queue[str | None] = queue.Queue()
    err: queue.Queue[str | None] = queue.Queue()
    threading.Thread(target=_reader, args=(proc.stdout, out), daemon=True).start()
    threading.Thread(target=_reader, args=(proc.stderr, err), daemon=True).start()
    assert proc.stdin is not None
    try:
        proc.stdin.write(json.dumps(spec))
        proc.stdin.close()
    except OSError:
        pass

    lines: list[str] = []
    deadline = time.monotonic() + s.run_timeout_seconds
    next_cancel_check = 0.0
    reason = "done"
    stdout_open = True
    while True:
        try:
            item = out.get(timeout=0.25)
            if item is None:
                stdout_open = False
            else:
                lines.append(item)
                if item.startswith("TP_CASE_START "):
                    with contextlib.suppress(ValueError, KeyError):
                        case_id = json.loads(item.partition(" ")[2])["id"]
                        done = sum(1 for line in lines if line.startswith("TP_RESULT "))
                        _set_stage(
                            run_id,
                            f"Running {case_labels.get(case_id, 'test')} ({done + 1}/{len(case_labels)})",
                        )
        except queue.Empty:
            pass
        if not stdout_open and proc.poll() is not None:
            break
        now = time.monotonic()
        if now > deadline:
            reason = "timeout"
            break
        if now >= next_cancel_check:
            next_cancel_check = now + 2.0
            if _cancel_requested(run_id):
                reason = "cancelled"
                break
            if tree_rss_mb(proc.pid) > s.runner_memory_mb:
                reason = "memory"
                break
    if reason != "done":
        kill_tree(proc)
    else:
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=10)
        if proc.returncode not in (0, None) and not any(line.startswith("TP_DONE") for line in lines):
            reason = "crash"
    # Drain what the reader threads collected after the loop stopped.
    while True:
        try:
            item = out.get_nowait()
        except queue.Empty:
            break
        if item is not None:
            lines.append(item)
    stderr_tail: list[str] = []
    while True:
        try:
            item = err.get_nowait()
        except queue.Empty:
            break
        if item:
            stderr_tail.append(item.rstrip())
    if stderr_tail and reason != "done":
        log.warning("sandbox stderr (run %s): %s", run_id, redact_text(" | ".join(stderr_tail[-5:]))[:1000])
    return lines, reason


# --------------------------------------------------------------------------- run lifecycle


def _finish(run_id: uuid.UUID, status: RunStatus, error: str = "", notes: list[str] | None = None) -> None:
    with session_scope() as db:
        run = db.get(Run, run_id)
        if run is None:
            return
        run.status = status.value
        run.error = redact_text(error)[:2000]
        run.stage = {"passed": "Finished", "failed": "Finished with failures"}.get(
            status.value, status.value.replace("_", " ").capitalize()
        )
        run.finished_at = utcnow()
        if run.started_at:
            run.duration_ms = int((run.finished_at - run.started_at).total_seconds() * 1000)
        if notes:
            run.runner_log = [*run.runner_log, *notes][-50:]


def execute_run(run_id: uuid.UUID) -> None:
    s = get_settings()
    with session_scope() as db:
        run = db.get(Run, run_id)
        if run is None:
            raise TargetGone()
        if run.status not in (RunStatus.QUEUED.value, RunStatus.RUNNING.value):
            return
        if run.cancel_requested:
            run.status, run.stage, run.finished_at = RunStatus.CANCELLED.value, "Cancelled", utcnow()
            return
        run.status, run.stage, run.started_at = RunStatus.RUNNING.value, "Starting the browser", utcnow()
        env = db.get(Environment, run.environment_id) if run.environment_id else None
        if env is not None and env.workspace_id != run.workspace_id:
            env = None  # defence in depth: never use another workspace's environment
        tmp = Path(s.work_dir) / f"run-{run_id.hex}"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True, exist_ok=True)
        try:
            spec, notes = build_spec(run, env, tmp)
        except netguard.TargetError as exc:
            shutil.rmtree(tmp, ignore_errors=True)
            run.status, run.stage, run.error, run.finished_at = (
                RunStatus.ERROR.value,
                "Not started",
                str(exc),
                utcnow(),
            )
            return
        cases = list(run.environment_snapshot.get("cases", []))
        workspace_id = run.workspace_id
    labels = {c["id"]: c.get("key", "test") for c in cases}
    try:
        lines, reason = supervise(run_id, spec, tmp, labels)
        parsed = parse_lines(lines, [c["id"] for c in cases])
        if parsed.fatal and not parsed.outcomes:
            reason = "fatal" if reason in ("done", "crash") else reason
        elif reason == "done" and not parsed.done:
            reason = "crash"
        if reason != "done":
            fill_missing(parsed, [c["id"] for c in cases], reason)
        _store(run_id, workspace_id, cases, parsed, tmp / "shots", reason, notes)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _store(
    run_id: uuid.UUID,
    workspace_id: uuid.UUID,
    cases: list[dict[str, Any]],
    parsed: ParsedRun,
    shots_dir: Path,
    reason: str,
    notes: list[str],
) -> None:
    counts = {"passed": 0, "failed": 0, "errored": 0, "skipped": 0}
    with session_scope() as db:
        run = db.get(Run, run_id)
        if run is None:
            return
        for position, case in enumerate(cases):
            outcome = parsed.outcomes.get(case["id"])
            if outcome is None:  # cannot happen after fill_missing; be safe anyway
                continue
            screenshot_id = None
            saved: list[dict[str, str]] = []
            for shot in outcome.screenshots:
                path = (shots_dir / shot["file"]).resolve()
                if not path.is_relative_to(shots_dir.resolve()) or not path.is_file():
                    continue
                artifact = storage.save_artifact(db, workspace_id, run_id, path.read_bytes())
                if artifact is None:
                    continue
                db.flush()
                saved.append({"id": str(artifact.id), "label": shot.get("label", "Screenshot")})
                # The headline screenshot is the one taken at failure, else the first one.
                if screenshot_id is None or shot.get("label") == "At failure":
                    screenshot_id = artifact.id
            case_id = uuid.UUID(case["id"])
            result = RunResult(
                workspace_id=workspace_id,
                run_id=run_id,
                test_case_id=case_id,
                position=position,
                case_key=case.get("key", "")[:20],
                case_title=case.get("title", "")[:200],
                automation=case["automation"],
                status=outcome.status,
                duration_ms=outcome.duration_ms,
                error_message=outcome.error_message,
                error_type=outcome.error_type,
                failed_step=outcome.failed_step,
                step_log=outcome.step_log,
                console_log=outcome.console,
                blocked_requests=outcome.blocked,
                final_url=outcome.final_url,
                screenshot_id=screenshot_id,
                screenshots=saved,
            )
            db.add(result)
            bucket = {"passed": "passed", "failed": "failed", "skipped": "skipped"}.get(
                outcome.status, "errored"
            )
            counts[bucket] += 1
            if case_id is not None:
                tc = db.get(TestCase, case_id)
                if (
                    tc is not None
                    and tc.workspace_id == workspace_id
                    and outcome.status != ResultStatus.SKIPPED.value
                ):
                    tc.last_result, tc.last_run_at = outcome.status, utcnow()
        run.passed, run.failed, run.errored, run.skipped = (
            counts["passed"],
            counts["failed"],
            counts["errored"],
            counts["skipped"],
        )
        extra = [*notes, *parsed.log[:10]]
        if parsed.browser_version:
            extra.insert(0, f"{run.browser} {parsed.browser_version}")
        run.runner_log = [*run.runner_log, *extra][-50:]
    if reason == "cancelled":
        _finish(run_id, RunStatus.CANCELLED, "Cancelled by a user.")
    elif reason == "timeout":
        _finish(
            run_id,
            RunStatus.TIMED_OUT,
            f"The run exceeded the {get_settings().run_timeout_seconds}-second limit and was stopped.",
        )
    elif reason == "memory":
        _finish(run_id, RunStatus.ERROR, "The browser exceeded the runner's memory limit and was stopped.")
    elif reason == "fatal":
        _finish(
            run_id, RunStatus.ERROR, (parsed.fatal or {}).get("message", "The test runner could not start.")
        )
    elif reason == "crash":
        _finish(run_id, RunStatus.ERROR, "The test runner stopped unexpectedly. Completed results were kept.")
    elif counts["failed"] or counts["errored"]:
        _finish(run_id, RunStatus.FAILED)
    else:
        _finish(run_id, RunStatus.PASSED)


def mark_failed(run_id: uuid.UUID, message: str) -> None:
    with session_scope() as db:
        run = db.get(Run, run_id)
        if run is not None and run.status in (RunStatus.QUEUED.value, RunStatus.RUNNING.value):
            run.status, run.error, run.stage, run.finished_at = (
                RunStatus.ERROR.value,
                message[:2000],
                "Error",
                utcnow(),
            )
