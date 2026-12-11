"""Parse the sandbox's line protocol into normalised per-case results.

The sandbox output is treated as untrusted: it can be cut off (timeout, kill, crash), contain garbage, or (in a
compromised browser) arbitrary text. Every field is type-checked, length-limited and mapped onto known values.
Cases with no result get a status that explains why (cancelled, timed out, runner crashed), never "passed".
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

STATUSES = ("passed", "failed", "error", "skipped", "timed_out")
STEP_STATUSES = ("passed", "failed", "skipped")
SCREENSHOT_NAME = re.compile(r"^[A-Za-z0-9_-]{1,80}\.jpg$")
MAX_LINE = 2_000_000


def _s(value: Any, limit: int) -> str:
    if value is None:
        return ""
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _i(value: Any, default: int | None = 0, lo: int = 0, hi: int = 10**9) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    return max(lo, min(hi, int(value)))


@dataclass
class CaseOutcome:
    id: str
    status: str
    duration_ms: int = 0
    error_type: str = ""
    error_message: str = ""
    failed_step: int | None = None
    step_log: list[dict[str, Any]] = field(default_factory=list)
    console: list[dict[str, str]] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    screenshots: list[dict[str, str]] = field(default_factory=list)
    final_url: str = ""


@dataclass
class ParsedRun:
    outcomes: dict[str, CaseOutcome]
    browser_version: str = ""
    fatal: dict[str, str] | None = None
    done: bool = False
    log: list[str] = field(default_factory=list)


def normalise_result(raw: Any) -> CaseOutcome | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
        return None
    status = raw.get("status")
    if status not in STATUSES:
        status = "error"
    steps: list[dict[str, Any]] = []
    for item in raw.get("step_log") or []:
        if not isinstance(item, dict) or len(steps) >= 250:
            continue
        entry: dict[str, Any] = {
            "index": _i(item.get("index"), 0, 0, 1000),
            "action": _s(item.get("action"), 40),
            "description": _s(item.get("description"), 300),
            "detail": _s(item.get("detail"), 400),
            "status": item.get("status") if item.get("status") in STEP_STATUSES else "skipped",
            "duration_ms": _i(item.get("duration_ms"), 0, 0, 3_600_000),
        }
        if item.get("error"):
            entry["error"] = _s(item.get("error"), 800)
        if item.get("note"):
            entry["note"] = _s(item.get("note"), 200)
        steps.append(entry)
    console = [
        {"type": _s(c.get("type"), 20), "text": _s(c.get("text"), 800)}
        for c in (raw.get("console") or [])[:80]
        if isinstance(c, dict)
    ]
    blocked = [_s(b, 300) for b in (raw.get("blocked") or [])[:30]]
    shots = [
        {"file": str(s["file"]), "label": _s(s.get("label"), 120)}
        for s in (raw.get("screenshots") or [])[:5]
        if isinstance(s, dict) and isinstance(s.get("file"), str) and SCREENSHOT_NAME.match(s["file"])
    ]
    failed = _i(raw.get("failed_step"), None, 1, 1000)
    message = _s(raw.get("error_message"), 4000)
    if status == "passed" and (message or failed is not None):
        status = "failed"  # contradictory output is never reported as a pass
    return CaseOutcome(
        id=raw["id"],
        status=status,
        duration_ms=_i(raw.get("duration_ms"), 0, 0, 3_600_000) or 0,
        error_type=_s(raw.get("error_type"), 60),
        error_message=message,
        failed_step=failed,
        step_log=steps,
        console=console,
        blocked=blocked,
        screenshots=shots,
        final_url=_s(raw.get("final_url"), 1000),
    )


def parse_lines(lines: list[str], expected_ids: list[str]) -> ParsedRun:
    expected = set(expected_ids)
    parsed = ParsedRun(outcomes={})
    for line in lines:
        line = line.rstrip("\r\n")
        if not line or len(line) > MAX_LINE:
            continue
        kind, _, payload = line.partition(" ")
        if kind == "TP_DONE":
            parsed.done = True
            continue
        if kind not in ("TP_RESULT", "TP_FATAL", "TP_BROWSER", "TP_STARTED", "TP_CASE_START"):
            if len(parsed.log) < 50:
                parsed.log.append(_s(line, 300))
            continue
        try:
            data = json.loads(payload) if payload else {}
        except json.JSONDecodeError:
            parsed.log.append(f"unreadable {kind} line ignored")
            continue
        if kind == "TP_RESULT":
            outcome = normalise_result(data)
            if outcome and outcome.id in expected and outcome.id not in parsed.outcomes:
                parsed.outcomes[outcome.id] = outcome
        elif kind == "TP_FATAL" and isinstance(data, dict):
            parsed.fatal = {
                "error_type": _s(data.get("error_type"), 60),
                "message": _s(data.get("message"), 1000),
            }
        elif kind == "TP_BROWSER" and isinstance(data, dict):
            parsed.browser_version = _s(data.get("version"), 60)
    return parsed


def fill_missing(parsed: ParsedRun, expected_ids: list[str], reason: str) -> None:
    """Give every case without a result an honest status. ``reason``: cancelled|timeout|memory|crash|fatal."""
    messages = {
        "cancelled": ("skipped", "cancelled", "The run was cancelled before this test case finished."),
        "timeout": (
            "timed_out",
            "run_timeout",
            "The run exceeded its time limit before this test case finished.",
        ),
        "memory": (
            "error",
            "memory_limit",
            "The browser exceeded the runner's memory limit and was stopped.",
        ),
        "crash": (
            "error",
            "runner_crash",
            "The test runner stopped unexpectedly before this test case finished.",
        ),
        "fatal": ("error", "runner_error", "The test runner could not run this test case."),
    }
    status, kind, message = messages.get(reason, messages["crash"])
    if reason == "fatal" and parsed.fatal:
        kind = parsed.fatal.get("error_type") or kind
        message = parsed.fatal.get("message") or message
    first_missing = True
    for case_id in expected_ids:
        if case_id in parsed.outcomes:
            continue
        # Only the case that was running when the run stopped gets the failure; later ones were never started.
        if reason in ("timeout", "memory", "crash") and not first_missing:
            parsed.outcomes[case_id] = CaseOutcome(
                id=case_id,
                status="skipped",
                error_type="not_started",
                error_message="Not started: the run stopped earlier.",
            )
            continue
        parsed.outcomes[case_id] = CaseOutcome(
            id=case_id, status=status, error_type=kind, error_message=message
        )
        first_missing = False
