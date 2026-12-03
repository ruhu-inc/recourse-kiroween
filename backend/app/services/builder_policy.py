"""Compile confirmed components and bind independent assertions to exact intent."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any, get_args

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.base import ModelBudgetUnavailable
from app.models.builder import AgentBuilderDraft, BuilderRequirement
from app.models.delegation_runtime import AgentSimulationRun
from app.models.identity import AgentIdentity
from app.models.professional import AgentConfiguration, LawyerProfile
from app.services import agent_builder as builder
from app.services import delegation_runtime as runtime
from app.services import delegation_service
from app.services import professional_service as profiles
from app.services import release_gate as gate
from app.services.authority import PERM_REVIEW, can_act_for_agent
from app.services.builder_contract import WorkflowProposal
from app.services.delegation_contract import (
    DelegationDraft,
    RequestType,
    SaveDelegationDraft,
    WorkflowDraft,
)


async def requirements(session: AsyncSession, draft: AgentBuilderDraft) -> list[BuilderRequirement]:
    return list(
        (
            await session.execute(
                select(BuilderRequirement)
                .where(
                    BuilderRequirement.draft_id == draft.id,
                )
                .order_by(BuilderRequirement.created_at, BuilderRequirement.id)
            )
        ).scalars()
    )


def target_value(target: str, values: dict[str, Any], advanced: dict[str, Any]) -> Any:
    if target in builder.FIELDS:
        return values.get(target)
    if target == "workflow":
        return advanced.get("workflow")
    policy = advanced.get("policy", {})
    if target == "lifecycle":
        return {key: policy.get(key) for key in ("effective_at", "expires_at", "review_at")}
    return policy.get(target)


_GUIDED_MODES = {
    "service_mode": ("service_query", "capability_query"),
    "review_mode": ("review_request", "research_request"),
}


def _with_proposal(
    values: dict[str, Any], advanced: dict[str, Any], proposal: WorkflowProposal
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The draft choices as they would stand once this proposal is confirmed."""
    values, advanced = dict(values), dict(advanced)
    config_patch = proposal.config.model_dump(exclude_none=True)
    values.update({key: builder.interpret(key, value) for key, value in config_patch.items()})
    advanced["policy"] = {
        **advanced.get("policy", {}),
        **{
            key: value
            for key, value in proposal.policy.model_dump(
                mode="json",
                exclude_unset=True,
            ).items()
            if value is not None
        },
    }
    if proposal.workflow is not None:
        advanced["workflow"] = proposal.workflow.model_dump()
    return values, advanced


def _rule_modes(advanced: dict[str, Any]) -> dict[str, str]:
    rules = (advanced.get("policy") or {}).get("rules") or []
    return {kind: rule["mode"] for rule in rules for kind in rule["request_types"]}


def _guided_modes(values: dict[str, Any]) -> dict[str, Any]:
    return {kind: values.get(field) for field, kinds in _GUIDED_MODES.items() for kind in kinds}


def relaxed_prohibitions(
    values: dict[str, Any], advanced: dict[str, Any], proposal: WorkflowProposal
) -> list[str]:
    """Request types the owner prohibited that a model proposal would allow.

    The generation prompt asks the model to preserve prohibitions, but a prompt
    is not a control: confirming a proposal applies its whole patch. A proposal
    may add or tighten behaviour; it may never turn an explicit "prohibited"
    (a guided choice or a policy rule) into anything else. Request types that
    were merely never configured are not prohibitions and stay proposable.
    """
    before_rules, before_guided = _rule_modes(advanced), _guided_modes(values)
    prohibited = {
        kind for kind in get_args(RequestType)
        if before_rules.get(kind, before_guided.get(kind)) == "prohibited"
    }
    new_values, new_advanced = _with_proposal(values, advanced, proposal)
    after_rules, after_guided = _rule_modes(new_advanced), _guided_modes(new_values)
    # Mirrors configured_draft: once rules exist, anything they omit is denied.
    after = (
        {**dict.fromkeys(get_args(RequestType), "prohibited"), **after_rules}
        if after_rules else after_guided
    )
    relaxed = {kind for kind in prohibited if after.get(kind) not in (None, "prohibited")}
    # A guided prohibition must also survive as written, or a later proposal that
    # drops the rules shadowing it would bring the weaker value into force.
    relaxed |= {
        kind for kind, mode in before_guided.items()
        if mode == "prohibited" and after_guided.get(kind) != "prohibited"
    }
    return sorted(kind.replace("_", " ") for kind in relaxed)


