"""Conflict screening endpoints (R24, docs/11 section 3, task 8.10).

Request bodies are parsed by hand so a validation failure never echoes submitted
party names: errors carry stable codes only. Party names never appear in a URL, a
log line or an error. Access failures are indistinguishable from missing resources.
"""
from __future__ import annotations

from typing import Any, TypeVar

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.screening import ConflictScreening
from app.services import screening as svc

router = APIRouter(tags=["conflict-screening"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PartyBody(_Body):
    name: str = Field(max_length=400)
    role: str = Field(max_length=32)


class PreviewBody(_Body):
    recipient_agent_id: str = Field(min_length=1, max_length=32)
    parties: list[PartyBody] = Field(max_length=svc.MAX_PARTIES)


class RequestBody(PreviewBody):
    client_request_id: str = Field(min_length=1, max_length=64)
    package_hash: str = Field(min_length=64, max_length=64)


class WithdrawBody(_Body):
    operation_id: str = Field(min_length=1, max_length=128)


class DecisionBody(_Body):
    operation_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=0, strict=True)
    decision: str = Field(max_length=32)
    reason_code: str | None = Field(default=None, max_length=48)
    valid_days: int | None = Field(default=None, strict=True)


T = TypeVar("T", bound=BaseModel)


async def _parse(request: Request, model: type[T]) -> T:
    try:
        return model.model_validate_json(await request.body())
    except ValidationError as exc:
        raise Problem(422, "invalid_request", "The request is not valid.") from exc


def _problem(exc: svc.ScreeningError) -> Problem:
    if isinstance(exc, svc.ScreeningAccessError):
        return not_found()
    if isinstance(exc, svc.ScreeningInputError):
        return Problem(422, "screening_input", "The screening request is not valid.")
    if isinstance(exc, svc.ScreeningStale):
        return Problem(409, "screening_stale", "Preview the package again before approving.")
    if isinstance(exc, svc.IllegalTransition):
        return Problem(409, "screening_state", "That change is not allowed in the current state.")
    return Problem(409, "screening_conflict", "The screening changed or the request id differs.")


def _parties(body: PreviewBody) -> list[dict[str, str]]:
    return [{"name": p.name, "role": p.role} for p in body.parties]


@router.post("/v1/inquiries/{matter_id}/conflict-screenings/preview")
async def preview_screening(
    matter_id: str, request: Request, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, PreviewBody)
    try:
        return await svc.preview(
            session, user_id=principal.user_id, matter_id=matter_id,
            recipient_agent_id=body.recipient_agent_id, parties=_parties(body))
    except svc.ScreeningError as exc:
        raise _problem(exc) from exc


@router.post("/v1/inquiries/{matter_id}/conflict-screenings")
async def request_screening(
    matter_id: str, request: Request, response: Response,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, RequestBody)
    try:
        s, replayed = await svc.request_screening(
            session, user_id=principal.user_id, matter_id=matter_id,
            recipient_agent_id=body.recipient_agent_id,
            client_request_id=body.client_request_id, package_hash=body.package_hash,
            parties=_parties(body))
        await session.commit()
    except svc.ScreeningError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    response.status_code = 200 if replayed else 201
    return {**await svc.client_view(session, user_id=principal.user_id, screening_id=s.id),
            "replayed": replayed}


@router.get("/v1/inquiries/{matter_id}/conflict-screenings")
async def matter_screenings(
    matter_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    from sqlalchemy import select

    rows = list((await session.execute(select(ConflictScreening.id).where(
        ConflictScreening.matter_id == matter_id,
        ConflictScreening.owner_user_id == principal.user_id,
    ).order_by(ConflictScreening.created_at.desc()).limit(50))).scalars())
    return {"screenings": [await svc.client_view(session, user_id=principal.user_id,
                                                 screening_id=i) for i in rows]}


@router.get("/v1/conflict-screenings/inbox")
async def screening_inbox(
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return {"screenings": await svc.inbox(session, user_id=principal.user_id, limit=limit)}


@router.get("/v1/conflict-screenings/{screening_id}")
async def get_screening(
    screening_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return {"role": "client", **await svc.client_view(
            session, user_id=principal.user_id, screening_id=screening_id)}
    except svc.ScreeningAccessError:
        pass
    try:
        return {"role": "screener", **await svc.screener_view(
            session, user_id=principal.user_id, screening_id=screening_id)}
    except svc.ScreeningError as exc:
        raise _problem(exc) from exc


@router.post("/v1/conflict-screenings/{screening_id}/withdraw")
async def withdraw_screening(
    screening_id: str, request: Request, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, WithdrawBody)
    try:
        await svc.withdraw(session, user_id=principal.user_id, screening_id=screening_id,
                           operation_id=body.operation_id)
        await session.commit()
    except svc.ScreeningError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return await svc.client_view(session, user_id=principal.user_id, screening_id=screening_id)


@router.post("/v1/conflict-screenings/{screening_id}/decisions")
async def decide_screening(
    screening_id: str, request: Request, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, DecisionBody)
    try:
        s = await svc.decide(
            session, user_id=principal.user_id, screening_id=screening_id,
            decision=body.decision, operation_id=body.operation_id,
            expected_revision=body.expected_revision, reason_code=body.reason_code,
            valid_days=body.valid_days)
        await session.commit()
    except svc.ScreeningError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {"id": s.id, "state": s.state, "revision": s.revision,
            "expires_at": s.expires_at.isoformat() if s.expires_at else None}
