"""Lawyer-to-lawyer matter referral endpoints (FR13 P1).

Request bodies are parsed explicitly so validation errors never echo private
client facts or narratives. Access failures map strictly to HTTP 404.
"""
from __future__ import annotations

from typing import Any, Literal, TypeVar

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.services import referrals as svc

router = APIRouter(prefix="/v1/referrals", tags=["referrals"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateReferralBody(_Body):
    referring_profile_id: str = Field(min_length=32, max_length=32)
    receiving_profile_id: str = Field(min_length=32, max_length=32)
    matter_id: str = Field(min_length=32, max_length=32)
    fact_keys: list[str] = Field(default_factory=list, max_length=50)
    summary: str = Field(min_length=1, max_length=2000)
    reason: str = Field(min_length=1, max_length=256)
    idempotency_key: str = Field(min_length=1, max_length=128)
    save_as_draft: bool = False


class ClientApproveBody(_Body):
    package_hash: str = Field(min_length=64, max_length=64)
    expected_revision: int = Field(ge=1, strict=True)
    operation_id: str = Field(min_length=1, max_length=128)


class ClientDeclineBody(_Body):
    expected_revision: int = Field(ge=1, strict=True)
    operation_id: str = Field(min_length=1, max_length=128)
    reason_code: str = Field(default="client_declined", min_length=1, max_length=64)


class DecideReferralBody(_Body):
    decision: Literal["accept", "decline"]
    expected_revision: int = Field(ge=1, strict=True)
    expected_hash: str = Field(min_length=64, max_length=64)
    reason_code: str = Field(min_length=1, max_length=64)
    operation_id: str = Field(min_length=1, max_length=128)


class WithdrawReferralBody(_Body):
    expected_revision: int = Field(ge=1, strict=True)
    operation_id: str = Field(min_length=1, max_length=128)
    reason_code: str = Field(default="withdrawn", min_length=1, max_length=64)


T = TypeVar("T", bound=BaseModel)


async def _parse(request: Request, model: type[T]) -> T:
    try:
        return model.model_validate_json(await request.body())
    except ValidationError as exc:
        raise Problem(422, "invalid_request", "The request is not valid.") from exc


def _problem(exc: svc.ReferralError) -> Problem:
    if isinstance(exc, svc.ReferralAccessError):
        return not_found()
    if isinstance(exc, svc.ReferralInputError):
        return Problem(422, "referral_input", "The referral request is not valid.")
    if isinstance(exc, svc.ReferralConnectionError):
        return Problem(
            409,
            "connection_required",
            "An accepted professional connection is required for matter referrals.",
        )
    if isinstance(exc, svc.ReferralStaleError):
        return Problem(
            409,
            "referral_stale",
            "Confirmed facts changed or the referral expired; prepare a fresh referral.",
        )
    return Problem(
        409,
        "referral_conflict",
        "The referral state, revision, hash, or operation id conflicts.",
    )


@router.post("", status_code=201)
async def create_referral(
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, CreateReferralBody)
    try:
        result = await svc.create_referral(
            session,
            user_id=principal.user_id,
            referring_profile_id=body.referring_profile_id,
            receiving_profile_id=body.receiving_profile_id,
            matter_id=body.matter_id,
            fact_keys=body.fact_keys,
            summary=body.summary,
            reason=body.reason,
            idempotency_key=body.idempotency_key,
            save_as_draft=body.save_as_draft,
        )
        await session.commit()
    except svc.ReferralError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return result


@router.get("")
async def list_referrals(
    role: Literal["all", "client", "outgoing", "incoming"] = Query(default="all"),
    state: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await svc.list_referrals(
            session,
            user_id=principal.user_id,
            role=role,
            state=state,
            limit=limit,
        )
    except svc.ReferralError as exc:
        raise _problem(exc) from exc


# Declared before "/{referral_id}" so the literal path is not read as an id.
@router.get("/referable-matters")
async def list_referable_matters(
    referring_profile_id: str = Query(min_length=32, max_length=32),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Matters the profile may refer, described only by what it was already shown."""
    try:
        return await svc.list_referable_matters(
            session,
            user_id=principal.user_id,
            referring_profile_id=referring_profile_id,
        )
    except svc.ReferralError as exc:
        raise _problem(exc) from exc


@router.get("/{referral_id}")
async def get_referral(
    referral_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await svc.get_referral(
            session,
            user_id=principal.user_id,
            referral_id=referral_id,
        )
    except svc.ReferralError as exc:
        raise _problem(exc) from exc


@router.post("/{referral_id}/client-approve")
async def client_approve_referral(
    referral_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, ClientApproveBody)
    try:
        result = await svc.client_approve(
            session,
            user_id=principal.user_id,
            referral_id=referral_id,
            package_hash=body.package_hash,
            expected_revision=body.expected_revision,
            operation_id=body.operation_id,
        )
        await session.commit()
    except svc.ReferralError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return result


@router.post("/{referral_id}/client-decline")
async def client_decline_referral(
    referral_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, ClientDeclineBody)
    try:
        result = await svc.client_decline(
            session,
            user_id=principal.user_id,
            referral_id=referral_id,
            expected_revision=body.expected_revision,
            operation_id=body.operation_id,
            reason_code=body.reason_code,
        )
        await session.commit()
    except svc.ReferralError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return result


@router.post("/{referral_id}/decide")
async def decide_referral(
    referral_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, DecideReferralBody)
    try:
        result = await svc.decide_referral(
            session,
            user_id=principal.user_id,
            referral_id=referral_id,
            decision=body.decision,
            expected_revision=body.expected_revision,
            expected_hash=body.expected_hash,
            reason_code=body.reason_code,
            operation_id=body.operation_id,
        )
        await session.commit()
    except svc.ReferralError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return result


@router.post("/{referral_id}/withdraw")
async def withdraw_referral(
    referral_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, WithdrawReferralBody)
    try:
        result = await svc.withdraw_referral(
            session,
            user_id=principal.user_id,
            referral_id=referral_id,
            expected_revision=body.expected_revision,
            operation_id=body.operation_id,
            reason_code=body.reason_code,
        )
        await session.commit()
    except svc.ReferralError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return result
