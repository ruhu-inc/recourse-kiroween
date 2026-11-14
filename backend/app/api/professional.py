"""Professional profile and agent-configuration endpoints (R04, R05, R16).

All mutations are owner-scoped from the authenticated principal. Publication
enforces the real rules in professional_service (authorised owner + verification).
"""
from __future__ import annotations

import json as _json

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    ConfigResponse,
    CoverageRecordResponse,
    CreateProfileRequest,
    DecideVerificationRequest,
    DraftConfigRequest,
    HandleAgent,
    HandleCheckResponse,
    HandleClaimRequest,
    HandleResolution,
    ProfileResponse,
    SimulationScenarioResult,
    SubmitVerificationEvidenceRequest,
    VerificationRecordResponse,
)
from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.identity import AgentIdentity
from app.models.professional import (
    AgentConfiguration,
    AgentCoverageRecord,
    LawyerProfile,
)
from app.services import professional_service as svc
from app.services.authority import PERM_EDIT, PERM_PUBLISH, agents_user_can_act_for

router = APIRouter(prefix="/v1", tags=["professional"])


def _split(v: str) -> list[str]:
    return [x for x in v.split(",") if x]


async def _profile_response(session: AsyncSession, p: LawyerProfile) -> ProfileResponse:
    from datetime import timedelta

    from app.services import handle_service
    agent = await session.get(AgentIdentity, p.agent_id)
    handle = await handle_service.current(session, p.id)
    rename_after = None
    if handle is not None and handle.state == "active" and p.handle_renamed_at is not None:
        cooldown = timedelta(days=handle_service.RENAME_COOLDOWN_DAYS)
        rename_after = (p.handle_renamed_at + cooldown).isoformat()
    return ProfileResponse(
        handle=handle.handle if handle else None,
        handle_state=handle.state if handle else None,
        handle_expires_at=handle.expires_at.isoformat() if handle and handle.expires_at else None,
        handle_rename_after=rename_after,
        id=p.id, organisation_id=p.organisation_id, agent_id=p.agent_id,
        agent_type=agent.agent_type if agent else "",
        display_name=p.display_name, jurisdictions=_split(p.jurisdictions),
        practice_areas=_split(p.practice_areas), languages=_split(p.languages),
        publication_state=p.publication_state,
        verified=await svc.is_verified(session, p.id),
    )


def _config_response(c: AgentConfiguration) -> ConfigResponse:
    return ConfigResponse(
        id=c.id, profile_id=c.profile_id, agent_id=c.agent_id, version=c.version,
        status=c.status, display_name=c.display_name,
        approved_services=c.approved_services, action_modes=c.action_modes,
        content_hash=c.content_hash,
    )


def _coverage_response(r: AgentCoverageRecord) -> CoverageRecordResponse:
    detail = _json.loads(r.detail or "[]")
    return CoverageRecordResponse(
        id=r.id, config_id=r.config_id, config_hash=r.config_hash, result=r.result,
        scenarios_total=r.scenarios_total, scenarios_passed=r.scenarios_passed,
        scenarios=[SimulationScenarioResult(**d) for d in detail],
    )


