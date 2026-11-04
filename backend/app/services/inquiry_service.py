"""Inquiry and fact lifecycle (R02, R11).

Facts are append-only with supersession. A correction never mutates the prior
row: it inserts a new version, marks the old one superseded, and increments the
inquiry revision. Current retrieval returns only non-superseded facts. Candidate
facts (extracted/inferred, unconfirmed) are excluded from the confirmed view.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inquiry import Fact, Inquiry

CONFIRMED = "confirmed"
CANDIDATE = "candidate"
SUPERSEDED = "superseded"

USER_ASSERTION = "user_assertion"
EXTRACTED = "extracted"
INFERRED = "inferred"
PEER_CLAIM = "peer_claim"


class OwnershipError(RuntimeError):
    """An actor attempted to access an inquiry it does not own (R02.4)."""


class StaleRevisionError(RuntimeError):
    """An If-Match revision did not match the current inquiry revision."""


@dataclass(frozen=True)
class FactInput:
    key: str
    value: str
    origin: str
    # Extracted/inferred facts default to candidate; user assertions are confirmed.
    confirmed: bool = False


def _initial_state(origin: str, confirmed: bool) -> str:
    if origin == USER_ASSERTION or confirmed:
        return CONFIRMED
    return CANDIDATE


async def create_inquiry(session: AsyncSession, *, owner_user_id: str, **kwargs) -> Inquiry:
    inquiry = Inquiry(owner_user_id=owner_user_id, **kwargs)
    session.add(inquiry)
    await session.commit()
    return inquiry


async def _load_owned(session: AsyncSession, inquiry_id: str, owner_user_id: str) -> Inquiry:
    inquiry = await session.get(Inquiry, inquiry_id)
    if inquiry is None or inquiry.owner_user_id != owner_user_id:
        # Do not distinguish "not found" from "not yours" — avoid enumeration.
        raise OwnershipError("inquiry not accessible")
    return inquiry


async def add_fact(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str, fact: FactInput
) -> Fact:
    await _load_owned(session, inquiry_id, owner_user_id)
    row = Fact(
        inquiry_id=inquiry_id,
        key=fact.key,
        value=fact.value,
        origin=fact.origin,
        confirmation_state=_initial_state(fact.origin, fact.confirmed),
        version=1,
    )
    session.add(row)
    await session.commit()
    return row


async def confirm_fact(
    session: AsyncSession, *, fact_id: str, owner_user_id: str
) -> Fact:
    fact = await session.get(Fact, fact_id)
    if fact is None:
        raise OwnershipError("fact not accessible")
    await _load_owned(session, fact.inquiry_id, owner_user_id)
    fact.confirmation_state = CONFIRMED
    await session.commit()
    return fact


async def correct_fact(
    session: AsyncSession, *, fact_id: str, owner_user_id: str, new_value: str
) -> Fact:
    """Supersede a fact with a corrected version (R11.3).

    Returns the new fact. The old row is marked superseded and retained for audit.
    The caller is responsible for invalidating dependent artifacts (drafts,
    summaries, pending approvals) that referenced the old revision.
    """
    old = await session.get(Fact, fact_id)
    if old is None:
        raise OwnershipError("fact not accessible")
    inquiry = await _load_owned(session, old.inquiry_id, owner_user_id)
    if old.confirmation_state == SUPERSEDED:
        raise StaleRevisionError("cannot correct an already-superseded fact")

    new = Fact(
        inquiry_id=old.inquiry_id,
        key=old.key,
        value=new_value,
        origin=USER_ASSERTION,  # a correction is a user assertion
        confirmation_state=CONFIRMED,
        supersedes_id=old.id,
        version=old.version + 1,
    )
    old.confirmation_state = SUPERSEDED
    inquiry.revision += 1
    session.add(new)
    await session.commit()
    return new


async def current_facts(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str, confirmed_only: bool = False
) -> list[Fact]:
    """Return non-superseded facts. confirmed_only excludes candidate facts."""
    await _load_owned(session, inquiry_id, owner_user_id)
    stmt = select(Fact).where(
        Fact.inquiry_id == inquiry_id,
        Fact.confirmation_state != SUPERSEDED,
    )
    if confirmed_only:
        stmt = stmt.where(Fact.confirmation_state == CONFIRMED)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def update_inquiry(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str,
    jurisdiction: str | None = None, topic: str | None = None,
    desired_outcome: str | None = None, expected_revision: int | None = None,
) -> Inquiry:
    """Update first-class inquiry fields (jurisdiction/topic/outcome).

    Jurisdiction is a matter-level field the contact flow depends on: the server
    takes the request jurisdiction from here, never from the client at send time.
    If expected_revision is given it must match (optimistic concurrency).
    """
    inquiry = await _load_owned(session, inquiry_id, owner_user_id)
    if expected_revision is not None and inquiry.revision != expected_revision:
        raise StaleRevisionError("inquiry revision does not match If-Match")
    if jurisdiction is not None:
        inquiry.jurisdiction = jurisdiction.strip() or None
    if topic is not None:
        inquiry.topic = topic
    if desired_outcome is not None:
        inquiry.desired_outcome = desired_outcome
    inquiry.revision += 1
    await session.commit()
    return inquiry
