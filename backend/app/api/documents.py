"""Private document endpoints (docs/10 section 3).

The request body is the raw file (Content-Type declares its type). It is read as
a bounded stream and validated by size and sniffed type before anything is
stored. Uploaded content is data: nothing in it changes tools, permissions or
state. Errors and logs never carry content or client filenames.
"""
from __future__ import annotations

from typing import Any, TypeVar

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.config import Settings, get_settings
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.documents import jobs, service, work
from app.documents.interfaces import ObjectStorage, StorageError, build_storage, storage_status
from app.documents.settings import DocumentSettings, get_document_settings
from app.models.documents import DocumentFact, ExtractionVersion, PrivateDocument, ReviewScope
from app.workers import dispatch as dispatch_svc

router = APIRouter(prefix="/v1/matters", tags=["documents"])
recipient_router = APIRouter(prefix="/v1/recipients", tags=["documents"])


def get_storage(
    app_settings: Settings = Depends(get_settings),
    doc_settings: DocumentSettings = Depends(get_document_settings),
) -> ObjectStorage | None:
    return build_storage(doc_settings, app_settings.environment)


def _blocked(doc_settings: DocumentSettings, environment: str) -> Problem:
    _, reason = storage_status(doc_settings, environment)
    return Problem(503, "document_storage_blocked",
                   f"Document storage is not available ({reason or 'blocked'}).")


