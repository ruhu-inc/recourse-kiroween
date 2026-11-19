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
    permitted_purpose: str | None = Field(default=None, max_length=128)
    permitted_roles: list[str] | None = Field(default=None, max_length=20)
    permitted_field_classes: list[str] | None = Field(default=None, max_length=50)
    files_allowed: bool | None = None


class SubstantiveConsentPreviewBody(_Body):
    recipient_agent_id: str = Field(min_length=1, max_length=32)
    purpose: str = Field(min_length=1, max_length=128)
    permitted_fields: list[str] = Field(default_factory=list, max_length=50)
    fact_keys: list[str] = Field(default_factory=list, max_length=50)
    file_ids: list[str] = Field(default_factory=list, max_length=50)
    excerpt_ids: list[str] = Field(default_factory=list, max_length=50)
    package_revision: int = Field(default=1, ge=1, strict=True)
    reply_scope: str | None = Field(default=None, max_length=32)
    valid_days: int = Field(default=svc.DEFAULT_CLEARANCE_DAYS, ge=1, le=svc.MAX_CLEARANCE_DAYS)


class SubstantiveConsentCreateBody(SubstantiveConsentPreviewBody):
    screening_id: str = Field(min_length=1, max_length=32)
    screening_revision: int = Field(ge=1, strict=True)
    package_hash: str = Field(min_length=64, max_length=64)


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
        view = await svc.screener_view(
            session, user_id=principal.user_id, screening_id=screening_id
        )
        await session.commit()
        return {"role": "screener", **view}
    except svc.ScreeningError as exc:
        await session.rollback()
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
            valid_days=body.valid_days,
            permitted_purpose=body.permitted_purpose,
            permitted_roles=body.permitted_roles,
            permitted_field_classes=body.permitted_field_classes,
            files_allowed=body.files_allowed)
        await session.commit()
    except svc.ScreeningError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {"id": s.id, "state": s.state, "revision": s.revision,
            "expires_at": s.expires_at.isoformat() if s.expires_at else None}


@router.post("/v1/inquiries/{matter_id}/substantive-consents/preview")
async def preview_substantive_consent(
    matter_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, SubstantiveConsentPreviewBody)
    try:
        return await svc.preview_substantive_consent(
            session,
            user_id=principal.user_id,
            matter_id=matter_id,
            recipient_agent_id=body.recipient_agent_id,
            purpose=body.purpose,
            permitted_fields=body.permitted_fields,
            fact_keys=body.fact_keys,
            file_ids=body.file_ids,
            excerpt_ids=body.excerpt_ids,
            package_revision=body.package_revision,
            reply_scope=body.reply_scope,
            valid_days=body.valid_days,
        )
    except svc.ScreeningError as exc:
        raise _problem(exc) from exc


@router.post("/v1/inquiries/{matter_id}/substantive-consents", status_code=201)
async def create_substantive_consent(
    matter_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, SubstantiveConsentCreateBody)
    try:
        record = await svc.create_substantive_consent(
            session,
            user_id=principal.user_id,
            matter_id=matter_id,
            recipient_agent_id=body.recipient_agent_id,
            screening_id=body.screening_id,
            screening_revision=body.screening_revision,
            purpose=body.purpose,
            package_hash=body.package_hash,
            permitted_fields=body.permitted_fields,
            fact_keys=body.fact_keys,
            file_ids=body.file_ids,
            excerpt_ids=body.excerpt_ids,
            package_revision=body.package_revision,
            reply_scope=body.reply_scope,
            valid_days=body.valid_days,
        )
        await session.commit()
    except svc.ScreeningError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "id": record.id,
        "matter_id": record.matter_id,
        "recipient_agent_id": record.recipient_agent_id,
        "screening_id": record.screening_id,
        "screening_revision": record.screening_revision,
        "purpose": record.purpose,
        "permitted_fields": record.permitted_fields,
        "fact_keys": record.fact_keys,
        "file_ids": record.file_ids,
        "excerpt_ids": record.excerpt_ids,
        "package_hash": record.package_hash,
        "package_revision": record.package_revision,
        "reply_scope": record.reply_scope,
        "revision": record.revision,
        "consent_hash": record.consent_hash,
        "expires_at": record.expires_at.isoformat(),
    }


@router.post("/v1/substantive-consents/{consent_id}/revoke")
async def revoke_substantive_consent(
    consent_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        record = await svc.revoke_substantive_consent(
            session, user_id=principal.user_id, consent_id=consent_id
        )
        await session.commit()
    except svc.ScreeningError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "id": record.id,
        "revision": record.revision,
        "revoked_at": record.revoked_at.isoformat() if record.revoked_at else None,
    }


