"""Worker step for document versions (callable; caller commits).

Never advances past a missing provider and never fabricates content:
- no scanner  -> the version stays `quarantined`
- no storage  -> blocked
- PDF         -> text layer via pypdf; pages without text are reported missing (no OCR guess)
- image/OCR   -> without an OCR provider the version is `partial` with an explicit reason
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.documents import service, states
from app.documents.docx import PARSER_VERSION, DocxRejected, extract_docx
from app.documents.interfaces import (
    MalwareScanner,
    ObjectStorage,
    OcrProvider,
    StorageError,
)
from app.documents.pdf import PARSER_VERSION as PDF_PARSER_VERSION
from app.documents.pdf import PdfRejected, extract_pdf
from app.documents.settings import ALLOWED_TYPES, DocumentSettings
from app.models.documents import ExtractionVersion, PrivateDocumentAnchor, PrivateDocumentVersion

log = logging.getLogger("recourse.documents.pipeline")


@dataclass(frozen=True)
class StepResult:
    outcome: str  # advanced | blocked | stale | noop | rejected | failed
    state: str | None = None
    reason: str | None = None


async def _active_extraction(
    session: AsyncSession, version_id: str
) -> ExtractionVersion | None:
    return (await session.execute(
        select(ExtractionVersion).where(
            ExtractionVersion.document_version_id == version_id,
            ExtractionVersion.status != "invalidated",
        ))).scalars().first()


async def process_version(
    session: AsyncSession, version_id: str, *, settings: DocumentSettings,
    storage: ObjectStorage | None, scanner: MalwareScanner | None,
    ocr: OcrProvider | None = None,
) -> StepResult:
    """Advance one version by at most one stage."""
    try:
        v = await service.lock_active_version(session, version_id)
    except service.StaleJob:
        return StepResult("stale")

    if v.state == states.QUARANTINED:
        return await _scan_step(session, v, storage, scanner)
    if v.state == states.EXTRACTING:
        return await _extract_step(session, v, settings, storage, ocr)
    return StepResult("noop", v.state)


async def _scan_step(
    session: AsyncSession, v: PrivateDocumentVersion, storage: ObjectStorage | None,
    scanner: MalwareScanner | None,
) -> StepResult:
    if scanner is None:
        v.state_reason = "scanner_not_configured"
        await session.flush()
        return StepResult("blocked", v.state, "scanner_not_configured")
    if storage is None or not v.storage_ref:
        return StepResult("blocked", v.state, "storage_not_configured")
    try:
        data = await storage.get(v.storage_ref)
        result = await scanner.scan(data)
    except Exception:  # noqa: BLE001 - provider detail never leaves this layer
        v.state_reason = "scan_unavailable"
        await session.flush()
        return StepResult("blocked", v.state, "scan_unavailable")
    applied = await service.apply_scan_result(
        session, v.id, result_id=result.result_id, verdict=result.verdict)
    await session.refresh(v)
    return StepResult("advanced" if applied == "applied" else "noop", v.state, v.state_reason)


async def _extract_step(
    session: AsyncSession, v: PrivateDocumentVersion, settings: DocumentSettings,
    storage: ObjectStorage | None, ocr: OcrProvider | None,
) -> StepResult:
    if await _active_extraction(session, v.id) is not None:
        return StepResult("noop", v.state)  # idempotent: already extracted
    if storage is None or not v.storage_ref:
        v.state_reason = "storage_not_configured"
        await session.flush()
        return StepResult("blocked", v.state, "storage_not_configured")
    try:
        data = await storage.get(v.storage_ref)
    except StorageError:
        v.state_reason = "storage_unavailable"
        await session.flush()
        return StepResult("blocked", v.state, "storage_unavailable")
    if hashlib.sha256(data).hexdigest() != v.sha256:
        await service.transition(session, v, states.FAILED, reason="integrity_mismatch")
        return StepResult("failed", v.state, v.state_reason)

    if v.detected_type == "pdf":
        return await _extract_pdf(session, v, data, settings)
    if v.detected_type == "docx":
        return await _extract_docx(session, v, data, settings)
    if v.detected_type in ("png", "jpeg"):
        return await _extract_image(session, v, data, ocr)
    await service.transition(session, v, states.REJECTED, reason="unsupported_type")
    return StepResult("rejected", v.state, v.state_reason)


def _new_extraction(
    v: PrivateDocumentVersion, *, parser: str, ocr_version: str | None, text: str,
    language: str | None, attempted: int, recovered: int, missing: list[int],
    warnings: list[str], status: str, tracked: bool, comments: bool,
    revision_map: dict[str, Any] | None = None,
) -> ExtractionVersion:
    return ExtractionVersion(
        owner_user_id=v.owner_user_id, matter_id=v.matter_id, document_version_id=v.id,
        document_sha256=v.sha256 or "", parser_version=parser, ocr_version=ocr_version,
        extraction_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        language=language, pages_attempted=attempted, pages_recovered=recovered,
        missing_pages=missing, warnings=warnings, status=status,
        has_tracked_changes=tracked, has_comments=comments, text_content=text or None,
        revision_map=revision_map,
    )


async def _extract_docx(
    session: AsyncSession, v: PrivateDocumentVersion, data: bytes, settings: DocumentSettings,
) -> StepResult:
    try:
        ex = extract_docx(data, settings)
    except DocxRejected as exc:
        await service.transition(session, v, states.REJECTED, reason=exc.code)
        return StepResult("rejected", v.state, exc.code)

    if ex.has_tracked_changes or ex.has_comments:
        target, status = states.NEEDS_CONFIRMATION, "needs_confirmation"
        reason = "revisions_or_comments_need_confirmation"
    elif ex.partial:
        target, status, reason = states.PARTIAL, "partial", "sections_not_extracted"
    else:
        target, status, reason = states.READY, "complete", None
    ext = _new_extraction(
        v, parser=PARSER_VERSION, ocr_version=None, text=ex.text, language=None,
        attempted=0, recovered=0, missing=[], warnings=ex.warnings, status=status,
        tracked=ex.has_tracked_changes, comments=ex.has_comments,
        revision_map={"schema": 1, "revisions": ex.revisions})
    session.add(ext)
    await session.flush()
    for b in ex.blocks:
        session.add(PrivateDocumentAnchor(
            owner_user_id=v.owner_user_id, matter_id=v.matter_id,
            extraction_version_id=ext.id, block_kind=b.kind, block_ref=b.ref,
            byte_start=b.byte_start, byte_end=b.byte_end, quote_hash=b.quote_hash))
    await service.transition(session, v, target, reason=reason)
    return StepResult("advanced", v.state, reason)


async def _extract_pdf(
    session: AsyncSession, v: PrivateDocumentVersion, data: bytes, settings: DocumentSettings,
) -> StepResult:
    try:
        ex = extract_pdf(data, settings)
    except PdfRejected as exc:
        await service.transition(session, v, states.REJECTED, reason=exc.code)
        return StepResult("rejected", v.state, exc.code)
    v.page_count = ex.page_count
    if ex.partial:
        target, status, reason = states.PARTIAL, "partial", "pages_without_text_layer"
    else:
        # A text layer is not proof it matches the printed page; keep it confirmable.
        target, status, reason = states.READY, "complete", None
    ext = _new_extraction(
        v, parser=PDF_PARSER_VERSION, ocr_version=None, text=ex.text, language=None,
        attempted=ex.page_count, recovered=ex.page_count - len(ex.missing_pages),
        missing=ex.missing_pages, warnings=ex.warnings, status=status,
        tracked=False, comments=False)
    session.add(ext)
    await session.flush()
    for b in ex.blocks:
        session.add(PrivateDocumentAnchor(
            owner_user_id=v.owner_user_id, matter_id=v.matter_id,
            extraction_version_id=ext.id, block_kind="paragraph", block_ref=f"page{b.page}",
            byte_start=b.byte_start, byte_end=b.byte_end, quote_hash=b.quote_hash,
            page=b.page))
    await service.transition(session, v, target, reason=reason)
    return StepResult("advanced", v.state, reason)


async def _extract_image(
    session: AsyncSession, v: PrivateDocumentVersion, data: bytes, ocr: OcrProvider | None,
) -> StepResult:
    if ocr is None:
        ext = _new_extraction(
            v, parser="none", ocr_version=None, text="", language=None, attempted=1,
            recovered=0, missing=[1], warnings=["ocr_not_configured"], status="partial",
            tracked=False, comments=False)
        session.add(ext)
        await session.flush()
        await service.transition(session, v, states.PARTIAL, reason="ocr_not_configured")
        return StepResult("advanced", v.state, "ocr_not_configured")
    try:
        result = await ocr.recognize(data, ALLOWED_TYPES[v.detected_type or "png"])
    except Exception:  # noqa: BLE001
        v.state_reason = "ocr_unavailable"
        await session.flush()
        return StepResult("blocked", v.state, "ocr_unavailable")
    pages = [p for p in result.pages[:1] if p.text.strip()]
    text = "\n".join(p.text for p in pages)
    uncertain = any(p.uncertain for p in pages)
    recovered = len(pages)
    status = "complete" if recovered == 1 and not uncertain else (
        "needs_confirmation" if recovered == 1 else "partial")
    warnings = ["ocr_text_unverified"] + (["ocr_uncertain_words"] if uncertain else [])
    ext = _new_extraction(
        v, parser="none", ocr_version=result.version, text=text, language=result.language,
        attempted=1, recovered=recovered, missing=[] if recovered else [1],
        warnings=warnings, status=status, tracked=False, comments=False)
    session.add(ext)
    await session.flush()
    for p in pages:
        raw = p.text.encode("utf-8")
        session.add(PrivateDocumentAnchor(
            owner_user_id=v.owner_user_id, matter_id=v.matter_id,
            extraction_version_id=ext.id, block_kind="paragraph", block_ref="page1",
            byte_start=0, byte_end=len(raw), quote_hash=hashlib.sha256(raw).hexdigest(),
            page=1, bbox=p.bbox))
    target = {"complete": states.READY, "needs_confirmation": states.NEEDS_CONFIRMATION,
              "partial": states.PARTIAL}[status]
    await service.transition(
        session, v, target, reason=None if status == "complete" else "ocr_review_needed")
    return StepResult("advanced", v.state, v.state_reason)