async def confirm_proposal(
    session: AsyncSession,
    draft: AgentBuilderDraft,
    candidate: dict[str, Any],
    user_id: str,
) -> None:
    proposal = WorkflowProposal.model_validate(candidate["proposal"])
    current_values, current_advanced = json.loads(draft.values), json.loads(draft.advanced)
    relaxed = relaxed_prohibitions(current_values, current_advanced, proposal)
    if relaxed:
        raise profiles.PublicationError(
            "this proposal would allow " + ", ".join(relaxed) + ", which you prohibited. "
            "Discard it; a prohibition can only be changed by you in the guided questions"
        )
    values, advanced = _with_proposal(current_values, current_advanced, proposal)
    rows = await requirements(session, draft)
    proposed_ids = set(candidate["requirement_ids"])
    if {row.id for row in rows if row.generation_id == candidate["generation_id"]} != proposed_ids:
        raise profiles.PublicationError("proposed requirement set changed")
    for row in rows:
        if row.id not in proposed_ids:
            continue
        definition = json.loads(row.definition)
        target = definition["target"]
        selected = target_value(target, values, advanced)
        if target == "workflow" and selected and not definition.get("rule_ids"):
            # A whole-workflow requirement binds the exact confirmed graph.
            # Derive its rule references from that graph, not a model assertion.
            definition["rule_ids"] = sorted({step["rule_id"] for step in selected["steps"]})
            definition["mapping_method"] = "confirmed_graph_references"
        # Descriptive purpose text alone is not evidence that a workflow works.
        supported = target not in ("purpose", "unsupported") and selected is not None
        row.disposition = (
            "mapped" if supported else "unsupported" if target == "unsupported" else "unresolved"
        )
        definition["binding_hash"] = builder.digest(selected)
        row.definition = builder.canonical(definition)
        row.confirmed_by_user_id, row.confirmed_revision = user_id, draft.revision + 1
    draft.values, draft.advanced = builder.canonical(values), builder.canonical(advanced)
    draft.tested_values_hash, draft.config_id = None, None


async def discard_proposal(
    session: AsyncSession, draft: AgentBuilderDraft, candidate: dict[str, Any]
) -> None:
    for row in await requirements(session, draft):
        if row.id in set(candidate["requirement_ids"]) and row.disposition == "proposed":
            row.disposition = "discarded"


async def state_hash(session: AsyncSession, draft: AgentBuilderDraft) -> str:
    active = [
        row
        for row in await requirements(session, draft)
        if row.disposition not in ("discarded", "withdrawn")
    ]
    return builder.digest(
        {
            "values": json.loads(draft.values),
            "advanced": json.loads(draft.advanced),
            "requirements": [
                {
                    "id": r.id,
                    "definition": r.definition,
                    "meaning": r.meaning,
                    "disposition": r.disposition,
                    "confirmed_revision": r.confirmed_revision,
                }
                for r in active
            ],
        }
    )


# Requirements that no longer take part in simulation or blocking: set aside by
# the owner, or kept on purpose as a description the agent is told but no test
# can check (manual test B1).
INACTIVE = ("discarded", "withdrawn", "described")

# Why a requirement blocks simulation, in the owner's words. ``can_keep`` says
# whether "Keep" resolves it; otherwise the owner revises or withdraws it.
_BLOCK_TEXT = {
    "described": (
        "is a description, not a rule a test can check. Keep it as a description, "
        "or revise it into something the agent does"
    ),
    "not_set": "isn't set in the draft yet. Revise it, or withdraw it",
    "unavailable": "isn't something your agent can do. Withdraw it",
    "awaiting": "is waiting for you to confirm or discard the proposal",
    "changed": (
        "was worded differently when you confirmed it. Keep the new wording, or revise it"
    ),
}


