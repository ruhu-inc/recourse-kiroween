"""Names shown for people, never their authentication subject.

A user row is created on first sign-in with nothing but the identity provider's
subject, which is an opaque account id and not a name. Showing it leaks that id
to other users and tells a client nothing about who stands behind an agent.
An individual professional is therefore named by the profile they own, and
anyone still without a name gets a plain label.
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity, Organisation, User
from app.models.professional import LawyerProfile

TEAM_MEMBER = "A team member"
UNNAMED_OWNER = "Unnamed owner"


def own_name(user: User | None) -> str | None:
    """The name stored for this user, unless it is only their auth subject."""
    if user is None:
        return None
    name = (user.display_name or "").strip()
    if not name or name == user.auth_subject[:255]:
        return None
    return name


async def person_name(session: AsyncSession, user_id: str | None) -> str | None:
    """A displayable name for a user, or None when there is none to show."""
    if not user_id:
        return None
    user = await session.get(User, user_id)
    if user is None:
        return None
    name = own_name(user)
    if name:
        return name
    profile_name: str | None = await session.scalar(
        select(LawyerProfile.display_name)
        .where(LawyerProfile.owner_user_id == user_id,
               LawyerProfile.organisation_id.is_(None))
        .order_by(LawyerProfile.created_at, LawyerProfile.id).limit(1)
    )
    return (profile_name or "").strip() or None


async def acting_person_name(session: AsyncSession, user_id: str | None) -> str | None:
    """The name of someone who reviewed or wrote a reply for a professional agent."""
    if not user_id or await session.get(User, user_id) is None:
        return None
    return await person_name(session, user_id) or TEAM_MEMBER


async def owner_name(session: AsyncSession, agent: AgentIdentity) -> str:
    """The accountable principal behind an agent: its organisation or its owner."""
    if agent.owner_org_id:
        org = await session.get(Organisation, agent.owner_org_id)
        return org.name if org else "Unknown organisation"
    if agent.owner_user_id:
        user = await session.get(User, agent.owner_user_id)
        if user is None:
            return "Unknown owner"
        name = own_name(user)
        if name:
            return name
        profile_name: str | None = await session.scalar(
            select(LawyerProfile.display_name).where(LawyerProfile.agent_id == agent.id)
            .order_by(LawyerProfile.created_at, LawyerProfile.id).limit(1)
        )
        return (profile_name or "").strip() or UNNAMED_OWNER
    return "Unknown owner"
