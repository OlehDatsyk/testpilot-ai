"""Test environments and target authorisation. Managing environments needs the Admin role: an environment
decides which site TestPilot's browser may open on the workspace's behalf."""

from __future__ import annotations

import ipaddress
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import netguard
from app.config import get_settings
from app.db import get_db
from app.deps import WorkspaceContext, get_scoped, require_role, workspace_context
from app.models import Environment, Role
from app.ratelimit import enforce
from app.routers.projects import get_project
from app.schemas import environment_out
from app.services import audit, environments

router = APIRouter(
    prefix="/api/workspaces/{workspace_id}/projects/{project_id}/environments", tags=["environments"]
)


class VariableIn(BaseModel):
    name: str = Field(max_length=41)
    value: str = Field(default="", max_length=1000)
    secret: bool = False


class EnvironmentIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["url", "demo"] = "url"
    base_url: str = Field(default="", max_length=500)
    extra_hosts: list[str] = Field(default_factory=list, max_length=10)
    browser: str = "chromium"
    viewport_width: int = Field(default=1280, ge=320, le=3840)
    viewport_height: int = Field(default=720, ge=320, le=2160)
    step_timeout_ms: int = Field(default=10_000, ge=500, le=60_000)
    test_timeout_seconds: int = Field(default=60, ge=5, le=600)
    variables: list[VariableIn] = Field(default_factory=list, max_length=50)


class EnvironmentPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    base_url: str | None = Field(default=None, max_length=500)
    extra_hosts: list[str] | None = Field(default=None, max_length=10)
    browser: str | None = None
    viewport_width: int | None = Field(default=None, ge=320, le=3840)
    viewport_height: int | None = Field(default=None, ge=320, le=2160)
    step_timeout_ms: int | None = Field(default=None, ge=500, le=60_000)
    test_timeout_seconds: int | None = Field(default=None, ge=5, le=600)
    variables: list[VariableIn] | None = Field(default=None, max_length=50)


class VerifyIn(BaseModel):
    method: Literal["well_known", "allowlist"] = "well_known"


def _get(db: Session, ctx: WorkspaceContext, project_id: uuid.UUID, env_id: uuid.UUID) -> Environment:
    env = get_scoped(db, Environment, env_id, ctx, "Environment")
    if env.project_id != project_id:
        raise HTTPException(status_code=404, detail="Environment not found")
    return env


def _out(env: Environment) -> dict[str, Any]:
    return environment_out(env, environments.public_variables(env), environments.is_verified(env))


def _check_browser(browser: str) -> str:
    browser = browser.lower()
    if browser not in get_settings().browsers:
        raise HTTPException(
            status_code=422,
            detail=f"Browser '{browser}' is not available on this server. Available: {', '.join(get_settings().browsers)}.",
        )
    return browser


def _check_url(url: str) -> str:
    try:
        target = netguard.parse_url(url)
    except netguard.TargetError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _refuse_blocked_literal(target.host)
    return target.url.rstrip("/") if target.url.count("/") > 2 else target.url


def _refuse_blocked_literal(host: str) -> None:
    """Refuse IP-literal hosts that could never be tested (metadata, private without an allowlist entry).

    Host names are resolved, and every answer checked, when the site is verified and again before each run.
    """
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return
    reason = netguard.blocked_reason(host, netguard.private_allowed(host))
    if reason:
        raise HTTPException(status_code=422, detail=f"{host} is {reason}, which cannot be tested from here.")


def _check_hosts(hosts: list[str]) -> list[str]:
    out = []
    for h in hosts:
        if not h.strip():
            continue
        try:
            host = netguard.normalise_host(h)
        except netguard.TargetError as exc:
            raise HTTPException(status_code=422, detail=f"Extra host '{h[:60]}': {exc}") from exc
        _refuse_blocked_literal(host)
        out.append(host)
    return list(dict.fromkeys(out))