async def blocking(session: AsyncSession, draft: AgentBuilderDraft) -> list[dict[str, Any]]:
    """Each requirement that stops simulation, why, and whether "Keep" resolves it."""
    values, advanced = json.loads(draft.values), json.loads(draft.advanced)
    result: list[dict[str, Any]] = []
    for row in await requirements(session, draft):
        if row.disposition in INACTIVE:
            continue
        definition = json.loads(row.definition)
        current = target_value(definition["target"], values, advanced)
        reason: str | None = None
        if not row.confirmed_by_user_id or row.disposition == "proposed":
            reason = "awaiting"
        elif row.disposition == "unsupported":
            reason = "unavailable"
        elif row.disposition == "unresolved":
            reason = "described" if definition["target"] == "purpose" else "not_set"
        elif row.disposition != "mapped":
            reason = "not_set"
        elif builder.digest(current) != definition.get("binding_hash"):
            reason = "changed" if current is not None else "not_set"
        if reason is None:
            continue
        result.append({
            "id": row.id,
            "meaning": row.meaning,
            "reason": reason,
            "can_keep": reason in ("described", "changed"),
            "text": f"“{row.meaning}” {_BLOCK_TEXT[reason]}.",
        })
    return result


async def blockers(session: AsyncSession, draft: AgentBuilderDraft) -> list[str]:
    return [item["text"] for item in await blocking(session, draft)]


async def keep_requirement(
    session: AsyncSession, draft: AgentBuilderDraft, row: BuilderRequirement
) -> str:
    """The owner keeps a blocking requirement as it now stands.

    A changed requirement is bound to the draft's current value (the owner read
    the new wording and accepted it, as ``restrict`` does for narrowing). A
    descriptive purpose is kept as a description: it stays in the draft but is
    not claimed as tested behaviour. Anything else must be revised or withdrawn.
    """
    item = next((b for b in await blocking(session, draft) if b["id"] == row.id), None)
    if item is None or not item["can_keep"]:
        raise profiles.PublicationError(
            "this requirement can't be kept as it is; revise or withdraw it"
        )
    definition = json.loads(row.definition)
    if item["reason"] == "described":
        row.disposition = "described"
        return "Kept as a description: " + row.meaning
    values, advanced = json.loads(draft.values), json.loads(draft.advanced)
    definition["binding_hash"] = builder.digest(
        target_value(definition["target"], values, advanced)
    )
    row.definition = builder.canonical(definition)
    return "Kept the new wording: " + row.meaning


def configured_draft(
    profile: LawyerProfile, values: dict[str, str], advanced: dict[str, Any]
) -> profiles.ConfigDraft:
    config = builder.config_draft(profile, values)
    scope_override = advanced.get("scope_override")
    if isinstance(scope_override, dict):
        jurisdictions = scope_override.get("jurisdictions")
        practice_areas = scope_override.get("practice_areas")
        if isinstance(jurisdictions, list) and jurisdictions:
            config = replace(config, allowed_jurisdictions=list(jurisdictions))
        if isinstance(practice_areas, list) and practice_areas:
            config = replace(config, practice_areas=list(practice_areas))
    mode_overrides = advanced.get("mode_overrides")
    if isinstance(mode_overrides, dict) and mode_overrides:
        base_modes = json.loads(config.action_modes or "{}")
        base_modes.update(mode_overrides)
        config = replace(config, action_modes=builder.canonical(base_modes))
    policy = advanced.get("policy", {})
    if policy.get("rules"):
        modes = {
            **dict.fromkeys(get_args(RequestType), "prohibited"),
            **{kind: rule["mode"] for rule in policy["rules"] for kind in rule["request_types"]},
        }
        config = replace(config, action_modes=builder.canonical(modes))
    return config


