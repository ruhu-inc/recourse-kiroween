"""Allowed scopes for professional-authored replies (R24, task 7.3 / 8.10).

Conflict screening and separate substantive client consent (task 8.10) are not
built, so a human-authored or human-approved reply may only carry a
NON-substantive scope. The professional picks the scope; the server validates it
against this fixed allowlist and stores it with the message. There is no flag
that enables substantive replies: that needs task 8.10, not configuration.

Limit: a scope is a label chosen by the sender. The server cannot prove that free
text matches its label; it guarantees only that no reply is recorded or delivered
without an allowlisted, non-substantive label, plus the existing content checks
(no promise of representation, guaranteed outcome or invented fee).
"""
from __future__ import annotations

SERVICE_INFORMATION = "service_information"
SCHEDULING = "scheduling"
INTAKE_QUESTION = "intake_question"
ALLOWED_SCOPES = frozenset({SERVICE_INFORMATION, SCHEDULING, INTAKE_QUESTION})

SUBSTANTIVE_BLOCKED = (
    "Substantive professional responses are unavailable until conflict screening and "
    "substantive client consent are built (task 8.10)."
)


class ReplyScopeRequired(ValueError):
    """A reply was submitted without any scope."""


class ScreeningRequired(ValueError):
    """The scope is substantive or unknown; it needs conflict screening and consent."""

    def __init__(self) -> None:
        super().__init__(SUBSTANTIVE_BLOCKED)


def require(scope: str | None) -> str:
    if scope is None or not scope.strip():
        raise ReplyScopeRequired("choose what this reply is for before sending")
    if scope not in ALLOWED_SCOPES:
        raise ScreeningRequired()
    return scope
