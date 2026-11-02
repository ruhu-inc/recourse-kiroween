"""Who may act for an agent (R16/R17).

An individual lawyer agent is controlled by its owning user. A firm agent is
controlled by members of the owning organisation who hold the required
permission; membership alone grants nothing.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity, Membership

PROFESSIONAL_TYPES = ("lawyer", "firm")
PERM_REVIEW = "review"
PERM_PUBLISH = "publish"
PERM_EDIT = "edit"


async def can_act_for_agent(
    session: AsyncSession, user_id: str, agent: AgentIdentity, permission: str
) -> bool:
    if agent.owner_user_id is not None:
        return agent.owner_user_id == user_id
    if agent.owner_org_id is None:
        return False
    membership = (
        await session.execute(
            select(Membership).where(
                Membership.user_id == user_id,
                Membership.organisation_id == agent.owner_org_id,
                Membership.status == "active",
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        return False
    perms = {p.strip() for p in membership.permissions.split(",") if p.strip()}
    return permission in perms


async def agents_user_can_act_for(
    session: AsyncSession, user_id: str, permission: str
) -> list[str]:
    """Professional agent ids this user may act for with `permission`."""
    own = (
        await session.execute(
            select(AgentIdentity.id).where(
                AgentIdentity.owner_user_id == user_id,
                AgentIdentity.agent_type.in_(PROFESSIONAL_TYPES),
            )
        )
    ).scalars().all()
    memberships = (
        await session.execute(
            select(Membership).where(
                Membership.user_id == user_id, Membership.status == "active"
            )
        )
    ).scalars().all()
    org_ids = [
        m.organisation_id for m in memberships
        if permission in {p.strip() for p in m.permissions.split(",")}
    ]
    org_agents: list[str] = []
    if org_ids:
        org_agents = list((
            await session.execute(
                select(AgentIdentity.id).where(
                    AgentIdentity.owner_org_id.in_(org_ids),
                    AgentIdentity.agent_type.in_(PROFESSIONAL_TYPES),
                )
            )
        ).scalars().all())
    return list(own) + org_agents
