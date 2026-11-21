"""European Union legal retrieval adapter backed by EUR-Lex CELLAR SPARQL and ELI resolution.

All outbound queries pass through `minimize_legal_query`. Returned hits carry
`provenance="public_api"` and `verified_official_corpus=False`.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import httpx

from app.research.jurisdictions.base import (
    AdapterMetadata,
    AuthorityHit,
    DeadlineHint,
    minimize_legal_query,
)

logger = logging.getLogger(__name__)

EURLEX_SPARQL_URL = "https://publications.europa.eu/webapi/rdf/sparql"
_TOKEN_RE = re.compile(r"[A-Za-z0-9]{2,}")
_WS_RE = re.compile(r"\s+")
_CELEX_RE = re.compile(r"^3(?P<year>\d{4})(?P<kind>[RLD])(?P<num>\d{4})$")

_ELI_TYPE_MAP: dict[str, str] = {
    "R": "reg",
    "L": "dir",
    "D": "dec",
}


@dataclass(frozen=True)
class _LandmarkEUAct:
    celex: str
    title: str
    citation: str
    eli_uri: str
    snippet: str
    published_date: str
    keywords: tuple[str, ...]


LANDMARK_EU_ACTS: tuple[_LandmarkEUAct, ...] = (
    _LandmarkEUAct(
        celex="32016R0679",
        title="General Data Protection Regulation (GDPR) — Regulation (EU) 2016/679",
        citation="Regulation (EU) 2016/679 (CELEX:32016R0679)",
        eli_uri="https://eur-lex.europa.eu/eli/reg/2016/679/oj",
        snippet=(
            "EU regulation on the protection of natural persons with regard to the processing "
            "of personal data and on the free movement of such data (GDPR)."
        ),
        published_date="2016-04-27",
        keywords=(
            "gdpr",
            "rgpd",
            "2016/679",
            "data protection",
            "personal data",
            "dsar",
            "erasure",
        ),
    ),
    _LandmarkEUAct(
        celex="32024R1689",
        title="Artificial Intelligence Act — Regulation (EU) 2024/1689",
        citation="Regulation (EU) 2024/1689 (CELEX:32024R1689)",
        eli_uri="https://eur-lex.europa.eu/eli/reg/2024/1689/oj",
        snippet=(
            "Harmonised rules on artificial intelligence across the European Union, establishing "
            "risk-based obligations for AI systems and general-purpose AI models."
        ),
        published_date="2024-06-13",
        keywords=("ai act", "artificial intelligence act", "2024/1689", "high-risk ai", "gpai"),
    ),
    _LandmarkEUAct(
        celex="32011L0083",
        title="Consumer Rights Directive — Directive 2011/83/EU",
        citation="Directive 2011/83/EU (CELEX:32011L0083)",
        eli_uri="https://eur-lex.europa.eu/eli/dir/2011/83/oj",
        snippet=(
            "EU consumer rights directive governing distance and off-premises contracts, "
            "pre-contractual information duties, and the 14-day right of withdrawal."
        ),
        published_date="2011-10-25",
        keywords=("consumer rights", "2011/83", "right of withdrawal", "distance contract"),
    ),
    _LandmarkEUAct(
        celex="32004R0261",
        title="Air Passenger Rights Regulation (EU261) — Regulation (EC) No 261/2004",
        citation="Regulation (EC) No 261/2004 (CELEX:32004R0261)",
        eli_uri="https://eur-lex.europa.eu/eli/reg/2004/261/oj",
        snippet=(
            "Common rules on compensation and assistance to air passengers in the event of "
            "denied boarding, cancellation, or long delay of flights."
        ),
        published_date="2004-02-11",
        keywords=(
            "eu261",
            "ec 261",
            "261/2004",
            "flight delay",
            "denied boarding",
            "air passenger",
        ),
    ),
    _LandmarkEUAct(
        celex="32022R2065",
        title="Digital Services Act (DSA) — Regulation (EU) 2022/2065",
        citation="Regulation (EU) 2022/2065 (CELEX:32022R2065)",
        eli_uri="https://eur-lex.europa.eu/eli/reg/2022/2065/oj",
        snippet=(
            "EU framework for online intermediary services, notice-and-action duties, "
            "and transparency obligations for online platforms."
        ),
        published_date="2022-10-19",
        keywords=("digital services act", "dsa", "2022/2065", "online platform", "intermediary"),
    ),
)


def celex_to_eli_url(celex: str) -> str | None:
    """Resolve an EU legislation CELEX number (e.g. `32016R0679`) to its official ELI URI."""
    match = _CELEX_RE.fullmatch(celex.strip().upper())
    if not match:
        return None
    eli_type = _ELI_TYPE_MAP.get(match.group("kind"))
    if eli_type is None:
        return None
    year = match.group("year")
    number = int(match.group("num"))
    return f"https://eur-lex.europa.eu/eli/{eli_type}/{year}/{number}/oj"


def resolve_landmark_eli(query: str, *, limit: int = 4) -> list[AuthorityHit]:
    """Match minimized query keywords against landmark EU ELI legislation pointers."""
    lower = query.lower()
    scored: list[tuple[int, _LandmarkEUAct]] = []
    for act in LANDMARK_EU_ACTS:
        score = sum(1 for kw in act.keywords if kw in lower)
        if score > 0:
            scored.append((score, act))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [
        AuthorityHit(
            source_api="eurlex",
            jurisdiction="EU",
            title=act.title,
            citation=act.citation,
            url=act.eli_uri,
            eli_uri=act.eli_uri,
            snippet=act.snippet,
            provenance="public_api",
            published_date=act.published_date,
            verified_official_corpus=False,
        )
        for _, act in scored[:limit]
    ]


def _build_sparql_query(query: str, limit: int) -> str | None:
    """Build a parameterized-safe Virtuoso SPARQL query from sanitized alphanumeric tokens."""
    tokens = _TOKEN_RE.findall(query)[:4]
    if not tokens:
        return None
    contains_expr = " AND ".join(f'"{tok}"' for tok in tokens)
    safe_limit = max(1, min(int(limit), 20))
    return (
        "PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>\n"
        "SELECT DISTINCT ?celex ?title ?date WHERE {\n"
        "  ?expr cdm:expression_title ?title .\n"
        f"  ?title bif:contains '{contains_expr}' .\n"
        "  ?expr cdm:expression_uses_language "
        "<http://publications.europa.eu/resource/authority/language/ENG> .\n"
        "  ?expr cdm:expression_belongs_to_work ?work .\n"
        "  ?work cdm:resource_legal_id_celex ?celex .\n"
        '  FILTER(REGEX(STR(?celex), "^3[0-9]{4}[RLD]"))\n'
        "  OPTIONAL { ?work cdm:work_date_document ?date . }\n"
        "}\n"
        f"LIMIT {safe_limit}"
    )


class EUEurLexAdapter:
    """Async adapter for EU Regulations & Directives via EUR-Lex CELLAR SPARQL and ELI URIs."""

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
            jurisdiction_code="EU",
            country="European Union",
            display_name="European Union Law (EUR-Lex CELLAR / ELI)",
            languages=["en", "fr", "de", "es"],
            provenance="public_api",
            source_api="eurlex",
            verification_authority="Publications Office of the European Union (EUR-Lex)",
            deadline_rules=[
                "GDPR Arts. 12(3) & 15 DSAR Response: 30 days (1 month)",
                "GDPR Art. 33 Personal Data Breach Authority Notification: 72 hours (3 days)",
                "EU Consumer Rights Directive 2011/83/EU Withdrawal: 14 days",
                "EU AI Act Reg. (EU) 2024/1689 Art. 73 Serious Incident Report: up to 15 days",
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
        """Query EUR-Lex CELLAR SPARQL with a minimized query and resolve ELI URIs."""
        if not self._enabled or limit <= 0:
            return []
        try:
            minimized = minimize_legal_query(query, jurisdiction="EU", topic=topic)
        except ValueError:
            return []

        sparql = _build_sparql_query(minimized.query, limit)
        if not sparql:
            return []

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                transport=self.transport,
                follow_redirects=True,
            ) as client:
                resp = await client.get(
                    EURLEX_SPARQL_URL,
                    params={
                        "query": sparql,
                        "format": "application/sparql-results+json",
                    },
                    headers={"Accept": "application/sparql-results+json"},
                )
                resp.raise_for_status()
                payload = resp.json()
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            logger.warning("EUR-Lex SPARQL search failed gracefully: %s", type(exc).__name__)
            return []

        results_obj = payload.get("results") if isinstance(payload, dict) else None
        bindings = results_obj.get("bindings") if isinstance(results_obj, dict) else None
        if not isinstance(bindings, list):
            return []

        hits: list[AuthorityHit] = []
        for row in bindings[:limit]:
            if not isinstance(row, dict):
                continue
            celex = str((row.get("celex") or {}).get("value") or "").strip()
            raw_title = str((row.get("title") or {}).get("value") or "").strip()
            title = _WS_RE.sub(" ", raw_title)
            date_val = (row.get("date") or {}).get("value")
            if not celex or not title:
                continue

            eli_uri = celex_to_eli_url(celex)
            url = eli_uri or f"https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{celex}"
            hits.append(
                AuthorityHit(
                    source_api="eurlex",
                    jurisdiction="EU",
                    title=title[:280],
                    citation=f"CELEX:{celex}",
                    url=url,
                    eli_uri=eli_uri,
                    snippet=f"{title} (EUR-Lex CELEX:{celex})"[:500],
                    provenance="public_api",
                    published_date=str(date_val) if date_val else None,
                    verified_official_corpus=False,
                )
            )

        if not hits:
            # SPARQL succeeded with zero rows; resolve landmark ELI pointers if query matches.
            return resolve_landmark_eli(minimized.query, limit=limit)
        return hits

    def detect_deadlines(self, text: str) -> list[DeadlineHint]:
        """Detect non-binding EU statutory deadline hints."""
        lower = text.lower()
        hints: list[DeadlineHint] = []

        if any(
            kw in lower
            for kw in (
                "gdpr",
                "rgpd",
                "dsar",
                "data subject",
                "personal data",
                "erasure",
                "right of access",
                "article 12",
                "article 15",
            )
        ):
            hints.append(
                DeadlineHint(
                    jurisdiction="EU",
                    rule_name="EU GDPR 30-Day Data Subject Request Deadline",
                    deadline_days=30,
                    summary=(
                        "Under GDPR Articles 12(3) and 15, controllers must respond to data "
                        "subject access or erasure requests within 1 month (approx. 30 days)."
                    ),
                    severity="high",
                    statute_citation="Regulation (EU) 2016/679 (GDPR), Arts. 12(3) & 15",
                )
            )

        if any(kw in lower for kw in ("data breach", "personal data breach", "article 33")):
            hints.append(
                DeadlineHint(
                    jurisdiction="EU",
                    rule_name="EU GDPR 72-Hour Data Breach Notification",
                    deadline_days=3,
                    summary=(
                        "Under GDPR Article 33, controllers must notify the supervisory authority "
                        "of a personal data breach without undue delay and, where feasible, "
                        "within 72 hours of becoming aware of it."
                    ),
                    severity="high",
                    statute_citation="Regulation (EU) 2016/679 (GDPR), Art. 33",
                )
            )

        if any(
            kw in lower for kw in ("directive 2011/83", "eu consumer rights", "eu withdrawal")
        ) or ("consumer rights" in lower and any(kw in lower for kw in ("withdraw", "cooling"))):
            hints.append(
                DeadlineHint(
                    jurisdiction="EU",
                    rule_name="EU Consumer Rights 14-Day Withdrawal",
                    deadline_days=14,
                    summary=(
                        "EU distance and off-premises consumer contracts generally provide a "
                        "14-day right of withdrawal."
                    ),
                    severity="high",
                    statute_citation="Directive 2011/83/EU, Art. 9",
                )
            )

        if any(kw in lower for kw in ("ai act", "2024/1689", "serious incident")):
            hints.append(
                DeadlineHint(
                    jurisdiction="EU",
                    rule_name="EU AI Act Serious Incident Reporting Window",
                    deadline_days=15,
                    summary=(
                        "Providers of high-risk AI systems must report serious incidents to "
                        "market surveillance authorities within 15 days (or 2/10 days for "
                        "widespread infringement or death)."
                    ),
                    severity="medium",
                    statute_citation="Regulation (EU) 2024/1689 (AI Act), Art. 73",
                )
            )

        return hints
