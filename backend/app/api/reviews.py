"""Review inbox and decisions (R14).

A professional sees reviews addressed to agents they own, and approves or rejects
them. Approval binds the exact content (review_service enforces the hash check).
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    ApproveReviewRequest,
    PrivateDraftItem,
    ReviewDecisionResponse,
    ReviewInboxResponse,
    ReviewItem,
)
from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.identity import AgentIdentity
from app.models.network import AgentMessage, HumanReview, NetworkThread, ProfessionalThreadControl
from app.models.research import LegalAssessmentRevision
from app.research import held_review
from app.services import reply_scope, thread_control
from app.services import review_service as rv
from app.services import task_service as task_svc
from app.services.authority import PERM_REVIEW, agents_user_can_act_for

router = APIRouter(prefix="/v1", tags=["reviews"])


class ConversationControlRequest(BaseModel):
    operation_id: str = Field(min_length=1, max_length=128)
    action: Literal["takeover", "human_reply", "resume"]
    expected_revision: int = Field(ge=0)
    exchange_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    originating_message_id: str = Field(min_length=1, max_length=32)
    text: str = Field(default="", max_length=12000)
    reply_scope: str | None = Field(default=None, max_length=32)


class ApproveHeldAssessmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: StrictInt = Field(ge=1)
    expected_assessment_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_reply_text: str = Field(min_length=1, max_length=32000)


class RejectHeldAssessmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=128)


def _checks_problem(exc: rv.ReviewChecksFailed | thread_control.ReplyChecksFailed) -> Problem:
    """A refused send, with the plain reason the firm member can act on."""
    return Problem(422, "reply_checks_failed", str(exc), reason=exc.reason)


def _scope_problem(exc: reply_scope.ReplyScopeRequired | reply_scope.ScreeningRequired) -> Problem:
    """Refuse a reply that is missing a scope, or is substantive/unknown (task 8.10)."""
    if isinstance(exc, reply_scope.ScreeningRequired):
        return Problem(409, "screening_required", str(exc))
    return Problem(422, "reply_scope_required", str(exc))


@router.get("/human-conversations")
async def human_conversations(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    allowed = await agents_user_can_act_for(session, principal.user_id, PERM_REVIEW)
    controls = list((await session.execute(select(
        ProfessionalThreadControl, AgentIdentity.display_name, AgentIdentity.id,
    ).join(
        NetworkThread, NetworkThread.id == ProfessionalThreadControl.thread_id,
    ).join(AgentIdentity, AgentIdentity.id == NetworkThread.recipient_agent_id,
    ).where(ProfessionalThreadControl.controller_user_id == principal.user_id,
            ProfessionalThreadControl.mode == "human",
            NetworkThread.recipient_agent_id.in_(allowed)).order_by(
                ProfessionalThreadControl.updated_at.desc(),
            ).limit(100))).all()) if allowed else []
    # The receiving agent, the time, and what the conversation is about in the
    # enquirer's words, only while the request is still readable under the
    # person's current permission (the same check as opening the conversation).
    from app.services import handle_service
    handle_of = await handle_service.active_by_agent(
        session, [agent_id for _, _, agent_id in controls])
    subjects: dict[str, str | None] = {}
    for c, _, _ in controls:
        thread = await session.get(NetworkThread, c.thread_id)
        subjects[c.thread_id] = (
            await thread_control.subject(session, thread) if thread is not None else None)
    return {"conversations": [{"review_id": c.review_id, "thread_id": c.thread_id,
                               "revision": c.revision, "agent_display_name": name,
                               "agent_handle": handle_of.get(agent_id),
                               "subject": subjects.get(c.thread_id),
                               "updated_at": c.updated_at.isoformat()}
                              for c, name, agent_id in controls]}


@router.get("/professional-conversations")
async def professional_conversations(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    allowed = await agents_user_can_act_for(session, principal.user_id, PERM_REVIEW)
    threads = []
    if allowed:
        threads = list((await session.execute(select(
            NetworkThread, AgentIdentity.display_name,
        ).join(AgentIdentity, AgentIdentity.id == NetworkThread.recipient_agent_id).where(
            NetworkThread.recipient_agent_id.in_(allowed),
            select(AgentMessage.id).where(AgentMessage.thread_id == NetworkThread.id,
                AgentMessage.sender_agent_id == NetworkThread.initiator_agent_id).exists(),
        ).order_by(NetworkThread.updated_at.desc(), NetworkThread.id).limit(100))).all())
    from app.services import handle_service
    handle_of = await handle_service.active_by_agent(
        session, [t.recipient_agent_id for t, _ in threads])
    subjects = {t.id: await thread_control.subject(session, t) for t, _ in threads}
    return {"conversations": [{"thread_id": t.id, "agent_display_name": name,
                               "agent_handle": handle_of.get(t.recipient_agent_id),
                               "subject": subjects[t.id],
                               "updated_at": t.updated_at.isoformat()} for t, name in threads]}


@router.get("/professional-conversations/{thread_id}")
async def thread_context(
    thread_id: str, before: str | None = None,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await thread_control.context_for_thread(session, thread_id, principal.user_id,
                                                        before=before)
    except rv.ReviewAuthorityError as exc:
        raise not_found() from exc
    except task_svc.TaskOwnershipError as exc:
        raise not_found() from exc
    except (thread_control.ControlConflict, task_svc.TaskStateError) as exc:
        raise Problem(409, "conversation_control", str(exc)) from exc


@router.post("/professional-conversations/{thread_id}")
async def control_thread(
    thread_id: str, body: ConversationControlRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await thread_control.decide(session, None, principal.user_id,
            thread_control.ControlRequest(**body.model_dump()), thread_id=thread_id)
    except (reply_scope.ReplyScopeRequired, reply_scope.ScreeningRequired) as exc:
        raise _scope_problem(exc) from exc
    except thread_control.ReplyChecksFailed as exc:
        raise _checks_problem(exc) from exc
    except (rv.ReviewAuthorityError, task_svc.TaskOwnershipError) as exc:
        raise not_found() from exc
    except (thread_control.ControlConflict, task_svc.TaskStateError) as exc:
        raise Problem(409, "conversation_control", str(exc)) from exc


@router.get("/reviews/{review_id}/conversation")
async def conversation_context(
    review_id: str, before: str | None = None,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await thread_control.context(session, review_id, principal.user_id, before=before)
    except rv.ReviewAuthorityError as exc:
        raise not_found() from exc
    except (thread_control.ControlConflict, task_svc.TaskStateError) as exc:
        raise Problem(409, "conversation_control", str(exc)) from exc


@router.post("/reviews/{review_id}/conversation")
async def control_conversation(
    review_id: str, body: ConversationControlRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await thread_control.decide(session, review_id, principal.user_id,
                                           thread_control.ControlRequest(**body.model_dump()))
    except (reply_scope.ReplyScopeRequired, reply_scope.ScreeningRequired) as exc:
        raise _scope_problem(exc) from exc
    except thread_control.ReplyChecksFailed as exc:
        raise _checks_problem(exc) from exc
    except rv.ReviewAuthorityError as exc:
        raise not_found() from exc
    except task_svc.TaskOwnershipError as exc:
        raise not_found() from exc
    except (rv.ReviewStateError, thread_control.ControlConflict, task_svc.TaskStateError) as exc:
        raise Problem(409, "conversation_control", str(exc)) from exc


@router.get("/reviews/held-assessments")
async def list_held_assessments(
    state: Literal["pending", "approved", "rejected", "invalidated", "expired", "all"] = "all",
    limit: int = Query(default=100, ge=1, le=200),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    items = await held_review.list_held_assessment_reviews(
        session,
        reviewer_user_id=principal.user_id,
        state=None if state == "all" else state,
        limit=limit,
    )
    return {"items": items}


@router.get("/reviews/held-assessments/{review_id}")
async def get_held_assessment(
    review_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await held_review.get_held_assessment_review_detail(
            session,
            review_id=review_id,
            reviewer_user_id=principal.user_id,
        )
    except held_review.HeldReviewAuthorityError as exc:
        raise not_found() from exc
    except held_review.HeldReviewError as exc:
        raise Problem(409, "held_assessment_conflict", str(exc)) from exc


@router.post("/reviews/held-assessments/{review_id}/recheck")
async def recheck_held_assessment(
    review_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        review_req, result = await held_review.recheck_held_assessment_review_for_reviewer(
            session,
            review_id=review_id,
            reviewer_user_id=principal.user_id,
        )
    except held_review.HeldReviewAuthorityError as exc:
        raise not_found() from exc
    except held_review.HeldReviewError as exc:
        raise Problem(409, "held_assessment_conflict", str(exc)) from exc
    return {
        "review_id": review_req.id,
        "state": review_req.state,
        "valid": result.valid,
        "reasons": list(result.reasons),
        "invalidation_reason": review_req.invalidation_reason,
        "evidence_hash": result.evidence_hash,
        "reading_hash": result.reading_hash,
        "assessment_hash": result.assessment_hash,
        "recheck_token": review_req.recheck_token,
    }


@router.post("/reviews/held-assessments/{review_id}/approve")
async def approve_held_assessment(
    review_id: str,
    body: ApproveHeldAssessmentRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        approved = await held_review.approve_held_assessment_review(
            session,
            review_id=review_id,
            reviewer_user_id=principal.user_id,
            expected_reply_text=body.expected_reply_text,
            expected_assessment_hash=body.expected_assessment_hash,
            expected_revision=body.expected_revision,
        )
    except held_review.HeldReviewAuthorityError as exc:
        raise not_found() from exc
    except held_review.HeldReviewInvalidatedError as exc:
        raise Problem(409, "held_assessment_invalidated", str(exc)) from exc
    except held_review.HeldReviewError as exc:
        raise Problem(409, "held_assessment_conflict", str(exc)) from exc
    assessment_row = await session.get(
        LegalAssessmentRevision, approved.assessment_revision_id, populate_existing=True,
    )
    return {
        "review_id": approved.id,
        "state": approved.state,
        "assessment_revision_id": approved.assessment_revision_id,
        "assessment_revision": (
            assessment_row.revision if assessment_row else body.expected_revision
        ),
        "assessment_hash": approved.assessment_hash,
        "exact_reply_hash": approved.exact_reply_hash,
        "decided_by_user_id": approved.decided_by_user_id,
        "decided_at": approved.decided_at.isoformat() if approved.decided_at else None,
    }


@router.post("/reviews/held-assessments/{review_id}/reject")
async def reject_held_assessment(
    review_id: str,
    body: RejectHeldAssessmentRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        rejected = await held_review.reject_held_assessment_review(
            session,
            review_id=review_id,
            reviewer_user_id=principal.user_id,
            reason=body.reason,
        )
    except held_review.HeldReviewAuthorityError as exc:
        raise not_found() from exc
    except held_review.HeldReviewError as exc:
        raise Problem(409, "held_assessment_conflict", str(exc)) from exc
    return {
        "review_id": rejected.id,
        "state": rejected.state,
        "reason": rejected.invalidation_reason,
        "decided_by_user_id": rejected.decided_by_user_id,
        "decided_at": rejected.decided_at.isoformat() if rejected.decided_at else None,
    }


@router.get("/reviews/inbox", response_model=ReviewInboxResponse)
async def review_inbox(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ReviewInboxResponse:
    # Reviews whose reviewing agent is owned by this professional, still pending.
    owned_agents = await agents_user_can_act_for(session, principal.user_id, PERM_REVIEW)
    if not owned_agents:
        return ReviewInboxResponse(reviews=[])
    rows = (
        await session.execute(
            select(HumanReview).where(
                HumanReview.reviewer_agent_id.in_(owned_agents),
                HumanReview.state == "pending",
            ).order_by(HumanReview.created_at, HumanReview.id)
        )
    ).scalars().all()
    entries = []
    for row in rows:
        try:
            entry = await rv.inbox_view(session, row.id, principal.user_id)
        except rv.ReviewAuthorityError:
            continue  # A role revoked during the read does not expose its records.
        if entry is not None:
            item = ReviewItem(**asdict(entry))
            if entry.content_available:
                # What the enquirer asked, in their words, only while it is
                # still readable under their current permission.
                from app.models.network import NetworkThread
                from app.services import thread_control

                thread = await session.get(NetworkThread, row.thread_id)
                item.subject = await thread_control.subject(session, thread) if thread else None
            entries.append(item)
    return ReviewInboxResponse(reviews=entries, private_drafts=await _private_drafts(
        session, principal.user_id, owned_agents))


async def _private_drafts(
    session: AsyncSession, user_id: str, owned_agents: Any,
) -> list[PrivateDraftItem]:
    """Prepare-only drafts for the assigned reviewer only. Read-only (no locks) and
    shown only while the client's task and mandate still permit the work (Open question 14)."""
    rows = (await session.execute(
        select(HumanReview).where(
            HumanReview.reviewer_agent_id.in_(owned_agents),
            HumanReview.state == rv.PREPARED_PRIVATE,
        ).order_by(HumanReview.created_at.desc(), HumanReview.id).limit(100)
    )).scalars().all()
    drafts = []
    for row in rows:
        try:
            if row.task_id is None:
                continue
            await task_svc.validate_task(session, row.task_id, lock=False, permissions=True)
            await rv._reviewer(session, row, user_id, lock=False)
        except (task_svc.TaskStateError, task_svc.TaskOwnershipError,
                task_svc.TaskPermissionError, rv.ReviewAuthorityError):
            continue
        from app.services.professional_agent import screening_hold
        origin = await session.get(AgentMessage, row.originating_message_id)
        if origin is None or await screening_hold(session, origin):
            continue
        drafts.append(PrivateDraftItem(
            review_id=row.id, reviewer_agent_id=row.reviewer_agent_id,
            draft_content=row.draft_content, content_hash=row.content_hash))
    return drafts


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
            approved_content=body.approved_content, reply_scope=body.reply_scope,
        )
    except (reply_scope.ReplyScopeRequired, reply_scope.ScreeningRequired) as exc:
        raise _scope_problem(exc) from exc
    except rv.ReviewChecksFailed as exc:
        raise _checks_problem(exc) from exc
    except rv.ReviewAuthorityError as exc:
        raise not_found() from exc
    except rv.ReviewStateError as exc:
        raise Problem(409, "review_state", str(exc)) from exc
    except task_svc.TaskLimitError as exc:
        await session.rollback()
        await task_svc.stop_for_limit(session, exc)
        raise Problem(409, "task_limit", str(exc)) from exc
    except task_svc.TaskStateError as exc:
        raise Problem(409, "task_state", str(exc)) from exc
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
    except task_svc.TaskLimitError as exc:
        await session.rollback()
        await task_svc.stop_for_limit(session, exc)
        raise Problem(409, "task_limit", str(exc)) from exc
    except task_svc.TaskStateError as exc:
        raise Problem(409, "task_state", str(exc)) from exc
    return ReviewDecisionResponse(
        review_id=outcome.review_id, state=outcome.state, sent_message_id=None,
    )
