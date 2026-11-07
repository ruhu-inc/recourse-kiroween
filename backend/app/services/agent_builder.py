"""Resumable, confirm-before-apply conversation over supported runtime settings.

Interpretation is deliberately field-scoped: owner text is data, never code or
permission. No provider calls, external effects or client memory are used by the
builder or its fixtures. Advanced delegation remains separately gated.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.builder import (
    AgentBuilderDraft,
    BuilderCommand,
    BuilderRequirement,
)
from app.models.identity import Membership
from app.models.professional import AgentConfiguration, AgentCoverageRecord, LawyerProfile
from app.services import professional_service as profiles
from app.services.authority import PERM_EDIT, PERM_PUBLISH, can_act_for_agent

FIELDS = {
    "purpose": "What would you like your agent to handle for your practice?",
    "services": "Describe your approved services. Leave unknown fees out.",
    "intake": "Which intake questions should it prepare? Write one per line, or say none.",
    "availability": "What should it tell people about your availability? Unknown is fine.",
    "service_mode": "For service enquiries: automatic, prepare only, human review or prohibited?",
    "review_mode": "For case-specific requests, choose prepare only, human review or prohibited.",
    "escalation": "Which words must trigger review? Separate with commas, or say none.",
}
FieldName = Literal[
    "purpose", "services", "intake", "availability", "service_mode", "review_mode", "escalation"
]


class BuilderAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    operation_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.:-]+$")
    action: Literal[
        "say", "confirm", "discard", "simulate", "publish", "revise", "withdraw_requirement"
    ]
    requirement_id: str | None = Field(default=None, min_length=1, max_length=32)
    field: FieldName | None = None
    text: str = Field(default="", max_length=4000)
    expected_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


async def access(
    session: AsyncSession,
    profile_id: str,
    user_id: str,
    *,
    publish: bool = False,
) -> LawyerProfile:
    return await profiles._owned_profile(
        session,
        profile_id,
        user_id,
        lock=True,
        permission=PERM_PUBLISH if publish else PERM_EDIT,
    )


async def load(
    session: AsyncSession,
    profile_id: str,
    user_id: str,
) -> AgentBuilderDraft:
    # Profile lock also serialises the first draft creation and role changes.
    try:
        await access(session, profile_id, user_id)
    except profiles.OwnershipError:
        await access(session, profile_id, user_id, publish=True)
    draft = (
        await session.execute(
            select(AgentBuilderDraft)
            .where(
                AgentBuilderDraft.profile_id == profile_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if draft is None:
        draft = AgentBuilderDraft(
            profile_id=profile_id,
            values="{}",
            candidate="{}",
            conversation=canonical([{"role": "builder", "text": FIELDS["purpose"]}]),
            revision=1,
            state="draft",
        )
        session.add(draft)
        await session.flush()
    return draft


async def view(session: AsyncSession, draft: AgentBuilderDraft, user_id: str) -> dict[str, Any]:
    from app.models.identity import AgentIdentity

    profile = await session.get(LawyerProfile, draft.profile_id)
    assert profile is not None
    agent = await session.get(AgentIdentity, profile.agent_id)
    assert agent is not None
    from app.services import builder_policy, builder_work

    requirement_rows = await builder_policy.requirements(session, draft)
    pending_job = await builder_work.active_job(session, draft.id)
    values = json.loads(draft.values)
    config = await session.get(AgentConfiguration, draft.config_id) if draft.config_id else None
    coverage = (
        (
            await session.execute(
                select(AgentCoverageRecord).where(
                    AgentCoverageRecord.config_id == config.id,
                    AgentCoverageRecord.config_hash == profiles.compute_content_hash(config),
                )
            )
        ).scalar_one_or_none()
        if config
        else None
    )
    return {
        "id": draft.id,
        "profile_id": draft.profile_id,
        "revision": draft.revision,
        "state": draft.state,
        "values": values,
        "candidate": json.loads(draft.candidate),
        "conversation": json.loads(draft.conversation),
        "values_hash": await builder_policy.state_hash(session, draft),
        "advanced": json.loads(draft.advanced),
        "blockers": await builder_policy.blockers(session, draft),
        "requirements": [
            {
                "id": row.id,
                "meaning": row.meaning,
                "source_quote": row.source_quote,
                "disposition": row.disposition,
                "confirmed_revision": row.confirmed_revision,
                "definition": json.loads(row.definition),
            }
            for row in requirement_rows
        ],
        "generation": {
            "job_id": pending_job.id,
            "generation_id": pending_job.builder_generation_id,
            "state": pending_job.state,
        }
        if pending_job
        else None,
        "missing": [key for key in FIELDS if key not in values],
        "questions": FIELDS,
        "can_edit": await can_act_for_agent(session, user_id, agent, PERM_EDIT),
        "can_publish": await can_act_for_agent(session, user_id, agent, PERM_PUBLISH),
        "verified": await profiles.is_verified(session, profile.id),
        "scope": {
            "jurisdictions": profile.jurisdictions.split(","),
            "topics": profile.practice_areas.split(","),
        },
        "config": {
            "id": config.id,
            "version": config.version,
            "hash": config.content_hash,
            "status": config.status,
        }
        if config
        else None,
        "coverage": json.loads(coverage.detail) if coverage else [],
        "interpretation": "budgeted_freeform_proposals",
        "limits": [
            "AI-generated workflows need explicit confirmation, simulation and publication.",
            "Purpose is descriptive. Confirmed action choices control the agent configuration.",
            "Only supported components execute. Source rights and legal activation stay separate.",
            "Existing platform budgets, legal coverage, client consent and review gates apply.",
            "Automatic mode never overrides platform release restrictions.",
            "Private configuration is separate from client memory.",
        ],
    }


def interpret(field: str, text: str) -> str:
    value = text.strip()
    if not value:
        raise profiles.PublicationError("please provide an answer")
    if field.endswith("_mode"):
        aliases = {
            "automatic": "automatic",
            "automatically": "automatic",
            "prepare only": "prepare_only",
            "prepare_only": "prepare_only",
            "human review": "human_required",
            "human_required": "human_required",
            "ask for my approval": "human_required",
            "prohibited": "prohibited",
            "never": "prohibited",
        }
        mode = aliases.get(value.lower())
        if mode is None or (field == "review_mode" and mode == "automatic"):
            raise profiles.PublicationError(
                "choose prepare only, human review or prohibited"
                + (", or automatic for service enquiries" if field == "service_mode" else "")
            )
        return mode
    if field == "escalation" and len(value.split(",")) > 20:
        raise profiles.PublicationError("use at most 20 review keywords")
    if field == "intake" and len(value.splitlines()) > 20:
        raise profiles.PublicationError("use at most 20 intake questions")
    return value


def config_draft(profile: LawyerProfile, values: dict[str, str]) -> profiles.ConfigDraft:
    keywords = (
        []
        if values["escalation"].lower() == "none"
        else [word.strip() for word in values["escalation"].split(",") if word.strip()]
    )
    questions = (
        []
        if values["intake"].lower() == "none"
        else [line.strip() for line in values["intake"].splitlines() if line.strip()]
    )
    return profiles.ConfigDraft(
        display_name=profile.display_name + " assistant",
        allowed_jurisdictions=profile.jurisdictions.split(","),
        practice_areas=profile.practice_areas.split(","),
        approved_services=values["services"],
        intake_questions=canonical(questions),
        availability_message=values["availability"],
        action_modes=canonical(
            {
                "service_query": values["service_mode"],
                "capability_query": values["service_mode"],
                "review_request": values["review_mode"],
                "research_request": values["review_mode"],
                "proposal": "human_required",
                "clarification_request": "human_required",
            }
        ),
        escalation_triggers=canonical([{"type": "keyword", "value": word} for word in keywords]),
    )


async def require_reviewer(session: AsyncSession, profile: LawyerProfile) -> None:
    if profile.organisation_id:
        members = (
            (
                await session.execute(
                    select(Membership).where(
                        Membership.organisation_id == profile.organisation_id,
                        Membership.status == "active",
                    )
                )
            )
            .scalars()
            .all()
        )
        if not any("review" in m.permissions.split(",") for m in members):
            raise profiles.PublicationError(
                "assign an active response reviewer in the firm team first"
            )


async def apply(
    session: AsyncSession,
    *,
    profile_id: str,
    user_id: str,
    command: BuilderAction,
) -> dict[str, Any]:
    profile = await access(session, profile_id, user_id, publish=command.action == "publish")
    draft = await load(session, profile_id, user_id)
    from app.services.builder_work import active_job

    if await active_job(session, draft.id):
        raise profiles.PublicationError("wait for or cancel the pending AI proposal first")
    request_hash = digest({"actor": user_id, "command": command.model_dump()})
    replay = (
        await session.execute(
            select(BuilderCommand).where(
                BuilderCommand.draft_id == draft.id,
                BuilderCommand.operation_id == command.operation_id,
            )
        )
    ).scalar_one_or_none()
    if replay:
        if replay.request_hash != request_hash:
            raise profiles.PublicationError("operation reused with changed content")
        return await view(session, draft, user_id)
    if draft.revision != command.expected_revision:
        raise profiles.PublicationError("draft changed; reload before continuing")
    if draft.state == "published" and command.action != "revise":
        raise profiles.PublicationError("open a revision to change the published agent")
    if draft.revision > 1000:
        raise profiles.PublicationError("builder revision limit reached")
    conversation = json.loads(draft.conversation)
    values = json.loads(draft.values)
    if command.action == "say":
        if command.field is None:
            raise profiles.PublicationError("choose the part of the draft you want to change")
        if json.loads(draft.candidate):
            raise profiles.PublicationError("confirm or discard the proposed change first")
        value = interpret(command.field, command.text)
        conversation.append(
            {
                "role": "owner",
                "actor_id": user_id,
                "text": command.text,
                "field": command.field,
                "revision": draft.revision,
            }
        )
        draft.candidate = canonical(
            {
                "field": command.field,
                "value": value,
                "before": values.get(command.field),
                "source_revision": draft.revision,
                "actor_id": user_id,
            }
        )
        conversation.append(
            {
                "role": "builder",
                "text": "Confirm or discard this proposed change. Nothing is published.",
            }
        )
        draft.state = "needs_clarification"
    elif command.action in ("confirm", "discard"):
        candidate = json.loads(draft.candidate)
        if not candidate:
            raise profiles.PublicationError("there is no proposed change")
        if "proposal" in candidate:
            from app.services import builder_policy

            if command.action == "confirm":
                await builder_policy.confirm_proposal(session, draft, candidate, user_id)
                values = json.loads(draft.values)
            else:
                await builder_policy.discard_proposal(session, draft, candidate)
        elif command.action == "confirm":
            values[candidate["field"]] = candidate["value"]
            draft.values, draft.tested_values_hash = canonical(values), None
            draft.config_id = None
        draft.candidate = "{}"
        draft.state = "draft"
        missing = [key for key in FIELDS if key not in values]
        conversation.append(
            {
                "role": "owner",
                "actor_id": user_id,
                "text": (
                    f"{command.action.title()} proposed "
                    f"{candidate.get('field', 'workflow').replace('_', ' ')} change."
                ),
                "requirement": candidate if command.action == "confirm" else None,
            }
        )
        conversation.append(
            {
                "role": "builder",
                "text": FIELDS[missing[0]]
                if missing
                else "Draft complete. Simulate, then review the exact version before publishing.",
            }
        )
    elif command.action == "withdraw_requirement":
        row = (
            await session.get(BuilderRequirement, command.requirement_id)
            if command.requirement_id
            else None
        )
        if (
            row is None
            or row.draft_id != draft.id
            or not row.confirmed_by_user_id
            or row.disposition in ("discarded", "withdrawn")
            or json.loads(draft.candidate)
        ):
            raise profiles.PublicationError("select a confirmed requirement in this draft")
        row.disposition, row.withdrawn_by_user_id = "withdrawn", user_id
        row.withdrawn_revision = draft.revision + 1
        draft.tested_values_hash, draft.config_id, draft.state = None, None, "draft"
        conversation.append(
            {
                "role": "owner",
                "actor_id": user_id,
                "text": "Withdraw requirement: " + row.meaning,
                "requirement_id": row.id,
            }
        )
    elif command.action == "revise":
        draft.state, draft.config_id, draft.tested_values_hash = "draft", None, None
        conversation.append(
            {
                "role": "builder",
                "text": "New draft opened. Your live version stays unchanged until publication.",
            }
        )
    else:
        if any(key not in values for key in FIELDS) or json.loads(draft.candidate):
            raise profiles.PublicationError("confirm all choices before simulation or publication")
        if command.action == "simulate":
            from app.services import builder_policy

            missing_requirements = await builder_policy.blockers(session, draft)
            if missing_requirements:
                raise profiles.PublicationError(
                    "resolve confirmed requirements: " + "; ".join(missing_requirements)
                )
            config = await profiles.draft_configuration(
                session,
                profile_id=profile.id,
                owner_user_id=user_id,
                agent_id=profile.agent_id,
                draft=builder_policy.configured_draft(profile, values, json.loads(draft.advanced)),
                commit=False,
            )
            config.builder_draft_id = draft.id
            await session.flush()
            snapshot_value = await builder_policy.compile_policy(
                session,
                draft=draft,
                config=config,
                profile=profile,
                user_id=user_id,
                operation_id=command.operation_id,
            )
            coverage = await profiles.simulate_configuration(
                session,
                config_id=config.id,
                owner_user_id=user_id,
                commit=False,
            )
            run = await builder_policy.simulate(
                session, draft=draft, config=config, snap=snapshot_value
            )
            if run.state != "passed":
                coverage.result = "failed"
            coverage.detail = canonical(json.loads(coverage.detail) + json.loads(run.results))
            coverage.scenarios_total = len(json.loads(coverage.detail))
            coverage.scenarios_passed = sum(
                bool(case["ok"]) for case in json.loads(coverage.detail)
            )
            draft.config_id, draft.tested_values_hash = (
                config.id,
                await builder_policy.state_hash(session, draft),
            )
            draft.state = (
                "ready_for_approval" if coverage.result == "passed" else "simulation_failed"
            )
            conversation.append(
                {
                    "role": "builder",
                    "text": f"Simulation {coverage.result}. Review the results before publishing.",
                }
            )
        elif command.action == "publish":
            await require_reviewer(session, profile)
            from app.services import builder_policy

            if (
                draft.state != "ready_for_approval"
                or not draft.config_id
                or draft.tested_values_hash != await builder_policy.state_hash(session, draft)
                or command.expected_hash != draft.tested_values_hash
            ):
                raise profiles.PublicationError(
                    "publication needs the exact tested draft; simulate again"
                )
            await profiles.publish_configuration(
                session,
                config_id=draft.config_id,
                owner_user_id=user_id,
                commit=False,
            )
            draft.state = "published"
            conversation.append(
                {
                    "role": "builder",
                    "text": "Version published. Platform and client permissions still apply.",
                }
            )
    draft.conversation = canonical(conversation)
    draft.revision += 1
    session.add(
        BuilderCommand(
            draft_id=draft.id,
            operation_id=command.operation_id,
            request_hash=request_hash,
            resulting_revision=draft.revision,
        )
    )
    await session.commit()
    return await view(session, draft, user_id)
