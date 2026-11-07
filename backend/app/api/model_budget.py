"""Private owner resource limits; no client-payment or task-authority grant."""

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.services import budget_policy

router = APIRouter(prefix="/v1", tags=["model-budget"])


async def _view(
    session: AsyncSession, principal: Principal, organisation_id: str | None
) -> dict[str, Any]:
    try:
        return await budget_policy.inspect(session, principal, organisation_id=organisation_id)
    except budget_policy.BudgetPolicyAccessError as exc:
        raise not_found() from exc
    except budget_policy.BudgetPolicyConflict as exc:
        raise Problem(409, "model_budget_policy", str(exc)) from exc


async def _save(
    session: AsyncSession,
    principal: Principal,
    body: budget_policy.BudgetCommand,
    organisation_id: str | None,
) -> dict[str, Any]:
    try:
        record = await budget_policy.save(session, principal, body, organisation_id=organisation_id)
        saved = budget_policy.metadata(record)
        return {"saved_policy": saved, "current": await _view(session, principal, organisation_id)}
    except budget_policy.BudgetPolicyAccessError as exc:
        raise not_found() from exc
    except budget_policy.BudgetPolicyConflict as exc:
        raise Problem(409, "model_budget_policy", str(exc)) from exc


async def _history(
    session: AsyncSession,
    principal: Principal,
    organisation_id: str | None,
    after_revision: int,
    limit: int,
) -> dict[str, Any]:
    try:
        rows = await budget_policy.history(
            session,
            principal,
            organisation_id=organisation_id,
            after_revision=after_revision,
            limit=limit,
        )
    except budget_policy.BudgetPolicyAccessError as exc:
        raise not_found() from exc
    except budget_policy.BudgetPolicyConflict as exc:
        raise Problem(409, "model_budget_policy", str(exc)) from exc
    return {
        "versions": rows,
        "next_after_revision": rows[-1]["revision"] if len(rows) == limit else None,
    }


@router.get("/model-budget")
async def own_budget(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _view(session, principal, None)


@router.put("/model-budget")
async def update_own_budget(
    body: budget_policy.BudgetCommand,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _save(session, principal, body, None)


@router.get("/model-budget/versions")
async def own_budget_versions(
    after_revision: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _history(session, principal, None, after_revision, limit)


@router.get("/organisations/{organisation_id}/model-budget")
async def organisation_budget(
    organisation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _view(session, principal, organisation_id)


@router.put("/organisations/{organisation_id}/model-budget")
async def update_organisation_budget(
    organisation_id: str,
    body: budget_policy.BudgetCommand,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _save(session, principal, body, organisation_id)


@router.get("/organisations/{organisation_id}/model-budget/versions")
async def organisation_budget_versions(
    organisation_id: str,
    after_revision: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _history(session, principal, organisation_id, after_revision, limit)
