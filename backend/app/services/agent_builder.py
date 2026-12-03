"""Resumable, confirm-before-apply conversation over supported runtime settings.

Interpretation is deliberately field-scoped: owner text is data, never code or
permission. No provider calls, external effects or client memory are used by the
builder or its fixtures. Advanced delegation remains separately gated.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.builder import (
    AgentBuilderDraft,
    BuilderCommand,
    BuilderGeneration,
    BuilderRequirement,
)
from app.models.identity import AgentIdentity, Membership
from app.models.professional import (
    AgentConfiguration,
    AgentCoverageRecord,
    AgentWorkflowVersion,
    DelegationPolicyVersion,
    LawyerProfile,
)
from app.services import firm_fees
from app.services import professional_service as profiles
from app.services.authority import PERM_EDIT, PERM_PUBLISH, PERM_REVIEW, can_act_for_agent

POLICY_EXPIRY_WARNING_DAYS = 14
# "prepare_only" is a stored value from before it merged into review: it reads
# exactly like human_required (drafted, then a lawyer reviews it before sending).
_MODE_RANK = {"automatic": 0, "human_required": 1, "prepare_only": 1, "prohibited": 3}
_KNOWN_REQUEST_TYPES = frozenset(
    {
        "capability_query",
        "service_query",
        "research_request",
        "review_request",
        "clarification_request",
        "proposal",
    }
)

FIELDS = {
    "purpose": "What would you like your agent to handle for your practice?",
    "services": "Describe your approved services. Leave unknown fees out.",
    "intake": "Which intake questions should it prepare? Write one per line, or say none.",
    "availability": "What should it tell people about your availability? Unknown is fine.",
    "service_mode": "For service enquiries: automatic, human review or prohibited?",
    "review_mode": "For case-specific requests, choose human review or prohibited.",
    "escalation": "Which words must trigger review? Separate with commas, or say none.",
}
# The owner's names for the draft's parts, for events in the history.
FIELD_LABELS = {
    "purpose": "Purpose",
    "services": "Approved services",
    "intake": "Intake questions",
    "availability": "Availability",
    "service_mode": "Service enquiries",
    "review_mode": "Case-specific requests",
    "escalation": "Review keywords",
    "fees": "Fees",
}
# Optional parts of the draft: set and confirmed like the others, never asked for.
OPTIONAL_FIELDS = ("fees",)
FieldName = Literal[
    "purpose", "services", "intake", "availability", "service_mode", "review_mode", "escalation",
    "fees",
]


class RestrictionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action_modes: dict[str, str] = Field(default_factory=dict)
    remove_jurisdictions: list[str] = Field(default_factory=list)
    remove_practice_areas: list[str] = Field(default_factory=list)
    add_escalation_keywords: list[str] = Field(default_factory=list)
    pause_all_automatic: bool = False
    prohibit_all: bool = False


class BuilderAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    operation_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.:-]+$")
    action: Literal[
        "say",
        "confirm",
        "discard",
        "simulate",
        "publish",
        "revise",
        "withdraw_requirement",
        "keep_requirement",
        "restrict",
        "pause",
        "resume",
        "rollback",
    ]
    requirement_id: str | None = Field(default=None, min_length=1, max_length=32)
    field: FieldName | None = None
    text: str = Field(default="", max_length=4000)
    expected_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    restrictions: RestrictionPatch | None = None
    target_config_id: str | None = Field(default=None, min_length=1, max_length=64)
    # With action "say" and field "fees": the whole list of fees (empty clears it).
    fees: list[firm_fees.Fee] | None = Field(default=None, max_length=firm_fees.MAX_FEES)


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


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def _live_configuration(
    session: AsyncSession, profile_id: str
) -> AgentConfiguration | None:
    return (
        await session.execute(
            select(AgentConfiguration)
            .where(
                AgentConfiguration.profile_id == profile_id,
                AgentConfiguration.status.in_((profiles.PUBLISHED, profiles.PAUSED)),
            )
            .order_by(AgentConfiguration.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _diff_from_live(
    session: AsyncSession,
    profile: LawyerProfile,
    values: dict[str, Any],
    advanced: dict[str, Any],
    live: AgentConfiguration | None,
) -> dict[str, Any] | None:
    if live is None:
        return None
    from app.services import builder_policy

    field_changes: list[dict[str, Any]] = []
    mode_changes: list[dict[str, Any]] = []
    rule_changes: list[dict[str, Any]] = []
    widens_authority = False

    live_modes = json.loads(live.action_modes or "{}")
    if all(key in values for key in FIELDS):
        candidate = builder_policy.configured_draft(profile, values, advanced)
        comparisons = (
            ("display_name", live.display_name, candidate.display_name),
            (
                "allowed_jurisdictions",
                live.allowed_jurisdictions,
                ",".join(candidate.allowed_jurisdictions),
            ),
            ("practice_areas", live.practice_areas, ",".join(candidate.practice_areas)),
            ("approved_services", live.approved_services, candidate.approved_services),
            ("intake_questions", live.intake_questions, candidate.intake_questions),
            ("availability_message", live.availability_message, candidate.availability_message),
            ("escalation_triggers", live.escalation_triggers, candidate.escalation_triggers),
            ("fees", live.fees, candidate.fees),
        )
        for field_name, before_val, after_val in comparisons:
            if before_val != after_val:
                field_changes.append(
                    {"field": field_name, "before": before_val, "after": after_val}
                )
        live_j = {v.strip() for v in live.allowed_jurisdictions.split(",") if v.strip()}
        cand_j = {v.strip() for v in candidate.allowed_jurisdictions if v.strip()}
        live_p = {v.strip() for v in live.practice_areas.split(",") if v.strip()}
        cand_p = {v.strip() for v in candidate.practice_areas if v.strip()}
        if not cand_j <= live_j or not cand_p <= live_p:
            widens_authority = True
        cand_modes = json.loads(candidate.action_modes or "{}")
        for rtype in sorted(set(live_modes) | set(cand_modes)):
            before_m = live_modes.get(rtype, "prohibited")
            after_m = cand_modes.get(rtype, "prohibited")
            if before_m != after_m:
                direction = (
                    "widened"
                    if _MODE_RANK.get(after_m, 3) < _MODE_RANK.get(before_m, 3)
                    else "narrowed"
                )
                if direction == "widened":
                    widens_authority = True
                mode_changes.append(
                    {
                        "request_type": rtype,
                        "before": before_m,
                        "after": after_m,
                        "direction": direction,
                    }
                )

    live_rules_by_id: dict[str, dict[str, Any]] = {}
    if live.policy_revision:
        live_policy_row = (
            await session.execute(
                select(DelegationPolicyVersion).where(
                    DelegationPolicyVersion.config_id == live.id,
                    DelegationPolicyVersion.version == live.policy_revision,
                )
            )
        ).scalar_one_or_none()
        if live_policy_row is not None:
            for rule in json.loads(live_policy_row.definition).get("rules", []):
                live_rules_by_id[rule["id"]] = rule
    draft_rules_by_id = {
        rule["id"]: rule
        for rule in ((advanced.get("policy") or {}).get("rules") or [])
        if isinstance(rule, dict) and "id" in rule
    }
    for rule_id in sorted(set(live_rules_by_id) | set(draft_rules_by_id)):
        before_rule = live_rules_by_id.get(rule_id)
        after_rule = draft_rules_by_id.get(rule_id)
        if before_rule is None and after_rule is not None:
            rule_changes.append(
                {"rule_id": rule_id, "change": "added", "before": None, "after": after_rule}
            )
            if after_rule.get("mode") != "prohibited":
                widens_authority = True
        elif before_rule is not None and after_rule is None:
            rule_changes.append(
                {"rule_id": rule_id, "change": "removed", "before": before_rule, "after": None}
            )
        elif before_rule != after_rule:
            rule_changes.append(
                {
                    "rule_id": rule_id,
                    "change": "modified",
                    "before": before_rule,
                    "after": after_rule,
                }
            )
            if before_rule and after_rule:
                if _MODE_RANK.get(after_rule.get("mode", "prohibited"), 3) < _MODE_RANK.get(
                    before_rule.get("mode", "prohibited"), 3
                ):
                    widens_authority = True

    return {
        "live_config_id": live.id,
        "live_version": live.version,
        "live_status": live.status,
        "live_hash": live.content_hash,
        "has_changes": bool(field_changes or mode_changes or rule_changes),
        "widens_authority": widens_authority,
        "fields": field_changes,
        "action_modes": mode_changes,
        "rules": rule_changes,
    }


async def _policy_expiry_warning(
    session: AsyncSession,
    live: AgentConfiguration | None,
    advanced: dict[str, Any],
) -> dict[str, Any] | None:
    policy_data: dict[str, Any] | None = None
    source = "draft"
    if live is not None and live.policy_revision:
        row = (
            await session.execute(
                select(DelegationPolicyVersion).where(
                    DelegationPolicyVersion.config_id == live.id,
                    DelegationPolicyVersion.version == live.policy_revision,
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            policy_data = json.loads(row.definition)
            source = "live"
    if policy_data is None and isinstance(advanced.get("policy"), dict):
        policy_data = advanced["policy"]
    if not policy_data:
        return None
    review_at = _parse_iso_utc(policy_data.get("review_at"))
    expires_at = _parse_iso_utc(policy_data.get("expires_at"))
    cutoffs = [dt for dt in (review_at, expires_at) if dt is not None]
    if not cutoffs:
        return None
    from app.services import task_service

    now = await task_service.database_time(session)
    cutoff = min(cutoffs)
    remaining = cutoff - now
    if now >= cutoff:
        return {
            "source": source,
            "status": "expired",
            "review_at": review_at.isoformat() if review_at else None,
            "expires_at": expires_at.isoformat() if expires_at else None,
            "seconds_remaining": 0,
            "days_remaining": 0,
            "message": (
                "Delegation policy has expired or reached its review date. "
                "Publish a new version to renew it."
            ),
        }
    if remaining <= timedelta(days=POLICY_EXPIRY_WARNING_DAYS):
        days = max(1, int(remaining.total_seconds() // 86400) + (1 if remaining.seconds else 0))
        return {
            "source": source,
            "status": "expiring_soon",
            "review_at": review_at.isoformat() if review_at else None,
            "expires_at": expires_at.isoformat() if expires_at else None,
            "seconds_remaining": int(remaining.total_seconds()),
            "days_remaining": days,
            "message": (
                f"Delegation policy is due for review or expiry in {days} day(s). "
                "Publish a new version before it lapses."
            ),
        }
    return None


async def view(session: AsyncSession, draft: AgentBuilderDraft, user_id: str) -> dict[str, Any]:
    profile = await session.get(LawyerProfile, draft.profile_id)
    assert profile is not None
    agent = await session.get(AgentIdentity, profile.agent_id)
    assert agent is not None
    from app.services import builder_policy, builder_work

    requirement_rows = await builder_policy.requirements(session, draft)
    pending_job = await builder_work.active_job(session, draft.id)
    # A Test-tab reply shares the builder's job; it isn't a pending proposal.
    pending_test = None
    if pending_job is not None and pending_job.builder_generation_id:
        from app.services import builder_test_reply

        pending_generation = await session.get(BuilderGeneration, pending_job.builder_generation_id)
        if pending_generation is not None and builder_test_reply.is_test(pending_generation):
            pending_test, pending_job = pending_job, None
    values = json.loads(draft.values)
    advanced = json.loads(draft.advanced)
    config = await session.get(AgentConfiguration, draft.config_id) if draft.config_id else None
    live = await _live_configuration(session, profile.id)
    version_rows = (
        await session.execute(
            select(AgentConfiguration)
            .where(AgentConfiguration.profile_id == profile.id)
            .order_by(AgentConfiguration.version.desc())
        )
    ).scalars().all()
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
        "advanced": advanced,
        "blockers": await builder_policy.blockers(session, draft),
        "blocking": await builder_policy.blocking(session, draft),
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
        "test_reply": {
            "job_id": pending_test.id,
            "generation_id": pending_test.builder_generation_id,
            "state": pending_test.state,
        }
        if pending_test
        else None,
        "missing": [key for key in FIELDS if key not in values],
        "questions": FIELDS,
        "can_edit": await can_act_for_agent(session, user_id, agent, PERM_EDIT),
        "can_publish": await can_act_for_agent(session, user_id, agent, PERM_PUBLISH),
        "verified": await profiles.is_verified(session, profile.id),
        "reviewer_ready": await has_reviewer(session, profile),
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
        "versions": [
            {
                "id": row.id,
                "version": row.version,
                "status": row.status,
                "content_hash": row.content_hash,
                "has_policy": bool(row.policy_revision),
                "published_by_user_id": row.published_by_user_id,
            }
            for row in version_rows
        ],
        "diff_from_live": await _diff_from_live(session, profile, values, advanced, live),
        "policy_expiry_warning": await _policy_expiry_warning(session, live, advanced),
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


def normalise_mode(mode: str) -> str:
    """New choices store human_required where people once picked prepare_only."""
    return "human_required" if mode == "prepare_only" else mode


def interpret(field: str, text: str) -> str:
    value = text.strip()
    if not value:
        raise profiles.PublicationError("please provide an answer")
    if field.endswith("_mode"):
        aliases = {
            "automatic": "automatic",
            "automatically": "automatic",
            # Earlier wording: drafting for review is now simply human review.
            "prepare only": "human_required",
            "prepare_only": "human_required",
            "human review": "human_required",
            "human_required": "human_required",
            "ask for my approval": "human_required",
            "prohibited": "prohibited",
            "never": "prohibited",
        }
        mode = aliases.get(value.lower())
        if mode is None or (field == "review_mode" and mode == "automatic"):
            raise profiles.PublicationError(
                "choose human review or prohibited"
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
        fees=values.get("fees") or "[]",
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


async def has_reviewer(session: AsyncSession, profile: LawyerProfile) -> bool:
    """A firm agent needs an active reviewer before publication; a lawyer reviews their own."""
    try:
        await require_reviewer(session, profile)
    except profiles.PublicationError:
        return False
    return True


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
        from app.services.authority import PERM_REVIEW, has_permission

        if not any(has_permission(m.permissions, PERM_REVIEW) for m in members):
            raise profiles.PublicationError(
                "assign an active response reviewer in the firm team first"
            )


async def _apply_restrict(
    session: AsyncSession,
    *,
    profile: LawyerProfile,
    draft: AgentBuilderDraft,
    user_id: str,
    operation_id: str,
    restrictions: RestrictionPatch,
) -> AgentConfiguration:
    """Publish a strictly narrower version of the live configuration in one transaction.

    Never widens any action mode, jurisdiction, practice area, or escalation trigger.
    """
    from app.services import builder_policy

    live = (
        await session.execute(
            select(AgentConfiguration)
            .where(
                AgentConfiguration.profile_id == profile.id,
                AgentConfiguration.status == profiles.PUBLISHED,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if live is None:
        raise profiles.PublicationError("no live configuration to restrict")
    if json.loads(draft.candidate):
        raise profiles.PublicationError("confirm or discard the proposed change first")

    live_modes = json.loads(live.action_modes or "{}")
    new_modes = dict(live_modes)
    if restrictions.prohibit_all:
        for rtype in _KNOWN_REQUEST_TYPES:
            new_modes[rtype] = "prohibited"
    elif restrictions.pause_all_automatic:
        for rtype, mode in list(new_modes.items()):
            if mode == "automatic":
                new_modes[rtype] = "human_required"

    for rtype, requested_mode in restrictions.action_modes.items():
        target_mode = normalise_mode(requested_mode)
        if rtype not in _KNOWN_REQUEST_TYPES or target_mode not in _MODE_RANK:
            raise profiles.PublicationError("unsupported request type or action mode")
        current_mode = new_modes.get(rtype, "prohibited")
        if _MODE_RANK[target_mode] < _MODE_RANK[current_mode]:
            raise profiles.PublicationError(
                f"restrict cannot widen {rtype} from {current_mode} to {target_mode}"
            )
        new_modes[rtype] = target_mode

    live_jurisdictions = [j.strip() for j in live.allowed_jurisdictions.split(",") if j.strip()]
    remove_j = {j.strip() for j in restrictions.remove_jurisdictions if j.strip()}
    if not remove_j <= set(live_jurisdictions):
        raise profiles.PublicationError("cannot remove a jurisdiction not on the live agent")
    new_jurisdictions = [j for j in live_jurisdictions if j not in remove_j]
    if not new_jurisdictions:
        raise profiles.PublicationError("at least one jurisdiction must remain")

    live_areas = [a.strip() for a in live.practice_areas.split(",") if a.strip()]
    remove_a = {a.strip() for a in restrictions.remove_practice_areas if a.strip()}
    if not remove_a <= set(live_areas):
        raise profiles.PublicationError("cannot remove a practice area not on the live agent")
    new_areas = [a for a in live_areas if a not in remove_a]
    if not new_areas:
        raise profiles.PublicationError("at least one practice area must remain")

    live_triggers = json.loads(live.escalation_triggers or "[]")
    existing_kw = {
        t["value"].lower()
        for t in live_triggers
        if isinstance(t, dict) and t.get("type") == "keyword" and isinstance(t.get("value"), str)
    }
    new_triggers = list(live_triggers)
    for kw in restrictions.add_escalation_keywords:
        cleaned = kw.strip()
        if cleaned and cleaned.lower() not in existing_kw:
            existing_kw.add(cleaned.lower())
            new_triggers.append({"type": "keyword", "value": cleaned})
    if len(new_triggers) > 20:
        raise profiles.PublicationError("use at most 20 review keywords")

    if (
        new_modes == live_modes
        and new_jurisdictions == live_jurisdictions
        and new_areas == live_areas
        and new_triggers == live_triggers
    ):
        raise profiles.PublicationError("restriction makes no narrowing change")

    values = json.loads(draft.values)
    advanced = json.loads(draft.advanced)
    if "service_query" in new_modes:
        values["service_mode"] = new_modes["service_query"]
    if "review_request" in new_modes:
        values["review_mode"] = new_modes["review_request"]
    if new_triggers:
        kw_list = [
            t["value"]
            for t in new_triggers
            if isinstance(t, dict)
            and t.get("type") == "keyword"
            and isinstance(t.get("value"), str)
        ]
        values["escalation"] = ", ".join(kw_list) if kw_list else "none"
    else:
        values["escalation"] = "none"

    if (
        new_jurisdictions != [j.strip() for j in profile.jurisdictions.split(",") if j.strip()]
        or new_areas != [a.strip() for a in profile.practice_areas.split(",") if a.strip()]
    ):
        advanced["scope_override"] = {
            "jurisdictions": new_jurisdictions,
            "practice_areas": new_areas,
        }
    else:
        advanced.pop("scope_override", None)

    policy_data = advanced.get("policy")
    if live.policy_revision and isinstance(policy_data, dict) and policy_data.get("rules"):
        narrowed_rules = []
        for rule in policy_data["rules"]:
            rule_copy = dict(rule)
            rule_modes: list[str] = [
                str(new_modes.get(rt, rule_copy["mode"])) for rt in rule_copy["request_types"]
            ]
            tightest = max(rule_modes, key=_MODE_RANK.__getitem__)
            if _MODE_RANK[tightest] > _MODE_RANK[str(rule_copy["mode"])]:
                rule_copy["mode"] = tightest
            narrowed_rules.append(rule_copy)
        policy_data = {
            **policy_data,
            "rules": narrowed_rules,
            "jurisdictions": new_jurisdictions,
            "topics": new_areas,
        }
        advanced["policy"] = policy_data
        advanced.pop("mode_overrides", None)
    else:
        advanced["mode_overrides"] = new_modes

    draft.values = canonical(values)
    draft.advanced = canonical(advanced)

    # Re-bind confirmed requirements whose targeted values were explicitly narrowed.
    for row in await builder_policy.requirements(session, draft):
        if row.disposition != "mapped" or not row.confirmed_by_user_id:
            continue
        definition = json.loads(row.definition)
        target = definition.get("target")
        if target in ("service_mode", "review_mode", "escalation", "rules"):
            definition["binding_hash"] = digest(
                builder_policy.target_value(target, values, advanced)
            )
            row.definition = canonical(definition)

    missing_requirements = await builder_policy.blockers(session, draft)
    if missing_requirements:
        raise profiles.PublicationError(
            "resolve confirmed requirements: " + "; ".join(missing_requirements)
        )

    new_config = await profiles.draft_configuration(
        session,
        profile_id=profile.id,
        owner_user_id=user_id,
        agent_id=profile.agent_id,
        draft=builder_policy.configured_draft(profile, values, advanced),
        commit=False,
        permission=PERM_PUBLISH,
    )
    new_config.builder_draft_id = draft.id
    await session.flush()

    snapshot_value = await builder_policy.compile_policy(
        session,
        draft=draft,
        config=new_config,
        profile=profile,
        user_id=user_id,
        operation_id=operation_id,
    )
    coverage = await profiles.simulate_configuration(
        session,
        config_id=new_config.id,
        owner_user_id=user_id,
        commit=False,
        permission=PERM_PUBLISH,
    )
    run = await builder_policy.simulate(
        session, draft=draft, config=new_config, snap=snapshot_value
    )
    if run.state != "passed":
        coverage.result = "failed"
    coverage.detail = canonical(json.loads(coverage.detail) + json.loads(run.results))
    coverage.scenarios_total = len(json.loads(coverage.detail))
    coverage.scenarios_passed = sum(bool(case["ok"]) for case in json.loads(coverage.detail))
    if coverage.result != "passed":
        raise profiles.PublicationError(
            "narrowed configuration failed simulation checks", code="coverage_required"
        )

    tested_hash = await builder_policy.state_hash(session, draft)
    draft.config_id = new_config.id
    draft.tested_values_hash = tested_hash
    draft.state = "ready_for_approval"

    await profiles.publish_configuration(
        session,
        config_id=new_config.id,
        owner_user_id=user_id,
        expected_hash=tested_hash,
        commit=False,
    )
    draft.state = "published"
    return new_config


async def _apply_rollback(
    session: AsyncSession,
    *,
    profile: LawyerProfile,
    draft: AgentBuilderDraft,
    target_config_id: str | None,
) -> AgentConfiguration:
    """Open a new draft from an older previously-published version's values.

    Never republishes the old row directly and refuses reviving a revoked grant,
    expired policy, suspended configuration, or out-of-scope identity.
    """
    if not target_config_id:
        raise profiles.PublicationError("select a previous configuration version to roll back to")
    if json.loads(draft.candidate):
        raise profiles.PublicationError("confirm or discard the proposed change first")

    target = await session.get(AgentConfiguration, target_config_id)
    if target is None or target.profile_id != profile.id:
        raise profiles.PublicationError("select a previous configuration version for this agent")
    if target.status == profiles.SUSPENDED:
        raise profiles.PublicationError("cannot roll back to a suspended configuration")
    if target.status == profiles.PUBLISHED:
        raise profiles.PublicationError("selected version is already live")
    if target.status != profiles.REVOKED and target.published_by_user_id is None:
        raise profiles.PublicationError(
            "rollback requires a previously published configuration version"
        )

    # Verify the older version still fits the CURRENT verified profile identity & scope.
    profiles._require_verified_identity(profile, target)

    agent = await session.get(AgentIdentity, profile.agent_id)
    if agent is None or target.agent_id != profile.agent_id:
        raise profiles.PublicationError("configuration is not bound to the profile's agent")

    new_advanced: dict[str, Any] = {}
    if target.policy_revision:
        from app.services import delegation_runtime, task_service

        policy_row = (
            await session.execute(
                select(DelegationPolicyVersion).where(
                    DelegationPolicyVersion.config_id == target.id,
                    DelegationPolicyVersion.version == target.policy_revision,
                )
            )
        ).scalar_one_or_none()
        workflow_row = (
            await session.get(AgentWorkflowVersion, policy_row.workflow_version_id)
            if policy_row
            else None
        )
        if policy_row is None or workflow_row is None:
            raise profiles.PublicationError("previous version's delegation policy is missing")
        try:
            snap = await delegation_runtime.snapshot(session, target)
        except delegation_runtime.DelegationDenied as exc:
            raise profiles.PublicationError(
                f"cannot roll back to this version: {exc}"
            ) from exc
        now = await task_service.database_time(session)
        if now >= min(snap.policy.expires_at, snap.policy.review_at):
            raise profiles.PublicationError(
                "cannot roll back to a version with an expired or due-for-review policy"
            )
        for reviewer in (snap.policy.review.primary_user_id, snap.policy.review.backup_user_id):
            if reviewer and not await can_act_for_agent(
                session, reviewer, agent, PERM_REVIEW, lock=True
            ):
                raise profiles.PublicationError(
                    "cannot roll back to a version whose reviewer permission was revoked"
                )
        new_advanced["policy"] = json.loads(policy_row.definition)
        new_advanced["workflow"] = json.loads(workflow_row.definition)
    else:
        modes_check = profiles._parse_and_validate_action_modes(target.action_modes)
        if any(
            modes_check.get(rtype) == "automatic"
            for rtype in profiles._SUBSTANTIVE_REQUEST_TYPES
        ):
            raise profiles.PublicationError(
                "cannot roll back to a policy-free version with automatic substantive capabilities"
            )

    existing_values = json.loads(draft.values)
    modes = json.loads(target.action_modes or "{}")
    intake_list = json.loads(target.intake_questions or "[]")
    trigger_list = json.loads(target.escalation_triggers or "[]")
    kw_list = [
        t["value"]
        for t in trigger_list
        if isinstance(t, dict) and t.get("type") == "keyword" and isinstance(t.get("value"), str)
    ]
    values = {
        "purpose": existing_values.get("purpose") or f"Rolled back from version {target.version}",
        "services": target.approved_services,
        "intake": "\n".join(intake_list) if intake_list else "none",
        "availability": target.availability_message or "Unknown",
        "service_mode": modes.get("service_query", "human_required"),
        "review_mode": modes.get("review_request", "human_required"),
        "escalation": ", ".join(kw_list) if kw_list else "none",
    }
    if (target.fees or "[]") != "[]":
        values["fees"] = target.fees

    target_j = [j.strip() for j in target.allowed_jurisdictions.split(",") if j.strip()]
    target_p = [p.strip() for p in target.practice_areas.split(",") if p.strip()]
    profile_j = [j.strip() for j in profile.jurisdictions.split(",") if j.strip()]
    profile_p = [p.strip() for p in profile.practice_areas.split(",") if p.strip()]
    if target_j != profile_j or target_p != profile_p:
        new_advanced["scope_override"] = {
            "jurisdictions": target_j,
            "practice_areas": target_p,
        }
    if not target.policy_revision:
        default_modes = {
            "service_query": values["service_mode"],
            "capability_query": values["service_mode"],
            "review_request": values["review_mode"],
            "research_request": values["review_mode"],
            "proposal": "human_required",
            "clarification_request": "human_required",
        }
        if modes != default_modes:
            new_advanced["mode_overrides"] = modes

    draft.values = canonical(values)
    draft.advanced = canonical(new_advanced)
    draft.tested_values_hash = None
    draft.config_id = None
    draft.state = "draft"
    return target


async def apply(
    session: AsyncSession,
    *,
    profile_id: str,
    user_id: str,
    command: BuilderAction,
) -> dict[str, Any]:
    needs_publish = command.action in ("publish", "restrict", "pause", "resume")
    profile = await access(session, profile_id, user_id, publish=needs_publish)
    draft = await load(session, profile_id, user_id)
    from app.services.builder_work import active_job

    if await active_job(session, draft.id):
        raise profiles.PublicationError(
            "wait for or cancel the pending AI proposal or test reply first")
    # Fees are left out when unset so other commands hash as they always did.
    request_hash = digest({"actor": user_id, "command": command.model_dump(
        mode="json", exclude={"fees"} if command.fees is None else None)})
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
    if draft.state == "published" and command.action not in (
        "revise",
        "restrict",
        "pause",
        "rollback",
    ):
        raise profiles.PublicationError("open a revision to change the published agent")
    if draft.state == "paused" and command.action not in ("resume", "revise", "rollback"):
        raise profiles.PublicationError("resume, revise, or roll back the paused agent")
    if draft.revision > 1000:
        raise profiles.PublicationError("builder revision limit reached")
    conversation = json.loads(draft.conversation)
    values = json.loads(draft.values)
    if command.action == "say":
        if command.field is None:
            raise profiles.PublicationError("choose the part of the draft you want to change")
        if json.loads(draft.candidate):
            raise profiles.PublicationError("confirm or discard the proposed change first")
        if command.field == "fees":
            if command.fees is None:
                raise profiles.PublicationError("give the fees to confirm")
            value = firm_fees.canonical(command.fees)
            said = firm_fees.describe(command.fees) or "No fees"
        else:
            value = interpret(command.field, command.text)
            said = command.text
        conversation.append(
            {
                "role": "owner",
                "actor_id": user_id,
                "text": said,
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
        # A decision is recorded as an event in the history, not as words the
        # owner typed (manual test B6).
        part = FIELD_LABELS.get(candidate.get("field", ""), "workflow").lower()
        conversation.append(
            {
                "role": "event",
                "actor_id": user_id,
                "text": (
                    f"You confirmed the {part} change."
                    if command.action == "confirm"
                    else f"You discarded the {part} change."
                ),
                "requirement": candidate if command.action == "confirm" else None,
            }
        )
        from app.services import builder_policy

        await session.flush()
        open_items = await builder_policy.blocking(session, draft)
        conversation.append(
            {
                "role": "builder",
                "text": FIELDS[missing[0]]
                if missing
                else (
                    "Almost ready. Before you can simulate, settle the items under "
                    "“Before you can simulate”: keep, revise or withdraw each one."
                    if open_items
                    else "Draft complete. Simulate, then review the exact version before "
                    "publishing."
                ),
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
                "role": "event",
                "actor_id": user_id,
                "text": "You withdrew: " + row.meaning,
                "requirement_id": row.id,
            }
        )
    elif command.action == "keep_requirement":
        from app.services import builder_policy

        row = (
            await session.get(BuilderRequirement, command.requirement_id)
            if command.requirement_id
            else None
        )
        if row is None or row.draft_id != draft.id or json.loads(draft.candidate):
            raise profiles.PublicationError("select a confirmed requirement in this draft")
        kept = await builder_policy.keep_requirement(session, draft, row)
        draft.tested_values_hash, draft.config_id, draft.state = None, None, "draft"
        conversation.append(
            {
                "role": "event",
                "actor_id": user_id,
                "text": kept,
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
    elif command.action == "restrict":
        if command.restrictions is None:
            raise profiles.PublicationError("specify the narrowing restrictions to apply")
        restricted = await _apply_restrict(
            session,
            profile=profile,
            draft=draft,
            user_id=user_id,
            operation_id=command.operation_id,
            restrictions=command.restrictions,
        )
        conversation.append(
            {
                "role": "builder",
                "text": (
                    f"Live agent restricted to version {restricted.version}. "
                    "Previous version revoked immediately."
                ),
            }
        )
    elif command.action == "pause":
        paused = await profiles.pause_configuration(
            session, profile_id=profile.id, owner_user_id=user_id, commit=False
        )
        draft.state = "paused"
        conversation.append(
            {
                "role": "builder",
                "text": f"Live agent version {paused.version} paused. No live requests will run.",
            }
        )
    elif command.action == "resume":
        resumed = await profiles.resume_configuration(
            session, profile_id=profile.id, owner_user_id=user_id, commit=False
        )
        draft.state = "published"
        conversation.append(
            {
                "role": "builder",
                "text": f"Agent version {resumed.version} resumed after re-checking all gates.",
            }
        )
    elif command.action == "rollback":
        target = await _apply_rollback(
            session,
            profile=profile,
            draft=draft,
            target_config_id=command.target_config_id,
        )
        conversation.append(
            {
                "role": "builder",
                "text": (
                    f"Rollback draft opened from version {target.version}. "
                    "Simulate and publish to make it live."
                ),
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
                expected_hash=command.expected_hash,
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
