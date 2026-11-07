"""Operator-only model-usage metadata and evidence-bound accounting decisions."""
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.services import model_accounting_repair as repair_service
from app.services import model_allocation as allocation
from app.services import model_reconciliation as usage
from app.services import model_usage_dispute as dispute

router = APIRouter(prefix="/v1/operator/model-usage", tags=["operator"])


@router.get("")
async def pending_usage(
    limit: int = Query(default=50, ge=1, le=100),
    after_id: str | None = Query(default=None, min_length=1, max_length=32),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        rows = await usage.pending(session, principal, limit=limit, after_id=after_id)
    except usage.UsageAccessError as exc:
        raise not_found() from exc
    return {"receipts": rows, "next_after_id": rows[-1]["id"] if len(rows) == limit else None}


@router.get("/{call_id}")
async def usage_record(
    call_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await usage.inspect(session, call_id, principal)
    except usage.UsageAccessError as exc:
        raise not_found() from exc


@router.post("/{call_id}/resolve")
async def resolve_usage(
    call_id: str,
    body: usage.ResolutionCommand,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        resolution = await usage.resolve(session, call_id, principal, body)
    except usage.UsageAccessError as exc:
        raise not_found() from exc
    except usage.UsageStateError as exc:
        raise Problem(409, "usage_state", str(exc)) from exc
    return usage.resolution_metadata(resolution)


@router.get("/{call_id}/observations")
async def late_usage_observations(
    call_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    after_id: str | None = Query(default=None, min_length=1, max_length=32),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        rows = await usage.observations(
            session, call_id, principal, limit=limit, after_id=after_id,
        )
    except usage.UsageAccessError as exc:
        raise not_found() from exc
    return {"observations": rows, "next_after_id": rows[-1]["id"] if len(rows) == limit else None}


@router.get("/{call_id}/allocation")
async def inspect_allocation(
    call_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await allocation.inspect(session, call_id, principal)
    except usage.UsageAccessError as exc:
        raise not_found() from exc
    except usage.UsageStateError as exc:
        raise Problem(409, "usage_allocation_state", str(exc)) from exc


@router.post("/{call_id}/allocation")
async def reconstruct_allocation(
    call_id: str,
    body: allocation.AllocationCommand,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        record = await allocation.reconstruct(session, call_id, principal, body)
    except usage.UsageAccessError as exc:
        raise not_found() from exc
    except usage.UsageStateError as exc:
        raise Problem(409, "usage_allocation_state", str(exc)) from exc
    return allocation.reconstruction_metadata(record)


@router.post("/{call_id}/repair-preview")
async def accounting_repair_preview(
    call_id: str,
    body: repair_service.ScopeCommand,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await repair_service.preview(session, call_id, principal, body)
    except usage.UsageAccessError as exc:
        raise not_found() from exc
    except usage.UsageStateError as exc:
        raise Problem(409, "accounting_repair_state", str(exc)) from exc


@router.post("/{call_id}/repair")
async def repair_accounting(
    call_id: str,
    body: repair_service.RepairCommand,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        record = await repair_service.repair(session, call_id, principal, body)
    except usage.UsageAccessError as exc:
        raise not_found() from exc
    except usage.UsageStateError as exc:
        raise Problem(409, "accounting_repair_state", str(exc)) from exc
    return repair_service.metadata(record)


@router.get("/{call_id}/repairs")
async def accounting_repair_history(
    call_id: str,
    limit: int = Query(default=25, ge=1, le=100),
    after_id: str | None = Query(default=None, min_length=1, max_length=32),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        rows = await repair_service.history(session, call_id, principal,
                                            limit=limit, after_id=after_id)
    except usage.UsageAccessError as exc:
        raise not_found() from exc
    return {"repairs": rows, "next_after_id": rows[-1]["id"] if len(rows) == limit else None}


@router.get("/{call_id}/dispute")
async def inspect_usage_dispute(
    call_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await dispute.inspect(session, call_id, principal)
    except usage.UsageAccessError as exc:
        raise not_found() from exc
    except usage.UsageStateError as exc:
        raise Problem(409, "usage_dispute_state", str(exc)) from exc


@router.post("/{call_id}/dispute")
async def review_usage_dispute(
    call_id: str,
    body: dispute.DisputeCommand,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        record = await dispute.review(session, call_id, principal, body)
        decision = dispute.metadata(record)
        current = await dispute.inspect(session, call_id, principal)
        return {"decision": decision, "current_state": current["source"]["receipt"]["state"],
                "allocation_state": current["source"]["receipt"]["allowance_status"]}
    except usage.UsageAccessError as exc:
        raise not_found() from exc
    except usage.UsageStateError as exc:
        raise Problem(409, "usage_dispute_state", str(exc)) from exc


@router.get("/{call_id}/dispute-history")
async def usage_dispute_history(
    call_id: str,
    limit: int = Query(default=25, ge=1, le=100),
    after_revision: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        rows = await dispute.history(session, call_id, principal,
                                      limit=limit, after_revision=after_revision)
    except usage.UsageAccessError as exc:
        raise not_found() from exc
    return {"decisions": rows,
            "next_after_revision": rows[-1]["revision"] if len(rows) == limit else None}
