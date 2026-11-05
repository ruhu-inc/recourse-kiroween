"""Authenticated peer-message inbox (R10, R13, docs/08).

Authority is resolved by the server, never by the caller:
- Sender must be a thread participant AND the recipient must be the OTHER
  participant of that thread.
- A personal agent's outbound request REQUIRES an active, unexpired mandate whose
  grantee is the sender and that names the recipient and message type. Omitting
  the mandate id does not skip the check; it fails.
- Disclosure is bound to the actual payload: the server builds the shared-facts
  block from the mandate matter's CONFIRMED facts restricted to the mandate's
  shareable keys. Caller-supplied values are never sent. Free text is rejected if
  it contains the value of any confirmed matter fact outside the shareable set.
- The mandate message budget is reserved atomically (guarded UPDATE ... RETURNING)
  in the same transaction as the message insert.
- Professional agents may reply only inside an existing thread with its
  initiator; their content is their own generated output.
- Cancel is owner control authority and needs no mandate (docs/08 section 8).
- Messages deduplicate by (thread, client_message_id); a retry with a different
  payload is a conflict, and a retry never re-spends budget.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity
from app.models.inquiry import Fact
from app.models.network import (
    AgentInboxReceipt,
    AgentMandate,
    AgentMessage,
    NetworkThread,
)
from app.services.inquiry_service import _load_owned

CONTROL_TYPES = {"cancel"}
PERSONAL_REQUEST_TYPES = {
    "capability_query", "service_query", "research_request", "review_request",
    "clarification_request", "proposal",
}
PROFESSIONAL_REPLY_TYPES = {
    "result", "clarification_request", "task_update", "receipt", "error", "proposal",
}
_MIN_LEAK_LEN = 3


class SenderMismatchError(RuntimeError):
    """The authenticated principal is not a valid sender for this thread."""


class MandateViolationError(RuntimeError):
    """Missing/invalid authority, out-of-scope disclosure, or exhausted budget."""


class DuplicateConflictError(RuntimeError):
    """A retry reused a client_message_id with a different payload."""


@dataclass(frozen=True)
class OutboundMessage:
    thread_id: str
    client_message_id: str
    recipient_agent_id: str
    message_type: str
    purpose: str
    # Free-text question (personal agent) or generated content (professional).
    payload: str = "{}"
    task_id: str | None = None
    mandate_id: str | None = None
    in_reply_to: str | None = None
    correlation_id: str | None = None
    # Fact KEYS the sender asks to share. Values are resolved server-side.
    disclosed_fact_keys: tuple[str, ...] = ()


def _csv(value: str) -> set[str]:
    return {v.strip() for v in value.split(",") if v.strip()}


def _hash(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


async def _confirmed_matter_facts(session: AsyncSession, matter_id: str) -> dict[str, str]:
    rows = (
        await session.execute(
            select(Fact).where(
                Fact.inquiry_id == matter_id, Fact.confirmation_state == "confirmed"
            )
        )
    ).scalars().all()
    return {f.key: f.value for f in rows}


async def _authorise_personal_request(
    session: AsyncSession, sender_id: str, msg: OutboundMessage
) -> tuple[AgentMandate, str]:
    """Return the mandate and the server-built payload, or raise."""
    if not msg.mandate_id:
        raise MandateViolationError("a mandate is required for this request")
    mandate = await session.get(AgentMandate, msg.mandate_id)
    if mandate is not None and mandate.grantee_agent_id == sender_id:
        if mandate.matter_id:
            await _load_owned(session, mandate.matter_id, mandate.grantor_user_id, lock=True)
        mandate = (
            await session.execute(
                select(AgentMandate).where(AgentMandate.id == msg.mandate_id)
                .with_for_update().execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
    if mandate is None or mandate.state != "active":
        raise MandateViolationError("mandate not active")
    if mandate.needs_reconsent:
        # A shareable fact was corrected after the grant but before use; the
        # stricter option requires the user to re-preview and re-consent.
        raise MandateViolationError("mandate needs re-consent after a fact correction")
    if mandate.expires_at and mandate.expires_at < date.today().isoformat():
        raise MandateViolationError("mandate expired")
    if mandate.grantee_agent_id != sender_id:
        raise MandateViolationError("mandate was not granted to this agent")
    if msg.recipient_agent_id not in _csv(mandate.allowed_recipient_agent_ids):
        raise MandateViolationError("recipient not named in mandate")
    if msg.message_type not in _csv(mandate.allowed_message_types):
        raise MandateViolationError("message type not permitted by mandate")

    # The question is bound by the preview the user confirmed: a mandate carries
    # the exact question text, and the send must ask exactly that. This closes
    # the gap where the UI could send a different (or empty) question than the
    # one the user consented to in the disclosure preview.
    # Fail closed: a legacy mandate with no bound question cannot send, because
    # nothing records what the user consented to ask.
    if not (mandate.question or "").strip():
        raise MandateViolationError(
            "mandate has no confirmed question; re-consent required"
        )
    if (msg.payload or "").strip() != mandate.question.strip():
        raise MandateViolationError(
            "question differs from the one confirmed in the disclosure preview"
        )
    shareable = _csv(mandate.shareable_fact_keys)
    requested = set(msg.disclosed_fact_keys)
    if not requested <= shareable:
        raise MandateViolationError(f"facts outside mandate: {sorted(requested - shareable)}")

    facts = await _confirmed_matter_facts(session, mandate.matter_id) if mandate.matter_id else {}
    if requested and not mandate.matter_id:
        raise MandateViolationError("mandate has no matter; no facts may be shared")

    # Leak check: free text must not carry any confirmed non-shareable value.
    free_text = f"{msg.purpose}\n{msg.payload}".lower()
    for key, value in facts.items():
        if key in shareable:
            continue
        v = value.strip().lower()
        if len(v) >= _MIN_LEAK_LEN and v in free_text:
            raise MandateViolationError(f"message contains undisclosed fact '{key}'")

    shared = {k: facts[k] for k in sorted(requested) if k in facts}
    payload = json.dumps({"question": msg.payload, "facts": shared}, sort_keys=True)
    return mandate, payload


async def _reserve_budget(session: AsyncSession, mandate_id: str) -> None:
    row = (
        await session.execute(
            text(
                "UPDATE agent_mandates SET messages_used = messages_used + 1 "
                "WHERE id = :id AND state = 'active' AND needs_reconsent = false "
                "AND (expires_at IS NULL OR expires_at >= :today) "
                "AND messages_used < max_messages "
                "RETURNING messages_used"
            ),
            {"id": mandate_id, "today": date.today().isoformat()},
        )
    ).first()
    if row is None:
        raise MandateViolationError("mandate message budget exhausted")


async def send_message(
    session: AsyncSession,
    *,
    authenticated_agent_id: str,
    msg: OutboundMessage,
) -> AgentMessage:
    """Stage and commit a message. See stage_message for the rules."""
    row, _ = await stage_message(session, authenticated_agent_id=authenticated_agent_id,
                                 msg=msg)
    await session.commit()
    return row


async def stage_message(
    session: AsyncSession,
    *,
    authenticated_agent_id: str,
    msg: OutboundMessage,
) -> tuple[AgentMessage, bool]:
    """Validate and stage a message WITHOUT committing, so callers can commit it
    atomically with related work (a processing job, a job completion). Returns
    (message, created) — created is False for an idempotent retry."""
    thread = await session.get(NetworkThread, msg.thread_id)
    if thread is None:
        raise MandateViolationError("thread not found")
    participants = {thread.initiator_agent_id, thread.recipient_agent_id}
    if authenticated_agent_id not in participants:
        raise SenderMismatchError("sender is not a thread participant")
    other = (participants - {authenticated_agent_id}) or {authenticated_agent_id}
    if msg.recipient_agent_id not in other:
        raise SenderMismatchError("recipient is not the other thread participant")

    sender = await session.get(AgentIdentity, authenticated_agent_id)
    if sender is None:
        raise SenderMismatchError("unknown sender")

    mandate: AgentMandate | None = None
    if msg.message_type in CONTROL_TYPES:
        payload = "{}"
    elif sender.agent_type == "personal":
        if msg.message_type not in PERSONAL_REQUEST_TYPES:
            raise MandateViolationError("message type not allowed for a personal agent")
        mandate, payload = await _authorise_personal_request(
            session, authenticated_agent_id, msg
        )
        if thread.matter_id != mandate.matter_id:
            raise MandateViolationError("mandate does not authorise this thread's matter")
    else:
        # Professional agent: reply inside an existing thread to its initiator.
        if authenticated_agent_id != thread.recipient_agent_id:
            raise SenderMismatchError("professional agents may only reply in their threads")
        if msg.message_type not in PROFESSIONAL_REPLY_TYPES:
            raise MandateViolationError("message type not allowed for a professional agent")
        payload = msg.payload

    payload_hash = _hash(f"{msg.message_type}\n{msg.purpose}\n{payload}")

    existing = (
        await session.execute(
            select(AgentMessage).where(
                AgentMessage.thread_id == msg.thread_id,
                AgentMessage.client_message_id == msg.client_message_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.payload_hash != payload_hash:
            raise DuplicateConflictError("client_message_id reused with different content")
        return existing, False  # idempotent retry: no second row, no budget spend

    if mandate is not None:
        await _reserve_budget(session, mandate.id)

    row = AgentMessage(
        thread_id=msg.thread_id,
        client_message_id=msg.client_message_id,
        sender_agent_id=authenticated_agent_id,
        recipient_agent_id=msg.recipient_agent_id,
        task_id=msg.task_id,
        mandate_id=mandate.id if mandate else None,
        message_type=msg.message_type,
        in_reply_to=msg.in_reply_to,
        correlation_id=msg.correlation_id,
        purpose=msg.purpose,
        payload=payload,
        payload_hash=payload_hash,
    )
    session.add(row)
    await session.flush()
    session.add(AgentInboxReceipt(
        message_id=row.id, recipient_agent_id=msg.recipient_agent_id, status="received",
    ))
    await session.flush()
    return row, True


async def thread_messages(session: AsyncSession, thread_id: str) -> list[AgentMessage]:
    result = await session.execute(
        select(AgentMessage)
        .where(AgentMessage.thread_id == thread_id)
        .order_by(AgentMessage.created_at)
    )
    return list(result.scalars().all())
