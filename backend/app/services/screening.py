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
    ScreeningRead,
    SubstantiveConsent,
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


@dataclass(frozen=True)
class AttemptedAccess:
    """Exact attempted protected read, model call, reply, delivery, or export (Req 12)."""

    matter_id: str | None
    recipient_agent_id: str | None
    purpose: str | None = None
    fields: frozenset[str] = frozenset()
    fact_keys: frozenset[str] = frozenset()
    file_ids: frozenset[str] = frozenset()
    excerpt_ids: frozenset[str] = frozenset()
    package_hash: str | None = None
    package_revision: int | None = None
    scope: str | None = None
    origin_id: str | None = None
    require_purpose: bool = False
    require_package_revision: bool = False


@dataclass(frozen=True)
class GateDecision:
    """Authoritative result of the exact substantive-access Gate (Req 12.1-12.7)."""

    allowed: bool
    screening_ok: bool
    consent_ok: bool
    screening_id: str | None = None
    screening_revision: int | None = None
    consent_id: str | None = None
    consent_revision: int | None = None
    reasons: tuple[str, ...] = ()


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
    permitted_purpose: str | None = None,
    permitted_roles: list[str] | None = None,
    permitted_field_classes: list[str] | None = None,
    files_allowed: bool | None = None,
) -> ConflictScreening:
    """A human screener's decision. Idempotent on operation_id; guarded by revision."""
    if decision not in DECISIONS or not 1 <= len(operation_id) <= 128:
        raise ScreeningInputError("invalid decision")
    clean_purpose = permitted_purpose.strip()[:128] if permitted_purpose else None
    clean_roles = (
        sorted({r.strip()[:64] for r in permitted_roles if r.strip()})
        if permitted_roles is not None
        else None
    )
    clean_fields = (
        sorted({f.strip()[:64] for f in permitted_field_classes if f.strip()})
        if permitted_field_classes is not None
        else None
    )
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
    # Task 4.2: requesting client may never decide their own screening, even if
    # they hold screening authority on the recipient.
    if s.owner_user_id == user_id:
        raise ScreeningAccessError("not accessible")
    intent = _intent(
        action=decision, reason=reason_code, days=days, rev=expected_revision,
        permitted_purpose=clean_purpose, permitted_roles=clean_roles,
        permitted_field_classes=clean_fields, files_allowed=files_allowed,
    )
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
        s.permitted_purpose = clean_purpose
        s.permitted_roles = clean_roles
        s.permitted_field_classes = clean_fields
        s.files_allowed = files_allowed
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
    if target == CLEARED:
        from app.services import held_requests

        await held_requests.emit_held_release_intents(
            session,
            matter_id=s.matter_id,
            recipient_agent_id=s.recipient_agent_id,
            reason="screening_cleared",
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
            "package_hash": s.package_hash,
            # What the firm's clearance allows, so the person's later steps can match it.
            "permitted_purpose": s.permitted_purpose if s.state == CLEARED else None,
            "files_allowed": s.files_allowed if s.state == CLEARED else None}


async def screener_view(
    session: AsyncSession, *, user_id: str, screening_id: str,
) -> dict[str, Any]:
    s = await _screener_screening(session, user_id, screening_id, lock=False)
    now = await task_service.database_time(session)
    # Task 4.4: record every Screener read of the screening package (ids only, no party names).
    session.add(
        ScreeningRead(
            screening_id=s.id,
            reader_user_id=user_id,
            recipient_agent_id=s.recipient_agent_id,
            screening_revision=s.revision,
        )
    )
    await session.flush()
    return {"id": s.id, "recipient_agent_id": s.recipient_agent_id, "state": s.state,
            "effective_state": EXPIRED if (s.state in ACTIVE and s.expires_at
                                           and s.expires_at <= now) else s.state,
            "revision": s.revision, "package": s.package, "package_hash": s.package_hash,
            "expires_at": s.expires_at.isoformat() if s.expires_at else None,
            "reason_code": s.reason_code,
            "permitted_purpose": s.permitted_purpose,
            "permitted_roles": s.permitted_roles,
            "permitted_field_classes": s.permitted_field_classes,
            "files_allowed": s.files_allowed}


