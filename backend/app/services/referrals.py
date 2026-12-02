"""Lawyer-to-lawyer matter referral workflow with explicit client approval (FR13 P1).

Rules enforced here:
- Accepting a professional connection never grants access to client records.
- Creating a referral requires an accepted (non-blocked) ProfessionalConnection
  between referring and receiving profiles, an active matter, and an existing
  authorised relationship between the referring profile and that matter.
- Referral payloads include confirmed facts, summary, and referral reason only
  (excluding candidate, superseded, and deleted facts).
- Referring lawyers never receive raw unshared client fact values through the
  draft response; clients preview the exact package and SHA-256 package_hash
  before approving.
- Receiving lawyers receive strict HTTP 404 isolation on detail and decision
  endpoints (and zero inbox entries or notifications) until the client records
  explicit approval bound to package_hash, expected_revision, and operation_id.
- Receiving lawyer decisions (accept/decline) require expected_revision,
  expected_hash, safe reason_code, and operation_id. Neither client approval nor
  lawyer acceptance creates an automatic legal engagement.
- Client or referring lawyer may withdraw a referral before a decision is made.
- ProfessionalConnection and ConnectionCommand records are never modified and
  never receive client PII or matter identifiers.
"""
from __future__ import annotations

import json
import re
from collections.abc import Set as AbstractSet
from datetime import UTC, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.connection import ProfessionalConnection
from app.models.consultation import ConsultationInboxItem
from app.models.direct_chat import DirectChatGrant
from app.models.identity import AgentIdentity
from app.models.inquiry import Inquiry
from app.models.network import AgentMandate, NetworkThread
from app.models.notification import (
    CONSULTATION_UPDATE,
    EXACT_CONSENT_REQUESTED,
    OBJ_REFERRAL,
)
from app.models.professional import LawyerProfile
from app.models.referrals import (
    REF_ACCEPTED,
    REF_AWAITING_CLIENT,
    REF_DECLINED,
    REF_DRAFT,
    REF_SENT,
    REF_WITHDRAWN,
    MatterReferral,
    ReferralEvent,
)
from app.services import inquiry_service as inquiry_svc
from app.services import notifications, task_service
from app.services.authority import (
    PERM_CONNECT,
    PERM_REVIEW,
    PROFESSIONAL_TYPES,
    agents_user_can_act_for,
    can_act_for_agent,
)
from app.services.durable_step import hash_payload
from app.services.professional_service import is_verified

DEFAULT_REFERRAL_TTL = timedelta(days=14)
_SAFE_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_SAFE_KEY_RE = re.compile(r"^[a-zA-Z0-9_.-]{1,128}$")
_WITHDRAWABLE_STATES = frozenset({REF_DRAFT, REF_AWAITING_CLIENT, REF_SENT})


class ReferralError(Exception):
    """Base error for matter referral operations."""


class ReferralAccessError(ReferralError):
    """Caller may not access this referral or matter (maps to HTTP 404)."""


class ReferralInputError(ReferralError):
    """Invalid referral request payload or reason code (maps to HTTP 422)."""


class ReferralConnectionError(ReferralError):
    """No accepted professional connection exists between profiles (maps to HTTP 409)."""


class ReferralStaleError(ReferralError):
    """Confirmed facts changed or referral expired since preparation (maps to HTTP 409)."""


class ReferralConflictError(ReferralError):
    """State, revision, hash, or idempotency conflict (maps to HTTP 409)."""


def compute_package_hash(
    *,
    matter_id: str,
    referring_profile_id: str,
    receiving_profile_id: str,
    connection_id: str,
    confirmed_fact_keys: list[str],
    confirmed_facts: list[dict[str, str]],
    summary: str,
    reason: str,
) -> str:
    """Deterministic SHA-256 hash over the exact referral package contents."""
    canonical_facts = sorted(
        ({"key": f["key"], "value": f["value"]} for f in confirmed_facts),
        key=lambda item: (item["key"], item["value"]),
    )
    canonical_keys = sorted({k.strip() for k in confirmed_fact_keys if k.strip()})
    return hash_payload(
        {
            "schema": "matter-referral-package-v1",
            "matter_id": matter_id,
            "referring_profile_id": referring_profile_id,
            "receiving_profile_id": receiving_profile_id,
            "connection_id": connection_id,
            "confirmed_fact_keys": canonical_keys,
            "confirmed_facts": canonical_facts,
            "summary": summary.strip(),
            "reason": reason.strip(),
        }
    )


def _validate_reason_code(reason_code: str) -> str:
    cleaned = reason_code.strip()
    if not _SAFE_CODE_RE.match(cleaned):
        raise ReferralInputError("reason_code must be a lowercase snake_case code")
    return cleaned


def _validate_operation_id(operation_id: str) -> str:
    cleaned = operation_id.strip()
    if not 1 <= len(cleaned) <= 128:
        raise ReferralInputError("operation_id is required")
    return cleaned


async def _profile_available(session: AsyncSession, profile: LawyerProfile) -> bool:
    agent = await session.get(AgentIdentity, profile.agent_id, populate_existing=True)
    verified = await is_verified(session, profile.id)
    return bool(
        profile.publication_state == "published"
        and verified
        and agent is not None
        and agent.status == "active"
        and agent.agent_type in PROFESSIONAL_TYPES
    )


async def _safe_profile_name(session: AsyncSession, profile_id: str) -> str:
    profile = await session.get(LawyerProfile, profile_id, populate_existing=True)
    if profile is not None and await _profile_available(session, profile):
        return profile.display_name
    return "Unavailable professional"


async def _can_act_for_profile(
    session: AsyncSession,
    user_id: str,
    profile_id: str,
    permission: str,
    *,
    lock: bool = False,
) -> LawyerProfile | None:
    profile = await session.get(LawyerProfile, profile_id, populate_existing=True)
    if profile is None:
        return None
    agent = await session.get(AgentIdentity, profile.agent_id, populate_existing=True)
    if agent is None:
        return None
    if not await can_act_for_agent(session, user_id, agent, permission, lock=lock):
        return None
    return profile


