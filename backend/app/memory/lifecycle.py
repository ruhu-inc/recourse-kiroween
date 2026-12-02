"""Memory item correction, dispute, and atomic forgetting lifecycle (R11, R22, R23).

Lock order: matter row first (when matter-bound), then memory item row, then
derived rows (embeddings, summaries, dependents). Any failure rolls back the
entire transaction so no partial state is ever committed.
"""
from __future__ import annotations

import json

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.memory.store import (
    MemoryOwnershipError,
    MemoryRevisionError,
    MemoryStateError,
    MissingMemoryIfMatchError,
    _record_revision,
)
from app.models.conversation import ConversationTurn, MatterSummary
from app.models.inquiry import Fact
from app.models.memory import (
    AgentMemoryItem,
    MemoryEmbedding,
    MemoryTombstone,
)
from app.services import inquiry_service

DEFAULT_BACKUP_EXPIRY_NOTE = (
    "Live value and embeddings excluded immediately; encrypted backups and "
    "storage soft-delete copies expire automatically on the configured retention schedule."
)


async def _lock_item_owned(
    session: AsyncSession,
    *,
    item_id: str,
    owner_user_id: str,
) -> AgentMemoryItem:
    """Lock matter first (if matter-bound), then lock the memory item row."""
    item = await session.get(AgentMemoryItem, item_id, populate_existing=True)
    if item is None or item.owner_user_id != owner_user_id:
        raise MemoryOwnershipError("memory item not accessible")
    if item.memory_class == "professional_knowledge":
        raise MemoryOwnershipError("memory item not accessible")
    if item.inquiry_id is not None:
        await inquiry_service._load_owned(session, item.inquiry_id, owner_user_id, lock=True)
    locked = (await session.execute(
        select(AgentMemoryItem)
        .where(AgentMemoryItem.id == item_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if locked is None or locked.owner_user_id != owner_user_id:
        raise MemoryOwnershipError("memory item not accessible")
    return locked


async def correct_memory_item(
    session: AsyncSession,
    *,
    item_id: str,
    owner_user_id: str,
    new_value: str,
    if_match: str | None,
) -> AgentMemoryItem:
    """Correct a memory item with an If-Match revision check (Requirement 22.2).

    For matter-class items backed by a Fact, delegates to
    ``inquiry_service.correct_fact`` so there is a single correction &
    dependent-invalidation path.
    """
    if if_match is None or str(if_match).strip() == "":
        raise MissingMemoryIfMatchError("If-Match header carrying the item revision is required")
    try:
        expected_rev = int(str(if_match).strip())
    except ValueError as exc:
        raise MemoryRevisionError("If-Match is not a valid revision") from exc

    item = await _lock_item_owned(session, item_id=item_id, owner_user_id=owner_user_id)
    if item.memory_class == "source":
        await session.rollback()
        raise MemoryStateError("source memory items cannot be edited; supersede via new retrieval")
    if item.state in ("superseded", "deleted"):
        await session.rollback()
        raise MemoryRevisionError(f"cannot correct a {item.state} memory item")
    if item.revision != expected_rev:
        await session.rollback()
        raise MemoryRevisionError("If-Match revision does not match the current memory item")

    if item.memory_class == "matter" and item.fact_id is not None:
        fact = await session.get(Fact, item.fact_id, populate_existing=True)
        if fact is None:
            await session.rollback()
            raise MemoryOwnershipError("memory item not accessible")
        # Release our lock/transaction cleanly and delegate to the single fact correction path.
        fact_version = str(fact.version)
        fact_id = fact.id
        await session.rollback()
        try:
            new_fact = await inquiry_service.correct_fact(
                session,
                fact_id=fact_id,
                owner_user_id=owner_user_id,
                new_value=new_value,
                if_match=fact_version,
            )
        except inquiry_service.StaleRevisionError as exc:
            raise MemoryRevisionError(str(exc)) from exc
        new_item = (await session.execute(
            select(AgentMemoryItem).where(AgentMemoryItem.fact_id == new_fact.id)
        )).scalar_one()
        return new_item

    # Non-fact item (e.g. profile preference): append-only supersession under lock.
    old_payload = json.loads(item.payload or "{}")
    if isinstance(old_payload, dict) and "value" in old_payload:
        old_payload = {**old_payload, "value": new_value}
    new_item = AgentMemoryItem(
        owner_user_id=item.owner_user_id,
        agent_id=item.agent_id,
        inquiry_id=item.inquiry_id,
        memory_class=item.memory_class,
        origin="user_assertion",
        confirmation_state="confirmed",
        state="active",
        revision=item.revision + 1,
        key=item.key,
        value=new_value,
        payload=json.dumps(old_payload, sort_keys=True),
        provenance_event_id=item.provenance_event_id,
        source_turn_id=item.source_turn_id,
        source_quote=item.source_quote,
        source_pointer=item.source_pointer,
        sensitivity=item.sensitivity,
        retention_state="normal",
        applicable_date=item.applicable_date,
        review_by=item.review_by,
        supersedes_id=item.id,
    )
    item.state = "superseded"
    session.add(new_item)
    await session.execute(delete(MemoryEmbedding).where(MemoryEmbedding.item_id == item.id))
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise MemoryRevisionError("memory item was corrected concurrently") from exc
    await _record_revision(session, item, action="superseded", actor_user_id=owner_user_id)
    await _record_revision(session, new_item, action="correct", actor_user_id=owner_user_id)
    await session.commit()
    return new_item


async def dispute_memory_item(
    session: AsyncSession,
    *,
    item_id: str,
    owner_user_id: str,
) -> AgentMemoryItem:
    """Move an active memory item to ``disputed`` and keep it out of use (R22.3)."""
    item = await _lock_item_owned(session, item_id=item_id, owner_user_id=owner_user_id)
    if item.state == "disputed":
        await session.commit()
        return item
    if item.state != "active":
        await session.rollback()
        raise MemoryStateError(
            f"only an active memory item can be disputed (current: {item.state})"
        )

    item.state = "disputed"
    item.revision += 1
    await session.execute(delete(MemoryEmbedding).where(MemoryEmbedding.item_id == item.id))
    # Sync underlying Fact so inbox, mandates, and direct chat never share a disputed fact.
    if item.fact_id is not None:
        fact = await session.get(Fact, item.fact_id, populate_existing=True)
        if fact is not None and fact.confirmation_state == "confirmed":
            fact.confirmation_state = "disputed"
    if item.inquiry_id is not None:
        summary = (await session.execute(
            select(MatterSummary).where(MatterSummary.inquiry_id == item.inquiry_id)
        )).scalar_one_or_none()
        if summary is not None:
            summary.stale = True
        await inquiry_service._invalidate_dependents(
            session,
            inquiry_id=item.inquiry_id,
            key=item.key,
            fact_id=item.fact_id,
        )
    await _record_revision(session, item, action="dispute", actor_user_id=owner_user_id)
    await session.commit()
    return item


async def resolve_dispute_keep(
    session: AsyncSession,
    *,
    item_id: str,
    owner_user_id: str,
) -> AgentMemoryItem:
    """Return a disputed memory item to ``active`` after owner review."""
    item = await _lock_item_owned(session, item_id=item_id, owner_user_id=owner_user_id)
    if item.state != "disputed":
        await session.rollback()
        raise MemoryStateError("only a disputed memory item can be resolved as kept")
    item.state = "active"
    item.revision += 1
    if item.fact_id is not None:
        fact = await session.get(Fact, item.fact_id, populate_existing=True)
        if fact is not None and fact.confirmation_state == "disputed":
            fact.confirmation_state = "confirmed"
    await _record_revision(session, item, action="resolve_keep", actor_user_id=owner_user_id)
    await session.commit()
    return item


async def forget_memory_item(
    session: AsyncSession,
    *,
    item_id: str,
    owner_user_id: str,
    retention_reason: str | None = None,
) -> MemoryTombstone:
    """Atomically forget a memory item so it can never be restored (Requirement 23).

    In ONE transaction:
    1. Lock matter (if bound) then item; check owner (missing/foreign -> 404).
    2. Set ``state = 'deleted'`` (terminal), bump revision. Erase value,
       payload and quote unless a disclosed ``retention_reason`` requires a
       minimal retained record (marked ``retention_state = 'retained'``).
    3. Delete all derived embeddings for the item.
    4. If backed by a Fact, mark the Fact superseded and scrub its value/quote
       (unless retained).
    5. If matter-bound: bump ``Inquiry.memory_epoch`` & ``revision`` (so older
       checkpoints and queued jobs fail context-hash revalidation), mark
       ``source_turn_id`` excluded from context, and invalidate all Dependents
       (previews, mandates, pending reviews, derived summary, legal assessments).
    6. Write a content-free ``MemoryTombstone`` reporting an honest status
       (``excluded`` if retained under rule, else ``backup_window`` with
       explicit backup-expiry disclosure).
    """
    item = await _lock_item_owned(session, item_id=item_id, owner_user_id=owner_user_id)
    if item.state == "deleted":
        existing_tomb = (await session.execute(
            select(MemoryTombstone).where(MemoryTombstone.item_id == item.id)
        )).scalar_one_or_none()
        if existing_tomb is not None:
            await session.commit()
            return existing_tomb

    retained = bool(retention_reason and retention_reason.strip())
    old_key = item.key
    old_fact_id = item.fact_id
    old_source_turn_id = item.source_turn_id
    inquiry_id = item.inquiry_id
    # Capture cleartext values BEFORE overwriting so we can redact them from all
    # conversation turns on the matter (not only the overwritten "[forgotten]" literal).
    cleartext_values: set[str] = set()
    if item.value and item.value.strip() and item.value.strip() != "[forgotten]":
        cleartext_values.add(item.value.strip())

    try:
        item.state = "deleted"
        item.revision += 1
        if retained:
            item.retention_state = "retained"
        else:
            item.retention_state = "erased"
            item.value = None
            item.payload = None
            item.source_quote = None

        # Delete derived embeddings in the same transaction.
        await session.execute(delete(MemoryEmbedding).where(MemoryEmbedding.item_id == item.id))

        # A corrected item's earlier versions are the same memory: forget them too,
        # or History keeps serving the value the person asked to remove.
        prior_id = item.supersedes_id
        while prior_id is not None:
            prior = await session.get(AgentMemoryItem, prior_id, populate_existing=True)
            if prior is None or prior.owner_user_id != item.owner_user_id:
                break
            if prior.value and prior.value.strip() and prior.value.strip() != "[forgotten]":
                cleartext_values.add(prior.value.strip())
            prior.state = "deleted"
            if retained:
                prior.retention_state = "retained"
            else:
                prior.retention_state = "erased"
                prior.value = None
                prior.payload = None
                prior.source_quote = None
            await session.execute(
                delete(MemoryEmbedding).where(MemoryEmbedding.item_id == prior.id))
            prior_id = prior.supersedes_id

        # Update underlying Fact and all earlier Fact versions in its supersession chain
        # so no fact consumer or historical row retains cleartext.
        cur_fact_id: str | None = old_fact_id
        while cur_fact_id is not None:
            fact = await session.get(Fact, cur_fact_id, populate_existing=True)
            if fact is None:
                break
            if fact.value and fact.value.strip() and fact.value.strip() != "[forgotten]":
                cleartext_values.add(fact.value.strip())
            fact.confirmation_state = inquiry_service.SUPERSEDED
            if not retained:
                fact.value = "[forgotten]"
                fact.source_quote = None
            cur_fact_id = fact.supersedes_id

        # Bump matter memory_epoch, exclude source turn, redact forgotten values from
        # other conversation turns on this matter, and invalidate dependents.
        if inquiry_id is not None:
            inquiry = await inquiry_service._load_owned(
                session, inquiry_id, owner_user_id, lock=True,
            )
            inquiry.memory_epoch += 1
            inquiry.revision += 1

            if old_source_turn_id is not None:
                turn = await session.get(
                    ConversationTurn, old_source_turn_id, populate_existing=True,
                )
                if turn is not None and turn.inquiry_id == inquiry_id:
                    turn.excluded_from_context = True

            if not retained and cleartext_values:
                import re

                ordered_vals = sorted(
                    (v for v in cleartext_values if len(v) >= 3),
                    key=len,
                    reverse=True,
                )
                if ordered_vals:
                    matter_turns = (
                        await session.execute(
                            select(ConversationTurn).where(
                                ConversationTurn.inquiry_id == inquiry_id,
                                ConversationTurn.owner_user_id == owner_user_id,
                            )
                        )
                    ).scalars().all()
                    for mturn in matter_turns:
                        updated_text = mturn.text
                        for val in ordered_vals:
                            updated_text = re.sub(
                                rf"(?<!\w){re.escape(val)}(?!\w)",
                                "[forgotten]",
                                updated_text,
                                flags=re.IGNORECASE,
                            )
                        if updated_text != mturn.text:
                            mturn.text = updated_text

            await inquiry_service._invalidate_dependents(
                session,
                inquiry_id=inquiry_id,
                key=old_key,
                fact_id=old_fact_id,
            )

        tombstone = MemoryTombstone(
            item_id=item.id,
            memory_class=item.memory_class,
            owner_user_id=item.owner_user_id,
            inquiry_id=inquiry_id,
            retention_reason=retention_reason.strip() if retained and retention_reason else None,
            status="excluded" if retained else "backup_window",
            backup_expiry_note=(
                "Minimal record retained under disclosed retention rule; excluded from all "
                "agent retrieval and context."
                if retained
                else DEFAULT_BACKUP_EXPIRY_NOTE
            ),
        )
        session.add(tombstone)
        await _record_revision(session, item, action="forget", actor_user_id=owner_user_id)
        await session.commit()
        return tombstone
    except Exception:
        await session.rollback()
        raise