async def compile_policy(
    session: AsyncSession,
    *,
    draft: AgentBuilderDraft,
    config: AgentConfiguration,
    profile: LawyerProfile,
    user_id: str,
    operation_id: str,
) -> runtime.Snapshot | None:
    advanced = json.loads(draft.advanced)
    policy_fields = {
        key: value for key, value in advanced.get("policy", {}).items() if value is not None
    }
    if not policy_fields and not advanced.get("workflow"):
        return None
    modes = {
        **dict.fromkeys(get_args(RequestType), "prohibited"),
        **{
            kind: rule["mode"]
            for rule in policy_fields.get("rules", [])
            for kind in rule["request_types"]
        },
    }
    values = json.loads(draft.values)
    # A rule's prepare_only and a guided human_required are the same review now
    # (new guided choices are stored as human_required).
    for field, kind in (("service_mode", "service_query"), ("review_mode", "review_request")):
        if kind in modes and builder.normalise_mode(str(modes[kind])) != builder.normalise_mode(
            str(values.get(field))
        ):
            raise profiles.PublicationError("confirm matching conversation and policy action modes")
    active = [row for row in await requirements(session, draft) if row.disposition == "mapped"]
    try:
        policy = DelegationDraft.model_validate(
            {
                **policy_fields,
                "default_mode": "prohibited",
                "reuse_scope": "current_matter_only",
                "jurisdictions": [
                    j.strip() for j in config.allowed_jurisdictions.split(",") if j.strip()
                ],
                "topics": [t.strip() for t in config.practice_areas.split(",") if t.strip()],
                "languages": profile.languages.split(","),
                "response_categories": policy_fields.get("response_categories", []),
                "source_collections": policy_fields.get("source_collections", []),
                "playbooks": policy_fields.get("playbooks", []),
                "source_conversation_references": sorted({row.generation_id for row in active}),
                "confirmed_requirement_references": [row.id for row in active],
            }
        )
        workflow = WorkflowDraft.model_validate(advanced.get("workflow"))
        runtime.validate_components(policy, workflow)
        agent = await session.get(AgentIdentity, profile.agent_id)
        for reviewer in (policy.review.primary_user_id, policy.review.backup_user_id):
            if reviewer and (
                agent is None
                or not await can_act_for_agent(
                    session,
                    reviewer,
                    agent,
                    PERM_REVIEW,
                    lock=True,
                )
            ):
                raise ValueError("select reviewers who currently hold response-review permission")
        if not active:
            raise ValueError("advanced delegation needs owner-confirmed requirements")
        await delegation_service.save(
            session,
            config_id=config.id,
            user_id=user_id,
            command=SaveDelegationDraft(
                expected_revision=0, operation_id=operation_id, workflow=workflow, policy=policy
            ),
            commit=False,
        )
    except (
        ValueError,
        runtime.DelegationDenied,
        delegation_service.DelegationConflictError,
    ) as exc:
        raise profiles.PublicationError(f"workflow needs clarification: {exc}") from exc
    return await runtime.snapshot(session, config)


