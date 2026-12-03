"""DocumentReadingVersion: the owner's selected view of one extraction (docs/11 s4).

Rules enforced here:
- A file with pending edits (tracked changes or comments) is read only the way
  the person explicitly chose; pending edits are never silently accepted or
  rejected. A clean file can only be read as uploaded, so its upload is the
  choice: `ensure_default_reading` records that reading, confirmed.
- Only views the parser can render mechanically are available. The extracted text
  of a revision-bearing DOCX contains proposed insertions and omits proposed
  deletions, so only `proposed_changes_applied` is renderable for it. Anything the
  parser cannot cover is recorded as an unsupported feature and the reading can
  never be confirmed ("confirmation selects evidence; it cannot attest away an
  unsupported feature").
- The reading hash is canonical (hashing.py) and binds document, extraction and
  revision-map hashes plus the view, so changing the view changes the hash even
  when the file bytes are unchanged.

Services flush(); callers commit. Errors carry codes only, never content.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.documents import invalidation, service, states
from app.documents.hashing import sha256_hex
from app.models.documents import (
    LIVE_STATES,
    DocumentReadingVersion,
    ExtractionVersion,
    PrivateDocument,
    PrivateDocumentAnchor,
    PrivateDocumentVersion,
)

SCHEMA = "document-reading-1"
VIEWS = ("as_authored", "proposed_changes_applied", "proposed_changes_rejected",
         "confirmed_clean_copy")
ELIGIBLE_STATES = frozenset({states.NEEDS_CONFIRMATION, states.READY, states.PARTIAL})
OMITTED_WARNINGS = frozenset({
    "headers_footers_footnotes_endnotes_not_extracted",
    "pages_without_text_layer_need_ocr", "ocr_not_configured",
})
# How each revision kind relates to the extracted (selected) text of the applied view.
REVISION_ROLE = {
    "insert": ("proposed_insertion", True),
    "move_to": ("proposed_move_target", True),
    "delete": ("proposed_deletion", False),
    "move_from": ("proposed_move_source", False),
    "format": ("formatting_change", True),
}


def revision_map_of(ext: ExtractionVersion) -> dict[str, Any]:
    if ext.revision_map is None:
        return {"schema": 1, "revisions": [], "detection": "unavailable"}
    return ext.revision_map


def revision_map_hash(ext: ExtractionVersion) -> str:
    return sha256_hex(revision_map_of(ext))


def derive_features(ext: ExtractionVersion) -> tuple[list[str], list[str], list[str]]:
    """(detected, omitted, unsupported) feature codes for an extraction."""
    warnings = set(ext.warnings or [])
    detected: list[str] = []
    if ext.has_tracked_changes:
        detected.append("tracked_changes")
    if ext.has_comments:
        detected.append("comments")
    omitted = {w for w in warnings if w in OMITTED_WARNINGS}
    if ext.status == "partial":
        omitted.add("extraction_partial")
    if ext.missing_pages:
        omitted.add("pages_not_extracted")
    unsupported: list[str] = []
    if "ocr_uncertain_words" in warnings:
        unsupported.append("ocr_uncertain_words")
    if ext.has_tracked_changes and ext.revision_map is None:
        unsupported.append("revision_map_unavailable")
    if "tracked_changes_in_unextracted_parts" in warnings:
        unsupported.append("revisions_in_unextracted_parts")
    return sorted(detected), sorted(omitted), sorted(unsupported)


def view_availability(ext: ExtractionVersion, view: str) -> tuple[bool, str | None]:
    """Whether the parser can render `view` for this extraction, and why not."""
    tracked = ext.has_tracked_changes
    if view == "proposed_changes_applied":
        if not tracked:
            return False, "no_tracked_changes"
        if ext.revision_map is None:
            return False, "revision_map_unavailable"
        if not ext.revision_map.get("revisions"):
            return False, "revisions_not_mapped"
        return True, None
    if view in ("proposed_changes_rejected", "as_authored") and tracked:
        # The extracted text already contains the proposals; the original wording
        # is not reconstructible. Ask for a clean copy instead.
        return False, "view_not_renderable"
    if view == "proposed_changes_rejected":
        return False, "no_tracked_changes"
    if view == "confirmed_clean_copy" and (tracked or ext.has_comments):
        return False, "document_has_revisions"
    return True, None


def _anchor_descriptor(a: PrivateDocumentAnchor) -> dict[str, Any]:
    return {"block_ref": a.block_ref, "byte_start": a.byte_start, "byte_end": a.byte_end,
            "quote_hash": a.quote_hash}


def reading_hash_payload(
    *, document_sha256: str, extraction_hash: str, rev_map_hash: str, view: str,
    selected_revision_ids: list[str], detected: list[str], omitted: list[str],
    unsupported: list[str], alternatives: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema": SCHEMA, "document_sha256": document_sha256,
        "extraction_hash": extraction_hash, "revision_map_hash": rev_map_hash,
        "view": view, "selected_revision_ids": sorted(selected_revision_ids),
        "detected_features": sorted(detected), "omitted_features": sorted(omitted),
        "unsupported_features": sorted(unsupported),
        "alternative_anchors": sorted(alternatives, key=lambda d: sha256_hex(d)),
    }


async def _active_extraction(
    session: AsyncSession, version_id: str
) -> ExtractionVersion | None:
    return (await session.execute(
        select(ExtractionVersion).where(
            ExtractionVersion.document_version_id == version_id,
            ExtractionVersion.status != "invalidated",
        ).order_by(ExtractionVersion.created_at.desc()))).scalars().first()


async def _anchors_for(
    session: AsyncSession, ext: ExtractionVersion
) -> list[PrivateDocumentAnchor]:
    return list((await session.execute(
        select(PrivateDocumentAnchor).where(
            PrivateDocumentAnchor.extraction_version_id == ext.id,
            PrivateDocumentAnchor.valid.is_(True),
        ).order_by(PrivateDocumentAnchor.byte_start, PrivateDocumentAnchor.id)
    )).scalars())


def _revision_view(rev: dict[str, Any], anchors_by_ref: dict[str, str]) -> dict[str, Any]:
    role, in_text = REVISION_ROLE.get(rev["kind"], ("unknown", False))
    return {
        "id": rev["id"], "kind": rev["kind"], "label": role,
        "in_selected_text_when_applied": in_text,
        "block_ref": rev.get("block_ref"),
        "anchor_id": anchors_by_ref.get(rev.get("block_ref") or ""),
        "text": rev.get("text"), "text_hash": rev.get("text_hash"),
        # Unverified document metadata, never an identity assertion.
        "unverified_author": rev.get("author"), "unverified_date": rev.get("date"),
    }


async def candidates(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, document_id: str,
) -> dict[str, Any]:
    """Permitted candidate views, warnings and the exact hashes a selection binds."""
    await service.load_matter(session, matter_id, owner_user_id)
    doc = await service.load_document(
        session, owner_user_id=owner_user_id, matter_id=matter_id, document_id=document_id)
    version = await service.current_version(session, doc.id)
    out: dict[str, Any] = {
        "document_id": doc.id, "document_version_id": version.id if version else None,
        "ready_for_selection": False, "blocked_reason": None, "views": [], "revisions": [],
        "extraction_version_id": None, "document_sha256": None, "extraction_hash": None,
        "revision_map_hash": None, "detected_features": [], "omitted_features": [],
        "unsupported_features": [], "warnings": [], "readings": [],
    }
    if version is None or version.retention_state != "retained":
        out["blocked_reason"] = "version_not_current"
        return out
    out["document_sha256"] = version.sha256
    rows = await list_readings(
        session, owner_user_id=owner_user_id, matter_id=matter_id, document_id=document_id)
    out["readings"] = [reading_json(r) for r in rows]
    ext = await _active_extraction(session, version.id)
    if version.state not in ELIGIBLE_STATES or ext is None:
        out["blocked_reason"] = "extraction_not_ready"
        return out
    detected, omitted, unsupported = derive_features(ext)
    anchors = await _anchors_for(session, ext)
    by_ref = {a.block_ref: a.id for a in anchors}
    rmap = revision_map_of(ext)
    all_ids = [r["id"] for r in rmap.get("revisions", [])]
    views = []
    for v in VIEWS:
        ok, reason = view_availability(ext, v)
        views.append({
            "view": v, "available": ok, "reason": reason,
            "requires_revision_selection": ok and v == "proposed_changes_applied",
            "selectable_revision_ids": all_ids if ok and v == "proposed_changes_applied" else [],
        })
    out.update({
        "ready_for_selection": True, "extraction_version_id": ext.id,
        "extraction_hash": ext.extraction_hash, "revision_map_hash": revision_map_hash(ext),
        "views": views, "detected_features": detected, "omitted_features": omitted,
        "unsupported_features": unsupported, "warnings": list(ext.warnings or []),
        "revisions": [_revision_view(r, by_ref) for r in rmap.get("revisions", [])],
        "default_view": None,  # pending edits require an explicit choice: ask, do not default
    })
    return out


async def list_readings(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, document_id: str,
) -> list[DocumentReadingVersion]:
    await service.load_document(
        session, owner_user_id=owner_user_id, matter_id=matter_id, document_id=document_id)
    return list((await session.execute(
        select(DocumentReadingVersion).where(
            DocumentReadingVersion.owner_user_id == owner_user_id,
            DocumentReadingVersion.matter_id == matter_id,
            DocumentReadingVersion.document_id == document_id,
        ).order_by(DocumentReadingVersion.created_at, DocumentReadingVersion.id)
    )).scalars())


async def load_reading(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, reading_id: str,
    document_id: str | None = None, lock: bool = False,
) -> DocumentReadingVersion:
    stmt = select(DocumentReadingVersion).where(
        DocumentReadingVersion.id == reading_id,
        DocumentReadingVersion.owner_user_id == owner_user_id,
        DocumentReadingVersion.matter_id == matter_id,
    )
    if document_id is not None:
        stmt = stmt.where(DocumentReadingVersion.document_id == document_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise service.DocumentNotFound("reading not accessible")
    return row


async def create_reading(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, document_id: str,
    client_request_id: str, view: str, expected_extraction_hash: str,
    expected_revision_map_hash: str, selected_revision_ids: list[str] | None = None,
    alternative_anchor_ids: list[str] | None = None,
) -> tuple[DocumentReadingVersion, bool]:
    """Record a selection (unconfirmed). Returns (reading, created)."""
    await service.load_matter(session, matter_id, owner_user_id)
    selected = sorted(set(selected_revision_ids or []))
    extra_anchors = sorted(set(alternative_anchor_ids or []))
    request_hash = sha256_hex({
        "document_id": document_id, "view": view, "extraction_hash": expected_extraction_hash,
        "revision_map_hash": expected_revision_map_hash, "selected": selected,
        "alternative_anchor_ids": extra_anchors,
    })
    replay = (await session.execute(
        select(DocumentReadingVersion).where(
            DocumentReadingVersion.owner_user_id == owner_user_id,
            DocumentReadingVersion.client_request_id == client_request_id,
        ))).scalar_one_or_none()
    if replay is not None:
        if replay.request_hash != request_hash or replay.matter_id != matter_id:
            raise service.DocumentRejected("idempotency_conflict")
        return replay, False

    doc = await service.load_document(
        session, owner_user_id=owner_user_id, matter_id=matter_id, document_id=document_id,
        lock=True)
    version = await service.current_version(session, doc.id)
    if version is None:
        raise service.DocumentNotFound("document not accessible")
    try:
        version = await service.lock_active_version(session, version.id)
    except service.StaleJob:
        raise service.DocumentRejected("version_not_current") from None
    ext = await _active_extraction(session, version.id)
    if version.state not in ELIGIBLE_STATES or ext is None:
        raise service.DocumentRejected("extraction_not_ready")
    if view not in VIEWS:
        raise service.DocumentRejected("bad_view")
    if ext.extraction_hash != expected_extraction_hash:
        raise service.DocumentRejected("extraction_hash_mismatch")
    rev_hash = revision_map_hash(ext)
    if rev_hash != expected_revision_map_hash:
        raise service.DocumentRejected("revision_map_hash_mismatch")
    ok, _reason = view_availability(ext, view)
    if not ok:
        raise service.DocumentRejected("view_not_available")
    rmap = revision_map_of(ext)
    all_ids = sorted(r["id"] for r in rmap.get("revisions", []))
    if view == "proposed_changes_applied":
        if not selected:
            raise service.DocumentRejected("revision_selection_required")
        if selected != all_ids:
            # The extracted text is fixed; a partial selection cannot be rendered.
            raise service.DocumentRejected("revision_selection_unsupported")
    elif selected:
        raise service.DocumentRejected("revision_selection_unsupported")

    anchors = await _anchors_for(session, ext)
    by_id = {a.id: a for a in anchors}
    if any(a not in by_id for a in extra_anchors):
        raise service.DocumentNotFound("anchor not accessible")
    by_ref = {a.block_ref: a for a in anchors}
    alt: dict[str, PrivateDocumentAnchor] = {a: by_id[a] for a in extra_anchors}
    if view == "proposed_changes_applied":
        for rev in rmap.get("revisions", []):
            ref = rev.get("block_ref")
            if rev["kind"] != "format" and ref in by_ref:
                alt[by_ref[ref].id] = by_ref[ref]
    detected, omitted, unsupported = derive_features(ext)
    metadata = [
        {"revision_id": r["id"], "unverified_author": r.get("author"),
         "unverified_date": r.get("date")}
        for r in rmap.get("revisions", []) if r["id"] in selected
    ]
    rhash = sha256_hex(reading_hash_payload(
        document_sha256=ext.document_sha256, extraction_hash=ext.extraction_hash,
        rev_map_hash=rev_hash, view=view, selected_revision_ids=selected,
        detected=detected, omitted=omitted, unsupported=unsupported,
        alternatives=[_anchor_descriptor(a) for a in alt.values()]))

    live = (await session.execute(
        select(DocumentReadingVersion).where(
            DocumentReadingVersion.document_version_id == version.id,
            DocumentReadingVersion.state.in_(LIVE_STATES),
        ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if live is not None and live.reading_hash == rhash:
        return live, False
    if live is not None:
        live.state, live.state_reason = "superseded", "newer_selection"
        live.revision += 1
        await session.flush()
        await invalidation.cascade_from_readings(session, [live.id], reason="reading_superseded")
    reading = DocumentReadingVersion(
        owner_user_id=owner_user_id, matter_id=matter_id, document_id=doc.id,
        document_version_id=version.id, extraction_version_id=ext.id,
        client_request_id=client_request_id, request_hash=request_hash,
        document_sha256=ext.document_sha256, extraction_hash=ext.extraction_hash,
        revision_map_hash=rev_hash, view=view, selected_revision_ids=selected,
        detected_features=detected, omitted_features=omitted,
        unsupported_features=unsupported, revision_metadata=metadata,
        alternative_anchor_ids=sorted(alt), reading_hash=rhash, state="unconfirmed",
        supersedes_id=live.id if live is not None else None)
    session.add(reading)
    await session.flush()
    return reading, True


DEFAULT_VIEW = "as_authored"
# The default reading's request id: one per version, so a retried job or a
# concurrent request finds the same row instead of making a second one.
DEFAULT_REQUEST_PREFIX = "default:"


def is_clean(ext: ExtractionVersion) -> bool:
    """A file with no tracked changes or comments can only be read one way: as
    uploaded. The upload itself is the person's choice to rely on it."""
    return not ext.has_tracked_changes and not ext.has_comments


