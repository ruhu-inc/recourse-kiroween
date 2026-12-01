"""Whole documents, in whole clauses (research-quality Requirement 5).

Pure functions, no database and no model:

- `clause_units` groups a reading's anchors (its paragraphs and table cells) into
  clause units: a heading and every anchor up to the next heading at the same or
  a higher level. Headings are found by fixed rules on the text.
- `select_units` chooses what the drafting call sees. A document that fits the
  budget is sent whole. A larger one is sent unit by unit, most relevant first:
  units holding anchors the planner named, units a read window found relevant,
  units that share the most words with the issue, then the definitions unit when
  a chosen unit uses a defined term. Units go whole; one that doesn't fit is sent
  as its leading passages and recorded as partly sent, never cut silently.
- `is_absence_claim` recognises "the contract has no limitation clause", which may
  only be said after the whole document was read (Requirement 5.6).
"""
from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

#: Units made when a document has no detectable headings.
FALLBACK_WINDOW_ANCHORS = 8
#: Longest text sent as one piece; a longer anchor is sent as continuous parts.
ANCHOR_PART_CHARS = 6000
#: Units chosen by word overlap, per issue.
LEXICAL_UNITS_PER_ISSUE = 3

_NUMBERED = re.compile(r"^\s*(\d{1,3}(?:\.\d{1,3}){0,4})[.)]?\s+\S")
_KEYWORD = re.compile(
    r"^\s*(clause|section|article|schedule|annex|annexure|appendix|part)\s+[\w.]+",
    re.IGNORECASE)
_DEFINITIONS_HEADING = re.compile(r"\b(definitions?|interpretation)\b", re.IGNORECASE)
_QUOTED_TERM = re.compile(
    r"""^\s*(?:\(?[a-z0-9]{1,3}[.)]\s*)?["“‘']([A-Z][^"”’']{0,60})"""
    r"""["”’']""")
_INLINE_TERM = re.compile(r"""\((?:the\s+)?["“]([A-Z][^"”]{0,60})["”]\)""")
_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "a an and any are as at be by for from has have if in into is it its may must not "
    "of on or shall such that the their then there this to under was were which will "
    "with within without".split())


@dataclass(frozen=True)
class IndexedAnchor:
    anchor_id: str
    reading_id: str
    position: int
    page: int | None
    block_ref: str
    text: str


@dataclass
class Unit:
    ref: str
    reading_id: str
    position: int
    heading: str | None
    anchors: list[IndexedAnchor] = field(default_factory=list)
    is_definitions: bool = False

    @property
    def chars(self) -> int:
        return sum(len(a.text) for a in self.anchors)

    @property
    def pages(self) -> tuple[int | None, int | None]:
        pages = [a.page for a in self.anchors if a.page is not None]
        return (min(pages), max(pages)) if pages else (None, None)

    @property
    def text(self) -> str:
        return "\n".join(a.text for a in self.anchors)


# ------------------------------------------------------------------ headings


def heading_level(text: str) -> int | None:
    """1 for a top-level heading, 2+ for numbered sub-clauses, None for body text."""
    line = text.strip().split("\n", 1)[0].strip()
    if not line:
        return None
    if _KEYWORD.match(line):
        return 1
    m = _NUMBERED.match(line)
    if m:
        return m.group(1).count(".") + 1
    if len(line) < 80 and not line.endswith((".", ":", ";", ",")):
        letters = [c for c in line if c.isalpha()]
        if len(letters) >= 3 and all(c.isupper() for c in letters):
            return 1
        words = line.split()
        if 1 <= len(words) <= 8 and all(w[0].isupper() or not w[0].isalpha() for w in words):
            return 1
    return None


def _is_definitions(unit: Unit) -> bool:
    if unit.heading and _DEFINITIONS_HEADING.search(unit.heading.split("\n", 1)[0]):
        return True
    return sum(1 for a in unit.anchors if _QUOTED_TERM.match(a.text)) >= 3


