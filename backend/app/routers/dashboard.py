"""Execution dashboard. Every figure is computed from stored run results; nothing is estimated."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Date, case, cast, func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import WorkspaceContext, workspace_context
from app.models import BugReport, Project, Run, RunResult, TestCase
from app.routers.projects import get_project
from app.schemas import run_out

router = APIRouter(prefix="/api/workspaces/{workspace_id}/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(
    project_id: uuid.UUID | None = None,
    days: int = Query(30, ge=1, le=365),
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if project_id:
        get_project(db, ctx, project_id)
    since = datetime.now(UTC) - timedelta(days=days)

    def scoped(query: Any, model: Any) -> Any:
        query = query.where(model.workspace_id == ctx.workspace_id)
        return query.where(model.project_id == project_id) if project_id else query

    case_stats = db.execute(
        scoped(
            select(
                func.count(),
                func.count(TestCase.automation),
                func.sum(case((TestCase.last_result == "passed", 1), else_=0)),
                func.sum(case((TestCase.last_result.in_(["failed", "error", "timed_out"]), 1), else_=0)),
                func.sum(case((TestCase.last_result.is_(None), 1), else_=0)),
            ),
            TestCase,
        )
    ).one()
    results_q = (
        select(RunResult.status, func.count(), func.avg(RunResult.duration_ms))
        .join(Run, Run.id == RunResult.run_id)
        .where(RunResult.workspace_id == ctx.workspace_id, RunResult.created_at >= since)
    )
    if project_id:
        results_q = results_q.where(Run.project_id == project_id)
    by_status = {
        status: (int(n), float(avg or 0))
        for status, n, avg in db.execute(results_q.group_by(RunResult.status)).all()
    }
    passed = by_status.get("passed", (0, 0))[0]
    failed = by_status.get("failed", (0, 0))[0]
    errored = by_status.get("error", (0, 0))[0] + by_status.get("timed_out", (0, 0))[0]
    skipped = by_status.get("skipped", (0, 0))[0]
    executed = passed + failed + errored
    total_n = sum(n for n, _ in by_status.values())
    avg_test = (sum(n * avg for n, avg in by_status.values() if True) / total_n) if total_n else None

    runs_q = scoped(select(func.count(), func.avg(Run.duration_ms)), Run).where(
        Run.created_at >= since, Run.finished_at.is_not(None)
    )
    run_count, avg_run = db.execute(runs_q).one()

    day = cast(RunResult.created_at, Date)
    trend_q = (
        select(
            day,
            func.sum(case((RunResult.status == "passed", 1), else_=0)),
            func.sum(case((RunResult.status == "failed", 1), else_=0)),
            func.sum(case((RunResult.status.in_(["error", "timed_out"]), 1), else_=0)),
        )
        .join(Run, Run.id == RunResult.run_id)
        .where(
            RunResult.workspace_id == ctx.workspace_id,
            RunResult.created_at >= datetime.now(UTC) - timedelta(days=14),
        )
        .group_by(day)
        .order_by(day)
    )
    if project_id:
        trend_q = trend_q.where(Run.project_id == project_id)
    trend_rows = {
        d.isoformat(): (int(p or 0), int(f or 0), int(e or 0)) for d, p, f, e in db.execute(trend_q).all()
    }
    today = datetime.now(UTC).date()
    trend = []
    for i in range(13, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        p, f, e = trend_rows.get(d, (0, 0, 0))
        trend.append({"date": d, "passed": p, "failed": f, "errored": e})

    top_q = (
        select(RunResult.case_key, RunResult.case_title, func.count())
        .join(Run, Run.id == RunResult.run_id)
        .where(
            RunResult.workspace_id == ctx.workspace_id,
            RunResult.created_at >= since,
            RunResult.status.in_(["failed", "error", "timed_out"]),
        )
        .group_by(RunResult.case_key, RunResult.case_title)
        .order_by(func.count().desc())
        .limit(5)
    )
    if project_id:
        top_q = top_q.where(Run.project_id == project_id)
    recent = db.scalars(scoped(select(Run), Run).order_by(Run.created_at.desc()).limit(8))
    open_bugs = (
        db.scalar(
            scoped(select(func.count()), BugReport).where(BugReport.status.in_(["open", "in_progress"]))
        )
        or 0
    )
    names: dict[uuid.UUID, str] = {
        row[0]: row[1]
        for row in db.execute(
            select(Project.id, Project.name).where(Project.workspace_id == ctx.workspace_id)
        ).all()
    }
    return {
        "window_days": days,
        "cases": {
            "total": int(case_stats[0] or 0),
            "automated": int(case_stats[1] or 0),
            "last_passed": int(case_stats[2] or 0),
            "last_failed": int(case_stats[3] or 0),
            "never_run": int(case_stats[4] or 0),
        },
        "results": {
            "total": total_n,
            "passed": passed,
            "failed": failed,
            "errored": errored,
            "skipped": skipped,
            "pass_rate": round(passed / executed * 100, 1) if executed else None,
            "avg_test_ms": round(avg_test) if avg_test is not None else None,
        },
        "runs": {
            "count": int(run_count or 0),
            "avg_duration_ms": round(float(avg_run)) if avg_run is not None else None,
        },
        "open_bugs": int(open_bugs),
        "trend": trend,
        "top_failures": [{"key": k, "title": t, "failures": int(n)} for k, t, n in db.execute(top_q).all()],
        "recent_runs": [
            {**run_out(r), "project_id": r.project_id, "project_name": names.get(r.project_id, "")}
            for r in recent
        ],
    }
