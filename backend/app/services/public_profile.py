"""What a public profile page may show (professional-presence Requirement 36).

Only business facts about a Listed agent or a firm with a Listed agent: names,
handles, the kind of agent, who it acts for, verification as a yes, the areas
and places it covers, languages and verified domains. Never an account id,
configuration, evidence, reviewer, verification date, connection or matter.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity, Organisation
from app.models.professional import AgentConfiguration, LawyerProfile
from app.services import firm_domains, handle_service, people


@dataclass
class AgentCard:
    display_name: str
    handle: str
    agent_type: str  # lawyer | firm
    owner_name: str
    jurisdictions: list[str]
    practice_areas: list[str]
    languages: list[str]


@dataclass
class FirmInfo:
    name: str
    handle: str | None
    domains: list[str] = field(default_factory=list)


@dataclass
class AgentPage:
    agent: AgentCard
    firm: FirmInfo | None


@dataclass
class FirmPage:
    firm: FirmInfo
    agents: list[AgentCard]


@dataclass
class Redirect:
    to: str


def _split(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


# Languages are stored as codes; a page shows their names.
_LANGUAGES = {"en": "English", "fr": "French", "pt": "Portuguese", "es": "Spanish",
              "yo": "Yoruba", "ig": "Igbo", "ha": "Hausa", "sw": "Swahili", "ar": "Arabic",
              "de": "German"}


def _language(code: str) -> str:
    return _LANGUAGES.get(code.lower(), code)


async def _card(session: AsyncSession, profile: LawyerProfile, handle: str) -> AgentCard:
    agent = await session.get(AgentIdentity, profile.agent_id)
    config = (
        await session.execute(
            select(AgentConfiguration).where(
                AgentConfiguration.profile_id == profile.id,
                AgentConfiguration.status == "published",
            ).limit(1)
        )
    ).scalar_one_or_none()
    return AgentCard(
        display_name=(config.display_name if config else profile.display_name),
        handle=handle,
        agent_type=agent.agent_type if agent else "lawyer",
        owner_name=await people.owner_name(session, agent) if agent else "",
        jurisdictions=_split(config.allowed_jurisdictions if config else profile.jurisdictions),
        practice_areas=_split(config.practice_areas if config else profile.practice_areas),
        languages=[_language(code) for code in _split(profile.languages)],
    )


async def _firm_info(session: AsyncSession, organisation: Organisation) -> FirmInfo:
    handle = (await handle_service.firm_handles(session, [organisation.id])).get(organisation.id)
    domains = (await firm_domains.verified_domains(session, [organisation.id])).get(
        organisation.id, [])
    return FirmInfo(name=organisation.name, handle=handle, domains=domains)


async def page_for(
    session: AsyncSession, raw: str
) -> AgentPage | FirmPage | Redirect | None:
    """The page for `/@raw`, a redirect, or None for the one not-available page."""
    found = await handle_service.resolve(session, raw, team_profile_ids=set())
    if found is None or found.status == "unavailable":
        return None
    if found.status == "moved":
        return Redirect(found.moved_to) if found.moved_to else None
    if found.kind == "firm" and found.organisation is not None:
        handle_of = await handle_service.active_by_agent(
            session, [p.agent_id for p in found.agents])
        cards = [
            await _card(session, p, handle_of[p.agent_id])
            for p in found.agents
            if p.agent_id in handle_of
        ]
        if not cards:
            return None
        return FirmPage(firm=await _firm_info(session, found.organisation), agents=cards)
    profile = found.profile
    if profile is None:
        return None
    firm = None
    if profile.organisation_id:
        organisation = await session.get(Organisation, profile.organisation_id)
        if organisation is not None and organisation.status == "active":
            firm = await _firm_info(session, organisation)
    return AgentPage(agent=await _card(session, profile, found.handle), firm=firm)