async def _active_matter(
    session: AsyncSession, matter_id: str, *, lock: bool = False
) -> Inquiry | None:
    stmt = select(Inquiry).where(
        Inquiry.id == matter_id,
        Inquiry.status != "deleted",
        Inquiry.deletion_generation == 0,
    )
    if lock:
        stmt = stmt.with_for_update()
    return (
        await session.execute(stmt.execution_options(populate_existing=True))
    ).scalar_one_or_none()


async def _has_matter_relationship(
    session: AsyncSession,
    *,
    matter_id: str,
    referring_profile: LawyerProfile,
) -> bool:
    """True only if the referring profile already has an authorised link to this matter."""
    thread_id = await session.scalar(
        select(NetworkThread.id)
        .where(
            NetworkThread.matter_id == matter_id,
            NetworkThread.recipient_agent_id == referring_profile.agent_id,
        )
        .limit(1)
    )
    if thread_id is not None:
        return True

    inbox_id = await session.scalar(
        select(ConsultationInboxItem.id)
        .where(
            ConsultationInboxItem.matter_id == matter_id,
            ConsultationInboxItem.recipient_agent_id == referring_profile.agent_id,
        )
        .limit(1)
    )
    if inbox_id is not None:
        return True

    grant_id = await session.scalar(
        select(DirectChatGrant.id)
        .where(
            DirectChatGrant.matter_id == matter_id,
            DirectChatGrant.recipient_agent_id == referring_profile.agent_id,
            DirectChatGrant.state == "active",
        )
        .limit(1)
    )
    if grant_id is not None:
        return True

    accepted_ref_id = await session.scalar(
        select(MatterReferral.id)
        .where(
            MatterReferral.matter_id == matter_id,
            MatterReferral.receiving_profile_id == referring_profile.id,
            MatterReferral.state == REF_ACCEPTED,
        )
        .limit(1)
    )
    return accepted_ref_id is not None


