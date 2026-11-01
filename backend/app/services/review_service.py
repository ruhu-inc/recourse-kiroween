"""Human review and takeover (R14).

A professional reviews a held substantive response. Approval:
- binds to the EXACT content hash; if the reviewer edits the text, the hash
  changes and the prior review is invalidated (a new review is required),
- sends the approved content as a message attributed 'human_reviewed' with the
  reviewing professional recorded,
- is authorised only for the professional who owns the reviewing agent.

Silence/timeout never approves. Rejection sends nothing.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity
from app.models.network import HumanReview, NetworkThread
from app.services import inbox as inbox_svc

APPROVED = "approved"
REJECTED = "rejected"
INVALIDATED = "invalidated"
PENDING = "pending"


class ReviewAuthorityError(RuntimeError):
    """Actor is not the professional who owns the reviewing agent."""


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
    if agent is None or agent.owner_user_id != reviewer_user_id:
        raise ReviewAuthorityError("not the reviewing professional")
    return review


async def approve(
    session: AsyncSession, *, review_id: str, reviewer_user_id: str,
    approved_content: str,
) -> ReviewOutcome:
    """Approve the exact reviewed content and send it as human_reviewed.

    The caller passes the content they are approving. If it does not match the
    draft's content hash (i.e. it was edited), the review is invalidated and a
    new review is required — approval never applies to unseen text (R14).
    """
    review = await _authorised_review(session, review_id, reviewer_user_id)
    if review.state != PENDING:
        raise ReviewStateError(f"review is {review.state}, not pending")

    if hashlib.sha256(approved_content.encode()).hexdigest() != review.content_hash:
        # Edited text invalidates the review; a fresh review must be created.
        review.state = INVALIDATED
        await session.commit()
        raise ReviewStateError("content edited; review invalidated, create a new review")

    thread = await _thread_for(session, review)
    msg = await inbox_svc.send_message(
        session, authenticated_agent_id=review.reviewer_agent_id,
        msg=inbox_svc.OutboundMessage(
            thread_id=thread.id, client_message_id=f"reviewed_{review.id}",
            recipient_agent_id=review.recipient_agent_id,
            message_type="result", purpose="lawyer-reviewed response",
            payload=f'{{"text": {_json_str(approved_content)}}}',
        ),
    )
    msg.provenance = "human_reviewed"  # attributed to the reviewing professional
    review.state = APPROVED
    review.decided_by_user_id = reviewer_user_id
    review.sent_message_id = msg.id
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
    return ReviewOutcome(review.id, REJECTED, None)  # nothing sent


async def _thread_for(session: AsyncSession, review: HumanReview) -> NetworkThread:
    # Find the thread between the reviewing agent and the recipient.
    from sqlalchemy import or_, select

    thread = (
        await session.execute(
            select(NetworkThread).where(
                or_(
                    (NetworkThread.initiator_agent_id == review.recipient_agent_id)
                    & (NetworkThread.recipient_agent_id == review.reviewer_agent_id),
                    (NetworkThread.initiator_agent_id == review.reviewer_agent_id)
                    & (NetworkThread.recipient_agent_id == review.recipient_agent_id),
                )
            )
        )
    ).scalars().first()
    if thread is None:
        raise ReviewStateError("no thread for this review")
    return thread


def _json_str(s: str) -> str:
    import json

    return json.dumps(s)
