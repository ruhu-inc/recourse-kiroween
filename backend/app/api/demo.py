"""Demonstration seeding (R15) — development/demo only.

Creates two clearly-labelled DEMONSTRATION firm agents so the multi-agent journey
is visible without onboarding real professionals. These personas are explicitly
marked demo_only and must never be presented as representing a real lawyer who
has not consented. Disabled outside development/demo environments.
"""
from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import FirmReplyRequest, FirmReplyResponse, MessageView, ReviewGateView
from app.core.auth import Principal, get_principal
from app.core.config import Settings, get_settings
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.identity import AgentIdentity
from app.models.network import HumanReview, NetworkThread
from app.services import inbox as inbox_svc
from app.services.network_setup import create_firm_agent

router = APIRouter(prefix="/v1/demo", tags=["demo"])


class DemoFirm(BaseModel):
    agent_id: str
    display_name: str
    verification_state: str


class DemoFirmsResponse(BaseModel):
    firms: list[DemoFirm]
    note: str


@router.post("/firms", response_model=DemoFirmsResponse)
async def seed_demo_firms(
    _: Principal = Depends(get_principal),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> DemoFirmsResponse:
    if settings.environment not in ("development", "demo"):
        raise Problem(403, "demo_disabled", "demo seeding is disabled in this environment")

    names = ["Demo Firm A (demonstration)", "Demo Firm B (demonstration)"]
    firms: list[DemoFirm] = []
    for name in names:
        # Idempotent: reuse an existing demo firm with this display name.
        existing = (
            await session.execute(
                select(AgentIdentity).where(
                    AgentIdentity.display_name == f"{name} Assistant",
                    AgentIdentity.agent_type == "firm",
                )
            )
        ).scalar_one_or_none()
        agent = existing
        if agent is None:
            created = await create_firm_agent(session, name)
            agent = created.agent
        firms.append(DemoFirm(
            agent_id=agent.id, display_name=agent.display_name,
            verification_state=agent.verification_state,
        ))
    return DemoFirmsResponse(
        firms=firms,
        note=("These are clearly-labelled demonstration firm agents, not real "
              "lawyers. They exist so the multi-agent journey can be shown."),
    )


@router.post("/firm-reply")
async def demo_firm_reply(
    body: FirmReplyRequest,
    _: Principal = Depends(get_principal),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> FirmReplyResponse:
    if settings.environment not in ("development", "demo"):
        raise Problem(403, "demo_disabled", "demo firm replies are disabled here")

    thread = await session.get(NetworkThread, body.thread_id)
    if thread is None:
        raise not_found()
    firm = await session.get(AgentIdentity, body.firm_agent_id)
    if firm is None or firm.agent_type != "firm":
        raise not_found()

    if body.kind == "service_information":
        # Automated-under-policy reply: an attributed result message to the initiator.
        msg = await inbox_svc.send_message(
            session, authenticated_agent_id=body.firm_agent_id,
            msg=inbox_svc.OutboundMessage(
                thread_id=body.thread_id, client_message_id=body.client_message_id,
                recipient_agent_id=thread.initiator_agent_id,
                message_type="result", purpose=body.purpose,
                payload='{"handles": true}',
            ),
        )
        msg.provenance = "automated_policy"
        await session.commit()
        return FirmReplyResponse(
            message=MessageView(
                id=msg.id, client_message_id=msg.client_message_id,
                sender_agent_id=msg.sender_agent_id, recipient_agent_id=msg.recipient_agent_id,
                message_type=msg.message_type, purpose=msg.purpose, provenance=msg.provenance,
            ),
            review_gate=None,
        )

    if body.kind == "review_request":
        # Substantive response requires a lawyer-review gate bound to exact content.
        content = body.substantive_content or "A substantive response requiring review."
        review = HumanReview(
            task_id=None, reviewer_agent_id=body.firm_agent_id,
            content_hash=hashlib.sha256(content.encode()).hexdigest(),
            recipient_agent_id=thread.initiator_agent_id, state="pending",
        )
        session.add(review)
        await session.commit()
        return FirmReplyResponse(
            message=None,
            review_gate=ReviewGateView(
                review_id=review.id, task_id=review.task_id,
                reviewer_agent_id=review.reviewer_agent_id, state=review.state,
                content_hash=review.content_hash,
            ),
        )

    raise Problem(400, "bad_kind", "kind must be service_information or review_request")