def clause_units(anchors: list[IndexedAnchor], reading_index: int) -> list[Unit]:
    """Group one reading's anchors, in document order, into clause units."""
    levels = [heading_level(a.text) for a in anchors]
    found = [lv for lv in levels if lv is not None]
    units: list[Unit] = []

    def new(heading: str | None, at: int) -> Unit:
        unit = Unit(ref=f"r{reading_index}u{len(units) + 1}", reading_id=anchors[at].reading_id,
                    position=len(units), heading=heading)
        units.append(unit)
        return unit

    if not found:
        for start in range(0, len(anchors), FALLBACK_WINDOW_ANCHORS):
            unit = new(None, start)
            unit.anchors.extend(anchors[start:start + FALLBACK_WINDOW_ANCHORS])
    else:
        top = min(found)
        current: Unit | None = None
        for i, (anchor, level) in enumerate(zip(anchors, levels, strict=True)):
            if current is None or (level is not None and level <= top):
                heading = anchor.text.strip().split("\n", 1)[0][:200] if level else None
                current = new(heading, i)
            current.anchors.append(anchor)
    for unit in units:
        unit.is_definitions = _is_definitions(unit)
    return units


def defined_terms(units: Iterable[Unit]) -> set[str]:
    terms: set[str] = set()
    for unit in units:
        for a in unit.anchors:
            if unit.is_definitions and (m := _QUOTED_TERM.match(a.text)):
                terms.add(m.group(1).strip())
            terms.update(t.strip() for t in _INLINE_TERM.findall(a.text))
    return {t for t in terms if len(t) >= 3}


def uses_term(text: str, terms: Iterable[str]) -> bool:
    return any(re.search(rf"\b{re.escape(t)}\b", text) for t in terms)


# ------------------------------------------------------------------ relevance


def _tokens(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 2]


def lexical_scores(query: str, units: list[Unit]) -> dict[str, float]:
    """BM25 of the query against each unit's text. No network, no model."""
    docs = {u.ref: Counter(_tokens(u.text)) for u in units}
    terms = set(_tokens(query))
    if not terms or not docs:
        return {}
    n = len(docs)
    avg = sum(sum(c.values()) for c in docs.values()) / n or 1.0
    df = {t: sum(1 for c in docs.values() if t in c) for t in terms}
    scores: dict[str, float] = {}
    for ref, counts in docs.items():
        length = sum(counts.values()) or 1
        score = 0.0
        for t in terms:
            tf = counts.get(t, 0)
            if not tf:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / avg))
        if score > 0:
            scores[ref] = score
    return scores


# ------------------------------------------------------------------ selection


@dataclass(frozen=True)
class IssueNeed:
    key: str
    question: str
    anchor_ids: tuple[str, ...] = ()


@dataclass
class Selection:
    """What the drafting call receives, and what happened to every unit."""

    descriptors: list[dict[str, object]] = field(default_factory=list)
    sent: set[str] = field(default_factory=set)
    partly_sent: set[str] = field(default_factory=set)


def _pieces(anchor: IndexedAnchor) -> list[str]:
    text = anchor.text
    if len(text) <= ANCHOR_PART_CHARS:
        return [text]
    return [text[i:i + ANCHOR_PART_CHARS] for i in range(0, len(text), ANCHOR_PART_CHARS)]


def _descriptors(unit: Unit, anchors: list[IndexedAnchor],
                 issue_keys: list[str]) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for a in anchors:
        pieces = _pieces(a)
        for n, piece in enumerate(pieces, start=1):
            d: dict[str, object] = {"anchor_id": a.anchor_id, "locator": a.block_ref,
                                    "unit": unit.ref, "heading": unit.heading,
                                    "issue_ids": issue_keys, "text": piece}
            if len(pieces) > 1:
                d["part"] = f"{n}/{len(pieces)}"
            out.append(d)
    return out


