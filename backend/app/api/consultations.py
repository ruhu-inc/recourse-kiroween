"""Consultation package & professional inbox endpoints (screening-and-consultation Tasks 5.3-5.6).

Request bodies are parsed by hand so validation failures never echo private client
facts or narratives: errors carry stable codes only. Access failures map to 404.
"""
from __future__ import annotations

from typing import Any, TypeVar

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.services import consultations as svc
from app.workers import dispatch as dispatch_svc

router = APIRouter(tags=["consultations"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PackagePreviewBody(_Body):
    recipient_agent_id: str = Field(min_length=1, max_length=32)
    purpose: str = Field(default="consultation_request", min_length=1, max_length=128)
    fields: list[str] = Field(default_factory=list, max_length=50)
    fact_keys: list[str] = Field(default_factory=list, max_length=50)
    file_ids: list[str] = Field(default_factory=list, max_length=50)
    excerpt_ids: list[str] = Field(default_factory=list, max_length=50)
    open_questions: list[str] = Field(default_factory=list, max_length=20)
    summary: str | None = Field(default=None, max_length=2000)


class PackageCreateBody(PackagePreviewBody):
    client_request_id: str | None = Field(default=None, max_length=64)


class PackageApproveBody(_Body):
    expected_package_hash: str = Field(min_length=64, max_length=64)
    operation_id: str = Field(min_length=1, max_length=128)


class PackageWithdrawBody(_Body):
    operation_id: str = Field(min_length=1, max_length=128)
    reason_code: str = Field(default="client_withdrawn", max_length=48)


class ConsultationDecisionBody(_Body):
    decision: str = Field(min_length=1, max_length=32)
    operation_id: str = Field(min_length=1, max_length=128)
    expected_hash: str = Field(min_length=64, max_length=64)
    expected_revision: int = Field(ge=1, strict=True)
    reason_code: str | None = Field(default=None, max_length=48)


T = TypeVar("T", bound=BaseModel)


async def _parse(request: Request, model: type[T]) -> T:
    try:
        return model.model_validate_json(await request.body())
    except ValidationError as exc:
        raise Problem(422, "invalid_request", "The request is not valid.") from exc


def _problem(exc: svc.ConsultationError) -> Problem:
    if isinstance(exc, svc.ConsultationAccessError):
        return not_found()
    if isinstance(exc, svc.ConsultationInputError):
        return Problem(422, "consultation_input", "The consultation request is not valid.")
    if isinstance(exc, svc.ConsultationStale):
        return Problem(
            409,
            "consultation_stale",
            "Confirmed facts changed or the package expired; preview a fresh package.",
        )
    if isinstance(exc, svc.ConsultationGateClosed):
        return Problem(
            409,
            "consultation_gate_closed",
            "Access needs fresh screening or consent.",
        )
    return Problem(
        409,
        "consultation_conflict",
        "The consultation changed or the operation id differs.",
    )


@router.post("/v1/inquiries/{matter_id}/consultation-packages/preview")
async def preview_consultation_package(
    matter_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, PackagePreviewBody)
    try:
        return await svc.preview_package(
            session,
            user_id=principal.user_id,
            matter_id=matter_id,
            recipient_agent_id=body.recipient_agent_id,
            purpose=body.purpose,
            fields=body.fields,
            fact_keys=body.fact_keys,
            file_ids=body.file_ids,
            excerpt_ids=body.excerpt_ids,
            open_questions=body.open_questions,
            summary=body.summary,
        )
    except svc.ConsultationError as exc:
        raise _problem(exc) from exc


@router.post("/v1/inquiries/{matter_id}/consultation-packages", status_code=201)
async def create_consultation_package(
    matter_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, PackageCreateBody)
    try:
        pkg = await svc.create_package(
            session,
            user_id=principal.user_id,
            matter_id=matter_id,
            recipient_agent_id=body.recipient_agent_id,
            client_request_id=body.client_request_id,
            purpose=body.purpose,
            fields=body.fields,
            fact_keys=body.fact_keys,
            file_ids=body.file_ids,
            excerpt_ids=body.excerpt_ids,
            open_questions=body.open_questions,
            summary=body.summary,
        )
        await session.commit()
    except svc.ConsultationError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "id": pkg.id,
        "matter_id": pkg.matter_id,
        "recipient_agent_id": pkg.recipient_agent_id,
        "purpose": pkg.purpose,
        "fields": list(pkg.fields or ()),
        "state": pkg.state,
        "revision": pkg.revision,
        "package_hash": pkg.package_hash,
        "included_fact_keys": list(pkg.brief.get("fact_keys", [])),
        "included_file_ids": list(pkg.brief.get("file_ids", [])),
        "included_excerpt_ids": list(pkg.brief.get("excerpt_ids", [])),
        "is_booking": False,
        "is_engagement": False,
    }


@router.post("/v1/consultation-packages/{package_id}/approve")
async def approve_consultation_package(
    package_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> dict[str, Any]:
    body = await _parse(request, PackageApproveBody)
    try:
        pkg, outbox = await svc.approve_package(
            session,
            user_id=principal.user_id,
            package_id=package_id,
            expected_package_hash=body.expected_package_hash,
            operation_id=body.operation_id,
        )
        await session.commit()
    except svc.ConsultationError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    await dispatch_svc.dispatch_outbox(session, dispatcher, outbox.id)
    return {
        "id": pkg.id,
        "state": pkg.state,
        "revision": pkg.revision,
        "package_hash": pkg.package_hash,
        "outbox_event_id": outbox.id,
        "approved_at": pkg.approved_at.isoformat() if pkg.approved_at else None,
        "is_booking": False,
        "is_engagement": False,
    }


@router.post("/v1/consultation-packages/{package_id}/withdraw")
async def withdraw_consultation_package(
    package_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, PackageWithdrawBody)
    try:
        pkg = await svc.withdraw_package(
            session,
            user_id=principal.user_id,
            package_id=package_id,
            operation_id=body.operation_id,
            reason_code=body.reason_code,
        )
        await session.commit()
    except svc.ConsultationError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "id": pkg.id,
        "state": pkg.state,
        "revision": pkg.revision,
    }


@router.get("/v1/inquiries/{matter_id}/consultations")
async def list_matter_consultations(
    matter_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        items = await svc.list_client_consultations(
            session, user_id=principal.user_id, matter_id=matter_id
        )
    except svc.ConsultationError as exc:
        raise _problem(exc) from exc
    return {"consultations": items}


@router.get("/v1/consultation-requests/inbox")
async def consultation_inbox(
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return {
        "consultations": await svc.recipient_inbox(
            session, user_id=principal.user_id, limit=limit
        )
    }


@router.post("/v1/consultation-requests/{inbox_id}/decisions")
async def decide_consultation_request(
    inbox_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, ConsultationDecisionBody)
    try:
        result = await svc.decide_consultation(
            session,
            user_id=principal.user_id,
            inbox_id=inbox_id,
            decision=body.decision,
            operation_id=body.operation_id,
            expected_hash=body.expected_hash,
            expected_revision=body.expected_revision,
            reason_code=body.reason_code,
        )
        await session.commit()
    except svc.ConsultationError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return result
