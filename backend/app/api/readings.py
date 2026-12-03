"""Document readings and contract sets (docs/11 s4, task 5.14).

Request bodies are parsed by hand so a validation failure never echoes submitted
text (statements, labels): errors carry stable codes only. Mutations need
`client_request_id` (idempotency) and, for confirmations, the expected revision.
Ownership failures are indistinguishable from missing resources (404).
"""
from __future__ import annotations

from typing import Any, TypeVar

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.documents import contract_sets, readings, service, work
from app.models.documents import PrivateDocumentVersion
from app.workers import dispatch as dispatch_svc

router = APIRouter(prefix="/v1/matters", tags=["readings"])

_STATUS = {
    "bad_view": 422, "view_not_available": 422, "revision_selection_required": 422,
    "revision_selection_unsupported": 422, "bad_members": 422, "too_many_items": 422,
    "duplicate_member": 422, "bad_role": 422, "one_main_required": 422,
    "duplicate_document": 422, "bad_assertion": 422, "assertion_not_confirmed": 422,
    "assertion_anchor_required": 422, "bad_gap": 422, "bad_conflict": 422,
    "extraction_hash_mismatch": 409, "revision_map_hash_mismatch": 409,
    "version_not_current": 409, "extraction_not_ready": 409, "reading_unsupported": 409,
    "reading_not_current": 409, "revision_conflict": 409, "idempotency_conflict": 409,
    "member_not_confirmed": 409, "set_not_current": 409,
}
_MESSAGE = {
    "view_not_available": "That view cannot be rendered for this document.",
    "revision_selection_required": "Choose the tracked changes this view applies.",
    "revision_selection_unsupported": "The selected revisions cannot be rendered.",
    "extraction_hash_mismatch": "The document changed since the candidates were read.",
    "revision_map_hash_mismatch": "The revision map changed since the candidates were read.",
    "reading_unsupported": "A reading with unsupported features cannot be confirmed.",
    "reading_not_current": "This reading is no longer current.",
    "revision_conflict": "The resource changed; reload and retry.",
    "idempotency_conflict": "This request id was already used for a different request.",
    "member_not_confirmed": "Every member reading must be confirmed first.",
    "set_not_current": "This contract set is no longer current.",
    "extraction_not_ready": "The document has no usable extraction yet.",
}


def _problem(exc: service.DocumentRejected) -> Problem:
    return Problem(
        _STATUS.get(exc.code, 422), exc.code, _MESSAGE.get(exc.code, "Request rejected."))


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CreateReadingBody(_Body):
    client_request_id: str = Field(min_length=1, max_length=64)
    view: str = Field(min_length=1, max_length=32)
    expected_extraction_hash: str = Field(min_length=64, max_length=64)
    expected_revision_map_hash: str = Field(min_length=64, max_length=64)
    selected_revision_ids: list[str] = Field(default_factory=list, max_length=500)
    alternative_anchor_ids: list[str] = Field(default_factory=list, max_length=500)


class ConfirmBody(_Body):
    expected_revision: int = Field(ge=1)


class MemberBody(_Body):
    reading_version_id: str = Field(min_length=1, max_length=32)
    role: str = Field(min_length=1, max_length=16)
    label: str | None = Field(default=None, max_length=64)


class AssertionBody(_Body):
    kind: str = Field(min_length=1, max_length=24)
    statement: str = Field(min_length=1, max_length=contract_sets.MAX_STATEMENT)
    member_reading_ids: list[str] = Field(min_length=1, max_length=contract_sets.MAX_MEMBERS)
    anchor_ids: list[str] = Field(min_length=1, max_length=20)
    date: str | None = Field(default=None, max_length=10)
    confirmed_by_user: bool = False


class GapBody(_Body):
    kind: str = Field(min_length=1, max_length=16)
    label: str = Field(min_length=1, max_length=100)


class ConflictBody(_Body):
    kind: str = Field(min_length=1, max_length=16)
    statement: str = Field(min_length=1, max_length=contract_sets.MAX_STATEMENT)
    member_reading_ids: list[str] = Field(
        default_factory=list, max_length=contract_sets.MAX_MEMBERS)


class CreateContractSetBody(_Body):
    client_request_id: str = Field(min_length=1, max_length=64)
    members: list[MemberBody] = Field(min_length=1, max_length=contract_sets.MAX_MEMBERS)
    assertions: list[AssertionBody] = Field(
        default_factory=list, max_length=contract_sets.MAX_ASSERTIONS)
    gaps: list[GapBody] = Field(default_factory=list, max_length=contract_sets.MAX_MEMBERS)
    unresolved_conflicts: list[ConflictBody] = Field(
        default_factory=list, max_length=contract_sets.MAX_MEMBERS)


T = TypeVar("T", bound=BaseModel)


