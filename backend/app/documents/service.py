"""Private document service: ownership-checked, fenced, idempotent.

Repo rule: services flush(); callers commit. Every lookup filters on
owner_user_id AND matter_id, so a foreign id is indistinguishable from a missing
one. No log line or error here carries content, client filenames or text.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.documents import invalidation, states
from app.documents.interfaces import ObjectStorage
from app.documents.settings import ALLOWED_TYPES, DocumentSettings
from app.models.documents import (
    DocumentFact,
    ExtractionVersion,
    PrivateDocument,
    PrivateDocumentAnchor,
    PrivateDocumentVersion,
    ReviewScope,
)
from app.models.inquiry import Inquiry

log = logging.getLogger("recourse.documents")


class DocumentNotFound(RuntimeError):
    """Missing, foreign-user or foreign-matter: deliberately indistinguishable."""


class DocumentRejected(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class StaleJob(RuntimeError):
    """A job tried to write for a tombstoned, superseded or invalidated version."""


def sniff_type(data: bytes) -> str | None:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"PK\x03\x04"):
        import io
        import zipfile
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
        except zipfile.BadZipFile:
            return None
        if "[Content_Types].xml" in names and "word/document.xml" in names:
            return "docx"
    return None


def validate_upload(
    data: bytes, declared_mime: str | None, settings: DocumentSettings
) -> str:
    """Return the sniffed type or raise DocumentRejected with a content-free code."""
    if not data:
        raise DocumentRejected("empty_file")
    if len(data) > settings.max_file_bytes:
        raise DocumentRejected("file_too_large")
    detected = sniff_type(data)
    if detected is None or detected not in ALLOWED_TYPES:
        raise DocumentRejected("unsupported_type")
    base = (declared_mime or "").split(";")[0].strip().lower()
    if base != ALLOWED_TYPES[detected]:
        raise DocumentRejected("type_mismatch")
    return detected


async def load_matter(session: AsyncSession, matter_id: str, owner_user_id: str) -> Inquiry:
    inq = (await session.execute(
        select(Inquiry).where(
            Inquiry.id == matter_id,
            Inquiry.owner_user_id == owner_user_id,
            Inquiry.deletion_generation == 0,
        )
    )).scalar_one_or_none()
    if inq is None:
        raise DocumentNotFound("matter not accessible")
    return inq


async def load_document(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, document_id: str,
    lock: bool = False, include_tombstoned: bool = False,
) -> PrivateDocument:
    stmt = select(PrivateDocument).where(
        PrivateDocument.id == document_id,
        PrivateDocument.owner_user_id == owner_user_id,
        PrivateDocument.matter_id == matter_id,
    )
    if not include_tombstoned:
        stmt = stmt.where(PrivateDocument.state == "active")
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    doc = (await session.execute(stmt)).scalar_one_or_none()
    if doc is None:
        raise DocumentNotFound("document not accessible")
    return doc


async def versions_of(
    session: AsyncSession, document_id: str
) -> list[PrivateDocumentVersion]:
    return list((await session.execute(
        select(PrivateDocumentVersion)
        .where(PrivateDocumentVersion.document_id == document_id)
        .order_by(PrivateDocumentVersion.created_at, PrivateDocumentVersion.id)
    )).scalars().all())


async def current_version(
    session: AsyncSession, document_id: str
) -> PrivateDocumentVersion | None:
    rows = [v for v in await versions_of(session, document_id) if not v.superseded]
    return rows[-1] if rows else None


async def list_documents(
    session: AsyncSession, *, owner_user_id: str, matter_id: str
) -> list[PrivateDocument]:
    await load_matter(session, matter_id, owner_user_id)
    return list((await session.execute(
        select(PrivateDocument).where(
            PrivateDocument.owner_user_id == owner_user_id,
            PrivateDocument.matter_id == matter_id,
            PrivateDocument.state == "active",
        ).order_by(PrivateDocument.created_at, PrivateDocument.id)
    )).scalars().all())


async def _store_version(
    session: AsyncSession, storage: ObjectStorage, *, doc: PrivateDocument,
    data: bytes, detected: str, supersedes: PrivateDocumentVersion | None,
) -> PrivateDocumentVersion:
    sha = hashlib.sha256(data).hexdigest()
    v = PrivateDocumentVersion(
        owner_user_id=doc.owner_user_id, matter_id=doc.matter_id, document_id=doc.id,
        sha256=sha, detected_type=detected, size_bytes=len(data),
        state=states.UPLOADING, supersedes_id=supersedes.id if supersedes else None,
    )
    session.add(v)
    await session.flush()
    ref = f"{doc.owner_user_id}/{doc.matter_id}/{doc.id}/{v.id}"
    await storage.put(ref, data)
    v.storage_ref = ref
    v.uploaded_at = datetime.now(UTC)
    if detected in ("png", "jpeg"):
        v.page_count = 1
    states.check_transition(v.state, states.QUARANTINED)
    v.state = states.QUARANTINED
    await session.flush()
    from app.documents import jobs  # local: jobs imports the pipeline, which imports us

    await jobs.enqueue_version_job(session, v.id)
    return v


async def create_document(
    session: AsyncSession, storage: ObjectStorage, *, owner_user_id: str, matter_id: str,
    data: bytes, declared_mime: str | None, settings: DocumentSettings,
) -> tuple[PrivateDocument, PrivateDocumentVersion, bool]:
    """Returns (document, version, deduplicated)."""
    await load_matter(session, matter_id, owner_user_id)
    detected = validate_upload(data, declared_mime, settings)
    sha = hashlib.sha256(data).hexdigest()
    existing = (await session.execute(
        select(PrivateDocument, PrivateDocumentVersion)
        .join(PrivateDocumentVersion, PrivateDocumentVersion.document_id == PrivateDocument.id)
        .where(
            PrivateDocument.owner_user_id == owner_user_id,
            PrivateDocument.matter_id == matter_id,
            PrivateDocument.state == "active",
            PrivateDocumentVersion.sha256 == sha,
            PrivateDocumentVersion.superseded.is_(False),
            PrivateDocumentVersion.state.notin_([states.REJECTED, states.FAILED]),
        ).order_by(PrivateDocument.created_at)
    )).first()
    if existing is not None:
        return existing[0], existing[1], True
    doc = PrivateDocument(owner_user_id=owner_user_id, matter_id=matter_id)
    session.add(doc)
    await session.flush()
    version = await _store_version(
        session, storage, doc=doc, data=data, detected=detected, supersedes=None)
    log.info("document version created version=%s", version.id)
    return doc, version, False


async def replace_document(
    session: AsyncSession, storage: ObjectStorage, *, owner_user_id: str, matter_id: str,
    document_id: str, data: bytes, declared_mime: str | None, settings: DocumentSettings,
) -> tuple[PrivateDocumentVersion, bool]:
    doc = await load_document(
        session, owner_user_id=owner_user_id, matter_id=matter_id,
        document_id=document_id, lock=True)
    detected = validate_upload(data, declared_mime, settings)
    sha = hashlib.sha256(data).hexdigest()
    current = await current_version(session, doc.id)
    if current is not None and current.sha256 == sha and current.state not in (
            states.REJECTED, states.FAILED):
        return current, True
    version = await _store_version(
        session, storage, doc=doc, data=data, detected=detected, supersedes=current)
    if current is not None:
        current.superseded = True
        current.retention_state = "invalidated"
        await _invalidate_dependents(session, doc, only_version_id=current.id)
    doc.revision += 1
    await session.flush()
    return version, False


async def _invalidate_dependents(
    session: AsyncSession, doc: PrivateDocument, *, only_version_id: str | None = None
) -> None:
    """Invalidate extractions, anchors and facts. Original bytes are never touched here."""
    vq = select(PrivateDocumentVersion.id).where(PrivateDocumentVersion.document_id == doc.id)
    if only_version_id:
        vq = vq.where(PrivateDocumentVersion.id == only_version_id)
    eq = select(ExtractionVersion.id).where(ExtractionVersion.document_version_id.in_(vq))
    aq = select(PrivateDocumentAnchor.id).where(
        PrivateDocumentAnchor.extraction_version_id.in_(eq))
    await session.execute(
        update(DocumentFact).where(
            DocumentFact.anchor_id.in_(aq), DocumentFact.state != "invalidated"
        ).values(state="invalidated").execution_options(synchronize_session=False))
    await session.execute(
        update(PrivateDocumentAnchor).where(PrivateDocumentAnchor.id.in_(aq))
        .values(valid=False).execution_options(synchronize_session=False))
    version_ids = list((await session.execute(vq)).scalars())
    await invalidation.invalidate_readings(
        session, document_version_ids=version_ids, reason="document_changed")
    # Answers and key-fact runs quote the text that is going away.
    from app.documents import work  # local: work imports this module

    await work.erase_for_versions(session, version_ids)
    # Assessments that cited a clause of these versions no longer describe the
    # document the user now has (or no longer has).
    from app.legal.assessment import DependencyEvent
    from app.research import dependents

    await dependents.mark_stale(
        session, matter_id=doc.matter_id,
        events=[DependencyEvent("document_version_superseded", vid) for vid in version_ids],
        reason="document_changed", now=datetime.now(UTC))
    await session.execute(
        update(ExtractionVersion).where(ExtractionVersion.id.in_(eq))
        .values(status="invalidated", text_content=None, revision_map=None)
        .execution_options(synchronize_session=False))


async def tombstone_document(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, document_id: str,
) -> None:
    """Mark the document deleted and invalidate what was derived from it.

    The stored originals are not touched here: bytes cannot be un-deleted if this
    transaction rolls back. The caller commits, then calls `purge_originals`.
    """
    doc = await load_document(
        session, owner_user_id=owner_user_id, matter_id=matter_id,
        document_id=document_id, lock=True)
    doc.state = "tombstoned"
    doc.tombstoned_at = datetime.now(UTC)
    await _invalidate_dependents(session, doc)
    await session.execute(
        update(PrivateDocumentVersion).where(PrivateDocumentVersion.document_id == doc.id)
        .values(retention_state="tombstoned").execution_options(synchronize_session=False))
    await session.execute(
        update(ReviewScope).where(
            ReviewScope.owner_user_id == owner_user_id, ReviewScope.matter_id == matter_id,
            ReviewScope.state == "active",
        ).values(state="invalidated").execution_options(synchronize_session=False))
    doc.revision += 1
    await session.flush()


async def purge_originals(
    session: AsyncSession, storage: ObjectStorage | None, *,
    document_id: str | None = None, matter_id: str | None = None, limit: int = 50,
) -> int:
    """Delete the stored originals of deleted documents; returns how many went.

    A version keeps its storage reference until its bytes are confirmed gone, so
    a failed delete is found and retried by the reconcile sweep instead of being
    logged once and forgotten. Commits its own work.
    """
    if storage is None:
        return 0
    query = select(PrivateDocumentVersion).where(
        PrivateDocumentVersion.retention_state == "tombstoned",
        PrivateDocumentVersion.storage_ref.is_not(None),
    )
    if document_id is not None:
        query = query.where(PrivateDocumentVersion.document_id == document_id)
    if matter_id is not None:
        query = query.where(PrivateDocumentVersion.matter_id == matter_id)
    versions = (await session.execute(
        query.order_by(PrivateDocumentVersion.id).limit(limit)
        .with_for_update(skip_locked=True).execution_options(populate_existing=True)
    )).scalars().all()
    purged = 0
    for version in versions:
        assert version.storage_ref is not None
        try:
            await storage.delete(version.storage_ref)
        except Exception:  # noqa: BLE001 - never leak provider detail
            log.warning("document original delete failed version=%s", version.id)
            continue
        version.storage_ref = None
        purged += 1
    await session.commit()
    return purged


# --- Fenced transitions -----------------------------------------------------
async def lock_active_version(
    session: AsyncSession, version_id: str
) -> PrivateDocumentVersion:
    """Lock a version for a job step; StaleJob if tombstoned/superseded/invalidated."""
    v = (await session.execute(
        select(PrivateDocumentVersion).where(PrivateDocumentVersion.id == version_id)
        .with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if v is None:
        raise StaleJob("version missing")
    doc = (await session.execute(
        select(PrivateDocument).where(PrivateDocument.id == v.document_id)
        .with_for_update().execution_options(populate_existing=True)
    )).scalar_one()
    if doc.state != "active" or v.retention_state != "retained" or v.superseded:
        raise StaleJob("version no longer active")
    return v


async def transition(
    session: AsyncSession, v: PrivateDocumentVersion, target: str,
    *, reason: str | None = None,
) -> None:
    states.check_transition(v.state, target)
    v.state = target
    v.state_reason = reason
    v.revision += 1
    await session.flush()


async def apply_scan_result(
    session: AsyncSession, version_id: str, *, result_id: str, verdict: str
) -> str:
    """quarantined -> scanning -> extracting only via a scanner result.

    Returns 'applied', 'duplicate' or 'ignored'. Redelivery of the same result id
    is a no-op; a result for a version no longer quarantined changes nothing.
    """
    v = await lock_active_version(session, version_id)
    if v.scan_result_id == result_id:
        return "duplicate"
    if v.state != states.QUARANTINED:
        return "ignored"
    v.scan_result_id = result_id
    v.scan_verdict = verdict
    if verdict == "clean":
        await transition(session, v, states.SCANNING)
        await transition(session, v, states.EXTRACTING)
    elif verdict == "infected":
        await transition(session, v, states.REJECTED, reason="malware_detected")
    else:
        # Scanner error: stay quarantined; the result id is still recorded.
        v.state_reason = "scan_error"
        await session.flush()
    return "applied"


# --- Facts ------------------------------------------------------------------
async def load_anchor_owned(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, anchor_id: str
) -> PrivateDocumentAnchor:
    a = (await session.execute(select(PrivateDocumentAnchor).where(
        PrivateDocumentAnchor.id == anchor_id,
        PrivateDocumentAnchor.owner_user_id == owner_user_id,
        PrivateDocumentAnchor.matter_id == matter_id,
        PrivateDocumentAnchor.valid.is_(True),
    ))).scalar_one_or_none()
    if a is None:
        raise DocumentNotFound("anchor not accessible")
    return a


def _anchor_reading_label(
    anchor: PrivateDocumentAnchor,
    ext: ExtractionVersion,
    live_readings: list[Any],
) -> str:
    """Resolve the reading label for an anchor (Requirement 15.4).

    Labels: `selected_text`, `proposed_insertion`, `proposed_deletion`, `commentary`.
    """
    rev_map = ext.revision_map if isinstance(ext.revision_map, dict) else None
    revisions = rev_map.get("revisions", []) if rev_map else []
    selected_rev_ids: set[str] = set()
    active_views: set[str] = set()
    for r in live_readings:
        active_views.add(getattr(r, "view", ""))
        selected_rev_ids.update(getattr(r, "selected_revision_ids", []) or [])

    for rev in revisions:
        if not isinstance(rev, dict):
            continue
        rev_ref = rev.get("block_ref") or rev.get("ref")
        rev_start = rev.get("byte_start")
        rev_end = rev.get("byte_end")
        overlaps = (
            isinstance(rev_start, int)
            and isinstance(rev_end, int)
            and rev_start < anchor.byte_end
            and rev_end > anchor.byte_start
        )
        if (rev_ref and rev_ref == anchor.block_ref) or overlaps:
            kind = str(rev.get("kind") or rev.get("type") or "").lower()
            rev_id = str(rev.get("id") or "")
            if kind in ("comment", "commentary"):
                return "commentary"
            if kind in ("ins", "insert", "insertion", "proposed_insertion"):
                if "proposed_changes_applied" in active_views and (
                    not selected_rev_ids or rev_id in selected_rev_ids
                ):
                    return "selected_text"
                return "proposed_insertion"
            if kind in ("del", "delete", "deletion", "proposed_deletion"):
                return "proposed_deletion"
    return "selected_text"


async def inspect_anchor(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, anchor_id: str
) -> dict[str, Any]:
    """Return an anchor's verified quote, locator and labels (Requirement 15).

    Verifies ownership, matter match, active retention, non-invalidated extraction
    and exact SHA-256 `quote_hash` match. Any failure raises DocumentNotFound (404)
    without revealing which condition failed. Never exposes object names or URLs.
    """
    anchor = await load_anchor_owned(
        session, owner_user_id=owner_user_id, matter_id=matter_id, anchor_id=anchor_id
    )
    ext = await session.get(ExtractionVersion, anchor.extraction_version_id)
    if ext is None or ext.status == "invalidated" or ext.text_content is None:
        raise DocumentNotFound("anchor not accessible")
    version = await session.get(PrivateDocumentVersion, ext.document_version_id)
    if (
        version is None
        or version.owner_user_id != owner_user_id
        or version.matter_id != matter_id
        or version.retention_state != "retained"
    ):
        raise DocumentNotFound("anchor not accessible")
    doc = await session.get(PrivateDocument, version.document_id)
    if doc is None or doc.owner_user_id != owner_user_id or doc.state == "tombstoned":
        raise DocumentNotFound("anchor not accessible")

    raw = ext.text_content.encode("utf-8")
    if not (0 <= anchor.byte_start <= anchor.byte_end <= len(raw)):
        raise DocumentNotFound("anchor not accessible")
    quote_bytes = raw[anchor.byte_start : anchor.byte_end]
    if hashlib.sha256(quote_bytes).hexdigest() != anchor.quote_hash:
        raise DocumentNotFound("anchor not accessible")
    try:
        quote = quote_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise DocumentNotFound("anchor not accessible") from None

    from app.models.documents import LIVE_STATES, DocumentReadingVersion

    live_readings = list(
        (
            await session.execute(
                select(DocumentReadingVersion)
                .where(
                    DocumentReadingVersion.document_version_id == version.id,
                    DocumentReadingVersion.owner_user_id == owner_user_id,
                    DocumentReadingVersion.matter_id == matter_id,
                    DocumentReadingVersion.state.in_(LIVE_STATES),
                )
                .order_by(
                    DocumentReadingVersion.created_at.desc(),
                    DocumentReadingVersion.id.desc(),
                )
            )
        )
        .scalars()
        .all()
    )
    ocr_label = (
        "ocr_text_unverified"
        if ext.ocr_version or "ocr_text_unverified" in (ext.warnings or [])
        else None
    )
    reading_label = _anchor_reading_label(anchor, ext, live_readings)
    return {
        "id": anchor.id,
        "matter_id": anchor.matter_id,
        "document_id": version.document_id,
        "document_version_id": version.id,
        "extraction_version_id": ext.id,
        "reading_version_ids": [r.id for r in live_readings],
        "locator": {
            "block_kind": anchor.block_kind,
            "block_ref": anchor.block_ref,
            "page": anchor.page,
            "printed_page_label": anchor.printed_page_label,
            "bbox": anchor.bbox,
            "byte_start": anchor.byte_start,
            "byte_end": anchor.byte_end,
        },
        "quote": quote,
        "quote_hash": anchor.quote_hash,
        "extraction_status": ext.status,
        "ocr_label": ocr_label,
        "reading_label": reading_label,
    }


async def propose_fact(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, anchor_id: str,
    assertion: str, assertion_kind: str = "contract_language",
    uncertainty: float | None = None,
) -> DocumentFact:
    if assertion_kind not in ("contract_language", "event_occurred"):
        raise DocumentRejected("bad_assertion_kind")
    await load_anchor_owned(
        session, owner_user_id=owner_user_id, matter_id=matter_id, anchor_id=anchor_id)
    fact = DocumentFact(
        owner_user_id=owner_user_id, matter_id=matter_id, anchor_id=anchor_id,
        assertion=assertion, assertion_kind=assertion_kind, uncertainty=uncertainty)
    session.add(fact)
    await session.flush()
    return fact


async def list_facts(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, document_id: str,
) -> list[DocumentFact]:
    await load_document(
        session, owner_user_id=owner_user_id, matter_id=matter_id, document_id=document_id)
    vq = select(PrivateDocumentVersion.id).where(
        PrivateDocumentVersion.document_id == document_id)
    eq = select(ExtractionVersion.id).where(ExtractionVersion.document_version_id.in_(vq))
    aq = select(PrivateDocumentAnchor.id).where(
        PrivateDocumentAnchor.extraction_version_id.in_(eq))
    return list((await session.execute(
        select(DocumentFact).where(
            DocumentFact.owner_user_id == owner_user_id,
            DocumentFact.matter_id == matter_id,
            DocumentFact.anchor_id.in_(aq),
        ).order_by(DocumentFact.created_at, DocumentFact.id)
    )).scalars().all())


# The longest text a review screen is sent; longer documents are cut there and
# say so. Found points past the cut are still listed, just not highlighted.
REVIEW_TEXT_MAX_CHARS = 200_000


async def document_text(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, document_id: str,
) -> dict[str, Any]:
    """The current version's extracted text, its blocks (`anchors`, for opening a
    cited passage) and where its found points sit (`points`), for the owner's
    review screen.

    Same checks as anchor inspection: owner, matter, active document, retained
    and model-eligible current version, a non-invalidated extraction, and each
    anchor's quote hash. Anything else is DocumentNotFound (404) without saying
    which check failed. Offsets are in characters of the returned text, not
    bytes. Never exposes storage references.
    """
    await load_document(
        session, owner_user_id=owner_user_id, matter_id=matter_id, document_id=document_id)
    version = (await session.execute(select(PrivateDocumentVersion).where(
        PrivateDocumentVersion.document_id == document_id,
        PrivateDocumentVersion.owner_user_id == owner_user_id,
        PrivateDocumentVersion.matter_id == matter_id,
        PrivateDocumentVersion.superseded.is_(False),
    ).order_by(PrivateDocumentVersion.created_at.desc(), PrivateDocumentVersion.id.desc())
    )).scalars().first()
    if (version is None or version.retention_state != "retained"
            or version.state not in states.MODEL_ELIGIBLE):
        raise DocumentNotFound("document text not accessible")
    ext = (await session.execute(select(ExtractionVersion).where(
        ExtractionVersion.document_version_id == version.id,
        ExtractionVersion.status != "invalidated",
        ExtractionVersion.text_content.is_not(None),
    ).order_by(ExtractionVersion.created_at.desc(), ExtractionVersion.id.desc())
    )).scalars().first()
    if ext is None or ext.text_content is None:
        raise DocumentNotFound("document text not accessible")

    raw = ext.text_content.encode("utf-8")
    full_chars = len(ext.text_content)
    text = ext.text_content[:REVIEW_TEXT_MAX_CHARS]
    anchors = list((await session.execute(select(PrivateDocumentAnchor).where(
        PrivateDocumentAnchor.extraction_version_id == ext.id,
        PrivateDocumentAnchor.owner_user_id == owner_user_id,
        PrivateDocumentAnchor.matter_id == matter_id,
        PrivateDocumentAnchor.valid.is_(True),
    ).order_by(PrivateDocumentAnchor.byte_start, PrivateDocumentAnchor.id))).scalars().all())
    located: list[dict[str, Any]] = []
    for a in anchors:
        if not (0 <= a.byte_start <= a.byte_end <= len(raw)):
            continue
        quote = raw[a.byte_start:a.byte_end]
        if hashlib.sha256(quote).hexdigest() != a.quote_hash:
            continue
        try:
            start = len(raw[:a.byte_start].decode("utf-8"))
            end = start + len(quote.decode("utf-8"))
        except UnicodeDecodeError:
            continue
        located.append({
            "anchor_id": a.id, "start": start, "end": end,
            "page": a.page, "printed_page_label": a.printed_page_label,
            "in_text": end <= len(text),
        })
    return {
        "document_id": document_id, "version_id": version.id,
        "page_count": version.page_count, "text": text,
        "truncated": full_chars > len(text), "anchors": located,
        "points": await _fact_points(session, anchors, raw, located, len(text)),
        "ocr_unverified": "ocr_text_unverified" in (ext.warnings or []),
    }


async def _fact_points(
    session: AsyncSession, anchors: list[PrivateDocumentAnchor], raw: bytes,
    located: list[dict[str, Any]], shown_chars: int,
) -> list[dict[str, Any]]:
    """Where each live found point sits: its exact quote when it has one, else
    its whole block. Only these are highlighted on the review screen."""
    by_anchor = {a["anchor_id"]: a for a in located}
    facts = (await session.execute(select(DocumentFact).where(
        DocumentFact.anchor_id.in_([a.id for a in anchors]),
        DocumentFact.state.in_(("candidate", "confirmed")),
    ).order_by(DocumentFact.created_at, DocumentFact.id))).scalars().all()
    blocks = {a.id: a for a in anchors}
    points: list[dict[str, Any]] = []
    for f in facts:
        where = by_anchor.get(f.anchor_id)
        if where is None:
            continue
        start, end = where["start"], where["end"]
        block = blocks[f.anchor_id]
        if (f.quote_start is not None and f.quote_end is not None
                and block.byte_start <= f.quote_start < f.quote_end <= block.byte_end
                and f.quote_end <= len(raw)):
            try:
                start = len(raw[:f.quote_start].decode("utf-8"))
                end = start + len(raw[f.quote_start:f.quote_end].decode("utf-8"))
            except UnicodeDecodeError:
                pass
        points.append({
            "fact_id": f.id, "anchor_id": f.anchor_id, "start": start, "end": end,
            "page": where["page"], "printed_page_label": where["printed_page_label"],
            "in_text": end <= shown_chars,
        })
    return points


async def decide_fact(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, fact_id: str,
    decision: str,
) -> DocumentFact:
    """Confirm or reject a candidate. Anything but a live candidate is a conflict."""
    if decision not in ("confirmed", "rejected"):
        raise DocumentRejected("bad_decision")
    fact = (await session.execute(
        select(DocumentFact).where(
            DocumentFact.id == fact_id, DocumentFact.owner_user_id == owner_user_id,
            DocumentFact.matter_id == matter_id,
        ).with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if fact is None:
        raise DocumentNotFound("fact not accessible")
    await load_anchor_owned(
        session, owner_user_id=owner_user_id, matter_id=matter_id, anchor_id=fact.anchor_id)
    if fact.state == decision:
        return fact
    if fact.state != "candidate":
        raise DocumentRejected("fact_not_candidate")
    fact.state = decision
    fact.revision += 1
    await session.flush()
    if decision == "confirmed":
        await _confirm_matter_fact(session, fact, owner_user_id=owner_user_id)
    return fact


async def _confirm_matter_fact(
    session: AsyncSession, fact: DocumentFact, *, owner_user_id: str,
) -> None:
    """A confirmed key fact from a document is also a confirmed matter fact, so
    the chat and research use it like any fact the person confirmed (flush only).

    It is linked, not duplicated, when the matter already has that fact with the
    same value, and left alone when the matter has a different confirmed value
    for the key: the person settles that in the chat, not here."""
    if not fact.fact_key or not fact.fact_value or fact.matter_fact_id:
        return
    from app.models.inquiry import Fact
    from app.services import inquiry_service

    current = (await session.execute(select(Fact).where(
        Fact.inquiry_id == fact.matter_id, Fact.key == fact.fact_key,
        Fact.confirmation_state == inquiry_service.CONFIRMED,
        Fact.retention_state == "normal",
    ).order_by(Fact.created_at.desc(), Fact.id.desc()))).scalars().first()
    if current is not None:
        if " ".join(current.value.split()).casefold() == " ".join(
                fact.fact_value.split()).casefold():
            fact.matter_fact_id = current.id
            await session.flush()
        return
    from app.services.extraction import is_controlled

    anchor = await session.get(PrivateDocumentAnchor, fact.anchor_id)
    ext = await session.get(ExtractionVersion, anchor.extraction_version_id) if anchor else None
    version = (await session.get(PrivateDocumentVersion, ext.document_version_id)
               if ext else None)
    quote = None
    if (ext is not None and ext.text_content and fact.quote_start is not None
            and fact.quote_end is not None):
        raw = ext.text_content.encode("utf-8")
        if 0 <= fact.quote_start <= fact.quote_end <= len(raw):
            quote = raw[fact.quote_start:fact.quote_end].decode("utf-8", errors="ignore") or None
    row = await inquiry_service.add_fact(
        session, inquiry_id=fact.matter_id, owner_user_id=owner_user_id,
        fact=inquiry_service.FactInput(
            key=fact.fact_key, value=fact.fact_value, origin=inquiry_service.EXTRACTED,
            confirmed=True, source_quote=quote, controlled_key=is_controlled(fact.fact_key)),
        commit=False)
    if version is not None:
        row.source_pointer = f"document:{version.document_id}"
    fact.matter_fact_id = row.id
    await session.flush()


# --- Review scope -----------------------------------------------------------
# A Word file has no fixed pages. For the per-review page limit it counts as one
# page for every this many characters of its text.
DOCX_CHARS_PER_PAGE = 3000


async def _pages_for_limit(session: AsyncSession, v: PrivateDocumentVersion) -> int | None:
    if v.page_count is not None:
        return v.page_count
    if v.detected_type != "docx":
        return None
    ext = (await session.execute(select(ExtractionVersion).where(
        ExtractionVersion.document_version_id == v.id,
        ExtractionVersion.status != "invalidated",
    ).order_by(ExtractionVersion.created_at.desc()))).scalars().first()
    if ext is None or ext.text_content is None:
        return None
    return max(1, -(-len(ext.text_content) // DOCX_CHARS_PER_PAGE))


async def create_review_scope(
    session: AsyncSession, *, owner_user_id: str, matter_id: str,
    document_version_ids: list[str], settings: DocumentSettings,
    objective: str | None = None, reading_version_ids: list[str] | None = None,
    contract_set_version_id: str | None = None,
) -> ReviewScope:
    await load_matter(session, matter_id, owner_user_id)
    if not document_version_ids and not (reading_version_ids or contract_set_version_id):
        raise DocumentRejected("empty_scope")
    rows = (await session.execute(
        select(PrivateDocumentVersion).where(
            PrivateDocumentVersion.id.in_(document_version_ids),
            PrivateDocumentVersion.owner_user_id == owner_user_id,
            PrivateDocumentVersion.matter_id == matter_id,
            PrivateDocumentVersion.retention_state == "retained",
            PrivateDocumentVersion.superseded.is_(False),
        ))).scalars().all() if document_version_ids else []
    if len(rows) != len(set(document_version_ids)):
        raise DocumentNotFound("document version not accessible")
    if any(v.state not in states.MODEL_ELIGIBLE for v in rows):
        raise DocumentRejected("version_not_ready")
    pages = [await _pages_for_limit(session, v) for v in rows]
    if any(p is None for p in pages):
        raise DocumentRejected("page_count_unknown")
    if sum(p or 0 for p in pages) > settings.max_pages_per_review:
        raise DocumentRejected("review_page_limit")
    reading_ids = set(reading_version_ids or [])
    missing_schedules: list[str] = []
    if not reading_ids and not contract_set_version_id:
        # Nothing chosen by hand: each document is read the way the person
        # relies on it, which for a clean upload is as uploaded.
        from app.documents import readings  # local: readings imports this module
        from app.models.documents import DocumentReadingVersion as _Reading

        for v in rows:
            await readings.ensure_default_reading(session, v)
            reading_ids.update((await session.execute(select(_Reading.id).where(
                _Reading.document_version_id == v.id, _Reading.state == "confirmed",
            ))).scalars())
    if reading_ids or contract_set_version_id:
        from app.documents import contract_sets  # local: contract_sets imports this module

        if contract_set_version_id:
            cs = await contract_sets.load_contract_set(
                session, owner_user_id=owner_user_id, matter_id=matter_id,
                set_id=contract_set_version_id)
            if cs.state != "confirmed":
                raise DocumentRejected("set_not_current")
            reading_ids |= {m.reading_version_id
                            for m in await contract_sets.members_of(session, cs.id)}
            missing_schedules = [g["label"] for g in cs.gaps
                                 if g.get("kind") == "missing_schedule"]
        from app.models.documents import DocumentReadingVersion

        picked = (await session.execute(
            select(DocumentReadingVersion).where(
                DocumentReadingVersion.id.in_(reading_ids),
                DocumentReadingVersion.owner_user_id == owner_user_id,
                DocumentReadingVersion.matter_id == matter_id,
            ))).scalars().all()
        if len(picked) != len(reading_ids):
            raise DocumentNotFound("reading not accessible")
        if any(r.state != "confirmed" for r in picked):
            raise DocumentRejected("reading_not_confirmed")
        if any(r.document_version_id not in set(document_version_ids) for r in picked):
            raise DocumentRejected("reading_not_in_scope")
    if not document_version_ids:
        raise DocumentRejected("empty_scope")
    scope = ReviewScope(
        owner_user_id=owner_user_id, matter_id=matter_id,
        document_version_ids=sorted(set(document_version_ids)), objective=objective,
        reading_version_ids=sorted(reading_ids),
        contract_set_version_id=contract_set_version_id,
        missing_schedules=missing_schedules)
    session.add(scope)
    await session.flush()
    return scope


async def list_review_scopes(
    session: AsyncSession, *, owner_user_id: str, matter_id: str
) -> list[ReviewScope]:
    await load_matter(session, matter_id, owner_user_id)
    return list(
        (
            await session.execute(
                select(ReviewScope)
                .where(
                    ReviewScope.owner_user_id == owner_user_id,
                    ReviewScope.matter_id == matter_id,
                )
                .order_by(ReviewScope.created_at.desc(), ReviewScope.id.desc())
            )
        )
        .scalars()
        .all()
    )


def version_summary(v: PrivateDocumentVersion, ext: ExtractionVersion | None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": v.id, "state": v.state, "state_reason": v.state_reason,
        "detected_type": v.detected_type, "size_bytes": v.size_bytes,
        "page_count": v.page_count, "sha256": v.sha256,
        "uploaded_at": v.uploaded_at.isoformat() if v.uploaded_at else None,
        "supersedes_id": v.supersedes_id, "superseded": v.superseded,
        "retention_state": v.retention_state,
        "model_eligible": v.state in states.MODEL_ELIGIBLE and v.retention_state == "retained",
        "extraction": None,
    }
    if ext is not None:
        out["extraction"] = {
            "id": ext.id, "status": ext.status, "parser_version": ext.parser_version,
            "ocr_version": ext.ocr_version, "language": ext.language,
            "pages_attempted": ext.pages_attempted, "pages_recovered": ext.pages_recovered,
            "missing_pages": ext.missing_pages, "warnings": ext.warnings,
            "has_tracked_changes": ext.has_tracked_changes, "has_comments": ext.has_comments,
            "whole_document_coverage": ext.status == "complete" and not ext.missing_pages,
        }
    return out
