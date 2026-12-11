"""API response shapes. Serialisers never include password hashes, tokens, storage keys or secret values."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models import (
    BugReport,
    Environment,
    FailureAnalysis,
    Project,
    Requirement,
    Run,
    RunResult,
    TestCase,
    TestSuite,
    User,
    Workspace,
)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    full_name: str
    last_workspace_id: uuid.UUID | None = None
    created_at: datetime


def user_out(user: User) -> UserOut:
    return UserOut.model_validate(user)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth token type, not a secret
    expires_in: int
    user: UserOut


def workspace_out(w: Workspace, role: str) -> dict[str, Any]:
    return {"id": w.id, "name": w.name, "ai_enabled": w.ai_enabled, "role": role, "created_at": w.created_at}


def project_out(p: Project, counts: dict[str, int] | None = None) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "created_at": p.created_at,
        "updated_at": p.updated_at,
        "counts": counts or {},
    }


def requirement_out(r: Requirement, case_count: int = 0) -> dict[str, Any]:
    return {
        "id": r.id,
        "key": r.key,
        "title": r.title,
        "kind": r.kind,
        "body": r.body,
        "acceptance_criteria": r.acceptance_criteria,
        "priority": r.priority,
        "case_count": case_count,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
    }


def case_out(tc: TestCase, requirement_key: str | None = None) -> dict[str, Any]:
    return {
        "id": tc.id,
        "key": tc.key,
        "title": tc.title,
        "description": tc.description,
        "preconditions": tc.preconditions,
        "steps": tc.steps,
        "expected_result": tc.expected_result,
        "priority": tc.priority,
        "category": tc.category,
        "tags": tc.tags,
        "status": tc.status,
        "source": tc.source,
        "requirement_id": tc.requirement_id,
        "requirement_key": requirement_key,
        "automation": tc.automation,
        "automation_reviewed": tc.automation_reviewed,
        "last_result": tc.last_result,
        "last_run_at": tc.last_run_at,
        "created_at": tc.created_at,
        "updated_at": tc.updated_at,
    }


def suite_out(s: TestSuite, case_ids: list[uuid.UUID]) -> dict[str, Any]:
    return {
        "id": s.id,
        "name": s.name,
        "description": s.description,
        "case_ids": case_ids,
        "case_count": len(case_ids),
        "created_at": s.created_at,
        "updated_at": s.updated_at,
    }


def environment_out(e: Environment, variables: list[dict[str, Any]], verified: bool) -> dict[str, Any]:
    return {
        "id": e.id,
        "name": e.name,
        "kind": e.kind,
        "base_url": e.base_url,
        "extra_hosts": e.extra_hosts,
        "browser": e.browser,
        "viewport_width": e.viewport_width,
        "viewport_height": e.viewport_height,
        "step_timeout_ms": e.step_timeout_ms,
        "test_timeout_seconds": e.test_timeout_seconds,
        "variables": variables,
        "verified": verified,
        "verified_host": e.verified_host,
        "verified_at": e.verified_at,
        "verification_method": e.verification_method,
        "created_at": e.created_at,
    }


def run_out(r: Run, environment_name: str = "") -> dict[str, Any]:
    done = r.passed + r.failed + r.errored + r.skipped
    executed = r.passed + r.failed + r.errored
    return {
        "id": r.id,
        "name": r.name,
        "suite_id": r.suite_id,
        "environment_id": r.environment_id,
        "environment_name": environment_name or r.environment_snapshot.get("name", ""),
        "browser": r.browser,
        "status": r.status,
        "stage": r.stage,
        "total": r.total,
        "completed": done,
        "passed": r.passed,
        "failed": r.failed,
        "errored": r.errored,
        "skipped": r.skipped,
        "pass_rate": round(r.passed / executed * 100, 1) if executed else None,
        "duration_ms": r.duration_ms,
        "error": r.error,
        "runner_log": r.runner_log,
        "cancel_requested": r.cancel_requested,
        "created_at": r.created_at,
        "started_at": r.started_at,
        "finished_at": r.finished_at,
    }


def result_out(res: RunResult, detail: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": res.id,
        "run_id": res.run_id,
        "test_case_id": res.test_case_id,
        "case_key": res.case_key,
        "case_title": res.case_title,
        "status": res.status,
        "duration_ms": res.duration_ms,
        "error_type": res.error_type,
        "error_message": res.error_message,
        "failed_step": res.failed_step,
        "screenshot_id": res.screenshot_id,
        "created_at": res.created_at,
    }
    if detail:
        out.update(
            step_log=res.step_log,
            console_log=res.console_log,
            blocked_requests=res.blocked_requests,
            final_url=res.final_url,
            automation=res.automation,
        )
    return out


def analysis_out(a: FailureAnalysis) -> dict[str, Any]:
    return {
        "id": a.id,
        "result_id": a.result_id,
        "evidence": a.evidence,
        "hypothesis": {
            "summary": a.summary,
            "root_cause": a.root_cause,
            "reproduction_steps": a.reproduction_steps,
            "suggested_fix": a.suggested_fix,
            "confidence": a.confidence,
            "category": a.category,
        },
        "source": a.source,
        "provider": a.provider,
        "model": a.model,
        "warnings": a.warnings,
        "created_at": a.created_at,
    }


def bug_out(b: BugReport) -> dict[str, Any]:
    return {
        "id": b.id,
        "key": b.key,
        "project_id": b.project_id,
        "result_id": b.result_id,
        "title": b.title,
        "description": b.description,
        "steps_to_reproduce": b.steps_to_reproduce,
        "expected_behaviour": b.expected_behaviour,
        "actual_behaviour": b.actual_behaviour,
        "environment": b.environment,
        "error_logs": b.error_logs,
        "screenshot_ids": b.screenshot_ids,
        "severity": b.severity,
        "suggested_fix": b.suggested_fix,
        "suggested_fix_is_hypothesis": b.suggested_fix_is_hypothesis,
        "status": b.status,
        "created_at": b.created_at,
        "updated_at": b.updated_at,
    }