async def ensure_default_reading(
    session: AsyncSession, version: PrivateDocumentVersion,
) -> DocumentReadingVersion | None:
    """Record and confirm the as-uploaded reading of a clean version (flush only).

    Only for a retained, current version that passed its safety scan and was
    read (`ready` or `partial`), whose extraction has no tracked changes, no
    comments and nothing the parser could not cover. A document with pending
    edits still needs the person's explicit choice. Returns the live reading
    (existing or new), or None when no default applies. Idempotent.
    """
    if (version.superseded or version.retention_state != "retained"
            or version.state not in states.MODEL_ELIGIBLE):
        return None
    ext = await _active_extraction(session, version.id)
    if ext is None or not is_clean(ext):
        return None
    live = (await session.execute(
        select(DocumentReadingVersion).where(
            DocumentReadingVersion.document_version_id == version.id,
            DocumentReadingVersion.state.in_(LIVE_STATES),
        ))).scalar_one_or_none()
    if live is not None:
        return live
    detected, omitted, unsupported = derive_features(ext)
    if unsupported:
        return None
    rev_hash = revision_map_hash(ext)
    request_hash = sha256_hex({
        "document_id": version.document_id, "view": DEFAULT_VIEW,
        "extraction_hash": ext.extraction_hash, "revision_map_hash": rev_hash,
        "selected": [], "alternative_anchor_ids": [],
    })
    rhash = sha256_hex(reading_hash_payload(
        document_sha256=ext.document_sha256, extraction_hash=ext.extraction_hash,
        rev_map_hash=rev_hash, view=DEFAULT_VIEW, selected_revision_ids=[],
        detected=detected, omitted=omitted, unsupported=unsupported, alternatives=[]))
    reading = DocumentReadingVersion(
        owner_user_id=version.owner_user_id, matter_id=version.matter_id,
        document_id=version.document_id, document_version_id=version.id,
        extraction_version_id=ext.id,
        client_request_id=DEFAULT_REQUEST_PREFIX + version.id, request_hash=request_hash,
        document_sha256=ext.document_sha256, extraction_hash=ext.extraction_hash,
        revision_map_hash=rev_hash, view=DEFAULT_VIEW, selected_revision_ids=[],
        detected_features=detected, omitted_features=omitted, unsupported_features=[],
        revision_metadata=[], alternative_anchor_ids=[], reading_hash=rhash,
        state="confirmed", state_reason="as_uploaded",
        confirmed_by_user_id=version.owner_user_id, confirmed_at=datetime.now(UTC))
    try:
        async with session.begin_nested():
            session.add(reading)
            await session.flush()
    except IntegrityError:
        # A concurrent request recorded it first.
        return (await session.execute(
            select(DocumentReadingVersion).where(
                DocumentReadingVersion.document_version_id == version.id,
                DocumentReadingVersion.state.in_(LIVE_STATES),
            ).execution_options(populate_existing=True))).scalar_one_or_none()
    return reading


