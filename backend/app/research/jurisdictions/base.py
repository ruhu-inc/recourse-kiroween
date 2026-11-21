"""Base types, protocol, provenance rules, and PII/narrative query minimizer for
multi-jurisdiction legal retrieval and web grounding.

Every outbound query sent to public legal APIs or Google Search Grounding MUST
pass through `minimize_legal_query` so private client names, party names,
contact identifiers, monetary specifics, raw document text, and matter
narratives never leave the platform.

Provenance separation is enforced structurally:
- `open_alvary_official`: verified official legal corpus (governed separately).
- `public_api`: public statutory/regulatory/case-law APIs (EUR-Lex, eCFR,
  CourtListener, legislation.gov.uk).
- `web_grounded`: Vertex AI / Gemini Google Search grounding chunks.

Public-API and web-grounded hits are NEVER marked `verified_official_corpus=True`
and NEVER override fail-closed legal advice gates.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.legal.open_alvary.egress import check_text as _egress_check_text
from app.legal.open_alvary.errors import EgressRejected

ProvenanceClass = Literal["open_alvary_official", "public_api", "web_grounded"]

NON_BINDING_NOTICE = (
    "Results returned from public legal APIs (provenance='public_api') and web search "
    "grounding (provenance='web_grounded') are non-binding research pointers only. "
    "They are strictly separated from the verified official corpus "
    "('open_alvary_official'), do not constitute legal advice, and do not satisfy or "
    "override fail-closed legal advice release gates. Confirm currentness and applicability "
    "with a qualified legal professional."
)

MAX_MINIMIZED_CHARS = 180
MAX_MINIMIZED_WORDS = 24

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+")
_WS_RE = re.compile(r"\s+")
_EMAIL_RE = re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b")
_URL_RE = re.compile(
    r"(?i)\b(?:https?|ftp)://\S+|\bwww\.\S+|\b[a-z0-9-]+\.(?:com|net|org|io|ai|eu|co|uk|gov)\b/\S*"
)
_IBAN_RE = re.compile(
    r"\b[A-Za-z]{2}\d{2}(?:[ ]?[A-Za-z0-9]{4}){2,7}(?:[ ]?[A-Za-z0-9]{1,4})?\b"
)
_SSN_RE = re.compile(r"\b\d{3}[-\s]\d{2}[-\s]\d{4}\b")
_PHONE_OR_ID_RE = re.compile(r"(?<!\w)(?:\+?\d[\d ().\-/]{6,}\d|\d{6,})(?!\w)")
_CURRENCY_RE = re.compile(
    r"(?i)(?:[$€£¥]\s?\d[\d,.\s]*\b|"
    r"\b(?:usd|eur|gbp|chf|cad|aud|sek|ngn)\s?\d[\d,.\s]*\b|"
    r"\b\d[\d,]*(?:\.\d{1,2})?\s?(?:usd|eur|gbp|dollars?|euros?|pounds?|sterling|bucks|cents?)\b)"
)
_ADDRESS_RE = re.compile(
    r"\b\d{1,5}\s+(?:[A-Za-z0-9'.-]+\s+){1,4}"
    r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|Lane|Ln\.?|"
    r"Drive|Dr\.?|Way|Court|Ct\.?|Place|Pl\.?|Terrace|Parkway|Pkwy\.?|"
    r"Square|Sq\.?|Crescent|Close|High\s+Street)"
    r"(?:\s*,?\s*(?:Apt\.?|Suite|Ste\.?|Unit|Flat|Floor)\s*[A-Za-z0-9-]+)?\b",
    re.IGNORECASE,
)
_ENTITY_SUFFIX_RE = re.compile(
    r"\b(?:[A-Z][A-Za-z0-9'&-]*\s+){1,4}"
    r"(?:LLC|L\.L\.C\.|Inc\.?|Ltd\.?|Limited|Corp\.?|Corporation|PLC|GmbH|"
    r"S\.A\.S\.|S\.A\.|B\.V\.|LLP|LP|Properties|Holdings|Management|Partners|"
    r"Enterprises|Group|Realty|Associates)\b\.?"
)
_HONORIFIC_NAME_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Sir|Lady|Lord)\.?\s+"
    r"[A-Z][a-z'’-]+(?:\s+[A-Z][a-z'’-]+){0,2}\b"
)
_ROLE_NAME_RE = re.compile(
    r"\b(?P<role>client|customer|plaintiff|defendant|claimant|respondent|"
    r"landlord|tenant|employer|employee|lessor|lessee|buyer|seller|patient|"
    r"complainant|petitioner|appellant|appellee|manager|supervisor|owner|agent)\s+"
    r"(?:named\s+|is\s+|called\s+)?(?P<name>[A-Z][a-z'’-]+(?:\s+[A-Z][a-z'’-]+){0,2})\b",
    re.IGNORECASE,
)
_POSSESSIVE_NAME_RE = re.compile(
    r"\b[A-Z][a-z'’-]+\s+[A-Z][a-z'’-]+(?:'s|’s)\b"
)
_TITLE_SEQ_RE = re.compile(r"\b[A-Z][a-z'’-]{1,24}(?:\s+[A-Z][a-z'’-]{1,24}){1,3}\b")
_CASE_NUMBER_RE = re.compile(
    r"(?i)\b(?:case|docket|account|invoice|order|policy|claim|ref|reference|ticket|file)"
    r"\s*(?:no\.?|number|#|:)?\s*[A-Za-z0-9-]{4,}\b"
)
_FIRST_PERSON_PREFIX_RE = re.compile(
    r"(?i)\b(?:my\s+client|our\s+client|i\s+am\s+writing|hello|hi|dear\s+counsel|"
    r"please\s+help\s+me|can\s+you\s+tell\s+me|we\s+are\s+suing|i\s+want\s+to\s+sue)\b"
)

# Generic legal, statutory, regulatory, and jurisdictional vocabulary allowed
# in Title-Case sequences so statutory names survive minimization intact.
_LEGAL_VOCAB: frozenset[str] = frozenset({
    "act", "acts", "administrative", "agency", "air", "ai", "americans",
    "antitrust", "appeal", "arbitration", "article", "articles", "authority",
    "bankruptcy", "bay", "berkeley", "board", "breach", "business",
    "california", "cancellation", "case", "chapter", "charge", "charter",
    "civil", "claim", "claims", "code", "commercial", "commission", "common",
    "company", "compensation", "competition", "compliance", "conciliation",
    "consumer", "consumers", "contract", "contracts", "cooling", "copyright",
    "council", "court", "courts", "criminal", "data", "decision", "delay",
    "deposit", "deposits", "digital", "directive", "directives", "disability",
    "disabilities", "disclosure", "discrimination", "dismissal", "dispute",
    "distance", "district", "division", "duty", "early", "electronic",
    "employment", "enforcement", "england", "equal", "erasure", "europe",
    "european", "eviction", "fair", "family", "federal", "filing", "final",
    "financial", "flight", "freedom", "general", "good", "government",
    "harassment", "health", "high", "housing", "human", "immigration",
    "information", "injunction", "insurance", "intellectual", "interest",
    "international", "judicial", "jurisdiction", "just", "justice", "kingdom",
    "labor", "labour", "landlord", "law", "laws", "lease", "leave", "legal",
    "legislation", "legislative", "liability", "limitation", "limitations",
    "local", "london", "los", "angeles", "market", "markets", "medical",
    "member", "minimum", "more", "municipal", "national", "negligence",
    "new", "non", "noncompete", "notice", "oakland", "obligation", "obligations",
    "office", "ordinance", "overtime", "parliament", "part", "passenger",
    "passengers", "patent", "pay", "payment", "penalty", "penalties",
    "personal", "privacy", "procedure", "product", "professional", "professions",
    "property", "protection", "public", "redress", "register", "regulation",
    "regulations", "remedy", "rent", "rental", "residential", "restraint",
    "restraints", "retaliation", "revocation", "right", "rights", "risk",
    "rule", "rules", "safety", "san", "diego", "francisco", "jose", "scotland",
    "section", "sections", "security", "selling", "separation", "service",
    "services", "severance", "silenced", "small", "stabilization", "standards",
    "state", "states", "statute", "statutes", "statutory", "subject",
    "supervisory", "supreme", "tax", "tenancy", "tenant", "tenants", "termination",
    "time", "title", "tort", "trade", "trademark", "treaty", "tribunal",
    "unfair", "union", "united", "unlawful", "unpaid", "wage", "wages",
    "waiting", "waiver", "wales", "warranty", "whistleblower", "withdrawal",
    "work", "worker", "workers", "workplace", "york", "of", "the", "and",
    "for", "on", "in", "to", "with", "under", "no", "cause",
})

_STOPWORDS: frozenset[str] = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "but", "by",
    "can", "could", "did", "do", "does", "for", "from", "had", "has", "have",
    "he", "her", "here", "hers", "him", "his", "how", "i", "if", "in", "into",
    "is", "it", "its", "just", "me", "my", "no", "not", "of", "on", "or",
    "our", "ours", "out", "please", "said", "she", "should", "so", "some",
    "than", "that", "the", "their", "them", "then", "there", "these", "they",
    "this", "those", "to", "told", "us", "very", "was", "we", "were", "what",
    "when", "where", "which", "who", "will", "with", "would", "you", "your",
})


class AdapterMetadata(BaseModel):
    """Static capability and provenance descriptor for a jurisdiction adapter."""

    model_config = ConfigDict(extra="forbid")

    jurisdiction_code: str
    country: str
    display_name: str
    languages: list[str]
    provenance: ProvenanceClass
    source_api: str
    verification_authority: str
    deadline_rules: list[str] = Field(default_factory=list)
    enabled: bool = True
    configured: bool = True


class AuthorityHit(BaseModel):
    """Provenance-tagged legal authority pointer returned by a jurisdiction adapter."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_api: str = Field(min_length=1, max_length=64)
    jurisdiction: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=300)
    citation: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=1, max_length=2048)
    snippet: str = Field(min_length=1, max_length=600)
    provenance: ProvenanceClass
    published_date: str | None = None
    eli_uri: str | None = None
    verified_official_corpus: bool = False

    @model_validator(mode="after")
    def _enforce_provenance_separation(self) -> AuthorityHit:
        if self.provenance != "open_alvary_official" and self.verified_official_corpus:
            raise ValueError(
                "Only 'open_alvary_official' provenance may set verified_official_corpus=True"
            )
        if not (self.url.startswith("https://") or self.url.startswith("http://")):
            raise ValueError("AuthorityHit url must be an http(s) URL")
        return self


