"""Consultation package preparation, approval, outbox delivery, and recipient decisions
(screening-and-consultation Requirements 4-6, 12; tasks 5.1-5.7).

Rules enforced here:
- Private brief preparation reads confirmed facts only (excluding candidate, superseded,
  disputed, expired, and deleted facts) and stores the draft client-side only.
- Approval acquires canonical locks (matter -> package), rebuilds the exact package hash
  from live confirmed facts, checks the authoritative Gate (`screening.evaluate_gate`),
  and commits the approval + one content-free `OutboxEvent` in a single transaction.
- Outbox delivery (`deliver_consultation_via_outbox`) revalidates approval state, live
  Gate, active recipient, and exact hash before idempotently creating at most one
  `ConsultationInboxItem`, recording a delivery receipt, and emitting a content-free
  `consultation_delivered` notification.
- Delivery and acceptance never create a calendar booking or legal engagement.
- Professional decisions (`accept`, `decline`, `request_information`) require `PERM_REVIEW`,
  a resolvable client owner, and exact `expected_hash` + `expected_revision` binding,
  refusing self-decision and unauthorised callers with 404.
- Fact changes invalidate un-delivered packages; silence or timeout only ever expires a
  package and never approves or delivers it.
- Display names never expose `auth_subject` or raw account IDs.
"""
from __future__ import annotations

import json
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consultation import (
    CONSULTATION_TRANSITIONS,
    PKG_ACCEPTED,
    PKG_APPROVED,
    PKG_DECLINED,
    PKG_DELIVERED,
    PKG_DRAFT,
    PKG_EXPIRED,
    PKG_INFO_REQUESTED,
    PKG_INVALIDATED,
    PKG_WITHDRAWN,
    TERMINAL_CONSULTATION_STATES,
    ConsultationEvent,
    ConsultationInboxItem,
    ConsultationPackage,
)
from app.models.durable import OutboxEvent
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Inquiry
from app.models.notification import CONSULTATION_UPDATE, OBJ_CONSULTATION
from app.models.professional import AgentConfiguration
from app.services import inquiry_service as inquiry_svc
from app.services import notifications, screening, task_service
from app.services.authority import PERM_REVIEW, agents_user_can_act_for, can_act_for_agent
from app.services.durable_step import hash_payload

OUTBOX_TYPE_CONSULTATION_DELIVER = "consultation.deliver"
DEFAULT_PACKAGE_TTL = timedelta(days=14)
DECISION_MAP: dict[str, str] = {
    "accept": PKG_ACCEPTED,
    "decline": PKG_DECLINED,
    "request_information": PKG_INFO_REQUESTED,
}
DECISION_REASONS = frozenset({
    "available_for_consultation",
    "outside_practice_area",
    "capacity_unavailable",
    "need_additional_facts",
    "need_document_clarification",
    "cannot_assist",
})
CLIENT_DECLINE_REASONS = frozenset({"client_declined", "client_withdrawn", "facts_changed"})


class ConsultationError(Exception):
    """Base error for consultation workflow operations."""


class ConsultationAccessError(ConsultationError):
    """Caller may not access this consultation (maps to HTTP 404)."""


class ConsultationInputError(ConsultationError):
    """Invalid input or scope (maps to HTTP 422)."""


class ConsultationStale(ConsultationError):
    """Facts, screening, or package hash changed since preview (maps to HTTP 409)."""


class ConsultationConflict(ConsultationError):
    """Revision/hash mismatch or operation_id reused with different intent (maps to HTTP 409)."""


class ConsultationGateClosed(ConsultationError):
    """The authoritative screening + consent Gate is closed (maps to HTTP 409)."""


def compute_package_hash(
    *,
    matter_id: str,
    recipient_agent_id: str,
    purpose: str,
    facts: list[dict[str, str]],
    open_questions: list[str],
    file_ids: list[str],
    excerpt_ids: list[str],
    summary: str | None = None,
) -> str:
    """Deterministic SHA-256 hash over the exact consultation package contents."""
    canonical_facts = sorted(
        ({"key": f["key"], "value": f["value"]} for f in facts),
        key=lambda item: (item["key"], item["value"]),
    )
    return hash_payload(
        {
            "matter_id": matter_id,
            "recipient_agent_id": recipient_agent_id,
            "purpose": purpose.strip(),
            "facts": canonical_facts,
            "open_questions": [q.strip() for q in open_questions if q.strip()],
            "file_ids": sorted({f.strip() for f in file_ids if f.strip()}),
            "excerpt_ids": sorted({e.strip() for e in excerpt_ids if e.strip()}),
            "summary": (summary or "").strip(),
        }
    )


def _intent_hash(**fields: Any) -> str:
    return hash_payload(fields)


