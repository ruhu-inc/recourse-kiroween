"""Human review and takeover (R14).

Approval is bound to the exact review record:
- delivery goes to the review's own thread, in reply to its originating message
  (never "the first thread between these agents");
- the originating request must be unchanged (payload hash) and the configuration
  it was prepared under must still be the published one; otherwise the review is
  invalidated;
- the approved text must match the reviewed content hash; edits invalidate;
- only a user who may act for the reviewing agent with the 'review' permission
  may decide. Silence or timeout never approves.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import NoReturn

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity
from app.models.network import AgentMessage, HumanReview, NetworkThread
from app.models.professional import AgentConfiguration
from app.services import inbox as inbox_svc
from app.services.authority import PERM_REVIEW, can_act_for_agent
from app.services.inquiry_service import _load_owned

APPROVED = "approved"
REJECTED = "rejected"
INVALIDATED = "invalidated"
PENDING = "pending"


class ReviewAuthorityError(RuntimeError):
    """Actor may not decide this review."""


class ReviewStateError(RuntimeError):
    """The review is not in a state that permits this action."""


@dataclass(frozen=True)
class ReviewOutcome:
    review_id: str
    state: str
    sent_message_id: str | None


async def _authorised_review(
    session: AsyncSession, review_id: str, reviewer_user_id: str
) -> HumanReview:
    review = await session.get(HumanReview, review_id)
    if review is None:
        raise ReviewAuthorityError("review not accessible")
    agent = await session.get(AgentIdentity, review.reviewer_agent_id)
    if agent is None or not await can_act_for_agent(
        session, reviewer_user_id, agent, PERM_REVIEW
    ):
        raise ReviewAuthorityError("not authorised to review for this agent")
    thread = await session.get(NetworkThread, review.thread_id)
    if thread is not None and thread.matter_id:
        initiator = await session.get(AgentIdentity, thread.initiator_agent_id)
        if initiator is not None and initiator.owner_user_id:
            await _load_owned(session, thread.matter_id, initiator.owner_user_id, lock=True)
    review = (
        await session.execute(
            select(HumanReview).where(HumanReview.id == review_id)
            .with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one()
    return review


async def _invalidate(session: AsyncSession, review: HumanReview, reason: str) -> NoReturn:
    review.state = INVALIDATED
    await session.commit()
    raise ReviewStateError(f"review invalidated: {reason}")


async def approve(
    session: AsyncSession, *, review_id: str, reviewer_user_id: str,
    approved_content: str,
) -> ReviewOutcome:
    review = await _authorised_review(session, review_id, reviewer_user_id)
    if review.state != PENDING:
        raise ReviewStateError(f"review is {review.state}, not pending")

    if hashlib.sha256(approved_content.encode()).hexdigest() != review.content_hash:
        await _invalidate(session, review, "content edited; create a new review")

    thread = await session.get(NetworkThread, review.thread_id)
    origin = await session.get(AgentMessage, review.originating_message_id)
    if (
        thread is None or origin is None or origin.thread_id != thread.id
        or thread.recipient_agent_id != review.reviewer_agent_id
        or thread.initiator_agent_id != review.recipient_agent_id
    ):
        await _invalidate(session, review, "originating thread or request is missing")
    if origin.payload_hash != review.originating_payload_hash:
        await _invalidate(session, review, "originating request changed")
    config = await session.get(AgentConfiguration, review.configuration_id)
    if config is None or config.status != "published":
        await _invalidate(session, review, "configuration is no longer published")

    msg, _ = await inbox_svc.stage_message(
        session, authenticated_agent_id=review.reviewer_agent_id,
        msg=inbox_svc.OutboundMessage(
            thread_id=thread.id, client_message_id=f"reviewed_{review.id}",
            recipient_agent_id=thread.initiator_agent_id,
            message_type="result", purpose="lawyer-reviewed response",
            payload=json.dumps({"text": approved_content}),
            in_reply_to=origin.id,
        ),
    )
    msg.provenance = "human_reviewed"
    review.state = APPROVED
    review.decided_by_user_id = reviewer_user_id
    review.sent_message_id = msg.id
    # Persist the reply on the requester's matter timeline (same transaction).
    if thread.matter_id:
        from app.services import inquiry_service as inquiry_svc
        initiator = await session.get(AgentIdentity, thread.initiator_agent_id)
        if initiator is not None and initiator.owner_user_id:
            await inquiry_svc.add_turn(
                session, inquiry_id=thread.matter_id,
                owner_user_id=initiator.owner_user_id, role="event", kind="reply",
                data={
                    "outcome": "answered", "provenance": "human_reviewed",
                    "recipient_agent_id": review.reviewer_agent_id,
                    "reply_message_id": msg.id,
                },
                commit=False,
            )
    await session.commit()
    return ReviewOutcome(review.id, APPROVED, msg.id)


async def reject(
    session: AsyncSession, *, review_id: str, reviewer_user_id: str
) -> ReviewOutcome:
    review = await _authorised_review(session, review_id, reviewer_user_id)
    if review.state != PENDING:
        raise ReviewStateError(f"review is {review.state}, not pending")
    review.state = REJECTED
    review.decided_by_user_id = reviewer_user_id
    await session.commit()
    return ReviewOutcome(review.id, REJECTED, None)
