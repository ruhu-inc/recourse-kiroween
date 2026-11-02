"""Network and durable-task endpoints (R10, R12, R13, R22).

All authority is owner-scoped and derived from the authenticated principal:
- A user may only grant a mandate for an agent they own.
- A user may only create/inspect/cancel tasks they own.
- Cancellation is owner control authority — it works regardless of mandate state.
- Thread views require the caller to own one of the participant agents.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    AgentRegistryResponse,
    CreateTaskRequest,
    DispatchResultView,
    GrantMandateRequest,
    MandateResponse,
    MessageView,
    MyAgentResponse,
    OpenThreadRequest,
    OpenThreadResponse,
    RegistryAgent,
    SendMessageRequest,
    TaskResponse,
    ThreadView,
)
from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.llm.base import ModelProvider
from app.llm.factory import get_provider
from app.models.durable import DurableTask
from app.models.identity import AgentIdentity
from app.models.network import AgentMandate, NetworkThread
from app.models.professional import AgentConfiguration, LawyerProfile
from app.services import inbox as inbox_svc
from app.services import lease as lease_svc
from app.services import network_dispatch as dispatch_svc

router = APIRouter(prefix="/v1", tags=["network"])


async def _owned_agent(session: AsyncSession, agent_id: str, user_id: str) -> AgentIdentity:
    agent = await session.get(AgentIdentity, agent_id)
    if agent is None or agent.owner_user_id != user_id:
        raise not_found()
    return agent


@router.get("/my-agent", response_model=MyAgentResponse)
async def my_agent(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MyAgentResponse:
    agent = (
        await session.execute(
            select(AgentIdentity).where(
                AgentIdentity.owner_user_id == principal.user_id,
                AgentIdentity.agent_type == "personal",
            )
        )
    ).scalar_one_or_none()
    if agent is None:
        # Provision the personal agent on first access.
        agent = AgentIdentity(
            agent_type="personal", owner_user_id=principal.user_id,
            display_name="Personal agent",
        )
        session.add(agent)
        await session.commit()
    return MyAgentResponse(
        agent_id=agent.id, agent_type=agent.agent_type,
        display_name=agent.display_name, status=agent.status,
    )

@router.get("/agent-registry", response_model=AgentRegistryResponse)
async def agent_registry(
    _: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> AgentRegistryResponse:
    # Discover professional agents with a currently-published configuration.
    rows = (
        await session.execute(
            select(AgentConfiguration, LawyerProfile)
            .join(LawyerProfile, LawyerProfile.id == AgentConfiguration.profile_id)
            .where(AgentConfiguration.status == "published")
        )
    ).all()
    from app.services import professional_service as prof_svc

    agents = []
    for cfg, profile in rows:
        agent = await session.get(AgentIdentity, cfg.agent_id)
        # Discovery lists only professional agents with CURRENT verification.
        if agent is None or agent.agent_type not in ("lawyer", "firm"):
            continue
        if not await prof_svc.is_verified(session, profile.id):
            continue
        agents.append(RegistryAgent(
            agent_id=cfg.agent_id, display_name=cfg.display_name, profile_id=cfg.profile_id,
            jurisdictions=[j for j in cfg.allowed_jurisdictions.split(",") if j],
            practice_areas=[p for p in cfg.practice_areas.split(",") if p],
            verified=True,
        ))
    return AgentRegistryResponse(agents=agents)



@router.post("/mandates", response_model=MandateResponse, status_code=201)
async def grant_mandate(
    body: GrantMandateRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MandateResponse:
    # Only the owner of the grantee agent may grant it a mandate.
    await _owned_agent(session, body.grantee_agent_id, principal.user_id)
    # Sharing facts requires a matter the grantor owns.
    if body.shareable_fact_keys and not body.matter_id:
        raise Problem(422, "matter_required", "a mandate that shares facts must name a matter")
    if body.matter_id:
        from app.models.inquiry import Inquiry
        matter = await session.get(Inquiry, body.matter_id)
        if matter is None or matter.owner_user_id != principal.user_id:
            raise not_found()
    if not body.allowed_recipient_agent_ids or not body.allowed_message_types:
        raise Problem(422, "mandate_scope_required",
                      "a mandate must name recipients and permitted message types")
    for rid in body.allowed_recipient_agent_ids:
        if await session.get(AgentIdentity, rid) is None:
            raise Problem(422, "unknown_recipient", f"unknown recipient {rid}")
    mandate = AgentMandate(
        grantor_user_id=principal.user_id,
        grantee_agent_id=body.grantee_agent_id,
        matter_id=body.matter_id,
        goal=body.goal,
        allowed_recipient_agent_ids=",".join(body.allowed_recipient_agent_ids),
        allowed_message_types=",".join(body.allowed_message_types),
        shareable_fact_keys=",".join(body.shareable_fact_keys),
        max_messages=body.max_messages,
        max_hop_depth=body.max_hop_depth,
    )
    session.add(mandate)
    await session.commit()
    return _mandate_response(mandate)


@router.post("/mandates/{mandate_id}/revoke", response_model=MandateResponse)
async def revoke_mandate(
    mandate_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MandateResponse:
    mandate = await session.get(AgentMandate, mandate_id)
    if mandate is None or mandate.grantor_user_id != principal.user_id:
        raise not_found()
    mandate.state = "revoked"
    await session.commit()
    return _mandate_response(mandate)


@router.post("/agent-tasks", response_model=TaskResponse, status_code=201)
async def create_task(
    body: CreateTaskRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> TaskResponse:
    await _owned_agent(session, body.agent_id, principal.user_id)
    task = DurableTask(
        owner_user_id=principal.user_id, agent_id=body.agent_id,
        matter_id=body.matter_id, goal=body.goal, state="queued",
        state_revision=0, lease_fencing_token=0, max_messages=body.max_messages,
    )
    session.add(task)
    await session.commit()
    return _task_response(task)


@router.get("/agent-tasks/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> TaskResponse:
    task = await session.get(DurableTask, task_id)
    if task is None or task.owner_user_id != principal.user_id:
        raise not_found()
    return _task_response(task)


@router.post("/agent-tasks/{task_id}/cancel", response_model=TaskResponse)
async def cancel_task(
    task_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> TaskResponse:
    task = await session.get(DurableTask, task_id)
    if task is None or task.owner_user_id != principal.user_id:
        raise not_found()
    # Owner control authority — independent of mandate state (docs/08 section 8).
    await lease_svc.request_cancel(session, task_id)
    await session.refresh(task)
    return _task_response(task)


@router.get("/agent-network/threads/{thread_id}", response_model=ThreadView)
async def view_thread(
    thread_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ThreadView:
    thread = await session.get(NetworkThread, thread_id)
    if thread is None:
        raise not_found()
    # Caller must own one of the participant agents (isolation).
    owned = (
        await session.execute(
            select(AgentIdentity.id).where(
                AgentIdentity.owner_user_id == principal.user_id,
                or_(
                    AgentIdentity.id == thread.initiator_agent_id,
                    AgentIdentity.id == thread.recipient_agent_id,
                ),
            )
        )
    ).first()
    if owned is None:
        raise not_found()
    msgs = await inbox_svc.thread_messages(session, thread_id)
    return ThreadView(
        thread_id=thread.id,
        participants=[thread.initiator_agent_id, thread.recipient_agent_id],
        messages=[
            MessageView(
                id=m.id, client_message_id=m.client_message_id,
                sender_agent_id=m.sender_agent_id, recipient_agent_id=m.recipient_agent_id,
                message_type=m.message_type, purpose=m.purpose, provenance=m.provenance,
            )
            for m in msgs
        ],
    )


@router.post("/agent-network/threads", response_model=OpenThreadResponse, status_code=201)
async def open_thread(
    body: OpenThreadRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> OpenThreadResponse:
    # The caller must own the initiating agent.
    await _owned_agent(session, body.initiator_agent_id, principal.user_id)
    recipient = await session.get(AgentIdentity, body.recipient_agent_id)
    if recipient is None:
        raise not_found()
    thread = NetworkThread(
        initiator_agent_id=body.initiator_agent_id,
        recipient_agent_id=body.recipient_agent_id,
        matter_id=body.matter_id, purpose=body.purpose,
    )
    session.add(thread)
    await session.commit()
    return OpenThreadResponse(
        thread_id=thread.id, initiator_agent_id=thread.initiator_agent_id,
        recipient_agent_id=thread.recipient_agent_id,
    )


@router.post("/agent-network/messages", response_model=DispatchResultView, status_code=201)
async def send_peer_message(
    body: SendMessageRequest,
    acting_agent_id: str,
    jurisdiction: str | None = None,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    provider: ModelProvider = Depends(get_provider),
) -> DispatchResultView:
    # The sender is an agent the caller owns (authenticated principal, docs/08).
    await _owned_agent(session, acting_agent_id, principal.user_id)
    try:
        msg = await inbox_svc.send_message(
            session, authenticated_agent_id=acting_agent_id,
            msg=inbox_svc.OutboundMessage(
                thread_id=body.thread_id, client_message_id=body.client_message_id,
                recipient_agent_id=body.recipient_agent_id, message_type=body.message_type,
                purpose=body.purpose, payload=body.payload, task_id=body.task_id,
                mandate_id=body.mandate_id,
                disclosed_fact_keys=tuple(body.disclosed_fact_keys),
            ),
        )
    except inbox_svc.SenderMismatchError as exc:
        raise not_found() from exc
    except inbox_svc.MandateViolationError as exc:
        raise Problem(403, "mandate_violation", str(exc)) from exc
    except inbox_svc.DuplicateConflictError as exc:
        raise Problem(409, "duplicate_conflict", str(exc)) from exc

    # If the recipient is a professional agent with a published config, the
    # receiving agent handles the request under its own policy (real reply or gate).
    try:
        result = await dispatch_svc.dispatch_inbound(
            session, provider, message=msg, jurisdiction=jurisdiction
        )
    except dispatch_svc.NotAProfessionalRecipientError:
        # Peer-to-peer (non-professional) message: just acknowledge delivery.
        return DispatchResultView(
            outcome="delivered", provenance=None, message=None, review_opened=False
        )
    except Exception as exc:  # no published config, etc. -> surface cleanly
        raise Problem(409, "dispatch_failed", str(exc)) from exc

    reply_view = None
    if result.message_id:
        from app.models.network import AgentMessage
        reply = await session.get(AgentMessage, result.message_id)
        if reply is not None:
            reply_view = MessageView(
                id=reply.id, client_message_id=reply.client_message_id,
                sender_agent_id=reply.sender_agent_id,
                recipient_agent_id=reply.recipient_agent_id,
                message_type=reply.message_type, purpose=reply.purpose,
                provenance=reply.provenance,
            )
    return DispatchResultView(
        outcome=result.outcome, provenance=result.provenance,
        message=reply_view, review_opened=result.review_id is not None,
    )


def _mandate_response(m: AgentMandate) -> MandateResponse:
    def _split(v: str) -> list[str]:
        return [x for x in v.split(",") if x]
    return MandateResponse(
        id=m.id, goal=m.goal, state=m.state,
        allowed_recipient_agent_ids=_split(m.allowed_recipient_agent_ids),
        allowed_message_types=_split(m.allowed_message_types),
        shareable_fact_keys=_split(m.shareable_fact_keys),
        max_messages=m.max_messages,
    )


def _task_response(t: DurableTask) -> TaskResponse:
    return TaskResponse(
        id=t.id, goal=t.goal, state=t.state, state_revision=t.state_revision,
        messages_used=t.messages_used, max_messages=t.max_messages,
        cancel_requested=t.cancel_requested,
    )
