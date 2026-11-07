"""Explicit professional networking, with no client/matter access side effect."""

import json
import uuid
from dataclasses import dataclass
from datetime import UTC
from typing import Any

from sqlalchemy import func, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.connection import ConnectionCommand, ProfessionalConnection
from app.models.identity import AgentIdentity, Membership
from app.models.professional import LawyerProfile, Verification
from app.services.authority import PERM_CONNECT, agents_user_can_act_for, can_act_for_agent
from app.services.durable_step import hash_payload
from app.services.professional_service import is_verified
from app.services.task_service import database_time


class ConnectionAccessError(RuntimeError):
    """No currently assigned professional permission for this resource."""


class ConnectionConflict(RuntimeError):
    """The displayed relationship or command no longer permits this action."""


class ConnectionRateLimit(ConnectionConflict):
    """The professional's daily invitation allowance has been used."""


@dataclass(frozen=True)
class Command:
    operation_id: str
    actor_profile_id: str
    peer_profile_id: str
    action: str
    expected_revision: int


async def _actor(
    session: AsyncSession, profile_id: str, user_id: str, *, lock: bool = False
) -> LawyerProfile:
    profile = await session.get(LawyerProfile, profile_id, populate_existing=True)
    agent = (
        await session.get(AgentIdentity, profile.agent_id, populate_existing=True)
        if profile
        else None
    )
    if (
        profile is None
        or agent is None
        or not await can_act_for_agent(
            session,
            user_id,
            agent,
            PERM_CONNECT,
            lock=lock,
        )
    ):
        raise ConnectionAccessError("professional networking is not accessible")
    return profile


async def _available(session: AsyncSession, profile: LawyerProfile) -> bool:
    agent = await session.get(AgentIdentity, profile.agent_id, populate_existing=True)
    verified = await is_verified(session, profile.id)
    return bool(
        profile.publication_state == "published"
        and verified
        and agent
        and agent.status == "active"
        and agent.agent_type in {"lawyer", "firm"}
    )


def _snapshot(row: ProfessionalConnection) -> dict[str, Any]:
    return {
        "schema": "professional-connection-v1",
        "id": row.id,
        "profile_a_id": row.profile_a_id,
        "profile_b_id": row.profile_b_id,
        "requested_by_profile_id": row.requested_by_profile_id,
        "state": row.state,
        "revision": row.revision,
        "blocked_by_a": row.blocked_by_a,
        "blocked_by_b": row.blocked_by_b,
    }


async def _view(
    session: AsyncSession, row: ProfessionalConnection, actor: LawyerProfile
) -> dict[str, Any]:
    peer_id = row.profile_b_id if actor.id == row.profile_a_id else row.profile_a_id
    peer = await session.get(LawyerProfile, peer_id, populate_existing=True)
    available = bool(peer and await _available(session, peer))
    eligible = available and await _available(session, actor)
    own_block = row.blocked_by_a if actor.id == row.profile_a_id else row.blocked_by_b
    return {
        "id": row.id,
        "revision": row.revision,
        "state": row.state,
        "peer_profile_id": peer_id,
        "peer_display_name": peer.display_name
        if peer and available
        else "Unavailable professional",
        "direction": (
            "outgoing"
            if row.requested_by_profile_id == actor.id
            else "incoming"
            if row.requested_by_profile_id
            else "none"
        ),
        "blocked_by_you": own_block,
        "can_request": bool(
            eligible and row.state == "declined" and row.requested_by_profile_id != actor.id
        ),
        "can_respond": bool(
            eligible and row.state == "pending" and row.requested_by_profile_id != actor.id
        ),
    }


async def profiles(session: AsyncSession, user_id: str) -> list[dict[str, Any]]:
    allowed = await agents_user_can_act_for(session, user_id, PERM_CONNECT)
    rows = (
        list(
            (
                await session.execute(
                    select(LawyerProfile)
                    .where(
                        LawyerProfile.agent_id.in_(allowed),
                    )
                    .order_by(LawyerProfile.id)
                )
            ).scalars()
        )
        if allowed
        else []
    )
    return [
        {"id": p.id, "display_name": p.display_name, "available": await _available(session, p)}
        for p in rows
    ]


