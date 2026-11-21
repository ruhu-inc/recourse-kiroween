"""United Kingdom legislation adapter backed by legislation.gov.uk Atom feeds.

All outbound queries pass through `minimize_legal_query`. Returned hits carry
`provenance="public_api"` and `verified_official_corpus=False`.
"""
from __future__ import annotations

import logging
import re
from xml.etree import ElementTree as ET  # noqa: S405 (DOCTYPE/ENTITY rejected before parse)

import httpx

from app.research.jurisdictions.base import (
    AdapterMetadata,
    AuthorityHit,
    DeadlineHint,
    minimize_legal_query,
)

logger = logging.getLogger(__name__)

UK_LEGISLATION_SEARCH_URL = "https://www.legislation.gov.uk/search"
_ATOM_NS = "http://www.w3.org/2005/Atom"
_UKM_NS = "http://www.legislation.gov.uk/namespaces/metadata"
_WS_RE = re.compile(r"\s+")
_PATH_CIT_RE = re.compile(r"/(ukpga|uksi|asp|asc|anaw|nia)/(\d{4})/(\d+)")
_UNSAFE_XML_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def _normalize_url(url: str) -> str:
    if url.startswith("http://www.legislation.gov.uk"):
        return "https://" + url[len("http://") :]
    return url


def _extract_citation(entry: ET.Element, entry_id: str, title: str) -> str:
    year_el = entry.find(f"{{{_UKM_NS}}}Year")
    num_el = entry.find(f"{{{_UKM_NS}}}Number")
    if year_el is not None and num_el is not None:
        year = year_el.attrib.get("Value", "").strip()
        num = num_el.attrib.get("Value", "").strip()
        match = _PATH_CIT_RE.search(entry_id)
        prefix = match.group(1).upper() if match else "UK"
        if year and num:
            return f"{prefix} {year}/{num}"

    match = _PATH_CIT_RE.search(entry_id)
    if match:
        return f"{match.group(1).upper()} {match.group(2)}/{match.group(3)}"
    return title[:80]


