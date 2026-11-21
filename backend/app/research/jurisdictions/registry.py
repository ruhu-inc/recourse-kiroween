"""Multi-jurisdiction legal retrieval registry (EU, US-FED, US-CA, US-NY, UK).

Coordinates public-API adapters (`provenance="public_api"`) and optional
Vertex AI / Gemini Google Search Grounding (`provenance="web_grounded"`):
- Enforces deterministic PII & narrative minimization before every outbound call.
- Separates public-API and web-grounded provenance strictly from
  `open_alvary_official`.
- Fans out concurrently with fault isolation so one failing adapter never
  breaks retrieval from others.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Iterable
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.research.jurisdictions.base import (
    NON_BINDING_NOTICE,
    AdapterMetadata,
    AuthorityHit,
    DeadlineHint,
    JurisdictionAdapter,
    minimize_legal_query,
)
from app.research.jurisdictions.eu_eurlex import EUEurLexAdapter
from app.research.jurisdictions.google_grounding import (
    SUPPORTED_GROUNDED_JURISDICTIONS,
    GoogleGroundingAdapter,
)
from app.research.jurisdictions.uk_legislation import UKLegislationAdapter
from app.research.jurisdictions.us_courtlistener import USCourtListenerAdapter
from app.research.jurisdictions.us_ecfr import USECFRAdapter

logger = logging.getLogger(__name__)

SUPPORTED_JURISDICTIONS: tuple[str, ...] = ("EU", "US-FED", "US-CA", "US-NY", "UK")
PUBLIC_API_JURISDICTIONS: tuple[str, ...] = ("EU", "UK", "US-FED")

_EU_RE = re.compile(
    r"\b(eu|european union|gdpr|rgpd|eur-lex|eurlex|celex|ai act|2024/1689|"
    r"directive\s*2011/83|eu261|ec\s*261|261/2004|dsa|dma|data subject|dsar|"
    r"brussels|dublin|european commission)\b",
    re.IGNORECASE,
)
_US_FED_RE = re.compile(
    r"\b(federal|u\.?s\.?\s*federal|cfr|ecfr|eeoc|owbpa|flsa|cobra|title\s+vii|"
    r"29\s*u\.?s\.?c\.?|42\s*u\.?s\.?c\.?|courtlistener|federal register|"
    r"fair housing|ada\b|ftc|sec\b|hipaa)\b",
    re.IGNORECASE,
)
_US_CA_RE = re.compile(
    r"\b(california|us-ca|berkeley|oakland|san francisco|los angeles|san diego|"
    r"san jose|ccpa|cpra|1950\.5|16600|1946\.2|12964\.5|feha|ab\s*1482|sb\s*331|"
    r"cal\.\s*(?:civ|lab|gov|bus))\b",
    re.IGNORECASE,
)
_US_NY_RE = re.compile(
    r"\b(new york|us-ny|nyc|manhattan|brooklyn|queens|bronx|ny\s+labor\s+law|"
    r"ny\s+cplr|cplr\s*213|gen\.\s*oblig\.\s*law|7-108|hstpa|rent stabilization|"
    r"nysenate|nyshrl|nychrl)\b",
    re.IGNORECASE,
)
_UK_RE = re.compile(
    r"\b(uk|united kingdom|england|wales|scotland|london|legislation\.gov\.uk|"
    r"consumer contracts|consumer rights act|employment rights act|acas|"
    r"cooling[- ]off|uksi|ukpga|solicitor|uk gdpr)\b",
    re.IGNORECASE,
)


class GroundedSearchResult(BaseModel):
    """Aggregated, provenance-tagged multi-jurisdiction search outcome."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["completed", "disabled"]
    minimized_query: str
    redactions: list[str] = Field(default_factory=list)
    jurisdictions: list[str] = Field(default_factory=list)
    hits: list[AuthorityHit] = Field(default_factory=list)
    deadline_hints: list[DeadlineHint] = Field(default_factory=list)
    provenance_summary: dict[str, int] = Field(default_factory=dict)
    adapter_statuses: dict[str, str] = Field(default_factory=dict)
    eu_us_legal_adapters_enabled: bool = False
    web_grounding_enabled: bool = False
    verified_official_corpus: Literal[False] = False
    non_binding_notice: str = NON_BINDING_NOTICE


