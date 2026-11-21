"""Development-only idempotent local seed script.

Bootstraps a verified, listed lawyer profile with a published agent
configuration and a sample draft advisory category for local development
testing. Strictly refuses to run outside ``ENVIRONMENT=development``.

Usage:
    cd backend && .venv/bin/python scripts/seed_local_dev.py
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

# Ensure `backend/` is on sys.path when invoked as `python scripts/seed_local_dev.py`.
_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.core.config import Settings, get_settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.advisory import AdvisoryCategoryVersion  # noqa: E402
from app.models.identity import AgentIdentity, User  # noqa: E402
from app.models.professional import (  # noqa: E402
    AgentConfiguration,
    LawyerProfile,
    Verification,
)
from app.services import advisory_category, professional_service  # noqa: E402

DEV_OPERATOR_SUBJECT = "dev_operator_local"
DEV_LAWYER_SUBJECT = "dev_lawyer_local"
DEV_ADVISORY_CATEGORY_KEY = "local_dev_employment_contracts"


def _require_development_environment(settings: Settings) -> None:
    raw_env = os.environ.get("ENVIRONMENT")
    if raw_env is not None and raw_env.strip().lower() != "development":
        raise RuntimeError(
            f"seed_local_dev is refused when ENVIRONMENT={raw_env!r} (development only)"
        )
    if settings.environment != "development":
        raise RuntimeError(
            f"seed_local_dev is refused in environment={settings.environment!r} (development only)"
        )


async def seed_local_dev(
    session: AsyncSession, *, settings: Settings | None = None
) -> dict[str, Any]:
    """Idempotently bootstrap local dev lawyer profile, published config, and sample category."""
    active_settings = settings or get_settings()
    _require_development_environment(active_settings)

    operator = await session.scalar(
        select(User).where(User.auth_subject == DEV_OPERATOR_SUBJECT)
    )
    if operator is None:
        operator = User(
            auth_subject=DEV_OPERATOR_SUBJECT,
            display_name="Local Dev Operator",
            account_role="personal",
        )
        session.add(operator)
        await session.flush()

    lawyer = await session.scalar(
        select(User).where(User.auth_subject == DEV_LAWYER_SUBJECT)
    )
    if lawyer is None:
        lawyer = User(
            auth_subject=DEV_LAWYER_SUBJECT,
            display_name="Adaeze Okonkwo (Local Dev)",
            account_role="professional",
        )
        session.add(lawyer)
        await session.flush()

    agent = await session.scalar(
        select(AgentIdentity).where(
            AgentIdentity.owner_user_id == lawyer.id,
            AgentIdentity.agent_type == "lawyer",
        )
    )
    if agent is None:
        agent = AgentIdentity(
            agent_type="lawyer",
            owner_user_id=lawyer.id,
            display_name="Adaeze Okonkwo Legal Agent",
            status="active",
        )
        session.add(agent)
        await session.flush()

    profile = await session.scalar(
        select(LawyerProfile).where(LawyerProfile.agent_id == agent.id)
    )
    if profile is None:
        profile = LawyerProfile(
            owner_user_id=lawyer.id,
            agent_id=agent.id,
            display_name="Adaeze Okonkwo",
            jurisdictions="england_and_wales,gb-eaw",
            practice_areas="employment,commercial_contracts",
            languages="en",
            publication_state="published",
        )
        session.add(profile)
        await session.flush()
    elif profile.publication_state != "published":
        profile.publication_state = "published"
        await session.flush()

    verification = await session.scalar(
        select(Verification).where(
            Verification.profile_id == profile.id,
            Verification.state == "verified",
        )
    )
    if verification is None:
        verification = Verification(
            profile_id=profile.id,
            check_type="bar_membership",
            reviewer=DEV_OPERATOR_SUBJECT,
            state="verified",
            checked_at="2026-01-01",
            expires_at="2099-12-31",
        )
        session.add(verification)
        await session.flush()

    config = await session.scalar(
        select(AgentConfiguration).where(
            AgentConfiguration.agent_id == agent.id,
            AgentConfiguration.status == "published",
        )
    )
    if config is None:
        action_modes = json.dumps(
            {"service_query": "automatic", "review_request": "human_required"},
            sort_keys=True,
        )
        approved_services = "Employment disputes and commercial contract review (local dev)"
        digest = hashlib.sha256(
            f"{profile.id}:{agent.id}:{approved_services}:{action_modes}".encode()
        ).hexdigest()
        config = AgentConfiguration(
            profile_id=profile.id,
            agent_id=agent.id,
            version=1,
            status="published",
            display_name="Adaeze Okonkwo Legal Agent",
            allowed_jurisdictions="england_and_wales,gb-eaw",
            practice_areas="employment,commercial_contracts",
            approved_services=approved_services,
            approved_faqs="[]",
            intake_questions="[]",
            action_modes=action_modes,
            escalation_triggers="[]",
            availability_message="Available for local development testing.",
            content_hash=digest,
        )
        session.add(config)
        await session.flush()

    category = await session.scalar(
        select(AdvisoryCategoryVersion).where(
            AdvisoryCategoryVersion.category_key == DEV_ADVISORY_CATEGORY_KEY,
            AdvisoryCategoryVersion.version == 1,
        )
    )
    if category is None:
        category = await advisory_category.create_draft(
            session,
            operator_user_id=operator.id,
            category_key=DEV_ADVISORY_CATEGORY_KEY,
            fields={
                "title": "Local Dev Employment & Services Contracts (Draft)",
                "contract_family": "employment_contract",
                "supported_languages": ["en"],
                "scope": {
                    "jurisdictions": ["england_and_wales"],
                    "topic_families": ["employment"],
                    "issue_families": ["termination_notice"],
                    "party_roles": ["employee", "employer"],
                },
                "required_facts": ["jurisdiction", "employment_start_date"],
                "required_source_classes": ["statute"],
                "source_checks": {
                    "currentness_required": True,
                    "applicability_required": True,
                },
                "permitted_claim_kinds": ["document_observation", "legal_rule"],
                "permitted_recommendation_types": ["next_step_option"],
            },
        )

    listed = await professional_service.is_listed(session, profile, agent)
    await session.commit()
    return {
        "operator_user_id": operator.id,
        "lawyer_user_id": lawyer.id,
        "agent_id": agent.id,
        "profile_id": profile.id,
        "config_id": config.id,
        "advisory_category_id": category.id,
        "advisory_category_state": category.state,
        "listed": listed,
    }


async def _run_cli() -> int:
    settings = get_settings()
    _require_development_environment(settings)
    async with SessionLocal() as session:
        result = await seed_local_dev(session, settings=settings)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def main() -> int:
    try:
        return asyncio.run(_run_cli())
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
