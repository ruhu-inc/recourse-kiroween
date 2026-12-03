"""Trusted write path, partition enforcement, and read-only inspection for Memory items (R11).

Implements the five P0 memory classes (profile, matter, task,
professional_knowledge, source) under their write rules and partition
boundaries:
- Facts remain authoritative for the matter class and are projected into
  ``agent_memory_items`` in the same transaction under the matter lock.
- ``peer_claim`` items always start as ``candidate`` with counterpart
  attribution; repetition never promotes them to ``active``/``confirmed``.
- ``source`` items bind source identity, source version, provenance event,
  currentness state, rights state and dependency links, and never substitute
  for a current legal-source check.
- Derived embeddings are written only for ``active`` items and never for
  matters marked ``exclude_from_long_term_memory``.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inquiry import Fact, Inquiry
from app.models.memory import (
    CONFIRMATION_STATES,
    MEMORY_CLASSES,
    MEMORY_ORIGINS,
    MEMORY_STATES,
    SENSITIVITIES,
    AgentMemoryItem,
    MemoryDependency,
    MemoryEmbedding,
    MemoryPreference,
    MemoryRevision,
    MemoryTombstone,
)

CLIENT_VISIBLE_CLASSES = ("profile", "matter", "task", "source")
SOURCE_EXPIRED_STATES = frozenset({"stale", "mismatch", "withdrawn", "unusable"})
SOURCE_NULL_TEXT_STATES = frozenset({"withdrawn", "unusable"})


class MemoryOwnershipError(RuntimeError):
    """Caller does not own this memory item or matter (maps to 404)."""


class MemoryStateError(RuntimeError):
    """Invalid partition, origin, or lifecycle transition."""


class MemoryRevisionError(RuntimeError):
    """If-Match revision did not match current item revision (maps to 412)."""


class MissingMemoryIfMatchError(RuntimeError):
    """Correction attempted without required If-Match header (maps to 428)."""


@dataclass(frozen=True)
class MemoryWriteInput:
    owner_user_id: str
    memory_class: str
    origin: str
    key: str | None = None
    value: str | None = None
    payload: dict[str, Any] | None = None
    inquiry_id: str | None = None
    agent_id: str | None = None
    fact_id: str | None = None
    provenance_event_id: str | None = None
    source_turn_id: str | None = None
    source_quote: str | None = None
    source_pointer: str | None = None
    attributed_to_agent_id: str | None = None
    sensitivity: str = "ordinary"
    applicable_date: datetime | None = None
    review_by: datetime | None = None
    confirmed: bool = False


def _validate_write(inp: MemoryWriteInput) -> tuple[str, str]:
    if inp.memory_class not in MEMORY_CLASSES:
        raise MemoryStateError(f"unsupported memory class: {inp.memory_class}")
    if inp.origin not in MEMORY_ORIGINS:
        raise MemoryStateError(f"unsupported memory origin: {inp.origin}")
    if inp.sensitivity not in SENSITIVITIES:
        raise MemoryStateError(f"unsupported sensitivity: {inp.sensitivity}")
    if inp.memory_class == "profile":
        if inp.inquiry_id is not None:
            raise MemoryStateError("profile memory must not belong to a matter")
        if inp.origin not in ("user_assertion", "extracted", "inferred"):
            raise MemoryStateError("profile memory requires user or extracted origin")
    elif inp.memory_class == "matter":
        if not inp.inquiry_id:
            raise MemoryStateError("matter memory requires an inquiry_id")
        if inp.origin not in ("user_assertion", "extracted", "inferred", "peer_claim"):
            raise MemoryStateError("invalid origin for matter memory")
    elif inp.memory_class == "task":
        if inp.origin != "runtime":
            raise MemoryStateError("task memory may only be written by runtime commits")
    elif inp.memory_class == "professional_knowledge":
        if inp.origin != "owner_publication":
            raise MemoryStateError("professional knowledge requires owner_publication origin")
    elif inp.memory_class == "source":
        if inp.origin != "retrieval":
            raise MemoryStateError("source memory requires retrieval origin")
        if not inp.provenance_event_id:
            raise MemoryStateError("source memory requires a provenance_event_id")

    # Peer claims and inferred/extracted items ALWAYS start as candidate unless
    # explicitly confirmed by the client (peer_claim can NEVER be confirmed on write).
    if inp.origin == "peer_claim":
        if inp.confirmed:
            raise MemoryStateError("peer_claim cannot be written as confirmed")
        if not inp.attributed_to_agent_id:
            raise MemoryStateError("peer_claim requires counterpart attribution")
        return "candidate", "candidate"
    if inp.origin in ("user_assertion", "runtime", "owner_publication") or inp.confirmed:
        return "confirmed", "active"
    return "candidate", "candidate"


async def _record_revision(
    session: AsyncSession,
    item: AgentMemoryItem,
    *,
    action: str,
    actor_user_id: str | None = None,
) -> None:
    session.add(MemoryRevision(
        item_id=item.id,
        owner_user_id=item.owner_user_id,
        revision=item.revision,
        state=item.state,
        action=action,
        actor_user_id=actor_user_id,
    ))


async def write_memory_item(
    session: AsyncSession,
    inp: MemoryWriteInput,
    *,
    commit: bool = True,
) -> AgentMemoryItem:
    """Trusted write path for all five P0 memory classes."""
    conf_state, life_state = _validate_write(inp)
    if inp.inquiry_id is not None:
        from app.services.inquiry_service import _load_owned

        await _load_owned(session, inp.inquiry_id, inp.owner_user_id, lock=True)

    payload_text = json.dumps(inp.payload or {}, sort_keys=True)
    item = AgentMemoryItem(
        owner_user_id=inp.owner_user_id,
        agent_id=inp.agent_id,
        inquiry_id=inp.inquiry_id,
        fact_id=inp.fact_id,
        memory_class=inp.memory_class,
        origin=inp.origin,
        confirmation_state=conf_state,
        state=life_state,
        revision=1,
        key=inp.key,
        value=inp.value,
        payload=payload_text,
        provenance_event_id=inp.provenance_event_id,
        source_turn_id=inp.source_turn_id,
        source_quote=inp.source_quote,
        source_pointer=inp.source_pointer,
        attributed_to_agent_id=inp.attributed_to_agent_id,
        sensitivity=inp.sensitivity,
        retention_state="normal",
        applicable_date=inp.applicable_date,
        review_by=inp.review_by,
    )
    session.add(item)
    await session.flush()
    await _record_revision(session, item, action="create", actor_user_id=inp.owner_user_id)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return item


async def project_fact_to_memory(
    session: AsyncSession,
    fact: Fact,
    *,
    owner_user_id: str,
    supersedes_item_id: str | None = None,
    attributed_to_agent_id: str | None = None,
) -> AgentMemoryItem:
    """Project a Fact row into the matter partition in the caller's transaction.

    Caller MUST already hold the matter lock. Never commits.
    """
    existing = (await session.execute(
        select(AgentMemoryItem).where(AgentMemoryItem.fact_id == fact.id)
    )).scalar_one_or_none()

    if fact.confirmation_state == "confirmed":
        conf_state, life_state = "confirmed", "active"
    elif fact.confirmation_state == "superseded":
        conf_state, life_state = "candidate", "superseded"
    else:
        conf_state, life_state = "candidate", "candidate"

    payload_text = json.dumps(
        {"key": fact.key, "value": fact.value, "controlled_key": fact.controlled_key},
        sort_keys=True,
    )
    if existing is not None:
        # Deleted is terminal: never resurrect a forgotten item via fact projection.
        if existing.state == "deleted":
            return existing
        existing.confirmation_state = (
            "confirmed" if fact.confirmation_state == "confirmed" else existing.confirmation_state
        )
        if fact.confirmation_state == "superseded":
            existing.state = "superseded"
        elif fact.confirmation_state == "confirmed" and existing.state != "disputed":
            existing.state = "active"
        existing.revision += 1
        existing.value = fact.value
        existing.payload = payload_text
        await _record_revision(
            session, existing, action=f"fact_{fact.confirmation_state}",
            actor_user_id=owner_user_id,
        )
        await session.flush()
        return existing

    item = AgentMemoryItem(
        owner_user_id=owner_user_id,
        inquiry_id=fact.inquiry_id,
        fact_id=fact.id,
        memory_class="matter",
        origin=fact.origin,
        confirmation_state=conf_state,
        state=life_state,
        revision=fact.version,
        key=fact.key,
        value=fact.value,
        payload=payload_text,
        source_turn_id=fact.source_turn_id,
        source_quote=fact.source_quote,
        source_pointer=fact.source_pointer,
        attributed_to_agent_id=attributed_to_agent_id,
        sensitivity="ordinary",
        retention_state="normal",
        supersedes_id=supersedes_item_id,
    )
    session.add(item)
    await session.flush()
    await _record_revision(session, item, action="create", actor_user_id=owner_user_id)
    return item


async def record_source_memory(
    session: AsyncSession,
    *,
    owner_user_id: str,
    inquiry_id: str | None,
    source_identity: str,
    source_version: str,
    provenance_event_id: str,
    currentness_state: str,
    quotation_allowed: bool,
    rights_state: str = "permitted",
    passage_text: str | None = None,
    dependency_links: list[dict[str, str]] | None = None,
    applicable_date: datetime | None = None,
    commit: bool = True,
) -> AgentMemoryItem:
    """Bind a source-class memory item to identity, version, provenance, currentness & rights.

    Source memory is a pointer only and never substitutes for a live legal-source check.
    """
    if not source_identity or not source_version or not provenance_event_id:
        raise MemoryStateError("source memory requires identity, version, and provenance_event_id")
    if inquiry_id is not None:
        from app.services.inquiry_service import _load_owned

        await _load_owned(session, inquiry_id, owner_user_id, lock=True)

    # Enforce rights & withdrawal rules: no text when quotation disallowed or withdrawn.
    stored_text = (
        passage_text
        if quotation_allowed and currentness_state not in SOURCE_NULL_TEXT_STATES
        else None
    )
    life_state = "expired" if currentness_state in SOURCE_EXPIRED_STATES else "active"
    conf_state = "confirmed" if life_state == "active" else "candidate"
    payload_dict = {
        "source_identity": source_identity,
        "source_version": source_version,
        "provenance_event_id": provenance_event_id,
        "currentness_state": currentness_state,
        "rights_state": rights_state,
        "quotation_allowed": quotation_allowed,
        "dependency_links": dependency_links or [],
        "requires_fresh_check": True,
    }
    item = AgentMemoryItem(
        owner_user_id=owner_user_id,
        inquiry_id=inquiry_id,
        memory_class="source",
        origin="retrieval",
        confirmation_state=conf_state,
        state=life_state,
        revision=1,
        key=source_identity,
        value=stored_text,
        payload=json.dumps(payload_dict, sort_keys=True),
        provenance_event_id=provenance_event_id,
        sensitivity="ordinary",
        retention_state="normal",
        applicable_date=applicable_date,
    )
    session.add(item)
    await session.flush()
    for link in dependency_links or []:
        dep_type = link.get("type", "assessment")
        dep_id = link.get("id", "")
        if dep_id:
            session.add(MemoryDependency(
                item_id=item.id,
                inquiry_id=inquiry_id,
                dependent_type=dep_type,
                dependent_id=dep_id,
            ))
    await _record_revision(session, item, action="create", actor_user_id=owner_user_id)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return item


async def record_peer_claim_candidate(
    session: AsyncSession,
    *,
    owner_user_id: str,
    inquiry_id: str,
    counterpart_agent_id: str,
    key: str,
    value: str,
    source_quote: str | None = None,
    provenance_event_id: str | None = None,
    commit: bool = True,
) -> AgentMemoryItem:
    """Record a peer's statement as an attributed ``peer_claim`` candidate (R24.1, R24.2).

    Repetition never turns a peer_claim into a confirmed/active memory item;
    only explicit client confirmation can.
    """
    from app.services import inquiry_service

    await inquiry_service._load_owned(session, inquiry_id, owner_user_id, lock=True)
    # Create an unconfirmed candidate Fact (never confirmed on write!) and project it.
    fact = await inquiry_service.add_fact(
        session,
        inquiry_id=inquiry_id,
        owner_user_id=owner_user_id,
        fact=inquiry_service.FactInput(
            key=key,
            value=value,
            origin=inquiry_service.PEER_CLAIM,
            confirmed=False,
            source_quote=source_quote,
        ),
        commit=False,
    )
    item = (await session.execute(
        select(AgentMemoryItem).where(AgentMemoryItem.fact_id == fact.id)
    )).scalar_one()
    item.attributed_to_agent_id = counterpart_agent_id
    item.provenance_event_id = provenance_event_id
    # Guarantee candidate state even on repeated claims.
    item.confirmation_state = "candidate"
    item.state = "candidate"
    if commit:
        await session.commit()
    else:
        await session.flush()
    return item


async def store_embedding(
    session: AsyncSession,
    *,
    item_id: str,
    owner_user_id: str,
    vector: list[float],
    embedding_model: str,
    commit: bool = True,
) -> MemoryEmbedding:
    """Store a derived embedding ONLY for an active item whose matter allows LTM."""
    item = await get_memory_item(session, item_id=item_id, owner_user_id=owner_user_id)
    if item.state != "active":
        raise MemoryStateError("embeddings may only be stored for active memory items")
    if item.inquiry_id is not None:
        matter = await session.get(Inquiry, item.inquiry_id, populate_existing=True)
        if matter is not None and matter.exclude_from_long_term_memory:
            raise MemoryStateError("matter is excluded from long-term semantic memory")

    await session.execute(
        delete(MemoryEmbedding).where(
            MemoryEmbedding.item_id == item.id,
            MemoryEmbedding.embedding_model == embedding_model,
        )
    )
    emb = MemoryEmbedding(
        item_id=item.id,
        item_revision=item.revision,
        embedding_model=embedding_model,
        vector_json=json.dumps([float(x) for x in vector]),
    )
    session.add(emb)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return emb


async def get_memory_item(
    session: AsyncSession,
    *,
    item_id: str,
    owner_user_id: str,
    allow_professional: bool = False,
) -> AgentMemoryItem:
    """Owner-scoped single-item lookup. Missing and foreign both raise MemoryOwnershipError."""
    item = await session.get(AgentMemoryItem, item_id, populate_existing=True)
    if item is None or item.owner_user_id != owner_user_id:
        raise MemoryOwnershipError("memory item not accessible")
    if not allow_professional and item.memory_class == "professional_knowledge":
        raise MemoryOwnershipError("memory item not accessible")
    return item


async def list_memories(
    session: AsyncSession,
    *,
    owner_user_id: str,
    inquiry_id: str | None = None,
    memory_class: str | None = None,
    include_history: bool = True,
) -> list[AgentMemoryItem]:
    """Read-only owner-scoped memory inspection. Never returns professional_knowledge."""
    if memory_class is not None:
        if memory_class not in CLIENT_VISIBLE_CLASSES:
            return []
        classes: tuple[str, ...] = (memory_class,)
    else:
        classes = CLIENT_VISIBLE_CLASSES

    stmt = select(AgentMemoryItem).where(
        AgentMemoryItem.owner_user_id == owner_user_id,
        AgentMemoryItem.memory_class.in_(classes),
    )
    if inquiry_id is not None:
        stmt = stmt.where(AgentMemoryItem.inquiry_id == inquiry_id)
    if not include_history:
        stmt = stmt.where(AgentMemoryItem.state.in_(("candidate", "active", "disputed")))
    stmt = stmt.order_by(AgentMemoryItem.created_at.desc(), AgentMemoryItem.id)
    return list((await session.execute(stmt)).scalars().all())


async def list_item_matters(
    session: AsyncSession,
    item: AgentMemoryItem,
) -> list[str]:
    """Return all Matter IDs that reference or depend on this memory item (R22.4)."""
    matters: set[str] = set()
    if item.inquiry_id is not None:
        matters.add(item.inquiry_id)
    dep_matters = (await session.execute(
        select(MemoryDependency.inquiry_id).where(
            MemoryDependency.item_id == item.id,
            MemoryDependency.inquiry_id.is_not(None),
        )
    )).scalars().all()
    for mid in dep_matters:
        if mid:
            matters.add(mid)
    return sorted(matters)


async def get_tombstone(
    session: AsyncSession, *, item_id: str, owner_user_id: str,
) -> MemoryTombstone | None:
    return (await session.execute(
        select(MemoryTombstone).where(
            MemoryTombstone.item_id == item_id,
            MemoryTombstone.owner_user_id == owner_user_id,
        )
    )).scalar_one_or_none()


async def get_cross_session_preference_enabled(
    session: AsyncSession, *, user_id: str,
) -> bool:
    pref = await session.get(MemoryPreference, user_id, populate_existing=True)
    # Off until the person turns it on (manual test A10). Accounts that existed
    # before this default changed were given a row keeping it on.
    return False if pref is None else bool(pref.cross_session_preferences_enabled)


async def set_cross_session_preference_memory(
    session: AsyncSession, *, user_id: str, enabled: bool,
) -> MemoryPreference:
    """Toggle cross-session preference memory (R22.6). Stored profile items stay intact."""
    pref = await session.get(MemoryPreference, user_id, populate_existing=True)
    if pref is None:
        pref = MemoryPreference(
            user_id=user_id, cross_session_preferences_enabled=enabled,
        )
        session.add(pref)
    else:
        pref.cross_session_preferences_enabled = enabled
    await session.commit()
    return pref


async def set_matter_long_term_memory_exclusion(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str, excluded: bool,
) -> Inquiry:
    """Mark a conversation/matter as excluded from long-term semantic memory (R22.5).

    Turns remain as the minimal audit record; existing embeddings for the matter
    are removed immediately when exclusion is turned on.
    """
    from app.services.inquiry_service import _load_owned

    inquiry = await _load_owned(session, inquiry_id, owner_user_id, lock=True)
    inquiry.exclude_from_long_term_memory = excluded
    if excluded:
        item_ids = list((await session.execute(
            select(AgentMemoryItem.id).where(AgentMemoryItem.inquiry_id == inquiry_id)
        )).scalars())
        if item_ids:
            await session.execute(
                delete(MemoryEmbedding).where(MemoryEmbedding.item_id.in_(item_ids))
            )
    await session.commit()
    return inquiry


assert set(CONFIRMATION_STATES) == {"candidate", "confirmed"}
assert set(MEMORY_STATES) == {"candidate", "active", "disputed", "superseded", "expired", "deleted"}