async def _require_accepted_connection(
    session: AsyncSession,
    referring_profile_id: str,
    receiving_profile_id: str,
    *,
    lock: bool = False,
) -> ProfessionalConnection:
    """Require an active, accepted, non-blocked ProfessionalConnection."""
    pair = sorted((referring_profile_id, receiving_profile_id))
    stmt = select(ProfessionalConnection).where(
        ProfessionalConnection.profile_a_id == pair[0],
        ProfessionalConnection.profile_b_id == pair[1],
    )
    if lock:
        stmt = stmt.with_for_update()
    conn = (
        await session.execute(stmt.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if (
        conn is None
        or conn.state != "accepted"
        or conn.blocked_by_a
        or conn.blocked_by_b
    ):
        raise ReferralConnectionError(
            "An accepted professional connection is required for matter referrals."
        )
    return conn


async def _resolve_confirmed_facts(
    session: AsyncSession,
    *,
    matter_id: str,
    client_user_id: str,
    fact_keys: list[str],
) -> tuple[list[str], list[dict[str, str]]]:
    """Resolve only explicitly requested confirmed facts (never candidate/superseded/deleted)."""
    wanted: set[str] = set()
    for raw_key in fact_keys:
        cleaned = raw_key.strip()
        if not cleaned:
            continue
        if not _SAFE_KEY_RE.match(cleaned):
            raise ReferralInputError("invalid fact key")
        wanted.add(cleaned)
    if not wanted:
        return [], []
    confirmed = await inquiry_svc.current_facts(
        session,
        inquiry_id=matter_id,
        owner_user_id=client_user_id,
        confirmed_only=True,
    )
    selected = [
        {"key": fact.key, "value": fact.value}
        for fact in confirmed
        if fact.key in wanted
    ]
    selected.sort(key=lambda item: (item["key"], item["value"]))
    keys = sorted({item["key"] for item in selected})
    return keys, selected


def _payload_for_role(
    referral: MatterReferral,
    role: str,
    *,
    matter_deleted: bool = False,
) -> dict[str, Any]:
    raw = referral.approved_payload or {}
    keys = list(raw.get("confirmed_fact_keys", []))
    # Withdrawn, expired, or deleted matters must never continue exposing fact values.
    if matter_deleted or referral.state in {REF_WITHDRAWN, "expired", REF_DECLINED}:
        return {
            "confirmed_fact_keys": keys,
            "confirmed_facts": [] if role in {"client", "receiving_lawyer"} else None,
            "summary": "",
            "reason": "",
        }
    summary = str(raw.get("summary", ""))
    reason = str(raw.get("reason", ""))
    if role in {"client", "receiving_lawyer"}:
        facts = [
            {"key": str(item["key"]), "value": str(item["value"])}
            for item in raw.get("confirmed_facts", [])
            if isinstance(item, dict) and "key" in item and "value" in item
        ]
        return {
            "confirmed_fact_keys": keys,
            "confirmed_facts": facts,
            "summary": summary,
            "reason": reason,
        }
    return {
        "confirmed_fact_keys": keys,
        "summary": summary,
        "reason": reason,
    }


def _serialize_event(event: ReferralEvent) -> dict[str, Any]:
    return {
        "id": event.id,
        "operation_id": event.operation_id,
        "action": event.action,
        "from_state": event.from_state,
        "to_state": event.to_state,
        "actor_kind": event.actor_kind,
        "reason_code": event.reason_code,
        "package_hash": event.package_hash,
        "expected_revision": event.expected_revision,
        "resulting_revision": event.resulting_revision,
        "created_at": event.created_at.isoformat(),
    }


async def _load_events(session: AsyncSession, referral_id: str) -> list[ReferralEvent]:
    return list(
        (
            await session.execute(
                select(ReferralEvent)
                .where(ReferralEvent.referral_id == referral_id)
                .order_by(ReferralEvent.created_at.asc(), ReferralEvent.id.asc())
            )
        ).scalars()
    )


async def _serialize_referral(
    session: AsyncSession,
    referral: MatterReferral,
    *,
    role: str,
    events: list[ReferralEvent] | None = None,
    replayed: bool = False,
) -> dict[str, Any]:
    matter = await session.get(Inquiry, referral.matter_id, populate_existing=True)
    matter_deleted = matter is None or matter.deleted_at is not None
    data: dict[str, Any] = {
        "id": referral.id,
        "referring_profile_id": referral.referring_profile_id,
        "referring_display_name": await _safe_profile_name(
            session, referral.referring_profile_id
        ),
        "receiving_profile_id": referral.receiving_profile_id,
        "receiving_display_name": await _safe_profile_name(
            session, referral.receiving_profile_id
        ),
        "connection_id": referral.connection_id,
        "matter_id": referral.matter_id,
        "state": referral.state,
        "revision": referral.revision,
        "package_hash": referral.package_hash,
        "approved_payload": _payload_for_role(
            referral, role, matter_deleted=matter_deleted
        ),
        "client_approved_at": (
            referral.client_approved_at.isoformat() if referral.client_approved_at else None
        ),
        "sent_at": referral.sent_at.isoformat() if referral.sent_at else None,
        "decided_at": referral.decided_at.isoformat() if referral.decided_at else None,
        "decision_reason_code": referral.decision_reason_code,
        "withdrawn_at": referral.withdrawn_at.isoformat() if referral.withdrawn_at else None,
        "expires_at": referral.expires_at.isoformat() if referral.expires_at else None,
        "created_at": referral.created_at.isoformat(),
        "updated_at": referral.updated_at.isoformat(),
        "viewer_role": role,
        "replayed": replayed,
        "is_engagement": False,
    }
    if events is not None:
        data["history"] = [_serialize_event(ev) for ev in events]
    return data


async def _find_event(
    session: AsyncSession, referral_id: str, operation_id: str
) -> ReferralEvent | None:
    return await session.scalar(
        select(ReferralEvent).where(
            ReferralEvent.referral_id == referral_id,
            ReferralEvent.operation_id == operation_id,
        )
    )


async def create_referral(
    session: AsyncSession,
    *,
    user_id: str,
    referring_profile_id: str,
    receiving_profile_id: str,
    matter_id: str,
    fact_keys: list[str],
    summary: str,
    reason: str,
    idempotency_key: str,
    save_as_draft: bool = False,
) -> dict[str, Any]:
    """Referring lawyer creates a referral draft for a matter + connected receiving profile."""
    clean_summary = summary.strip()
    clean_reason = reason.strip()
    clean_idem = idempotency_key.strip()
    if (
        not clean_summary
        or len(clean_summary) > 2000
        or not clean_reason
        or len(clean_reason) > 256
        or not 1 <= len(clean_idem) <= 128
        or referring_profile_id == receiving_profile_id
    ):
        raise ReferralInputError("invalid referral parameters")

    referring_profile = await _can_act_for_profile(
        session, user_id, referring_profile_id, PERM_CONNECT, lock=True
    )
    if referring_profile is None:
        raise ReferralAccessError("referring profile is not accessible")

    matter = await _active_matter(session, matter_id, lock=True)
    if matter is None or not await _has_matter_relationship(
        session, matter_id=matter.id, referring_profile=referring_profile
    ):
        raise ReferralAccessError("matter is not accessible")

    initial_state = REF_DRAFT if save_as_draft else REF_AWAITING_CLIENT
    requested_keys = sorted({k.strip() for k in fact_keys if k.strip()})
    for key in requested_keys:
        if not _SAFE_KEY_RE.match(key):
            raise ReferralInputError("invalid fact key")

    create_intent = hash_payload(
        {
            "action": "create",
            "referring_profile_id": referring_profile_id,
            "receiving_profile_id": receiving_profile_id,
            "matter_id": matter.id,
            "requested_fact_keys": requested_keys,
            "summary": clean_summary,
            "reason": clean_reason,
            "initial_state": initial_state,
            "idempotency_key": clean_idem,
        }
    )

    existing = await session.scalar(
        select(MatterReferral).where(
            MatterReferral.referring_profile_id == referring_profile_id,
            MatterReferral.idempotency_key == clean_idem,
        )
    )
    if existing is not None:
        create_op = f"create:{clean_idem}"[:128]
        create_event = await _find_event(session, existing.id, create_op)
        if create_event is None or create_event.intent_hash != create_intent:
            raise ReferralConflictError("idempotency_key was used for a different referral")
        events = await _load_events(session, existing.id)
        return await _serialize_referral(
            session, existing, role="referring_lawyer", events=events, replayed=True
        )

    connection = await _require_accepted_connection(
        session, referring_profile_id, receiving_profile_id, lock=True
    )

    if not await _profile_available(session, referring_profile):
        raise ReferralConflictError("publish and verify your professional profile first")
    receiving_profile = await session.get(
        LawyerProfile, receiving_profile_id, populate_existing=True
    )
    if receiving_profile is None or not await _profile_available(session, receiving_profile):
        raise ReferralConflictError("receiving professional is not available")

    confirmed_keys, confirmed_facts = await _resolve_confirmed_facts(
        session,
        matter_id=matter.id,
        client_user_id=matter.owner_user_id,
        fact_keys=requested_keys,
    )
    payload: dict[str, Any] = {
        "confirmed_fact_keys": confirmed_keys,
        "confirmed_facts": confirmed_facts,
        "summary": clean_summary,
        "reason": clean_reason,
    }
    pkg_hash = compute_package_hash(
        matter_id=matter.id,
        referring_profile_id=referring_profile.id,
        receiving_profile_id=receiving_profile.id,
        connection_id=connection.id,
        confirmed_fact_keys=confirmed_keys,
        confirmed_facts=confirmed_facts,
        summary=clean_summary,
        reason=clean_reason,
    )

    now = (await task_service.database_time(session)).astimezone(UTC)
    referral = MatterReferral(
        referring_profile_id=referring_profile.id,
        receiving_profile_id=receiving_profile.id,
        connection_id=connection.id,
        matter_id=matter.id,
        client_user_id=matter.owner_user_id,
        created_by_user_id=user_id,
        state=initial_state,
        revision=1,
        package_hash=pkg_hash,
        approved_payload=payload,
        expires_at=now + DEFAULT_REFERRAL_TTL,
        idempotency_key=clean_idem,
        created_at=now,
        updated_at=now,
    )
    session.add(referral)
    await session.flush()

    event = ReferralEvent(
        referral_id=referral.id,
        operation_id=f"create:{clean_idem}"[:128],
        action="create",
        from_state=REF_DRAFT,
        to_state=initial_state,
        actor_user_id=user_id,
        actor_kind="referring_lawyer",
        reason_code=None,
        package_hash=pkg_hash,
        expected_revision=0,
        resulting_revision=1,
        intent_hash=create_intent,
        created_at=now,
        updated_at=now,
    )
    session.add(event)
    await session.flush()

    if initial_state == REF_AWAITING_CLIENT:
        await notifications.create_notification(
            session,
            principal_id=referral.client_user_id,
            notification_type=EXACT_CONSENT_REQUESTED,
            object_type=OBJ_REFERRAL,
            object_id=referral.id,
            status_code="referral_pending_client",
            dedup_key=f"referral_consent:{referral.id}:r{referral.revision}:{referral.client_user_id}",
        )

    return await _serialize_referral(
        session, referral, role="referring_lawyer", events=[event], replayed=False
    )


async def submit_draft_referral(
    session: AsyncSession,
    *,
    user_id: str,
    referral_id: str,
    expected_revision: int,
    operation_id: str,
) -> dict[str, Any]:
    """Move a draft referral into awaiting_client_approval and notify the client."""
    clean_op = _validate_operation_id(operation_id)
    referral = await session.scalar(
        select(MatterReferral)
        .where(MatterReferral.id == referral_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if referral is None:
        raise ReferralAccessError("referral is not accessible")
    referring_profile = await _can_act_for_profile(
        session, user_id, referral.referring_profile_id, PERM_CONNECT, lock=True
    )
    if referring_profile is None:
        raise ReferralAccessError("referral is not accessible")

    intent = hash_payload(
        {
            "action": "submit",
            "actor_user_id": user_id,
            "referral_id": referral.id,
            "expected_revision": expected_revision,
            "operation_id": clean_op,
        }
    )
    existing = await _find_event(session, referral.id, clean_op)
    if existing is not None:
        if existing.intent_hash != intent:
            raise ReferralConflictError("operation_id was used for a different intent")
        events = await _load_events(session, referral.id)
        return await _serialize_referral(
            session, referral, role="referring_lawyer", events=events, replayed=True
        )

    if referral.state != REF_DRAFT or referral.revision != expected_revision:
        raise ReferralConflictError("referral changed; refresh before submitting")

    await _require_accepted_connection(
        session, referral.referring_profile_id, referral.receiving_profile_id, lock=True
    )
    now = (await task_service.database_time(session)).astimezone(UTC)
    referral.state = REF_AWAITING_CLIENT
    referral.revision += 1
    referral.updated_at = now
    event = ReferralEvent(
        referral_id=referral.id,
        operation_id=clean_op,
        action="submit",
        from_state=REF_DRAFT,
        to_state=REF_AWAITING_CLIENT,
        actor_user_id=user_id,
        actor_kind="referring_lawyer",
        reason_code=None,
        package_hash=referral.package_hash,
        expected_revision=expected_revision,
        resulting_revision=referral.revision,
        intent_hash=intent,
        created_at=now,
        updated_at=now,
    )
    session.add(event)
    await session.flush()

    await notifications.create_notification(
        session,
        principal_id=referral.client_user_id,
        notification_type=EXACT_CONSENT_REQUESTED,
        object_type=OBJ_REFERRAL,
        object_id=referral.id,
        status_code="referral_pending_client",
        dedup_key=f"referral_consent:{referral.id}:r{referral.revision}:{referral.client_user_id}",
    )

    events = await _load_events(session, referral.id)
    return await _serialize_referral(
        session, referral, role="referring_lawyer", events=events, replayed=False
    )


_REFERABLE_SOURCES = ("consultation", "conversation", "direct_chat", "referral")
_MAX_REFERABLE_MATTERS = 100


def _clean_keys(raw: Any) -> set[str]:
    """Keep only well-formed fact keys from a stored list (JSON, list or CSV)."""
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                raw = json.loads(text)
            except ValueError:
                return set()
        else:
            raw = text.split(",")
    if not isinstance(raw, list):
        return set()
    return {
        key.strip()
        for key in raw
        if isinstance(key, str) and _SAFE_KEY_RE.match(key.strip())
    }


async def list_referable_matters(
    session: AsyncSession,
    *,
    user_id: str,
    referring_profile_id: str,
) -> dict[str, Any]:
    """Matters this profile may refer, described only by what it was already shown.

    A matter is referable on exactly the terms ``create_referral`` enforces: it is
    active and the referring profile already has an authorised link to it (a
    network thread, a delivered consultation request, an active direct-chat grant,
    or a referral it accepted). Nothing here comes from the client's private
    matter record: no client identity, no fact values, no candidate facts. The
    jurisdiction and topic appear only when a delivered consultation brief already
    disclosed them, and ``shared_fact_keys`` lists only
    keys this professional has already received (keys, never values). Choosing a
    matter grants nothing: the client still previews and approves the exact package.
    """
    profile = await _can_act_for_profile(session, user_id, referring_profile_id, PERM_CONNECT)
    if profile is None:
        raise ReferralAccessError("referring profile is not accessible")
    agent_id = profile.agent_id
    found: dict[str, dict[str, Any]] = {}

    def note(matter_id: str | None, source: str, at: Any, keys: AbstractSet[str] = frozenset(),
             jurisdiction: str | None = None, topic: str | None = None) -> None:
        if not matter_id:
            return
        entry = found.setdefault(matter_id, {
            "sources": set(), "last_activity_at": None, "keys": set(),
            "jurisdiction": None, "topic": None,
        })
        entry["sources"].add(source)
        entry["keys"] |= keys
        if at is not None and (entry["last_activity_at"] is None or at > entry["last_activity_at"]):
            entry["last_activity_at"] = at
        if jurisdiction and not entry["jurisdiction"]:
            entry["jurisdiction"] = jurisdiction
        if topic and not entry["topic"]:
            entry["topic"] = topic

    threads = (await session.execute(
        select(NetworkThread.matter_id, NetworkThread.updated_at)
        .where(NetworkThread.recipient_agent_id == agent_id, NetworkThread.matter_id.is_not(None))
    )).all()
    for matter_id, updated_at in threads:
        note(matter_id, "conversation", updated_at)
    # Keys a client's agent actually sent under a mandate (messages_used > 0).
    mandates = (await session.execute(
        select(AgentMandate.matter_id, AgentMandate.shareable_fact_keys)
        .where(
            AgentMandate.grantee_agent_id == agent_id,
            AgentMandate.matter_id.is_not(None),
            AgentMandate.messages_used > 0,
        )
    )).all()
    for matter_id, keys in mandates:
        if matter_id in found:
            found[matter_id]["keys"] |= _clean_keys(keys)

    inbox = (await session.execute(
        select(ConsultationInboxItem.matter_id, ConsultationInboxItem.delivered_at,
               ConsultationInboxItem.approved_payload)
        .where(ConsultationInboxItem.recipient_agent_id == agent_id)
    )).all()
    for item in inbox:
        payload = item.approved_payload if isinstance(item.approved_payload, dict) else {}
        note(item.matter_id, "consultation", item.delivered_at,
             _clean_keys(payload.get("fact_keys", [])),
             payload.get("jurisdiction"), payload.get("topic"))

    grants = (await session.execute(
        select(DirectChatGrant.matter_id, DirectChatGrant.updated_at,
               DirectChatGrant.permitted_fact_keys)
        .where(DirectChatGrant.recipient_agent_id == agent_id, DirectChatGrant.state == "active")
    )).all()
    for matter_id, updated_at, keys in grants:
        note(matter_id, "direct_chat", updated_at, _clean_keys(keys))

    accepted = (await session.execute(
        select(MatterReferral.matter_id, MatterReferral.decided_at, MatterReferral.approved_payload)
        .where(
            MatterReferral.receiving_profile_id == profile.id,
            MatterReferral.state == REF_ACCEPTED,
        )
    )).all()
    for referral in accepted:
        payload = referral.approved_payload if isinstance(referral.approved_payload, dict) else {}
        note(referral.matter_id, "referral", referral.decided_at,
             _clean_keys(payload.get("confirmed_fact_keys", [])))

    if not found:
        return {"matters": []}
    active = set((await session.execute(
        select(Inquiry.id).where(
            Inquiry.id.in_(list(found)),
            Inquiry.status != "deleted",
            Inquiry.deletion_generation == 0,
        )
    )).scalars())
    matters = [
        {
            "matter_id": matter_id,
            "sources": [s for s in _REFERABLE_SOURCES if s in entry["sources"]],
            "last_activity_at": (
                entry["last_activity_at"].astimezone(UTC).isoformat()
                if entry["last_activity_at"] is not None else None
            ),
            "jurisdiction": entry["jurisdiction"],
            "topic": entry["topic"],
            "shared_fact_keys": sorted(entry["keys"]),
        }
        for matter_id, entry in found.items()
        if matter_id in active
    ]
    matters.sort(key=lambda m: (m["last_activity_at"] or "", m["matter_id"]), reverse=True)
    return {"matters": matters[:_MAX_REFERABLE_MATTERS]}


async def _profiles_for_permission(
    session: AsyncSession, user_id: str, permission: str
) -> list[str]:
    agent_ids = await agents_user_can_act_for(session, user_id, permission)
    if not agent_ids:
        return []
    return list(
        (
            await session.execute(
                select(LawyerProfile.id).where(LawyerProfile.agent_id.in_(agent_ids))
            )
        ).scalars()
    )


async def list_referrals(
    session: AsyncSession,
    *,
    user_id: str,
    role: str = "all",
    state: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """List referrals visible to the caller across client, outgoing, and incoming roles."""
    if role not in {"all", "client", "outgoing", "incoming"} or not 1 <= limit <= 100:
        raise ReferralInputError("invalid referral list filter")

    client_views: list[dict[str, Any]] = []
    outgoing_views: list[dict[str, Any]] = []
    incoming_views: list[dict[str, Any]] = []

    if role in {"all", "client"}:
        stmt = (
            select(MatterReferral)
            .join(Inquiry, Inquiry.id == MatterReferral.matter_id)
            .where(
                MatterReferral.client_user_id == user_id,
                MatterReferral.state != REF_DRAFT,
                Inquiry.status != "deleted",
                Inquiry.deletion_generation == 0,
            )
        )
        if state is not None:
            stmt = stmt.where(MatterReferral.state == state)
        rows = list(
            (
                await session.execute(
                    stmt.order_by(
                        MatterReferral.created_at.desc(), MatterReferral.id.desc()
                    ).limit(limit)
                )
            ).scalars()
        )
        client_views = [
            await _serialize_referral(session, r, role="client") for r in rows
        ]

    if role in {"all", "outgoing"}:
        ref_profiles = await _profiles_for_permission(session, user_id, PERM_CONNECT)
        if ref_profiles:
            stmt = select(MatterReferral).where(
                MatterReferral.referring_profile_id.in_(ref_profiles)
            )
            if state is not None:
                stmt = stmt.where(MatterReferral.state == state)
            rows = list(
                (
                    await session.execute(
                        stmt.order_by(
                            MatterReferral.created_at.desc(), MatterReferral.id.desc()
                        ).limit(limit)
                    )
                ).scalars()
            )
            outgoing_views = [
                await _serialize_referral(session, r, role="referring_lawyer")
                for r in rows
            ]

    if role in {"all", "incoming"}:
        recv_profiles = await _profiles_for_permission(session, user_id, PERM_REVIEW)
        if recv_profiles:
            # Strict client-approval gate: receiving lawyers NEVER see unapproved referrals.
            stmt = select(MatterReferral).where(
                MatterReferral.receiving_profile_id.in_(recv_profiles),
                MatterReferral.client_approved_at.is_not(None),
                or_(
                    MatterReferral.state == REF_SENT,
                    MatterReferral.state == REF_ACCEPTED,
                    MatterReferral.state == REF_DECLINED,
                    MatterReferral.state == REF_WITHDRAWN,
                    MatterReferral.state == "expired",
                ),
            )
            if state is not None:
                stmt = stmt.where(MatterReferral.state == state)
            rows = list(
                (
                    await session.execute(
                        stmt.order_by(
                            MatterReferral.created_at.desc(), MatterReferral.id.desc()
                        ).limit(limit)
                    )
                ).scalars()
            )
            incoming_views = [
                await _serialize_referral(session, r, role="receiving_lawyer")
                for r in rows
            ]

    combined_by_id: dict[str, dict[str, Any]] = {}
    for bucket in (client_views, outgoing_views, incoming_views):
        for item in bucket:
            combined_by_id.setdefault(item["id"], item)
    combined = sorted(
        combined_by_id.values(),
        key=lambda item: (item["created_at"], item["id"]),
        reverse=True,
    )[:limit]

    return {
        "client_referrals": client_views,
        "outgoing_referrals": outgoing_views,
        "incoming_referrals": incoming_views,
        "referrals": combined,
    }


async def _resolve_viewer_role(
    session: AsyncSession, referral: MatterReferral, user_id: str
) -> str | None:
    if referral.client_user_id == user_id and referral.state != REF_DRAFT:
        matter = await _active_matter(session, referral.matter_id, lock=False)
        if matter is not None:
            return "client"
    if (
        await _can_act_for_profile(
            session, user_id, referral.referring_profile_id, PERM_CONNECT, lock=False
        )
        is not None
    ):
        return "referring_lawyer"
    if (
        referral.client_approved_at is not None
        and await _can_act_for_profile(
            session, user_id, referral.receiving_profile_id, PERM_REVIEW, lock=False
        )
        is not None
    ):
        return "receiving_lawyer"
    return None


async def get_referral(
    session: AsyncSession,
    *,
    user_id: str,
    referral_id: str,
) -> dict[str, Any]:
    """Return exact referral detail + append-only history, with strict 404 isolation."""
    referral = await session.get(MatterReferral, referral_id, populate_existing=True)
    if referral is None:
        raise ReferralAccessError("referral is not accessible")
    role = await _resolve_viewer_role(session, referral, user_id)
    if role is None:
        raise ReferralAccessError("referral is not accessible")
    events = await _load_events(session, referral.id)
    return await _serialize_referral(session, referral, role=role, events=events)


async def client_approve(
    session: AsyncSession,
    *,
    user_id: str,
    referral_id: str,
    package_hash: str,
    expected_revision: int,
    operation_id: str,
) -> dict[str, Any]:
    """Client explicitly approves the exact referral package bound to hash + revision."""
    clean_op = _validate_operation_id(operation_id)
    clean_hash = package_hash.strip()
    if len(clean_hash) != 64:
        raise ReferralInputError("package_hash must be a 64-character SHA-256 hex digest")

    referral = await session.scalar(
        select(MatterReferral)
        .where(MatterReferral.id == referral_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        referral is None
        or referral.client_user_id != user_id
        or referral.state == REF_DRAFT
    ):
        raise ReferralAccessError("referral is not accessible")

    matter = await _active_matter(session, referral.matter_id, lock=True)
    if matter is None or matter.owner_user_id != user_id:
        raise ReferralAccessError("referral is not accessible")

    intent = hash_payload(
        {
            "action": "client_approve",
            "actor_user_id": user_id,
            "referral_id": referral.id,
            "package_hash": clean_hash,
            "expected_revision": expected_revision,
            "operation_id": clean_op,
        }
    )
    existing = await _find_event(session, referral.id, clean_op)
    if existing is not None:
        if existing.intent_hash != intent:
            raise ReferralConflictError("operation_id was used for a different intent")
        events = await _load_events(session, referral.id)
        return await _serialize_referral(
            session, referral, role="client", events=events, replayed=True
        )

    if referral.state != REF_AWAITING_CLIENT:
        raise ReferralConflictError("referral is not awaiting client approval")
    if referral.revision != expected_revision:
        raise ReferralConflictError("referral revision changed; refresh before approving")
    if referral.package_hash != clean_hash:
        raise ReferralConflictError("package_hash does not match the current referral package")

    now = (await task_service.database_time(session)).astimezone(UTC)
    if referral.expires_at is not None and now > referral.expires_at:
        raise ReferralStaleError("referral has expired; request a fresh referral")

    # Recompute live package hash against current confirmed facts to reject drift.
    stored_keys = list(referral.approved_payload.get("confirmed_fact_keys", []))
    live_keys, live_facts = await _resolve_confirmed_facts(
        session,
        matter_id=matter.id,
        client_user_id=user_id,
        fact_keys=stored_keys,
    )
    live_hash = compute_package_hash(
        matter_id=matter.id,
        referring_profile_id=referral.referring_profile_id,
        receiving_profile_id=referral.receiving_profile_id,
        connection_id=referral.connection_id,
        confirmed_fact_keys=live_keys,
        confirmed_facts=live_facts,
        summary=str(referral.approved_payload.get("summary", "")),
        reason=str(referral.approved_payload.get("reason", "")),
    )
    if live_hash != referral.package_hash:
        raise ReferralStaleError(
            "confirmed facts changed since referral was prepared; a fresh referral is required"
        )

    # Re-verify accepted professional connection and receiving profile availability.
    await _require_accepted_connection(
        session, referral.referring_profile_id, referral.receiving_profile_id, lock=True
    )
    receiving_profile = await session.get(
        LawyerProfile, referral.receiving_profile_id, populate_existing=True
    )
    if receiving_profile is None or not await _profile_available(session, receiving_profile):
        raise ReferralConflictError("receiving professional is no longer available")

    referral.state = REF_SENT
    referral.revision += 1
    referral.client_approved_at = now
    referral.client_approved_by_user_id = user_id
    referral.sent_at = now
    referral.updated_at = now

    event = ReferralEvent(
        referral_id=referral.id,
        operation_id=clean_op,
        action="client_approve",
        from_state=REF_AWAITING_CLIENT,
        to_state=REF_SENT,
        actor_user_id=user_id,
        actor_kind="client",
        reason_code=None,
        package_hash=referral.package_hash,
        expected_revision=expected_revision,
        resulting_revision=referral.revision,
        intent_hash=intent,
        created_at=now,
        updated_at=now,
    )
    session.add(event)
    await session.flush()

    # Emit content-free in-app notification privately to receiving lawyer principals.
    await notifications.notify_agent_principals(
        session,
        agent_id=receiving_profile.agent_id,
        permission=PERM_REVIEW,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_REFERRAL,
        object_id=referral.id,
        status_code="referral_awaiting_lawyer",
        revision=referral.revision,
    )

    events = await _load_events(session, referral.id)
    return await _serialize_referral(
        session, referral, role="client", events=events, replayed=False
    )


async def client_decline(
    session: AsyncSession,
    *,
    user_id: str,
    referral_id: str,
    expected_revision: int,
    operation_id: str,
    reason_code: str = "client_declined",
) -> dict[str, Any]:
    """Client declines a proposed referral before delivery to the receiving lawyer."""
    clean_op = _validate_operation_id(operation_id)
    clean_reason = _validate_reason_code(reason_code)

    referral = await session.scalar(
        select(MatterReferral)
        .where(MatterReferral.id == referral_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        referral is None
        or referral.client_user_id != user_id
        or referral.state == REF_DRAFT
    ):
        raise ReferralAccessError("referral is not accessible")

    matter = await _active_matter(session, referral.matter_id, lock=False)
    if matter is None or matter.owner_user_id != user_id:
        raise ReferralAccessError("referral is not accessible")

    intent = hash_payload(
        {
            "action": "client_decline",
            "actor_user_id": user_id,
            "referral_id": referral.id,
            "expected_revision": expected_revision,
            "reason_code": clean_reason,
            "operation_id": clean_op,
        }
    )
    existing = await _find_event(session, referral.id, clean_op)
    if existing is not None:
        if existing.intent_hash != intent:
            raise ReferralConflictError("operation_id was used for a different intent")
        events = await _load_events(session, referral.id)
        return await _serialize_referral(
            session, referral, role="client", events=events, replayed=True
        )

    if referral.state != REF_AWAITING_CLIENT:
        raise ReferralConflictError("referral is not awaiting client approval")
    if referral.revision != expected_revision:
        raise ReferralConflictError("referral revision changed; refresh before declining")

    now = (await task_service.database_time(session)).astimezone(UTC)
    referral.state = REF_DECLINED
    referral.revision += 1
    referral.decided_at = now
    referral.decided_by_user_id = user_id
    referral.decision_reason_code = clean_reason
    referral.updated_at = now

    event = ReferralEvent(
        referral_id=referral.id,
        operation_id=clean_op,
        action="client_decline",
        from_state=REF_AWAITING_CLIENT,
        to_state=REF_DECLINED,
        actor_user_id=user_id,
        actor_kind="client",
        reason_code=clean_reason,
        package_hash=referral.package_hash,
        expected_revision=expected_revision,
        resulting_revision=referral.revision,
        intent_hash=intent,
        created_at=now,
        updated_at=now,
    )
    session.add(event)
    await session.flush()

    referring_profile = await session.get(
        LawyerProfile, referral.referring_profile_id, populate_existing=True
    )
    if referring_profile is not None:
        await notifications.notify_agent_principals(
            session,
            agent_id=referring_profile.agent_id,
            permission=PERM_CONNECT,
            notification_type=CONSULTATION_UPDATE,
            object_type=OBJ_REFERRAL,
            object_id=referral.id,
            status_code="referral_declined",
            revision=referral.revision,
        )

    events = await _load_events(session, referral.id)
    return await _serialize_referral(
        session, referral, role="client", events=events, replayed=False
    )


async def decide_referral(
    session: AsyncSession,
    *,
    user_id: str,
    referral_id: str,
    decision: str,
    expected_revision: int,
    expected_hash: str,
    reason_code: str,
    operation_id: str,
) -> dict[str, Any]:
    """Receiving lawyer accepts or declines a client-approved referral."""
    if decision not in {"accept", "decline"}:
        raise ReferralInputError("decision must be accept or decline")
    clean_op = _validate_operation_id(operation_id)
    clean_reason = _validate_reason_code(reason_code)
    clean_hash = expected_hash.strip()
    if len(clean_hash) != 64:
        raise ReferralInputError("expected_hash must be a 64-character SHA-256 hex digest")

    referral = await session.scalar(
        select(MatterReferral)
        .where(MatterReferral.id == referral_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    # Strict client-approval gate & 404 isolation: receiving lawyer gets 404 until approved.
    if (
        referral is None
        or referral.client_approved_at is None
        or referral.client_user_id == user_id
    ):
        raise ReferralAccessError("referral is not accessible")

    receiving_profile = await _can_act_for_profile(
        session, user_id, referral.receiving_profile_id, PERM_REVIEW, lock=True
    )
    if receiving_profile is None:
        raise ReferralAccessError("referral is not accessible")

    intent = hash_payload(
        {
            "action": decision,
            "actor_user_id": user_id,
            "referral_id": referral.id,
            "expected_revision": expected_revision,
            "expected_hash": clean_hash,
            "reason_code": clean_reason,
            "operation_id": clean_op,
        }
    )
    existing = await _find_event(session, referral.id, clean_op)
    if existing is not None:
        if existing.intent_hash != intent:
            raise ReferralConflictError("operation_id was used for a different intent")
        events = await _load_events(session, referral.id)
        return await _serialize_referral(
            session, referral, role="receiving_lawyer", events=events, replayed=True
        )

    if referral.state != REF_SENT:
        raise ReferralConflictError("referral is not awaiting a receiving lawyer decision")
    if referral.revision != expected_revision:
        raise ReferralConflictError("referral revision changed; refresh before deciding")
    if referral.package_hash != clean_hash:
        raise ReferralConflictError("expected_hash does not match the approved package")

    now = (await task_service.database_time(session)).astimezone(UTC)
    if referral.expires_at is not None and now > referral.expires_at:
        raise ReferralStaleError("referral has expired")

    new_state = REF_ACCEPTED if decision == "accept" else REF_DECLINED
    referral.state = new_state
    referral.revision += 1
    referral.decided_at = now
    referral.decided_by_user_id = user_id
    referral.decision_reason_code = clean_reason
    referral.updated_at = now

    event = ReferralEvent(
        referral_id=referral.id,
        operation_id=clean_op,
        action=decision,
        from_state=REF_SENT,
        to_state=new_state,
        actor_user_id=user_id,
        actor_kind="receiving_lawyer",
        reason_code=clean_reason,
        package_hash=referral.package_hash,
        expected_revision=expected_revision,
        resulting_revision=referral.revision,
        intent_hash=intent,
        created_at=now,
        updated_at=now,
    )
    session.add(event)
    await session.flush()

    decision_status = "referral_accepted" if decision == "accept" else "referral_declined"
    await notifications.create_notification(
        session,
        principal_id=referral.client_user_id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_REFERRAL,
        object_id=referral.id,
        status_code=decision_status,
        dedup_key=f"referral_decided:{referral.id}:r{referral.revision}:{referral.client_user_id}",
    )
    referring_profile = await session.get(
        LawyerProfile, referral.referring_profile_id, populate_existing=True
    )
    if referring_profile is not None:
        await notifications.notify_agent_principals(
            session,
            agent_id=referring_profile.agent_id,
            permission=PERM_CONNECT,
            notification_type=CONSULTATION_UPDATE,
            object_type=OBJ_REFERRAL,
            object_id=referral.id,
            status_code=decision_status,
            revision=referral.revision,
        )

    events = await _load_events(session, referral.id)
    return await _serialize_referral(
        session, referral, role="receiving_lawyer", events=events, replayed=False
    )


async def withdraw_referral(
    session: AsyncSession,
    *,
    user_id: str,
    referral_id: str,
    expected_revision: int,
    operation_id: str,
    reason_code: str = "withdrawn",
) -> dict[str, Any]:
    """Client or referring lawyer withdraws a referral before receiving lawyer decision."""
    clean_op = _validate_operation_id(operation_id)
    clean_reason = _validate_reason_code(reason_code)

    referral = await session.scalar(
        select(MatterReferral)
        .where(MatterReferral.id == referral_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if referral is None:
        raise ReferralAccessError("referral is not accessible")

    actor_kind: str
    viewer_role: str
    if referral.client_user_id == user_id and referral.state != REF_DRAFT:
        matter = await _active_matter(session, referral.matter_id, lock=False)
        if matter is None:
            raise ReferralAccessError("referral is not accessible")
        actor_kind = "client"
        viewer_role = "client"
    elif (
        await _can_act_for_profile(
            session, user_id, referral.referring_profile_id, PERM_CONNECT, lock=True
        )
        is not None
    ):
        actor_kind = "referring_lawyer"
        viewer_role = "referring_lawyer"
    else:
        raise ReferralAccessError("referral is not accessible")

    intent = hash_payload(
        {
            "action": "withdraw",
            "actor_user_id": user_id,
            "actor_kind": actor_kind,
            "referral_id": referral.id,
            "expected_revision": expected_revision,
            "reason_code": clean_reason,
            "operation_id": clean_op,
        }
    )
    existing = await _find_event(session, referral.id, clean_op)
    if existing is not None:
        if existing.intent_hash != intent:
            raise ReferralConflictError("operation_id was used for a different intent")
        events = await _load_events(session, referral.id)
        return await _serialize_referral(
            session, referral, role=viewer_role, events=events, replayed=True
        )

    if referral.state not in _WITHDRAWABLE_STATES:
        raise ReferralConflictError("referral cannot be withdrawn after a decision")
    if referral.revision != expected_revision:
        raise ReferralConflictError("referral revision changed; refresh before withdrawing")

    now = (await task_service.database_time(session)).astimezone(UTC)
    from_state = referral.state
    referral.state = REF_WITHDRAWN
    referral.revision += 1
    referral.withdrawn_at = now
    referral.withdrawn_by_user_id = user_id
    referral.decision_reason_code = clean_reason
    referral.updated_at = now

    event = ReferralEvent(
        referral_id=referral.id,
        operation_id=clean_op,
        action="withdraw",
        from_state=from_state,
        to_state=REF_WITHDRAWN,
        actor_user_id=user_id,
        actor_kind=actor_kind,
        reason_code=clean_reason,
        package_hash=referral.package_hash,
        expected_revision=expected_revision,
        resulting_revision=referral.revision,
        intent_hash=intent,
        created_at=now,
        updated_at=now,
    )
    session.add(event)
    await session.flush()

    if actor_kind == "client":
        referring_profile = await session.get(
            LawyerProfile, referral.referring_profile_id, populate_existing=True
        )
        if referring_profile is not None:
            await notifications.notify_agent_principals(
                session,
                agent_id=referring_profile.agent_id,
                permission=PERM_CONNECT,
                notification_type=CONSULTATION_UPDATE,
                object_type=OBJ_REFERRAL,
                object_id=referral.id,
                status_code="referral_withdrawn",
                revision=referral.revision,
            )
    elif from_state != REF_DRAFT:
        await notifications.create_notification(
            session,
            principal_id=referral.client_user_id,
            notification_type=CONSULTATION_UPDATE,
            object_type=OBJ_REFERRAL,
            object_id=referral.id,
            status_code="referral_withdrawn",
            revision=referral.revision,
        )
    if referral.client_approved_at is not None:
        receiving_profile = await session.get(
            LawyerProfile, referral.receiving_profile_id, populate_existing=True
        )
        if receiving_profile is not None:
            await notifications.notify_agent_principals(
                session,
                agent_id=receiving_profile.agent_id,
                permission=PERM_REVIEW,
                notification_type=CONSULTATION_UPDATE,
                object_type=OBJ_REFERRAL,
                object_id=referral.id,
                status_code="referral_withdrawn",
                revision=referral.revision,
            )

    events = await _load_events(session, referral.id)
    return await _serialize_referral(
        session, referral, role=viewer_role, events=events, replayed=False
    )
