"""Test case library: CRUD, duplication, search/filtering, bulk save of generated drafts, automation review,
code view and export."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import WorkspaceContext, get_scoped, require_role, workspace_context
from app.models import Project, Requirement, Role, TestCase
from app.routers.projects import get_project
from app.runner import codegen
from app.runner.dsl import AutomationError, dump_steps, parse_steps
from app.schemas import case_out
from app.services import audit, reports

router = APIRouter(prefix="/api/workspaces/{workspace_id}/projects/{project_id}/cases", tags=["cases"])

Priority = Literal["low", "medium", "high", "critical"]
Category = Literal[
    "functional", "positive", "negative", "boundary", "validation", "regression", "edge", "security", "ui"
]
Status = Literal["draft", "ready", "deprecated"]


class ManualStep(BaseModel):
    action: str = Field(max_length=1000)
    expected: str = Field(default="", max_length=1000)


class CaseIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=8000)
    preconditions: str = Field(default="", max_length=4000)
    steps: list[ManualStep] = Field(default_factory=list, max_length=50)
    expected_result: str = Field(default="", max_length=4000)
    priority: Priority = "medium"
    category: Category = "functional"
    tags: list[str] = Field(default_factory=list, max_length=10)
    status: Status = "draft"
    requirement_id: uuid.UUID | None = None
    automation: list[dict[str, Any]] | None = None

    @field_validator("tags")
    @classmethod
    def _tags(cls, tags: list[str]) -> list[str]:
        out: list[str] = []
        for t in tags:
            t = " ".join(str(t).split()).lower()[:30]
            if t and t not in out:
                out.append(t)
        return out


class CasePatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    preconditions: str | None = Field(default=None, max_length=4000)
    steps: list[ManualStep] | None = Field(default=None, max_length=50)
    expected_result: str | None = Field(default=None, max_length=4000)
    priority: Priority | None = None
    category: Category | None = None
    tags: list[str] | None = Field(default=None, max_length=10)
    status: Status | None = None
    requirement_id: uuid.UUID | None = None
    clear_requirement: bool = False
    automation: list[dict[str, Any]] | None = None
    clear_automation: bool = False

    @field_validator("tags")
    @classmethod
    def _tags(cls, tags: list[str] | None) -> list[str] | None:
        return None if tags is None else CaseIn._tags(tags)


class BulkIn(BaseModel):
    source: Literal["ai", "rules", "manual"] = "manual"
    requirement_id: uuid.UUID | None = None
    cases: list[CaseIn] = Field(min_length=1, max_length=50)


class IdsIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


def _get(db: Session, ctx: WorkspaceContext, project_id: uuid.UUID, case_id: uuid.UUID) -> TestCase:
    tc = get_scoped(db, TestCase, case_id, ctx, "Test case")
    if tc.project_id != project_id:
        raise HTTPException(status_code=404, detail="Test case not found")
    return tc


def _requirement(
    db: Session, ctx: WorkspaceContext, project_id: uuid.UUID, requirement_id: uuid.UUID | None
) -> Requirement | None:
    if requirement_id is None:
        return None
    req = db.scalar(
        select(Requirement).where(
            Requirement.id == requirement_id,
            Requirement.workspace_id == ctx.workspace_id,
            Requirement.project_id == project_id,
        )
    )
    if req is None:
        raise HTTPException(status_code=422, detail="The linked requirement does not exist in this project.")
    return req


def validate_automation(raw: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if raw is None:
        return None
    try:
        return dump_steps(parse_steps(raw, get_settings().max_steps_per_case))
    except AutomationError as exc:
        raise HTTPException(status_code=422, detail=f"Automation: {exc}") from exc


def _check_capacity(db: Session, project_id: uuid.UUID, adding: int) -> None:
    n = db.scalar(select(func.count()).where(TestCase.project_id == project_id)) or 0
    if n + adding > get_settings().max_cases_per_project:
        raise HTTPException(status_code=409, detail="This project reached its test case limit.")


def _new_case(
    project: Project,
    ctx: WorkspaceContext,
    body: CaseIn,
    source: str,
    reviewed: bool,
    requirement_id: uuid.UUID | None,
) -> TestCase:
    automation = validate_automation(body.automation)
    tc = TestCase(
        workspace_id=ctx.workspace_id, project_id=project.id, requirement_id=requirement_id,
        key=f"TC-{project.next_case}", title=" ".join(body.title.split()), description=body.description.strip(),
        preconditions=body.preconditions.strip(), steps=[s.model_dump() for s in body.steps if s.action.strip()],
        expected_result=body.expected_result.strip(), priority=body.priority, category=body.category, tags=body.tags,
        status=body.status if source == "manual" else "draft", source=source, automation=automation,
        automation_reviewed=bool(automation) and reviewed, automation_reviewed_by=ctx.user.id if automation and reviewed else None,
        created_by=ctx.user.id,
    )  # fmt: skip
    project.next_case += 1
    return tc


def _req_keys(db: Session, project_id: uuid.UUID) -> dict[Any, str]:
    rows = db.execute(
        select(Requirement.id, Requirement.key).where(Requirement.project_id == project_id)
    ).all()
    return {row[0]: row[1] for row in rows}


def _filtered(
    ctx: WorkspaceContext, project_id: uuid.UUID, q: str, status_: str | None, priority: str | None, category: str | None,
    tag: str | None, requirement_id: uuid.UUID | None, source: str | None, last_result: str | None, automated: bool | None,
) -> Any:  # fmt: skip
    query = select(TestCase).where(
        TestCase.workspace_id == ctx.workspace_id, TestCase.project_id == project_id
    )
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(
            or_(TestCase.title.ilike(like), TestCase.description.ilike(like), TestCase.key.ilike(like))
        )
    if status_:
        query = query.where(TestCase.status == status_)
    if priority:
        query = query.where(TestCase.priority == priority)
    if category:
        query = query.where(TestCase.category == category)
    if tag:
        query = query.where(TestCase.tags.contains([tag.lower()]))
    if requirement_id:
        query = query.where(TestCase.requirement_id == requirement_id)
    if source:
        query = query.where(TestCase.source == source)
    if last_result == "not_run":
        query = query.where(TestCase.last_result.is_(None))
    elif last_result:
        query = query.where(TestCase.last_result == last_result)
    if automated is True:
        query = query.where(TestCase.automation.is_not(None))
    elif automated is False:
        query = query.where(TestCase.automation.is_(None))
    return query


@router.get("")
def list_cases(
    project_id: uuid.UUID,
    q: str = Query("", max_length=200),
    status_: str | None = Query(None, alias="status", max_length=20),
    priority: str | None = Query(None, max_length=10),
    category: str | None = Query(None, max_length=20),
    tag: str | None = Query(None, max_length=30),
    requirement_id: uuid.UUID | None = None,
    source: str | None = Query(None, max_length=10),
    last_result: str | None = Query(None, max_length=20),
    automated: bool | None = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0, le=1_000_000),
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_project(db, ctx, project_id)
    query = _filtered(
        ctx, project_id, q, status_, priority, category, tag, requirement_id, source, last_result, automated
    )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(db.scalars(query.order_by(TestCase.created_at).limit(limit).offset(offset)))
    keys = _req_keys(db, project_id)
    tags = sorted(
        {
            t
            for (ts,) in db.execute(select(TestCase.tags).where(TestCase.project_id == project_id)).all()
            for t in ts
        }
    )
    return {
        "total": total,
        "items": [case_out(tc, keys.get(tc.requirement_id)) for tc in rows],
        "tags": tags[:200],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_case(
    project_id: uuid.UUID,
    body: CaseIn,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, ctx, project_id, lock=True)
    _check_capacity(db, project.id, 1)
    req = _requirement(db, ctx, project_id, body.requirement_id)
    tc = _new_case(project, ctx, body, "manual", reviewed=True, requirement_id=req.id if req else None)
    db.add(tc)
    db.commit()
    return case_out(tc, req.key if req else None)


@router.post("/bulk", status_code=status.HTTP_201_CREATED)
def bulk_create(
    project_id: uuid.UUID,
    body: BulkIn,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Save reviewed drafts. Generated automation still needs an explicit review before it can run."""
    project = get_project(db, ctx, project_id, lock=True)
    _check_capacity(db, project.id, len(body.cases))
    req = _requirement(db, ctx, project_id, body.requirement_id)
    created = []
    for item in body.cases:
        item_req = _requirement(db, ctx, project_id, item.requirement_id) if item.requirement_id else req
        tc = _new_case(
            project,
            ctx,
            item,
            body.source,
            reviewed=body.source == "manual",
            requirement_id=item_req.id if item_req else None,
        )
        db.add(tc)
        created.append((tc, item_req.key if item_req else None))
    audit.record(
        db,
        "cases.bulk_created",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="project",
        target_id=project.id,
        details={"count": len(created), "source": body.source},
        ip_address=ctx.ip,
    )
    db.commit()
    return [case_out(tc, key) for tc, key in created]