class DeadlineHint(BaseModel):
    """Non-binding statutory deadline or limitation hint."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    jurisdiction: str
    rule_name: str
    deadline_days: int
    summary: str
    severity: Literal["high", "medium", "info"] = "high"
    statute_citation: str
    non_binding: bool = True


class MinimizedQuery(BaseModel):
    """Sanitized legal-issue query approved for outbound public-API or web grounding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str
    jurisdiction: str | None = None
    topic: str | None = None
    redactions: tuple[str, ...] = ()
    was_minimized: bool = False


@runtime_checkable
class JurisdictionAdapter(Protocol):
    """Uniform async interface for multi-jurisdiction legal retrieval adapters."""

    @property
    def metadata(self) -> AdapterMetadata:
        """Return static capability and provenance metadata."""
        ...

    async def search(
        self,
        query: str,
        *,
        limit: int = 4,
        topic: str | None = None,
    ) -> list[AuthorityHit]:
        """Search legal authorities asynchronously using a minimized query."""
        ...

    def detect_deadlines(self, text: str) -> list[DeadlineHint]:
        """Return non-binding statutory deadline/limitation hints for `text`."""
        ...


def _is_legal_title_sequence(phrase: str) -> bool:
    words = [w.strip("'’").lower() for w in phrase.split() if w.strip("'’")]
    if not words:
        return True
    return all(w in _LEGAL_VOCAB for w in words)


