"""Network and durable-task endpoints (R10, R12, R13, R22).

All authority is owner-scoped and derived from the authenticated principal:
- A user may only grant a mandate for an agent they own.
- A mandate is granted only from a confirmed disclosure preview (the user saw
  exactly what would be shared); the grant refuses if live state drifted.
- A user may only create/inspect/cancel tasks they own.
- Cancellation is owner control authority — it works regardless of mandate state.
- Thread views require the caller to own one of the participant agents.
- A job's reply content and attribution are readable only by the requesting
  principal (the owner of the sending agent); 404 otherwise.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    AGENT_AVATAR_COLORS,
    AGENT_AVATAR_SHAPES,
    AGENT_AVATAR_STYLES,
    AccountHandleUpdate,
    AccountLanguageUpdate,
    AccountRoleUpdate,
    AccountView,
    AgentAppearance,
    AgentRegistryResponse,
    CreateTaskRequest,
    DisclosureFactView,
    DisclosureRecipientView,
    GrantMandateRequest,
    JobStatusView,
    LawyerMatch,
    LawyerMatchResponse,
    MandateListResponse,
    MandatePreviewResponse,
    MandateResponse,
    MessageView,
    MyAgentResponse,
    OpenThreadRequest,
    OpenThreadResponse,
    PreviewMandateRequest,
    RegistryAgent,
    RenameAgentRequest,
    SendAcceptedView,
    SendMessageRequest,
    TaskResponse,
    ThreadView,
)
from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.conversation import ConversationRequest
from app.models.durable import DurableTask, ProcessingJob
from app.models.identity import AgentIdentity, User
from app.models.network import (
    AgentInboxReceipt,
    AgentMandate,
    AgentMessage,
    HumanReview,
    NetworkThread,
    ProfessionalThreadControl,
    ThreadControlOperation,
)
from app.models.professional import AgentConfiguration, LawyerProfile
from app.models.screening import DisclosureRequest
from app.services import (
    disclosures,
    display_names,
    handle_service,
    handles,
    languages,
    message_budget,
    people,
    reply_scope,
    screening,
)
from app.services import inbox as inbox_svc
from app.services import inquiry_service as inquiry_svc
from app.services import mandate_service as mandate_svc
from app.services import task_service as task_svc
from app.workers import dispatch as dispatch_svc
from app.workers import processor

router = APIRouter(prefix="/v1", tags=["network"])


async def _owned_agent(session: AsyncSession, agent_id: str, user_id: str) -> AgentIdentity:
    agent = await session.get(AgentIdentity, agent_id)
    if agent is None or agent.owner_user_id != user_id or agent.status != "active":
        raise not_found()
    return agent


async def _owner_display_name(session: AsyncSession, agent: AgentIdentity) -> str:
    return await people.owner_name(session, agent)


async def _account(
    session: AsyncSession, user: User, *, is_operator: bool = False
) -> AccountView:
    owns_profile = await session.scalar(
        select(LawyerProfile.id).where(LawyerProfile.owner_user_id == user.id).limit(1))
    own_handle = await handle_service.person_current(session, user.id)
    rename_after = None
    if user.handle_renamed_at is not None:
        rename_after = user.handle_renamed_at + timedelta(
            days=handle_service.RENAME_COOLDOWN_DAYS)
        if rename_after <= datetime.now(UTC):
            rename_after = None
    return AccountView(
        account_role=user.account_role,
        has_practice=owns_profile is not None,
        is_operator=is_operator,
        is_guest=user.is_guest,
        preferred_language=user.preferred_language,
        chat_languages=list(languages.chat_ready_codes()),
        handle=own_handle.handle if own_handle else None,
        handle_rename_after=rename_after,
    )


@router.get("/account", response_model=AccountView)
async def get_account(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> AccountView:
    user = await session.get(User, principal.user_id)
    if user is None:
        raise not_found()
    # Every person has a private handle of their own, given on first use (D54).
    if await handle_service.person_current(session, user.id) is None and not user.is_guest:
        await handle_service.ensure_person_handle(session, user)
        await session.commit()
    return await _account(session, user, is_operator=principal.is_operator)


@router.put("/account/handle", response_model=AccountView)
async def set_account_handle(
    body: AccountHandleUpdate,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> AccountView:
    """Change the person's own handle (D54). It takes effect at once; the old
    one stays theirs. Nobody else can look either up."""
    user = await session.get(User, principal.user_id)
    if user is None or user.is_guest:
        raise not_found()
    try:
        await handle_service.claim_person(session, user, body.handle)
    except handles.HandleError as exc:
        raise Problem(422, exc.code, str(exc)) from exc
    except handle_service.FirmPrefixTaken as exc:
        raise Problem(409, "handle_taken", exc.message) from exc
    except handle_service.HandleTaken as exc:
        detail = await handle_service.taken_message(session, exc.handle, exc.similar_to)
        raise Problem(409, "handle_taken", detail) from exc
    except handle_service.RenameTooSoon as exc:
        raise Problem(429, "rename_too_soon",
                      "You can change your handle once every 30 days.") from exc
    await session.commit()
    await session.refresh(user)
    return await _account(session, user, is_operator=principal.is_operator)


@router.put("/account/role", response_model=AccountView)
async def set_account_role(
    body: AccountRoleUpdate,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> AccountView:
    """Record how the person uses Recourse. Shapes the app only; grants nothing."""
    user = await session.get(User, principal.user_id)
    if user is None:
        raise not_found()
    user.account_role = body.account_role
    await session.commit()
    return await _account(session, user, is_operator=principal.is_operator)


@router.put("/account/language", response_model=AccountView)
async def set_account_language(
    body: AccountLanguageUpdate,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> AccountView:
    """Save the interface language the person chose. Only offered languages."""
    code = body.language.strip().lower()
    if code not in languages.offered_codes():
        raise Problem(422, "language_not_offered", "That language isn't offered yet")
    user = await session.get(User, principal.user_id)
    if user is None:
        raise not_found()
    user.preferred_language = code
    await session.commit()
    return await _account(session, user, is_operator=principal.is_operator)


@router.get("/my-agent", response_model=MyAgentResponse)
async def my_agent(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MyAgentResponse:
    # Serialise first access for this owner, including concurrent browser tabs.
    await session.execute(select(User.id).where(User.id == principal.user_id).with_for_update())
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
            display_name=display_names.DEFAULT_PERSONAL_AGENT_NAME,
        )
        session.add(agent)
        await session.commit()
    return _my_agent_view(agent)


def _my_agent_view(agent: AgentIdentity) -> MyAgentResponse:
    return MyAgentResponse(
        agent_id=agent.id, agent_type=agent.agent_type,
        display_name=agent.display_name, status=agent.status,
        appearance=_parse_appearance(agent.appearance),
    )


def _parse_appearance(stored: str | None) -> AgentAppearance | None:
    """Read a stored "style:color[:shape]"; anything unrecognised falls back to the default.

    Looks saved before shapes existed have no third part and stay round."""
    parts = (stored or "").split(":")
    if len(parts) not in (2, 3):
        return None
    style, color = parts[0], parts[1]
    shape = parts[2] if len(parts) == 3 else "pebble"
    known = (style in AGENT_AVATAR_STYLES and color in AGENT_AVATAR_COLORS
             and shape in AGENT_AVATAR_SHAPES)
    if known:
        return AgentAppearance(style=style, color=color, shape=shape)
    return None


@router.put("/my-agent/appearance", response_model=MyAgentResponse)
async def set_my_agent_appearance(
    body: AgentAppearance,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MyAgentResponse:
    """Choose how your own agent looks to you. Cosmetic only; grants nothing."""
    agent = (
        await session.execute(
            select(AgentIdentity).where(
                AgentIdentity.owner_user_id == principal.user_id,
                AgentIdentity.agent_type == "personal",
            )
        )
    ).scalar_one_or_none()
    if agent is None:
        raise not_found()
    agent.appearance = f"{body.style}:{body.color}:{body.shape}"
    await session.commit()
    return _my_agent_view(agent)


@router.put("/my-agent/name", response_model=MyAgentResponse)
async def set_my_agent_name(
    body: RenameAgentRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MyAgentResponse:
    """Name your own agent. Only you see the name; it grants and shares nothing.

    An empty name goes back to the default, which the apps show as "your agent".
    """
    try:
        name = display_names.clean_name(body.display_name, max_length=display_names.AGENT_NAME_MAX)
    except display_names.NameTooLongError as exc:
        raise Problem(422, "name_too_long", str(exc)) from exc
    agent = (
        await session.execute(
            select(AgentIdentity).where(
                AgentIdentity.owner_user_id == principal.user_id,
                AgentIdentity.agent_type == "personal",
            ).with_for_update()
        )
    ).scalar_one_or_none()
    if agent is None:
        raise not_found()
    agent.display_name = name or display_names.DEFAULT_PERSONAL_AGENT_NAME
    await session.commit()
    return _my_agent_view(agent)


async def _registry_agents(session: AsyncSession) -> list[RegistryAgent]:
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
        # Discovery lists only Listed agents: published, active and currently
        # verified (professional-presence Requirement 11).
        if agent is None or not await prof_svc.is_listed(session, profile, agent):
            continue
        agents.append(RegistryAgent(
            agent_id=cfg.agent_id, display_name=cfg.display_name, profile_id=cfg.profile_id,
            owner_display_name=await _owner_display_name(session, agent),
            jurisdictions=[j for j in cfg.allowed_jurisdictions.split(",") if j],
            practice_areas=[p for p in cfg.practice_areas.split(",") if p],
            verified=True,
            agent_type=agent.agent_type,
        ))
    from app.services import handle_service
    handle_of = await handle_service.active_by_agent(session, [a.agent_id for a in agents])
    firm_of = await _firm_presence(session, [a.agent_id for a in agents])
    for a in agents:
        a.handle = handle_of.get(a.agent_id)
        a.firm_handle, a.domains = firm_of.get(a.agent_id, (None, []))
    return agents


async def _firm_presence(
    session: AsyncSession, agent_ids: list[str]
) -> dict[str, tuple[str | None, list[str]]]:
    """agent_id -> (its firm's handle, the firm's verified domains), for agents
    that belong to a firm (professional-presence Requirement 37.9)."""
    from app.services import firm_domains, handle_service
    if not agent_ids:
        return {}
    rows = (await session.execute(
        select(LawyerProfile.agent_id, LawyerProfile.organisation_id).where(
            LawyerProfile.agent_id.in_(set(agent_ids)),
            LawyerProfile.organisation_id.is_not(None)))).all()
    org_ids = [org for _, org in rows if org]
    handles_of = await handle_service.firm_handles(session, org_ids)
    domains_of = await firm_domains.verified_domains(session, org_ids)
    return {agent_id: (handles_of.get(org), domains_of.get(org, []))
            for agent_id, org in rows if org}


@router.get("/agent-registry", response_model=AgentRegistryResponse)
async def agent_registry(
    _: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> AgentRegistryResponse:
    return AgentRegistryResponse(agents=await _registry_agents(session))


@router.get("/lawyer-matches", response_model=LawyerMatchResponse)
async def lawyer_matches(
    matter_id: str | None = Query(default=None, max_length=64),
    q: str = Query(default="", max_length=500),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> LawyerMatchResponse:
    """Suggest lawyers for one of the person's own matters and/or a search.

    Reads only the caller's own matter. Nothing is shared with any lawyer."""
    from app.models.conversation import ConversationTurn
    from app.models.inquiry import Inquiry
    from app.services import lawyer_matching

    jurisdiction, topic, context = None, None, ""
    if matter_id:
        try:
            facts = await inquiry_svc.current_facts(
                session, inquiry_id=matter_id, owner_user_id=principal.user_id, confirmed_only=True)
        except inquiry_svc.OwnershipError as exc:
            raise not_found() from exc
        inquiry = await session.get(Inquiry, matter_id)
        if inquiry is None:
            raise not_found()
        jurisdiction, topic = inquiry.jurisdiction, inquiry.topic
        said = (await session.execute(
            select(ConversationTurn.text).where(
                ConversationTurn.inquiry_id == matter_id,
                ConversationTurn.owner_user_id == principal.user_id,
                ConversationTurn.role == "user")
            .order_by(ConversationTurn.created_at.desc()).limit(10))).scalars().all()
        context = " ".join([topic or "", inquiry.desired_outcome or "",
                            *(f"{f.key} {f.value}" for f in facts if f.key != "jurisdiction"),
                            *said])
    agents = await _registry_agents(session)
    by_id = {a.agent_id: a for a in agents}
    # "@handle" is an exact lookup first, following a renamed handle (docs/14).
    if q.strip().startswith("@"):
        from app.services import handle_service
        found = await handle_service.resolve(session, q.strip(), team_profile_ids=set())
        if found is not None and found.kind == "firm":
            # A firm handle or a verified domain lists the firm's agents.
            name = found.organisation.name if found.organisation else "this firm"
            reason = (f"@{found.handle} is now @{found.moved_to}" if found.status == "moved"
                      else f"Agent of {name}")
            firm_matches = [LawyerMatch(**by_id[p.agent_id].model_dump(), reasons=[reason])
                            for p in found.agents if p.agent_id in by_id]
            return LawyerMatchResponse(
                matches=firm_matches, matter_id=matter_id, matter_topic=topic,
                matter_jurisdiction=jurisdiction, query=q)
        listed = by_id.get(found.profile.agent_id) if found and found.profile else None
        if found is not None and listed is not None:
            reason = (f"@{found.handle} is now @{found.moved_to}" if found.status == "moved"
                      else f"Handle @{found.handle}")
            return LawyerMatchResponse(
                matches=[LawyerMatch(**listed.model_dump(), reasons=[reason])],
                matter_id=matter_id, matter_topic=topic, matter_jurisdiction=jurisdiction, query=q)
        # An unknown, released or unlisted handle is one answer: nothing matched.
        return LawyerMatchResponse(
            matches=[], matter_id=matter_id, matter_topic=topic,
            matter_jurisdiction=jurisdiction, query=q)
    # Handles count as names for word matching.
    candidates = [lawyer_matching.Candidate(
        agent_id=a.agent_id,
        display_name=f"{a.display_name} {(a.handle or '').replace('-', ' ')}",
        owner_display_name=a.owner_display_name,
        jurisdictions=a.jurisdictions, practice_areas=a.practice_areas) for a in agents]
    ranked = lawyer_matching.rank(candidates, jurisdiction=jurisdiction, context=context, query=q)
    return LawyerMatchResponse(
        matches=[LawyerMatch(**by_id[m.candidate.agent_id].model_dump(), reasons=m.reasons)
                 for m in ranked],
        matter_id=matter_id, matter_topic=topic, matter_jurisdiction=jurisdiction,
        query=q,
    )


