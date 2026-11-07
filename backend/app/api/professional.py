"""Professional profile and agent-configuration endpoints (R04, R05, R16).

All mutations are owner-scoped from the authenticated principal. Publication
enforces the real rules in professional_service (authorised owner + verification).
"""
from __future__ import annotations

import json as _json

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    ConfigResponse,
    CoverageRecordResponse,
    CreateProfileRequest,
    DecideVerificationRequest,
    DraftConfigRequest,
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
    agent = await session.get(AgentIdentity, p.agent_id)
    return ProfileResponse(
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