@router.post("/bulk-delete", status_code=status.HTTP_204_NO_CONTENT)
def bulk_delete(
    project_id: uuid.UUID,
    body: IdsIn,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> None:
    get_project(db, ctx, project_id)
    rows = db.scalars(
        select(TestCase).where(
            TestCase.id.in_(body.ids),
            TestCase.workspace_id == ctx.workspace_id,
            TestCase.project_id == project_id,
        )
    )
    for tc in rows:
        db.delete(tc)
    db.commit()


@router.get("/export")
def export_cases(
    project_id: uuid.UUID,
    format: Literal["csv", "json", "md", "py"] = "csv",
    ids: str = Query("", max_length=20_000),
    q: str = Query("", max_length=200),
    status_: str | None = Query(None, alias="status", max_length=20),
    priority: str | None = Query(None, max_length=10),
    category: str | None = Query(None, max_length=20),
    tag: str | None = Query(None, max_length=30),
    requirement_id: uuid.UUID | None = None,
    source: str | None = Query(None, max_length=10),
    last_result: str | None = Query(None, max_length=20),
    automated: bool | None = None,
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> Response:
    """Export the cases matching the same filters as the library (or an explicit list of ids)."""
    project = get_project(db, ctx, project_id)
    query = _filtered(
        ctx, project_id, q, status_, priority, category, tag, requirement_id, source, last_result, automated
    )
    if ids.strip():
        try:
            wanted = [uuid.UUID(x) for x in ids.split(",") if x.strip()][:2000]
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="ids must be comma-separated UUIDs") from exc
        query = query.where(TestCase.id.in_(wanted))
    cases = list(db.scalars(query.order_by(TestCase.created_at).limit(5000)))
    keys = _req_keys(db, project_id)
    name = reports.safe_filename(f"{project.name}-test-cases", format)
    if format == "csv":
        body, media = (
            reports.cases_csv([reports.case_row(tc, keys.get(tc.requirement_id, "")) for tc in cases]),
            "text/csv; charset=utf-8",
        )
    elif format == "json":
        body, media = reports.cases_json(cases, keys), "application/json"
    elif format == "md":
        body, media = reports.cases_markdown(cases, keys, project.name), "text/markdown; charset=utf-8"
    else:
        auto = []
        for tc in cases:
            if tc.automation:
                try:
                    auto.append((tc.key, tc.title, parse_steps(tc.automation, 500)))
                except AutomationError:
                    continue
        if not auto:
            raise HTTPException(
                status_code=422, detail="None of the selected test cases has automation to export."
            )
        name = reports.safe_filename(f"test_{project.name.lower()}", "py").replace("-", "_")
        body, media = codegen.render_file(auto, "", name), "text/x-python; charset=utf-8"
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/{case_id}")
def get_case(
    project_id: uuid.UUID,
    case_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tc = _get(db, ctx, project_id, case_id)
    return case_out(tc, _req_keys(db, project_id).get(tc.requirement_id))


@router.get("/{case_id}/code")
def case_code(
    project_id: uuid.UUID,
    case_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The Playwright test rendered from the case's steps, for review before running."""
    tc = _get(db, ctx, project_id, case_id)
    if not tc.automation:
        return {"code": "", "valid": False, "error": "This test case has no automation."}
    try:
        steps = parse_steps(tc.automation, get_settings().max_steps_per_case)
    except AutomationError as exc:
        return {"code": "", "valid": False, "error": str(exc)}
    return {
        "code": codegen.render_file(
            [(tc.key, tc.title, steps)], "", f"test_{tc.key.lower().replace('-', '_')}.py"
        ),
        "valid": True,
        "error": None,
    }


@router.patch("/{case_id}")
def update_case(
    project_id: uuid.UUID, case_id: uuid.UUID, body: CasePatch,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)), db: Session = Depends(get_db),
) -> dict[str, Any]:  # fmt: skip
    tc = _get(db, ctx, project_id, case_id)
    data = body.model_dump(
        exclude_none=True,
        exclude={"clear_requirement", "clear_automation", "automation", "requirement_id", "steps"},
    )
    for name, value in data.items():
        setattr(
            tc,
            name,
            " ".join(value.split())
            if name == "title"
            else (value.strip() if isinstance(value, str) else value),
        )
    if body.steps is not None:
        tc.steps = [s.model_dump() for s in body.steps if s.action.strip()]
    if body.clear_requirement:
        tc.requirement_id = None
    elif body.requirement_id is not None:
        tc.requirement_id = _requirement(db, ctx, project_id, body.requirement_id).id  # type: ignore[union-attr]
    if body.clear_automation:
        tc.automation, tc.automation_reviewed, tc.automation_reviewed_by = None, False, None
    elif body.automation is not None:
        # A person submitted these exact steps through the editor: that counts as their review.
        tc.automation = validate_automation(body.automation)
        tc.automation_reviewed, tc.automation_reviewed_by = True, ctx.user.id
    db.commit()
    return case_out(tc, _req_keys(db, project_id).get(tc.requirement_id))


class ReviewIn(BaseModel):
    approved: bool


@router.post("/{case_id}/review")
def review_automation(
    project_id: uuid.UUID, case_id: uuid.UUID, body: ReviewIn,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)), db: Session = Depends(get_db),
) -> dict[str, Any]:  # fmt: skip
    """Approve (or withdraw approval of) a case's automation. Only approved automation can run."""
    tc = _get(db, ctx, project_id, case_id)
    if not tc.automation:
        raise HTTPException(status_code=422, detail="This test case has no automation to review.")
    if body.approved:
        tc.automation = validate_automation(tc.automation)
    tc.automation_reviewed = body.approved
    tc.automation_reviewed_by = ctx.user.id if body.approved else None
    audit.record(
        db,
        "case.automation_reviewed",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="test_case",
        target_id=tc.id,
        details={"approved": body.approved},
        ip_address=ctx.ip,
    )
    db.commit()
    return case_out(tc, _req_keys(db, project_id).get(tc.requirement_id))