async def inbox(
    session: AsyncSession, *, user_id: str, limit: int = 50,
) -> list[dict[str, Any]]:
    """Open screenings addressed to agents this user may screen for. No party data.

    A member's own requests are left out: decide() refuses them, so a colleague
    must screen those."""
    agent_ids = await agents_user_can_act_for(session, user_id, PERM_SCREEN)
    if not agent_ids:
        return []
    now = await task_service.database_time(session)
    rows = (await session.execute(select(ConflictScreening).where(
        ConflictScreening.recipient_agent_id.in_(agent_ids),
        ConflictScreening.owner_user_id != user_id,
        ConflictScreening.state.in_((REQUESTED, IN_REVIEW, NEEDS_INFORMATION)),
        ConflictScreening.expires_at > now,
    ).order_by(ConflictScreening.created_at, ConflictScreening.id).limit(limit))).scalars()
    return [{"id": s.id, "recipient_agent_id": s.recipient_agent_id, "state": s.state,
             "revision": s.revision, "party_count": len(s.package.get("parties", [])),
             "requested_at": s.created_at.isoformat(),
             "expires_at": s.expires_at.isoformat() if s.expires_at else None} for s in rows]


# -------------------------------------------------------- substantive consent


def _consent_package_hash(
    *,
    matter_id: str,
    recipient_agent_id: str,
    screening_id: str,
    screening_revision: int,
    purpose: str,
    permitted_fields: list[str],
    fact_keys: list[str],
    file_ids: list[str],
    excerpt_ids: list[str],
    package_revision: int,
    reply_scope: str | None,
) -> str:
    return hash_payload(
        {
            "matter_id": matter_id,
            "recipient_agent_id": recipient_agent_id,
            "screening_id": screening_id,
            "screening_revision": screening_revision,
            "purpose": purpose,
            "permitted_fields": sorted(set(permitted_fields)),
            "fact_keys": sorted(set(fact_keys)),
            "file_ids": sorted(set(file_ids)),
            "excerpt_ids": sorted(set(excerpt_ids)),
            "package_revision": package_revision,
            "reply_scope": reply_scope,
        }
    )


async def preview_substantive_consent(
    session: AsyncSession,
    *,
    user_id: str,
    matter_id: str,
    recipient_agent_id: str,
    purpose: str,
    permitted_fields: list[str] | None = None,
    fact_keys: list[str] | None = None,
    file_ids: list[str] | None = None,
    excerpt_ids: list[str] | None = None,
    package_revision: int = 1,
    reply_scope: str | None = None,
    valid_days: int = DEFAULT_CLEARANCE_DAYS,
) -> dict[str, Any]:
    """Preview an exact post-Clearance Substantive consent without persisting anything."""
    from app.services import reply_scope as scope_svc

    await _matter(session, matter_id, user_id, lock=False)
    clean_purpose = purpose.strip()[:128]
    if not clean_purpose:
        raise ScreeningInputError("purpose is required for substantive consent")
    if not 1 <= valid_days <= MAX_CLEARANCE_DAYS:
        raise ScreeningInputError("valid_days must be between 1 and 180")
    if package_revision < 1:
        raise ScreeningInputError("package_revision must be >= 1")
    if reply_scope is not None and reply_scope not in scope_svc.SUBSTANTIVE_SCOPES:
        raise ScreeningInputError("reply_scope must be a supported substantive scope")
    now = await task_service.database_time(session)
    ok, latest, reasons = await _evaluate_screening(session, matter_id, recipient_agent_id, now)
    if not ok or latest is None:
        raise ScreeningStale(
            "current cleared conflict screening is required before substantive consent"
        )
    fields_sorted = sorted({f.strip() for f in (permitted_fields or []) if f.strip()})
    facts_sorted = sorted({k.strip() for k in (fact_keys or []) if k.strip()})
    files_sorted = sorted({f.strip() for f in (file_ids or []) if f.strip()})
    excerpts_sorted = sorted({e.strip() for e in (excerpt_ids or []) if e.strip()})
    # Task 4.1: Consent may narrow Clearance; it may never widen it.
    if latest.permitted_purpose and clean_purpose != latest.permitted_purpose:
        raise ScreeningInputError("consent purpose cannot widen clearance scope")
    if latest.permitted_field_classes is not None and not (
        set(fields_sorted) <= set(latest.permitted_field_classes)
    ):
        raise ScreeningInputError("consent fields cannot widen clearance field classes")
    if latest.files_allowed is False and (files_sorted or excerpts_sorted):
        raise ScreeningInputError("clearance does not allow file or excerpt disclosure")
    pkg_hash = _consent_package_hash(
        matter_id=matter_id,
        recipient_agent_id=recipient_agent_id,
        screening_id=latest.id,
        screening_revision=latest.revision,
        purpose=clean_purpose,
        permitted_fields=fields_sorted,
        fact_keys=facts_sorted,
        file_ids=files_sorted,
        excerpt_ids=excerpts_sorted,
        package_revision=package_revision,
        reply_scope=reply_scope,
    )
    return {
        "matter_id": matter_id,
        "recipient_agent_id": recipient_agent_id,
        "screening_id": latest.id,
        "screening_revision": latest.revision,
        "purpose": clean_purpose,
        "permitted_fields": fields_sorted,
        "fact_keys": facts_sorted,
        "file_ids": files_sorted,
        "excerpt_ids": excerpts_sorted,
        "package_revision": package_revision,
        "package_hash": pkg_hash,
        "reply_scope": reply_scope,
        "valid_days": valid_days,
        "reasons": list(reasons),
    }