def _package_response(
    pkg: mandate_svc.DisclosurePackage, handle_of: dict[str, str] | None = None,
    firm_of: dict[str, tuple[str | None, list[str]]] | None = None,
) -> MandatePreviewResponse:
    handle_of = handle_of or {}
    firm_of = firm_of or {}
    return MandatePreviewResponse(
        preview_hash=pkg.preview_hash, grantee_agent_id=pkg.grantee_agent_id,
        matter_id=pkg.matter_id, goal=pkg.goal, question=pkg.question,
        message_types=list(pkg.message_types),
        recipients=[
            DisclosureRecipientView(
                agent_id=r.agent_id, display_name=r.display_name, agent_type=r.agent_type,
                owner_display_name=r.owner_display_name, verified=r.verified,
                jurisdictions=list(r.jurisdictions), practice_areas=list(r.practice_areas),
                handle=handle_of.get(r.agent_id),
                firm_handle=firm_of.get(r.agent_id, (None, []))[0],
                domains=firm_of.get(r.agent_id, (None, []))[1],
            )
            for r in pkg.recipients
        ],
        jurisdiction=pkg.jurisdiction,
        shared_facts=[
            DisclosureFactView(key=f.key, value=f.value, confirmation_state=f.confirmation_state)
            for f in pkg.shared_facts
        ],
        max_messages=pkg.max_messages, max_hop_depth=pkg.max_hop_depth,
        max_tokens=pkg.max_tokens, max_cost_usd_nanos=pkg.max_cost_usd_nanos,
        max_model_calls=pkg.max_model_calls,
    )


