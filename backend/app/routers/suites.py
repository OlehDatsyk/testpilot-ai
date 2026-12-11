"""Test suites: named, ordered sets of test cases."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import WorkspaceContext, get_scoped, require_role, workspace_context
from app.models import Role, SuiteCase, TestCase, TestSuite
from app.routers.projects import get_project
from app.schemas import suite_out

router = APIRouter(prefix="/api/workspaces/{workspace_id}/projects/{project_id}/suites", tags=["suites"])


class SuiteIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)
    case_ids: list[uuid.UUID] = Field(default_factory=list, max_length=1000)


class SuitePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    case_ids: list[uuid.UUID] | None = Field(default=None, max_length=1000)


def _case_ids(db: Session, suite_id: uuid.UUID) -> list[uuid.UUID]:
    return list(
        db.scalars(
            select(SuiteCase.test_case_id).where(SuiteCase.suite_id == suite_id).order_by(SuiteCase.position)
        )
    )


def get_suite(db: Session, ctx: WorkspaceContext, project_id: uuid.UUID, suite_id: uuid.UUID) -> TestSuite:
    suite = get_scoped(db, TestSuite, suite_id, ctx, "Suite")
    if suite.project_id != project_id:
        raise HTTPException(status_code=404, detail="Suite not found")
    return suite


def _set_cases(db: Session, ctx: WorkspaceContext, suite: TestSuite, case_ids: list[uuid.UUID]) -> None:
    ordered = list(dict.fromkeys(case_ids))
    if ordered:
        found = set(
            db.scalars(
                select(TestCase.id).where(
                    TestCase.id.in_(ordered),
                    TestCase.workspace_id == ctx.workspace_id,
                    TestCase.project_id == suite.project_id,
                )
            )
        )
        missing = [str(i) for i in ordered if i not in found]
        if missing:
            raise HTTPException(status_code=422, detail="Some test cases do not exist in this project.")
    db.execute(delete(SuiteCase).where(SuiteCase.suite_id == suite.id))
    for pos, cid in enumerate(ordered):
        db.add(SuiteCase(workspace_id=ctx.workspace_id, suite_id=suite.id, test_case_id=cid, position=pos))


@router.get("")
def list_suites(
    project_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    get_project(db, ctx, project_id)
    suites = list(
        db.scalars(
            select(TestSuite)
            .where(TestSuite.workspace_id == ctx.workspace_id, TestSuite.project_id == project_id)
            .order_by(TestSuite.created_at)
        )
    )
    return [suite_out(s, _case_ids(db, s.id)) for s in suites]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_suite(
    project_id: uuid.UUID,
    body: SuiteIn,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, ctx, project_id)
    suite = TestSuite(
        workspace_id=ctx.workspace_id,
        project_id=project.id,
        name=" ".join(body.name.split()),
        description=body.description.strip(),
    )
    db.add(suite)
    db.flush()
    _set_cases(db, ctx, suite, body.case_ids)
    db.commit()
    return suite_out(suite, _case_ids(db, suite.id))


@router.get("/{suite_id}")
def get_suite_route(
    project_id: uuid.UUID,
    suite_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    suite = get_suite(db, ctx, project_id, suite_id)
    return suite_out(suite, _case_ids(db, suite.id))


@router.patch("/{suite_id}")
def update_suite(
    project_id: uuid.UUID, suite_id: uuid.UUID, body: SuitePatch,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)), db: Session = Depends(get_db),
) -> dict[str, Any]:  # fmt: skip
    suite = get_suite(db, ctx, project_id, suite_id)
    if body.name is not None:
        suite.name = " ".join(body.name.split())
    if body.description is not None:
        suite.description = body.description.strip()
    if body.case_ids is not None:
        _set_cases(db, ctx, suite, body.case_ids)
    db.commit()
    return suite_out(suite, _case_ids(db, suite.id))


@router.delete("/{suite_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_suite(
    project_id: uuid.UUID,
    suite_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.MEMBER)),
    db: Session = Depends(get_db),
) -> None:
    suite = get_suite(db, ctx, project_id, suite_id)
    db.delete(suite)
    db.commit()
