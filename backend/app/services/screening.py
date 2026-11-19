"""Recipient-specific human conflict screening and the substantive-access gate
(R24, docs/11 section 3, task 8.10).

Rules enforced here, in application code:
- A screening binds ONE recipient agent and ONE matter. The client approves the
  exact minimal party package (names and roles) for SCREENING ONLY; that consent is
  its own row and is never a substantive disclosure mandate.
- Only a human holding PERM_SCREEN for the recipient can record `cleared`,
  `conflict` or `needs_information`. No model, timeout, confidence score or sweeper
  can clear: the sweeper only ever writes `expired`.
- Expiry and revocation apply the moment they happen: the gate re-reads the row and
  compares `expires_at` with database time on every check, whatever the stored state.
- Substantive access needs BOTH a current `cleared` screening for the latest package
  AND a separate active client disclosure mandate that names the recipient. Either
  alone is refused.
- Party names are stored only in `ConflictScreening.package`. Events, errors and
  logs carry codes and ids, never names.
Services flush(); callers commit.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity
from app.models.inquiry import Inquiry
from app.models.network import AgentMessage, NetworkThread
from app.models.screening import (
    ACTIVE,
    CLEARED,
    CONFLICT,
    EXPIRED,
    IN_REVIEW,
    NEEDS_INFORMATION,
    NOT_STARTED,
    REQUESTED,
    TRANSITIONS,
    WITHDRAWN,
    ConflictScreening,
    ScreeningConsent,
    ScreeningEvent,
)
from app.services import task_service
from app.services.authority import PERM_SCREEN, agents_user_can_act_for, can_act_for_agent
from app.services.durable_step import hash_payload
from app.services.inquiry_service import OwnershipError as MatterOwnershipError
from app.services.inquiry_service import _load_owned

REQUEST_TTL = timedelta(days=14)
DEFAULT_CLEARANCE_DAYS = 30
MAX_CLEARANCE_DAYS = 180
MAX_PARTIES = 20
PARTY_ROLES = ("client", "counterparty", "related_entity")
DECISIONS = ("start_review", "clear", "conflict", "needs_information")
CLEAR_REASONS = frozenset({"no_conflict_found"})
CONFLICT_REASONS = frozenset({"conflict_identified", "cannot_act"})
INFO_REASONS = frozenset({"need_party_identifiers", "need_entity_relationships",
                          "need_role_clarification"})
PURPOSE = "conflict_screening_only"


class ScreeningError(RuntimeError):
    """Base for screening failures. Messages never contain party data."""


class ScreeningAccessError(ScreeningError):
    """Not found or not permitted; callers answer 404 so nothing is enumerable."""


class ScreeningInputError(ScreeningError):
    """The package or request is invalid."""


class ScreeningStale(ScreeningError):
    """The approved package no longer matches; preview and approve again."""


class IllegalTransition(ScreeningError):
    """The state machine does not allow this move."""


class ScreeningConflict(ScreeningError):
    """Revision or idempotency mismatch."""


@dataclass(frozen=True)
class Package:
    matter_id: str
    recipient_agent_id: str
    purpose: str
    parties: tuple[tuple[str, str], ...]
    package_hash: str

    def shared(self) -> dict[str, Any]:
        return {"purpose": self.purpose, "consent_scope": PURPOSE,
                "parties": [{"name": n, "role": r} for r, n in self.parties]}


@dataclass(frozen=True)
class SubstantiveAccess:
    allowed: bool
    screening_ok: bool
    consent_ok: bool


def _clean_name(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def build_package(
    *, matter: Inquiry, recipient_agent_id: str, parties: list[dict[str, str]],
) -> Package:
    if not 1 <= len(parties) <= MAX_PARTIES:
        raise ScreeningInputError(f"provide between 1 and {MAX_PARTIES} parties")
    seen: set[tuple[str, str]] = set()
    for p in parties:
        role, name = p.get("role", ""), _clean_name(p.get("name", ""))
        if role not in PARTY_ROLES or not 1 <= len(name) <= 200:
            raise ScreeningInputError("each party needs a name (1-200 characters) and a valid role")
        seen.add((role, name))
    ordered = tuple(sorted(seen, key=lambda t: (t[0], t[1].casefold())))
    purpose = (matter.topic or "").strip()[:128]
    digest = hash_payload({"matter": matter.id, "recipient": recipient_agent_id,
                           "purpose": purpose, "parties": [list(t) for t in ordered]})
    return Package(matter.id, recipient_agent_id, purpose, ordered, digest)


async def _matter(session: AsyncSession, matter_id: str, user_id: str, *, lock: bool) -> Inquiry:
    try:
        return await _load_owned(session, matter_id, user_id, lock=lock)
    except MatterOwnershipError as exc:
        raise ScreeningAccessError("not accessible") from exc


async def _recipient(session: AsyncSession, agent_id: str) -> dict[str, Any]:
    from app.services.mandate_service import PreviewError, _resolve_recipient

    try:
        view = await _resolve_recipient(session, agent_id)
    except PreviewError as exc:
        raise ScreeningInputError("recipient is not a verified professional agent") from exc
    return {"agent_id": view.agent_id, "display_name": view.display_name,
            "accountable_principal": view.owner_display_name, "agent_type": view.agent_type}


async def preview(
    session: AsyncSession, *, user_id: str, matter_id: str, recipient_agent_id: str,
    parties: list[dict[str, str]],
) -> dict[str, Any]:
    """Exactly what would be shared. Persists nothing and sends nothing."""
    matter = await _matter(session, matter_id, user_id, lock=False)
    package = build_package(matter=matter, recipient_agent_id=recipient_agent_id,
                            parties=parties)
    recipient = await _recipient(session, recipient_agent_id)
    return {"recipient": recipient, "shared": package.shared(),
            "package_hash": package.package_hash,
            "excluded": ["narrative", "documents", "facts", "contract text"],
            "note": "Shared only so the recipient can check for conflicts. It does not "
                    "authorise any other disclosure."}


# ------------------------------------------------------------------ transitions


def _intent(**fields: Any) -> str:
    return hash_payload(fields)


async def _transition(
    session: AsyncSession, s: ConflictScreening, to_state: str, *, actor_user_id: str | None,
    actor_kind: str, reason_code: str | None, operation_id: str, intent_hash: str,
    now: datetime,
) -> None:
    if to_state not in TRANSITIONS.get(s.state, frozenset()):
        raise IllegalTransition(f"cannot move a screening from {s.state} to {to_state}")
    if to_state == CLEARED and (actor_kind != "screener" or actor_user_id is None):
        raise IllegalTransition("only a human screener can clear a screening")
    from_state = s.state
    s.state = to_state
    s.revision += 1
    s.reason_code = reason_code
    if actor_kind == "screener":
        s.decided_by_user_id, s.decided_at = actor_user_id, now
    session.add(ScreeningEvent(
        screening_id=s.id, operation_id=operation_id, from_state=from_state, to_state=to_state,
        actor_user_id=actor_user_id, actor_kind=actor_kind, reason_code=reason_code,
        resulting_revision=s.revision, intent_hash=intent_hash))
    await session.flush()


async def _revoke_consent(session: AsyncSession, s: ConflictScreening, now: datetime) -> None:
    consent = await session.get(ScreeningConsent, s.consent_id) if s.consent_id else None
    if consent is not None and consent.revoked_at is None:
        consent.revoked_at = now


async def _load(session: AsyncSession, screening_id: str, *, lock: bool) -> ConflictScreening:
    stmt = select(ConflictScreening).where(ConflictScreening.id == screening_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    s = (await session.execute(stmt)).scalar_one_or_none()
    if s is None:
        raise ScreeningAccessError("not accessible")
    return s


async def _lapse_if_due(session: AsyncSession, s: ConflictScreening, now: datetime) -> bool:
    if s.state in ACTIVE and s.expires_at is not None and s.expires_at <= now:
        await _transition(session, s, EXPIRED, actor_user_id=None, actor_kind="system",
                          reason_code="expired", operation_id=f"expire:{s.revision}",
                          intent_hash=_intent(action="expire", revision=s.revision), now=now)
        await _revoke_consent(session, s, now)
        return True
    return False


async def request_screening(
    session: AsyncSession, *, user_id: str, matter_id: str, recipient_agent_id: str,
    client_request_id: str, package_hash: str, parties: list[dict[str, str]],
) -> tuple[ConflictScreening, bool]:
    """Record the client's explicit approval of the previewed package. Idempotent.
    Returns (screening, replayed)."""
    if not 1 <= len(client_request_id) <= 64:
        raise ScreeningInputError("client_request_id must be 1-64 characters")
    matter = await _matter(session, matter_id, user_id, lock=True)
    package = build_package(matter=matter, recipient_agent_id=recipient_agent_id,
                            parties=parties)
    if package.package_hash != package_hash:
        raise ScreeningStale("the package changed since it was previewed")
    await _recipient(session, recipient_agent_id)
    now = await task_service.database_time(session)
    existing = (await session.execute(select(ConflictScreening).where(
        ConflictScreening.owner_user_id == user_id,
        ConflictScreening.client_request_id == client_request_id))).scalar_one_or_none()
    if existing is not None:
        if (existing.package_hash != package.package_hash
                or existing.recipient_agent_id != recipient_agent_id
                or existing.matter_id != matter_id):
            raise ScreeningConflict("this request id was used for a different package")
        return existing, True
    others = list((await session.execute(select(ConflictScreening).where(
        ConflictScreening.matter_id == matter_id,
        ConflictScreening.recipient_agent_id == recipient_agent_id,
        ConflictScreening.state.in_(ACTIVE)).with_for_update())).scalars())
    for other in others:
        if await _lapse_if_due(session, other, now):
            continue
        if other.package_hash == package.package_hash:
            return other, True
    for other in others:
        if other.state in ACTIVE:
            # Parties changed: the earlier decision no longer covers this package.
            await _transition(
                session, other, WITHDRAWN, actor_user_id=user_id, actor_kind="client",
                reason_code="superseded_by_change", operation_id=f"supersede:{client_request_id}",
                intent_hash=_intent(action="supersede", by=package.package_hash), now=now)
            await _revoke_consent(session, other, now)
    s = ConflictScreening(
        matter_id=matter_id, owner_user_id=user_id, recipient_agent_id=recipient_agent_id,
        client_request_id=client_request_id, state=NOT_STARTED,
        package={"purpose": package.purpose, "parties": [list(t) for t in package.parties]},
        package_hash=package.package_hash, expires_at=now + REQUEST_TTL)
    session.add(s)
    await session.flush()
    consent = ScreeningConsent(screening_id=s.id, grantor_user_id=user_id,
                               recipient_agent_id=recipient_agent_id,
                               package_hash=package.package_hash)
    session.add(consent)
    await session.flush()
    s.consent_id = consent.id
    await _transition(session, s, REQUESTED, actor_user_id=user_id, actor_kind="client",
                      reason_code=None, operation_id="request",
                      intent_hash=_intent(action="request", hash=package.package_hash), now=now)
    from app.models.notification import OBJ_SCREENING, SCREENING_REQUESTED
    from app.services import notifications

    await notifications.notify_agent_principals(
        session,
        agent_id=recipient_agent_id,
        permission=PERM_SCREEN,
        notification_type=SCREENING_REQUESTED,
        object_type=OBJ_SCREENING,
        object_id=s.id,
        status_code="screening_requested",
        revision=s.revision,
    )
    return s, False


async def withdraw(
    session: AsyncSession, *, user_id: str, screening_id: str, operation_id: str,
) -> ConflictScreening:
    """Client revocation: applies immediately, including to a cleared screening."""
    s = await _load(session, screening_id, lock=True)
    if s.owner_user_id != user_id:
        raise ScreeningAccessError("not accessible")
    intent = _intent(action="withdraw")
    prior = await _replayed(session, s, operation_id, intent)
    if prior:
        return s
    now = await task_service.database_time(session)
    if await _lapse_if_due(session, s, now):
        return s
    await _transition(session, s, WITHDRAWN, actor_user_id=user_id, actor_kind="client",
                      reason_code="client_withdrew", operation_id=operation_id,
                      intent_hash=intent, now=now)
    await _revoke_consent(session, s, now)
    return s


async def _replayed(
    session: AsyncSession, s: ConflictScreening, operation_id: str, intent: str,
) -> bool:
    event = (await session.execute(select(ScreeningEvent).where(
        ScreeningEvent.screening_id == s.id,
        ScreeningEvent.operation_id == operation_id))).scalar_one_or_none()
    if event is None:
        return False
    if event.intent_hash != intent:
        raise ScreeningConflict("operation id was used for a different decision")
    return True


async def _screener_screening(
    session: AsyncSession, user_id: str, screening_id: str, *, lock: bool,
) -> ConflictScreening:
    s = await _load(session, screening_id, lock=lock)
    agent = await session.get(AgentIdentity, s.recipient_agent_id)
    if agent is None or not await can_act_for_agent(session, user_id, agent, PERM_SCREEN,
                                                    lock=lock):
        raise ScreeningAccessError("not accessible")
    return s


async def decide(
    session: AsyncSession, *, user_id: str, screening_id: str, decision: str,
    operation_id: str, expected_revision: int, reason_code: str | None = None,
    valid_days: int | None = None,
) -> ConflictScreening:
    """A human screener's decision. Idempotent on operation_id; guarded by revision."""
    if decision not in DECISIONS or not 1 <= len(operation_id) <= 128:
        raise ScreeningInputError("invalid decision")
    if decision == "clear":
        days = DEFAULT_CLEARANCE_DAYS if valid_days is None else valid_days
        if not 1 <= days <= MAX_CLEARANCE_DAYS or reason_code not in CLEAR_REASONS:
            raise ScreeningInputError("a clearance needs a reason code and 1-180 valid days")
    else:
        days = 0
        allowed = {"conflict": CONFLICT_REASONS, "needs_information": INFO_REASONS,
                   "start_review": frozenset({None})}[decision]
        if reason_code not in allowed:
            raise ScreeningInputError("invalid reason code for this decision")
    s = await _screener_screening(session, user_id, screening_id, lock=True)
    intent = _intent(action=decision, reason=reason_code, days=days, rev=expected_revision)
    if await _replayed(session, s, operation_id, intent):
        return s
    now = await task_service.database_time(session)
    if await _lapse_if_due(session, s, now):
        raise IllegalTransition("the screening has expired")
    if s.revision != expected_revision:
        raise ScreeningConflict("the screening changed; reload before deciding")
    target = {"start_review": IN_REVIEW, "clear": CLEARED, "conflict": CONFLICT,
              "needs_information": NEEDS_INFORMATION}[decision]
    if target == CLEARED:
        s.expires_at = now + timedelta(days=days)
    await _transition(session, s, target, actor_user_id=user_id, actor_kind="screener",
                      reason_code=reason_code, operation_id=operation_id, intent_hash=intent,
                      now=now)
    if target in (CONFLICT, NEEDS_INFORMATION):
        await _revoke_consent(session, s, now)
    if target in (CLEARED, CONFLICT, NEEDS_INFORMATION):
        from app.models.notification import OBJ_SCREENING, SCREENING_UPDATED
        from app.services import notifications

        status_code = "screening_unavailable" if target == CONFLICT else f"screening_{target}"
        await notifications.create_notification(
            session,
            principal_id=s.owner_user_id,
            notification_type=SCREENING_UPDATED,
            object_type=OBJ_SCREENING,
            object_id=s.id,
            status_code=status_code,
            revision=s.revision,
        )
    return s