async def _safe_recipient_name(session: AsyncSession, agent_id: str) -> str:
    """Return a safe public display name; never expose auth_subject or account IDs."""
    config = (
        await session.execute(
            select(AgentConfiguration).where(
                AgentConfiguration.agent_id == agent_id,
                AgentConfiguration.status == "published",
            )
        )
    ).scalar_one_or_none()
    if config and config.display_name and config.display_name.strip():
        return config.display_name.strip()
    agent = await session.get(AgentIdentity, agent_id)
    if agent and agent.display_name and agent.display_name.strip():
        return agent.display_name.strip()
    return "Professional recipient"


async def _owned_matter(
    session: AsyncSession, matter_id: str, user_id: str, *, lock: bool = False
) -> Inquiry:
    stmt = select(Inquiry).where(
        Inquiry.id == matter_id,
        Inquiry.owner_user_id == user_id,
        Inquiry.status != "deleted",
    )
    if lock:
        stmt = stmt.with_for_update()
    matter = (
        await session.execute(stmt.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if matter is None:
        raise ConsultationAccessError("not accessible")
    return matter


async def _active_recipient(session: AsyncSession, recipient_agent_id: str) -> AgentIdentity:
    agent = await session.get(AgentIdentity, recipient_agent_id, populate_existing=True)
    if agent is None or agent.status != "active":
        raise ConsultationAccessError("not accessible")
    return agent


async def prepare_private_brief(
    session: AsyncSession,
    *,
    user_id: str,
    matter_id: str,
    fact_keys: list[str] | None = None,
    open_questions: list[str] | None = None,
    summary: str | None = None,
) -> dict[str, Any]:
    """Task 5.2: Assemble a client-private consultation brief from confirmed facts only.

    Excludes candidate, superseded, disputed, expired, and deleted facts.
    Never writes to any recipient-owned table.
    """
    matter = await _owned_matter(session, matter_id, user_id, lock=False)
    confirmed = await inquiry_svc.current_facts(
        session, inquiry_id=matter.id, owner_user_id=user_id, confirmed_only=True
    )
    wanted = {k.strip() for k in (fact_keys or []) if k.strip()}
    selected = [
        {"key": f.key, "value": f.value}
        for f in confirmed
        if not wanted or f.key in wanted
    ]
    selected.sort(key=lambda item: (item["key"], item["value"]))
    questions = [q.strip()[:500] for q in (open_questions or []) if q.strip()]
    clean_summary = (summary or "").strip()[:2000]
    return {
        "matter_id": matter.id,
        "jurisdiction": matter.jurisdiction,
        "topic": matter.topic,
        "facts": selected,
        "fact_keys": sorted({f["key"] for f in selected}),
        "open_questions": questions,
        "summary": clean_summary,
        "confirmed_facts_only": True,
        "private_to_client": True,
    }


async def preview_package(
    session: AsyncSession,
    *,
    user_id: str,
    matter_id: str,
    recipient_agent_id: str,
    purpose: str = "consultation_request",
    fields: list[str] | None = None,
    fact_keys: list[str] | None = None,
    file_ids: list[str] | None = None,
    excerpt_ids: list[str] | None = None,
    open_questions: list[str] | None = None,
    summary: str | None = None,
) -> dict[str, Any]:
    """Task 5.3: Preview an exact consultation package without persisting or sending."""
    clean_purpose = purpose.strip()[:128]
    if not clean_purpose:
        raise ConsultationInputError("purpose is required")
    await _active_recipient(session, recipient_agent_id)
    brief = await prepare_private_brief(
        session,
        user_id=user_id,
        matter_id=matter_id,
        fact_keys=fact_keys,
        open_questions=open_questions,
        summary=summary,
    )
    clean_fields = sorted({f.strip() for f in (fields or []) if f.strip()})
    clean_files = sorted({f.strip() for f in (file_ids or []) if f.strip()})
    clean_excerpts = sorted({e.strip() for e in (excerpt_ids or []) if e.strip()})
    pkg_hash = compute_package_hash(
        matter_id=matter_id,
        recipient_agent_id=recipient_agent_id,
        purpose=clean_purpose,
        facts=brief["facts"],
        open_questions=brief["open_questions"],
        file_ids=clean_files,
        excerpt_ids=clean_excerpts,
        summary=brief["summary"],
    )
    gate = await screening.evaluate_gate(
        session,
        screening.AttemptedAccess(
            matter_id=matter_id,
            recipient_agent_id=recipient_agent_id,
            purpose=clean_purpose,
            fields=frozenset(clean_fields),
            fact_keys=frozenset(brief["fact_keys"]),
            file_ids=frozenset(clean_files),
            excerpt_ids=frozenset(clean_excerpts),
            require_purpose=True,
        ),
    )
    return {
        "matter_id": matter_id,
        "recipient_agent_id": recipient_agent_id,
        "recipient_display_name": await _safe_recipient_name(session, recipient_agent_id),
        "purpose": clean_purpose,
        "fields": clean_fields,
        "payload": {
            "facts": brief["facts"],
            "fact_keys": brief["fact_keys"],
            "open_questions": brief["open_questions"],
            "summary": brief["summary"],
            "file_ids": clean_files,
            "excerpt_ids": clean_excerpts,
        },
        "included_fact_keys": brief["fact_keys"],
        "included_file_ids": clean_files,
        "included_excerpt_ids": clean_excerpts,
        "package_hash": pkg_hash,
        "gate_allowed": gate.allowed,
        "gate_reasons": list(gate.reasons),
        "is_booking": False,
        "is_engagement": False,
    }


async def create_package(
    session: AsyncSession,
    *,
    user_id: str,
    matter_id: str,
    recipient_agent_id: str,
    client_request_id: str | None = None,
    purpose: str = "consultation_request",
    fields: list[str] | None = None,
    fact_keys: list[str] | None = None,
    file_ids: list[str] | None = None,
    excerpt_ids: list[str] | None = None,
    open_questions: list[str] | None = None,
    summary: str | None = None,
) -> ConsultationPackage:
    """Task 5.2/5.3: Store a client-private draft ConsultationPackage (never sent yet)."""
    clean_purpose = purpose.strip()[:128]
    if not clean_purpose:
        raise ConsultationInputError("purpose is required")
    req_id = (client_request_id or uuid.uuid4().hex).strip()[:64]
    if not req_id:
        raise ConsultationInputError("client_request_id is required")
    await _owned_matter(session, matter_id, user_id, lock=True)
    await _active_recipient(session, recipient_agent_id)
    brief = await prepare_private_brief(
        session,
        user_id=user_id,
        matter_id=matter_id,
        fact_keys=fact_keys,
        open_questions=open_questions,
        summary=summary,
    )
    clean_fields = sorted({f.strip() for f in (fields or []) if f.strip()})
    clean_files = sorted({f.strip() for f in (file_ids or []) if f.strip()})
    clean_excerpts = sorted({e.strip() for e in (excerpt_ids or []) if e.strip()})
    pkg_hash = compute_package_hash(
        matter_id=matter_id,
        recipient_agent_id=recipient_agent_id,
        purpose=clean_purpose,
        facts=brief["facts"],
        open_questions=brief["open_questions"],
        file_ids=clean_files,
        excerpt_ids=clean_excerpts,
        summary=brief["summary"],
    )
    existing = (
        await session.execute(
            select(ConsultationPackage).where(
                ConsultationPackage.owner_user_id == user_id,
                ConsultationPackage.client_request_id == req_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if (
            existing.package_hash != pkg_hash
            or existing.matter_id != matter_id
            or existing.recipient_agent_id != recipient_agent_id
        ):
            raise ConsultationConflict("client_request_id reused with different package")
        return existing

    pkg = ConsultationPackage(
        owner_user_id=user_id,
        matter_id=matter_id,
        recipient_agent_id=recipient_agent_id,
        client_request_id=req_id,
        purpose=clean_purpose,
        fields=clean_fields,
        brief={
            "facts": brief["facts"],
            "fact_keys": brief["fact_keys"],
            "open_questions": brief["open_questions"],
            "summary": brief["summary"],
            "file_ids": clean_files,
            "excerpt_ids": clean_excerpts,
        },
        package_hash=pkg_hash,
        state=PKG_DRAFT,
        revision=1,
    )
    session.add(pkg)
    await session.flush()
    return pkg


async def _record_event(
    session: AsyncSession,
    *,
    pkg: ConsultationPackage,
    operation_id: str,
    from_state: str,
    to_state: str,
    actor_user_id: str | None,
    actor_kind: str,
    reason_code: str | None,
    intent_hash: str,
) -> ConsultationEvent:
    ev = ConsultationEvent(
        package_id=pkg.id,
        operation_id=operation_id,
        from_state=from_state,
        to_state=to_state,
        actor_user_id=actor_user_id,
        actor_kind=actor_kind,
        reason_code=reason_code,
        resulting_revision=pkg.revision,
        intent_hash=intent_hash,
    )
    session.add(ev)
    await session.flush()
    return ev


async def _replayed_event(
    session: AsyncSession, pkg_id: str, operation_id: str, intent_hash: str
) -> bool:
    existing = (
        await session.execute(
            select(ConsultationEvent).where(
                ConsultationEvent.package_id == pkg_id,
                ConsultationEvent.operation_id == operation_id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        return False
    if existing.intent_hash != intent_hash:
        raise ConsultationConflict("operation_id reused with different intent")
    return True


async def _cancel_package_outbox(session: AsyncSession, pkg: ConsultationPackage) -> None:
    if not pkg.outbox_event_id:
        return
    outbox = await session.get(OutboxEvent, pkg.outbox_event_id, populate_existing=True)
    if outbox is not None and outbox.status not in ("delivered", "cancelled"):
        outbox.status = "cancelled"


async def approve_package(
    session: AsyncSession,
    *,
    user_id: str,
    package_id: str,
    expected_package_hash: str,
    operation_id: str,
) -> tuple[ConsultationPackage, OutboxEvent]:
    """Task 5.3: Approve a draft consultation package and enqueue one outbox delivery.

    Acquires locks in canonical order (matter -> package), rebuilds hash from live
    confirmed facts, checks the authoritative Gate, and commits approval + outbox row
    in the caller's single transaction.
    """
    if not 1 <= len(operation_id) <= 128:
        raise ConsultationInputError("invalid operation_id")
    pkg_peek = await session.get(ConsultationPackage, package_id, populate_existing=True)
    if pkg_peek is None or pkg_peek.owner_user_id != user_id:
        raise ConsultationAccessError("not accessible")
    await _owned_matter(session, pkg_peek.matter_id, user_id, lock=True)
    pkg = (
        await session.execute(
            select(ConsultationPackage)
            .where(ConsultationPackage.id == package_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()

    intent = _intent_hash(
        action="approve", package_id=pkg.id, expected_package_hash=expected_package_hash
    )
    if await _replayed_event(session, pkg.id, operation_id, intent):
        outbox = (
            await session.get(OutboxEvent, pkg.outbox_event_id)
            if pkg.outbox_event_id
            else None
        )
        assert outbox is not None
        return pkg, outbox

    now = await task_service.database_time(session)
    if pkg.created_at + DEFAULT_PACKAGE_TTL <= now:
        pkg.state = PKG_EXPIRED
        pkg.state_reason = "expired"
        pkg.revision += 1
        await session.flush()
        raise ConsultationStale("consultation package expired; prepare a fresh draft")

    if pkg.state != PKG_DRAFT:
        raise ConsultationConflict(f"cannot approve package in state {pkg.state}")

    fact_keys = list(pkg.brief.get("fact_keys", []))
    file_ids = list(pkg.brief.get("file_ids", []))
    excerpt_ids = list(pkg.brief.get("excerpt_ids", []))
    live_brief = await prepare_private_brief(
        session,
        user_id=user_id,
        matter_id=pkg.matter_id,
        fact_keys=fact_keys or None,
        open_questions=pkg.brief.get("open_questions", []),
        summary=pkg.brief.get("summary", ""),
    )
    rebuilt_hash = compute_package_hash(
        matter_id=pkg.matter_id,
        recipient_agent_id=pkg.recipient_agent_id,
        purpose=pkg.purpose,
        facts=live_brief["facts"],
        open_questions=live_brief["open_questions"],
        file_ids=file_ids,
        excerpt_ids=excerpt_ids,
        summary=live_brief["summary"],
    )
    if rebuilt_hash != pkg.package_hash or rebuilt_hash != expected_package_hash:
        pkg.state = PKG_INVALIDATED
        pkg.state_reason = "facts_changed"
        pkg.revision += 1
        await _record_event(
            session,
            pkg=pkg,
            operation_id=f"{operation_id}:invalidated",
            from_state=PKG_DRAFT,
            to_state=PKG_INVALIDATED,
            actor_user_id=user_id,
            actor_kind="system",
            reason_code="facts_changed",
            intent_hash=intent,
        )
        raise ConsultationStale("confirmed facts changed; preview a fresh consultation package")

    gate = await screening.evaluate_gate(
        session,
        screening.AttemptedAccess(
            matter_id=pkg.matter_id,
            recipient_agent_id=pkg.recipient_agent_id,
            purpose=pkg.purpose,
            fields=frozenset(pkg.fields or ()),
            fact_keys=frozenset(fact_keys),
            file_ids=frozenset(file_ids),
            excerpt_ids=frozenset(excerpt_ids),
            require_purpose=True,
        ),
    )
    if not gate.allowed:
        raise ConsultationGateClosed("access needs fresh screening or consent")

    from_state = pkg.state
    pkg.state = PKG_APPROVED
    pkg.state_reason = None
    pkg.screening_id = gate.screening_id
    pkg.screening_revision = gate.screening_revision
    pkg.consent_id = gate.consent_id
    pkg.approved_at = now
    pkg.approved_by_user_id = user_id
    pkg.revision += 1

    outbox_payload = {
        "package_id": pkg.id,
        "package_hash": pkg.package_hash,
        "revision": pkg.revision,
    }
    idem_key = f"consultation_deliver:{pkg.id}:r{pkg.revision}"
    outbox = OutboxEvent(
        task_id=None,
        type=OUTBOX_TYPE_CONSULTATION_DELIVER,
        payload=json.dumps(outbox_payload, sort_keys=True),
        idempotency_key=idem_key,
        payload_hash=hash_payload(outbox_payload),
        status="pending",
        action_hash=pkg.package_hash,
        dispatch_identity=idem_key,
    )
    session.add(outbox)
    await session.flush()
    pkg.outbox_event_id = outbox.id
    await _record_event(
        session,
        pkg=pkg,
        operation_id=operation_id,
        from_state=from_state,
        to_state=PKG_APPROVED,
        actor_user_id=user_id,
        actor_kind="client",
        reason_code=None,
        intent_hash=intent,
    )
    return pkg, outbox


async def withdraw_package(
    session: AsyncSession,
    *,
    user_id: str,
    package_id: str,
    operation_id: str,
    reason_code: str = "client_withdrawn",
) -> ConsultationPackage:
    """Task 5.3/5.7: Withdraw or decline a draft or un-delivered approved package."""
    if not 1 <= len(operation_id) <= 128:
        raise ConsultationInputError("invalid operation_id")
    if reason_code not in CLIENT_DECLINE_REASONS:
        raise ConsultationInputError("invalid reason_code")
    pkg_peek = await session.get(ConsultationPackage, package_id, populate_existing=True)
    if pkg_peek is None or pkg_peek.owner_user_id != user_id:
        raise ConsultationAccessError("not accessible")
    await _owned_matter(session, pkg_peek.matter_id, user_id, lock=True)
    pkg = (
        await session.execute(
            select(ConsultationPackage)
            .where(ConsultationPackage.id == package_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()

    intent = _intent_hash(action="withdraw", package_id=pkg.id, reason_code=reason_code)
    if await _replayed_event(session, pkg.id, operation_id, intent):
        return pkg
    if PKG_WITHDRAWN not in CONSULTATION_TRANSITIONS.get(pkg.state, frozenset()):
        raise ConsultationConflict(f"cannot withdraw package in state {pkg.state}")

    from_state = pkg.state
    pkg.state = PKG_WITHDRAWN
    pkg.state_reason = reason_code
    pkg.revision += 1
    await _cancel_package_outbox(session, pkg)
    await _record_event(
        session,
        pkg=pkg,
        operation_id=operation_id,
        from_state=from_state,
        to_state=PKG_WITHDRAWN,
        actor_user_id=user_id,
        actor_kind="client",
        reason_code=reason_code,
        intent_hash=intent,
    )
    return pkg


async def invalidate_for_matter_change(
    session: AsyncSession,
    *,
    matter_id: str,
    reason_code: str = "facts_changed",
) -> int:
    """Task 5.3/5.7: Invalidate un-delivered draft/approved packages when matter facts change."""
    rows = list(
        (
            await session.execute(
                select(ConsultationPackage)
                .where(
                    ConsultationPackage.matter_id == matter_id,
                    ConsultationPackage.state.in_((PKG_DRAFT, PKG_APPROVED)),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    count = 0
    for pkg in rows:
        from_state = pkg.state
        pkg.state = PKG_INVALIDATED
        pkg.state_reason = reason_code
        pkg.revision += 1
        await _cancel_package_outbox(session, pkg)
        await _record_event(
            session,
            pkg=pkg,
            operation_id=f"invalidate:{pkg.id}:r{pkg.revision}",
            from_state=from_state,
            to_state=PKG_INVALIDATED,
            actor_user_id=None,
            actor_kind="system",
            reason_code=reason_code,
            intent_hash=_intent_hash(action="invalidate", package_id=pkg.id, rev=pkg.revision),
        )
        count += 1
    return count


async def expire_due_consultations(session: AsyncSession, *, limit: int = 200) -> int:
    """Task 5.7: Expire overdue draft/approved packages. Silence never approves or delivers."""
    now = await task_service.database_time(session)
    cutoff = now - DEFAULT_PACKAGE_TTL
    rows = list(
        (
            await session.execute(
                select(ConsultationPackage)
                .where(
                    ConsultationPackage.state.in_((PKG_DRAFT, PKG_APPROVED)),
                    ConsultationPackage.created_at <= cutoff,
                )
                .limit(limit)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    count = 0
    for pkg in rows:
        from_state = pkg.state
        pkg.state = PKG_EXPIRED
        pkg.state_reason = "expired"
        pkg.revision += 1
        await _cancel_package_outbox(session, pkg)
        await _record_event(
            session,
            pkg=pkg,
            operation_id=f"expire:{pkg.id}:r{pkg.revision}",
            from_state=from_state,
            to_state=PKG_EXPIRED,
            actor_user_id=None,
            actor_kind="system",
            reason_code="expired",
            intent_hash=_intent_hash(action="expire", package_id=pkg.id, rev=pkg.revision),
        )
        count += 1
    return count


async def deliver_consultation_via_outbox(
    session: AsyncSession, *, outbox_event_id: str
) -> dict[str, Any]:
    """Task 5.4: Outbox worker handler for `consultation.deliver`.

    Revalidates approval, live Gate, active Recipient, non-cancelled state, and exact
    package hash before idempotently creating the `ConsultationInboxItem`, recording
    the delivery receipt, and emitting a content-free `consultation_delivered` notification.
    Creates zero bookings and zero engagements.
    """
    outbox = (
        await session.execute(
            select(OutboxEvent)
            .where(OutboxEvent.id == outbox_event_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if outbox is None:
        return {"outcome": "unknown_event", "outbox_event_id": outbox_event_id}
    if outbox.status in ("delivered", "cancelled"):
        return {"outcome": f"already_{outbox.status}", "outbox_event_id": outbox_event_id}

    payload_meta = json.loads(outbox.payload)
    package_id = payload_meta.get("package_id")
    expected_hash = payload_meta.get("package_hash")
    pkg = (
        await session.execute(
            select(ConsultationPackage)
            .where(ConsultationPackage.id == package_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if pkg is None or pkg.state != PKG_APPROVED:
        outbox.status = "cancelled"
        outbox.last_error = "package_not_approved"
        await session.flush()
        return {"outcome": "cancelled", "reason": "package_not_approved"}

    now = await task_service.database_time(session)
    if pkg.created_at + DEFAULT_PACKAGE_TTL <= now:
        pkg.state = PKG_EXPIRED
        pkg.state_reason = "expired"
        pkg.revision += 1
        outbox.status = "cancelled"
        outbox.last_error = "package_expired"
        await session.flush()
        return {"outcome": "cancelled", "reason": "package_expired"}

    agent = await session.get(AgentIdentity, pkg.recipient_agent_id, populate_existing=True)
    if agent is None or agent.status != "active":
        outbox.status = "cancelled"
        outbox.last_error = "recipient_inactive"
        await session.flush()
        return {"outcome": "cancelled", "reason": "recipient_inactive"}

    if pkg.package_hash != expected_hash:
        pkg.state = PKG_INVALIDATED
        pkg.state_reason = "package_hash_mismatch"
        pkg.revision += 1
        outbox.status = "cancelled"
        outbox.last_error = "package_hash_mismatch"
        await session.flush()
        return {"outcome": "cancelled", "reason": "package_hash_mismatch"}

    fact_keys = list(pkg.brief.get("fact_keys", []))
    file_ids = list(pkg.brief.get("file_ids", []))
    excerpt_ids = list(pkg.brief.get("excerpt_ids", []))
    try:
        live_brief = await prepare_private_brief(
            session,
            user_id=pkg.owner_user_id,
            matter_id=pkg.matter_id,
            fact_keys=fact_keys or None,
            open_questions=pkg.brief.get("open_questions", []),
            summary=pkg.brief.get("summary", ""),
        )
    except ConsultationAccessError:
        outbox.status = "cancelled"
        outbox.last_error = "matter_unavailable"
        await session.flush()
        return {"outcome": "cancelled", "reason": "matter_unavailable"}

    rebuilt_hash = compute_package_hash(
        matter_id=pkg.matter_id,
        recipient_agent_id=pkg.recipient_agent_id,
        purpose=pkg.purpose,
        facts=live_brief["facts"],
        open_questions=live_brief["open_questions"],
        file_ids=file_ids,
        excerpt_ids=excerpt_ids,
        summary=live_brief["summary"],
    )
    if rebuilt_hash != pkg.package_hash:
        pkg.state = PKG_INVALIDATED
        pkg.state_reason = "facts_changed_before_delivery"
        pkg.revision += 1
        outbox.status = "cancelled"
        outbox.last_error = "facts_changed_before_delivery"
        await session.flush()
        return {"outcome": "cancelled", "reason": "facts_changed_before_delivery"}

    gate = await screening.evaluate_gate(
        session,
        screening.AttemptedAccess(
            matter_id=pkg.matter_id,
            recipient_agent_id=pkg.recipient_agent_id,
            purpose=pkg.purpose,
            fields=frozenset(pkg.fields or ()),
            fact_keys=frozenset(fact_keys),
            file_ids=frozenset(file_ids),
            excerpt_ids=frozenset(excerpt_ids),
            require_purpose=True,
        ),
    )
    if not gate.allowed:
        outbox.status = "cancelled"
        outbox.last_error = "gate_closed_at_delivery"
        await session.flush()
        return {"outcome": "cancelled", "reason": "gate_closed_at_delivery"}

    receipt = {
        "package_id": pkg.id,
        "package_hash": pkg.package_hash,
        "delivered_at": now.isoformat(),
        "is_booking": False,
        "is_engagement": False,
    }
    receipt_hash = hash_payload(receipt)

    existing_item = (
        await session.execute(
            select(ConsultationInboxItem).where(ConsultationInboxItem.package_id == pkg.id)
        )
    ).scalar_one_or_none()
    if existing_item is None:
        inbox_item = ConsultationInboxItem(
            package_id=pkg.id,
            recipient_agent_id=pkg.recipient_agent_id,
            matter_id=pkg.matter_id,
            package_hash=pkg.package_hash,
            package_revision=pkg.revision,
            approved_payload=dict(pkg.brief),
            state="pending",
            delivered_at=now,
            delivery_receipt_hash=receipt_hash,
        )
        session.add(inbox_item)
        await session.flush()
    else:
        inbox_item = existing_item

    receipt["inbox_item_id"] = inbox_item.id
    outbox.status = "delivered"
    outbox.receipt = json.dumps(receipt, sort_keys=True)
    outbox.receipt_hash = receipt_hash
    outbox.acknowledged_at = now
    outbox.attempts += 1

    from_state = pkg.state
    pkg.state = PKG_DELIVERED
    pkg.delivered_at = now
    pkg.revision += 1
    await _record_event(
        session,
        pkg=pkg,
        operation_id=f"deliver:{outbox.id}",
        from_state=from_state,
        to_state=PKG_DELIVERED,
        actor_user_id=None,
        actor_kind="outbox",
        reason_code=None,
        intent_hash=_intent_hash(action="deliver", package_id=pkg.id, hash=pkg.package_hash),
    )

    await notifications.notify_agent_principals(
        session,
        agent_id=pkg.recipient_agent_id,
        permission=PERM_REVIEW,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_CONSULTATION,
        object_id=pkg.id,
        status_code="consultation_delivered",
        revision=pkg.revision,
    )
    await notifications.create_notification(
        session,
        principal_id=pkg.owner_user_id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_CONSULTATION,
        object_id=pkg.id,
        status_code="consultation_delivered",
        revision=pkg.revision,
    )
    return {
        "outcome": "delivered",
        "inbox_item_id": inbox_item.id,
        "package_id": pkg.id,
        "receipt": receipt,
    }


async def list_client_consultations(
    session: AsyncSession, *, user_id: str, matter_id: str
) -> list[dict[str, Any]]:
    """Task 5.6: Client-side consultation list with terminal states and safe display names."""
    await _owned_matter(session, matter_id, user_id, lock=False)
    rows = list(
        (
            await session.execute(
                select(ConsultationPackage)
                .where(
                    ConsultationPackage.matter_id == matter_id,
                    ConsultationPackage.owner_user_id == user_id,
                )
                .order_by(ConsultationPackage.created_at.desc(), ConsultationPackage.id.desc())
                .limit(50)
            )
        ).scalars()
    )
    out: list[dict[str, Any]] = []
    for pkg in rows:
        out.append(
            {
                "id": pkg.id,
                "matter_id": pkg.matter_id,
                "recipient_agent_id": pkg.recipient_agent_id,
                "recipient_display_name": await _safe_recipient_name(
                    session, pkg.recipient_agent_id
                ),
                "purpose": pkg.purpose,
                "fields": list(pkg.fields or ()),
                "state": pkg.state,
                "state_reason": pkg.state_reason,
                "is_terminal": pkg.state in TERMINAL_CONSULTATION_STATES,
                "revision": pkg.revision,
                "package_hash": pkg.package_hash,
                "included_fact_keys": list(pkg.brief.get("fact_keys", [])),
                "included_file_ids": list(pkg.brief.get("file_ids", [])),
                "included_excerpt_ids": list(pkg.brief.get("excerpt_ids", [])),
                "approved_at": pkg.approved_at.isoformat() if pkg.approved_at else None,
                "delivered_at": pkg.delivered_at.isoformat() if pkg.delivered_at else None,
                "decided_at": pkg.decided_at.isoformat() if pkg.decided_at else None,
                "decision_reason_code": pkg.decision_reason_code,
                "is_booking": False,
                "is_engagement": False,
            }
        )
    return out


async def recipient_inbox(
    session: AsyncSession, *, user_id: str, limit: int = 50
) -> list[dict[str, Any]]:
    """Task 5.5/5.6: Consultation inbox for agents where `user_id` holds `PERM_REVIEW`."""
    agent_ids = await agents_user_can_act_for(session, user_id, PERM_REVIEW)
    if not agent_ids:
        return []
    rows = list(
        (
            await session.execute(
                select(ConsultationInboxItem)
                .where(ConsultationInboxItem.recipient_agent_id.in_(agent_ids))
                .order_by(
                    ConsultationInboxItem.delivered_at.desc(),
                    ConsultationInboxItem.id.desc(),
                )
                .limit(limit)
            )
        ).scalars()
    )
    out: list[dict[str, Any]] = []
    for item in rows:
        out.append(
            {
                "id": item.id,
                "package_id": item.package_id,
                "recipient_agent_id": item.recipient_agent_id,
                "recipient_display_name": await _safe_recipient_name(
                    session, item.recipient_agent_id
                ),
                "client_display_label": "Prospective client",
                "state": item.state,
                "is_terminal": item.state in TERMINAL_CONSULTATION_STATES,
                "package_hash": item.package_hash,
                "package_revision": item.package_revision,
                "approved_payload": item.approved_payload,
                "delivered_at": item.delivered_at.isoformat(),
                "decided_at": item.decided_at.isoformat() if item.decided_at else None,
                "decision_reason_code": item.decision_reason_code,
                "is_booking": False,
                "is_engagement": False,
            }
        )
    return out


async def decide_consultation(
    session: AsyncSession,
    *,
    user_id: str,
    inbox_id: str,
    decision: str,
    operation_id: str,
    expected_hash: str,
    expected_revision: int,
    reason_code: str | None = None,
) -> dict[str, Any]:
    """Task 5.5: Professional decision (`accept`, `decline`, `request_information`).

    - Requires `PERM_REVIEW` on recipient agent and a resolvable active client owner,
      otherwise raises `ConsultationAccessError` (HTTP 404).
    - Refuses self-decision (`pkg.owner_user_id == user_id` -> 404).
    - Bound to `expected_hash` and `expected_revision`; idempotent on `operation_id`.
    - Writes decision + timeline event + `consultation_decided` notification in one tx.
    - `accepted_request` is explicitly NOT a calendar booking or legal engagement.
    """
    if decision not in DECISION_MAP or not 1 <= len(operation_id) <= 128:
        raise ConsultationInputError("invalid consultation decision")
    if reason_code is not None and reason_code not in DECISION_REASONS:
        raise ConsultationInputError("invalid reason_code")

    item = (
        await session.execute(
            select(ConsultationInboxItem)
            .where(ConsultationInboxItem.id == inbox_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if item is None:
        raise ConsultationAccessError("not accessible")

    agent = await session.get(AgentIdentity, item.recipient_agent_id, populate_existing=True)
    if agent is None or not await can_act_for_agent(session, user_id, agent, PERM_REVIEW):
        raise ConsultationAccessError("not accessible")

    pkg = (
        await session.execute(
            select(ConsultationPackage)
            .where(ConsultationPackage.id == item.package_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if pkg is None or pkg.owner_user_id == user_id:
        raise ConsultationAccessError("not accessible")

    owner = await session.get(User, pkg.owner_user_id)
    matter = await session.get(Inquiry, pkg.matter_id)
    if owner is None or matter is None or matter.status == "deleted":
        raise ConsultationAccessError("not accessible")

    intent = _intent_hash(
        action=decision,
        inbox_id=item.id,
        expected_hash=expected_hash,
        expected_revision=expected_revision,
        reason_code=reason_code,
    )
    if await _replayed_event(session, pkg.id, operation_id, intent):
        return {
            "id": item.id,
            "package_id": pkg.id,
            "state": item.state,
            "revision": pkg.revision,
            "decision_reason_code": item.decision_reason_code,
            "decided_at": item.decided_at.isoformat() if item.decided_at else None,
            "is_booking": False,
            "is_engagement": False,
            "replayed": True,
        }

    if item.package_hash != expected_hash or item.package_revision != expected_revision:
        raise ConsultationConflict("consultation package hash or revision mismatch")
    target = DECISION_MAP[decision]
    if target not in CONSULTATION_TRANSITIONS.get(pkg.state, frozenset()):
        raise ConsultationConflict(f"cannot decide consultation in state {pkg.state}")

    now = await task_service.database_time(session)
    from_state = pkg.state
    item.state = target
    item.decided_by_user_id = user_id
    item.decided_at = now
    item.decision_reason_code = reason_code
    pkg.state = target
    pkg.decided_by_user_id = user_id
    pkg.decided_at = now
    pkg.decision_reason_code = reason_code
    pkg.revision += 1

    await _record_event(
        session,
        pkg=pkg,
        operation_id=operation_id,
        from_state=from_state,
        to_state=target,
        actor_user_id=user_id,
        actor_kind="professional",
        reason_code=reason_code,
        intent_hash=intent,
    )

    recipient_name = await _safe_recipient_name(session, pkg.recipient_agent_id)
    await inquiry_svc.add_turn(
        session,
        inquiry_id=pkg.matter_id,
        owner_user_id=pkg.owner_user_id,
        role="event",
        kind="consultation_decided",
        text=f"Consultation request status: {target}",
        data={
            "package_id": pkg.id,
            "recipient_agent_id": pkg.recipient_agent_id,
            "recipient_display_name": recipient_name,
            "state": target,
            "reason_code": reason_code,
            "is_booking": False,
            "is_engagement": False,
        },
        commit=False,
    )

    await notifications.create_notification(
        session,
        principal_id=pkg.owner_user_id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_CONSULTATION,
        object_id=pkg.id,
        status_code="consultation_decided",
        revision=pkg.revision,
    )
    return {
        "id": item.id,
        "package_id": pkg.id,
        "state": item.state,
        "revision": pkg.revision,
        "decision_reason_code": item.decision_reason_code,
        "decided_at": now.isoformat(),
        "is_booking": False,
        "is_engagement": False,
        "replayed": False,
    }
