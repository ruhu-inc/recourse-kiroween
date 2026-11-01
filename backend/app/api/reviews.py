"""Review inbox and decisions (R14).

A professional sees reviews addressed to agents they own, and approves or rejects
them. Approval binds the exact content (review_service enforces the hash check).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    ApproveReviewRequest,
    ReviewDecisionResponse,
    ReviewInboxResponse,
    ReviewItem,
)
from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.identity import AgentIdentity
from app.models.network import HumanReview
from app.services import review_service as rv

router = APIRouter(prefix="/v1", tags=["reviews"])


@router.get("/reviews/inbox", response_model=ReviewInboxResponse)
async def review_inbox(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ReviewInboxResponse:
    # Reviews whose reviewing agent is owned by this professional, still pending.
    owned_agents = (
        await session.execute(
            select(AgentIdentity.id).where(AgentIdentity.owner_user_id == principal.user_id)
        )
    ).scalars().all()
    if not owned_agents:
        return ReviewInboxResponse(reviews=[])
    rows = (
        await session.execute(
            select(HumanReview).where(
                HumanReview.reviewer_agent_id.in_(owned_agents),
                HumanReview.state == "pending",
            )
        )
    ).scalars().all()
    return ReviewInboxResponse(reviews=[
        ReviewItem(
            review_id=r.id, reviewer_agent_id=r.reviewer_agent_id,
            recipient_agent_id=r.recipient_agent_id, draft_content=r.draft_content,
            content_hash=r.content_hash, state=r.state,
        )
        for r in rows
    ])


@router.post("/reviews/{review_id}/approve", response_model=ReviewDecisionResponse)
async def approve_review(
    review_id: str,
    body: ApproveReviewRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ReviewDecisionResponse:
    try:
        outcome = await rv.approve(
            session, review_id=review_id, reviewer_user_id=principal.user_id,
            approved_content=body.approved_content,
        )
    except rv.ReviewAuthorityError as exc:
        raise not_found() from exc
    except rv.ReviewStateError as exc:
        raise Problem(409, "review_state", str(exc)) from exc
    return ReviewDecisionResponse(
        review_id=outcome.review_id, state=outcome.state,
        sent_message_id=outcome.sent_message_id,
    )


@router.post("/reviews/{review_id}/reject", response_model=ReviewDecisionResponse)
async def reject_review(
    review_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ReviewDecisionResponse:
    try:
        outcome = await rv.reject(
            session, review_id=review_id, reviewer_user_id=principal.user_id
        )
    except rv.ReviewAuthorityError as exc:
        raise not_found() from exc
    except rv.ReviewStateError as exc:
        raise Problem(409, "review_state", str(exc)) from exc
    return ReviewDecisionResponse(
        review_id=outcome.review_id, state=outcome.state, sent_message_id=None,
    )