def _add_code(codes: list[str], code: str) -> None:
    if code not in codes:
        codes.append(code)


def _strip_private_terms(text: str, private_terms: Iterable[str], codes: list[str]) -> str:
    cleaned = text
    for raw_term in private_terms:
        term = _WS_RE.sub(" ", raw_term.strip())
        if len(term) < 3:
            continue
        pattern = re.compile(rf"(?i)(?<!\w){re.escape(term)}(?!\w)")
        if pattern.search(cleaned):
            cleaned = pattern.sub(" ", cleaned)
            _add_code(codes, "private_fact")
    return cleaned


def _truncate_narrative(text: str, codes: list[str]) -> str:
    words = text.split()
    if len(words) <= MAX_MINIMIZED_WORDS and len(text) <= MAX_MINIMIZED_CHARS:
        return text
    _add_code(codes, "narrative_truncated")
    # Prefer informative legal-issue tokens when condensing long narratives.
    selected: list[str] = []
    seen: set[str] = set()
    for word in words:
        key = word.strip(".,;:!?()[]\"'").lower()
        if not key or key in _STOPWORDS or key in seen:
            continue
        seen.add(key)
        selected.append(word.strip(",;:!?\"'"))
        if len(selected) >= MAX_MINIMIZED_WORDS:
            break
    if not selected:
        selected = words[:MAX_MINIMIZED_WORDS]
    condensed = " ".join(selected)
    if len(condensed) > MAX_MINIMIZED_CHARS:
        condensed = condensed[:MAX_MINIMIZED_CHARS].rsplit(" ", 1)[0].strip()
    return condensed


