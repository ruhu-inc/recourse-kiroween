"""Guard for the ordinary preparation chat: it may never state a legal rule.

The personal agent explains and prepares; it has no sources. If its draft nevertheless
asserts what the law says, requires or allows, the persisted reply is replaced by an
honest statement that routes the user to the sourced research flow. The draft's model
receipt and hash are unchanged; only what the user is shown differs, and the turn
records `guarded: true`. Detection is deliberately broad: a false positive costs a
redirect, a false negative states unsourced law.
"""
from __future__ import annotations

import re

_PATTERNS = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"\b(?:section|sections|article|articles|clause of the)\s+\d+[a-z]?\b.{0,40}\b"
    r"(?:act|code|law|statute|regulations?)\b",
    r"\b(?:the )?(?:law|statute|act|code|regulations?|courts?|legislation)\s+"
    r"(?:says|states|provides|requires|prohibits|forbids|allows|permits|entitles|stipulates|"
    r"mandates|holds|protects)\b",
    r"\b(?:you|they|he|she|a landlord|an employer|a seller|a buyer|a tenant)\s+"
    r"(?:are|is|have|has)\s+(?:legally\s+)?(?:entitled|required|obliged|obligated|bound)\b",
    r"\b(?:is|are|would be|may be|will be|could be)\s+(?:\w+\s+){0,2}"
    r"(?:illegal|unlawful|void|voidable|unenforceable|enforceable|criminal)\b",
    r"\b(?:legally|by law|under the law|as a matter of law)\b.{0,40}"
    r"\b(?:required|entitled|obliged|binding|prohibited|allowed|permitted|valid|invalid)\b",
    r"\bunder\s+(?:the\s+)?[A-Z][\w'’-]*(?:\s+[A-Z][\w'’-]*)*\s+"
    r"(?:Act|Code|Law|Regulations?|Statute|Directive)\b",
    r"\byou (?:can|cannot|can't|may|must|must not|should not) (?:legally|lawfully)\b",
))

GUARDED_TEXT = (
    "I can't tell you what the law says or requires: I have no sourced legal evidence in "
    "this chat, and I won't answer from memory. I can run a sourced research check for "
    "this matter instead. It searches the legal corpus for the jurisdiction and date you "
    "confirm, cites what it finds, and says plainly when the corpus has nothing. "
    "Meanwhile I can help you list your facts, the documents that matter and the "
    "questions to put to a professional."
)


def asserts_legal_rule(text: str) -> bool:
    return any(p.search(text) for p in _PATTERNS)


def guard(text: str) -> tuple[str, bool]:
    """(text to show, whether it was replaced)."""
    if asserts_legal_rule(text):
        return GUARDED_TEXT, True
    return text, False
