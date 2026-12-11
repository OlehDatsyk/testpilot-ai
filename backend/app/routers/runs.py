"""Test runs: start (queued for the worker), monitor, cancel, results, screenshots and failure analysis."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.analysis import analyse_with_ai, analyse_with_rules
from app.ai.providers import AIError, AINotConfigured
from app.config import get_settings
from app.db import get_db
from app.deps import WorkspaceContext, get_scoped, require_role, workspace_context
from app.jobs import enqueue
from app.models import (
    ACTIVE_RUN_STATUSES,
    Artifact,
    Environment,
    FailureAnalysis,
    Role,
    Run,
    RunResult,
    RunStatus,
    SuiteCase,
    TestCase,
    Workspace,
)
from app.ratelimit import enforce
from app.routers.projects import get_project
from app.routers.suites import get_suite
from app.runner.dsl import AutomationError, dump_steps, parse_steps, placeholders
from app.schemas import analysis_out, result_out, run_out
from app.services import audit, environments, storage, usage
from app.services.storage import delete_files, file_keys

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["runs"])


class RunIn(BaseModel):
    environment_id: uuid.UUID
    suite_id: uuid.UUID | None = None
    case_ids: list[uuid.UUID] = Field(default_factory=list, max_length=1000)
    browser: str | None = None
    name: str = Field(default="", max_length=200)


class AnalyseIn(BaseModel):
    mode: Literal["rules", "ai"] = "rules"


def _get_run(
    db: Session, ctx: WorkspaceContext, run_id: uuid.UUID, project_id: uuid.UUID | None = None
) -> Run:
    run = get_scoped(db, Run, run_id, ctx, "Run")
    if project_id is not None and run.project_id != project_id:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.post("/projects/{project_id}/runs", status_code=status.HTTP_202_ACCEPTED)
def start_run(
    project_id: uuid.UUID, body: RunIn, request: Request,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)), db: Session = Depends(get_db),
) -> dict[str, Any]:  # fmt: skip
    s = get_settings()
    project = get_project(db, ctx, project_id)
    env = get_scoped(db, Environment, body.environment_id, ctx, "Environment")
    if env.project_id != project.id:
        raise HTTPException(status_code=404, detail="Environment not found")
    if not environments.is_verified(env):
        raise HTTPException(
            status_code=409,
            detail="This environment's site is not verified. An admin must verify that you are authorised to test it before runs can start.",
        )
    browser = (body.browser or env.browser).lower()
    if browser not in s.browsers:
        raise HTTPException(status_code=422, detail=f"Browser '{browser}' is not available on this server.")

    if body.suite_id:
        suite = get_suite(db, ctx, project.id, body.suite_id)
        ids = list(
            db.scalars(
                select(SuiteCase.test_case_id)
                .where(SuiteCase.suite_id == suite.id)
                .order_by(SuiteCase.position)
            )
        )
        name = body.name or suite.name
    else:
        suite = None
        ids = list(dict.fromkeys(body.case_ids))
        name = body.name or ("Single test" if len(ids) == 1 else f"{len(ids)} selected tests")
    if not ids:
        raise HTTPException(status_code=422, detail="Choose at least one test case to run.")
    if len(ids) > s.max_cases_per_run:
        raise HTTPException(
            status_code=422, detail=f"A run can include at most {s.max_cases_per_run} test cases."
        )
    found = {
        tc.id: tc
        for tc in db.scalars(
            select(TestCase).where(
                TestCase.id.in_(ids),
                TestCase.workspace_id == ctx.workspace_id,
                TestCase.project_id == project.id,
            )
        )
    }
    cases = [found[i] for i in ids if i in found]
    problems: list[str] = []
    snap_cases = []
    env_vars = {v["name"] for v in env.variables or []}
    for tc in cases:
        if tc.status == "deprecated":
            problems.append(f"{tc.key} is deprecated")
            continue
        if not tc.automation:
            problems.append(f"{tc.key} has no automation (manual test)")
            continue
        if not tc.automation_reviewed:
            problems.append(f"{tc.key}: generated automation has not been reviewed yet")
            continue
        try:
            steps = parse_steps(tc.automation, s.max_steps_per_case)
        except AutomationError as exc:
            problems.append(f"{tc.key}: {exc}")
            continue
        missing = sorted(placeholders(steps) - env_vars)
        if missing:
            problems.append(f"{tc.key} needs variable(s) {', '.join(missing)} in this environment")
            continue
        snap_cases.append(
            {
                "id": str(tc.id),
                "key": tc.key,
                "title": tc.title,
                "automation": dump_steps(steps),
            }
        )
    if problems:
        raise HTTPException(
            status_code=422,
            detail="Cannot start the run: " + "; ".join(problems[:8]) + ("…" if len(problems) > 8 else ""),
        )
    if not snap_cases:
        raise HTTPException(status_code=422, detail="None of the selected test cases can be run.")

    # Serialise run starts per workspace so concurrent requests cannot both pass the active-run limit.
    db.execute(select(Workspace.id).where(Workspace.id == ctx.workspace_id).with_for_update())
    active = (
        db.scalar(
            select(func.count()).where(
                Run.workspace_id == ctx.workspace_id, Run.status.in_(ACTIVE_RUN_STATUSES)
            )
        )
        or 0
    )
    if active >= s.max_active_runs_per_workspace:
        raise HTTPException(
            status_code=429,
            detail=f"This workspace already has {active} run(s) in progress. Wait for them to finish or cancel one.",
        )
    enforce(
        request,
        "runs",
        limit=s.runs_per_hour_per_workspace,
        window_seconds=3600,
        subject=str(ctx.workspace_id),
    )
    usage.consume(db, ctx.workspace_id, "run", 10_000, "runs")

    run = Run(
        workspace_id=ctx.workspace_id, project_id=project.id, suite_id=suite.id if suite else None, environment_id=env.id,
        name=name[:200], browser=browser, total=len(snap_cases), triggered_by=ctx.user.id,
        environment_snapshot={
            "name": env.name, "kind": env.kind, "base_url": env.base_url, "browser": browser,
            "viewport_width": env.viewport_width, "viewport_height": env.viewport_height,
            "step_timeout_ms": env.step_timeout_ms, "test_timeout_seconds": env.test_timeout_seconds,
            "verified_host": env.verified_host, "cases": snap_cases,
        },
    )  # fmt: skip
    db.add(run)
    db.flush()
    enqueue(db, ctx.workspace_id, "run", run.id)
    audit.record(
        db,
        "run.started",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="run",
        target_id=run.id,
        details={"cases": len(snap_cases), "environment": env.name, "browser": browser},
        ip_address=ctx.ip,
    )
    db.commit()
    return run_out(run, env.name)


@router.get("/projects/{project_id}/runs")
def list_runs(
    project_id: uuid.UUID,
    status_: str | None = Query(None, alias="status", max_length=20),
    limit: int = Query(30, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100_000),
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_project(db, ctx, project_id)
    query = select(Run).where(Run.workspace_id == ctx.workspace_id, Run.project_id == project_id)
    if status_:
        query = query.where(Run.status == status_)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    runs = db.scalars(query.order_by(Run.created_at.desc()).limit(limit).offset(offset))
    return {"total": total, "items": [run_out(r) for r in runs]}


@router.get("/runs/{run_id}")
def get_run(
    run_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> dict[str, Any]:
    run = _get_run(db, ctx, run_id)
    results = db.scalars(select(RunResult).where(RunResult.run_id == run.id).order_by(RunResult.position))
    pending = [{"key": c["key"], "title": c["title"]} for c in run.environment_snapshot.get("cases", [])]
    return {
        **run_out(run),
        "project_id": run.project_id,
        "results": [result_out(r) for r in results],
        "cases": pending,
    }


@router.post("/runs/{run_id}/cancel")
def cancel_run(
    run_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = db.scalar(
        select(Run).where(Run.id == run_id, Run.workspace_id == ctx.workspace_id).with_for_update()
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.status not in ACTIVE_RUN_STATUSES:
        raise HTTPException(status_code=409, detail="This run has already finished.")
    run.cancel_requested = True
    if run.status == RunStatus.QUEUED.value:
        # Not picked up yet: cancel right away. The worker skips cancelled runs.
        from app.models import utcnow

        run.status, run.stage, run.finished_at = RunStatus.CANCELLED.value, "Cancelled", utcnow()
    else:
        run.stage = "Cancelling…"
    audit.record(
        db,
        "run.cancelled",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="run",
        target_id=run.id,
        ip_address=ctx.ip,
    )
    db.commit()
    return run_out(run)


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_run(
    run_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> None:
    run = _get_run(db, ctx, run_id)
    if run.status in ACTIVE_RUN_STATUSES:
        raise HTTPException(status_code=409, detail="Cancel the run before deleting it.")
    keys = file_keys(db, run_id=run.id)
    db.delete(run)
    db.commit()
    delete_files(keys)


@router.get("/results/{result_id}")
def get_result(
    result_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> dict[str, Any]:
    res = get_scoped(db, RunResult, result_id, ctx, "Result")
    run = db.get(Run, res.run_id)
    analyses = db.scalars(
        select(FailureAnalysis)
        .where(FailureAnalysis.result_id == res.id)
        .order_by(FailureAnalysis.created_at.desc())
    )
    history = db.execute(
        select(RunResult.id, RunResult.status, RunResult.duration_ms, RunResult.created_at, RunResult.run_id)
        .where(
            RunResult.workspace_id == ctx.workspace_id,
            RunResult.test_case_id == res.test_case_id,
            RunResult.test_case_id.is_not(None),
        )
        .order_by(RunResult.created_at.desc())
        .limit(20)
    ).all()
    return {
        **result_out(res, detail=True),
        "project_id": run.project_id if run else None,
        "run": run_out(run) if run else None,
        "screenshots": res.screenshots,
        "analyses": [analysis_out(a) for a in analyses],
        "history": [
            {
                "id": h.id,
                "status": h.status,
                "duration_ms": h.duration_ms,
                "created_at": h.created_at,
                "run_id": h.run_id,
            }
            for h in history
        ],
    }


@router.get("/artifacts/{artifact_id}")
def get_artifact(
    artifact_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> Response:
    """Screenshots are private: served only to workspace members, never from a public URL."""
    artifact = get_scoped(db, Artifact, artifact_id, ctx, "Screenshot")
    data = storage.read_artifact(artifact)
    return Response(
        data,
        media_type=artifact.content_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
        },
    )


@router.post("/results/{result_id}/analyse", status_code=status.HTTP_201_CREATED)
def analyse_result(
    result_id: uuid.UUID, body: AnalyseIn, request: Request,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)), db: Session = Depends(get_db),
) -> dict[str, Any]:  # fmt: skip
    res = get_scoped(db, RunResult, result_id, ctx, "Result")
    if res.status in ("passed", "skipped"):
        raise HTTPException(
            status_code=422, detail="Only failed, errored or timed-out results can be analysed."
        )
    run = db.get(Run, res.run_id)
    env_info = {
        "name": (run.environment_snapshot.get("name") if run else ""),
        "browser": run.browser if run else "",
    }
    if body.mode == "ai":
        if not ctx.workspace.ai_enabled:
            raise HTTPException(status_code=403, detail="AI features are switched off for this workspace.")
        enforce(request, "ai-analyse", limit=10, window_seconds=60, subject=str(ctx.user.id))
        usage.consume(
            db, ctx.workspace_id, "ai", get_settings().ai_requests_per_day_per_workspace, "AI requests"
        )
        db.commit()
        try:
            analysis = analyse_with_ai(res, env_info)
        except AINotConfigured as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except AIError as exc:
            raise HTTPException(status_code=503 if exc.retryable else 422, detail=exc.message) from exc
    else:
        analysis = analyse_with_rules(res, env_info)
    row = FailureAnalysis(
        workspace_id=ctx.workspace_id, result_id=res.id, evidence=analysis.evidence, summary=analysis.summary,
        root_cause=analysis.root_cause, reproduction_steps=analysis.reproduction_steps, suggested_fix=analysis.suggested_fix,
        confidence=analysis.confidence, category=analysis.category, source=analysis.source, provider=analysis.provider,
        model=analysis.model, warnings=analysis.warnings, created_by=ctx.user.id,
    )  # fmt: skip
    db.add(row)
    db.commit()
    return analysis_out(row)