async def expire_due(session: AsyncSession, *, limit: int = 200) -> int:
    """Persist lapsed screenings as `expired`. This path can never clear anything."""
    now = await task_service.database_time(session)
    rows = list((await session.execute(select(ConflictScreening).where(
        ConflictScreening.state.in_(ACTIVE), ConflictScreening.expires_at <= now,
    ).limit(limit).with_for_update(skip_locked=True))).scalars())
    count = 0
    for s in rows:
        count += int(await _lapse_if_due(session, s, now))
    return count


# ------------------------------------------------------------------------ views


def client_status(s: ConflictScreening, now: datetime) -> str:
    """The status the client sees. A conflict is reported neutrally."""
    if s.state in ACTIVE and s.expires_at is not None and s.expires_at <= now:
        return EXPIRED
    return "unavailable" if s.state == CONFLICT else s.state


async def client_view(session: AsyncSession, *, user_id: str, screening_id: str) -> dict[str, Any]:
    s = await _load(session, screening_id, lock=False)
    if s.owner_user_id != user_id:
        raise ScreeningAccessError("not accessible")
    now = await task_service.database_time(session)
    return {"id": s.id, "matter_id": s.matter_id, "recipient_agent_id": s.recipient_agent_id,
            "status": client_status(s, now), "revision": s.revision,
            "expires_at": s.expires_at.isoformat() if s.expires_at else None,
            "needs": s.reason_code if s.state == NEEDS_INFORMATION else None,
            "package_hash": s.package_hash}