class UKLegislationAdapter:
    """Async adapter for UK Acts and Statutory Instruments via legislation.gov.uk."""

    def __init__(
        self,
        *,
        timeout: float = 6.0,
        transport: httpx.AsyncBaseTransport | None = None,
        enabled: bool = True,
    ) -> None:
        self.timeout = timeout
        self.transport = transport
        self._enabled = enabled
        self._metadata = AdapterMetadata(
            jurisdiction_code="UK",
            country="United Kingdom",
            display_name="United Kingdom Legislation (legislation.gov.uk)",
            languages=["en"],
            provenance="public_api",
            source_api="uk_legislation",
            verification_authority="The National Archives (UK)",
            deadline_rules=[
                "Consumer Contracts Regulations 2013 Cancellation Period: 14 days",
                "UK Employment Tribunal Unfair Dismissal / ACAS Early Conciliation: 90 days",
            ],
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
        """Query legislation.gov.uk Atom/XML search feed using a minimized query."""
        if not self._enabled or limit <= 0:
            return []
        try:
            minimized = minimize_legal_query(query, jurisdiction="UK", topic=topic)
        except ValueError:
            return []

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                transport=self.transport,
                follow_redirects=True,
            ) as client:
                resp = await client.get(
                    UK_LEGISLATION_SEARCH_URL,
                    params={"text": minimized.query},
                    headers={"Accept": "application/atom+xml, application/xml, text/xml"},
                )
                resp.raise_for_status()
                xml_text = resp.text
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            logger.warning("UK legislation.gov.uk search failed gracefully: %s", type(exc).__name__)
            return []

        if _UNSAFE_XML_RE.search(xml_text):
            logger.warning("UK legislation.gov.uk response rejected due to XML DTD/ENTITY.")
            return []

        try:
            root = ET.fromstring(xml_text)  # noqa: S314 (DOCTYPE/ENTITY rejected above)
        except ET.ParseError as exc:
            logger.warning("UK legislation.gov.uk XML parse failed gracefully: %s", exc)
            return []

        hits: list[AuthorityHit] = []
        for entry in root.findall(f"{{{_ATOM_NS}}}entry")[:limit]:
            title_el = entry.find(f"{{{_ATOM_NS}}}title")
            id_el = entry.find(f"{{{_ATOM_NS}}}id")
            if title_el is None or not (title_el.text or "").strip():
                continue

            title = _WS_RE.sub(" ", (title_el.text or "").strip())
            entry_id = (id_el.text or "").strip() if id_el is not None else ""

            url = ""
            for link in entry.findall(f"{{{_ATOM_NS}}}link"):
                rel = link.attrib.get("rel", "")
                link_type = link.attrib.get("type", "")
                href = link.attrib.get("href", "").strip()
                if rel == "alternate" and link_type == "text/html" and href:
                    url = href
                    break
                if not rel and href and not url:
                    url = href
            if not url:
                url = entry_id
            url = _normalize_url(url)
            if not url.startswith(("https://", "http://")):
                continue

            citation = _extract_citation(entry, entry_id, title)
            summary_el = entry.find(f"{{{_ATOM_NS}}}summary")
            summary = (
                _WS_RE.sub(" ", (summary_el.text or "").strip()) if summary_el is not None else ""
            )
            snippet = summary or f"{title} ({citation})"

            updated_el = entry.find(f"{{{_ATOM_NS}}}updated")
            if updated_el is None:
                updated_el = entry.find(f"{{{_ATOM_NS}}}published")
            published_date = (
                (updated_el.text or "").strip()[:10]
                if updated_el is not None and updated_el.text
                else None
            )

            hits.append(
                AuthorityHit(
                    source_api="uk_legislation",
                    jurisdiction="UK",
                    title=title[:280],
                    citation=citation[:180],
                    url=url,
                    snippet=snippet[:500],
                    provenance="public_api",
                    published_date=published_date or None,
                    verified_official_corpus=False,
                )
            )
        return hits

    def detect_deadlines(self, text: str) -> list[DeadlineHint]:
        """Detect non-binding UK statutory consumer and employment deadline hints."""
        lower = text.lower()
        hints: list[DeadlineHint] = []

        uk_context = any(
            kw in lower
            for kw in (
                "uk",
                "united kingdom",
                "england",
                "wales",
                "scotland",
                "london",
                "legislation.gov.uk",
                "consumer contracts",
                "si 2013/3134",
                "employment rights act",
            )
        )
        cancel_context = any(
            kw in lower
            for kw in (
                "cancel",
                "cancellation",
                "cooling-off",
                "cooling off",
                "distance selling",
                "consumer contracts",
                "online purchase",
                "refund",
            )
        )
        if ("consumer contracts" in lower) or (uk_context and cancel_context):
            hints.append(
                DeadlineHint(
                    jurisdiction="UK",
                    rule_name="UK Consumer Contracts 14-Day Cancellation",
                    deadline_days=14,
                    summary=(
                        "Under the Consumer Contracts Regulations 2013, UK consumers generally "
                        "have 14 days to cancel distance or off-premises contracts."
                    ),
                    severity="high",
                    statute_citation="Consumer Contracts Regulations 2013, Regs. 29-30",
                )
            )

        if uk_context and any(
            kw in lower for kw in ("unfair dismissal", "employment tribunal", "acas")
        ):
            hints.append(
                DeadlineHint(
                    jurisdiction="UK",
                    rule_name="UK Employment Tribunal 3-Month Less 1 Day Limit",
                    deadline_days=90,
                    summary=(
                        "UK unfair dismissal claims generally require starting ACAS early "
                        "conciliation within 3 months less 1 day of the effective termination date."
                    ),
                    severity="high",
                    statute_citation="Employment Rights Act 1996, s. 111",
                )
            )
        return hints
