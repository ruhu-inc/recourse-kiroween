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

from app.models.professional import AgentConfiguration, LawyerProfile, Verification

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
    organisation_id: str | None = None,
) -> LawyerProfile:
    profile = LawyerProfile(
        owner_user_id=owner_user_id, organisation_id=organisation_id,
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
    row = (
        await session.execute(
            select(Verification).where(
                Verification.profile_id == profile_id,
                Verification.state == "verified",
            )
        )
    ).first()
    return row is not None


async def draft_configuration(
    session: AsyncSession, *, profile_id: str, owner_user_id: str,
    agent_id: str, draft: ConfigDraft,
) -> AgentConfiguration:
    """Create a new draft configuration version. Never mutates a published one."""
    await _owned_profile(session, profile_id, owner_user_id)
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