async def screener_view(
    session: AsyncSession, *, user_id: str, screening_id: str,
) -> dict[str, Any]:
    s = await _screener_screening(session, user_id, screening_id, lock=False)
    now = await task_service.database_time(session)
    return {"id": s.id, "recipient_agent_id": s.recipient_agent_id, "state": s.state,
            "effective_state": EXPIRED if (s.state in ACTIVE and s.expires_at
                                           and s.expires_at <= now) else s.state,
            "revision": s.revision, "package": s.package, "package_hash": s.package_hash,
            "expires_at": s.expires_at.isoformat() if s.expires_at else None,
            "reason_code": s.reason_code}


async def inbox(
    session: AsyncSession, *, user_id: str, limit: int = 50,
) -> list[dict[str, Any]]:
    """Open screenings addressed to agents this user may screen for. No party data."""
    agent_ids = await agents_user_can_act_for(session, user_id, PERM_SCREEN)
    if not agent_ids:
        return []
    now = await task_service.database_time(session)
    rows = (await session.execute(select(ConflictScreening).where(
        ConflictScreening.recipient_agent_id.in_(agent_ids),
        ConflictScreening.state.in_((REQUESTED, IN_REVIEW, NEEDS_INFORMATION)),
        ConflictScreening.expires_at > now,
    ).order_by(ConflictScreening.created_at, ConflictScreening.id).limit(limit))).scalars()
    return [{"id": s.id, "recipient_agent_id": s.recipient_agent_id, "state": s.state,
             "revision": s.revision, "party_count": len(s.package.get("parties", [])),
             "requested_at": s.created_at.isoformat(),
             "expires_at": s.expires_at.isoformat() if s.expires_at else None} for s in rows]