@dataclass(frozen=True)
class UsableDocument:
    """A document the person's agent may read: current, kept, scanned and read."""

    document_id: str
    version: PrivateDocumentVersion
    extraction: ExtractionVersion
    # The confirmed reading, or None for a clean upload whose default reading
    # has not been recorded yet (it is read as uploaded either way).
    reading: DocumentReadingVersion | None

    @property
    def text(self) -> str:
        return self.extraction.text_content or ""


async def usable_documents(
    session: AsyncSession, *, owner_user_id: str, matter_id: str,
    version_ids: list[str] | None = None,
) -> list[UsableDocument]:
    """The documents on a matter the agent may read, oldest first (read only).

    This is what "confirmed" means for a document: the current version of an
    active document, retained, past its safety scan (`scan_verdict` clean) and
    extraction (`ready` or `partial`), with text, and either a confirmed
    reading or a clean file read as uploaded. A version with tracked changes or
    comments is only usable once the person chose and confirmed how to read it.
    `version_ids` narrows the result to those versions.
    """
    stmt = (
        select(PrivateDocumentVersion)
        .join(PrivateDocument, PrivateDocument.id == PrivateDocumentVersion.document_id)
        .where(
            PrivateDocument.owner_user_id == owner_user_id,
            PrivateDocument.matter_id == matter_id,
            PrivateDocument.state == "active",
            PrivateDocumentVersion.owner_user_id == owner_user_id,
            PrivateDocumentVersion.matter_id == matter_id,
            PrivateDocumentVersion.superseded.is_(False),
            PrivateDocumentVersion.retention_state == "retained",
            PrivateDocumentVersion.state.in_(sorted(states.MODEL_ELIGIBLE)),
            PrivateDocumentVersion.scan_verdict == "clean",
        )
        .order_by(PrivateDocument.created_at, PrivateDocument.id)
    )
    if version_ids is not None:
        stmt = stmt.where(PrivateDocumentVersion.id.in_(version_ids))
    out: list[UsableDocument] = []
    for version in (await session.execute(stmt)).scalars().all():
        ext = await _active_extraction(session, version.id)
        if ext is None or not ext.text_content:
            continue
        reading = (await session.execute(
            select(DocumentReadingVersion).where(
                DocumentReadingVersion.document_version_id == version.id,
                DocumentReadingVersion.extraction_version_id == ext.id,
                DocumentReadingVersion.state == "confirmed",
            ))).scalar_one_or_none()
        if reading is None and not is_clean(ext):
            continue
        out.append(UsableDocument(version.document_id, version, ext, reading))
    return out