@router.post("/mandates/preview", response_model=MandatePreviewResponse)
async def preview_mandate(
    body: PreviewMandateRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MandatePreviewResponse:
    """Build the exact disclosure package the user must confirm before any
    mandate is granted or message sent. Returns the package + a preview hash the
    grant binds to. Refuses an unverified recipient, a non-confirmed fact, or a
    matter with no jurisdiction."""
    try:
        pkg = await mandate_svc.create_preview(
            session, user_id=principal.user_id, grantee_agent_id=body.grantee_agent_id,
            matter_id=body.matter_id, goal=body.goal, question=body.question,
            recipient_agent_ids=body.recipient_agent_ids, message_types=body.message_types,
            requested_fact_keys=body.requested_fact_keys, max_messages=body.max_messages,
            max_hop_depth=body.max_hop_depth,
            max_tokens=body.max_tokens, max_cost_usd_nanos=body.max_cost_usd_nanos,
            max_model_calls=body.max_model_calls,
        )
    except mandate_svc.OwnershipError as exc:
        raise not_found() from exc
    except mandate_svc.PreviewError as exc:
        raise Problem(422, "disclosure_invalid", str(exc)) from exc
    from app.services import handle_service
    recipient_ids = [r.agent_id for r in pkg.recipients]
    return _package_response(
        pkg, await handle_service.active_by_agent(session, recipient_ids),
        await _firm_presence(session, recipient_ids))


@router.post("/mandates", response_model=MandateResponse, status_code=201)
async def grant_mandate(
    body: GrantMandateRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MandateResponse:
    """Grant a mandate from a confirmed preview. The scope equals exactly what
    was previewed; a stale preview (fact corrected, recipient changed/unverified)
    is refused with 409."""
    try:
        mandate = await mandate_svc.grant_from_preview(
            session, user_id=principal.user_id, preview_hash=body.preview_hash,
        )
    except mandate_svc.StalePreviewError as exc:
        raise Problem(409, "stale_preview", str(exc)) from exc
    # Persist a timeline event on the matter so a reload shows the grant.
    if mandate.matter_id:
        recipients = [r for r in mandate.allowed_recipient_agent_ids.split(",") if r]
        await inquiry_svc.add_turn(
            session, inquiry_id=mandate.matter_id, owner_user_id=principal.user_id,
            role="event", kind="mandate_granted",
            text=mandate.goal,
            data={
                "recipient_agent_ids": recipients,
                "shareable_fact_keys": [
                    k for k in mandate.shareable_fact_keys.split(",") if k
                ],
                "question": mandate.question,
            },
        )
    return _mandate_response(mandate)


@router.get("/inquiries/{matter_id}/mandates", response_model=MandateListResponse)
async def list_matter_mandates(
    matter_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MandateListResponse:
    """List mandates granted on an owned active matter (owner-only; 404 otherwise)."""
    try:
        await inquiry_svc._load_owned(session, matter_id, principal.user_id)
    except inquiry_svc.OwnershipError as exc:
        raise not_found() from exc
    rows = list(
        (
            await session.execute(
                select(AgentMandate)
                .where(
                    AgentMandate.matter_id == matter_id,
                    AgentMandate.grantor_user_id == principal.user_id,
                )
                .order_by(AgentMandate.created_at.desc(), AgentMandate.id.desc())
                .limit(100)
            )
        ).scalars()
    )
    return MandateListResponse(mandates=[_mandate_response(m) for m in rows])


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
    try:
        task = await task_svc.create(
            session, owner_user_id=principal.user_id, agent_id=body.agent_id,
            matter_id=body.matter_id, goal=body.goal, max_messages=body.max_messages,
            max_hop_depth=body.max_hop_depth, parent_task_id=body.parent_task_id,
            recipient_agent_id=body.recipient_agent_id, expires_at=body.expires_at,
            max_tokens=body.max_tokens, max_cost_usd_nanos=body.max_cost_usd_nanos,
            max_model_calls=body.max_model_calls,
        )
    except (task_svc.TaskOwnershipError, inquiry_svc.OwnershipError) as exc:
        raise not_found() from exc
    except task_svc.TaskLimitError as exc:
        await session.rollback()
        await task_svc.stop_for_limit(session, exc)
        raise Problem(409, "task_limit", str(exc)) from exc
    except task_svc.TaskStateError as exc:
        raise Problem(409, "task_state", str(exc)) from exc
    await session.commit()
    return _task_response(task)


@router.get("/agent-tasks")
async def list_tasks(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    mandate_id: str | None = Query(default=None, min_length=1, max_length=64),
    after_id: str | None = Query(default=None, min_length=1, max_length=64),
    limit: int = Query(default=25, ge=1, le=100),
) -> dict[str, object]:
    query = select(DurableTask).where(DurableTask.owner_user_id == principal.user_id)
    if mandate_id is not None:
        query = query.where(DurableTask.mandate_id == mandate_id)
    if after_id is not None:
        query = query.where(DurableTask.id > after_id)
    tasks = list((await session.execute(query.order_by(DurableTask.id).limit(limit))).scalars())
    return {"tasks": [_task_response(task) for task in tasks],
            "next_after_id": tasks[-1].id if len(tasks) == limit else None}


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
    task = await task_svc.cancel(session, task_id=task_id, owner_user_id=principal.user_id)
    return _task_response(task)


@router.post("/agent-tasks/{task_id}/pause", response_model=TaskResponse)
async def pause_task(
    task_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> TaskResponse:
    try:
        task = await task_svc.pause(session, task_id=task_id, owner_user_id=principal.user_id)
    except task_svc.TaskOwnershipError as exc:
        raise not_found() from exc
    except task_svc.TaskLimitError as exc:
        await session.rollback()
        await task_svc.stop_for_limit(session, exc)
        raise Problem(409, "task_limit", str(exc)) from exc
    except task_svc.TaskStateError as exc:
        raise Problem(409, "task_state", str(exc)) from exc
    return _task_response(task)


@router.post("/agent-tasks/{task_id}/resume", response_model=TaskResponse)
async def resume_task(
    task_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> TaskResponse:
    try:
        task = await task_svc.resume(session, task_id=task_id, owner_user_id=principal.user_id)
    except task_svc.TaskOwnershipError as exc:
        raise not_found() from exc
    except task_svc.TaskLimitError as exc:
        await session.rollback()
        await task_svc.stop_for_limit(session, exc)
        raise Problem(409, "task_limit", str(exc)) from exc
    except message_budget.MessageBudgetUnavailable as exc:
        raise Problem(429, "message_budget", str(exc), retryable=True) from exc
    except task_svc.TaskStateError as exc:
        raise Problem(409, "task_state", str(exc)) from exc
    response = _task_response(task)
    task_ids = [child.id for child in await task_svc.descendants(session, task, lock=False)]
    jobs = (await session.execute(
        select(ProcessingJob.id).where(ProcessingJob.state == "queued", or_(
            ProcessingJob.message_id.in_(select(AgentMessage.id).where(
                AgentMessage.task_id.in_(task_ids),
            )),
            ProcessingJob.conversation_request_id.in_(select(ConversationRequest.id).where(
                ConversationRequest.task_id.in_(task_ids),
            )),
        ))
    )).scalars().all()
    for job_id in jobs:
        await dispatch_svc.dispatch_job(session, dispatcher, job_id)
    return response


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
    # A purpose can contain the client's own words. Recheck the original disclosure
    # before returning that text to the recipient, including on historical threads.
    from app.services.professional_agent import screening_hold

    hidden_ids: set[str] = set()
    if owned[0] == thread.recipient_agent_id:
        for message in msgs:
            if (
                message.sender_agent_id == thread.initiator_agent_id
                and message.message_type != "cancel"
                and await screening_hold(session, message)
            ):
                hidden_ids.add(message.id)
    def own_text(message: AgentMessage) -> str | None:
        # The person sees their own question again; nobody else gets it here.
        if owned[0] != thread.initiator_agent_id or message.sender_agent_id != owned[0]:
            return None
        try:
            body = json.loads(message.payload or "")
        except ValueError:
            return None
        question = body.get("question") if isinstance(body, dict) else None
        return question if isinstance(question, str) and question.strip() else None

    return ThreadView(
        thread_id=thread.id,
        participants=[thread.initiator_agent_id, thread.recipient_agent_id],
        messages=[
            MessageView(
                id=m.id, client_message_id=m.client_message_id,
                sender_agent_id=m.sender_agent_id, recipient_agent_id=m.recipient_agent_id,
                message_type=m.message_type, provenance=m.provenance,
                purpose="" if m.id in hidden_ids or m.in_reply_to in hidden_ids else m.purpose,
                own_text=own_text(m),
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
    if recipient is None or recipient.status != "active" or recipient.agent_type not in (
        "lawyer", "firm",
    ):
        # One answer for unknown, inactive and personal agents: ids are not probeable.
        raise not_found()
    if body.matter_id:
        # The thread's matter drives server-side jurisdiction/category and the
        # persisted timeline, so it must belong to the caller (404 otherwise).
        from app.models.inquiry import Inquiry
        matter = await session.get(Inquiry, body.matter_id)
        if matter is None or matter.owner_user_id != principal.user_id:
            raise not_found()
    thread = NetworkThread(
        initiator_agent_id=body.initiator_agent_id,
        recipient_agent_id=body.recipient_agent_id,
        matter_id=body.matter_id, purpose="Professional inquiry",
    )
    session.add(thread)
    await session.commit()
    return OpenThreadResponse(
        thread_id=thread.id, initiator_agent_id=thread.initiator_agent_id,
        recipient_agent_id=thread.recipient_agent_id,
    )


@router.post("/agent-network/messages", response_model=SendAcceptedView, status_code=202)
async def send_peer_message(
    body: SendMessageRequest,
    acting_agent_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> SendAcceptedView:
    """Store an authenticated request and queue its processing durably.

    The jurisdiction used for the request is resolved SERVER-SIDE from the
    thread's matter record — never from the client. A thread whose matter has no
    jurisdiction is refused: we cannot scope the request.

    The message and its ProcessingJob commit in one transaction; a worker
    processes the job under fenced leases. A retry returns the same message and
    job, so the request is processed at most once.

    Only AFTER that commit is a worker wake dispatched (D35). A dispatch failure
    never fails or rolls back the committed request: the job stays queued and
    the reconcile sweep re-dispatches it. `dispatch_state` reports honestly
    whether a wake was sent, failed, or dispatch is not configured.
    """
    acting = await _owned_agent(session, acting_agent_id, principal.user_id)
    if acting.agent_type != "personal":
        # A professional agent's replies reach a client only through the paths that
        # carry their own authority: an approved review, a human reply under
        # conversation control, or the published policy applied by the worker.
        # This route would otherwise store caller-written content as a reply with
        # no review, reply scope or output check.
        raise Problem(
            403, "professional_send_not_allowed",
            "professional replies are sent through review, human reply or the "
            "agent's published policy",
        )
    thread = await session.get(NetworkThread, body.thread_id)
    jurisdiction = None
    category = None
    if thread is not None and thread.matter_id:
        from app.models.inquiry import Inquiry
        matter = await session.get(Inquiry, thread.matter_id)
        jurisdiction = (matter.jurisdiction if matter else None) or None
        # The category/practice area is resolved SERVER-SIDE from the matter
        # (its topic), exactly like the jurisdiction. A client-supplied category
        # in the payload is never trusted for gating and cannot widen scope.
        category = (matter.topic if matter else None) or None
    # A professional request must carry a matter-derived jurisdiction. Control
    # messages (cancel) and non-professional recipients are exempt.
    recipient = await session.get(AgentIdentity, body.recipient_agent_id)
    is_professional = recipient is not None and recipient.agent_type in ("lawyer", "firm")
    if is_professional and body.message_type not in inbox_svc.CONTROL_TYPES and not jurisdiction:
        raise Problem(
            422, "jurisdiction_required",
            "the matter has no jurisdiction; set it before contacting a professional",
        )
    try:
        msg, _created = await inbox_svc.stage_message(
            session, authenticated_agent_id=acting_agent_id,
            msg=inbox_svc.OutboundMessage(
                thread_id=body.thread_id, client_message_id=body.client_message_id,
                recipient_agent_id=body.recipient_agent_id, message_type=body.message_type,
                purpose=body.purpose, payload=body.payload, task_id=body.task_id,
                mandate_id=body.mandate_id,
                disclosed_fact_keys=tuple(body.disclosed_fact_keys),
            ),
        )
        job = await processor.enqueue_for_message(session, msg, jurisdiction, category)
        # Persist a timeline event on the matter for a newly-sent professional
        # request (not an idempotent retry), so a reload shows the outreach.
        if (_created and thread is not None and thread.matter_id
                and is_professional and recipient is not None):
            rname = None
            config = (
                await session.execute(
                    select(AgentConfiguration).where(
                        AgentConfiguration.agent_id == recipient.id,
                        AgentConfiguration.status == "published",
                    )
                )
            ).scalar_one_or_none()
            rname = config.display_name if config else recipient.display_name
            await inquiry_svc.add_turn(
                session, inquiry_id=thread.matter_id, owner_user_id=principal.user_id,
                role="event", kind="request_sent", text=body.purpose,
                data={
                    "recipient_agent_id": recipient.id,
                    "recipient_display_name": rname,
                    "message_type": body.message_type,
                    "job_id": job.id if job else None,
                },
                commit=False,
            )
        await session.commit()
    except disclosures.ApprovalNeeded as held:
        await session.commit()
        return SendAcceptedView(
            disclosure_id=held.request.id, job_id=None, state="awaiting_disclosure"
        )
    except inbox_svc.SenderMismatchError as exc:
        await session.rollback()
        raise not_found() from exc
    except inbox_svc.MandateViolationError as exc:
        await session.rollback()
        raise Problem(403, "mandate_violation", str(exc)) from exc
    except inbox_svc.DuplicateConflictError as exc:
        await session.rollback()
        raise Problem(409, "duplicate_conflict", str(exc)) from exc
    except task_svc.TaskOwnershipError as exc:
        await session.rollback()
        raise not_found() from exc
    except task_svc.TaskLimitError as exc:
        await session.rollback()
        await task_svc.stop_for_limit(session, exc)
        raise Problem(409, "task_limit", str(exc)) from exc
    except message_budget.MessageBudgetUnavailable as exc:
        await message_budget.latch_failure(session, exc)
        raise Problem(429, "message_budget", str(exc), retryable=True) from exc
    except task_svc.TaskStateError as exc:
        await session.rollback()
        raise Problem(409, "task_state", str(exc)) from exc
    message_id = msg.id
    if job is None:
        receipt = (await session.execute(select(AgentInboxReceipt).where(
            AgentInboxReceipt.message_id == message_id,
        ))).scalar_one()
        state = {"archived_late": "archived", "held_for_resume": "held"}.get(
            receipt.status, "delivered",
        )
        return SendAcceptedView(
            message_id=message_id, task_id=msg.task_id, job_id=None, state=state,
        )
    job_id, job_state = job.id, job.state
    task_id = msg.task_id
    outcome = await dispatch_svc.dispatch_job(session, dispatcher, job_id)
    return SendAcceptedView(
        message_id=message_id, job_id=job_id, state=job_state,
        task_id=task_id,
        dispatch_state=_DISPATCH_STATE[outcome],
    )


class DisclosureApproval(BaseModel):
    package_hash: str
    screening_id: str
    screening_revision: int
    reply_scope: str | None = None


@router.get("/inquiries/{matter_id}/disclosures")
async def matter_disclosures(
    matter_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    rows = (
        await session.scalars(
            select(DisclosureRequest)
            .where(
                DisclosureRequest.matter_id == matter_id,
                DisclosureRequest.owner_user_id == principal.user_id,
                DisclosureRequest.revoked_at.is_(None),
            )
            .order_by(DisclosureRequest.created_at)
        )
    ).all()
    items = []
    now = await task_svc.database_time(session)
    for row in rows:
        clear = await disclosures.latest(session, matter_id, row.recipient_agent_id)
        recipient = await session.get(AgentIdentity, row.recipient_agent_id)
        items.append(
            {
                "id": row.id,
                "recipient_agent_id": row.recipient_agent_id,
                "recipient_name": recipient.display_name if recipient else row.recipient_agent_id,
                "sent": row.approved_at is not None,
                "package_hash": row.package_hash,
                "package": row.package,
                "screening_id": clear.id if clear else None,
                "screening_revision": clear.revision if clear else None,
                "status": screening.client_status(clear, now) if clear else "not_started",
            }
        )
    return {"disclosures": items}


@router.post(
    "/disclosures/{disclosure_id}/approve", response_model=SendAcceptedView, status_code=202
)
async def approve_disclosure(
    disclosure_id: str,
    body: DisclosureApproval,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> SendAcceptedView:
    row = await session.get(DisclosureRequest, disclosure_id)
    if row is None or row.owner_user_id != principal.user_id:
        raise not_found()
    await inquiry_svc._load_owned(session, row.matter_id, principal.user_id, lock=True)
    await session.refresh(row, with_for_update=True)
    clear = await disclosures.latest(session, row.matter_id, row.recipient_agent_id)
    if clear is not None:
        await session.refresh(clear, with_for_update=True)
    now = await task_svc.database_time(session)
    if (
        row.revoked_at
        or row.package_hash != body.package_hash
        or not clear
        or clear.id != body.screening_id
        or clear.revision != body.screening_revision
        or not await screening._screening_ok(session, row.matter_id, row.recipient_agent_id, now)
    ):
        raise Problem(
            409, "disclosure_stale", "Refresh the clearance and review the request again."
        )
    if body.reply_scope is not None and body.reply_scope not in reply_scope.SUBSTANTIVE_SCOPES:
        raise Problem(422, "invalid_scope", "Choose a supported reply scope.")
    if row.approved_at and (row.screening_id != clear.id or row.screening_revision != clear.revision
                            or row.reply_scope != body.reply_scope):
        raise Problem(409, "disclosure_stale", "This approval already belongs to another decision.")
    row.approved_at = row.approved_at or now
    row.screening_id, row.screening_revision, row.reply_scope = (
        clear.id,
        clear.revision,
        body.reply_scope,
    )
    await session.flush()
    mandate = await session.get(AgentMandate, row.mandate_id)
    assert mandate is not None
    pkg = row.package
    return await send_peer_message(SendMessageRequest(
        thread_id=row.thread_id, client_message_id=row.client_message_id, mandate_id=row.mandate_id,
        recipient_agent_id=row.recipient_agent_id, message_type=pkg["message_type"],
        purpose=pkg["purpose"], payload=pkg["content"]["question"], task_id=pkg["task_id"],
        disclosed_fact_keys=pkg["fact_keys"],
    ), mandate.grantee_agent_id, principal, session, dispatcher)


@router.post("/disclosures/{disclosure_id}/revoke")
async def revoke_disclosure(
    disclosure_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, bool]:
    row = await session.get(DisclosureRequest, disclosure_id, with_for_update=True)
    if row is None or row.owner_user_id != principal.user_id:
        raise not_found()
    row.revoked_at = row.revoked_at or await task_svc.database_time(session)
    await session.commit()
    return {"revoked": True}


# How the wake for a committed job was handled, as reported to the client.
_DISPATCH_STATE = {
    "dispatched": "dispatched",
    "duplicate": "dispatched",
    "already_dispatched": "dispatched",
    "not_needed": "not_needed",
    "not_configured": "not_configured",
    "failed": "pending_retry",
}


@router.get("/agent-network/jobs/{job_id}", response_model=JobStatusView)
async def job_status(
    job_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> JobStatusView:
    job = await session.get(ProcessingJob, job_id)
    if job is None or job.kind != "inbound_request" or job.message_id is None:
        raise not_found()
    message = await session.get(AgentMessage, job.message_id)
    sender = await session.get(AgentIdentity, message.sender_agent_id) if message else None
    # Only the requesting principal (owner of the sending agent) may read the
    # reply content. Anyone else gets 404 (private across users).
    if sender is None or sender.owner_user_id != principal.user_id:
        raise not_found()

    data = json.loads(job.outcome) if job.outcome else {}
    outcome = data.get("outcome")
    review_opened = bool(data.get("review_id"))

    responding_name = responding_type = responding_owner = None
    if message is not None:
        recipient = await session.get(AgentIdentity, message.recipient_agent_id)
        if recipient is not None:
            responding_type = recipient.agent_type
            responding_owner = await _owner_display_name(session, recipient)
            config = (
                await session.execute(
                    select(AgentConfiguration).where(
                        AgentConfiguration.agent_id == recipient.id,
                        AgentConfiguration.status == "published",
                    )
                )
            ).scalar_one_or_none()
            responding_name = config.display_name if config else recipient.display_name

    reply_text: str | None = None
    reply_scope: str | None = None
    provenance: str | None = data.get("provenance")
    reviewer_display_name: str | None = None
    waiting_for_review = False
    human_control = (await session.get(ProfessionalThreadControl, message.thread_id)
                     if message is not None else None)

    reply_id = data.get("reply_message_id")
    if reply_id:
        # An answer was actually sent: return its real text (never canned).
        reply = await session.get(AgentMessage, reply_id)
        if reply is not None:
            reply_text = _reply_text(reply.payload)
            reply_scope = reply.reply_scope
            provenance = reply.provenance or provenance
    elif review_opened:
        # Substantive answer held for a lawyer. Honest waiting state unless the
        # review has since been approved and its reply sent.
        review = await session.get(HumanReview, data.get("review_id"))
        if review is not None and review.state == "approved" and review.sent_message_id:
            sent = await session.get(AgentMessage, review.sent_message_id)
            if sent is not None:
                reply_text = _reply_text(sent.payload)
                reply_scope = sent.reply_scope
                provenance = sent.provenance or "human_reviewed"
                reviewer_display_name = await people.acting_person_name(
                    session, review.decided_by_user_id)
        elif review is not None and review.state == "pending":
            waiting_for_review = True

    human_reply = (await session.execute(select(AgentMessage).where(
        AgentMessage.in_reply_to == message.id, AgentMessage.provenance == "human_authored",
    ).order_by(AgentMessage.created_at.desc(), AgentMessage.id.desc()).limit(1))
    ).scalar_one_or_none() if message else None
    if human_reply:
        operation = (await session.execute(select(ThreadControlOperation).where(
            ThreadControlOperation.result_message_id == human_reply.id,
        ))).scalar_one_or_none()
        if operation:
            reply_id, reply_text = human_reply.id, _reply_text(human_reply.payload)
            reply_scope = human_reply.reply_scope
            provenance = "human_authored"
            reviewer_display_name = await people.acting_person_name(
                session, operation.actor_user_id)
            outcome, waiting_for_review = "human_answered", False

    return JobStatusView(
        job_id=job.id, state=job.state, outcome=outcome,
        reply_message_id=reply_id, review_opened=review_opened,
        waiting_for_review=waiting_for_review, reply_text=reply_text,
        reply_scope=reply_scope,
        human_control=bool(human_control and human_control.mode == "human"),
        provenance=provenance,
        responding_agent_display_name=responding_name,
        responding_agent_type=responding_type,
        responding_owner_display_name=responding_owner,
        reviewer_display_name=reviewer_display_name,
        reason=data.get("reason"),
    )


def _reply_text(payload: str) -> str:
    """Extract the human-readable reply text from a stored reply payload. The
    reply payload is JSON like {"text": "..."}; fall back to the raw payload."""
    try:
        data = json.loads(payload or "{}")
    except (json.JSONDecodeError, TypeError):
        return payload or ""
    text = data.get("text") if isinstance(data, dict) else None
    if isinstance(text, str):
        return text
    return payload or ""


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
        paused_from_state=t.paused_from_state, stop_reason=t.stop_reason,
        budget_wait_id=t.budget_wait_id,
        parent_task_id=t.parent_task_id, recipient_agent_id=t.recipient_agent_id,
        max_hop_depth=t.max_hop_depth, expires_at=t.expires_at,
        max_tokens=t.max_tokens, tokens_used=t.tokens_used, tokens_reserved=t.tokens_reserved,
        max_model_calls=t.max_model_calls,
        max_cost_usd_nanos=t.max_cost_usd_nanos,
        cost_accounted_usd_nanos=t.cost_accounted_usd_nanos,
        cost_reserved_usd_nanos=t.cost_reserved_usd_nanos,
    )