async def create_substantive_consent(
    session: AsyncSession,
    *,
    user_id: str,
    matter_id: str,
    recipient_agent_id: str,
    screening_id: str,
    screening_revision: int,
    purpose: str,
    package_hash: str,
    permitted_fields: list[str] | None = None,
    fact_keys: list[str] | None = None,
    file_ids: list[str] | None = None,
    excerpt_ids: list[str] | None = None,
    package_revision: int = 1,
    reply_scope: str | None = None,
    valid_days: int = DEFAULT_CLEARANCE_DAYS,
) -> SubstantiveConsent:
    """Create a fresh, immutable SubstantiveConsent record bound to a current Clearance
    and emit idempotent held-release intents when this opens the Gate."""
    from app.services import held_requests
    from app.services import reply_scope as scope_svc

    await _matter(session, matter_id, user_id, lock=True)
    clean_purpose = purpose.strip()[:128]
    if not clean_purpose:
        raise ScreeningInputError("purpose is required for substantive consent")
    if not 1 <= valid_days <= MAX_CLEARANCE_DAYS:
        raise ScreeningInputError("valid_days must be between 1 and 180")
    if package_revision < 1:
        raise ScreeningInputError("package_revision must be >= 1")
    if reply_scope is not None and reply_scope not in scope_svc.SUBSTANTIVE_SCOPES:
        raise ScreeningInputError("reply_scope must be a supported substantive scope")
    now = await task_service.database_time(session)
    ok, latest, _ = await _evaluate_screening(session, matter_id, recipient_agent_id, now)
    if (
        not ok
        or latest is None
        or latest.id != screening_id
        or latest.revision != screening_revision
    ):
        raise ScreeningStale("clearance is missing or changed; refresh before consenting")
    fields_sorted = sorted({f.strip() for f in (permitted_fields or []) if f.strip()})
    facts_sorted = sorted({k.strip() for k in (fact_keys or []) if k.strip()})
    files_sorted = sorted({f.strip() for f in (file_ids or []) if f.strip()})
    excerpts_sorted = sorted({e.strip() for e in (excerpt_ids or []) if e.strip()})
    # Task 4.1: Consent may narrow Clearance; it may never widen it.
    if latest.permitted_purpose and clean_purpose != latest.permitted_purpose:
        raise ScreeningInputError("consent purpose cannot widen clearance scope")
    if latest.permitted_field_classes is not None and not (
        set(fields_sorted) <= set(latest.permitted_field_classes)
    ):
        raise ScreeningInputError("consent fields cannot widen clearance field classes")
    if latest.files_allowed is False and (files_sorted or excerpts_sorted):
        raise ScreeningInputError("clearance does not allow file or excerpt disclosure")
    expected_hash = _consent_package_hash(
        matter_id=matter_id,
        recipient_agent_id=recipient_agent_id,
        screening_id=latest.id,
        screening_revision=latest.revision,
        purpose=clean_purpose,
        permitted_fields=fields_sorted,
        fact_keys=facts_sorted,
        file_ids=files_sorted,
        excerpt_ids=excerpts_sorted,
        package_revision=package_revision,
        reply_scope=reply_scope,
    )
    if expected_hash != package_hash:
        raise ScreeningStale("substantive consent package changed since preview")
    expires_at = now + timedelta(days=valid_days)
    consent_hash = hash_payload(
        {
            "package_hash": expected_hash,
            "owner_user_id": user_id,
            "expires_at": expires_at.isoformat(),
        }
    )
    record = SubstantiveConsent(
        matter_id=matter_id,
        owner_user_id=user_id,
        recipient_agent_id=recipient_agent_id,
        screening_id=latest.id,
        screening_revision=latest.revision,
        purpose=clean_purpose,
        permitted_fields=fields_sorted,
        fact_keys=facts_sorted,
        file_ids=files_sorted,
        excerpt_ids=excerpts_sorted,
        package_hash=expected_hash,
        package_revision=package_revision,
        reply_scope=reply_scope,
        expires_at=expires_at,
        consent_hash=consent_hash,
        revision=1,
    )
    session.add(record)
    await session.flush()
    await held_requests.emit_held_release_intents(
        session,
        matter_id=matter_id,
        recipient_agent_id=recipient_agent_id,
        reason="substantive_consent_granted",
    )
    return record