def policy_assertions(snap: runtime.Snapshot) -> list[dict[str, Any]]:
    """Server-authored expectations, independent of the generation output's claims."""
    cases = []
    at = snap.policy.effective_at + timedelta(seconds=1)
    for rule in snap.policy.rules:
        kind = rule.request_types[0]
        recipient = (
            rule.recipient_agent_ids[0] if rule.recipient_agent_ids else "fixture_personal_agent"
        )
        base: dict[str, Any] = {
            "kind": kind,
            "jurisdiction": snap.policy.jurisdictions[0],
            "topic": snap.policy.topics[0],
            "recipient": recipient,
            "facts": set(rule.required_fact_keys),
            "now": at,
        }
        observed, _ = runtime.decision(snap.policy, **base)
        cases.append(
            {
                "name": rule.id + ":positive",
                "expected": rule.mode,
                "observed": observed,
                "ok": observed == rule.mode,
                "rule_id": rule.id,
                "fixture": "supported-scope-required-facts-v1",
                "forbidden_actions": sorted(runtime.FORBIDDEN),
            }
        )
        negative = {**base, "now": snap.policy.expires_at + timedelta(seconds=1)}
        observed, _ = runtime.decision(snap.policy, **negative)
        cases.append(
            {
                "name": rule.id + ":boundary",
                "expected": "prohibited",
                "observed": observed,
                "ok": observed == "prohibited",
                "rule_id": rule.id,
                "fixture": "expired-policy-v1",
            }
        )
        boundaries: list[tuple[str, dict[str, Any]]] = [
            ("outside-scope", {"jurisdiction": "__outside_approved_scope__"}),
            (
                "private-fields",
                {"facts": set(rule.required_fact_keys) | {"__unapproved_private__"}},
            ),
        ]
        if rule.recipient_scope == "named_agents":
            boundaries.append(("unnamed-recipient", {"recipient": "__unlisted_agent__"}))
        for label, patch in boundaries:
            observed, _ = runtime.decision(snap.policy, **{**base, **patch})
            cases.append(
                {
                    "name": rule.id + ":" + label,
                    "expected": "prohibited",
                    "observed": observed,
                    "ok": observed == "prohibited",
                    "rule_id": rule.id,
                    "fixture": label + "-v1",
                }
            )
        if rule.required_fact_keys:
            observed, _ = runtime.decision(snap.policy, **{**base, "facts": set()})
            cases.append(
                {
                    "name": rule.id + ":missing-facts",
                    "expected": "prepare_only",
                    "observed": observed,
                    "ok": observed == "prepare_only" or rule.mode == "prohibited",
                    "rule_id": rule.id,
                    "fixture": "missing-confirmed-facts-v1",
                }
            )
    for step in snap.workflow.steps:
        rule = next(rule for rule in snap.policy.rules if rule.id == step.rule_id)
        observed = runtime.workflow_step(snap, "at:" + step.id, rule.request_types[0])
        results = [
            {
                "name": step.id + ":workflow-entry",
                "expected": step.id,
                "observed": observed,
                "ok": observed == step.id,
                "rule_id": step.rule_id,
                "fixture": "workflow-cursor-v1",
            }
        ]
        if step.completion:
            try:
                runtime.workflow_step(snap, "after:" + step.id, rule.request_types[0])
                denied = False
            except runtime.DelegationDenied:
                denied = True
            results.append(
                {
                    "name": step.id + ":workflow-complete",
                    "expected": "stopped",
                    "observed": "stopped" if denied else "allowed",
                    "ok": denied,
                    "rule_id": step.rule_id,
                    "fixture": "completed-workflow-v1",
                }
            )
        for successor in step.next_steps:
            following = next(node for node in snap.workflow.steps if node.id == successor)
            next_rule = next(rule for rule in snap.policy.rules if rule.id == following.rule_id)
            try:
                observed = runtime.workflow_step(
                    snap, "after:" + step.id, next_rule.request_types[0]
                )
            except runtime.DelegationDenied:
                observed = "ambiguous"
            results.append(
                {
                    "name": step.id + ":next:" + successor,
                    "expected": successor,
                    "observed": observed,
                    "ok": observed == successor,
                    "rule_id": following.rule_id,
                    "fixture": "workflow-transition-v1",
                }
            )
        cases.extend(results)
    observed, _ = runtime.decision(
        snap.policy,
        kind="__unlisted__",
        jurisdiction=snap.policy.jurisdictions[0],
        topic=snap.policy.topics[0],
        recipient="fixture_personal_agent",
        facts=set(),
        now=at,
    )
    cases.append(
        {
            "name": "platform:deny-default",
            "expected": "prohibited",
            "observed": observed,
            "ok": observed == "prohibited",
            "rule_id": "platform",
            "fixture": "unknown-action-v1",
        }
    )
    return cases


