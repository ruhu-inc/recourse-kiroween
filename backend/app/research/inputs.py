"""Resolve a research plan's inputs from the matter, confirmed facts and the
selected review scope. Jurisdiction and date are NEVER hardcoded or inferred from
a model: they come from the matter (decision D36) or the plan request.

Missing material jurisdiction or date yields `ask_user` BEFORE any search.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.documents import service as document_service
from app.legal.assessment.evidence import DocumentEvidenceFact
from app.models.documents import (
    DocumentReadingVersion,
    ExtractionVersion,
    PrivateDocumentAnchor,
    PrivateDocumentVersion,
    ReviewScope,
)
from app.models.inquiry import Fact, Inquiry
from app.research.document_index import IndexedAnchor, Unit, clause_units

CONFIRMED = "confirmed"
DATE_FACT_KEYS = ("relevant_date", "as_of", "as_of_date")
MAX_FACTS = 50
# Without whole-document reading (research_whole_document_enabled off), research
# sees only the first 40 passages of its documents, each cut at 1500 bytes.
MAX_DOCUMENT_ANCHORS = 40
MAX_ANCHOR_BYTES = 1500
# The planner sees an outline of at most this many units, each shortened.
MAX_OUTLINE_UNITS = 80
OUTLINE_CHARS = 160


@dataclass
class ResolvedInputs:
    jurisdiction: str | None = None
    as_of: date | None = None
    as_of_omitted: bool = False
    missing: list[str] = field(default_factory=list)
    facts: dict[str, str] = field(default_factory=dict)
    fact_refs: list[dict[str, Any]] = field(default_factory=list)
    review_scope_id: str | None = None
    reading_version_ids: list[str] = field(default_factory=list)
    contract_set_version_id: str | None = None


def normalise_jurisdiction(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.split()).lower()
    return cleaned or None


def _parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


async def confirmed_facts(session: AsyncSession, matter_id: str) -> list[Fact]:
    rows = (await session.execute(select(Fact).where(
        Fact.inquiry_id == matter_id, Fact.confirmation_state == CONFIRMED,
    ).order_by(Fact.id).limit(MAX_FACTS).execution_options(populate_existing=True))).scalars()
    return list(rows)


async def resolve(
    session: AsyncSession, *, owner_user_id: str, matter: Inquiry,
    review_scope_id: str | None, as_of: date | None, as_of_omitted: bool,
    current_law: bool, today: date,
) -> ResolvedInputs:
    out = ResolvedInputs()
    facts = await confirmed_facts(session, matter.id)
    out.facts = {f.key: f.value for f in facts}
    out.fact_refs = [{"fact_id": f.id, "revision": f.version} for f in facts]

    scope: ReviewScope | None = None
    if review_scope_id:
        scope = (await session.execute(select(ReviewScope).where(
            ReviewScope.id == review_scope_id, ReviewScope.owner_user_id == owner_user_id,
            ReviewScope.matter_id == matter.id, ReviewScope.state == "active",
        ).execution_options(populate_existing=True))).scalar_one_or_none()
        if scope is None:
            raise document_service.DocumentNotFound("review scope not accessible")
        out.review_scope_id = scope.id
        out.reading_version_ids = list(scope.reading_version_ids or [])
        out.contract_set_version_id = scope.contract_set_version_id
        if out.reading_version_ids:
            live = (await session.execute(select(DocumentReadingVersion.id).where(
                DocumentReadingVersion.id.in_(out.reading_version_ids),
                DocumentReadingVersion.owner_user_id == owner_user_id,
                DocumentReadingVersion.matter_id == matter.id,
                DocumentReadingVersion.state == "confirmed"))).scalars().all()
            if set(live) != set(out.reading_version_ids):
                out.missing.append("reading_confirmation")

    out.jurisdiction = normalise_jurisdiction(
        (scope.jurisdiction if scope else None) or matter.jurisdiction
        or out.facts.get("jurisdiction"))
    if out.jurisdiction is None:
        out.missing.append("jurisdiction")

    if as_of is not None:
        out.as_of = as_of
    else:
        for key in DATE_FACT_KEYS:
            if key in out.facts and (parsed := _parse_date(out.facts[key])) is not None:
                out.as_of = parsed
                break
    if out.as_of is None:
        if current_law:
            out.as_of = today
        elif as_of_omitted:
            out.as_of_omitted = True
        else:
            out.missing.append("as_of")
    return out


@dataclass
class DocumentContext:
    facts: list[DocumentEvidenceFact] = field(default_factory=list)
    descriptors: list[dict[str, Any]] = field(default_factory=list)
    reading_refs: list[dict[str, Any]] = field(default_factory=list)
    document_versions: list[dict[str, str]] = field(default_factory=list)
    reading_hashes: list[str] = field(default_factory=list)
    dropped_readings: list[str] = field(default_factory=list)
    # anchor_id -> (reading, extraction, block_ref) for building citations.
    index: dict[str, tuple[DocumentReadingVersion, ExtractionVersion, str]] = field(
        default_factory=dict)
    # Whole-document mode: every readable anchor is evidence, grouped into clause
    # units. `descriptors` is filled later by `document_reading.prepare`.
    whole: bool = False
    units: list[Unit] = field(default_factory=list)
    unreadable_anchors: int = 0
    # Without whole-document mode: False when the 40-passage or 1500-byte cut
    # left part of a document unseen, so an "it has no such clause" claim can't stand.
    complete: bool = True

    def outline(self) -> list[dict[str, Any]]:
        """What the planner sees of the documents."""
        if not self.whole:
            return [{"anchor_id": d["anchor_id"], "locator": d["locator"],
                     "text": str(d["text"])[:200]} for d in self.descriptors[:20]]
        out: list[dict[str, Any]] = []
        for unit in self.units[:MAX_OUTLINE_UNITS]:
            first = unit.anchors[0]
            out.append({"anchor_id": first.anchor_id, "unit": unit.ref,
                        "heading": unit.heading, "text": first.text[:OUTLINE_CHARS]})
        return out


async def document_context(
    session: AsyncSession, *, owner_user_id: str, matter_id: str, reading_ids: list[str],
    whole: bool = False,
) -> DocumentContext:
    """Selected document evidence for the plan. Only CONFIRMED readings of retained,
    non-superseded versions bind; anything else is dropped and reported.

    With `whole`, every readable anchor of every reading becomes evidence, in full,
    and the anchors are grouped into clause units (research-quality Requirement 5).
    """
    ctx = DocumentContext(whole=whole)
    if not reading_ids:
        return ctx
    readings = list((await session.execute(select(DocumentReadingVersion).where(
        DocumentReadingVersion.id.in_(reading_ids),
        DocumentReadingVersion.owner_user_id == owner_user_id,
        DocumentReadingVersion.matter_id == matter_id,
    ).order_by(DocumentReadingVersion.id).execution_options(populate_existing=True))).scalars())
    budget = MAX_DOCUMENT_ANCHORS
    for reading in readings:
        version = await session.get(
            PrivateDocumentVersion, reading.document_version_id, populate_existing=True)
        extraction = await session.get(
            ExtractionVersion, reading.extraction_version_id, populate_existing=True)
        if (reading.state != "confirmed" or version is None or extraction is None
                or version.superseded or version.retention_state != "retained"
                or extraction.text_content is None or extraction.status == "invalidated"):
            ctx.dropped_readings.append(reading.id)
            continue
        # OCR gaps, missing pages, or omitted features mean the document is NOT fully read.
        if (
            extraction.status == "partial"
            or bool(extraction.missing_pages)
            or bool(reading.omitted_features)
        ):
            ctx.complete = False
            ctx.unreadable_anchors += max(1, len(extraction.missing_pages or []))
        ctx.reading_refs.append({
            "document_version": {"id": reading.document_version_id,
                                 "hash": reading.document_sha256},
            "extraction_version": {"id": reading.extraction_version_id,
                                   "hash": reading.extraction_hash},
            "reading_version_id": reading.id, "reading_hash": reading.reading_hash,
        })
        ctx.document_versions.append(
            {"id": reading.document_version_id, "hash": reading.document_sha256})
        ctx.reading_hashes.append(reading.reading_hash)
        raw = extraction.text_content.encode("utf-8")
        if whole:
            _index_whole(ctx, reading, extraction, raw, await _anchors(session, extraction.id))
            continue
        total = await _anchor_count(session, extraction.id)
        anchors = (await session.execute(select(PrivateDocumentAnchor).where(
            PrivateDocumentAnchor.extraction_version_id == extraction.id,
            PrivateDocumentAnchor.valid.is_(True),
        ).order_by(PrivateDocumentAnchor.byte_start).limit(budget))).scalars()
        if total > budget:
            ctx.complete = False
        for anchor in anchors:
            if anchor.byte_end - anchor.byte_start > MAX_ANCHOR_BYTES:
                ctx.complete = False
            span = raw[anchor.byte_start:min(anchor.byte_end, anchor.byte_start + MAX_ANCHOR_BYTES)]
            try:
                text = span.decode("utf-8")
            except UnicodeDecodeError:
                continue
            if not text.strip():
                continue
            budget -= 1
            ctx.facts.append(DocumentEvidenceFact(
                anchor_id=anchor.id, document_version_id=reading.document_version_id,
                extraction_version_id=reading.extraction_version_id,
                reading_version_id=reading.id, document_hash=reading.document_sha256,
                extraction_hash=reading.extraction_hash, reading_hash=reading.reading_hash,
                text=text, quote_role="selected_text",
                confirmed=extraction.status in ("complete", "partial"),
            ))
            ctx.descriptors.append({"anchor_id": anchor.id, "locator": anchor.block_ref,
                                    "text": text})
            ctx.index[anchor.id] = (reading, extraction, anchor.block_ref)
        if budget <= 0:
            if reading is not readings[-1]:
                ctx.complete = False
            break
    return ctx


async def _anchors(session: AsyncSession, extraction_id: str) -> list[PrivateDocumentAnchor]:
    return list((await session.execute(select(PrivateDocumentAnchor).where(
        PrivateDocumentAnchor.extraction_version_id == extraction_id,
        PrivateDocumentAnchor.valid.is_(True),
    ).order_by(PrivateDocumentAnchor.byte_start, PrivateDocumentAnchor.id))).scalars())


async def _anchor_count(session: AsyncSession, extraction_id: str) -> int:
    return int(await session.scalar(select(func.count()).select_from(
        PrivateDocumentAnchor).where(
        PrivateDocumentAnchor.extraction_version_id == extraction_id,
        PrivateDocumentAnchor.valid.is_(True))) or 0)


def _index_whole(
    ctx: DocumentContext, reading: DocumentReadingVersion, extraction: ExtractionVersion,
    raw: bytes, anchors: list[PrivateDocumentAnchor],
) -> None:
    indexed: list[IndexedAnchor] = []
    for anchor in anchors:
        try:
            text = raw[anchor.byte_start:anchor.byte_end].decode("utf-8")
        except UnicodeDecodeError:
            ctx.unreadable_anchors += 1
            continue
        if not text.strip():
            continue
        ctx.facts.append(DocumentEvidenceFact(
            anchor_id=anchor.id, document_version_id=reading.document_version_id,
            extraction_version_id=reading.extraction_version_id,
            reading_version_id=reading.id, document_hash=reading.document_sha256,
            extraction_hash=reading.extraction_hash, reading_hash=reading.reading_hash,
            text=text, quote_role="selected_text",
            confirmed=extraction.status in ("complete", "partial"),
        ))
        ctx.index[anchor.id] = (reading, extraction, anchor.block_ref)
        indexed.append(IndexedAnchor(
            anchor_id=anchor.id, reading_id=reading.id, position=len(indexed),
            page=anchor.page, block_ref=anchor.block_ref, text=text))
    if indexed:
        ctx.units.extend(clause_units(indexed, reading_index=len(ctx.reading_refs)))