# ------------------------------------------------------------------------- gate


async def _screening_ok(
    session: AsyncSession, matter_id: str, recipient_agent_id: str, now: datetime,
) -> bool:
    latest = (
        await session.execute(
            select(ConflictScreening)
            .where(
                ConflictScreening.matter_id == matter_id,
                ConflictScreening.recipient_agent_id == recipient_agent_id,
            )
            .order_by(ConflictScreening.created_at.desc(), ConflictScreening.id.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if (latest is None or latest.state != CLEARED or latest.expires_at is None
            or latest.expires_at <= now or latest.decided_by_user_id is None):
        return False
    consent = (
        await session.get(ScreeningConsent, latest.consent_id, populate_existing=True)
        if latest.consent_id
        else None
    )
    if consent is None or consent.revoked_at is not None:
        return False
    agent = await session.get(AgentIdentity, recipient_agent_id, populate_existing=True)
    return agent is not None and agent.status == "active"


async def substantive_access(
    session: AsyncSession, *, matter_id: str | None, recipient_agent_id: str,
    origin_id: str | None = None, scope: str | None = None,
) -> SubstantiveAccess:
    """Both a current cleared screening AND a separate client disclosure consent."""
    if not matter_id:
        return SubstantiveAccess(False, False, False)
    now = await task_service.database_time(session)
    screening = await _screening_ok(session, matter_id, recipient_agent_id, now)
    from app.services import disclosures

    origin = await session.get(AgentMessage, origin_id) if origin_id else None
    thread = await session.get(NetworkThread, origin.thread_id) if origin else None
    consent = bool(
        origin
        and thread
        and thread.matter_id == matter_id
        and origin.recipient_agent_id == recipient_agent_id
        and await disclosures.permits(session, origin, scope)
    )
    return SubstantiveAccess(screening and consent, screening, consent)
