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
    "Here is what we can do now to get you ready:\n\n"
    "- **Write down what happened, in order**, with dates as close as you can remember.\n"
    "- **Keep every document and message**: the agreement, receipts, letters, emails and "
    "texts. Add them here so I can read them with you.\n"
    "- **Note what you want to happen**, for example money back, a repair, or more time.\n"
    "- **List your questions** for a lawyer, so a first conversation is quick and useful.\n\n"
    "The rules that apply depend on where this is happening and when, so I won't guess "
    "them. A research check looks them up for this matter and shows where each point "
    "comes from. You can start one with the button below this reply."
)


def asserts_legal_rule(text: str) -> bool:
    return any(p.search(text) for p in _PATTERNS)


def guard(text: str) -> tuple[str, bool]:
    """(text to show, whether it was replaced)."""
    if asserts_legal_rule(text):
        return GUARDED_TEXT, True
    return text, False