async def _parse(request: Request, model: type[T]) -> T:
    try:
        raw = await request.json()
        return model.model_validate(raw)
    except (ValidationError, ValueError):
        raise Problem(422, "invalid_request", "The request body is not valid.") from None


@router.get("/{matter_id}/documents/{document_id}/readings")
async def get_reading_candidates(
    matter_id: str, document_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await readings.candidates(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            document_id=document_id)
    except service.DocumentNotFound:
        raise not_found() from None


@router.post("/{matter_id}/documents/{document_id}/readings", status_code=201)
async def create_reading(
    matter_id: str, document_id: str, request: Request, response: Response,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, CreateReadingBody)
    try:
        reading, created = await readings.create_reading(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            document_id=document_id, client_request_id=body.client_request_id,
            view=body.view, expected_extraction_hash=body.expected_extraction_hash,
            expected_revision_map_hash=body.expected_revision_map_hash,
            selected_revision_ids=body.selected_revision_ids,
            alternative_anchor_ids=body.alternative_anchor_ids)
    except service.DocumentNotFound:
        await session.rollback()
        raise not_found() from None
    except service.DocumentRejected as exc:
        await session.rollback()
        raise _problem(exc) from None
    await session.commit()
    if not created:
        response.status_code = 200
    return readings.reading_json(reading)


@router.get("/{matter_id}/documents/{document_id}/readings/{reading_id}")
async def get_reading(
    matter_id: str, document_id: str, reading_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        await service.load_matter(session, matter_id, principal.user_id)
        reading = await readings.load_reading(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            reading_id=reading_id, document_id=document_id)
    except service.DocumentNotFound:
        raise not_found() from None
    return readings.reading_json(reading)


@router.post("/{matter_id}/documents/{document_id}/readings/{reading_id}/confirm")
async def confirm_reading(
    matter_id: str, document_id: str, reading_id: str, request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> dict[str, Any]:
    body = await _parse(request, ConfirmBody)
    try:
        reading = await readings.confirm_reading(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            document_id=document_id, reading_id=reading_id,
            expected_revision=body.expected_revision)
    except service.DocumentNotFound:
        await session.rollback()
        raise not_found() from None
    except service.DocumentRejected as exc:
        await session.rollback()
        raise _problem(exc) from None
    # Now that the person chose how to read it, its key facts can be read out.
    version = await session.get(PrivateDocumentVersion, reading.document_version_id)
    job = await work.enqueue_key_facts(session, version) if version is not None else None
    await session.commit()
    if job is not None:
        await dispatch_svc.dispatch_job(session, dispatcher, job.id)
    return readings.reading_json(reading)


async def _set_view(session: AsyncSession, cs: Any) -> dict[str, Any]:
    return contract_sets.contract_set_json(cs, await contract_sets.members_of(session, cs.id))


@router.post("/{matter_id}/contract-sets", status_code=201)
async def create_contract_set(
    matter_id: str, request: Request, response: Response,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, CreateContractSetBody)
    try:
        cs, created = await contract_sets.create_contract_set(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            client_request_id=body.client_request_id,
            members=[m.model_dump() for m in body.members],
            assertions=[a.model_dump() for a in body.assertions],
            declared_gaps=[g.model_dump() for g in body.gaps],
            unresolved_conflicts=[c.model_dump() for c in body.unresolved_conflicts])
    except service.DocumentNotFound:
        await session.rollback()
        raise not_found() from None
    except service.DocumentRejected as exc:
        await session.rollback()
        raise _problem(exc) from None
    await session.commit()
    if not created:
        response.status_code = 200
    return await _set_view(session, cs)


@router.get("/{matter_id}/contract-sets")
async def list_contract_sets(
    matter_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        rows = await contract_sets.list_contract_sets(
            session, owner_user_id=principal.user_id, matter_id=matter_id)
    except service.DocumentNotFound:
        raise not_found() from None
    return {"contract_sets": [await _set_view(session, r) for r in rows]}


@router.get("/{matter_id}/contract-sets/{set_id}")
async def get_contract_set(
    matter_id: str, set_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        await service.load_matter(session, matter_id, principal.user_id)
        cs = await contract_sets.load_contract_set(
            session, owner_user_id=principal.user_id, matter_id=matter_id, set_id=set_id)
    except service.DocumentNotFound:
        raise not_found() from None
    return await _set_view(session, cs)


@router.post("/{matter_id}/contract-sets/{set_id}/confirm")
async def confirm_contract_set(
    matter_id: str, set_id: str, request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, ConfirmBody)
    try:
        cs = await contract_sets.confirm_contract_set(
            session, owner_user_id=principal.user_id, matter_id=matter_id, set_id=set_id,
            expected_revision=body.expected_revision)
    except service.DocumentNotFound:
        await session.rollback()
        raise not_found() from None
    except service.DocumentRejected as exc:
        await session.rollback()
        raise _problem(exc) from None
    await session.commit()
    return await _set_view(session, cs)
