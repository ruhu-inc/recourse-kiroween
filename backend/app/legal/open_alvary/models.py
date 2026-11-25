"""Pydantic models for the verified Open Alvary REST v1 contract.

Missing or unknown values stay None; nothing is filled from memory. Models are
strict (`extra="forbid"`) where the contract is verified and `extra="allow"`
where it is explicitly unverified (structure nodes, change events,
relationships, applicability/authority/context detail).
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

PackStatus = Literal["results", "no_result", "unsupported_scope", "degraded"]
CheckResultValue = Literal[
    "unchanged", "newer_version", "span_mismatch", "unavailable", "withdrawn"]
CurrentnessState = Literal["in_force", "not_in_force", "partly_in_force", "unknown", "contested"]
CurrentnessBasis = Literal["provision", "record", "none"]
Binds = Literal["bound", "not_bound", "unknown"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Open(BaseModel):
    model_config = ConfigDict(extra="allow")


class Coverage(_Strict):
    catalogued_sources: int | None = None
    open_full_text_sources: int | None = None
    metadata_only_sources: int | None = None
    published_versions: int | None = None
    jurisdictions: dict[str, int] | None = None
    notice: str | None = None


class Currentness(_Strict):
    state: CurrentnessState | None = None
    basis: CurrentnessBasis | None = None
    assessed_at: str | None = None
    algorithm: str | None = None
    reasons: list[Any] | None = None
    evidence: list[Any] | None = None  # observed live 2026-11-25
    profile: Any = None  # published schema 2026-11-25


class Applicability(_Open):
    binds: Binds | None = None


class EvidenceUnit(_Strict):
    anchor_id: str | None = None
    source_id: str | None = None
    version_id: str | None = None
    expression_id: str | None = None
    locator: Any = None
    citation: str | None = None
    title: str | None = None
    language: str | None = None
    jurisdiction: str | None = None
    official_url: str | None = None
    retrieved_at: str | None = None
    original_sha256: str | None = None
    text: str | None = None
    text_start_byte: int | None = None
    text_end_byte: int | None = None
    complete: bool | None = None
    start_byte: int | None = None
    end_byte: int | None = None
    span_hash: str | None = None
    content_hash: str | None = None
    licence: Any = None
    attribution_required: bool | None = None
    attribution_text: str | None = None
    currentness: Currentness | None = None
    authority: Any = None
    applicability: Applicability | None = None
    context: Any = None
    warnings: list[str] | None = None  # free text: never branch on it
    # From the published EvidenceUnit schema (openapi.json, 2026-11-25). Kept
    # for the record; nothing branches on them. `jurisdiction_id` is the live
    # name for `jurisdiction`.
    jurisdiction_id: str | None = None
    heading: str | None = None
    pinpoint: str | None = None
    regional: Any = None
    treaty: Any = None
    expression_authority_evidence: Any = None
    kind: str | None = None
    unit: str | None = None
    document_type: str | None = None
    expression_authority: Any = None
    offset_unit: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    ranking: Any = None
    links: Any = None

    @model_validator(mode="after")
    def _jurisdiction(self) -> EvidenceUnit:
        if self.jurisdiction is None and self.jurisdiction_id:
            self.jurisdiction = self.jurisdiction_id
        return self


class PackBytes(_Open):
    """Byte accounting for a pack (observed live: unique, transmitted, budget)."""

    unique: int | None = None
    transmitted: int | None = None
    budget: int | None = None


class EvidencePack(_Open):
    """oa-evidence-1. Extra pack-level fields (revisions, routes) are kept."""

    schema_version: str | None = None
    status: PackStatus | None = None
    query: Any = None
    revisions: Any = None
    coverage: Any = None
    evidence: list[EvidenceUnit] | None = None
    catalogue: Any = None
    next_steps: Any = None
    bytes: PackBytes | None = None
    applicability: Any = None


class TextHit(_Open):
    """Search hits carry no span_hash and no currentness."""

    anchor_id: str | None = None
    source_id: str | None = None
    version_id: str | None = None
    locator: Any = None
    citation: str | None = None
    text: str | None = None


class TextSearchResult(_Open):
    status: str | None = None
    items: list[TextHit] | None = None
    coverage: Any = None
    next_cursor: str | None = None


class CatalogueResult(_Open):
    pass


class CitationResolution(_Open):
    """Unresolved is HTTP 200 with no provision, not a 404."""

    status: str | None = None
    matches: list[Any] | None = None
    provision: Any = None


class Anchor(_Open):
    """Anchors carry no currentness."""

    anchor_id: str | None = None
    span_hash: str | None = None
    content_hash: str | None = None
    start_byte: int | None = None
    end_byte: int | None = None
    text: str | None = None


class CheckItemResult(_Strict):
    index: int
    result: CheckResultValue | str
    anchor_id: str | None = None
    version_id: str | None = None
    locator: Any = None
    newer_version_id: str | None = None
    newer_anchor_id: str | None = None
    same_words: bool | None = None
    currentness: Currentness | None = None
    applicability: Applicability | None = None


class CheckResponse(_Open):
    """oa-check-1."""

    dataset: Any = None
    results: list[CheckItemResult]


class CheckItem(BaseModel):
    """One /currentness request item (anchor_id OR version_id+locator)."""

    model_config = ConfigDict(extra="forbid")

    anchor_id: str | None = None
    version_id: str | None = None
    locator: str | None = None
    span_hash: str | None = None
    as_of: str | None = None
    jurisdiction: str | None = None


class ChangeEvent(_Open):
    pass


class ChangesResponse(_Open):
    events: list[ChangeEvent] | None = None
    has_more: bool | None = None
    feed_epoch: Any = None
    resume_token: str | None = None
    next_cursor: str | None = None


class Source(_Open):
    pass


class Versions(_Open):
    pass


class Structure(_Open):
    pass


class Relationships(_Open):
    pass