def ranked_units(
    units: list[Unit], needs: list[IssueNeed], window_picks: Mapping[str, Iterable[str]],
) -> tuple[list[str], dict[str, list[str]]]:
    """Unit refs in priority order, and the issues each unit was chosen for."""
    by_anchor = {a.anchor_id: u.ref for u in units for a in u.anchors}
    why: dict[str, list[str]] = {}
    order: list[str] = []

    def take(ref: str, issue_key: str | None) -> None:
        if ref not in why:
            why[ref] = []
            order.append(ref)
        if issue_key and issue_key not in why[ref]:
            why[ref].append(issue_key)

    for need in needs:
        for anchor_id in need.anchor_ids:
            if anchor_id in by_anchor:
                take(by_anchor[anchor_id], need.key)
    for need in needs:
        for ref in window_picks.get(need.key, ()):
            take(ref, need.key)
    for need in needs:
        scores = lexical_scores(need.question, units)
        for ref, _ in sorted(scores.items(), key=lambda kv: -kv[1])[:LEXICAL_UNITS_PER_ISSUE]:
            take(ref, need.key)
    return order, why


def select_units(
    units: list[Unit], needs: list[IssueNeed], *, budget_chars: int,
    window_picks: Mapping[str, Iterable[str]] | None = None,
) -> Selection:
    """Choose the units for the drafting call, whole, within `budget_chars`."""
    sel = Selection()
    if not units:
        return sel
    by_ref = {u.ref: u for u in units}
    order, why = ranked_units(units, needs, window_picks or {})
    if sum(u.chars for u in units) <= budget_chars:
        chosen = [u.ref for u in units]
    else:
        chosen = list(order)
        terms = defined_terms(units)
        definitions = [u.ref for u in units if u.is_definitions]
        if terms and definitions and any(uses_term(by_ref[r].text, terms) for r in chosen):
            for ref in definitions:
                if ref not in chosen:
                    chosen.append(ref)
    left = budget_chars
    packed: dict[str, list[IndexedAnchor]] = {}
    for ref in chosen:
        unit = by_ref[ref]
        if left <= 0:
            break
        if unit.chars <= left:
            packed[ref] = list(unit.anchors)
            left -= unit.chars
            sel.sent.add(ref)
            continue
        fit: list[IndexedAnchor] = []
        for a in unit.anchors:
            if len(a.text) > left:
                break
            fit.append(a)
            left -= len(a.text)
        if fit:
            packed[ref] = fit
            sel.partly_sent.add(ref)
    for unit in units:  # document order, so the model reads clauses in sequence
        if unit.ref in packed:
            sel.descriptors.extend(_descriptors(unit, packed[unit.ref], why.get(unit.ref, [])))
    return sel


# ------------------------------------------------------------------ windows


def windows(units: list[Unit], window_chars: int) -> list[list[Unit]]:
    """Consecutive units packed into read windows of at most `window_chars`.
    A unit larger than a window gets a window of its own."""
    out: list[list[Unit]] = []
    current: list[Unit] = []
    size = 0
    for unit in units:
        if current and size + unit.chars > window_chars:
            out.append(current)
            current, size = [], 0
        current.append(unit)
        size += unit.chars
    if current:
        out.append(current)
    return out


# ------------------------------------------------------------------ absence


_ABSENCE = [
    re.compile(p, re.IGNORECASE) for p in (
        r"\b(does not|doesn't|do not|don't|did not|didn't)\s+"
        r"(contain|include|have|provide|mention|address|specify|set out|deal with)\b",
        r"\bthere (is|are|was|were) no\b",
        r"\b(contains|includes|has|provides|sets out|specifies) no\b",
        r"\b(lacks?|is silent (on|about|as to)|makes no (provision|mention|reference))\b",
        r"\bno\s+(?:\w+\s+){0,3}(clause|provision|term|section|cap|limit|limitation|"
        r"requirement|definition)s?\b",
        r"\b(absence of|omits|omitted)\b",
    )
]


def is_absence_claim(statement: str) -> bool:
    """A statement that the document lacks something (Requirement 5.6)."""
    return any(p.search(statement) for p in _ABSENCE)
