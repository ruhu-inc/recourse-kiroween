"""US Case Law adapter backed by the CourtListener public REST API v4.

All outbound queries pass through `minimize_legal_query`. Returned hits carry
`provenance="public_api"` and `verified_official_corpus=False`.
"""
from __future__ import annotations

import html
import logging
import re

import httpx

from app.research.jurisdictions.base import (
    AdapterMetadata,
    AuthorityHit,
    DeadlineHint,
    minimize_legal_query,
)

logger = logging.getLogger(__name__)

COURTLISTENER_SEARCH_URL = "https://www.courtlistener.com/api/rest/v4/search/"
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _clean_text(raw: object) -> str:
    if not isinstance(raw, str) or not raw:
        return ""
    return _WS_RE.sub(" ", _TAG_RE.sub("", html.unescape(raw))).strip()


class USCourtListenerAdapter:
    """Async adapter for U.S. judicial opinions via CourtListener API v4."""

    def __init__(
        self,
        *,
        api_token: str = "",
        timeout: float = 6.0,
        transport: httpx.AsyncBaseTransport | None = None,
        enabled: bool = True,
    ) -> None:
        self._api_token = api_token.strip()
        self.timeout = timeout
        self.transport = transport
        self._enabled = enabled
        self._metadata = AdapterMetadata(
            jurisdiction_code="US-FED",
            country="United States",
            display_name="US Case Law (CourtListener v4)",
            languages=["en"],
            provenance="public_api",
            source_api="courtlistener",
            verification_authority="Free Law Project / CourtListener",
            deadline_rules=[],
            enabled=enabled,
            configured=bool(self._api_token) or transport is not None,
        )

    @property
    def metadata(self) -> AdapterMetadata:
        return self._metadata

    @property
    def is_configured(self) -> bool:
        return bool(self._api_token) or self.transport is not None

    async def search(
        self,
        query: str,
        *,
        limit: int = 4,
        topic: str | None = None,
    ) -> list[AuthorityHit]:
        """Query CourtListener v4 judicial opinion search using a minimized query."""
        if not self._enabled or limit <= 0:
            return []
        if not self.is_configured:
            logger.debug("CourtListener unconfigured (missing token); returning empty list.")
            return []
        try:
            minimized = minimize_legal_query(query, jurisdiction="US-FED", topic=topic)
        except ValueError:
            return []

        headers: dict[str, str] = {"Accept": "application/json"}
        if self._api_token:
            headers["Authorization"] = f"Token {self._api_token}"

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                transport=self.transport,
                follow_redirects=True,
            ) as client:
                resp = await client.get(
                    COURTLISTENER_SEARCH_URL,
                    params={"q": minimized.query, "type": "o"},
                    headers=headers,
                )
                if resp.status_code in (401, 403):
                    logger.info("CourtListener returned %s (unauthorized).", resp.status_code)
                    return []
                resp.raise_for_status()
                payload = resp.json()
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            logger.warning("CourtListener search failed gracefully: %s", type(exc).__name__)
            return []

        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            return []

        hits: list[AuthorityHit] = []
        for item in results[:limit]:
            if not isinstance(item, dict):
                continue

            case_name = str(item.get("caseName") or item.get("case_name") or "").strip()
            if not case_name:
                continue

            raw_citation = item.get("citation")
            if isinstance(raw_citation, list) and raw_citation:
                citation = str(raw_citation[0]).strip()
            elif isinstance(raw_citation, str) and raw_citation.strip():
                citation = raw_citation.strip()
            else:
                court = str(item.get("court") or "U.S. Court").strip()
                docket = str(item.get("docketNumber") or "").strip()
                citation = f"{court} {docket}".strip()

            abs_url = str(item.get("absolute_url") or "").strip()
            if not abs_url:
                continue
            url = (
                abs_url
                if abs_url.startswith(("https://", "http://"))
                else f"https://www.courtlistener.com{abs_url}"
            )

            snippet = _clean_text(item.get("snippet"))
            if not snippet:
                opinions = item.get("opinions")
                if isinstance(opinions, list) and opinions and isinstance(opinions[0], dict):
                    snippet = _clean_text(opinions[0].get("snippet"))
            if not snippet:
                snippet = f"{case_name} ({citation})"

            published_date = item.get("dateFiled") or item.get("date_filed")

            hits.append(
                AuthorityHit(
                    source_api="courtlistener",
                    jurisdiction="US-FED",
                    title=case_name[:280],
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
        """Case-law adapter does not assert statutory deadlines independently."""
        return []
