"""Egress policy for outbound legal research queries.

Open Alvary retrieval is GET, so anything in a query string can reach provider
logs. Queries must be minimised legal-issue text: no confidential identifiers,
no document bytes, no silently dropped filters, an explicit jurisdiction/date.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.legal.open_alvary.errors import EgressRejected

MAX_QUERY_CHARS = 500
MAX_JURISDICTIONS = 10

_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_URL = re.compile(r"(?i)\b(?:https?|ftp)://\S+|\bwww\.\S+|\b[a-z0-9-]+\.(?:com|net|org|io|ai|eu|co)\b/\S*")
_IBAN = re.compile(r"\b[A-Za-z]{2}\d{2}(?:[ ]?[A-Za-z0-9]{4}){2,7}(?:[ ]?[A-Za-z0-9]{1,4})?\b")
_DIGIT_RUN = re.compile(r"\+?\d[\d ().\-/]{6,}\d")


def _digit_count(value: str) -> int:
    return sum(c.isdigit() for c in value)


def check_text(value: str, *, field: str = "q", max_chars: int = MAX_QUERY_CHARS) -> str:
    """Return the value if it passes; otherwise raise EgressRejected.

    The error names the field and rule, never the offending text."""
    if not isinstance(value, str) or not value.strip():
        raise EgressRejected(f"{field} must be a non-empty string")
    if len(value) > max_chars:
        raise EgressRejected(f"{field} exceeds {max_chars} characters")
    if any(ord(c) < 32 and c not in "\t\n" for c in value):
        raise EgressRejected(f"{field} contains control characters")
    if _EMAIL.search(value):
        raise EgressRejected(f"{field} contains an email address")
    if _URL.search(value):
        raise EgressRejected(f"{field} contains a URL")
    for m in _IBAN.finditer(value):
        if _digit_count(m.group(0)) >= 4 and len(re.sub(r"\s", "", m.group(0))) >= 15:
            raise EgressRejected(f"{field} contains an IBAN-like identifier")
    for m in _DIGIT_RUN.finditer(value):
        if _digit_count(m.group(0)) >= 8:
            raise EgressRejected(f"{field} contains a phone or long numeric identifier")
    if re.search(r"\d{6,}", value):
        raise EgressRejected(f"{field} contains a long numeric identifier")
    return value


def check_identifier(value: str, *, field: str) -> str:
    """Opaque ids / citation strings: not free text, but still no URL/email."""
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise EgressRejected(f"{field} must be a non-empty string up to 512 characters")
    if _EMAIL.search(value) or "://" in value:
        raise EgressRejected(f"{field} must not contain an email or URL")
    return value


class ResearchQuery(BaseModel):
    """A bounded, minimised research request. There is no field for document
    bytes, and a transport that cannot express a field must reject it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    q: str
    jurisdictions: tuple[str, ...] = ()
    scope: Literal["applicable"] | None = None
    as_of: date | None = None
    as_of_omitted: bool = False
    language: str | None = None
    types: tuple[str, ...] = ()
    statuses: tuple[str, ...] = ()
    year_from: int | None = Field(default=None, ge=1000, le=3000)
    year_to: int | None = Field(default=None, ge=1000, le=3000)
    source_id: str | None = None
    version_id: str | None = None
    # /retrieve only (rejected for /search/text rather than dropped).
    max_units: int | None = Field(default=None, ge=1, le=25)
    max_evidence_bytes: int | None = Field(default=None, ge=4096, le=262144)
    include: tuple[Literal["context", "expansion", "ranking"], ...] = ()

    @model_validator(mode="after")
    def _policy(self) -> ResearchQuery:
        try:
            check_text(self.q)
        except EgressRejected as exc:
            raise ValueError(str(exc)) from None
        if len(self.jurisdictions) > MAX_JURISDICTIONS:
            raise ValueError(f"at most {MAX_JURISDICTIONS} jurisdictions")
        if any(not j.strip() for j in self.jurisdictions):
            raise ValueError("jurisdiction ids must be non-empty")
        if self.scope == "applicable" and len(self.jurisdictions) != 1:
            raise ValueError("scope=applicable requires exactly one jurisdiction")
        if (self.as_of is None) == (not self.as_of_omitted):
            raise ValueError(
                "as_of must be an explicit date, or as_of_omitted=True must record the limitation"
            )
        if (self.year_from and self.year_to) and self.year_from > self.year_to:
            raise ValueError("year_from must not exceed year_to")
        for name in ("language", "source_id", "version_id"):
            v = getattr(self, name)
            if v is not None:
                try:
                    check_identifier(v, field=name)
                except EgressRejected as exc:
                    raise ValueError(str(exc)) from None
        return self

    @property
    def limitations(self) -> tuple[str, ...]:
        """Recorded research limitations to persist beside the results."""
        return ("as_of_omitted",) if self.as_of is None else ()