class USFedCompositeAdapter:
    """Composite U.S. Federal public-API adapter combining eCFR and CourtListener."""

    def __init__(
        self,
        *,
        ecfr: USECFRAdapter,
        courtlistener: USCourtListenerAdapter,
        enabled: bool = True,
    ) -> None:
        self.ecfr = ecfr
        self.courtlistener = courtlistener
        self._enabled = enabled
        self._metadata = AdapterMetadata(
            jurisdiction_code="US-FED",
            country="United States",
            display_name="United States Federal Law (eCFR + CourtListener)",
            languages=["en"],
            provenance="public_api",
            source_api="us_federal_composite",
            verification_authority="U.S. Office of the Federal Register & CourtListener",
            deadline_rules=list(self.ecfr.metadata.deadline_rules),
            enabled=enabled,
            configured=True,
        )

    @property
    def metadata(self) -> AdapterMetadata:
        return self._metadata

    async def search(
        self,
        query: str,
        *,
        limit: int = 4,
        topic: str | None = None,
    ) -> list[AuthorityHit]:
        """Fan out to eCFR and CourtListener concurrently and interleave hits."""
        if not self._enabled or limit <= 0:
            return []
        results = await asyncio.gather(
            self.ecfr.search(query, limit=limit, topic=topic),
            self.courtlistener.search(query, limit=limit, topic=topic),
            return_exceptions=True,
        )
        ecfr_hits = results[0] if isinstance(results[0], list) else []
        cl_hits = results[1] if isinstance(results[1], list) else []

        merged: list[AuthorityHit] = []
        seen: set[tuple[str, str]] = set()
        max_len = max(len(ecfr_hits), len(cl_hits), 0)
        for idx in range(max_len):
            for source_hits in (ecfr_hits, cl_hits):
                if idx >= len(source_hits):
                    continue
                hit = source_hits[idx]
                key = (hit.url, hit.citation)
                if key not in seen:
                    seen.add(key)
                    merged.append(hit)
                if len(merged) >= limit:
                    return merged
        return merged

    def detect_deadlines(self, text: str) -> list[DeadlineHint]:
        return [
            *self.ecfr.detect_deadlines(text),
            *self.courtlistener.detect_deadlines(text),
        ]


