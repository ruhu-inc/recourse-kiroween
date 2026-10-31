"""Route an inbound peer message to the recipient professional agent (R09/R16).

When a personal agent sends a typed request to a firm/lawyer agent, the receiving
agent handles it under ITS OWN published policy — the server resolves the
recipient's published configuration rather than trusting anything in the message.
This is what connects the two real agent sides over the network.
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.base import ModelProvider
from app.models.identity import AgentIdentity
from app.models.network import AgentMessage
from app.services import professional_agent as pa
from app.services import professional_service as prof


class NotAProfessionalRecipientError(RuntimeError):
    """The recipient is not a professional agent with a published config."""


async def dispatch_inbound(
    session: AsyncSession,
    provider: ModelProvider,
    *,
    message: AgentMessage,
    jurisdiction: str | None = None,
) -> pa.ProfessionalReply:
    """Handle an inbound peer request by invoking the recipient professional agent.

    The recipient's published configuration and delegation policy decide the
    outcome; a reply or a review gate is produced by professional_agent.
    """
    recipient = await session.get(AgentIdentity, message.recipient_agent_id)
    if recipient is None or recipient.agent_type not in ("firm", "lawyer"):
        raise NotAProfessionalRecipientError("recipient is not a professional agent")

    config = await prof.published_config_for_agent(session, recipient.id)
    if config is None:
        raise pa.NoPublishedConfigError("recipient has no published configuration")

    # Extract the question from the message payload or purpose.
    question = message.purpose or ""
    import json

    try:
        payload = json.loads(message.payload or "{}")
        question = payload.get("question", question)
    except json.JSONDecodeError:
        pass

    return await pa.handle_request(
        session, provider,
        thread_id=message.thread_id,
        professional_agent_id=recipient.id,
        profile_id=config.profile_id,
        request_type=message.message_type,
        question=question,
        jurisdiction=jurisdiction,
        # Deterministic reply id derived from the inbound message for idempotency.
        client_message_id=f"reply_{message.id}",
    )
