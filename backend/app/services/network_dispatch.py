"""Route an inbound peer message to the recipient professional agent (R09/R16).

The receiving agent handles the request under ITS OWN published policy — the
server resolves the recipient's configuration, never anything in the message.
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.base import ModelProvider
from app.models.identity import AgentIdentity
from app.models.network import AgentMessage
from app.services import professional_agent as pa


class NotAProfessionalRecipientError(RuntimeError):
    """The recipient is not a professional agent."""


async def dispatch_inbound(
    session: AsyncSession,
    provider: ModelProvider,
    *,
    message: AgentMessage,
    jurisdiction: str | None = None,
    category: str | None = None,
) -> pa.ProfessionalReply:
    recipient = await session.get(AgentIdentity, message.recipient_agent_id)
    if recipient is None or recipient.agent_type not in ("firm", "lawyer"):
        raise NotAProfessionalRecipientError("recipient is not a professional agent")
    return await pa.handle_request(
        session, provider, inbound=message, jurisdiction=jurisdiction, category=category
    )