class USCaliforniaStateAdapter:
    """California state-law descriptor & statutory deadline detector (grounding-backed)."""

    def __init__(self, *, web_grounding_enabled: bool = False) -> None:
        self._metadata = AdapterMetadata(
            jurisdiction_code="US-CA",
            country="United States (California)",
            display_name="California State Law (Statutory Deadlines + Web Grounding)",
            languages=["en", "es"],
            provenance="web_grounded",
            source_api="google_search_grounding",
            verification_authority="California Legislative Information (via web grounding)",
            deadline_rules=[
                "Cal. Civ. Code § 1950.5 Security Deposit Return: 21 days",
                "Cal. Lab. Code §§ 201-203 Final Wage Payment: immediate / 72 hours",
                "CCPA / CPRA Consumer Data Request Response: 45 days",
                "Cal. Gov. Code § 12964.5 Separation Agreement Review: 5 business days",
            ],
            enabled=web_grounding_enabled,
            configured=web_grounding_enabled,
        )

    @property
    def metadata(self) -> AdapterMetadata:
        return self._metadata

    async def search(
        self,
        query: str,
        *,
        limit: int = 4,
        topic: str | None = None,
    ) -> list[AuthorityHit]:
        # State statutory retrieval runs via GoogleGroundingAdapter when explicitly enabled.
        return []

    def detect_deadlines(self, text: str) -> list[DeadlineHint]:
        lower = text.lower()
        hints: list[DeadlineHint] = []

        if any(
            kw in lower
            for kw in ("security deposit", "deposit", "1950.5", "move-out", "move out")
        ):
            hints.append(
                DeadlineHint(
                    jurisdiction="US-CA",
                    rule_name="CA 21-Day Security Deposit Return",
                    deadline_days=21,
                    summary=(
                        "California Civil Code § 1950.5(g) requires landlords to return the "
                        "security deposit or provide an itemized deduction statement within "
                        "21 calendar days of move-out."
                    ),
                    severity="high",
                    statute_citation="Cal. Civ. Code § 1950.5(g)",
                )
            )
        if any(kw in lower for kw in ("final paycheck", "final wages", "unpaid wages", "201")):
            hints.append(
                DeadlineHint(
                    jurisdiction="US-CA",
                    rule_name="CA Final Wage Payment Window (Immediate / 72 Hours)",
                    deadline_days=3,
                    summary=(
                        "California Labor Code §§ 201-202 requires immediate final wage payment "
                        "upon discharge or within 72 hours (3 days) of quitting without notice."
                    ),
                    severity="high",
                    statute_citation="Cal. Lab. Code §§ 201-203",
                )
            )
        if any(kw in lower for kw in ("ccpa", "cpra", "california privacy", "opt-out", "dsar")):
            hints.append(
                DeadlineHint(
                    jurisdiction="US-CA",
                    rule_name="CCPA / CPRA 45-Day Consumer Privacy Request Response",
                    deadline_days=45,
                    summary=(
                        "Under the CCPA/CPRA, businesses must respond to verifiable consumer "
                        "requests to know, delete, or correct personal information within 45 days."
                    ),
                    severity="medium",
                    statute_citation="Cal. Civ. Code § 1798.130(a)(2)",
                )
            )
        return hints


class USNewYorkStateAdapter:
    """New York state-law descriptor & statutory deadline detector (grounding-backed)."""

    def __init__(self, *, web_grounding_enabled: bool = False) -> None:
        self._metadata = AdapterMetadata(
            jurisdiction_code="US-NY",
            country="United States (New York)",
            display_name="New York State Law (Statutory Deadlines + Web Grounding)",
            languages=["en"],
            provenance="web_grounded",
            source_api="google_search_grounding",
            verification_authority="New York State Legislature (via web grounding)",
            deadline_rules=[
                "NY Gen. Oblig. Law § 7-108 Residential Security Deposit Return: 14 days",
                "NY CPLR § 213 Breach of Contract Statute of Limitations: 6 years (2190 days)",
                "NY Labor Law § 198 Unpaid Wage Claim Limitation: 6 years (2190 days)",
            ],
            enabled=web_grounding_enabled,
            configured=web_grounding_enabled,
        )

    @property
    def metadata(self) -> AdapterMetadata:
        return self._metadata

    async def search(
        self,
        query: str,
        *,
        limit: int = 4,
        topic: str | None = None,
    ) -> list[AuthorityHit]:
        # State statutory retrieval runs via GoogleGroundingAdapter when explicitly enabled.
        return []

    def detect_deadlines(self, text: str) -> list[DeadlineHint]:
        lower = text.lower()
        hints: list[DeadlineHint] = []

        if any(
            kw in lower
            for kw in ("security deposit", "deposit", "7-108", "move-out", "move out", "landlord")
        ):
            hints.append(
                DeadlineHint(
                    jurisdiction="US-NY",
                    rule_name="NY 14-Day Residential Security Deposit Return",
                    deadline_days=14,
                    summary=(
                        "Under NY General Obligations Law § 7-108(1-a)(e), residential landlords "
                        "must return the security deposit and any itemized deduction statement "
                        "within 14 days after the tenant vacates."
                    ),
                    severity="high",
                    statute_citation="N.Y. Gen. Oblig. Law § 7-108(1-a)(e)",
                )
            )
        if any(kw in lower for kw in ("breach of contract", "contract claim", "cplr 213")):
            hints.append(
                DeadlineHint(
                    jurisdiction="US-NY",
                    rule_name="NY 6-Year Contract Statute of Limitations",
                    deadline_days=2190,
                    summary=(
                        "Actions upon a contractual obligation or liability in New York are "
                        "generally subject to a 6-year statute of limitations."
                    ),
                    severity="info",
                    statute_citation="N.Y. CPLR § 213(2)",
                )
            )
        if any(
            kw in lower for kw in ("unpaid wages", "wage theft", "overtime", "ny labor law")
        ):
            hints.append(
                DeadlineHint(
                    jurisdiction="US-NY",
                    rule_name="NY 6-Year Unpaid Wage Claim Limitation",
                    deadline_days=2190,
                    summary=(
                        "Wage and overtime recovery claims under the New York Labor Law "
                        "generally carry a 6-year limitation period."
                    ),
                    severity="medium",
                    statute_citation="N.Y. Lab. Law § 198(3)",
                )
            )
        return hints


