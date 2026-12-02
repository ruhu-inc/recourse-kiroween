"""Deterministic, signal-only check for unverified specifics
(.kiro/drafts/research-quality Requirement 7).

Flags any date, time, amount with currency, percentage, or duration ("N days",
"N months", "N years", "N hours", "N weeks") in a finding's statement or the
summary that appears in no cited passage, confirmed fact, or selected document
anchor (after normalising digits and common English number words).

No model call is ever made. Results are stored as reviewer metadata only and
NEVER remove a finding, trigger a repair round, or change the release outcome.
"""
from __future__ import annotations

import re
import unicodedata

from app.legal.assessment.models import Assessment
from app.models.inquiry import Fact
from app.models.research import EvidenceSnapshot
from app.research.inputs import DocumentContext

_MONTHS = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)

_SPECIFIC_PATTERNS: tuple[re.Pattern[str], ...] = (
    # ISO date: 2026-12-01
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    # Slash/dash numeric date: 01/12/2026 or 1/12/26
    re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b"),
    # Named month dates: 15 January 2026, January 15, 2026, 1st March 2025
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTHS}\s+\d{{4}}\b", re.IGNORECASE),
    re.compile(rf"\b{_MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b", re.IGNORECASE),
    # Times: 16:00, 9:30 am, 4 pm, 12:00 UTC
    re.compile(r"\b(?:[01]?\d|2[0-3]):[0-5]\d(?:\s?(?:am|pm|utc|gmt))?\b", re.IGNORECASE),
    re.compile(r"\b(?:1[0-2]|0?[1-9])\s?(?:am|pm)\b", re.IGNORECASE),
    # Amounts with currency symbol or ISO code / currency name
    re.compile(r"(?:[$€£¥₦])\s?\d[\d,]*(?:\.\d+)?"),
    re.compile(
        r"\b(?:usd|eur|gbp|ngn|kes|zar|ghs|sek|cad|aud)\s?\d[\d,]*(?:\.\d+)?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b\d[\d,]*(?:\.\d+)?\s?(?:usd|eur|gbp|ngn|kes|zar|ghs|sek|"
        r"dollars?|euros?|pounds?|naira|shillings?|rand|cedis?|kr)\b",
        re.IGNORECASE,
    ),
    # Percentages: 15%, 2.5 %, 10 percent, 10 per cent
    # ("%" is not a word character, so no \b after it: "5%." must still match.)
    re.compile(r"\b\d+(?:\.\d+)?\s?(?:%|(?:per\s?cent|percent)\b)", re.IGNORECASE),
    # Durations: N days/months/years/weeks/hours (with optional business/working/calendar)
    re.compile(
        r"\b\d+\s+(?:(?:business|working|calendar)\s+)?(?:days?|weeks?|months?|years?|hours?)\b",
        re.IGNORECASE,
    ),
)

_NUMBER_WORDS: dict[str, str] = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14",
    "fifteen": "15", "sixteen": "16", "seventeen": "17", "eighteen": "18",
    "nineteen": "19", "twenty": "20", "thirty": "30", "forty": "40",
    "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90",
}
_WORD_RE = re.compile(
    r"\b(" + "|".join(_NUMBER_WORDS.keys()) + r")\b",
    re.IGNORECASE,
)


def _normalise_for_match(text: str) -> str:
    """Normalise Unicode, case, commas inside numbers, whitespace and number words."""
    t = unicodedata.normalize("NFKC", text).casefold()
    # Replace standalone English number words so "thirty days" matches "30 days".
    t = _WORD_RE.sub(lambda m: _NUMBER_WORDS[m.group(1).casefold()], t)
    # Remove commas between digits (e.g., 5,000 -> 5000).
    t = re.sub(r"(?<=\d),(?=\d)", "", t)
    # Normalise "per cent" / "percent" -> "%"
    t = re.sub(r"\s*(?:per\s?cent|percent)\b", "%", t)
    t = re.sub(r"\s+%", "%", t)
    return " ".join(t.split())


def extract_specifics(text: str) -> list[str]:
    """Extract dates, times, currency amounts, percentages and durations from `text`."""
    if not text:
        return []
    found: list[str] = []
    seen_norm: set[str] = set()
    for pat in _SPECIFIC_PATTERNS:
        for m in pat.finditer(text):
            raw = " ".join(m.group(0).split())
            norm = _normalise_for_match(raw)
            if norm and norm not in seen_norm:
                seen_norm.add(norm)
                found.append(raw)
    return found


def find_unverified(text: str, grounding_texts: list[str]) -> list[str]:
    """Return specifics in `text` that do not appear in any `grounding_texts`."""
    specifics = extract_specifics(text)
    if not specifics:
        return []
    corpus = _normalise_for_match("\n".join(grounding_texts))
    out: list[str] = []
    for item in specifics:
        norm = _normalise_for_match(item)
        # Whole numbers only: "3 days" is not grounded by "13 days", nor "$500" by
        # "$5000", nor "5%" by "2.5%".
        if not re.search(rf"(?<![\w.,]){re.escape(norm)}(?![\w])", corpus):
            out.append(item)
    return out


def check_assessment(
    assessment: Assessment,
    *,
    snapshots: list[EvidenceSnapshot],
    facts: list[Fact],
    doc_ctx: DocumentContext,
) -> dict[str, list[str]]:
    """Return `{finding_id: [unverified specifics]}` (plus `"summary"` if applicable).

    Pure signal for reviewers only; empty dict when all specifics are grounded.
    """
    snap_by_anchor = {s.anchor_id: s.text for s in snapshots if s.text}
    doc_by_anchor = {d.anchor_id: d.text for d in doc_ctx.facts if d.text}
    shared_grounding: list[str] = [
        *(f.value for f in facts if f.value),
        *(d.text for d in doc_ctx.facts if d.text),
    ]
    all_cited_passages: list[str] = []
    signals: dict[str, list[str]] = {}

    for finding in assessment.findings:
        finding_grounding = list(shared_grounding)
        for lc in finding.legal_refs:
            txt = snap_by_anchor.get(lc.anchor_id) or lc.quote
            if txt:
                finding_grounding.append(txt)
                all_cited_passages.append(txt)
        for dc in finding.document_refs:
            txt = doc_by_anchor.get(dc.anchor_id) or dc.quote
            if txt:
                finding_grounding.append(txt)
                all_cited_passages.append(txt)
        unverified = find_unverified(finding.statement, finding_grounding)
        if unverified:
            signals[finding.id] = unverified

    if assessment.summary.status == "supported" and assessment.summary.text:
        sum_unverified = find_unverified(
            assessment.summary.text, shared_grounding + all_cited_passages,
        )
        if sum_unverified:
            signals["summary"] = sum_unverified

    return signals
