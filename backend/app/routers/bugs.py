"""Bug reports: create manually or from a failed result (pre-filled from the evidence), edit, export."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import WorkspaceContext, get_scoped, require_role, workspace_context
from app.models import Artifact, BugReport, FailureAnalysis, Role, Run, RunResult, TestCase
from app.routers.projects import get_project
from app.schemas import bug_out
from app.services import audit, reports, storage

router = APIRouter(prefix="/api/workspaces/{workspace_id}/projects/{project_id}/bugs", tags=["bugs"])

Severity = Literal["low", "medium", "high", "critical"]
BugStatus = Literal["open", "in_progress", "resolved", "closed"]


class BugIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10_000)
    steps_to_reproduce: list[str] = Field(default_factory=list, max_length=50)
    expected_behaviour: str = Field(default="", max_length=5000)
    actual_behaviour: str = Field(default="", max_length=5000)
    environment: str = Field(default="", max_length=3000)
    error_logs: str = Field(default="", max_length=20_000)
    severity: Severity = "medium"
    suggested_fix: str = Field(default="", max_length=5000)
    suggested_fix_is_hypothesis: bool = True
    status: BugStatus = "open"


class BugPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)
    steps_to_reproduce: list[str] | None = Field(default=None, max_length=50)
    expected_behaviour: str | None = Field(default=None, max_length=5000)
    actual_behaviour: str | None = Field(default=None, max_length=5000)
    environment: str | None = Field(default=None, max_length=3000)
    error_logs: str | None = Field(default=None, max_length=20_000)
    severity: Severity | None = None
    suggested_fix: str | None = Field(default=None, max_length=5000)
    suggested_fix_is_hypothesis: bool | None = None
    status: BugStatus | None = None


class FromResultIn(BaseModel):
    result_id: uuid.UUID
    analysis_id: uuid.UUID | None = None


def _get(db: Session, ctx: WorkspaceContext, project_id: uuid.UUID, bug_id: uuid.UUID) -> BugReport:
    bug = get_scoped(db, BugReport, bug_id, ctx, "Bug report")
    if bug.project_id != project_id:
        raise HTTPException(status_code=404, detail="Bug report not found")
    return bug


@router.get("")
def list_bugs(
    project_id: uuid.UUID,
    status_: str | None = Query(None, alias="status", max_length=20),
    q: str = Query("", max_length=200),
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    get_project(db, ctx, project_id)
    query = select(BugReport).where(
        BugReport.workspace_id == ctx.workspace_id, BugReport.project_id == project_id
    )
    if status_:
        query = query.where(BugReport.status == status_)
    if q.strip():
        query = query.where(BugReport.title.ilike(f"%{q.strip()}%"))
    return [bug_out(b) for b in db.scalars(query.order_by(BugReport.created_at.desc()).limit(500))]


def _new(db: Session, ctx: WorkspaceContext, project_id: uuid.UUID, **fields: Any) -> BugReport:
    project = get_project(db, ctx, project_id, lock=True)
    n = db.scalar(select(func.count()).where(BugReport.project_id == project.id)) or 0
    if n >= 5000:
        raise HTTPException(status_code=409, detail="This project reached its bug report limit.")
    bug = BugReport(
        workspace_id=ctx.workspace_id,
        project_id=project.id,
        key=f"BUG-{project.next_bug}",
        created_by=ctx.user.id,
        **fields,
    )
    project.next_bug += 1
    db.add(bug)
    return bug


@router.post("", status_code=status.HTTP_201_CREATED)
def create_bug(
    project_id: uuid.UUID,
    body: BugIn,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    data = body.model_dump()
    data["steps_to_reproduce"] = [s.strip()[:500] for s in body.steps_to_reproduce if s.strip()]
    bug = _new(db, ctx, project_id, **data)
    db.commit()
    return bug_out(bug)


SEVERITY_BY_PRIORITY = {"critical": "critical", "high": "high", "medium": "medium", "low": "low"}


@router.post("/from-result", status_code=status.HTTP_201_CREATED)
def bug_from_result(
    project_id: uuid.UUID,
    body: FromResultIn,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    res = get_scoped(db, RunResult, body.result_id, ctx, "Result")
    run = db.get(Run, res.run_id)
    if run is None or run.project_id != project_id:
        raise HTTPException(status_code=404, detail="Result not found")
    if res.status in ("passed", "skipped"):
        raise HTTPException(
            status_code=422, detail="Bug reports can be created from failed, errored or timed-out results."
        )
    analysis = None
    if body.analysis_id:
        analysis = get_scoped(db, FailureAnalysis, body.analysis_id, ctx, "Analysis")
        if analysis.result_id != res.id:
            raise HTTPException(status_code=404, detail="Analysis not found")
    tc = db.get(TestCase, res.test_case_id) if res.test_case_id else None
    if tc is not None and tc.workspace_id != ctx.workspace_id:
        tc = None
    failed = next((s for s in res.step_log if s.get("index") == res.failed_step), None)
    steps = (
        analysis.reproduction_steps
        if analysis and analysis.reproduction_steps
        else [
            str(s.get("description") or s.get("detail") or s.get("action"))
            for s in res.step_log
            if s.get("index", 0) <= (res.failed_step or 10_000)
        ]
    )
    snap = run.environment_snapshot
    browser_line = next((line for line in run.runner_log if line.startswith(run.browser)), run.browser)
    env_text = "\n".join([
        f"Environment: {snap.get('name', '')}",
        f"Target: {'built-in Demo Shop' if snap.get('kind') == 'demo' else snap.get('base_url', '')}",
        f"Browser: {browser_line} (headless), viewport {snap.get('viewport_width')}x{snap.get('viewport_height')}",
        f"Run: {run.name} on {run.created_at.strftime('%Y-%m-%d %H:%M UTC')}",
        f"Final URL: {res.final_url or 'unknown'}",
    ])  # fmt: skip
    logs = [f"[{res.status}] {res.error_type}: {res.error_message}"]
    logs += [
        f"console.{c.get('type')}: {c.get('text')}"
        for c in res.console_log
        if c.get("type") in ("error", "pageerror", "warning")
    ][:20]
    logs += [f"blocked: {b}" for b in res.blocked_requests[:10]]
    severity = SEVERITY_BY_PRIORITY.get(tc.priority if tc else "medium", "medium")
    if res.error_type in ("browser_crash",) and severity in ("low", "medium"):
        severity = "high"
    bug = _new(
        db, ctx, project_id,
        result_id=res.id,
        title=(f"{res.case_key}: {analysis.summary}" if analysis and analysis.summary else f"{res.case_key} fails: {res.case_title}")[:200],
        description=(analysis.root_cause if analysis else "") or f"Automated test {res.case_key} “{res.case_title}” ended with status {res.status}.",
        steps_to_reproduce=[s[:500] for s in steps][:50],
        expected_behaviour=(tc.expected_result if tc and tc.expected_result else (failed or {}).get("description", "")) or "The test's assertions pass.",
        actual_behaviour=res.error_message[:5000] or res.status,
        environment=env_text,
        error_logs="\n".join(logs)[:20_000],
        screenshot_ids=[s["id"] for s in res.screenshots][:5],
        severity=severity,
        suggested_fix=analysis.suggested_fix if analysis else "",
        suggested_fix_is_hypothesis=True,
    )  # fmt: skip
    audit.record(
        db,
        "bug.created_from_result",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="bug",
        target_id=bug.id,
        ip_address=ctx.ip,
    )
    db.commit()
    return bug_out(bug)


@router.get("/{bug_id}")
def get_bug(
    project_id: uuid.UUID,
    bug_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return bug_out(_get(db, ctx, project_id, bug_id))


@router.patch("/{bug_id}")
def update_bug(
    project_id: uuid.UUID,
    bug_id: uuid.UUID,
    body: BugPatch,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    bug = _get(db, ctx, project_id, bug_id)
    for name, value in body.model_dump(exclude_none=True).items():
        if name == "steps_to_reproduce":
            value = [s.strip()[:500] for s in value if s.strip()]
        setattr(bug, name, value)
    db.commit()
    return bug_out(bug)


@router.delete("/{bug_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_bug(
    project_id: uuid.UUID,
    bug_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> None:
    db.delete(_get(db, ctx, project_id, bug_id))
    db.commit()


def _screenshots(db: Session, ctx: WorkspaceContext, bug: BugReport) -> list[tuple[str, Artifact]]:
    out = []
    for i, raw in enumerate(bug.screenshot_ids[:5], start=1):
        try:
            art = db.scalar(
                select(Artifact).where(
                    Artifact.id == uuid.UUID(raw), Artifact.workspace_id == ctx.workspace_id
                )
            )
        except ValueError:
            continue
        if art is not None:
            out.append(
                (
                    f"Screenshot {i} ({art.created_at.strftime('%Y-%m-%d %H:%M UTC')}, {art.size // 1024} KB)",
                    art,
                )
            )
    return out


@router.get("/{bug_id}/export")
def export_bug(
    project_id: uuid.UUID, bug_id: uuid.UUID, format: Literal["md", "pdf"] = "md",
    ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db),
) -> Response:  # fmt: skip
    bug = _get(db, ctx, project_id, bug_id)
    shots = _screenshots(db, ctx, bug)
    name = reports.safe_filename(f"{bug.key}-{bug.title}", format)
    if format == "md":
        body = reports.bug_markdown(bug, [label for label, _ in shots])
        return Response(
            body,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )
    images = []
    for label, art in shots:
        try:
            images.append((label, storage.read_artifact(art)))
        except storage.StorageError:
            continue
    return Response(
        reports.bug_pdf(bug, images),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