class JurisdictionRegistry:
    """Multi-jurisdiction legal retrieval and deadline registry with fault-isolated fan-out."""

    def __init__(
        self,
        *,
        public_api_enabled: bool = False,
        web_grounding_enabled: bool = False,
        adapters: dict[str, JurisdictionAdapter] | None = None,
        grounding_adapter: GoogleGroundingAdapter | None = None,
    ) -> None:
        self.public_api_enabled = bool(public_api_enabled)
        self.web_grounding_enabled = bool(web_grounding_enabled)
        self._adapters: dict[str, JurisdictionAdapter] = {}
        self._grounding_adapter = grounding_adapter

        if adapters is not None:
            for code, adapter in adapters.items():
                self.register(adapter, code=code)
        else:
            self.register(EUEurLexAdapter(enabled=self.public_api_enabled), code="EU")
            self.register(
                USFedCompositeAdapter(
                    ecfr=USECFRAdapter(enabled=self.public_api_enabled),
                    courtlistener=USCourtListenerAdapter(enabled=self.public_api_enabled),
                    enabled=self.public_api_enabled,
                ),
                code="US-FED",
            )
            self.register(
                USCaliforniaStateAdapter(web_grounding_enabled=self.web_grounding_enabled),
                code="US-CA",
            )
            self.register(
                USNewYorkStateAdapter(web_grounding_enabled=self.web_grounding_enabled),
                code="US-NY",
            )
            self.register(UKLegislationAdapter(enabled=self.public_api_enabled), code="UK")

    def register(self, adapter: JurisdictionAdapter, code: str | None = None) -> None:
        key = (code or adapter.metadata.jurisdiction_code).strip().upper()
        self._adapters[key] = adapter

    def get(self, jurisdiction_code: str) -> JurisdictionAdapter | None:
        return self._adapters.get(jurisdiction_code.strip().upper())

    def jurisdictions(self) -> list[str]:
        return list(self._adapters.keys())

    def public_api_jurisdictions(self) -> list[str]:
        """Jurisdictions backed by enabled public legal APIs."""
        if not self.public_api_enabled:
            return []
        return sorted(
            code
            for code, adapter in self._adapters.items()
            if adapter.metadata.provenance == "public_api" and adapter.metadata.enabled
        )

    def grounded_jurisdictions(self) -> list[str]:
        """Jurisdictions eligible for Vertex/Gemini Google Search Grounding when enabled."""
        if not self.web_grounding_enabled:
            return []
        return sorted(SUPPORTED_GROUNDED_JURISDICTIONS)

    def list_metadata(self) -> list[AdapterMetadata]:
        items = [adapter.metadata for adapter in self._adapters.values()]
        if self._grounding_adapter is not None:
            items.append(self._grounding_adapter.metadata)
        return items

    def detect_jurisdictions(self, text: str) -> list[str]:
        """Infer applicable jurisdiction codes from legal query text."""
        if not text.strip():
            return []
        checks = (
            ("EU", _EU_RE),
            ("US-FED", _US_FED_RE),
            ("US-CA", _US_CA_RE),
            ("US-NY", _US_NY_RE),
            ("UK", _UK_RE),
        )
        return [code for code, pattern in checks if code in self._adapters and pattern.search(text)]

    def detect_deadlines(
        self,
        text: str,
        jurisdictions: list[str] | None = None,
    ) -> list[DeadlineHint]:
        """Return deduplicated, severity-sorted non-binding statutory deadline hints."""
        if not text.strip():
            return []

        if jurisdictions:
            codes = [
                c.strip().upper()
                for c in jurisdictions
                if c.strip().upper() in self._adapters
            ]
        else:
            codes = self.detect_jurisdictions(text) or list(self._adapters.keys())

        hints: list[DeadlineHint] = []
        seen: set[tuple[str, str, str]] = set()
        for code in codes:
            adapter = self._adapters[code]
            for hint in adapter.detect_deadlines(text):
                key = (hint.jurisdiction, hint.rule_name, hint.statute_citation)
                if key not in seen:
                    seen.add(key)
                    hints.append(hint)

        rank = {"high": 0, "medium": 1, "info": 2}
        hints.sort(key=lambda h: (rank.get(h.severity, 3), h.deadline_days))
        return hints

    async def search(
        self,
        query: str,
        *,
        jurisdictions: list[str] | None = None,
        topic: str | None = None,
        private_terms: Iterable[str] = (),
        include_web_grounding: bool = False,
        limit: int = 4,
    ) -> GroundedSearchResult:
        """Minimize query once, fan out to enabled adapters with fault isolation,
        and return strictly provenance-tagged `AuthorityHit`s.
        """
        selected_codes: list[str] = []
        if jurisdictions:
            for code in jurisdictions:
                norm = code.strip().upper()
                if norm in self._adapters and norm not in selected_codes:
                    selected_codes.append(norm)
        else:
            detected = self.detect_jurisdictions(query)
            selected_codes = detected or list(self._adapters.keys())

        primary_jur = selected_codes[0] if len(selected_codes) == 1 else None
        minimized = minimize_legal_query(
            query,
            jurisdiction=primary_jur,
            topic=topic,
            private_terms=private_terms,
        )
        deadline_hints = self.detect_deadlines(
            minimized.query, jurisdictions=selected_codes or None
        )

        adapter_statuses: dict[str, str] = {}
        tasks: list[tuple[str, Any]] = []

        # Schedule enabled public-API adapters.
        for code in selected_codes:
            adapter = self._adapters[code]
            if adapter.metadata.provenance == "public_api":
                if not self.public_api_enabled or not adapter.metadata.enabled:
                    adapter_statuses[code] = "disabled"
                else:
                    tasks.append(
                        (code, adapter.search(minimized.query, limit=limit, topic=topic))
                    )
            elif not (include_web_grounding and self.web_grounding_enabled):
                adapter_statuses[code] = "grounding_disabled"

        # Schedule Google Search Grounding only when explicitly requested AND enabled by config.
        if include_web_grounding:
            if not self.web_grounding_enabled or self._grounding_adapter is None:
                adapter_statuses["google_search_grounding"] = "disabled"
            elif not self._grounding_adapter.is_configured:
                adapter_statuses["google_search_grounding"] = "unconfigured"
            else:
                grounding_jurs = [
                    c for c in selected_codes if c in SUPPORTED_GROUNDED_JURISDICTIONS
                ] or ["EU"]
                for code in grounding_jurs:
                    tasks.append(
                        (
                            f"google_search_grounding:{code}",
                            self._grounding_adapter.search(
                                minimized.query,
                                limit=limit,
                                topic=topic,
                                jurisdiction=code,
                            ),
                        )
                    )
        else:
            adapter_statuses["google_search_grounding"] = (
                "available" if self.web_grounding_enabled else "disabled"
            )

        if not tasks and not self.public_api_enabled and not self.web_grounding_enabled:
            return GroundedSearchResult(
                status="disabled",
                minimized_query=minimized.query,
                redactions=list(minimized.redactions),
                jurisdictions=selected_codes,
                hits=[],
                deadline_hints=deadline_hints,
                provenance_summary={"public_api": 0, "web_grounded": 0},
                adapter_statuses=adapter_statuses,
                eu_us_legal_adapters_enabled=self.public_api_enabled,
                web_grounding_enabled=self.web_grounding_enabled,
            )

        batches = await asyncio.gather(
            *(coro for _, coro in tasks),
            return_exceptions=True,
        )

        hits: list[AuthorityHit] = []
        seen_hits: set[tuple[str, str, str]] = set()
        for (task_key, _), batch in zip(tasks, batches, strict=True):
            if isinstance(batch, BaseException):
                logger.warning(
                    "Jurisdiction adapter %s failed isolated (%s)",
                    task_key,
                    type(batch).__name__,
                )
                adapter_statuses[task_key] = "error"
                continue
            adapter_statuses[task_key] = "ok"
            for hit in batch:
                dedup_key = (hit.provenance, hit.url, hit.citation)
                if dedup_key not in seen_hits:
                    seen_hits.add(dedup_key)
                    hits.append(hit)

        prov_counts: dict[str, int] = {"public_api": 0, "web_grounded": 0}
        for hit in hits:
            prov_counts[hit.provenance] = prov_counts.get(hit.provenance, 0) + 1

        return GroundedSearchResult(
            status="completed",
            minimized_query=minimized.query,
            redactions=list(minimized.redactions),
            jurisdictions=selected_codes,
            hits=hits,
            deadline_hints=deadline_hints,
            provenance_summary=prov_counts,
            adapter_statuses=adapter_statuses,
            eu_us_legal_adapters_enabled=self.public_api_enabled,
            web_grounding_enabled=self.web_grounding_enabled,
        )


