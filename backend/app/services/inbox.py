"""Authenticated peer-message inbox (R10, R13, docs/08).

Core invariants enforced here:
- The sender is the authenticated agent principal. A body-supplied sender id that
  disagrees is rejected (never trusted).
- Messages are deduplicated by (thread, client_message_id): a duplicate inbound
  creates one logical message and one receipt.
- A message inside a mandate must name an allowed recipient and an allowed type;
  disclosure of a fact key outside the mandate's shareable set is refused.
- Delivery (a receipt) is distinct from a substantive response.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.network import (
    AgentInboxReceipt,
    AgentMandate,
    AgentMessage,
    NetworkThread,
)


class SenderMismatchError(RuntimeError):
    """The authenticated principal does not match the claimed sender (docs/08)."""


class MandateViolationError(RuntimeError):
    """Recipient, message type, or disclosed fact falls outside the mandate."""


@dataclass(frozen=True)
class OutboundMessage:
    thread_id: str
    client_message_id: str
    recipient_agent_id: str
    message_type: str
    purpose: str
    payload: str = "{}"
    task_id: str | None = None
    mandate_id: str | None = None
    in_reply_to: str | None = None
    correlation_id: str | None = None
    # Fact keys this message would disclose (checked against mandate).
    disclosed_fact_keys: tuple[str, ...] = ()


def _csv(value: str) -> set[str]:
    return {v.strip() for v in value.split(",") if v.strip()}


async def _check_mandate(
    session: AsyncSession, mandate_id: str, msg: OutboundMessage
) -> None:
    mandate = await session.get(AgentMandate, mandate_id)
    if mandate is None or mandate.state != "active":
        raise MandateViolationError("mandate not active")
    allowed_recipients = _csv(mandate.allowed_recipient_agent_ids)
    if allowed_recipients and msg.recipient_agent_id not in allowed_recipients:
        raise MandateViolationError(f"recipient {msg.recipient_agent_id} not in mandate")
    allowed_types = _csv(mandate.allowed_message_types)
    if allowed_types and msg.message_type not in allowed_types:
        raise MandateViolationError(f"message type {msg.message_type} not in mandate")
    shareable = _csv(mandate.shareable_fact_keys)
    leaked = set(msg.disclosed_fact_keys) - shareable
    if leaked:
        raise MandateViolationError(f"facts outside mandate: {sorted(leaked)}")


async def send_message(
    session: AsyncSession,
    *,
    authenticated_agent_id: str,
    msg: OutboundMessage,
) -> AgentMessage:
    """Send a typed peer message as the authenticated agent.

    Dedup by (thread, client_message_id): a repeat returns the existing message
    without creating a second row or a second receipt.
    """
    thread = await session.get(NetworkThread, msg.thread_id)
    if thread is None:
        raise MandateViolationError("thread not found")

    # Sender is the authenticated principal. It must be a participant.
    if authenticated_agent_id not in (thread.initiator_agent_id, thread.recipient_agent_id):
        raise SenderMismatchError("authenticated agent is not a thread participant")

    # Control messages (cancel) bypass mandate checks (owner authority, docs/08).
    if msg.mandate_id and msg.message_type != "cancel":
        await _check_mandate(session, msg.mandate_id, msg)

    # Deduplicate.
    existing = (
        await session.execute(
            select(AgentMessage).where(
                AgentMessage.thread_id == msg.thread_id,
                AgentMessage.client_message_id == msg.client_message_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    row = AgentMessage(
        thread_id=msg.thread_id,
        client_message_id=msg.client_message_id,
        sender_agent_id=authenticated_agent_id,
        recipient_agent_id=msg.recipient_agent_id,
        task_id=msg.task_id,
        mandate_id=msg.mandate_id,
        message_type=msg.message_type,
        in_reply_to=msg.in_reply_to,
        correlation_id=msg.correlation_id,
        purpose=msg.purpose,
        payload=msg.payload,
    )
    session.add(row)
    try:
        await session.flush()
    except IntegrityError:
        # A concurrent duplicate won the race; return the committed one.
        await session.rollback()
        return (
            await session.execute(
                select(AgentMessage).where(
                    AgentMessage.thread_id == msg.thread_id,
                    AgentMessage.client_message_id == msg.client_message_id,
                )
            )
        ).scalar_one()

    receipt = AgentInboxReceipt(
        message_id=row.id,
        recipient_agent_id=msg.recipient_agent_id,
        status="received",
    )
    session.add(receipt)
    await session.commit()
    return row


async def thread_messages(session: AsyncSession, thread_id: str) -> list[AgentMessage]:
    result = await session.execute(
        select(AgentMessage)
        .where(AgentMessage.thread_id == thread_id)
        .order_by(AgentMessage.created_at)
    )
    return list(result.scalars().all())
