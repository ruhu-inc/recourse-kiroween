"""Demonstration seeding (R15) — development/demo only.

Creates two clearly-labelled DEMONSTRATION firm agents so the multi-agent journey
is visible without onboarding real professionals. These personas are explicitly
marked demo_only and must never be presented as representing a real lawyer who
has not consented. Disabled outside development/demo environments.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.config import Settings, get_settings
from app.core.problem import Problem
from app.db.session import get_session
from app.models.identity import AgentIdentity
from app.services.network_setup import create_firm_agent

router = APIRouter(prefix="/v1/demo", tags=["demo"])


class DemoFirm(BaseModel):
    agent_id: str
    display_name: str
    verification_state: str


class DemoFirmsResponse(BaseModel):
    firms: list[DemoFirm]
    note: str


@router.post("/firms", response_model=DemoFirmsResponse)
async def seed_demo_firms(
    _: Principal = Depends(get_principal),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> DemoFirmsResponse:
    if settings.environment not in ("development", "demo"):
        raise Problem(403, "demo_disabled", "demo seeding is disabled in this environment")

    names = ["Demo Firm A (demonstration)", "Demo Firm B (demonstration)"]
    firms: list[DemoFirm] = []
    for name in names:
        # Idempotent: reuse an existing demo firm with this display name.
        existing = (
            await session.execute(
                select(AgentIdentity).where(
                    AgentIdentity.display_name == f"{name} Assistant",
                    AgentIdentity.agent_type == "firm",
                )
            )
        ).scalar_one_or_none()
        agent = existing
        if agent is None:
            created = await create_firm_agent(session, name)
            agent = created.agent
        firms.append(DemoFirm(
            agent_id=agent.id, display_name=agent.display_name,
            verification_state=agent.verification_state,
        ))
    return DemoFirmsResponse(
        firms=firms,
        note=("These are clearly-labelled demonstration firm agents, not real "
              "lawyers. They exist so the multi-agent journey can be shown."),
    )
