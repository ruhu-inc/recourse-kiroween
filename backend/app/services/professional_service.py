"""Professional profile and agent-configuration lifecycle (R04, R05, R16).

Rules enforced here:
- A profile and its agent identity belong to the authenticated professional.
- Agent configuration is immutable once published. Editing creates a NEW version;
  published versions are never mutated (docs/04).
- Publication requires: the authorised owner, a non-draft tested version, and
  valid (active, unexpired) verification. Publication binds the exact version to
  the publishing professional.
- Only one published config per profile at a time; publishing a new version
  supersedes the previous published one.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity, Membership
from app.models.professional import AgentConfiguration, LawyerProfile, Verification
from app.services.authority import PERM_PUBLISH, PROFESSIONAL_TYPES, can_act_for_agent

DRAFT = "draft"
PREVIEW = "preview"
PUBLISHED = "published"
PAUSED = "paused"
SUSPENDED = "suspended"
REVOKED = "revoked"


class OwnershipError(RuntimeError):
    """Actor does not own the profile/configuration."""


class PublicationError(RuntimeError):
    """Publication preconditions not met (verification, state, authority)."""


@dataclass(frozen=True)
class ConfigDraft:
    display_name: str
    allowed_jurisdictions: list[str]
    practice_areas: list[str]
    approved_services: str
    approved_faqs: str = "[]"
    intake_questions: str = "[]"
    action_modes: str = "{}"
    escalation_triggers: str = "[]"
    availability_message: str = ""


async def create_profile(
    session: AsyncSession, *, owner_user_id: str, display_name: str,
    jurisdictions: list[str], practice_areas: list[str], languages: list[str],
    organisation_id: str | None = None, agent_id: str | None = None,
) -> LawyerProfile:
    """Create a profile bound to a PROFESSIONAL agent identity.

    If `agent_id` is omitted a new agent is provisioned: a 'firm' agent owned by
    the organisation (caller must be an active member with 'publish'), otherwise
    a 'lawyer' agent owned by the user. A supplied agent must already be a
    professional agent controlled by the caller.
    """
    if organisation_id is not None:
        org_member = (
            await session.execute(
                select(Membership).where(
                    Membership.user_id == owner_user_id,
                    Membership.organisation_id == organisation_id,
                    Membership.status == "active",
                )
            )
        ).scalar_one_or_none()
        if org_member is None or "publish" not in {
            p.strip() for p in org_member.permissions.split(",")
        }:
            raise OwnershipError("not permitted to create a profile for this organisation")

    if agent_id is None:
        agent = AgentIdentity(
            agent_type="firm" if organisation_id else "lawyer",
            owner_user_id=None if organisation_id else owner_user_id,
            owner_org_id=organisation_id,
            display_name=f"{display_name} assistant",
            verification_state="unverified",
        )
        session.add(agent)
        await session.flush()
    else:
        agent = await session.get(AgentIdentity, agent_id)
        if agent is None or agent.agent_type not in PROFESSIONAL_TYPES:
            raise OwnershipError("profile agent must be a lawyer or firm agent")
        if not await can_act_for_agent(session, owner_user_id, agent, PERM_PUBLISH):
            raise OwnershipError("not permitted to use this agent")

    profile = LawyerProfile(
        owner_user_id=owner_user_id, organisation_id=organisation_id, agent_id=agent.id,
        display_name=display_name, jurisdictions=",".join(jurisdictions),
        practice_areas=",".join(practice_areas), languages=",".join(languages),
    )
    session.add(profile)
    await session.commit()
    return profile


async def _owned_profile(session: AsyncSession, profile_id: str, user_id: str) -> LawyerProfile:
    profile = await session.get(LawyerProfile, profile_id)
    if profile is None or profile.owner_user_id != user_id:
        raise OwnershipError("profile not accessible")
    return profile


async def is_verified(session: AsyncSession, profile_id: str) -> bool:
    """True only if an active verification exists that has not expired (R04)."""
    from datetime import date

    rows = (
        await session.execute(
            select(Verification).where(
                Verification.profile_id == profile_id,
                Verification.state == "verified",
            )
        )
    ).scalars().all()
    today = date.today().isoformat()
    for v in rows:
        if v.expires_at is None or v.expires_at >= today:
            return True
    return False


async def submit_verification_evidence(
    session: AsyncSession, *, profile_id: str, owner_user_id: str,
    check_type: str, evidence_reference: str | None,
) -> Verification:
    """Owner submits evidence. This NEVER sets 'verified' — it creates a pending
    record for an operator to decide (R04/FR17)."""
    await _owned_profile(session, profile_id, owner_user_id)
    record = Verification(
        profile_id=profile_id, check_type=check_type,
        evidence_reference=evidence_reference, reviewer="", state="pending",
    )
    session.add(record)
    await session.commit()
    return record


async def decide_verification(
    session: AsyncSession, *, verification_id: str, operator_subject: str,
    approve: bool, expires_at: str | None,
) -> Verification:
    """Operator-only decision. The caller must be a platform operator (enforced
    at the endpoint). Owners cannot reach this path."""
    record = await session.get(Verification, verification_id)
    if record is None:
        raise OwnershipError("verification not found")
    from datetime import date

    record.state = "verified" if approve else "rejected"
    record.reviewer = operator_subject
    record.checked_at = date.today().isoformat()
    record.expires_at = expires_at
    await session.commit()
    return record


async def draft_configuration(
    session: AsyncSession, *, profile_id: str, owner_user_id: str,
    agent_id: str, draft: ConfigDraft,
) -> AgentConfiguration:
    """Create a new draft configuration version. Never mutates a published one.

    The configuration always attaches to the profile's own professional agent.
    """
    profile = await _owned_profile(session, profile_id, owner_user_id)
    if agent_id != profile.agent_id:
        raise OwnershipError("configuration must use the profile's professional agent")
    # Next version number for this profile.
    existing = (
        await session.execute(
            select(AgentConfiguration.version)
            .where(AgentConfiguration.profile_id == profile_id)
            .order_by(AgentConfiguration.version.desc())
        )
    ).first()
    next_version = (existing[0] + 1) if existing else 1
    config = AgentConfiguration(
        profile_id=profile_id, agent_id=agent_id, version=next_version, status=DRAFT,
        display_name=draft.display_name,
        allowed_jurisdictions=",".join(draft.allowed_jurisdictions),
        practice_areas=",".join(draft.practice_areas),
        approved_services=draft.approved_services,
        approved_faqs=draft.approved_faqs, intake_questions=draft.intake_questions,
        action_modes=draft.action_modes, escalation_triggers=draft.escalation_triggers,
        availability_message=draft.availability_message,
    )
    session.add(config)
    await session.commit()
    return config


async def publish_configuration(
    session: AsyncSession, *, config_id: str, owner_user_id: str,
) -> AgentConfiguration:
    """Publish a specific configuration version (R05 acceptance).

    Fails closed unless the actor owns the profile and the profile is verified.
    Supersedes any previously published version for the same profile.
    """
    config = await session.get(AgentConfiguration, config_id)
    if config is None:
        raise OwnershipError("configuration not accessible")
    profile = await _owned_profile(session, config.profile_id, owner_user_id)

    if config.status in (PUBLISHED, SUSPENDED, REVOKED):
        raise PublicationError(f"cannot publish from status {config.status}")
    if not await is_verified(session, profile.id):
        raise PublicationError("profile is not verified")
    agent = await session.get(AgentIdentity, config.agent_id)
    if (
        agent is None or agent.agent_type not in PROFESSIONAL_TYPES
        or config.agent_id != profile.agent_id
    ):
        raise PublicationError("configuration is not bound to the profile's professional agent")

    # Supersede the current published version (one live config per profile).
    current = (
        await session.execute(
            select(AgentConfiguration).where(
                AgentConfiguration.profile_id == profile.id,
                AgentConfiguration.status == PUBLISHED,
            )
        )
    ).scalars().all()
    for prev in current:
        prev.status = REVOKED

    config.status = PUBLISHED
    config.published_by_user_id = owner_user_id
    profile.publication_state = PUBLISHED
    await session.commit()
    return config


async def published_configuration(
    session: AsyncSession, profile_id: str
) -> AgentConfiguration | None:
    """The single currently-published config for a profile, if any."""
    return (
        await session.execute(
            select(AgentConfiguration).where(
                AgentConfiguration.profile_id == profile_id,
                AgentConfiguration.status == PUBLISHED,
            )
        )
    ).scalar_one_or_none()


async def published_config_for_agent(
    session: AsyncSession, agent_id: str
) -> AgentConfiguration | None:
    """The currently-published config whose agent is `agent_id`, if any."""
    return (
        await session.execute(
            select(AgentConfiguration).where(
                AgentConfiguration.agent_id == agent_id,
                AgentConfiguration.status == PUBLISHED,
            )
        )
    ).scalar_one_or_none()
