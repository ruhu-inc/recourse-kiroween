"""Professional-owned immutable delegation/workflow proposals, task 6.6."""
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.services import delegation_service as delegation
from app.services.delegation_contract import SaveDelegationDraft

router = APIRouter(prefix="/v1/agents/configs", tags=["professional"])


@router.post("/{config_id}/delegation", status_code=201)
async def save_delegation(
    config_id: str,
    body: SaveDelegationDraft,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        record = await delegation.save(
            session, config_id=config_id, user_id=principal.user_id, command=body,
        )
        return await delegation.inspect(
            session, config_id=config_id, user_id=principal.user_id, version=record.version,
        )
    except delegation.DelegationAccessError as exc:
        raise not_found() from exc
    except delegation.DelegationConflictError as exc:
        raise Problem(409, "delegation_state", str(exc)) from exc


@router.get("/{config_id}/delegation")
async def inspect_delegation(
    config_id: str,
    version: int | None = Query(default=None, ge=1),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await delegation.inspect(
            session, config_id=config_id, user_id=principal.user_id, version=version,
        )
    except delegation.DelegationAccessError as exc:
        raise not_found() from exc
    except delegation.DelegationConflictError as exc:
        raise Problem(409, "delegation_state", str(exc)) from exc