async def revoke_substantive_consent(
    session: AsyncSession, *, user_id: str, consent_id: str
) -> SubstantiveConsent:
    """Revoke a SubstantiveConsent immediately without touching the underlying Screening."""
    record = (
        await session.execute(
            select(SubstantiveConsent)
            .where(SubstantiveConsent.id == consent_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if record is None or record.owner_user_id != user_id:
        raise ScreeningAccessError("not accessible")
    if record.revoked_at is None:
        record.revoked_at = await task_service.database_time(session)
        record.revision += 1
        await session.flush()
    return record


async def supersede_for_topic_change(
    session: AsyncSession, *, matter_id: str, actor_user_id: str
) -> int:
    """Withdraw active/cleared screenings when a matter's topic changes so restoring
    the old topic can never revive an earlier Clearance (Requirement 9.2, Task 1.1)."""
    now = await task_service.database_time(session)
    rows = list(
        (
            await session.execute(
                select(ConflictScreening)
                .where(
                    ConflictScreening.matter_id == matter_id,
                    ConflictScreening.state.in_(ACTIVE),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    count = 0
    for s in rows:
        await _transition(
            session,
            s,
            WITHDRAWN,
            actor_user_id=actor_user_id,
            actor_kind="client",
            reason_code="superseded_by_change",
            operation_id=f"topic_change:{s.revision}",
            intent_hash=_intent(action="topic_change", matter_id=matter_id, revision=s.revision),
            now=now,
        )
        await _revoke_consent(session, s, now)
        count += 1
    return count


# ------------------------------------------------------------------------- gate


async def _evaluate_screening(
    session: AsyncSession, matter_id: str, recipient_agent_id: str, now: datetime
) -> tuple[bool, ConflictScreening | None, tuple[str, ...]]:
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
    if latest is None:
        return False, None, ("screening_missing",)
    if latest.state != CLEARED:
        return False, latest, ("screening_not_cleared",)
    if latest.expires_at is None or latest.expires_at <= now:
        return False, latest, ("screening_expired",)
    if latest.decided_by_user_id is None:
        return False, latest, ("screening_missing_human_decider",)
    consent = (
        await session.get(ScreeningConsent, latest.consent_id, populate_existing=True)
        if latest.consent_id
        else None
    )
    if consent is None or consent.revoked_at is not None:
        return False, latest, ("screening_consent_revoked",)
    # Task 1.1: rebuild the package hash from stored parties and current matter topic.
    matter = await session.get(Inquiry, matter_id, populate_existing=True)
    if matter is None:
        return False, latest, ("matter_missing",)
    stored_parties = [
        {"role": entry[0], "name": entry[1]}
        for entry in (latest.package or {}).get("parties", [])
        if isinstance(entry, list | tuple) and len(entry) == 2
    ]
    if not stored_parties:
        return False, latest, ("screening_package_invalid",)
    try:
        rebuilt = build_package(
            matter=matter,
            recipient_agent_id=recipient_agent_id,
            parties=stored_parties,
        )
    except ScreeningInputError:
        return False, latest, ("screening_package_invalid",)
    if rebuilt.package_hash != latest.package_hash:
        return False, latest, ("screening_package_stale",)
    agent = await session.get(AgentIdentity, recipient_agent_id, populate_existing=True)
    if agent is None or agent.status != "active":
        return False, latest, ("recipient_inactive",)
    # Task 1.2: re-check live conflict_screen authority of the decider.
    if not await can_act_for_agent(session, latest.decided_by_user_id, agent, PERM_SCREEN):
        return False, latest, ("screener_authority_lost",)
    return True, latest, ()


async def _screening_ok(
    session: AsyncSession, matter_id: str, recipient_agent_id: str, now: datetime,
) -> bool:
    ok, _, _ = await _evaluate_screening(session, matter_id, recipient_agent_id, now)
    return ok


async def evaluate_gate(session: AsyncSession, attempt: AttemptedAccess) -> GateDecision:
    """One authoritative Gate operation for an exact AttemptedAccess (Req 12).

    Reads live rows and database time on every call and caches nothing.
    """
    reasons: list[str] = []
    if not attempt.matter_id or not attempt.recipient_agent_id:
        return GateDecision(
            allowed=False,
            screening_ok=False,
            consent_ok=False,
            reasons=("missing_matter_or_recipient",),
        )
    if attempt.require_purpose and not (attempt.purpose or "").strip():
        return GateDecision(
            allowed=False,
            screening_ok=False,
            consent_ok=False,
            reasons=("missing_purpose",),
        )
    if attempt.require_package_revision and attempt.package_revision is None:
        return GateDecision(
            allowed=False,
            screening_ok=False,
            consent_ok=False,
            reasons=("missing_package_revision",),
        )

    now = await task_service.database_time(session)
    screening_ok, latest, s_reasons = await _evaluate_screening(
        session, attempt.matter_id, attempt.recipient_agent_id, now
    )
    reasons.extend(s_reasons)

    # Task 4.1: enforce Clearance intake scope (Consent may narrow, never widen).
    if screening_ok and latest is not None:
        if (
            latest.permitted_purpose
            and attempt.purpose is not None
            and attempt.purpose.strip() != latest.permitted_purpose
        ):
            screening_ok = False
            reasons.append("clearance_purpose_mismatch")
        if latest.permitted_field_classes is not None and attempt.fields:
            if not (attempt.fields <= set(latest.permitted_field_classes)):
                screening_ok = False
                reasons.append("clearance_field_class_exceeded")
        if latest.files_allowed is False and (attempt.file_ids or attempt.excerpt_ids):
            screening_ok = False
            reasons.append("clearance_files_disallowed")

    matched_consent: SubstantiveConsent | None = None
    consent_ok = False
    if latest is not None:
        consents = list(
            (
                await session.execute(
                    select(SubstantiveConsent)
                    .where(
                        SubstantiveConsent.matter_id == attempt.matter_id,
                        SubstantiveConsent.recipient_agent_id == attempt.recipient_agent_id,
                        SubstantiveConsent.screening_id == latest.id,
                        SubstantiveConsent.screening_revision == latest.revision,
                        SubstantiveConsent.revoked_at.is_(None),
                        SubstantiveConsent.expires_at > now,
                    )
                    .order_by(SubstantiveConsent.created_at.desc(), SubstantiveConsent.id.desc())
                    .execution_options(populate_existing=True)
                )
            ).scalars()
        )
        for c in consents:
            if attempt.purpose is not None and c.purpose != attempt.purpose.strip():
                continue
            if attempt.fields and not attempt.fields <= set(c.permitted_fields):
                continue
            if attempt.fact_keys and not attempt.fact_keys <= set(c.fact_keys):
                continue
            if attempt.file_ids and not attempt.file_ids <= set(c.file_ids):
                continue
            if attempt.excerpt_ids and not attempt.excerpt_ids <= set(c.excerpt_ids):
                continue
            if attempt.package_hash is not None and c.package_hash != attempt.package_hash:
                continue
            if (
                attempt.package_revision is not None
                and c.package_revision != attempt.package_revision
            ):
                continue
            if attempt.scope is not None and c.reply_scope != attempt.scope:
                continue
            matched_consent = c
            consent_ok = True
            break

    if not consent_ok and attempt.origin_id and not attempt.file_ids and not attempt.excerpt_ids:
        from app.services import disclosures

        origin = await session.get(AgentMessage, attempt.origin_id)
        thread = await session.get(NetworkThread, origin.thread_id) if origin else None
        if (
            origin is not None
            and thread is not None
            and thread.matter_id == attempt.matter_id
            and origin.recipient_agent_id == attempt.recipient_agent_id
            and await disclosures.permits(session, origin, attempt.scope)
        ):
            consent_ok = True

    if not consent_ok:
        reasons.append("substantive_consent_missing_or_narrower")

    return GateDecision(
        allowed=screening_ok and consent_ok,
        screening_ok=screening_ok,
        consent_ok=consent_ok,
        screening_id=latest.id if latest else None,
        screening_revision=latest.revision if latest else None,
        consent_id=matched_consent.id if matched_consent else None,
        consent_revision=matched_consent.revision if matched_consent else None,
        reasons=tuple(reasons),
    )


async def substantive_access(
    session: AsyncSession, *, matter_id: str | None, recipient_agent_id: str,
    origin_id: str | None = None, scope: str | None = None,
) -> SubstantiveAccess:
    """Non-authoritative convenience wrapper over `evaluate_gate`."""
    decision = await evaluate_gate(
        session,
        AttemptedAccess(
            matter_id=matter_id,
            recipient_agent_id=recipient_agent_id,
            origin_id=origin_id,
            scope=scope,
        ),
    )
    return SubstantiveAccess(decision.allowed, decision.screening_ok, decision.consent_ok)


async def authorize_protected_step(
    session: AsyncSession,
    *,
    grant_id: str,
    owner_user_id: str,
    attempted_action: str,
    requested_fields: tuple[str, ...] | list[str] = (),
    requested_fact_keys: tuple[str, ...] | list[str] = (),
    requested_file_ids: tuple[str, ...] | list[str] = (),
    requested_excerpt_ids: tuple[str, ...] | list[str] = (),
    requested_purpose: str | None = None,
    requested_recipient_agent_id: str | None = None,
    package_hash: str | None = None,
    package_revision: int | None = None,
    scope: str | None = None,
    workflow_version: str | None = None,
) -> tuple[Any, GateDecision]:
    """Compose the immutable DirectChatGrant with the exact substantive-access Gate
    (screening-and-consultation Requirement 23, task 10.1).

    Before every protected read, model call, review, reply, or dispatch in a direct
    client-chat workflow:
    1. Revalidates the DirectChatGrant live state (not revoked, not expired) and strict
       non-widening against the grant's immutable scope (later text never enlarges it).
    2. Derives the exact AttemptedAccess from the grant and attempted step.
    3. Evaluates the authoritative exact Gate (`evaluate_gate`) requiring BOTH current
       Clearance AND separate SubstantiveConsent (a DirectChatGrant never substitutes
       for SubstantiveConsent).
    """
    from app.services import direct_chat

    grant = await direct_chat.authorize_protected_step(
        session,
        grant_id=grant_id,
        owner_user_id=owner_user_id,
        attempted_action=attempted_action,
        requested_fields=requested_fields,
        requested_fact_keys=requested_fact_keys,
        requested_file_ids=requested_file_ids,
        requested_excerpt_ids=requested_excerpt_ids,
        requested_purpose=requested_purpose,
        requested_recipient_agent_id=requested_recipient_agent_id,
        workflow_version=workflow_version,
        requires_gate=False,
    )
    attempt = AttemptedAccess(
        matter_id=grant.matter_id,
        recipient_agent_id=grant.recipient_agent_id,
        purpose=(requested_purpose or grant.purpose).strip(),
        fields=frozenset(f.strip() for f in requested_fields if f and f.strip()),
        fact_keys=frozenset(k.strip() for k in requested_fact_keys if k and k.strip()),
        file_ids=frozenset(f.strip() for f in requested_file_ids if f and f.strip()),
        excerpt_ids=frozenset(e.strip() for e in requested_excerpt_ids if e and e.strip()),
        package_hash=package_hash,
        package_revision=package_revision,
        scope=scope,
        require_purpose=True,
    )
    decision = await evaluate_gate(session, attempt)
    if not decision.allowed:
        raise direct_chat.DirectChatAuthorityError(
            "exact substantive gate is closed for direct chat "
            f"({','.join(decision.reasons) or 'gate_closed'}); "
            "direct-chat grant is not substantive consent"
        )
    return grant, decision
