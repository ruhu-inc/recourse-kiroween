"""Professional profile and agent-configuration endpoints (R04, R05, R16).

All mutations are owner-scoped from the authenticated principal. Publication
enforces the real rules in professional_service (authorised owner + verification).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    ConfigResponse,
    CreateProfileRequest,
    DraftConfigRequest,
    ProfileResponse,
    SubmitVerificationRequest,
)
from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.identity import AgentIdentity
from app.models.professional import AgentConfiguration, LawyerProfile, Verification
from app.services import professional_service as svc

router = APIRouter(prefix="/v1", tags=["professional"])


def _split(v: str) -> list[str]:
    return [x for x in v.split(",") if x]


async def _profile_response(session: AsyncSession, p: LawyerProfile) -> ProfileResponse:
    return ProfileResponse(
        id=p.id, display_name=p.display_name, jurisdictions=_split(p.jurisdictions),
        practice_areas=_split(p.practice_areas), languages=_split(p.languages),
        publication_state=p.publication_state,
        verified=await svc.is_verified(session, p.id),
    )


def _config_response(c: AgentConfiguration) -> ConfigResponse:
    return ConfigResponse(
        id=c.id, profile_id=c.profile_id, agent_id=c.agent_id, version=c.version,
        status=c.status, display_name=c.display_name,
        approved_services=c.approved_services, action_modes=c.action_modes,
    )


@router.post("/profiles", response_model=ProfileResponse, status_code=201)
async def create_profile(
    body: CreateProfileRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    profile = await svc.create_profile(
        session, owner_user_id=principal.user_id, display_name=body.display_name,
        jurisdictions=body.jurisdictions, practice_areas=body.practice_areas,
        languages=body.languages,
    )
    return await _profile_response(session, profile)


@router.post("/profiles/{profile_id}/verification", response_model=ProfileResponse)
async def submit_verification(
    profile_id: str,
    body: SubmitVerificationRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    profile = await session.get(LawyerProfile, profile_id)
    if profile is None or profile.owner_user_id != principal.user_id:
        raise not_found()
    session.add(Verification(
        profile_id=profile_id, check_type=body.check_type,
        evidence_reference=body.evidence_reference, reviewer=body.reviewer,
        state=body.state, checked_at=body.checked_at, expires_at=body.expires_at,
    ))
    await session.commit()
    return await _profile_response(session, profile)


@router.post("/agents/{profile_id}/versions", response_model=ConfigResponse, status_code=201)
async def draft_config(
    profile_id: str,
    body: DraftConfigRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> ConfigResponse:
    # The agent must be owned by the same professional.
    agent = await session.get(AgentIdentity, body.agent_id)
    if agent is None or agent.owner_user_id != principal.user_id:
        raise not_found()
    try:
        config = await svc.draft_configuration(
            session, profile_id=profile_id, owner_user_id=principal.user_id,
            agent_id=body.agent_id,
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
        raise Problem(409, "publication_blocked", str(exc)) from exc
    return _config_response(config)