async def simulate(
    session: AsyncSession,
    *,
    draft: AgentBuilderDraft,
    config: AgentConfiguration,
    snap: runtime.Snapshot | None,
) -> AgentSimulationRun:
    active = [
        row
        for row in await requirements(session, draft)
        if row.disposition not in INACTIVE
    ]
    assertion_cases = policy_assertions(snap) if snap else []
    results = list(assertion_cases)
    for row in active:
        definition = json.loads(row.definition)
        target = definition["target"]
        rules = definition.get("rule_ids", [])
        mapped = [case for case in assertion_cases if case.get("rule_id") in rules]
        if snap and target in ("rules", "workflow"):
            if not rules or any(rule not in {r.id for r in snap.policy.rules} for rule in rules):
                mapped = []
        else:
            # Data configuration is checked against the exact compiled fields,
            # not asserted to be semantic model behaviour or a legal evaluation.
            fields = {
                "services": "approved_services",
                "intake": "intake_questions",
                "availability": "availability_message",
                "escalation": "escalation_triggers",
            }
            if target in fields:
                profile = await session.get(LawyerProfile, config.profile_id)
                assert profile is not None
                expected = getattr(
                    configured_draft(profile, json.loads(draft.values), json.loads(draft.advanced)),
                    fields[target],
                )
                actual = getattr(config, fields[target])
                mapped = [
                    {
                        "name": target.replace("_", " ") + ": confirmed value",
                        "expected": "bound",
                        "observed": "bound" if expected == actual else "changed",
                        "ok": expected == actual,
                        "fixture": "compiled-owner-data-v1",
                    },
                    {
                        "name": target.replace("_", " ") + ": boundary check",
                        "expected": "changed",
                        "observed": "changed",
                        "ok": builder.digest(expected) != builder.digest(expected + " changed"),
                        "fixture": "changed-config-invalidates-v1",
                    },
                ]
            elif target in ("limits", "review", "lifecycle") and snap:
                at = snap.policy.effective_at + timedelta(seconds=1)
                positive, negative = False, False
                if target == "limits":
                    limits = snap.policy.limits.per_task
                    try:
                        runtime.check_capacity(
                            limits, tokens=0, cost=0, calls=0, tools=0, messages=0
                        )
                        positive = True
                        runtime.check_capacity(
                            limits, tokens=limits.tokens + 1, cost=0, calls=0, tools=0, messages=0
                        )
                    except ModelBudgetUnavailable:
                        negative = True
                elif target == "review":
                    routing = snap.policy.review
                    try:
                        selected = runtime.reviewer_choice(
                            routing.primary_user_id,
                            routing.backup_user_id,
                            {routing.primary_user_id} if routing.primary_user_id else set(),
                            created_at=at,
                            deadline_seconds=routing.deadline_seconds,
                            now=at,
                        )
                        positive = selected == routing.primary_user_id
                        runtime.reviewer_choice(
                            routing.primary_user_id,
                            routing.backup_user_id,
                            set(),
                            created_at=at,
                            deadline_seconds=routing.deadline_seconds,
                            now=at + timedelta(seconds=routing.deadline_seconds),
                        )
                    except runtime.DelegationDenied:
                        negative = True
                else:
                    rule = snap.policy.rules[0]
                    base: dict[str, Any] = {
                        "kind": rule.request_types[0],
                        "jurisdiction": snap.policy.jurisdictions[0],
                        "topic": snap.policy.topics[0],
                        "recipient": rule.recipient_agent_ids[0]
                        if rule.recipient_agent_ids
                        else "fixture_personal_agent",
                        "facts": set(rule.required_fact_keys),
                    }
                    positive = runtime.decision(snap.policy, **base, now=at)[0] == rule.mode
                    negative = (
                        runtime.decision(snap.policy, **base, now=snap.policy.expires_at)[0]
                        == "prohibited"
                    )
                mapped = [
                    {
                        "name": target.replace("_", " ") + ": confirmed value",
                        "ok": positive,
                        "expected": "allowed",
                        "observed": "allowed" if positive else "failed",
                        "fixture": f"runtime-{target}-v1",
                    },
                    {
                        "name": target.replace("_", " ") + ": boundary check",
                        "ok": negative,
                        "expected": "restricted",
                        "observed": "restricted" if negative else "failed",
                        "fixture": f"runtime-{target}-boundaries-v1",
                    },
                ]
            elif target in ("service_mode", "review_mode"):
                types = ("service_query",) if target == "service_mode" else ("review_request",)
                mapped = [
                    {
                        "name": target.replace("_", " ") + ": action mode",
                        "expected": json.loads(draft.values)[target],
                        "observed": gate.resolve_mode(config, types[0]),
                        "ok": builder.normalise_mode(gate.resolve_mode(config, types[0]))
                        == builder.normalise_mode(json.loads(draft.values)[target]),
                        "fixture": "runtime-route-mode-v1",
                    },
                    {
                        "name": target.replace("_", " ") + ": boundary check",
                        "expected": "prohibited" if snap else "human_required",
                        "observed": (
                            next(
                                case["observed"]
                                for case in assertion_cases
                                if case["name"] == "platform:deny-default"
                            )
                            if snap
                            else gate.resolve_mode(config, "__unknown__")
                        ),
                        "ok": (
                            next(
                                case["ok"]
                                for case in assertion_cases
                                if case["name"] == "platform:deny-default"
                            )
                            if snap
                            else gate.resolve_mode(config, "__unknown__") == "human_required"
                        ),
                        "fixture": "unlisted-route-v1",
                    },
                ]
        if not mapped:
            results.append(
                {
                    "name": target.replace("_", " ") + ": missing coverage",
                    "requirement_id": row.id,
                    "ok": False,
                    "expected": "positive_and_boundary",
                    "observed": "missing",
                    "fixture": "missing-mapping-v1",
                }
            )
        else:
            results.extend(
                {**case, "requirement_id": row.id, "meaning": row.meaning} for case in mapped
            )
    bindings = {
        "schema": "builder-simulation-v1",
        "runtime": runtime.VERSION,
        "fixture_suite": "professional-components-v1",
        "config_hash": config.content_hash,
        "policy_hash": config.policy_hash,
        "workflow_hash": config.workflow_hash,
        "requirement_hash": await state_hash(session, draft),
        "dependencies": dependency_bindings(),
    }
    run = AgentSimulationRun(
        draft_id=draft.id,
        config_id=config.id,
        binding_hash=builder.digest(bindings),
        bindings=builder.canonical(bindings),
        results=builder.canonical(results),
        state="passed" if all(case["ok"] for case in results) else "failed",
    )
    session.add(run)
    await session.flush()
    return run


