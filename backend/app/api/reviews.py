"""Review inbox and decisions (R14).

A professional sees reviews addressed to agents they own, and approves or rejects
them. Approval binds the exact content (review_service enforces the hash check).
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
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
    # Only the professional's own agent and the time are listed. Client and
    # matter details stay inside the conversation, behind its own checks.
    from app.services import handle_service
    handle_of = await handle_service.active_by_agent(
        session, [agent_id for _, _, agent_id in controls])
    return {"conversations": [{"review_id": c.review_id, "thread_id": c.thread_id,
                               "revision": c.revision, "agent_display_name": name,
                               "agent_handle": handle_of.get(agent_id),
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
    return {"conversations": [{"thread_id": t.id, "agent_display_name": name,
                               "agent_handle": handle_of.get(t.recipient_agent_id),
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
    except rv.ReviewAuthorityError as exc:
        raise not_found() from exc
    except task_svc.TaskOwnershipError as exc:
        raise not_found() from exc
    except (rv.ReviewStateError, thread_control.ControlConflict, task_svc.TaskStateError) as exc:
        raise Problem(409, "conversation_control", str(exc)) from exc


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
            entries.append(ReviewItem(**asdict(entry)))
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