@router.post("/profiles", response_model=ProfileResponse, status_code=201)
async def create_profile(
    body: CreateProfileRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    try:
        profile = await svc.create_profile(
            session, owner_user_id=principal.user_id, display_name=body.display_name,
            jurisdictions=body.jurisdictions, practice_areas=body.practice_areas,
            languages=body.languages, organisation_id=body.organisation_id,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    return await _profile_response(session, profile)


@router.get("/profiles/mine", response_model=list[ProfileResponse])
async def my_profiles(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> list[ProfileResponse]:
    from sqlalchemy import select
    rows = (await session.execute(
        select(LawyerProfile).where(LawyerProfile.agent_id.in_(set(
            await agents_user_can_act_for(session, principal.user_id, PERM_EDIT)
        ) | set(await agents_user_can_act_for(session, principal.user_id, PERM_PUBLISH))))
    )).scalars().all()
    return [await _profile_response(session, p) for p in rows]


@router.post("/profiles/{profile_id}/verification",
             response_model=VerificationRecordResponse, status_code=201)
async def submit_verification_evidence(
    profile_id: str,
    body: SubmitVerificationEvidenceRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> VerificationRecordResponse:
    """Owner submits verification EVIDENCE. This never verifies the profile — it
    creates a pending record for a platform operator to decide (R04/FR17)."""
    try:
        record = await svc.submit_verification_evidence(
            session, profile_id=profile_id, owner_user_id=principal.user_id,
            check_type=body.check_type, evidence_reference=body.evidence_reference,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    return VerificationRecordResponse(
        id=record.id, profile_id=record.profile_id, check_type=record.check_type,
        state=record.state, reviewer=record.reviewer, expires_at=record.expires_at,
    )


@router.post("/verifications/{verification_id}/decide",
             response_model=VerificationRecordResponse)
async def decide_verification(
    verification_id: str,
    body: DecideVerificationRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> VerificationRecordResponse:
    """OPERATOR-ONLY: approve or reject a verification. Owners cannot reach this."""
    if not principal.is_operator:
        raise not_found()  # 404, not 403 — do not reveal the operator surface
    try:
        record = await svc.decide_verification(
            session, verification_id=verification_id,
            operator_subject=principal.auth_subject, approve=body.approve,
            expires_at=body.expires_at,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    return VerificationRecordResponse(
        id=record.id, profile_id=record.profile_id, check_type=record.check_type,
        state=record.state, reviewer=record.reviewer, expires_at=record.expires_at,
    )


@router.post("/agents/{profile_id}/versions", response_model=ConfigResponse, status_code=201)
async def draft_config(
    profile_id: str,
    body: DraftConfigRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ConfigResponse:
    profile = await session.get(LawyerProfile, profile_id)
    if profile is None:
        raise not_found()
    try:
        config = await svc.draft_configuration(
            session, profile_id=profile_id, owner_user_id=principal.user_id,
            agent_id=profile.agent_id,
            draft=svc.ConfigDraft(
                display_name=body.display_name,
                allowed_jurisdictions=body.allowed_jurisdictions,
                practice_areas=body.practice_areas,
                approved_services=body.approved_services,
                approved_faqs=body.approved_faqs, intake_questions=body.intake_questions,
                action_modes=body.action_modes, escalation_triggers=body.escalation_triggers,
                availability_message=body.availability_message,
            ),
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    return _config_response(config)


@router.post("/agents/configs/{config_id}/simulate", response_model=CoverageRecordResponse)
async def simulate_config(
    config_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> CoverageRecordResponse:
    """Run an action-free dry-run simulation of the release gate for this config
    version and persist coverage evidence bound to its content hash (docs/11
    section 5). No message is sent and no state is touched; this is the evidence
    publication requires. Any config change moves the hash and invalidates it."""
    try:
        record = await svc.simulate_configuration(
            session, config_id=config_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    return _coverage_response(record)


@router.post("/agents/configs/{config_id}/publish", response_model=ConfigResponse)
async def publish_config(
    config_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ConfigResponse:
    try:
        config = await svc.publish_configuration(
            session, config_id=config_id, owner_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.PublicationError as exc:
        code = "coverage_required" if "coverage" in str(exc) else "publication_blocked"
        raise Problem(409, code, str(exc)) from exc
    return _config_response(config)


# --- Handles (docs/14) -------------------------------------------------------

_CHECKS_PER_MINUTE = 60
_check_log: dict[str, list[float]] = {}


def _check_rate(user_id: str) -> None:
    """Per-account limit on availability checks, so handles cannot be listed
    by brute force. Process-local: each instance limits on its own."""
    import time
    now = time.monotonic()
    recent = [t for t in _check_log.get(user_id, []) if now - t < 60]
    if len(recent) >= _CHECKS_PER_MINUTE:
        raise Problem(429, "rate_limited", "Too many handle checks. Try again in a minute.")
    recent.append(now)
    _check_log[user_id] = recent


@router.get("/handles/check", response_model=HandleCheckResponse)
async def check_handle(
    handle: str = Query(max_length=64),
    profile_id: str | None = Query(default=None, max_length=64),
    organisation_id: str | None = Query(default=None, max_length=64),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> HandleCheckResponse:
    from app.models.identity import Organisation
    from app.services import firm_service, handle_service
    _check_rate(principal.user_id)
    profile = None
    organisation = None
    if profile_id:
        try:
            profile = await svc._owned_profile(session, profile_id, principal.user_id)
        except svc.OwnershipError as exc:
            raise not_found() from exc
    elif organisation_id:
        try:
            await firm_service.member_access(
                session, organisation_id, principal.user_id, manage=True)
        except svc.OwnershipError as exc:
            raise not_found() from exc
        organisation = await session.get(Organisation, organisation_id)
    result = await handle_service.check(
        session, handle, user_id=principal.user_id, profile=profile, organisation=organisation)
    return HandleCheckResponse(**result.__dict__)


@router.put("/profiles/{profile_id}/handle", response_model=ProfileResponse)
async def claim_handle(
    profile_id: str,
    body: HandleClaimRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    """Claim a handle for a draft agent, or rename a published one."""
    from app.services import handle_service, handles
    try:
        profile = await svc._owned_profile(session, profile_id, principal.user_id, lock=True)
        if profile.publication_state == "published":
            profile = await svc._owned_profile(
                session, profile_id, principal.user_id, lock=True, permission=PERM_PUBLISH)
    except svc.OwnershipError as exc:
        raise not_found() from exc
    if body.expected_revision is not None and body.expected_revision != profile.revision:
        raise Problem(409, "revision_conflict",
                      "This agent changed since you opened it. Reload and try again.")
    try:
        await handle_service.claim(session, profile, body.handle, user_id=principal.user_id)
    except handles.HandleError as exc:
        raise Problem(422, exc.code, str(exc)) from exc
    except handle_service.FirmPrefixTaken as exc:
        raise Problem(409, "handle_taken", exc.message) from exc
    except handle_service.HandleTaken as exc:
        detail = (f"@{exc.handle} is taken." if exc.similar_to in (None, exc.handle)
                  else f"Too similar to @{exc.similar_to}.")
        raise Problem(409, "handle_taken", detail) from exc
    except handle_service.RenameTooSoon as exc:
        raise Problem(429, "rename_too_soon",
                      "A published agent's handle can change once every 30 days.") from exc
    except handle_service.PendingLimit as exc:
        raise Problem(429, "limit_reached",
                      "You can hold 3 handles for unpublished agents at a time.") from exc
    profile.revision += 1
    await session.commit()
    # The rename timestamp was set by an atomic UPDATE; read it back.
    await session.refresh(profile)
    return await _profile_response(session, profile)


@router.get("/handles/{handle}", response_model=HandleResolution)
async def resolve_handle(
    handle: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> HandleResolution:
    from sqlalchemy import select

    from app.services import handle_service
    team = set((await session.execute(select(LawyerProfile.id).where(LawyerProfile.agent_id.in_(set(
        await agents_user_can_act_for(session, principal.user_id, PERM_EDIT)))))).scalars().all())
    from app.services import firm_domains
    found = await handle_service.resolve(session, handle, team_profile_ids=team)
    if found is None:
        raise not_found()
    if found.kind == "firm" and found.organisation is not None:
        handle_of = await handle_service.active_by_agent(
            session, [p.agent_id for p in found.agents])
        agents = []
        for p in found.agents:
            if p.agent_id not in handle_of:
                continue
            agent = await session.get(AgentIdentity, p.agent_id)
            agents.append(HandleAgent(
                agent_id=p.agent_id, profile_id=p.id, handle=handle_of[p.agent_id],
                display_name=p.display_name, agent_type=agent.agent_type if agent else "",
                verified=True))
        domains = await firm_domains.verified_domains(session, [found.organisation.id])
        return HandleResolution(
            handle=found.handle, status=found.status, moved_to=found.moved_to, kind="firm",
            organisation_id=found.organisation.id, firm_name=found.organisation.name,
            firm_handle=found.firm_handle, domains=domains.get(found.organisation.id, []),
            agents=agents,
        )
    if found.profile is None or found.status == "unavailable":
        return HandleResolution(handle=found.handle, status=found.status)
    agent = await session.get(AgentIdentity, found.profile.agent_id)
    return HandleResolution(
        handle=found.handle, status=found.status, moved_to=found.moved_to,
        agent_id=found.profile.agent_id, profile_id=found.profile.id,
        display_name=found.profile.display_name, agent_type=agent.agent_type if agent else None,
        verified=await svc.is_verified(session, found.profile.id),
    )
