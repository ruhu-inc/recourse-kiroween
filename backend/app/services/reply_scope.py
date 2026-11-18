"""Allowed scopes for professional-authored replies (R24, tasks 7.3 and 8.10).

A reply carries a scope label chosen by the professional; the server validates it
against fixed allowlists and stores it with the message.

* NON-substantive scopes (`service_information`, `scheduling`, `intake_question`)
  stay allowed without any client disclosure, exactly as before.
* SUBSTANTIVE scopes are allowed only when the recipient professional has a current
  `cleared` conflict screening for the matter AND the client has given a separate
  substantive disclosure consent (`screening.substantive_access`). Consent alone is
  not enough and screening alone is not enough. There is no flag that enables them.
* Any other label is refused the same way as an unscreened substantive one.

Limit: a scope is a label chosen by the sender. The server cannot prove that free
text matches its label; it guarantees only that no reply is recorded or delivered
without an allowlisted label, that a substantive label passes the screening and
consent gate at decision time, plus the existing content checks (no promise of
representation, guaranteed outcome or invented fee).
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

SERVICE_INFORMATION = "service_information"
SCHEDULING = "scheduling"
INTAKE_QUESTION = "intake_question"
ALLOWED_SCOPES = frozenset({SERVICE_INFORMATION, SCHEDULING, INTAKE_QUESTION})
LEGAL_ADVICE = "legal_advice"
LEGAL_OPINION = "legal_opinion"
DOCUMENT_REVIEW = "document_review"
SUBSTANTIVE_SCOPES = frozenset({LEGAL_ADVICE, LEGAL_OPINION, DOCUMENT_REVIEW})

SUBSTANTIVE_BLOCKED = (
    "Substantive professional responses need a current cleared conflict screening for this "
    "matter and a separate client disclosure consent (task 8.10). Neither alone is enough."
)


class ReplyScopeRequired(ValueError):
    """A reply was submitted without any scope."""


class ScreeningRequired(ValueError):
    """The scope is substantive or unknown and the screening and consent gate is not met."""

    def __init__(self) -> None:
        super().__init__(SUBSTANTIVE_BLOCKED)


def require(scope: str | None) -> str:
    """Non-substantive scopes only. Substantive scopes need `require_for`."""
    if scope is None or not scope.strip():
        raise ReplyScopeRequired("choose what this reply is for before sending")
    if scope not in ALLOWED_SCOPES:
        raise ScreeningRequired()
    return scope


def label(scope: str | None) -> str:
    """The scope must be a known label. Substantive ones still need `require_for`."""
    if scope is None or not scope.strip():
        raise ReplyScopeRequired("choose what this reply is for before sending")
    if scope not in ALLOWED_SCOPES and scope not in SUBSTANTIVE_SCOPES:
        raise ScreeningRequired()
    return scope


async def require_for(
    session: AsyncSession, scope: str | None, *, matter_id: str | None,
    recipient_agent_id: str, origin_id: str | None = None,
) -> str:
    """Validate a reply scope for this recipient and matter, applying the gate to
    substantive scopes against current state (database time, live rows)."""
    if scope is None or not scope.strip():
        raise ReplyScopeRequired("choose what this reply is for before sending")
    if scope in ALLOWED_SCOPES:
        return scope
    if scope not in SUBSTANTIVE_SCOPES:
        raise ScreeningRequired()
    from app.services import screening

    access = await screening.substantive_access(
        session,
        matter_id=matter_id,
        recipient_agent_id=recipient_agent_id,
        origin_id=origin_id,
        scope=scope,
    )
    if not access.allowed:
        raise ScreeningRequired()
    return scope
