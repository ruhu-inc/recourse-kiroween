"""Professional profile and agent-configuration endpoints (R04, R05, R16).

All mutations are owner-scoped from the authenticated principal. Publication
enforces the real rules in professional_service (authorised owner + verification).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    ConfigResponse,
    CreateProfileRequest,
    DecideVerificationRequest,
    DraftConfigRequest,
    HandleAgent,
    HandleCheckResponse,
    HandleClaimRequest,
    HandleResolution,
    ProfileModerationReasonRequest,
    ProfileResponse,
    RevokeVerificationRequest,
    SubmitVerificationEvidenceRequest,
    VerificationDecisionResponse,
    VerificationRecordResponse,
)
from app.core.auth import Principal, get_principal
from app.core.problem import Problem, conflict, not_found
from app.db.session import get_session
from app.models.identity import AgentIdentity
from app.models.professional import (
    AgentConfiguration,
    LawyerProfile,
    Verification,
)
from app.services import professional_service as svc
from app.services.authority import PERM_EDIT, PERM_PUBLISH, agents_user_can_act_for

router = APIRouter(prefix="/v1", tags=["professional"])


class PublishConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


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
    latest = await svc.latest_verification(session, p.id)
    return ProfileResponse(
        verification_status=latest.state if latest else "none",
        verification_submitted_at=latest.created_at.isoformat() if latest else None,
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
        paused_at=p.paused_at.isoformat() if p.paused_at else None,
        suspended_at=p.suspended_at.isoformat() if p.suspended_at else None,
        suspension_reason=p.suspension_reason if p.publication_state == svc.SUSPENDED else None,
    )


def _config_response(c: AgentConfiguration) -> ConfigResponse:
    return ConfigResponse(
        id=c.id, profile_id=c.profile_id, agent_id=c.agent_id, version=c.version,
        status=c.status, display_name=c.display_name,
        approved_services=c.approved_services, action_modes=c.action_modes,
        content_hash=c.content_hash,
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


@router.post("/profiles/{profile_id}/pause", response_model=ProfileResponse)
async def pause_profile(
    profile_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    """Owner pauses a published agent without altering its configuration or handle."""
    try:
        profile = await svc.pause_profile(
            session, profile_id=profile_id, actor_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.ProfileStateError as exc:
        raise conflict("profile_state_conflict", str(exc)) from exc
    return await _profile_response(session, profile)


@router.post("/profiles/{profile_id}/resume", response_model=ProfileResponse)
async def resume_profile(
    profile_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    """Owner resumes a paused agent. Refused while suspended (409)."""
    try:
        profile = await svc.resume_profile(
            session, profile_id=profile_id, actor_user_id=principal.user_id
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.ProfileStateError as exc:
        raise conflict("profile_state_conflict", str(exc)) from exc
    return await _profile_response(session, profile)


@router.post("/operator/profiles/{profile_id}/suspend", response_model=ProfileResponse)
async def suspend_profile(
    profile_id: str,
    body: ProfileModerationReasonRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    """Operator-only suspension (404 for non-operators)."""
    if not principal.is_operator:
        raise not_found()
    try:
        profile = await svc.suspend_profile(
            session,
            profile_id=profile_id,
            operator_subject=principal.auth_subject,
            reason=body.reason,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.ProfileStateError as exc:
        raise Problem(422, "invalid_reason", str(exc)) from exc
    return await _profile_response(session, profile)


@router.post("/operator/profiles/{profile_id}/lift", response_model=ProfileResponse)
async def lift_suspension(
    profile_id: str,
    body: ProfileModerationReasonRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    """Operator-only lift of a suspension (404 for non-operators). Restores prior state."""
    if not principal.is_operator:
        raise not_found()
    try:
        profile = await svc.lift_suspension(
            session,
            profile_id=profile_id,
            operator_subject=principal.auth_subject,
            reason=body.reason,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.ProfileStateError as exc:
        raise conflict("profile_state_conflict", str(exc)) from exc
    return await _profile_response(session, profile)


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


def _verification_response(record: Verification) -> VerificationRecordResponse:
    return VerificationRecordResponse(
        id=record.id, profile_id=record.profile_id, check_type=record.check_type,
        state=record.state, reviewer=record.reviewer, expires_at=record.expires_at,
    )


class PendingVerificationResponse(BaseModel):
    id: str
    profile_id: str
    display_name: str
    organisation_name: str | None
    check_type: str
    evidence_reference: str | None
    jurisdictions: list[str]
    submitted_at: str | None
    # The operator's own profile or firm: listed, but they may not decide it.
    own: bool


@router.get("/verifications/pending", response_model=list[PendingVerificationResponse])
async def list_pending_verifications(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> list[PendingVerificationResponse]:
    """OPERATOR-ONLY: pending checks to decide, oldest first (404 for everyone else)."""
    if not principal.is_operator:
        raise not_found()
    rows = await svc.pending_verifications(session, operator_user_id=principal.user_id)
    return [PendingVerificationResponse(**row) for row in rows]


@router.post("/verifications/{verification_id}/decide",
             response_model=VerificationRecordResponse)
async def decide_verification(
    verification_id: str,
    body: DecideVerificationRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> VerificationRecordResponse:
    """OPERATOR-ONLY: approve or reject a pending verification. Owners cannot reach this."""
    if not principal.is_operator:
        raise not_found()  # 404, not 403 — do not reveal the operator surface
    try:
        record = await svc.decide_verification(
            session, verification_id=verification_id,
            operator_subject=principal.auth_subject, approve=body.approve,
            expires_at=body.expires_at, reason=body.reason,
            operator_user_id=principal.user_id,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.VerificationConflictError as exc:
        raise conflict("verification_own_profile", str(exc)) from exc
    except svc.VerificationStateError as exc:
        raise conflict("verification_state_conflict", str(exc)) from exc
    return _verification_response(record)


@router.post("/verifications/{verification_id}/revoke",
             response_model=VerificationRecordResponse)
async def revoke_verification(
    verification_id: str,
    body: RevokeVerificationRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> VerificationRecordResponse:
    """OPERATOR-ONLY: revoke a verified record, with a reason."""
    if not principal.is_operator:
        raise not_found()
    try:
        record = await svc.revoke_verification(
            session, verification_id=verification_id,
            operator_subject=principal.auth_subject, reason=body.reason,
            operator_user_id=principal.user_id,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.VerificationConflictError as exc:
        raise conflict("verification_own_profile", str(exc)) from exc
    except svc.VerificationStateError as exc:
        raise conflict("verification_state_conflict", str(exc)) from exc
    return _verification_response(record)


@router.get("/verifications/{verification_id}/history",
            response_model=list[VerificationDecisionResponse])
async def verification_history(
    verification_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> list[VerificationDecisionResponse]:
    """OPERATOR-ONLY: every decision recorded on a verification, oldest first."""
    if not principal.is_operator:
        raise not_found()
    rows = await svc.verification_history(session, verification_id)
    return [
        VerificationDecisionResponse(
            prior_state=r.prior_state, resulting_state=r.resulting_state,
            decided_by_subject=r.decided_by_subject, reason=r.reason,
            expires_at=r.expires_at, created_at=r.created_at.isoformat(),
        )
        for r in rows
    ]


@router.post("/agents/{profile_id}/versions", response_model=ConfigResponse, status_code=201)
async def draft_config(
    profile_id: str,
    body: DraftConfigRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ConfigResponse:
    """Closed compatibility route (Requirement 19): direct unconfirmed draft creation
    is unavailable; callers must use the governed professional builder."""
    _ = (body, principal, session)
    raise Problem(
        410,
        "compatibility_route_unavailable",
        f"Direct configuration creation is unavailable. Use POST "
        f"/v1/professional/profiles/{profile_id}/builder to draft, confirm, and simulate.",
    )


@router.post("/agents/configs/{config_id}/simulate")
async def simulate_config(
    config_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Closed compatibility route (Requirement 19): generic gate simulation cannot stand
    in for builder requirement-to-rule-to-test coverage."""
    _ = (config_id, principal, session)
    raise Problem(
        410,
        "compatibility_route_unavailable",
        "Legacy configuration simulation is unavailable. Use POST "
        "/v1/professional/profiles/{profile_id}/builder with action 'simulate' instead.",
    )


@router.post("/agents/configs/{config_id}/publish", response_model=ConfigResponse)
async def publish_config(
    config_id: str,
    body: PublishConfigRequest | None = None,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ConfigResponse:
    """Governed publication endpoint: delegates to the single publication command
    enforcing builder linkage, tested-hash approval, reviewer, owner-policy,
    classification, and coverage gates (Requirements 16, 17.5, 19)."""
    try:
        config = await svc.publish_configuration(
            session,
            config_id=config_id,
            owner_user_id=principal.user_id,
            expected_hash=body.expected_hash if body is not None else None,
        )
    except svc.OwnershipError as exc:
        raise not_found() from exc
    except svc.PublicationError as exc:
        raise Problem(409, exc.code, str(exc)) from exc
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
    account: bool = Query(default=False),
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
        session, handle, user_id=principal.user_id, profile=profile, organisation=organisation,
        account=account and profile is None and organisation is None)
    # Never name a person's private handle as the look-alike (D54).
    result = await handle_service.hide_private_holder(session, result)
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
        detail = await handle_service.taken_message(session, exc.handle, exc.similar_to)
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
