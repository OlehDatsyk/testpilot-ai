"""Requirements and test generation (rule-based or AI). Generation returns editable drafts; nothing is saved
until the user saves the cases they want (POST .../cases/bulk)."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.ai.generation import generate_with_ai, generate_with_rules
from app.ai.providers import AIError, AINotConfigured
from app.config import get_settings
from app.db import get_db
from app.deps import WorkspaceContext, get_scoped, require_role, workspace_context
from app.models import Requirement, Role, TestCase
from app.ratelimit import enforce
from app.routers.projects import get_project
from app.schemas import requirement_out
from app.services import audit, usage

router = APIRouter(
    prefix="/api/workspaces/{workspace_id}/projects/{project_id}/requirements", tags=["requirements"]
)

Kind = Literal["user_story", "functional", "acceptance", "description"]
Priority = Literal["low", "medium", "high", "critical"]


class RequirementIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: Kind = "functional"
    body: str = Field(default="", max_length=20_000)
    acceptance_criteria: str = Field(default="", max_length=20_000)
    priority: Priority = "medium"


class RequirementPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    kind: Kind | None = None
    body: str | None = Field(default=None, max_length=20_000)
    acceptance_criteria: str | None = Field(default=None, max_length=20_000)
    priority: Priority | None = None


class GenerateIn(BaseModel):
    mode: Literal["rules", "ai"] = "rules"
    page_context: str = Field(default="", max_length=6000)


def _get(db: Session, ctx: WorkspaceContext, project_id: uuid.UUID, requirement_id: uuid.UUID) -> Requirement:
    req = get_scoped(db, Requirement, requirement_id, ctx, "Requirement")
    if req.project_id != project_id:
        raise HTTPException(status_code=404, detail="Requirement not found")
    return req


@router.get("")
def list_requirements(
    project_id: uuid.UUID,
    q: str = Query("", max_length=200),
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    get_project(db, ctx, project_id)
    query = select(Requirement).where(
        Requirement.workspace_id == ctx.workspace_id, Requirement.project_id == project_id
    )
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(
            or_(Requirement.title.ilike(like), Requirement.body.ilike(like), Requirement.key.ilike(like))
        )
    reqs = list(db.scalars(query.order_by(Requirement.created_at)))
    counts: dict[Any, int] = {
        row[0]: int(row[1])
        for row in db.execute(
            select(TestCase.requirement_id, func.count())
            .where(TestCase.project_id == project_id, TestCase.requirement_id.is_not(None))
            .group_by(TestCase.requirement_id)
        ).all()
    }
    return [requirement_out(r, int(counts.get(r.id, 0))) for r in reqs]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_requirement(
    project_id: uuid.UUID,
    body: RequirementIn,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, ctx, project_id, lock=True)
    req = Requirement(
        workspace_id=ctx.workspace_id, project_id=project.id, key=f"REQ-{project.next_requirement}",
        title=" ".join(body.title.split()), kind=body.kind, body=body.body.strip(),
        acceptance_criteria=body.acceptance_criteria.strip(), priority=body.priority, created_by=ctx.user.id,
    )  # fmt: skip
    project.next_requirement += 1
    db.add(req)
    db.commit()
    return requirement_out(req)


@router.get("/{requirement_id}")
def get_requirement(
    project_id: uuid.UUID,
    requirement_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    req = _get(db, ctx, project_id, requirement_id)
    n = db.scalar(select(func.count()).where(TestCase.requirement_id == req.id)) or 0
    return requirement_out(req, int(n))


@router.patch("/{requirement_id}")
def update_requirement(
    project_id: uuid.UUID, requirement_id: uuid.UUID, body: RequirementPatch,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)), db: Session = Depends(get_db),
) -> dict[str, Any]:  # fmt: skip
    req = _get(db, ctx, project_id, requirement_id)
    for name, value in body.model_dump(exclude_none=True).items():
        setattr(
            req,
            name,
            " ".join(value.split())
            if name == "title"
            else (value.strip() if isinstance(value, str) else value),
        )
    db.commit()
    return requirement_out(req)


@router.delete("/{requirement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_requirement(
    project_id: uuid.UUID,
    requirement_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> None:
    req = _get(db, ctx, project_id, requirement_id)
    db.delete(req)  # linked test cases keep existing; their link is cleared (ON DELETE SET NULL)
    db.commit()


@router.post("/{requirement_id}/generate")
def generate(
    project_id: uuid.UUID, requirement_id: uuid.UUID, body: GenerateIn, request: Request,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)), db: Session = Depends(get_db),
) -> dict[str, Any]:  # fmt: skip
    """Draft test cases for review. Nothing is stored and no test is marked as run."""
    req = _get(db, ctx, project_id, requirement_id)
    if body.mode == "rules":
        gen = generate_with_rules(req.title, req.body, req.acceptance_criteria, req.priority)
    else:
        if not ctx.workspace.ai_enabled:
            raise HTTPException(status_code=403, detail="AI features are switched off for this workspace.")
        enforce(request, "ai-generate", limit=10, window_seconds=60, subject=str(ctx.user.id))
        s = get_settings()
        usage.consume(db, ctx.workspace_id, "ai", s.ai_requests_per_day_per_workspace, "AI requests")
        db.commit()  # the request counts against the quota even if the provider fails
        try:
            gen = generate_with_ai(req.title, req.body, req.acceptance_criteria, body.page_context)
        except AINotConfigured as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except AIError as exc:
            raise HTTPException(status_code=503 if exc.retryable else 422, detail=exc.message) from exc
        audit.record(
            db, "ai.generate", workspace_id=ctx.workspace_id, user_id=ctx.user.id, target_type="requirement",
            target_id=req.id, details={"provider": gen.provider, "cases": len(gen.cases)}, ip_address=ctx.ip,
        )  # fmt: skip
        db.commit()
    return {
        "requirement_id": req.id,
        "source": gen.source,
        "provider": gen.provider,
        "model": gen.model,
        "warnings": gen.warnings,
        "notice": "Drafts only: review and edit before saving. Nothing has been executed.",
        "cases": [c.as_dict() for c in gen.cases],
    }