async def confirm_reading(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, document_id: str,
    reading_id: str, expected_revision: int,
) -> DocumentReadingVersion:
    """The owner confirms a recorded selection. Idempotent once confirmed."""
    await service.load_matter(session, matter_id, owner_user_id)
    reading = await load_reading(
        session, owner_user_id=owner_user_id, matter_id=matter_id, reading_id=reading_id,
        document_id=document_id, lock=True)
    if reading.state == "confirmed":
        return reading
    if reading.state != "unconfirmed":
        raise service.DocumentRejected("reading_not_current")
    if reading.revision != expected_revision:
        raise service.DocumentRejected("revision_conflict")
    try:
        version = await service.lock_active_version(session, reading.document_version_id)
    except service.StaleJob:
        raise service.DocumentRejected("reading_not_current") from None
    ext = await _active_extraction(session, version.id)
    if (ext is None or ext.id != reading.extraction_version_id
            or ext.extraction_hash != reading.extraction_hash
            or revision_map_hash(ext) != reading.revision_map_hash):
        raise service.DocumentRejected("reading_not_current")
    if reading.unsupported_features:
        raise service.DocumentRejected("reading_unsupported")
    if version.state not in ELIGIBLE_STATES:
        raise service.DocumentRejected("reading_not_current")
    reading.state = "confirmed"
    reading.state_reason = None
    reading.confirmed_by_user_id = owner_user_id
    reading.confirmed_at = datetime.now(UTC)
    reading.revision += 1
    if version.state == states.NEEDS_CONFIRMATION:
        # The user selected a view the parser fully covers: pending edits are now an
        # explicit choice, so the version may enter model context.
        await service.transition(session, version, states.READY, reason=None)
    await session.flush()
    return reading