def build_registry(
    settings: Settings,
    *,
    eurlex_transport: httpx.AsyncBaseTransport | None = None,
    ecfr_transport: httpx.AsyncBaseTransport | None = None,
    courtlistener_transport: httpx.AsyncBaseTransport | None = None,
    uk_transport: httpx.AsyncBaseTransport | None = None,
    grounding_client_factory: Callable[[], Any] | None = None,
) -> JurisdictionRegistry:
    """Construct a `JurisdictionRegistry` strictly gated by application `Settings`."""
    public_enabled = bool(settings.eu_us_legal_adapters_enabled)
    grounding_enabled = bool(settings.web_grounding_enabled)
    timeout = settings.legal_adapter_timeout_seconds

    eu = EUEurLexAdapter(
        timeout=timeout,
        transport=eurlex_transport,
        enabled=public_enabled,
    )
    ecfr = USECFRAdapter(
        timeout=timeout,
        transport=ecfr_transport,
        enabled=public_enabled,
    )
    courtlistener = USCourtListenerAdapter(
        api_token=settings.courtlistener_api_token.get_secret_value(),
        timeout=timeout,
        transport=courtlistener_transport,
        enabled=public_enabled,
    )
    us_fed = USFedCompositeAdapter(
        ecfr=ecfr,
        courtlistener=courtlistener,
        enabled=public_enabled,
    )
    uk = UKLegislationAdapter(
        timeout=timeout,
        transport=uk_transport,
        enabled=public_enabled,
    )
    us_ca = USCaliforniaStateAdapter(web_grounding_enabled=grounding_enabled)
    us_ny = USNewYorkStateAdapter(web_grounding_enabled=grounding_enabled)

    grounding = GoogleGroundingAdapter(
        enabled=grounding_enabled,
        vertex_project=settings.effective_vertex_project,
        vertex_location=settings.vertex_location,
        api_key=settings.gemini_api_key.get_secret_value(),
        model=settings.effective_web_grounding_model,
        timeout=settings.web_grounding_timeout_seconds,
        client_factory=grounding_client_factory,
    )

    return JurisdictionRegistry(
        public_api_enabled=public_enabled,
        web_grounding_enabled=grounding_enabled,
        adapters={
            "EU": eu,
            "US-FED": us_fed,
            "US-CA": us_ca,
            "US-NY": us_ny,
            "UK": uk,
        },
        grounding_adapter=grounding,
    )
