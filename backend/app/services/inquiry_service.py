"""Inquiry, timeline and fact lifecycle (R02, R11).

Facts are append-only with supersession. A correction never mutates the prior
row: it inserts a new version, marks the old one superseded, and increments the
inquiry revision. Current retrieval returns only non-superseded facts. Candidate
facts (extracted/inferred, unconfirmed) are excluded from the confirmed view and
are never shareable until the user confirms them.

A correction is a single transaction that also invalidates EVERYTHING that
depended on the old value (open previews, granted-but-unused mandates, pending
review drafts that disclosed it, and the derived summary). If any invalidation
step fails, the whole correction rolls back — a failed update leaves no partial
state (trust-and-implementation: a failed update must roll back every mutation).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.base import ChatMessage
from app.models.conversation import ConversationTurn, MatterSummary
from app.models.inquiry import Fact, Inquiry
from app.models.network import (
    AgentMandate,
    AgentMessage,
    HumanReview,
    MandatePreview,
    NetworkThread,
)

CONFIRMED = "confirmed"
CANDIDATE = "candidate"
SUPERSEDED = "superseded"
DISPUTED = "disputed"
USER_ASSERTION = "user_assertion"
EXTRACTED = "extracted"
INFERRED = "inferred"
PEER_CLAIM = "peer_claim"


class OwnershipError(RuntimeError):
    """An actor attempted to access an inquiry it does not own (R02.4)."""


class StaleRevisionError(RuntimeError):
    """An If-Match revision did not match the current inquiry/fact revision."""


class MissingIfMatchError(RuntimeError):
    """A correction was attempted without the required If-Match header (428)."""


class InvalidationError(RuntimeError):
    """A dependent invalidation step failed; the whole correction is rolled back."""


@dataclass(frozen=True)
class FactInput:
    key: str
    value: str
    origin: str
    # Extracted/inferred facts default to candidate; user assertions are confirmed.
    confirmed: bool = False
    source_turn_id: str | None = None
    source_quote: str | None = None
    controlled_key: bool = True


def _initial_state(origin: str, confirmed: bool) -> str:
    if origin == USER_ASSERTION or confirmed:
        return CONFIRMED
    return CANDIDATE


async def create_inquiry(
    session: AsyncSession, *, owner_user_id: str, jurisdiction: str | None = None,
    topic: str | None = None, conversation_language: str = "en",
    desired_outcome: str | None = None,
) -> Inquiry:
    inquiry = Inquiry(
        owner_user_id=owner_user_id, jurisdiction=jurisdiction, topic=topic,
        conversation_language=conversation_language, desired_outcome=desired_outcome,
    )
    session.add(inquiry)
    await session.commit()
    return inquiry


async def list_inquiries(session: AsyncSession, *, owner_user_id: str) -> list[Inquiry]:
    """All active matters owned by the caller, newest first (discovery/resume)."""
    rows = (
        await session.execute(
            select(Inquiry)
            .where(
                Inquiry.owner_user_id == owner_user_id,
                Inquiry.deletion_generation == 0,
            )
            .order_by(Inquiry.created_at.desc())
        )
    ).scalars().all()
    return list(rows)


PREVIEW_MAX_CHARS = 60


def message_preview(text: str, limit: int = PREVIEW_MAX_CHARS) -> str | None:
    """The start of a message on one line, cut at a word near `limit` characters."""
    flat = " ".join(text.split())
    if not flat:
        return None
    if len(flat) <= limit:
        return flat
    head = flat[:limit]
    cut = head.rsplit(" ", 1)[0] if " " in head else head
    return cut.rstrip(" ,;:.-") + "\u2026"


async def first_message_previews(
    session: AsyncSession, *, inquiry_ids: list[str], owner_user_id: str,
) -> dict[str, str]:
    """Preview of the owner's first message in each matter, for telling chats apart.

    A message forgotten or excluded from context is skipped, so a preview never
    shows text the owner asked to remove."""
    if not inquiry_ids:
        return {}
    rows = (await session.execute(
        select(ConversationTurn.inquiry_id, ConversationTurn.text)
        .where(
            ConversationTurn.inquiry_id.in_(inquiry_ids),
            ConversationTurn.owner_user_id == owner_user_id,
            ConversationTurn.role == "user",
            ConversationTurn.excluded_from_context.is_(False),
        )
        .order_by(ConversationTurn.inquiry_id, ConversationTurn.seq)
        .distinct(ConversationTurn.inquiry_id)
    )).all()
    previews = {}
    for inquiry_id, text in rows:
        preview = message_preview(text or "")
        if preview:
            previews[inquiry_id] = preview
    return previews


async def _load_owned(
    session: AsyncSession,
    inquiry_id: str,
    owner_user_id: str,
    *,
    lock: bool = False,
    include_deleted: bool = False,
) -> Inquiry:
    stmt = select(Inquiry).where(Inquiry.id == inquiry_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    inquiry = (await session.execute(stmt)).scalar_one_or_none()
    if inquiry is None or inquiry.owner_user_id != owner_user_id:
        # Do not distinguish "not found" from "not yours" — avoid enumeration.
        raise OwnershipError("inquiry not accessible")
    if not include_deleted and inquiry.deletion_generation > 0:
        raise OwnershipError("inquiry not accessible")
    return inquiry


# --- Timeline ---------------------------------------------------------------
async def _next_seq(session: AsyncSession, inquiry_id: str) -> int:
    current = (
        await session.execute(
            select(func.coalesce(func.max(ConversationTurn.seq), 0)).where(
                ConversationTurn.inquiry_id == inquiry_id
            )
        )
    ).scalar_one()
    return int(current) + 1


async def add_turn(
    session: AsyncSession,
    *,
    inquiry_id: str,
    owner_user_id: str,
    role: str,
    text: str = "",
    kind: str = "",
    data: dict[str, Any] | None = None,
    commit: bool = True,
) -> ConversationTurn:
    """Append a turn to the matter timeline (owner derived server-side)."""
    await _load_owned(session, inquiry_id, owner_user_id, lock=True)
    turn = ConversationTurn(
        inquiry_id=inquiry_id, owner_user_id=owner_user_id, role=role,
        text=text, kind=kind, data=json.dumps(data or {}),
        seq=await _next_seq(session, inquiry_id),
    )
    session.add(turn)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return turn


async def timeline(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str
) -> list[ConversationTurn]:
    """The persisted timeline for a matter, oldest first. Owner-scoped."""
    await _load_owned(session, inquiry_id, owner_user_id)
    rows = (
        await session.execute(
            select(ConversationTurn)
            .where(
                ConversationTurn.inquiry_id == inquiry_id,
                ConversationTurn.excluded_from_context.is_(False),
            )
            .order_by(ConversationTurn.created_at, ConversationTurn.seq)
        )
    ).scalars().all()
    return list(rows)


async def conversation_context(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str,
    before_seq: int | None = None,
) -> list[ChatMessage]:
    """Recent dialogue, bounded to 20 turns / 12,000 characters on this matter.

    Historical utterances are context, not confirmed facts. Redact superseded
    values so a correction cannot be undone by replaying an earlier turn.
    """
    await _load_owned(session, inquiry_id, owner_user_id)
    turns = (
        await session.execute(
            select(ConversationTurn).where(
                ConversationTurn.inquiry_id == inquiry_id,
                ConversationTurn.owner_user_id == owner_user_id,
                ConversationTurn.role.in_(("user", "agent")),
                ConversationTurn.excluded_from_context.is_(False),
                ConversationTurn.seq < before_seq if before_seq is not None else true(),
            ).order_by(ConversationTurn.created_at.desc(), ConversationTurn.seq.desc()).limit(20)
        )
    ).scalars().all()
    superseded = (
        await session.execute(
            select(Fact.value).where(
                Fact.inquiry_id == inquiry_id, Fact.confirmation_state == SUPERSEDED,
            )
        )
    ).scalars().all()
    values = sorted({v.strip() for v in superseded if v.strip()}, key=len, reverse=True)
    history: list[ChatMessage] = []
    remaining = 12_000
    for turn in turns:
        content = turn.text
        for value in values:
            content = re.sub(
                rf"(?<!\w){re.escape(value)}(?!\w)", "[superseded fact]", content,
                flags=re.IGNORECASE,
            )
        content = content[-remaining:] if remaining else ""
        if content:
            history.append(ChatMessage(
                role="assistant" if turn.role == "agent" else "user", content=content,
            ))
            remaining -= len(content)
        if remaining == 0:
            break
    return list(reversed(history))


# --- Facts ------------------------------------------------------------------
async def add_fact(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str, fact: FactInput,
    commit: bool = True,
) -> Fact:
    await _load_owned(session, inquiry_id, owner_user_id, lock=True)
    row = Fact(
        inquiry_id=inquiry_id,
        key=fact.key,
        value=fact.value,
        origin=fact.origin,
        confirmation_state=_initial_state(fact.origin, fact.confirmed),
        source_turn_id=fact.source_turn_id,
        source_quote=fact.source_quote,
        controlled_key=fact.controlled_key,
        version=1,
    )
    session.add(row)
    await session.flush()
    from app.memory.store import project_fact_to_memory

    await project_fact_to_memory(session, row, owner_user_id=owner_user_id)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return row


async def confirm_fact(
    session: AsyncSession, *, fact_id: str, owner_user_id: str
) -> Fact:
    """Confirm a candidate fact and project an approved jurisdiction atomically."""
    fact = await session.get(Fact, fact_id)
    if fact is None:
        raise OwnershipError("fact not accessible")
    inquiry = await _load_owned(session, fact.inquiry_id, owner_user_id, lock=True)
    await session.refresh(fact)
    if fact.confirmation_state == SUPERSEDED:
        raise StaleRevisionError("cannot confirm a superseded fact")
    if fact.confirmation_state == DISPUTED:
        # A disputed fact returns to use only through the owner's dispute review
        # (resolve_dispute_keep), never by confirming it again (R22.3).
        raise StaleRevisionError("cannot confirm a disputed fact; resolve the dispute instead")
    if fact.key == "jurisdiction":
        value = fact.value.strip()
        if not value:
            raise StaleRevisionError("jurisdiction cannot be empty")
        if inquiry.jurisdiction and inquiry.jurisdiction != value:
            raise StaleRevisionError("jurisdiction is already confirmed; correct the saved fact")
        if inquiry.jurisdiction != value:
            inquiry.jurisdiction = value
            inquiry.revision += 1
    fact.confirmation_state = CONFIRMED
    from app.memory.store import project_fact_to_memory

    await project_fact_to_memory(session, fact, owner_user_id=owner_user_id)
    await session.commit()
    return fact


async def reject_fact(
    session: AsyncSession, *, fact_id: str, owner_user_id: str
) -> Fact:
    """Reject a candidate fact. It is superseded (removed from retrieval) and
    can never be shared. A confirmed fact cannot be rejected (correct it)."""
    fact = await session.get(Fact, fact_id)
    if fact is None:
        raise OwnershipError("fact not accessible")
    await _load_owned(session, fact.inquiry_id, owner_user_id, lock=True)
    await session.refresh(fact)
    if fact.confirmation_state != CANDIDATE:
        raise StaleRevisionError("only a candidate fact can be rejected")
    fact.confirmation_state = SUPERSEDED
    from app.memory.store import project_fact_to_memory

    await project_fact_to_memory(session, fact, owner_user_id=owner_user_id)
    await session.commit()
    return fact


async def _invalidate_dependents(
    session: AsyncSession, *, inquiry_id: str, key: str | None, fact_id: str | None = None,
) -> None:
    """Invalidate every artefact that depended on the corrected fact VALUE, in
    the SAME transaction as the correction (no commit here). Raises
    InvalidationError on any failure so the caller rolls the whole thing back.

      - open mandate previews for this matter whose shareable keys include the
        key -> marked stale (a stale preview can never be granted);
      - granted, active mandates for this matter whose shareable keys include
        the key and that still have message budget (messages_used <
        max_messages) -> marked needing re-consent: later sends would disclose
        a value the user never previewed. Fully used mandates cannot send again
        so they are left alone;
      - pending HumanReview drafts IN THIS MATTER (review -> thread -> matter)
        whose originating request DISCLOSED this key -> invalidated (cannot be
        approved and sent). Other matters' reviews are never touched;
      - the derived matter summary -> marked stale;
      - stored legal assessments with a finding that applied the corrected fact
        (`fact_id`) -> marked stale, so a conclusion drawn from the old value is
        no longer presented as current.
    """
    try:
        # 1. Open previews containing the key.
        previews = (
            await session.execute(
                select(MandatePreview).where(
                    MandatePreview.matter_id == inquiry_id,
                    MandatePreview.state == "open",
                )
            )
        ).scalars().all()
        for pv in previews:
            if key is None or key in {k for k in pv.shareable_fact_keys.split(",") if k}:
                pv.state = "stale"

        # 2. Granted, active, unused mandates containing the key.
        mandates = (
            await session.execute(
                select(AgentMandate).where(
                    AgentMandate.matter_id == inquiry_id,
                    AgentMandate.state == "active",
                )
            )
        ).scalars().all()
        for m in mandates:
            if m.messages_used < m.max_messages and (key is None or key in {
                k for k in m.shareable_fact_keys.split(",") if k
            }):
                m.needs_reconsent = True

        # 3. Pending reviews whose originating request disclosed the key.
        pending = (
            await session.execute(
                select(HumanReview, AgentMessage)
                .join(NetworkThread, NetworkThread.id == HumanReview.thread_id)
                .join(AgentMessage, AgentMessage.id == HumanReview.originating_message_id)
                .where(
                    HumanReview.state == "pending",
                    NetworkThread.matter_id == inquiry_id,
                )
            )
        ).all()
        for review, origin in pending:
            try:
                body = json.loads(origin.payload or "{}")
            except (json.JSONDecodeError, TypeError):
                body = {}
            disclosed = body.get("facts") if isinstance(body, dict) else None
            if key is None or (isinstance(disclosed, dict) and key in disclosed):
                review.state = "invalidated"

        # 4. Derived summary.
        summary = (
            await session.execute(
                select(MatterSummary).where(MatterSummary.inquiry_id == inquiry_id)
            )
        ).scalar_one_or_none()
        if summary is not None:
            summary.stale = True

        # 5. Assessments that applied the corrected fact.
        if fact_id is not None:
            from app.legal.assessment import DependencyEvent
            from app.research import dependents

            await dependents.mark_stale(
                session, matter_id=inquiry_id,
                events=[DependencyEvent("fact_corrected", fact_id)],
                reason="fact_corrected", now=datetime.now(UTC))
    except Exception as exc:  # noqa: BLE001 — any failure rolls back the whole correction
        raise InvalidationError(
            f"dependent records could not be invalidated ({exc.__class__.__name__})"
        ) from exc


async def correct_fact(
    session: AsyncSession,
    *,
    fact_id: str,
    owner_user_id: str,
    new_value: str,
    if_match: str | None,
) -> Fact:
    """Supersede a fact with a corrected version (R11.3), guarded by If-Match.

    If-Match MUST carry the fact's current version: a missing header -> 428, a
    mismatch -> 412 (the UI refetches and shows the conflict). The old row is
    marked superseded and retained for audit; the new row links back via
    supersedes_id. In the SAME transaction every dependent artefact is
    invalidated; if any step fails the whole correction rolls back.
    """
    if if_match is None or str(if_match).strip() == "":
        raise MissingIfMatchError("If-Match header carrying the fact version is required")
    fact = await session.get(Fact, fact_id)
    if fact is None:
        raise OwnershipError("fact not accessible")
    # All consent operations lock the matter before dependent rows. A send or
    # grant either commits before this correction or sees its invalidations.
    inquiry = await _load_owned(session, fact.inquiry_id, owner_user_id, lock=True)
    old = (
        await session.execute(
            select(Fact).where(Fact.id == fact_id).with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if old is None:
        raise OwnershipError("fact not accessible")
    if old.confirmation_state == SUPERSEDED:
        raise StaleRevisionError("cannot correct an already-superseded fact")
    try:
        expected = int(str(if_match).strip())
    except ValueError as exc:
        raise StaleRevisionError("If-Match is not a valid version") from exc
    if expected != old.version:
        raise StaleRevisionError("If-Match version does not match the current fact")
    if old.key == "jurisdiction":
        new_value = new_value.strip()
        if not new_value:
            raise StaleRevisionError("jurisdiction cannot be empty")
        inquiry.jurisdiction = new_value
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
    try:
        await session.flush()
    except IntegrityError as exc:
        # Unique guard on facts.supersedes_id: a competing correction won.
        await session.rollback()
        raise StaleRevisionError("fact was corrected concurrently") from exc
    from sqlalchemy import delete as sa_delete

    from app.memory.store import project_fact_to_memory
    from app.models.memory import MemoryEmbedding

    old_item = await project_fact_to_memory(session, old, owner_user_id=owner_user_id)
    await session.execute(
        sa_delete(MemoryEmbedding).where(MemoryEmbedding.item_id == old_item.id)
    )
    await project_fact_to_memory(
        session, new, owner_user_id=owner_user_id, supersedes_item_id=old_item.id,
    )
    # Invalidate dependents in the SAME transaction; rollback everything on error.
    try:
        await _invalidate_dependents(
            session, inquiry_id=old.inquiry_id, key=old.key, fact_id=old.id)
    except InvalidationError:
        await session.rollback()
        raise
    await session.commit()
    return new


async def current_facts(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str, confirmed_only: bool = False
) -> list[Fact]:
    """Return non-superseded, non-deleted facts. confirmed_only excludes candidates and disputed."""
    await _load_owned(session, inquiry_id, owner_user_id)
    stmt = select(Fact).where(
        Fact.inquiry_id == inquiry_id,
        Fact.confirmation_state != SUPERSEDED,
        Fact.retention_state == "normal",
    )
    if confirmed_only:
        from app.models.memory import AgentMemoryItem

        blocked_fact_ids = select(AgentMemoryItem.fact_id).where(
            AgentMemoryItem.fact_id.is_not(None),
            AgentMemoryItem.inquiry_id == inquiry_id,
            AgentMemoryItem.state.in_(("disputed", "expired", "deleted")),
        )
        stmt = stmt.where(
            Fact.confirmation_state == CONFIRMED,
            Fact.id.not_in(blocked_fact_ids),
        )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def rename_inquiry(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str, title: str,
) -> Inquiry:
    """Set the owner's own name for a chat; an empty name clears it.

    Deliberately leaves the revision alone: previews and consents are bound to
    the revision, and a name only the owner sees changes nothing they rely on.
    """
    from app.services.display_names import CHAT_TITLE_MAX, clean_name

    cleaned = clean_name(title, max_length=CHAT_TITLE_MAX)
    inquiry = await _load_owned(session, inquiry_id, owner_user_id, lock=True)
    inquiry.title = cleaned
    await session.commit()
    return inquiry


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
    inquiry = await _load_owned(session, inquiry_id, owner_user_id, lock=True)
    if expected_revision is not None and inquiry.revision != expected_revision:
        raise StaleRevisionError("inquiry revision does not match If-Match")
    scope_changed = False
    topic_changed = False
    if jurisdiction is not None:
        new_jurisdiction = jurisdiction.strip() or None
        scope_changed |= new_jurisdiction != inquiry.jurisdiction
        inquiry.jurisdiction = new_jurisdiction
    if topic is not None:
        topic_changed = topic != inquiry.topic
        scope_changed |= topic_changed
        inquiry.topic = topic
    if desired_outcome is not None:
        inquiry.desired_outcome = desired_outcome
    inquiry.revision += 1
    if topic_changed:
        from app.services import screening

        await screening.supersede_for_topic_change(
            session, matter_id=inquiry_id, actor_user_id=owner_user_id
        )
    if scope_changed:
        # Consent, previews and pending reviews were given for the old jurisdiction or
        # topic, which travel with every request. Nothing may rely on them now.
        try:
            await _invalidate_dependents(session, inquiry_id=inquiry_id, key=None)
        except InvalidationError:
            await session.rollback()
            raise
    await session.commit()
    return inquiry