async def _read_body(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise Problem(413, "file_too_large", "File exceeds the configured size limit.")
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > limit:
            raise Problem(413, "file_too_large", "File exceeds the configured size limit.")
    return bytes(buf)


_REJECT_STATUS = {
    "empty_file": 400, "file_too_large": 413, "unsupported_type": 415, "type_mismatch": 415,
    "fact_not_candidate": 409, "version_not_ready": 409, "review_page_limit": 422,
    "page_count_unknown": 422, "bad_decision": 422, "bad_assertion_kind": 422,
    "empty_scope": 422, "set_not_current": 409, "reading_not_confirmed": 409,
    "reading_not_in_scope": 422, "idempotency_conflict": 409, "bad_question": 422,
}
_REJECT_MESSAGE = {
    "empty_file": "The file is empty.",
    "file_too_large": "File exceeds the configured size limit.",
    "unsupported_type": "Only PDF, DOCX, PNG and JPEG files are accepted.",
    "type_mismatch": "The declared content type does not match the file.",
    "fact_not_candidate": "Only a candidate fact can be confirmed or rejected.",
    "version_not_ready": "One or more selected document versions are not ready for review.",
    "page_count_unknown": "A selected document has no computed page count.",
    "review_page_limit": "The selected documents exceed the per-review page limit.",
    "empty_scope": "Choose at least one document version for the review scope.",
    "set_not_current": "The selected contract set is not confirmed and current.",
    "reading_not_confirmed": "Every selected reading must be confirmed first.",
    "reading_not_in_scope": "A selected reading does not belong to the chosen document versions.",
    "idempotency_conflict": "This request id was already used for a different request.",
    "bad_question": "Type a question of up to 2000 characters.",
}


def _problem(exc: service.DocumentRejected) -> Problem:
    return Problem(_REJECT_STATUS.get(exc.code, 422), exc.code,
                   _REJECT_MESSAGE.get(exc.code, "Request rejected."))


def _version_json(v: Any, ext: ExtractionVersion | None) -> dict[str, Any]:
    return service.version_summary(v, ext)


async def _document_view(session: AsyncSession, doc: PrivateDocument) -> dict[str, Any]:
    versions = await service.versions_of(session, doc.id)
    exts = {}
    if versions:
        rows = (await session.execute(
            select(ExtractionVersion).where(
                ExtractionVersion.document_version_id.in_([v.id for v in versions]),
                ExtractionVersion.status != "invalidated")
            .order_by(ExtractionVersion.created_at))).scalars().all()
        exts = {e.document_version_id: e for e in rows}
    cur = next((v for v in reversed(versions) if not v.superseded), None)
    return {
        "id": doc.id, "matter_id": doc.matter_id, "state": doc.state,
        "revision": doc.revision,
        "current_version_id": cur.id if cur else None,
        "versions": [_version_json(v, exts.get(v.id)) for v in versions],
    }


async def _wake(
    session: AsyncSession, dispatcher: dispatch_svc.WorkerDispatcher | None, version_id: str,
) -> None:
    """Dispatch the committed stage job for a version; never inside the transaction."""
    job_id = await jobs.pending_dispatch_job_id(session, version_id)
    if job_id is not None:
        await dispatch_svc.dispatch_job(session, dispatcher, job_id)


def _limits(doc_settings: DocumentSettings) -> dict[str, object]:
    return doc_settings.limits()


@router.post("/{matter_id}/documents", status_code=201)
async def create_document(
    matter_id: str, request: Request, response: Response,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    storage: ObjectStorage | None = Depends(get_storage),
    app_settings: Settings = Depends(get_settings),
    doc_settings: DocumentSettings = Depends(get_document_settings),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> dict[str, Any]:
    try:
        await service.load_matter(session, matter_id, principal.user_id)
    except service.DocumentNotFound:
        raise not_found() from None
    if storage is None:
        raise _blocked(doc_settings, app_settings.environment)
    data = await _read_body(request, doc_settings.max_file_bytes)
    try:
        doc, version, dedup = await service.create_document(
            session, storage, owner_user_id=principal.user_id, matter_id=matter_id,
            data=data, declared_mime=request.headers.get("content-type"),
            settings=doc_settings)
    except service.DocumentRejected as exc:
        raise _problem(exc) from None
    except StorageError:
        await session.rollback()
        raise Problem(503, "document_storage_unavailable",
                      "Document storage failed.", retryable=True) from None
    await session.commit()
    await _wake(session, dispatcher, version.id)
    if dedup:
        response.status_code = 200
    view = await _document_view(session, doc)
    return {"document": view, "deduplicated": dedup, "limits": _limits(doc_settings)}


@router.get("/{matter_id}/documents")
async def list_documents(
    matter_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    doc_settings: DocumentSettings = Depends(get_document_settings),
) -> dict[str, Any]:
    try:
        docs = await service.list_documents(
            session, owner_user_id=principal.user_id, matter_id=matter_id)
    except service.DocumentNotFound:
        raise not_found() from None
    return {"documents": [await _document_view(session, d) for d in docs],
            "limits": _limits(doc_settings)}


@router.get("/{matter_id}/documents/{document_id}")
async def get_document(
    matter_id: str, document_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        doc = await service.load_document(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            document_id=document_id)
    except service.DocumentNotFound:
        raise not_found() from None
    return await _document_view(session, doc)


@router.delete("/{matter_id}/documents/{document_id}", status_code=204)
async def delete_document(
    matter_id: str, document_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    storage: ObjectStorage | None = Depends(get_storage),
) -> Response:
    try:
        await service.tombstone_document(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            document_id=document_id)
    except service.DocumentNotFound:
        raise not_found() from None
    await session.commit()
    # Only now that the deletion is durable. Anything that fails here keeps its
    # reference and is retried by the worker's reconcile sweep.
    await service.purge_originals(session, storage, document_id=document_id)
    return Response(status_code=204)


@router.post("/{matter_id}/documents/{document_id}/replace", status_code=201)
async def replace_document(
    matter_id: str, document_id: str, request: Request, response: Response,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    storage: ObjectStorage | None = Depends(get_storage),
    app_settings: Settings = Depends(get_settings),
    doc_settings: DocumentSettings = Depends(get_document_settings),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> dict[str, Any]:
    try:
        await service.load_document(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            document_id=document_id)
    except service.DocumentNotFound:
        raise not_found() from None
    if storage is None:
        raise _blocked(doc_settings, app_settings.environment)
    data = await _read_body(request, doc_settings.max_file_bytes)
    try:
        version, dedup = await service.replace_document(
            session, storage, owner_user_id=principal.user_id, matter_id=matter_id,
            document_id=document_id, data=data,
            declared_mime=request.headers.get("content-type"), settings=doc_settings)
    except service.DocumentRejected as exc:
        raise _problem(exc) from None
    except service.DocumentNotFound:
        raise not_found() from None
    except StorageError:
        await session.rollback()
        raise Problem(503, "document_storage_unavailable",
                      "Document storage failed.", retryable=True) from None
    await session.commit()
    await _wake(session, dispatcher, version.id)
    if dedup:
        response.status_code = 200
    doc = await service.load_document(
        session, owner_user_id=principal.user_id, matter_id=matter_id,
        document_id=document_id)
    return {"document": await _document_view(session, doc), "deduplicated": dedup}


def _fact_json(f: DocumentFact) -> dict[str, Any]:
    return {
        "id": f.id, "anchor_id": f.anchor_id, "assertion": f.assertion,
        "assertion_kind": f.assertion_kind, "state": f.state,
        "uncertainty": f.uncertainty, "revision": f.revision,
        "fact_key": f.fact_key, "fact_value": f.fact_value,
        "matter_fact_id": f.matter_fact_id,
    }


@router.get("/{matter_id}/documents/{document_id}/facts")
async def list_facts(
    matter_id: str, document_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        facts = await service.list_facts(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            document_id=document_id)
    except service.DocumentNotFound:
        raise not_found() from None
    return {"facts": [_fact_json(f) for f in facts]}


@router.get("/{matter_id}/documents/{document_id}/text")
async def document_text(
    matter_id: str, document_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """The owner's own document text, for reviewing found points beside it."""
    try:
        return await service.document_text(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            document_id=document_id)
    except service.DocumentNotFound:
        raise not_found() from None


async def _decide(
    matter_id: str, fact_id: str, decision: str, principal: Principal,
    session: AsyncSession,
) -> dict[str, Any]:
    try:
        fact = await service.decide_fact(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            fact_id=fact_id, decision=decision)
    except service.DocumentNotFound:
        raise not_found() from None
    except service.DocumentRejected as exc:
        raise _problem(exc) from None
    await session.commit()
    return _fact_json(fact)


@router.post("/{matter_id}/document-facts/{fact_id}/confirm")
async def confirm_fact(
    matter_id: str, fact_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _decide(matter_id, fact_id, "confirmed", principal, session)


@router.post("/{matter_id}/document-facts/{fact_id}/reject")
async def reject_fact(
    matter_id: str, fact_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _decide(matter_id, fact_id, "rejected", principal, session)


class _ScopeBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CreateReviewScopeBody(_ScopeBody):
    client_request_id: str = Field(min_length=1, max_length=64)
    document_version_ids: list[str] = Field(min_length=1, max_length=50)
    objective: str | None = Field(default=None, max_length=1000)
    reading_version_ids: list[str] = Field(default_factory=list, max_length=50)
    contract_set_version_id: str | None = Field(default=None, min_length=1, max_length=32)


_T = TypeVar("_T", bound=BaseModel)


async def _parse_json_body(request: Request, model: type[_T]) -> _T:
    try:
        return model.model_validate_json(await request.body())
    except (ValidationError, ValueError):
        raise Problem(422, "invalid_request", "The request body is not valid.") from None


def _scope_json(scope: ReviewScope) -> dict[str, Any]:
    return {
        "id": scope.id,
        "matter_id": scope.matter_id,
        "state": scope.state,
        "revision": scope.revision,
        "document_version_ids": list(scope.document_version_ids),
        "reading_version_ids": list(scope.reading_version_ids),
        "contract_set_version_id": scope.contract_set_version_id,
        "objective": scope.objective,
        "missing_schedules": list(scope.missing_schedules),
        "created_at": scope.created_at.isoformat() if scope.created_at else None,
    }


@router.post("/{matter_id}/review-scopes", status_code=201)
async def create_review_scope(
    matter_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    doc_settings: DocumentSettings = Depends(get_document_settings),
) -> dict[str, Any]:
    body = await _parse_json_body(request, CreateReviewScopeBody)
    try:
        scope = await service.create_review_scope(
            session,
            owner_user_id=principal.user_id,
            matter_id=matter_id,
            document_version_ids=body.document_version_ids,
            settings=doc_settings,
            objective=body.objective,
            reading_version_ids=body.reading_version_ids,
            contract_set_version_id=body.contract_set_version_id,
        )
    except service.DocumentNotFound:
        raise not_found() from None
    except service.DocumentRejected as exc:
        raise _problem(exc) from None
    await session.commit()
    return {"review_scope": _scope_json(scope)}


@router.get("/{matter_id}/review-scopes")
async def list_review_scopes(
    matter_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        scopes = await service.list_review_scopes(
            session, owner_user_id=principal.user_id, matter_id=matter_id
        )
    except service.DocumentNotFound:
        raise not_found() from None
    return {"review_scopes": [_scope_json(s) for s in scopes]}


class AskDocumentsBody(_ScopeBody):
    client_request_id: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=1, max_length=work.MAX_QUESTION_CHARS)
    document_version_ids: list[str] = Field(min_length=1, max_length=work.MAX_DOCUMENTS)


@router.post("/{matter_id}/document-questions", status_code=201)
async def ask_documents(
    matter_id: str, request: Request, response: Response,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> dict[str, Any]:
    """Answer a question from the person's own documents only (never the law
    corpus). The answer arrives on the row; poll the list."""
    body = await _parse_json_body(request, AskDocumentsBody)
    try:
        row, job = await work.ask(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            question=body.question, document_version_ids=body.document_version_ids,
            client_request_id=body.client_request_id)
    except service.DocumentNotFound:
        raise not_found() from None
    except service.DocumentRejected as exc:
        raise _problem(exc) from None
    await session.commit()
    if job is None:
        response.status_code = 200
    else:
        await dispatch_svc.dispatch_job(session, dispatcher, job.id)
    return {"question": await work.view(session, row)}


@router.get("/{matter_id}/document-questions")
async def list_document_questions(
    matter_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        rows = await work.list_questions(
            session, owner_user_id=principal.user_id, matter_id=matter_id)
    except service.DocumentNotFound:
        raise not_found() from None
    return {"questions": [await work.view(session, r) for r in rows]}


async def _current_version(
    session: AsyncSession, matter_id: str, document_id: str, principal: Principal,
) -> Any:
    try:
        doc = await service.load_document(
            session, owner_user_id=principal.user_id, matter_id=matter_id,
            document_id=document_id)
    except service.DocumentNotFound:
        raise not_found() from None
    return await service.current_version(session, doc.id)


@router.get("/{matter_id}/documents/{document_id}/key-facts")
async def key_facts_status(
    matter_id: str, document_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Whether the key facts of the current version were read, are being read,
    or could not be read (and why)."""
    version = await _current_version(session, matter_id, document_id, principal)
    row = (await work.key_facts_for(session, owner_user_id=principal.user_id,
                                    version_id=version.id) if version is not None else None)
    return {"key_facts": await work.view(session, row) if row is not None else None}


@router.post("/{matter_id}/documents/{document_id}/key-facts", status_code=202)
async def read_key_facts(
    matter_id: str, document_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> dict[str, Any]:
    """Read (or read again, after a failure) the current version's key facts."""
    version = await _current_version(session, matter_id, document_id, principal)
    if version is None:
        raise not_found()
    job = await work.enqueue_key_facts(session, version, retry=True)
    await session.commit()
    if job is not None:
        await dispatch_svc.dispatch_job(session, dispatcher, job.id)
    row = await work.key_facts_for(session, owner_user_id=principal.user_id,
                                   version_id=version.id)
    if row is None:
        raise Problem(409, "version_not_ready",
                      "This document can't be read yet. Wait until it is ready.")
    return {"key_facts": await work.view(session, row)}


@router.get("/{matter_id}/anchors/{anchor_id}")
async def inspect_anchor(
    matter_id: str,
    anchor_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        data = await service.inspect_anchor(
            session,
            owner_user_id=principal.user_id,
            matter_id=matter_id,
            anchor_id=anchor_id,
        )
    except service.DocumentNotFound:
        raise not_found() from None
    return {"anchor": data}


class _RecipientReadBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    matter_id: str = Field(min_length=1, max_length=32)
    purpose: str = Field(min_length=1, max_length=128)
    package_hash: str = Field(min_length=64, max_length=64)
    package_revision: int = Field(ge=1, strict=True)
    version_id: str | None = Field(default=None, min_length=1, max_length=32)
    anchor_id: str | None = Field(default=None, min_length=1, max_length=32)


@recipient_router.post("/{recipient_agent_id}/shared-documents/read")
async def recipient_read_shared_document(
    recipient_agent_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Guarded Recipient read behind the exact screening Gate (private-documents task 11.1)."""
    from app.documents import recipient_read

    try:
        body = _RecipientReadBody.model_validate_json(await request.body())
    except ValidationError as exc:
        raise Problem(422, "invalid_request", "The request is not valid.") from exc
    try:
        return await recipient_read.read_shared_document(
            session,
            actor_user_id=principal.user_id,
            recipient_agent_id=recipient_agent_id,
            matter_id=body.matter_id,
            purpose=body.purpose,
            package_hash=body.package_hash,
            package_revision=body.package_revision,
            version_id=body.version_id,
            anchor_id=body.anchor_id,
        )
    except recipient_read.RecipientReadDenied as exc:
        if exc.status_code == 404:
            raise not_found() from exc
        raise Problem(exc.status_code, exc.code, str(exc)) from exc
