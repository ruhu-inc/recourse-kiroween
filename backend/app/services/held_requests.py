"""Sender-principal quarantine, idempotent held-release intents, fenced release,
and bounded reconciliation (screening-and-consultation Requirements 10, 13; tasks 2.1-2.3).

Rules enforced here:
- Confidential facts, files, excerpts, and narratives sent while the exact Gate is closed
  stay ONLY in sender-owned `held_requests`. No Recipient-owned message, inbox receipt,
  processing job, index, or model context stores them before the Gate opens.
- Any Recipient-side or outbox reference uses only the random, content-free
  `opaque_reference` and `held_request_id`.
- Every Gate-opening transition emits the same idempotent `OutboxEvent` under
  `idempotency_key = f"held_release:{held.id}"`.
- Bounded reconciliation (`reconcile_held_requests`, configured interval <= 300s) recovers
  any missed or out-of-band Gate-opening transition and terminates expired/revoked holds.
- Release revalidates the immutable mandate, task state, expiry, and exact Gate under row
  locks immediately before commit, exposes only the consented subset, materialises
  exactly one Recipient message/receipt/job under the original `(thread_id, client_message_id)`,
  and never charges message budget a second time.
- Terminal holds (`withdrawn`, `revoked`, `cancelled`, `expired`) reject every immediate,
  reconciled, or stale-worker release attempt.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.durable import DurableTask, OutboxEvent
from app.models.identity import AgentIdentity
from app.models.inquiry import Inquiry
from app.models.network import AgentInboxReceipt, AgentMandate, AgentMessage, NetworkThread
from app.models.professional import AgentConfiguration
from app.models.screening import (
    HELD_NON_TERMINAL,
    HELD_TERMINAL,
    HeldRequest,
    SubstantiveConsent,
)
from app.services import inquiry_service as inquiry_svc
from app.services import screening, task_service
from app.services.durable_step import hash_payload

# Requirement 13.9: reconciliation interval must be at most five minutes (300s).
HELD_REQUEST_RECONCILE_MAX_INTERVAL_SECONDS = 300
OUTBOX_TYPE_HELD_RELEASE = "held_request_release"


class HeldRequestError(RuntimeError):
    """Base error for held-request lifecycle operations."""


class HeldRequestTerminalError(HeldRequestError):
    """Attempted to release a held request that is already terminal."""


class HeldRequestGateClosedError(HeldRequestError):
    """The exact Gate is closed for this held request; release cannot proceed."""


@dataclass(frozen=True)
class ReconcileReport:
    examined: int
    intents_emitted: int
    terminated: int


def _mandate_expired(expires_at: str | None, today: date) -> bool:
    if expires_at is None:
        return False
    try:
        parsed = date.fromisoformat(expires_at)
    except (TypeError, ValueError):
        return True
    return parsed.isoformat() != expires_at or parsed < today


async def _check_authority_terminal(
    session: AsyncSession, held: HeldRequest, now: datetime
) -> tuple[str, str] | None:
    """Return `(terminal_state, reason)` if mandate, task, or expiry terminated the hold.

    Acquires row locks (`FOR UPDATE`) on the mandate and task so a concurrent
    `revoke_mandate`, pause, or cancellation cannot race with release.
    """
    if held.expires_at is not None and held.expires_at <= now:
        return ("expired", "held_request_expired")
    mandate = (
        await session.execute(
            select(AgentMandate)
            .where(AgentMandate.id == held.mandate_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    today = now.astimezone(UTC).date()
    if mandate is None or mandate.state != "active" or mandate.needs_reconsent:
        return ("revoked", "mandate_revoked_or_needs_reconsent")
    if _mandate_expired(mandate.expires_at, today):
        return ("expired", "mandate_expired")
    if held.task_id:
        task = (
            await session.execute(
                select(DurableTask)
                .where(DurableTask.id == held.task_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if task is None or task.state in task_service.TERMINAL:
            return ("cancelled", "task_cancelled_or_terminal")
        if task.expires_at is not None and task.expires_at <= now:
            return ("expired", "task_expired")
    return None


def _attempt_for_held(held: HeldRequest) -> screening.AttemptedAccess:
    return screening.AttemptedAccess(
        matter_id=held.matter_id,
        recipient_agent_id=held.recipient_agent_id,
        purpose=held.purpose,
        fact_keys=frozenset(held.fact_keys or ()),
        file_ids=frozenset(held.file_ids or ()),
        excerpt_ids=frozenset(held.excerpt_ids or ()),
        require_purpose=True,
    )


async def quarantine_held_request(
    session: AsyncSession,
    *,
    owner_user_id: str,
    sender_agent_id: str,
    recipient_agent_id: str,
    matter_id: str,
    thread_id: str,
    client_message_id: str,
    mandate_id: str,
    message_type: str,
    purpose: str,
    payload: dict[str, Any],
    fact_keys: list[str] | None = None,
    file_ids: list[str] | None = None,
    excerpt_ids: list[str] | None = None,
    task_id: str | None = None,
    expires_at: datetime | None = None,
    reserve_budget: bool = True,
) -> tuple[HeldRequest, bool]:
    """Store a closed-Gate request in sender-principal owner-scoped quarantine.

    Creates NO Recipient-owned message, inbox receipt, or processing job.
    Idempotent on `(thread_id, client_message_id)`. Returns `(held_request, created)`.
    """
    from app.services.inbox import DuplicateConflictError, _reserve_budget

    facts_sorted = sorted({k.strip() for k in (fact_keys or []) if k.strip()})
    files_sorted = sorted({f.strip() for f in (file_ids or []) if f.strip()})
    excerpts_sorted = sorted({e.strip() for e in (excerpt_ids or []) if e.strip()})
    package_hash = hash_payload(
        {
            "matter_id": matter_id,
            "recipient_agent_id": recipient_agent_id,
            "message_type": message_type,
            "purpose": purpose,
            "payload": payload,
            "fact_keys": facts_sorted,
            "file_ids": files_sorted,
            "excerpt_ids": excerpts_sorted,
        }
    )

    existing = (
        await session.execute(
            select(HeldRequest)
            .where(
                HeldRequest.thread_id == thread_id,
                HeldRequest.client_message_id == client_message_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if existing is not None:
        if (
            existing.package_hash != package_hash
            or existing.mandate_id != mandate_id
            or existing.recipient_agent_id != recipient_agent_id
        ):
            raise DuplicateConflictError("client_message_id reused with different held payload")
        return existing, False

    if reserve_budget:
        await _reserve_budget(session, mandate_id)

    held = HeldRequest(
        owner_user_id=owner_user_id,
        sender_agent_id=sender_agent_id,
        recipient_agent_id=recipient_agent_id,
        matter_id=matter_id,
        thread_id=thread_id,
        client_message_id=client_message_id,
        mandate_id=mandate_id,
        task_id=task_id,
        message_type=message_type,
        purpose=purpose,
        quarantined_payload=payload,
        fact_keys=facts_sorted,
        file_ids=files_sorted,
        excerpt_ids=excerpts_sorted,
        package_hash=package_hash,
        # Random, content-free opaque reference (Requirement 10.3).
        opaque_reference=uuid.uuid4().hex,
        state="held",
        budget_reserved=reserve_budget,
        expires_at=expires_at,
        revision=1,
    )
    session.add(held)
    await session.flush()
    from app.models.notification import OBJ_MATTER, REQUEST_HELD
    from app.services import notifications

    await notifications.create_notification(
        session,
        principal_id=owner_user_id,
        notification_type=REQUEST_HELD,
        object_type=OBJ_MATTER,
        object_id=matter_id,
        status_code="held_request_waiting",
        revision=f"{held.id}:{held.revision}",
    )
    return held, True


async def _cancel_outbox_for_held(session: AsyncSession, held: HeldRequest) -> None:
    if not held.release_outbox_id:
        return
    outbox = await session.get(OutboxEvent, held.release_outbox_id, populate_existing=True)
    if outbox is not None and outbox.status not in ("delivered", "cancelled"):
        outbox.status = "cancelled"


async def mark_held_terminal(
    session: AsyncSession,
    *,
    held_request_id: str,
    state: str,
    reason: str,
    owner_user_id: str | None = None,
) -> HeldRequest:
    """Mark a non-terminal held request terminal (`withdrawn`, `revoked`, `cancelled`, `expired`)
    and cancel any pending release outbox intent."""
    if state not in ("withdrawn", "revoked", "cancelled", "expired"):
        raise ValueError(f"invalid terminal held state: {state}")
    held = (
        await session.execute(
            select(HeldRequest)
            .where(HeldRequest.id == held_request_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if held is None or (owner_user_id is not None and held.owner_user_id != owner_user_id):
        raise HeldRequestError("held request not accessible")
    if held.state == "released":
        raise HeldRequestTerminalError("held request was already released")
    if held.state in HELD_TERMINAL:
        return held
    held.state = state
    held.terminal_reason = reason
    held.revision += 1
    await _cancel_outbox_for_held(session, held)
    await session.flush()
    if state == "expired":
        from app.models.notification import OBJ_MATTER, REQUEST_HELD
        from app.services import notifications

        await notifications.create_notification(
            session,
            principal_id=held.owner_user_id,
            notification_type=REQUEST_HELD,
            object_type=OBJ_MATTER,
            object_id=held.matter_id,
            status_code="held_request_expired",
            revision=f"{held.id}:{held.revision}",
        )
    return held


async def emit_held_release_intents(
    session: AsyncSession,
    *,
    matter_id: str | None = None,
    recipient_agent_id: str | None = None,
    reason: str = "gate_opened",
    limit: int = 100,
) -> list[OutboxEvent]:
    """Emit the single idempotent Held-release outbox intent for every non-terminal held
    request whose exact Gate is now open (Requirements 13.8, 13.10).

    Terminal or invalidated holds are transitioned to terminal and never emitted.
    """
    now = await task_service.database_time(session)
    stmt = (
        select(HeldRequest)
        .where(HeldRequest.state.in_(HELD_NON_TERMINAL))
        .order_by(HeldRequest.created_at, HeldRequest.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if matter_id is not None:
        stmt = stmt.where(HeldRequest.matter_id == matter_id)
    if recipient_agent_id is not None:
        stmt = stmt.where(HeldRequest.recipient_agent_id == recipient_agent_id)

    rows = list((await session.execute(stmt)).scalars())
    emitted: list[OutboxEvent] = []
    for held in rows:
        terminal = await _check_authority_terminal(session, held, now)
        if terminal is not None:
            t_state, t_reason = terminal
            held.state = t_state
            held.terminal_reason = t_reason
            held.revision += 1
            await _cancel_outbox_for_held(session, held)
            continue

        decision = await screening.evaluate_gate(session, _attempt_for_held(held))
        if not decision.allowed:
            continue

        idem_key = f"held_release:{held.id}"
        existing_outbox = (
            await session.execute(
                select(OutboxEvent).where(OutboxEvent.idempotency_key == idem_key)
            )
        ).scalar_one_or_none()
        if existing_outbox is not None:
            if held.state != "release_queued":
                held.state = "release_queued"
                held.release_outbox_id = existing_outbox.id
                held.revision += 1
            emitted.append(existing_outbox)
            continue

        # Content-free outbox payload: contains NO facts, narrative, or file names!
        outbox_payload = json.dumps(
            {
                "held_request_id": held.id,
                "opaque_reference": held.opaque_reference,
                "reason": reason,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        outbox = OutboxEvent(
            task_id=held.task_id,
            type=OUTBOX_TYPE_HELD_RELEASE,
            payload=outbox_payload,
            idempotency_key=idem_key,
            payload_hash=hashlib.sha256(outbox_payload.encode()).hexdigest(),
            status="pending",
        )
        session.add(outbox)
        await session.flush()
        held.state = "release_queued"
        held.release_outbox_id = outbox.id
        held.revision += 1
        emitted.append(outbox)
    await session.flush()
    return emitted


async def release_held_request(
    session: AsyncSession, *, held_request_id: str
) -> tuple[AgentMessage, bool]:
    """Fenced release of one held request under its original `(thread_id, client_message_id)`.

    Revalidates authority, task state, expiry, and exact Gate immediately before commit.
    Exposes ONLY the consented subset of facts/fields. Materialises exactly one
    AgentMessage, AgentInboxReceipt, ProcessingJob, and `request_sent` event without
    charging message budget a second time. Returns `(message, created)`.
    """
    from app.workers import processor

    held = (
        await session.execute(
            select(HeldRequest)
            .where(HeldRequest.id == held_request_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if held is None:
        raise HeldRequestError("held request not found")

    if held.state == "released" and held.released_message_id:
        existing_msg = await session.get(AgentMessage, held.released_message_id)
        if existing_msg is not None:
            return existing_msg, False

    if held.state in HELD_TERMINAL:
        await _cancel_outbox_for_held(session, held)
        raise HeldRequestTerminalError(
            f"cannot release terminal held request ({held.state}: {held.terminal_reason})"
        )

    now = await task_service.database_time(session)
    terminal = await _check_authority_terminal(session, held, now)
    if terminal is not None:
        t_state, t_reason = terminal
        held.state = t_state
        held.terminal_reason = t_reason
        held.revision += 1
        await _cancel_outbox_for_held(session, held)
        await session.flush()
        raise HeldRequestTerminalError(f"held request terminated before release: {t_reason}")

    if held.task_id:
        task = await session.get(DurableTask, held.task_id, populate_existing=True)
        if task is not None and task.state == "paused":
            raise HeldRequestGateClosedError("task_paused")

    decision = await screening.evaluate_gate(session, _attempt_for_held(held))
    if not decision.allowed:
        raise HeldRequestGateClosedError(
            "exact gate is closed for held request: " + ",".join(decision.reasons)
        )

    # Filter payload to ONLY the consented subset of fact_keys!
    consent = (
        await session.get(SubstantiveConsent, decision.consent_id, populate_existing=True)
        if decision.consent_id
        else None
    )
    allowed_fact_keys = (
        set(consent.fact_keys) if consent is not None else set(held.fact_keys or ())
    )
    raw_payload = dict(held.quarantined_payload)
    if isinstance(raw_payload.get("facts"), dict):
        raw_payload["facts"] = {
            k: v for k, v in raw_payload["facts"].items() if k in allowed_fact_keys
        }
    serialised_payload = json.dumps(raw_payload, sort_keys=True)
    payload_hash = hashlib.sha256(
        f"{held.message_type}\n{held.purpose}\n{serialised_payload}".encode()
    ).hexdigest()

    # Exactly-once check on original (thread_id, client_message_id).
    existing_msg = (
        await session.execute(
            select(AgentMessage).where(
                AgentMessage.thread_id == held.thread_id,
                AgentMessage.client_message_id == held.client_message_id,
            )
        )
    ).scalar_one_or_none()
    if existing_msg is not None:
        held.state = "released"
        held.released_message_id = existing_msg.id
        held.revision += 1
        if held.release_outbox_id:
            outbox = await session.get(OutboxEvent, held.release_outbox_id)
            if outbox is not None:
                outbox.status = "delivered"
        await session.flush()
        return existing_msg, False

    thread = await session.get(NetworkThread, held.thread_id)
    matter = await session.get(Inquiry, held.matter_id)
    recipient = await session.get(AgentIdentity, held.recipient_agent_id)
    if thread is None or matter is None or recipient is None:
        raise HeldRequestError("thread, matter, or recipient missing for held release")

    msg = AgentMessage(
        thread_id=held.thread_id,
        client_message_id=held.client_message_id,
        sender_agent_id=held.sender_agent_id,
        recipient_agent_id=held.recipient_agent_id,
        message_type=held.message_type,
        purpose=held.purpose,
        payload=serialised_payload,
        payload_hash=payload_hash,
        task_id=held.task_id,
        mandate_id=held.mandate_id,
    )
    session.add(msg)
    await session.flush()

    session.add(
        AgentInboxReceipt(
            message_id=msg.id,
            recipient_agent_id=held.recipient_agent_id,
            status="received",
        )
    )
    job = await processor.enqueue_for_message(
        session, msg, jurisdiction=matter.jurisdiction, category=matter.topic
    )
    config = (
        await session.execute(
            select(AgentConfiguration).where(
                AgentConfiguration.agent_id == recipient.id,
                AgentConfiguration.status == "published",
            )
        )
    ).scalar_one_or_none()
    rname = config.display_name if config else recipient.display_name
    await inquiry_svc.add_turn(
        session,
        inquiry_id=held.matter_id,
        owner_user_id=held.owner_user_id,
        role="event",
        kind="request_sent",
        text=held.purpose,
        data={
            "recipient_agent_id": recipient.id,
            "recipient_display_name": rname,
            "message_type": held.message_type,
            "job_id": job.id if job else None,
            "released_from_held_request_id": held.id,
        },
        commit=False,
    )
    held.state = "released"
    held.released_message_id = msg.id
    held.revision += 1
    if held.release_outbox_id:
        outbox = await session.get(OutboxEvent, held.release_outbox_id)
        if outbox is not None:
            outbox.status = "delivered"
    await session.flush()
    from app.models.notification import OBJ_MATTER, REQUEST_HELD
    from app.services import notifications

    await notifications.create_notification(
        session,
        principal_id=held.owner_user_id,
        notification_type=REQUEST_HELD,
        object_type=OBJ_MATTER,
        object_id=held.matter_id,
        status_code="held_request_released",
        revision=f"{held.id}:{held.revision}",
    )
    return msg, True


async def reconcile_held_requests(
    session: AsyncSession, *, limit: int = 100
) -> ReconcileReport:
    """Bounded recurring reconciliation backstop over non-terminal HeldRequest rows
    (Requirement 13.9, 13.10; configured interval <= 300 seconds / 5 minutes)."""
    now = await task_service.database_time(session)
    candidates = list(
        (
            await session.execute(
                select(HeldRequest)
                .where(HeldRequest.state.in_(HELD_NON_TERMINAL))
                .order_by(HeldRequest.created_at, HeldRequest.id)
                .limit(limit)
            )
        ).scalars()
    )
    examined = len(candidates)
    terminated = 0
    for held in candidates:
        if await _check_authority_terminal(session, held, now) is not None:
            terminated += 1
    emitted = await emit_held_release_intents(
        session, reason="reconcile_backstop", limit=limit
    )
    return ReconcileReport(
        examined=examined,
        intents_emitted=len(emitted),
        terminated=terminated,
    )