async def listing(
    session: AsyncSession,
    user_id: str,
    profile_id: str,
    *,
    before: str | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    if not 1 <= limit <= 50:
        raise ConnectionConflict("invalid connection page size")
    actor = await _actor(session, profile_id, user_id)
    query = select(ProfessionalConnection).where(
        or_(
            ProfessionalConnection.profile_a_id == profile_id,
            ProfessionalConnection.profile_b_id == profile_id,
        )
    )
    if before:
        anchor = await session.get(ProfessionalConnection, before)
        if anchor is None or profile_id not in (anchor.profile_a_id, anchor.profile_b_id):
            raise ConnectionAccessError("connection cursor is not accessible")
        query = query.where(
            tuple_(ProfessionalConnection.updated_at, ProfessionalConnection.id)
            < tuple_(anchor.updated_at, anchor.id)
        )
    rows = list(
        (
            await session.execute(
                query.order_by(
                    ProfessionalConnection.updated_at.desc(),
                    ProfessionalConnection.id.desc(),
                ).limit(limit + 1)
            )
        ).scalars()
    )
    page = rows[:limit]
    return {
        "connections": [await _view(session, r, actor) for r in page],
        "before": page[-1].id if len(rows) > limit else None,
    }


async def discover(
    session: AsyncSession,
    user_id: str,
    profile_id: str,
    *,
    after: str | None = None,
    query: str = "",
    limit: int = 25,
) -> dict[str, Any]:
    if not 1 <= limit <= 50 or len(query) > 100:
        raise ConnectionConflict("invalid professional search")
    actor = await _actor(session, profile_id, user_id)
    today = (await database_time(session)).astimezone(UTC).date().isoformat()
    blocked = (
        select(ProfessionalConnection.id)
        .where(
            or_(
                (ProfessionalConnection.profile_a_id == profile_id)
                & (ProfessionalConnection.profile_b_id == LawyerProfile.id),
                (ProfessionalConnection.profile_b_id == profile_id)
                & (ProfessionalConnection.profile_a_id == LawyerProfile.id),
            ),
            ProfessionalConnection.state == "blocked",
        )
        .exists()
    )
    eligible = (
        select(Verification.id)
        .where(
            Verification.profile_id == LawyerProfile.id,
            Verification.state == "verified",
            or_(Verification.expires_at.is_(None), Verification.expires_at >= today),
        )
        .exists()
    )
    stmt = (
        select(LawyerProfile)
        .join(AgentIdentity, AgentIdentity.id == LawyerProfile.agent_id)
        .where(
            LawyerProfile.id != profile_id,
            LawyerProfile.publication_state == "published",
            eligible,
            AgentIdentity.status == "active",
            AgentIdentity.agent_type.in_(("lawyer", "firm")),
            ~blocked,
        )
    )
    if query:
        stmt = stmt.where(LawyerProfile.display_name.icontains(query, autoescape=True))
    if after:
        stmt = stmt.where(LawyerProfile.id > after)
    rows = list((await session.execute(stmt.order_by(LawyerProfile.id).limit(limit + 1))).scalars())
    available = await _available(session, actor)
    items = []
    for peer in rows[:limit]:
        if not await _available(session, peer):
            continue
        a, b = sorted((profile_id, peer.id))
        relation = await session.scalar(
            select(ProfessionalConnection).where(
                ProfessionalConnection.profile_a_id == a, ProfessionalConnection.profile_b_id == b
            )
        )
        items.append(
            {
                "id": peer.id,
                "display_name": peer.display_name,
                "connection": await _view(session, relation, actor) if relation else None,
                "can_request": available
                if relation is None
                else (
                    available
                    and relation.state == "declined"
                    and relation.requested_by_profile_id != profile_id
                ),
            }
        )
    return {"profiles": items, "after": rows[limit - 1].id if len(rows) > limit else None}


async def respond_peer(session: AsyncSession, connection_id: str, actor_id: str) -> str:
    row = await session.get(ProfessionalConnection, connection_id, populate_existing=True)
    if row is None or actor_id not in (row.profile_a_id, row.profile_b_id):
        raise ConnectionAccessError("connection is not accessible")
    return row.profile_b_id if actor_id == row.profile_a_id else row.profile_a_id


async def mutate(session: AsyncSession, user_id: str, command: Command) -> dict[str, Any]:
    try:
        if session.new or session.deleted or any(session.is_modified(row) for row in session.dirty):
            raise ConnectionConflict("Finish the pending change before changing connections")
        return await _mutate(session, user_id, command)
    except BaseException:
        await session.rollback()
        raise


async def _mutate(session: AsyncSession, user_id: str, command: Command) -> dict[str, Any]:
    c = command
    if (
        c.action not in {"request", "accept", "decline", "block"}
        or not 1 <= len(c.operation_id) <= 128
        or type(c.expected_revision) is not int
        or c.expected_revision < 0
        or c.actor_profile_id == c.peer_profile_id
    ):
        raise ConnectionConflict("invalid connection command")
    await _actor(session, c.actor_profile_id, user_id)
    pair = sorted((c.actor_profile_id, c.peer_profile_id))
    locked = list(
        (
            await session.execute(
                select(LawyerProfile)
                .where(
                    LawyerProfile.id.in_(pair),
                )
                .order_by(LawyerProfile.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    if len(locked) != 2:
        raise ConnectionAccessError("professional is not available")
    actor = await _actor(session, c.actor_profile_id, user_id, lock=True)
    peer = next(p for p in locked if p.id == c.peer_profile_id)
    intent = hash_payload(
        {
            "actor_user_id": user_id,
            "actor_profile_id": actor.id,
            "peer_profile_id": peer.id,
            "action": c.action,
            "operation_id": c.operation_id,
            "expected_revision": c.expected_revision,
        }
    )
    existing = await session.scalar(
        select(ConnectionCommand).where(
            ConnectionCommand.actor_profile_id == actor.id,
            ConnectionCommand.client_operation_id == c.operation_id,
        )
    )
    if existing:
        if existing.intent_hash != intent:
            raise ConnectionConflict("operation ID was used for a different intent")
        try:
            result = json.loads(existing.result_snapshot)
            authority = json.loads(existing.authority_snapshot)
        except (TypeError, ValueError) as exc:
            raise ConnectionConflict("recorded connection command needs reconciliation") from exc
        if (
            not isinstance(result, dict)
            or not isinstance(authority, dict)
            or hash_payload(result) != existing.result_hash
            or hash_payload(authority) != existing.authority_hash
            or result.get("id") != existing.connection_id
            or authority.get("intent_hash") != intent
            or authority.get("actor_user_id") != user_id
            or authority.get("actor_profile_id") != actor.id
            or authority.get("peer_profile_id") != peer.id
            or authority.get("action") != c.action
            or authority.get("permission") != PERM_CONNECT
            or authority.get("schema") != "professional-connection-authority-v1"
            or result.get("schema") != "professional-connection-v1"
            or [result.get("profile_a_id"), result.get("profile_b_id")] != pair
            or result.get("revision") != c.expected_revision + 1
        ):
            raise ConnectionConflict("recorded connection command needs reconciliation")
        row = await session.get(ProfessionalConnection, existing.connection_id)
        if row is None or [row.profile_a_id, row.profile_b_id] != pair:
            raise ConnectionConflict("recorded connection needs reconciliation")
        response = {
            "command_id": existing.id,
            "committed_revision": result["revision"],
            "replayed": True,
            "connection": await _view(session, row, actor),
        }
        await session.commit()
        return response
    row = await session.scalar(
        select(ProfessionalConnection)
        .where(
            ProfessionalConnection.profile_a_id == pair[0],
            ProfessionalConnection.profile_b_id == pair[1],
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if c.expected_revision != (row.revision if row else 0):
        raise ConnectionConflict("connection changed; refresh before deciding")
    if c.action in {"request", "accept"}:
        await session.execute(
            select(AgentIdentity)
            .where(
                AgentIdentity.id.in_((actor.agent_id, peer.agent_id)),
            )
            .order_by(AgentIdentity.id)
            .with_for_update(read=True)
        )
        verifications = list(
            (
                await session.execute(
                    select(Verification)
                    .where(
                        Verification.profile_id.in_(pair),
                    )
                    .order_by(Verification.id)
                    .with_for_update(read=True)
                )
            ).scalars()
        )
        if not await _available(session, actor):
            raise ConnectionConflict("publish and verify your professional profile first")
        if not await _available(session, peer):
            raise ConnectionAccessError("professional is not available")
    else:
        verifications = []
        if row is None and not await _available(session, peer):
            raise ConnectionAccessError("professional is not available")
    blocked_a = row.blocked_by_a if row else False
    blocked_b = row.blocked_by_b if row else False
    requester = row.requested_by_profile_id if row else None
    if c.action == "block":
        already_blocked = blocked_a if actor.id == pair[0] else blocked_b
        if already_blocked:
            raise ConnectionConflict("you have already blocked this connection")
        blocked_a = blocked_a or actor.id == pair[0]
        blocked_b = blocked_b or actor.id == pair[1]
        state = "blocked"
    elif row and row.state == "blocked":
        raise ConnectionConflict("connection is unavailable")
    elif c.action == "request":
        if row and not (row.state == "declined" and requester != actor.id):
            raise ConnectionConflict("an invitation already exists; use its response controls")
        now = (await database_time(session)).astimezone(UTC)
        used = await session.scalar(
            select(func.count())
            .select_from(ConnectionCommand)
            .where(
                ConnectionCommand.actor_profile_id == actor.id,
                ConnectionCommand.action == "request",
                ConnectionCommand.created_at
                >= now.replace(hour=0, minute=0, second=0, microsecond=0),
            )
        )
        if (used or 0) >= get_settings().connection_requests_per_day:
            raise ConnectionRateLimit("daily professional invitation limit reached")
        state, requester = "pending", actor.id
    else:
        if row is None or row.state != "pending" or requester == actor.id:
            raise ConnectionConflict("only the recipient may respond to a pending invitation")
        state = "accepted" if c.action == "accept" else "declined"
    now = (await database_time(session)).astimezone(UTC)
    values = {
        "state": state,
        "requested_by_profile_id": requester,
        "blocked_by_a": blocked_a,
        "blocked_by_b": blocked_b,
        "updated_at": now,
    }
    if row is None:
        identity = uuid.uuid4().hex
        created = await session.scalar(
            insert(ProfessionalConnection)
            .values(
                id=identity,
                profile_a_id=pair[0],
                profile_b_id=pair[1],
                revision=1,
                created_at=now,
                **values,
            )
            .on_conflict_do_nothing()
            .returning(ProfessionalConnection.id)
        )
        if created is None:
            raise ConnectionConflict("connection changed; refresh before deciding")
        row = await session.get(ProfessionalConnection, created, populate_existing=True)
    else:
        changed = await session.scalar(
            update(ProfessionalConnection)
            .where(
                ProfessionalConnection.id == row.id,
                ProfessionalConnection.revision == c.expected_revision,
            )
            .values(revision=ProfessionalConnection.revision + 1, **values)
            .returning(ProfessionalConnection.id)
            .execution_options(synchronize_session=False)
        )
        if changed is None:
            raise ConnectionConflict("connection changed; refresh before deciding")
        await session.refresh(row)
    assert row is not None
    agent = await session.get(AgentIdentity, actor.agent_id)
    membership = (
        (
            await session.scalar(
                select(Membership).where(
                    Membership.user_id == user_id,
                    Membership.organisation_id == agent.owner_org_id,
                )
            )
        )
        if agent and agent.owner_org_id
        else None
    )
    authority = {
        "schema": "professional-connection-authority-v1",
        "actor_user_id": user_id,
        "actor_profile_id": actor.id,
        "peer_profile_id": peer.id,
        "permission": PERM_CONNECT,
        "membership_id": membership.id if membership else None,
        "membership_permissions_hash": hash_payload(membership.permissions) if membership else None,
        "verification_ids": [v.id for v in verifications],
        "intent_hash": intent,
        "action": c.action,
        "checked_at": now.isoformat(),
    }
    result = _snapshot(row)
    receipt = ConnectionCommand(
        connection_id=row.id,
        actor_profile_id=actor.id,
        actor_user_id=user_id,
        client_operation_id=c.operation_id,
        action=c.action,
        expected_revision=c.expected_revision,
        intent_hash=intent,
        authority_snapshot=json.dumps(authority, sort_keys=True),
        authority_hash=hash_payload(authority),
        result_snapshot=json.dumps(result, sort_keys=True),
        result_hash=hash_payload(result),
        created_at=now,
        updated_at=now,
    )
    session.add(receipt)
    await session.flush()
    response = {
        "command_id": receipt.id,
        "committed_revision": row.revision,
        "replayed": False,
        "connection": await _view(session, row, actor),
    }
    await session.commit()
    return response