@router.post("/{case_id}/duplicate", status_code=status.HTTP_201_CREATED)
def duplicate_case(
    project_id: uuid.UUID,
    case_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, ctx, project_id, lock=True)
    _check_capacity(db, project.id, 1)
    src = _get(db, ctx, project_id, case_id)
    copy = TestCase(
        workspace_id=ctx.workspace_id, project_id=project.id, requirement_id=src.requirement_id, key=f"TC-{project.next_case}",
        title=(src.title + " (copy)")[:200], description=src.description, preconditions=src.preconditions,
        steps=list(src.steps), expected_result=src.expected_result, priority=src.priority, category=src.category,
        tags=list(src.tags), status="draft", source=src.source, automation=src.automation,
        automation_reviewed=src.automation_reviewed, automation_reviewed_by=src.automation_reviewed_by, created_by=ctx.user.id,
    )  # fmt: skip
    project.next_case += 1
    db.add(copy)
    db.commit()
    return case_out(copy, _req_keys(db, project_id).get(copy.requirement_id))


@router.delete("/{case_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_case(
    project_id: uuid.UUID,
    case_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> None:
    tc = _get(db, ctx, project_id, case_id)
    db.delete(tc)  # run history keeps its snapshot (result.test_case_id is set to NULL)
    db.commit()
