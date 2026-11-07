"""Private sender resource budgets, separate from mandates and legal delegation."""

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.services import budget_policy
from app.services import message_budget as budgets

router = APIRouter(prefix="/v1", tags=["message-budget"])


async def _view(session: AsyncSession, actor: Principal, org: str | None) -> dict[str, Any]:
    try:
        return await budgets.inspect(session, actor, organisation_id=org)
    except budget_policy.BudgetPolicyAccessError as exc:
        raise not_found() from exc
    except budgets.MessagePolicyConflict as exc:
        raise Problem(409, "message_budget_policy", str(exc)) from exc


async def _save(
    session: AsyncSession, actor: Principal, org: str | None, command: budgets.MessageBudgetCommand
) -> dict[str, Any]:
    try:
        saved = await budgets.save(session, actor, command, organisation_id=org)
        return {"saved_policy": saved, "current": await _view(session, actor, org)}
    except budget_policy.BudgetPolicyAccessError as exc:
        raise not_found() from exc
    except budgets.MessagePolicyConflict as exc:
        raise Problem(409, "message_budget_policy", str(exc)) from exc


async def _history(
    session: AsyncSession, actor: Principal, org: str | None, after: int, limit: int
) -> dict[str, Any]:
    try:
        rows = await budgets.history(
            session, actor, organisation_id=org, after_revision=after, limit=limit
        )
    except budget_policy.BudgetPolicyAccessError as exc:
        raise not_found() from exc
    except budgets.MessagePolicyConflict as exc:
        raise Problem(409, "message_budget_policy", str(exc)) from exc
    return {
        "versions": rows,
        "next_after_revision": rows[-1]["revision"] if len(rows) == limit else None,
    }


@router.get("/message-budget")
async def own_budget(
    actor: Principal = Depends(get_principal), session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    return await _view(session, actor, None)


@router.put("/message-budget")
async def set_own_budget(
    body: budgets.MessageBudgetCommand,
    actor: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _save(session, actor, None, body)


@router.get("/message-budget/versions")
async def own_versions(
    after_revision: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    actor: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _history(session, actor, None, after_revision, limit)


@router.get("/organisations/{organisation_id}/message-budget")
async def org_budget(
    organisation_id: str,
    actor: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _view(session, actor, organisation_id)


@router.put("/organisations/{organisation_id}/message-budget")
async def set_org_budget(
    organisation_id: str,
    body: budgets.MessageBudgetCommand,
    actor: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _save(session, actor, organisation_id, body)


@router.get("/organisations/{organisation_id}/message-budget/versions")
async def org_versions(
    organisation_id: str,
    after_revision: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    actor: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _history(session, actor, organisation_id, after_revision, limit)