@router.post("/v1/held-requests/{held_request_id}/withdraw")
async def withdraw_held_request(
    held_request_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    from app.services import held_requests

    try:
        held = await held_requests.mark_held_terminal(
            session,
            held_request_id=held_request_id,
            state="withdrawn",
            reason="client_withdrew",
            owner_user_id=principal.user_id,
        )
        await session.commit()
    except held_requests.HeldRequestTerminalError as exc:
        await session.rollback()
        raise Problem(409, "held_request_terminal", str(exc)) from exc
    except held_requests.HeldRequestError as exc:
        await session.rollback()
        raise not_found() from exc
    return {"id": held.id, "state": held.state, "revision": held.revision}


class SharedPackagePreviewBody(_Body):
    recipient_agent_id: str = Field(min_length=1, max_length=32)
    purpose: str = Field(min_length=1, max_length=128)
    version_ids: list[str] = Field(default_factory=list, max_length=50)
    anchor_ids: list[str] = Field(default_factory=list, max_length=50)
    package_revision: int = Field(default=1, ge=1, strict=True)
    reply_scope: str | None = Field(default="document_review", max_length=32)
    valid_days: int = Field(default=svc.DEFAULT_CLEARANCE_DAYS, ge=1, le=svc.MAX_CLEARANCE_DAYS)


class SharedPackageApproveBody(SharedPackagePreviewBody):
    screening_id: str = Field(min_length=1, max_length=32)
    screening_revision: int = Field(ge=1, strict=True)
    package_hash: str = Field(min_length=64, max_length=64)


@router.post("/v1/inquiries/{matter_id}/shared-packages/preview")
async def preview_shared_package(
    matter_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    from app.services import file_sharing

    body = await _parse(request, SharedPackagePreviewBody)
    try:
        return await file_sharing.preview_shared_package(
            session,
            owner_user_id=principal.user_id,
            matter_id=matter_id,
            recipient_agent_id=body.recipient_agent_id,
            purpose=body.purpose,
            version_ids=body.version_ids,
            anchor_ids=body.anchor_ids,
            package_revision=body.package_revision,
            reply_scope=body.reply_scope,
            valid_days=body.valid_days,
        )
    except svc.ScreeningError as exc:
        raise _problem(exc) from exc


@router.post("/v1/inquiries/{matter_id}/shared-packages", status_code=201)
async def approve_shared_package(
    matter_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    from app.services import file_sharing

    body = await _parse(request, SharedPackageApproveBody)
    try:
        record = await file_sharing.approve_shared_package(
            session,
            owner_user_id=principal.user_id,
            matter_id=matter_id,
            recipient_agent_id=body.recipient_agent_id,
            screening_id=body.screening_id,
            screening_revision=body.screening_revision,
            purpose=body.purpose,
            package_hash=body.package_hash,
            version_ids=body.version_ids,
            anchor_ids=body.anchor_ids,
            package_revision=body.package_revision,
            reply_scope=body.reply_scope,
            valid_days=body.valid_days,
        )
        await session.commit()
    except svc.ScreeningError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "id": record.id,
        "matter_id": record.matter_id,
        "recipient_agent_id": record.recipient_agent_id,
        "purpose": record.purpose,
        "file_ids": record.file_ids,
        "excerpt_ids": record.excerpt_ids,
        "package_hash": record.package_hash,
        "package_revision": record.package_revision,
        "reply_scope": record.reply_scope,
        "expires_at": record.expires_at.isoformat(),
    }


@router.get("/v1/inquiries/{matter_id}/shared-packages")
async def list_shared_packages(
    matter_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    from app.services import file_sharing

    try:
        items = await file_sharing.list_shared_packages(
            session, owner_user_id=principal.user_id, matter_id=matter_id
        )
    except svc.ScreeningError as exc:
        raise _problem(exc) from exc
    return {"shared_packages": items}


@router.post("/v1/shared-packages/{consent_id}/withdraw")
async def withdraw_shared_package(
    consent_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    from app.services import file_sharing

    try:
        record = await file_sharing.withdraw_shared_package(
            session, owner_user_id=principal.user_id, consent_id=consent_id
        )
        await session.commit()
    except svc.ScreeningError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "id": record.id,
        "revision": record.revision,
        "revoked_at": record.revoked_at.isoformat() if record.revoked_at else None,
    }