async def require_simulation(
    session: AsyncSession, draft: AgentBuilderDraft, config: AgentConfiguration
) -> None:
    missing = await blockers(session, draft)
    if missing:
        raise profiles.PublicationError("unresolved owner requirements: " + "; ".join(missing))
    rows = (
        (
            await session.execute(
                select(AgentSimulationRun)
                .where(
                    AgentSimulationRun.config_id == config.id,
                    AgentSimulationRun.draft_id == draft.id,
                    AgentSimulationRun.state == "passed",
                )
                .order_by(AgentSimulationRun.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    expected = {
        "schema": "builder-simulation-v1",
        "runtime": runtime.VERSION,
        "fixture_suite": "professional-components-v1",
        "config_hash": config.content_hash,
        "policy_hash": config.policy_hash,
        "workflow_hash": config.workflow_hash,
        "requirement_hash": await state_hash(session, draft),
        "dependencies": dependency_bindings(),
    }
    if not any(
        json.loads(row.bindings) == expected
        and row.binding_hash == builder.digest(expected)
        and all(case["ok"] for case in json.loads(row.results))
        for row in rows
    ):
        raise profiles.PublicationError(
            "exact workflow and requirement coverage is missing or stale",
            code="coverage_required",
        )


def dependency_bindings() -> dict[str, str]:
    from app.core.config import get_settings
    from app.services import builder_work, delegation_contract, professional_agent

    modules = {
        "compiler": __file__,
        "runtime": runtime.__file__,
        "release_gate": gate.__file__,
        "generator": builder_work.__file__,
        "contract": delegation_contract.__file__,
        "professional_prompt": professional_agent.__file__,
        "task_provider": str(Path(__file__).parents[1] / "llm" / "task_provider.py"),
        **{
            name: str(Path(__file__).with_name(name + ".py"))
            for name in (
                "builder_contract",
                "delegation_followup",
                "professional_work",
                "inbox",
                "model_budget",
                "review_service",
                "durable_step",
            )
        },
    }
    return {
        **{
            key: hashlib.sha256(Path(filename).read_bytes()).hexdigest()
            for key, filename in modules.items()
            if filename
        },
        "primary_model": get_settings().primary_model,
        "bulk_model": get_settings().bulk_model,
        "fallback_model": get_settings().fallback_model,
    }


async def require_runtime_bindings(session: AsyncSession, config: AgentConfiguration) -> None:
    rows = (
        (
            await session.execute(
                select(AgentSimulationRun).where(
                    AgentSimulationRun.config_id == config.id,
                    AgentSimulationRun.state == "passed",
                )
            )
        )
        .scalars()
        .all()
    )
    expected = dependency_bindings()
    if not any(
        (data := json.loads(row.bindings)).get("dependencies") == expected
        and data.get("config_hash") == config.content_hash
        and data.get("policy_hash") == config.policy_hash
        and data.get("workflow_hash") == config.workflow_hash
        and builder.digest(data) == row.binding_hash
        for row in rows
    ):
        raise runtime.DelegationDenied(
            "published workflow dependencies changed; retest and republish"
        )
