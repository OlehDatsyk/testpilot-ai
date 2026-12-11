"""Projects (and the sample Demo Shop project)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import WorkspaceContext, get_scoped, require_role, workspace_context
from app.models import BugReport, Environment, Project, Requirement, Role, Run, TestCase, TestSuite
from app.ratelimit import enforce
from app.schemas import project_out
from app.services import audit
from app.services.demo import create_demo_project
from app.services.storage import delete_files, file_keys

router = APIRouter(prefix="/api/workspaces/{workspace_id}/projects", tags=["projects"])


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)


def get_project(db: Session, ctx: WorkspaceContext, project_id: uuid.UUID, lock: bool = False) -> Project:
    if lock:
        project = db.scalar(
            select(Project)
            .where(Project.id == project_id, Project.workspace_id == ctx.workspace_id)
            .with_for_update()
        )
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return project
    return get_scoped(db, Project, project_id, ctx, "Project")


def _counts(db: Session, project_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    out: dict[uuid.UUID, dict[str, int]] = {pid: {} for pid in project_ids}
    for model, name in (
        (Requirement, "requirements"),
        (TestCase, "cases"),
        (TestSuite, "suites"),
        (Run, "runs"),
        (BugReport, "bugs"),
        (Environment, "environments"),
    ):
        rows = db.execute(
            select(model.project_id, func.count())
            .where(model.project_id.in_(project_ids))
            .group_by(model.project_id)
        ).all()
        for pid, n in rows:
            out[pid][name] = int(n)
    return out


@router.get("")
def list_projects(
    ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    projects = list(
        db.scalars(
            select(Project).where(Project.workspace_id == ctx.workspace_id).order_by(Project.created_at)
        )
    )
    counts = _counts(db, [p.id for p in projects]) if projects else {}
    return [project_out(p, counts.get(p.id)) for p in projects]


def _check_limit(db: Session, ctx: WorkspaceContext) -> None:
    n = db.scalar(select(func.count()).where(Project.workspace_id == ctx.workspace_id)) or 0
    if n >= get_settings().max_projects_per_workspace:
        raise HTTPException(status_code=409, detail="This workspace reached its project limit.")


@router.post("", status_code=status.HTTP_201_CREATED)
def create_project(
    body: ProjectIn, ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)), db: Session = Depends(get_db)
) -> dict[str, Any]:
    _check_limit(db, ctx)
    project = Project(
        workspace_id=ctx.workspace_id,
        name=" ".join(body.name.split()),
        description=body.description.strip(),
        created_by=ctx.user.id,
    )
    db.add(project)
    db.flush()
    audit.record(
        db,
        "project.created",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="project",
        target_id=project.id,
        ip_address=ctx.ip,
    )
    db.commit()
    return project_out(project)


@router.post("/demo", status_code=status.HTTP_201_CREATED)
def create_demo(
    request: Request,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    enforce(request, "demo-project", limit=10, window_seconds=3600, subject=str(ctx.workspace_id))
    _check_limit(db, ctx)
    project = create_demo_project(db, ctx.workspace_id, ctx.user.id)
    audit.record(
        db,
        "project.demo_created",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="project",
        target_id=project.id,
        ip_address=ctx.ip,
    )
    db.commit()
    return project_out(project, _counts(db, [project.id]).get(project.id))


@router.get("/{project_id}")
def get_project_route(
    project_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> dict[str, Any]:
    project = get_project(db, ctx, project_id)
    return project_out(project, _counts(db, [project.id]).get(project.id))


@router.patch("/{project_id}")
def update_project(
    project_id: uuid.UUID,
    body: ProjectPatch,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, ctx, project_id)
    if body.name is not None:
        project.name = " ".join(body.name.split())
    if body.description is not None:
        project.description = body.description.strip()
    db.commit()
    return project_out(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> None:
    project = get_project(db, ctx, project_id)
    keys: list[str] = []
    for run_id in db.scalars(select(Run.id).where(Run.project_id == project.id)):
        keys += file_keys(db, run_id=run_id)
    audit.record(
        db,
        "project.deleted",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="project",
        target_id=project.id,
        details={"name": project.name},
        ip_address=ctx.ip,
    )
    db.delete(project)
    db.commit()
    delete_files(keys)
