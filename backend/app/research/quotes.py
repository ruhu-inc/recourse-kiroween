"""Locate a model's quote in one passage, tolerantly (research-quality Requirement 4).

Models change typography when they quote: curly apostrophes become straight,
line breaks become spaces, an em dash becomes a hyphen, and a long quote is
shortened with an ellipsis. An exact byte search then fails and a correct
finding is lost.

`locate` searches a normalised copy of the passage, maps the match back to the
passage's own bytes and returns that exact text. The caller stores that text as
the quote, so the validators (`app.legal.assessment.validators._quote_matches`)
still compare bytes exactly and never see the model's wording. When nothing is
found, `locate` returns None; there is no fallback range.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

#: Each part of a quote shortened with an ellipsis must be at least this many
#: normalised characters, unless it is the whole passage. Without it, "the …
#: days" could stretch one quote over most of a passage. A quote without an
#: ellipsis has no minimum, as with exact matching today.
MIN_PART_CHARS = 20

_FOLD = {
    **dict.fromkeys("‘’‚‛′ʼ", "'"),
    **dict.fromkeys("“”„‟″«»", '"'),
    **dict.fromkeys("‐‑‒–—―−", "-"),
}
# Characters that carry no visible text and are dropped before comparing.
_DROP = frozenset("​‌‍⁠﻿­")
_ELLIPSIS = re.compile(r"\s*(?:…|\.\.\.)\s*")


@dataclass(frozen=True)
class Span:
    """Where a quote sits in its passage, in UTF-8 bytes, and the exact text there."""

    byte_start: int
    byte_end: int
    text: str


def _fold_char(ch: str) -> str:
    if ch in _DROP:
        return ""
    if ch.isspace():
        return " "
    return _FOLD.get(ch, ch)


def _clusters(text: str) -> list[tuple[int, int]]:
    """Split into a base character plus its combining marks, as character ranges."""
    out: list[tuple[int, int]] = []
    for i, ch in enumerate(text):
        if out and unicodedata.combining(ch):
            out[-1] = (out[-1][0], i + 1)
        else:
            out.append((i, i + 1))
    return out


def _normalise(text: str) -> tuple[str, list[tuple[int, int]]]:
    """The normalised text, and for each of its characters the original character range."""
    chars: list[str] = []
    origin: list[tuple[int, int]] = []
    for start, end in _clusters(text):
        for ch in unicodedata.normalize("NFC", text[start:end]):
            folded = _fold_char(ch)
            if not folded:
                continue
            if folded == " " and (not chars or chars[-1] == " "):
                continue  # collapse whitespace runs, and drop leading whitespace
            chars.append(folded)
            origin.append((start, end))
    if chars and chars[-1] == " ":
        chars.pop()
        origin.pop()
    return "".join(chars), origin


def _normalise_quote(quote: str) -> str:
    return _normalise(quote)[0]


def _find_parts(norm: str, parts: list[str]) -> tuple[int, int] | None:
    """Find every part in order; return the normalised range from the first to the last."""
    pos = 0
    first: int | None = None
    end = 0
    for part in parts:
        idx = norm.find(part, pos)
        if idx < 0:
            return None
        if first is None:
            first = idx
        end = idx + len(part)
        pos = end
    return None if first is None else (first, end)


def _long_enough(part: str, norm_passage: str) -> bool:
    return len(part) >= MIN_PART_CHARS or part == norm_passage


def locate(passage: str | None, quote: str) -> Span | None:
    """The passage's exact text matching `quote`, or None when it isn't there."""
    if not passage or not quote:
        return None
    norm_passage, origin = _normalise(passage)
    norm_quote = _normalise_quote(quote)
    if not norm_passage or not norm_quote:
        return None

    found: tuple[int, int] | None = None
    idx = norm_passage.find(norm_quote)
    if idx >= 0:
        found = (idx, idx + len(norm_quote))
    if found is None and _ELLIPSIS.search(norm_quote):
        parts = [p for p in _ELLIPSIS.split(norm_quote) if p]
        if parts and all(_long_enough(p, norm_passage) for p in parts):
            found = _find_parts(norm_passage, parts)
    if found is None:
        return None

    first, last = found
    char_start = origin[first][0]
    char_end = origin[last - 1][1]
    byte_start = len(passage[:char_start].encode("utf-8"))
    text = passage[char_start:char_end]
    return Span(byte_start, byte_start + len(text.encode("utf-8")), text)