@router.get("")
def list_environments(
    project_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    get_project(db, ctx, project_id)
    envs = db.scalars(
        select(Environment)
        .where(Environment.workspace_id == ctx.workspace_id, Environment.project_id == project_id)
        .order_by(Environment.created_at)
    )
    return [_out(e) for e in envs]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_environment(
    project_id: uuid.UUID,
    body: EnvironmentIn,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, ctx, project_id)
    env = Environment(
        workspace_id=ctx.workspace_id, project_id=project.id, name=" ".join(body.name.split()), kind=body.kind,
        base_url="" if body.kind == "demo" else _check_url(body.base_url), extra_hosts=[] if body.kind == "demo" else _check_hosts(body.extra_hosts),
        browser=_check_browser(body.browser), viewport_width=body.viewport_width, viewport_height=body.viewport_height,
        step_timeout_ms=body.step_timeout_ms, test_timeout_seconds=body.test_timeout_seconds,
    )  # fmt: skip
    try:
        env.variables = environments.merge_variables(env, [v.model_dump() for v in body.variables])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if body.kind == "demo":
        environments.verify(env, ctx.workspace, "demo")
    db.add(env)
    db.flush()
    audit.record(
        db,
        "environment.created",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="environment",
        target_id=env.id,
        details={"kind": env.kind, "base_url": env.base_url},
        ip_address=ctx.ip,
    )
    db.commit()
    return _out(env)


@router.get("/{env_id}")
def get_environment(
    project_id: uuid.UUID,
    env_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _out(_get(db, ctx, project_id, env_id))


@router.patch("/{env_id}")
def update_environment(
    project_id: uuid.UUID, env_id: uuid.UUID, body: EnvironmentPatch,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)), db: Session = Depends(get_db),
) -> dict[str, Any]:  # fmt: skip
    env = _get(db, ctx, project_id, env_id)
    if body.name is not None:
        env.name = " ".join(body.name.split())
    if body.base_url is not None and env.kind == "url":
        new_url = _check_url(body.base_url)
        if netguard.parse_url(new_url).host != (env.verified_host or ""):
            environments.clear_verification(env)  # authorisation is bound to the host
        env.base_url = new_url
    if body.extra_hosts is not None and env.kind == "url":
        env.extra_hosts = _check_hosts(body.extra_hosts)
    if body.browser is not None:
        env.browser = _check_browser(body.browser)
    for name in ("viewport_width", "viewport_height", "step_timeout_ms", "test_timeout_seconds"):
        value = getattr(body, name)
        if value is not None:
            setattr(env, name, value)
    if body.variables is not None:
        try:
            env.variables = environments.merge_variables(env, [v.model_dump() for v in body.variables])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    audit.record(
        db,
        "environment.updated",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="environment",
        target_id=env.id,
        details={"base_url": env.base_url},
        ip_address=ctx.ip,
    )
    db.commit()
    return _out(env)


@router.get("/{env_id}/verification")
def verification_instructions(
    project_id: uuid.UUID,
    env_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    env = _get(db, ctx, project_id, env_id)
    origin = ""
    if env.kind == "url":
        try:
            origin = netguard.parse_url(env.base_url).origin
        except netguard.TargetError:
            origin = ""
    host = netguard.parse_url(env.base_url).host if origin else ""
    return {
        "url": origin + environments.WELL_KNOWN_PATH if origin else None,
        "content": f"testpilot-verification={ctx.workspace.verification_token}",
        "allowlisted": bool(host) and host in get_settings().allowlisted_hosts,
        "verified": environments.is_verified(env),
    }


@router.post("/{env_id}/verify")
def verify_environment(
    project_id: uuid.UUID, env_id: uuid.UUID, body: VerifyIn, request: Request,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)), db: Session = Depends(get_db),
) -> dict[str, Any]:  # fmt: skip
    enforce(request, "verify-target", limit=10, window_seconds=600, subject=str(ctx.workspace_id))
    env = _get(db, ctx, project_id, env_id)
    try:
        message = environments.verify(env, ctx.workspace, "demo" if env.kind == "demo" else body.method)
    except environments.VerificationError as exc:
        audit.record(
            db,
            "environment.verification_failed",
            workspace_id=ctx.workspace_id,
            user_id=ctx.user.id,
            target_type="environment",
            target_id=env.id,
            details={"reason": str(exc)[:300]},
            ip_address=ctx.ip,
        )
        db.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    audit.record(
        db,
        "environment.verified",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="environment",
        target_id=env.id,
        details={"host": env.verified_host, "method": env.verification_method},
        ip_address=ctx.ip,
    )
    db.commit()
    return {"message": message, "environment": _out(env)}


@router.delete("/{env_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_environment(
    project_id: uuid.UUID,
    env_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_role(Role.ADMIN)),
    db: Session = Depends(get_db),
) -> None:
    env = _get(db, ctx, project_id, env_id)
    audit.record(
        db,
        "environment.deleted",
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        target_type="environment",
        target_id=env.id,
        ip_address=ctx.ip,
    )
    db.delete(env)
    db.commit()