def reading_ref(
    reading: DocumentReadingVersion, *, document_sha256: str | None = None
) -> dict[str, Any]:
    """Shape of legal.assessment.models.ReadingRef (bound by a future assessment)."""
    return {
        "document_version": {
            "id": reading.document_version_id,
            "hash": document_sha256 or reading.document_sha256},
        "extraction_version": {
            "id": reading.extraction_version_id, "hash": reading.extraction_hash},
        "reading_version_id": reading.id, "reading_hash": reading.reading_hash,
    }


def reading_json(r: DocumentReadingVersion) -> dict[str, Any]:
    return {
        "id": r.id, "document_id": r.document_id, "document_version_id": r.document_version_id,
        "extraction_version_id": r.extraction_version_id, "view": r.view,
        "state": r.state, "state_reason": r.state_reason, "revision": r.revision,
        "document_sha256": r.document_sha256, "extraction_hash": r.extraction_hash,
        "revision_map_hash": r.revision_map_hash, "reading_hash": r.reading_hash,
        "selected_revision_ids": list(r.selected_revision_ids),
        "detected_features": list(r.detected_features),
        "omitted_features": list(r.omitted_features),
        "unsupported_features": list(r.unsupported_features),
        "revision_metadata": list(r.revision_metadata),
        "alternative_anchor_ids": list(r.alternative_anchor_ids),
        "confirmed": r.state == "confirmed",
        "confirmed_by_user_id": r.confirmed_by_user_id,
        "confirmed_at": r.confirmed_at.isoformat() if r.confirmed_at else None,
        "supersedes_id": r.supersedes_id, "reading_ref": reading_ref(r),
    }

