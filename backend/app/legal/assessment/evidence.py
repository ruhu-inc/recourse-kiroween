"""Minimal evidence-facts protocol for assessment validation (docs/10 s2, s6;
docs/11 s6).

The validators never touch the network or the database and never import the
Open Alvary client. The caller (the research orchestrator) loads the AUTHORISED
evidence set stored with the assessment and exposes it through the small
protocol below. A reference that does not resolve here does not exist.

Quote ranges are UTF-8 byte offsets INTO the evidence unit's full span text
(`text`). `text` must be the full cited span, never a truncated excerpt.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

Currentness = Literal["in_force", "not_in_force", "unknown", "contested", "partly_in_force"]
Binds = Literal["binds", "not_bound", "unknown"]
LegalProvider = Literal["open_alvary", "lawyer_added"]
QuoteRole = Literal["selected_text", "alternative_proposal", "deleted_text", "commentary"]
SupportVerdict = Literal[
    "supported", "not_supported", "unclear", "missing_condition", "unchecked"
]


@dataclass(frozen=True)
class RightsFacts:
    """Source rights relevant to quoting/re-serving the cited text."""

    quotation_allowed: bool
    export_allowed: bool = False


@dataclass(frozen=True)
class LegalEvidenceFact:
    provider: LegalProvider
    anchor_id: str
    source_id: str
    version_id: str
    span_hash: str
    text: str
    complete: bool
    currentness: Currentness
    binds: Binds
    rights: RightsFacts
    expression_id: str | None = None
    original_file_hash: str | None = None
    content_hash: str | None = None
    jurisdiction: str | None = None
    checked_at: datetime | None = None
    withdrawn: bool = False
    # lawyer_added only.
    verified: bool = False
    verification_receipt_id: str | None = None
    check_expires_at: datetime | None = None


@dataclass(frozen=True)
class DocumentEvidenceFact:
    anchor_id: str
    document_version_id: str
    extraction_version_id: str
    reading_version_id: str
    document_hash: str
    extraction_hash: str
    reading_hash: str
    text: str
    quote_role: QuoteRole = "selected_text"
    confirmed: bool = True


@dataclass(frozen=True)
class ConfirmedFact:
    fact_id: str
    revision: int
    confirmed: bool


class EvidenceFacts(Protocol):
    def get_legal(self, provider: LegalProvider, anchor_id: str) -> LegalEvidenceFact | None: ...

    def get_document(self, anchor_id: str) -> DocumentEvidenceFact | None: ...

    def get_fact(self, fact_id: str) -> ConfirmedFact | None: ...

    def get_support(self, finding_id: str, anchor_id: str) -> SupportVerdict | None: ...


@dataclass(frozen=True)
class EvidenceSet:
    """In-memory EvidenceFacts implementation."""

    legal: Mapping[tuple[str, str], LegalEvidenceFact] = field(default_factory=dict)
    documents: Mapping[str, DocumentEvidenceFact] = field(default_factory=dict)
    facts: Mapping[str, ConfirmedFact] = field(default_factory=dict)
    support: Mapping[tuple[str, str], SupportVerdict] = field(default_factory=dict)

    @staticmethod
    def build(
        legal: list[LegalEvidenceFact] | None = None,
        documents: list[DocumentEvidenceFact] | None = None,
        facts: list[ConfirmedFact] | None = None,
        support: Mapping[tuple[str, str], SupportVerdict] | None = None,
    ) -> EvidenceSet:
        return EvidenceSet(
            legal={(f.provider, f.anchor_id): f for f in legal or []},
            documents={d.anchor_id: d for d in documents or []},
            facts={f.fact_id: f for f in facts or []},
            support=dict(support or {}),
        )

    def get_legal(self, provider: LegalProvider, anchor_id: str) -> LegalEvidenceFact | None:
        return self.legal.get((provider, anchor_id))

    def get_document(self, anchor_id: str) -> DocumentEvidenceFact | None:
        return self.documents.get(anchor_id)

    def get_fact(self, fact_id: str) -> ConfirmedFact | None:
        return self.facts.get(fact_id)

    def get_support(self, finding_id: str, anchor_id: str) -> SupportVerdict | None:
        return self.support.get((finding_id, anchor_id))
