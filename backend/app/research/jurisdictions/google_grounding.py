"""Vertex AI / Gemini Google Search Grounding adapter for EU & US legal authorities.

Strict safety and provenance invariants:
- Explicitly gated by `WEB_GROUNDING_ENABLED` (default False / fail-closed).
- Every query MUST pass through `minimize_legal_query` before calling the model.
- Extracts ONLY real `grounding_chunks` (with valid `http(s)` web URIs) returned
  by Google Search Grounding. Never fabricates URLs or citations.
- Every returned `AuthorityHit` carries `provenance="web_grounded"` and
  `verified_official_corpus=False`, strictly separate from `open_alvary_official`.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from google import genai
from google.genai import types

from app.research.jurisdictions.base import (
    AdapterMetadata,
    AuthorityHit,
    DeadlineHint,
    minimize_legal_query,
)

logger = logging.getLogger(__name__)

SUPPORTED_GROUNDED_JURISDICTIONS: tuple[str, ...] = (
    "EU",
    "US-FED",
    "US-CA",
    "US-NY",
    "UK",
)

_JURISDICTION_SCOPES: dict[str, str] = {
    "EU": "European Union primary legislation (EUR-Lex, Regulations, Directives, CJEU)",
    "US-FED": (
        "United States federal statutes (U.S.C.), federal regulations (eCFR), "
        "and federal courts"
    ),
    "US-CA": (
        "California state statutes (leginfo.legislature.ca.gov) "
        "and California municipal codes"
    ),
    "US-NY": "New York state statutes (nysenate.gov / NY Consolidated Laws) and NYC regulations",
    "UK": "United Kingdom Acts and Statutory Instruments (legislation.gov.uk)",
}


def _extract_chunk_snippets(candidate: Any) -> dict[int, str]:
    """Map grounding_chunk index -> grounded text segment from `grounding_supports`."""
    gm = getattr(candidate, "grounding_metadata", None)
    supports = getattr(gm, "grounding_supports", None) or []
    snippets: dict[int, str] = {}
    for support in supports:
        segment = getattr(support, "segment", None)
        seg_text = str(getattr(segment, "text", "") or "").strip()
        if not seg_text:
            continue
        indices = getattr(support, "grounding_chunk_indices", None) or []
        for idx in indices:
            if isinstance(idx, int) and idx not in snippets:
                snippets[idx] = seg_text
    return snippets


class GoogleGroundingAdapter:
    """Vertex AI / Gemini Google Search grounding adapter scoped to EU & US legal authorities."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        vertex_project: str = "",
        vertex_location: str = "global",
        api_key: str = "",
        model: str = "gemini-2.5-flash",
        timeout: float = 25.0,
        jurisdiction_code: str = "EU",
        client_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._enabled = bool(enabled)
        self._vertex_project = vertex_project.strip()
        self._vertex_location = vertex_location.strip() or "global"
        self._api_key = api_key.strip()
        self._model = model.strip() or "gemini-2.5-flash"
        self._timeout = timeout
        self._jurisdiction_code = jurisdiction_code.strip().upper() or "EU"
        self._client_factory = client_factory
        self._metadata = AdapterMetadata(
            jurisdiction_code=self._jurisdiction_code,
            country="Multi-Jurisdiction (EU / US / UK)",
            display_name="Vertex AI / Gemini Google Search Grounding (EU & US Legal Authorities)",
            languages=["en"],
            provenance="web_grounded",
            source_api="google_search_grounding",
            verification_authority="Google Search Grounding (non-binding web retrieval)",
            deadline_rules=[],
            enabled=self._enabled,
            configured=self.is_configured,
        )

    @property
    def metadata(self) -> AdapterMetadata:
        return self._metadata

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    @property
    def is_configured(self) -> bool:
        return bool(
            self._client_factory is not None
            or self._vertex_project
            or self._api_key
        )

    def _build_client(self) -> Any:
        if self._client_factory is not None:
            return self._client_factory()
        if self._vertex_project:
            return genai.Client(
                vertexai=True,
                project=self._vertex_project,
                location=self._vertex_location,
            )
        if self._api_key:
            return genai.Client(api_key=self._api_key)
        raise RuntimeError("Google Search Grounding client is not configured")

    async def search(
        self,
        query: str,
        *,
        limit: int = 4,
        topic: str | None = None,
        jurisdiction: str | None = None,
    ) -> list[AuthorityHit]:
        """Run Google Search Grounding for a minimized EU/US legal query.

        Fail-closed: returns `[]` immediately when `WEB_GROUNDING_ENABLED` is False
        or when credentials are not configured.
        """
        if not self._enabled or not self.is_configured or limit <= 0:
            return []

        target_jur = (jurisdiction or self._jurisdiction_code).strip().upper()
        if target_jur not in SUPPORTED_GROUNDED_JURISDICTIONS:
            return []

        try:
            minimized = minimize_legal_query(query, jurisdiction=target_jur, topic=topic)
        except ValueError:
            return []

        scope_desc = _JURISDICTION_SCOPES[target_jur]
        prompt = (
            f"Use Google Search to locate current authoritative primary legal sources in "
            f"{scope_desc} relevant to the following generic legal issue: {minimized.query}. "
            "Always search the web for official statutory, regulatory, or agency URLs and "
            "respond concisely with verified citations only. Do not invent citations."
        )
        config = types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.1,
        )

        try:
            client = self._build_client()
            response = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=self._model,
                    contents=prompt,
                    config=config,
                ),
                timeout=self._timeout,
            )
        except Exception as exc:  # noqa: BLE001 (resilient adapter boundary)
            logger.warning(
                "Google Search Grounding failed gracefully (%s)", type(exc).__name__
            )
            return []

        return self._extract_grounding_hits(response, jurisdiction=target_jur, limit=limit)

    def _extract_grounding_hits(
        self,
        response: Any,
        *,
        jurisdiction: str,
        limit: int,
    ) -> list[AuthorityHit]:
        """Extract only verified grounding_chunks with real http(s) URIs."""
        summary_text = str(getattr(response, "text", None) or "").strip()
        candidates = getattr(response, "candidates", None) or []
        hits: list[AuthorityHit] = []
        seen_uris: set[str] = set()

        for candidate in candidates:
            gm = getattr(candidate, "grounding_metadata", None)
            chunks = getattr(gm, "grounding_chunks", None) or []
            chunk_snippets = _extract_chunk_snippets(candidate)
            for idx, chunk in enumerate(chunks):
                web = getattr(chunk, "web", None)
                if web is None:
                    continue
                uri = str(getattr(web, "uri", "") or "").strip()
                title = str(getattr(web, "title", "") or "").strip()
                if not uri.startswith(("https://", "http://")) or uri in seen_uris:
                    continue
                seen_uris.add(uri)
                snippet = (
                    chunk_snippets.get(idx)
                    or (summary_text[:360] if summary_text else "")
                    or title
                    or uri
                )
                hits.append(
                    AuthorityHit(
                        source_api="google_search_grounding",
                        jurisdiction=jurisdiction,
                        title=(title or f"{jurisdiction} Web-Grounded Legal Source")[:280],
                        citation=(title or "Google Search Grounded Source")[:180],
                        url=uri,
                        snippet=snippet[:500],
                        provenance="web_grounded",
                        published_date=None,
                        verified_official_corpus=False,
                    )
                )
                if len(hits) >= limit:
                    return hits
        return hits

    def detect_deadlines(self, text: str) -> list[DeadlineHint]:
        """Web grounding adapter does not hardcode statutory deadlines."""
        return []
