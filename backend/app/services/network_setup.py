"""Helpers to create independently-owned agent principals (R10).

Independence means distinct principal ids, separate owners, separate memory
partitions and separate inboxes — not role prompts over a shared context. These
helpers make that structural independence explicit for demos and tests.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AgentIdentity, Organisation, User


@dataclass(frozen=True)
class PersonalAgent:
    user: User
    agent: AgentIdentity


@dataclass(frozen=True)
class FirmAgent:
    org: Organisation
    agent: AgentIdentity


async def create_personal_agent(session: AsyncSession, display_name: str) -> PersonalAgent:
    user = User(auth_subject="auth_" + uuid.uuid4().hex, display_name=display_name)
    session.add(user)
    await session.flush()
    agent = AgentIdentity(
        agent_type="personal", owner_user_id=user.id, display_name=f"{display_name}'s agent",
    )
    session.add(agent)
    await session.commit()
    return PersonalAgent(user=user, agent=agent)


async def create_firm_agent(session: AsyncSession, name: str) -> FirmAgent:
    """Create an independently-owned firm principal. Each firm is a distinct org
    with its own agent identity — no shared owner with any other firm."""
    org = Organisation(name=name, org_type="firm", jurisdiction="configured_jurisdiction")
    session.add(org)
    await session.flush()
    agent = AgentIdentity(
        agent_type="firm", owner_org_id=org.id, display_name=f"{name} Assistant",
        verification_state="demo_only",
    )
    session.add(agent)
    await session.commit()
    return FirmAgent(org=org, agent=agent)