def minimize_legal_query(
    query: str,
    jurisdiction: str | None = None,
    topic: str | None = None,
    *,
    private_terms: Iterable[str] = (),
) -> MinimizedQuery:
    """Deterministically strip PII, party names, monetary specifics, and long
    narratives so only generic legal-issue terms leave the platform.

    Never returns or logs stripped raw PII; records only stable redaction codes.
    """
    original = _WS_RE.sub(" ", _CONTROL_RE.sub(" ", query or "")).strip()
    text = original
    redactions: list[str] = []

    if private_terms:
        text = _strip_private_terms(text, private_terms, redactions)

    for pattern, code in (
        (_EMAIL_RE, "email"),
        (_URL_RE, "url"),
        (_IBAN_RE, "iban"),
        (_SSN_RE, "phone_or_id"),
        (_CASE_NUMBER_RE, "case_or_account_id"),
        (_ADDRESS_RE, "address"),
        (_CURRENCY_RE, "currency_amount"),
        (_ENTITY_SUFFIX_RE, "party_entity"),
        (_HONORIFIC_NAME_RE, "party_name"),
        (_POSSESSIVE_NAME_RE, "party_name"),
        (_FIRST_PERSON_PREFIX_RE, "narrative_phrase"),
    ):
        if pattern.search(text):
            text = pattern.sub(" ", text)
            _add_code(redactions, code)

    def _replace_role_name(match: re.Match[str]) -> str:
        name = match.group("name")
        if _is_legal_title_sequence(name):
            return match.group(0)
        _add_code(redactions, "party_name")
        return match.group("role")

    text = _ROLE_NAME_RE.sub(_replace_role_name, text)

    def _replace_title_seq(match: re.Match[str]) -> str:
        phrase = match.group(0)
        if _is_legal_title_sequence(phrase):
            return phrase
        # Keep only tokens that belong to the generic legal vocabulary.
        kept = [w for w in phrase.split() if w.strip("'’").lower() in _LEGAL_VOCAB]
        _add_code(redactions, "party_name")
        return " ".join(kept) if kept else " "

    text = _TITLE_SEQ_RE.sub(_replace_title_seq, text)

    # Strip phone numbers / long numeric identifiers last (after addresses/currency).
    if _PHONE_OR_ID_RE.search(text):
        def _strip_long_digits(match: re.Match[str]) -> str:
            digits = sum(c.isdigit() for c in match.group(0))
            if digits >= 6:
                _add_code(redactions, "phone_or_id")
                return " "
            return match.group(0)

        text = _PHONE_OR_ID_RE.sub(_strip_long_digits, text)

    # Clean dangling punctuation left behind by redactions.
    text = re.sub(r"[,;:\-]+(?:\s+[,;:\-]+)*", " ", text)
    text = re.sub(r"\(\s*\)", " ", text)
    text = _WS_RE.sub(" ", text).strip(" .,;:-")
    text = _truncate_narrative(text, redactions)

    clean_topic = _WS_RE.sub(" ", (topic or "").strip())
    clean_jur = (jurisdiction or "").strip().upper() or None

    # Sanitize topic too in case a caller passed PII inside topic.
    if clean_topic:
        for pattern in (_EMAIL_RE, _URL_RE, _IBAN_RE, _SSN_RE, _CURRENCY_RE):
            clean_topic = pattern.sub(" ", clean_topic)
        clean_topic = _WS_RE.sub(" ", clean_topic).strip(" .,;:-")

    if not text and clean_topic:
        text = clean_topic[:MAX_MINIMIZED_CHARS]
        _add_code(redactions, "fallback_to_topic")
    elif clean_topic and clean_topic.lower() not in text.lower():
        candidate = f"{clean_topic} {text}".strip()
        if len(candidate) <= MAX_MINIMIZED_CHARS and len(candidate.split()) <= MAX_MINIMIZED_WORDS:
            text = candidate

    text = _WS_RE.sub(" ", text).strip(" .,;:-")
    if not text:
        raise ValueError("Query contains no searchable legal issue after minimization")

    # Defense-in-depth verification using Recourse's strict egress validator.
    try:
        _egress_check_text(text, field="q", max_chars=MAX_MINIMIZED_CHARS)
    except EgressRejected as exc:
        raise ValueError(f"Minimized query failed egress policy: {exc}") from None

    return MinimizedQuery(
        query=text,
        jurisdiction=clean_jur,
        topic=clean_topic or None,
        redactions=tuple(redactions),
        was_minimized=bool(redactions) or text != original,
    )
