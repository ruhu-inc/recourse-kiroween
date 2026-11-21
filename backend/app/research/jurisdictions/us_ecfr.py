"""US Federal Regulations adapter backed by the public eCFR Search API v1.

All outbound queries pass through `minimize_legal_query`. Returned hits carry
`provenance="public_api"` and `verified_official_corpus=False`.
"""
from __future__ import annotations

import html
import logging
import re
from typing import Any
from urllib.parse import quote_plus

import httpx

from app.research.jurisdictions.base import (
    AdapterMetadata,
    AuthorityHit,
    DeadlineHint,
    minimize_legal_query,
)

logger = logging.getLogger(__name__)

ECFR_SEARCH_URL = "https://www.ecfr.gov/api/search/v1/results"
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _clean_html(raw: object) -> str:
    if not isinstance(raw, str) or not raw:
        return ""
    stripped = _TAG_RE.sub("", html.unescape(raw))
    return _WS_RE.sub(" ", stripped).strip()


class USECFRAdapter:
    """Async adapter for the U.S. Electronic Code of Federal Regulations (eCFR)."""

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
            jurisdiction_code="US-FED",
            country="United States",
            display_name="US Federal Regulations (eCFR)",
            languages=["en"],
            provenance="public_api",
            source_api="ecfr",
            verification_authority="U.S. Office of the Federal Register (GPO)",
            deadline_rules=[
                "EEOC Title VII / ADA Charge Filing: 180 or 300 days",
                "COBRA Health Continuation Election: 60 days",
                "OWBPA Severance Review / Revocation: 21 days / 7 days",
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
        """Query the public eCFR v1 search endpoint using a minimized query."""
        if not self._enabled or limit <= 0:
            return []
        try:
            minimized = minimize_legal_query(query, jurisdiction="US-FED", topic=topic)
        except ValueError:
            return []

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                transport=self.transport,
                follow_redirects=True,
            ) as client:
                resp = await client.get(
                    ECFR_SEARCH_URL,
                    params={"query": minimized.query, "per_page": min(limit, 20)},
                    headers={"Accept": "application/json"},
                )
                resp.raise_for_status()
                payload = resp.json()
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            logger.warning("eCFR search failed gracefully: %s", type(exc).__name__)
            return []

        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            return []

        hits: list[AuthorityHit] = []
        for item in results[:limit]:
            if not isinstance(item, dict):
                continue
            raw_hierarchy = item.get("hierarchy")
            hierarchy: dict[str, Any] = raw_hierarchy if isinstance(raw_hierarchy, dict) else {}
            raw_headings = item.get("headings")
            headings: dict[str, Any] = raw_headings if isinstance(raw_headings, dict) else {}
            raw_hier_headings = item.get("hierarchy_headings")
            hier_headings: dict[str, Any] = (
                raw_hier_headings if isinstance(raw_hier_headings, dict) else {}
            )

            title_num = str(hierarchy.get("title") or "").strip()
            part_num = str(hierarchy.get("part") or "").strip()
            section_num = str(hierarchy.get("section") or "").strip()

            section_heading = _clean_html(headings.get("section"))
            part_heading = _clean_html(headings.get("part"))
            title_heading = _clean_html(headings.get("title"))
            title_text = section_heading or part_heading or title_heading or "Federal Regulation"

            if title_num and section_num:
                citation = f"{title_num} CFR § {section_num}"
            elif title_num and part_num:
                citation = f"{title_num} CFR Part {part_num}"
            elif title_num:
                citation = f"Title {title_num} CFR"
            else:
                citation = (
                    _clean_html(hier_headings.get("section")) or "Code of Federal Regulations"
                )

            raw_url = item.get("url")
            if isinstance(raw_url, str) and raw_url.startswith(("https://", "http://")):
                url = raw_url
            elif title_num and part_num and section_num:
                url = (
                    f"https://www.ecfr.gov/current/title-{title_num}/"
                    f"part-{part_num}/section-{section_num}"
                )
            elif title_num and part_num:
                url = f"https://www.ecfr.gov/current/title-{title_num}/part-{part_num}"
            elif title_num:
                url = f"https://www.ecfr.gov/current/title-{title_num}"
            else:
                url = (
                    f"https://www.ecfr.gov/search?search%5Bquery%5D="
                    f"{quote_plus(minimized.query)}"
                )

            snippet = _clean_html(item.get("full_text_excerpt")) or title_text
            published_date = item.get("starts_on")

            hits.append(
                AuthorityHit(
                    source_api="ecfr",
                    jurisdiction="US-FED",
                    title=title_text[:280],
                    citation=citation[:180],
                    url=url,
                    snippet=snippet[:500],
                    provenance="public_api",
                    published_date=str(published_date) if published_date else None,
                    verified_official_corpus=False,
                )
            )
        return hits

    def detect_deadlines(self, text: str) -> list[DeadlineHint]:
        """Detect non-binding U.S. federal statutory filing/election deadline hints."""
        lower = text.lower()
        hints: list[DeadlineHint] = []

        if any(
            kw in lower
            for kw in ("eeoc", "title vii", "ada discrimination", "federal discrimination")
        ):
            hints.append(
                DeadlineHint(
                    jurisdiction="US-FED",
                    rule_name="EEOC Federal Discrimination Charge Filing",
                    deadline_days=180,
                    summary=(
                        "Federal discrimination charges generally must be filed with the EEOC "
                        "within 180 calendar days (extended to 300 days where a state/local "
                        "FEPA applies)."
                    ),
                    severity="high",
                    statute_citation="42 U.S.C. § 2000e-5(e)(1) (Title VII)",
                )
            )
        if "cobra" in lower:
            hints.append(
                DeadlineHint(
                    jurisdiction="US-FED",
                    rule_name="COBRA Continuation Coverage Election",
                    deadline_days=60,
                    summary=(
                        "Qualified beneficiaries generally have at least 60 days to elect "
                        "COBRA health coverage continuation."
                    ),
                    severity="medium",
                    statute_citation="29 U.S.C. § 1165(a)(1)",
                )
            )
        if any(kw in lower for kw in ("owbpa", "adea", "age discrimination", "severance waiver")):
            hints.append(
                DeadlineHint(
                    jurisdiction="US-FED",
                    rule_name="OWBPA 21-Day Severance Review Window",
                    deadline_days=21,
                    summary=(
                        "Under the OWBPA, employees age 40+ generally must be given at least "
                        "21 days (45 days in a group layoff) to consider a waiver and 7 days "
                        "after signing to revoke."
                    ),
                    severity="high",
                    statute_citation="29 U.S.C. § 626(f)(1)(F)-(G)",
                )
            )
        return hints
