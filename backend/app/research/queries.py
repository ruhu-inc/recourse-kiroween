"""Issue planning schemas and query minimisation (docs/10 s2 "Request policy").

The model PROPOSES issues and search phrasings. This module is application code
that decides what may leave the system: every phrasing is minimised and validated
through `egress.ResearchQuery`; anything naming a person, an identifier, a private
fact value or copying the user's narrative is dropped and only its reason code is
kept. The model never sends a request itself.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from pydantic import BaseModel, Field, ValidationError

from app.legal.open_alvary.egress import ResearchQuery

MAX_PHRASING_CHARS = 200
MAX_PHRASING_WORDS = 25
NARRATIVE_NGRAM = 5
# Fact keys whose values are generic legal-issue vocabulary, not private detail.
# Every other confirmed fact value is private and must not appear in a query.
GENERIC_FACT_KEYS = frozenset({"jurisdiction", "contract_type", "topic"})

_CURRENCY = re.compile(
    r"(?i)(?:[$€£¥]\s?\d|\d[\d,.\s]*\s?(?:usd|eur|gbp|ngn|sek|dollars?|euros?|naira|kr)\b)")
_TOKEN = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)


class ProposedIssue(BaseModel):
    """One researchable legal issue, as proposed by the model."""

    key: str | None = Field(default=None, max_length=32)
    question: str = Field(min_length=1, max_length=600)
    phrasings: list[str] = Field(default_factory=list, max_length=6)
    fact_keys: list[str] = Field(default_factory=list, max_length=20)
    document_anchor_ids: list[str] = Field(default_factory=list, max_length=20)
    source_classes: list[str] = Field(default_factory=list, max_length=8)
    # A confirmed fact or document anchor that makes the issue not arise at all
    # (research-quality R1.6). Checked in code; never a statement about the law.
    not_applicable_fact_keys: list[str] = Field(default_factory=list, max_length=5)
    not_applicable_anchor_ids: list[str] = Field(default_factory=list, max_length=5)


class ProposedRequestedItem(BaseModel):
    """One part of what the person explicitly asked for (research-quality R1.1)."""

    text: str = Field(min_length=1, max_length=300)
    issue_keys: list[str] = Field(default_factory=list, max_length=12)
    is_instruction: bool = False
    # Generic search wording for the item, used only when it maps to no issue and
    # needs one of its own (R1.2). The person's words can't be searched.
    phrasing: str = Field(default="", max_length=200)


class ProposedPlan(BaseModel):
    issues: list[ProposedIssue] = Field(default_factory=list, max_length=20)
    # Accepted beyond 12 and trimmed in code (R1.1), so a long list isn't a failed plan.
    requested_items: list[ProposedRequestedItem] = Field(default_factory=list, max_length=40)
    unasked_issue_keys: list[str] = Field(default_factory=list, max_length=6)


@dataclass(frozen=True)
class Accepted:
    q: str


@dataclass(frozen=True)
class Rejected:
    code: str


def _words(text: str) -> list[str]:
    return [m.group(0).casefold() for m in _TOKEN.finditer(text)]


def _ngrams(words: list[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(words[i:i + n]) for i in range(max(len(words) - n + 1, 0))}


def private_values(facts: Mapping[str, str]) -> list[str]:
    """Normalised values of confirmed facts that must never appear in a query."""
    out: list[str] = []
    for key, value in facts.items():
        if key in GENERIC_FACT_KEYS:
            continue
        norm = " ".join(_words(value))
        if len(norm) >= 3:
            out.append(norm)
    return out


def minimise(
    phrasing: str, *, narrative: str, facts: Mapping[str, str],
    jurisdiction: str, as_of: date | None, as_of_omitted: bool,
    max_units: int | None = None, max_evidence_bytes: int | None = None,
    include: tuple[str, ...] = (),
) -> tuple[Accepted, ResearchQuery] | Rejected:
    """Return the validated query for `phrasing`, or the reason it was refused.

    Reasons are stable codes; the offending text is never returned or logged."""
    text = " ".join(phrasing.split())
    if not text:
        return Rejected("empty")
    if len(text) > MAX_PHRASING_CHARS or len(text.split()) > MAX_PHRASING_WORDS:
        return Rejected("narrative_length")
    if _CURRENCY.search(text):
        return Rejected("amount")
    tokens = [m.group(0) for m in _TOKEN.finditer(text)]
    # A capitalised word after the first looks like a name; acronyms are allowed.
    for tok in tokens[1:]:
        if tok[0].isupper() and not tok.isupper() and len(tok) > 1:
            return Rejected("possible_name")
    norm = " ".join(w.casefold() for w in tokens)
    padded = f" {norm} "
    for value in private_values(facts):
        if f" {value} " in padded:
            return Rejected("private_fact_value")
    if _ngrams(_words(text), NARRATIVE_NGRAM) & _ngrams(_words(narrative), NARRATIVE_NGRAM):
        return Rejected("narrative_copy")
    try:
        query = ResearchQuery(
            q=text, jurisdictions=(jurisdiction,), scope="applicable",
            as_of=as_of, as_of_omitted=as_of_omitted and as_of is None,
            max_units=max_units, max_evidence_bytes=max_evidence_bytes,
            include=include,
        )
    except (ValidationError, ValueError):
        return Rejected("egress_policy")
    return Accepted(text), query


def partition(
    phrasings: Iterable[str], **kwargs: object,
) -> tuple[list[str], list[str]]:
    """(accepted phrasings in order, de-duplicated reject codes)."""
    accepted: list[str] = []
    codes: list[str] = []
    for p in phrasings:
        result = minimise(p, **kwargs)  # type: ignore[arg-type]
        if isinstance(result, Rejected):
            codes.append(result.code)
        elif result[0].q not in accepted:
            accepted.append(result[0].q)
    return accepted, codes
