"""Private document endpoints (docs/10 section 3).

The request body is the raw file (Content-Type declares its type). It is read as
a bounded stream and validated by size and sniffed type before anything is
stored. Uploaded content is data: nothing in it changes tools, permissions or
state. Errors and logs never carry content or client filenames.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.config import Settings, get_settings
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.documents import jobs, service
from app.documents.interfaces import ObjectStorage, StorageError, build_storage, storage_status
from app.documents.settings import DocumentSettings, get_document_settings
from app.models.documents import DocumentFact, ExtractionVersion, PrivateDocument
from app.workers import dispatch as dispatch_svc

router = APIRouter(prefix="/v1/matters", tags=["documents"])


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
}
_REJECT_MESSAGE = {
    "empty_file": "The file is empty.",
    "file_too_large": "File exceeds the configured size limit.",
    "unsupported_type": "Only PDF, DOCX, PNG and JPEG files are accepted.",
    "type_mismatch": "The declared content type does not match the file.",
    "fact_not_candidate": "Only a candidate fact can be confirmed or rejected.",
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
