"""Server-side delegation: original ceilings intersect current restrictions.

The model cannot publish or change these records. Client permission, platform
release gates, exact reviews and ledger budgets remain independent checks.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.llm.base import CompletionPlan, ModelBudgetUnavailable
from app.models.delegation_runtime import DelegationExecution, DelegationGuard
from app.models.durable import DurableTask, ModelCall, ProcessingJob
from app.models.identity import AgentIdentity
from app.models.network import AgentMessage, HumanReview, NetworkThread
from app.models.professional import (
    AgentConfiguration,
    AgentWorkflowVersion,
    DelegationPolicyVersion,
    LawyerProfile,
)
from app.services import professional_service as profiles
from app.services import release_gate as gate
from app.services import task_service as tasks
from app.services.authority import PERM_REVIEW, can_act_for_agent
from app.services.content_boundary import BoundaryResult
from app.services.delegation_contract import ActionRule, DelegationDraft, WorkflowDraft
from app.services.delegation_service import _hash

VERSION = "delegation-runtime-v1"
TOOLS = frozenset(
    {"read_catalogue", "prepare_intake", "prepare_consultation", "request_review", "send_reply"}
)
ACTIONS = frozenset(
    {
        "send_service_information",
        "ask_intake",
        "prepare_consultation",
        "send_individual_strategy",
        "accept_consultation_request",
    }
)
FORBIDDEN = frozenset(
    {"accept_representation", "sign_document", "file_document", "pay", "settle", "clear_conflict"}
)
MODE_RANK = {"automatic": 0, "human_required": 1, "prepare_only": 2, "prohibited": 3}


class DelegationDenied(tasks.TaskPermissionError):
    """A current or original delegation condition does not permit this step."""


@dataclass(frozen=True)
class Snapshot:
    config: AgentConfiguration
    record: DelegationPolicyVersion
    policy: DelegationDraft
    workflow: WorkflowDraft


async def snapshot(session: AsyncSession, config: AgentConfiguration) -> Snapshot:
    record = (
        await session.execute(
            select(DelegationPolicyVersion).where(
                DelegationPolicyVersion.config_id == config.id,
                DelegationPolicyVersion.version == config.policy_revision,
            )
        )
    ).scalar_one_or_none()
    workflow = (
        await session.get(AgentWorkflowVersion, record.workflow_version_id) if record else None
    )
    profile = await session.get(LawyerProfile, config.profile_id)
    agent = await session.get(AgentIdentity, config.agent_id)
    if record is None or workflow is None or profile is None or agent is None:
        raise DelegationDenied("delegation snapshot is incomplete")
    owner = (
        f"organisation:{agent.owner_org_id}"
        if agent.owner_org_id
        else f"user:{agent.owner_user_id}"
    )
    bindings = {
        "config_id": config.id,
        "configuration_version": config.version,
        "configuration_base_hash": record.configuration_base_hash,
        "agent_id": record.agent_id,
        "owner_principal": record.owner_principal_key,
        "version": record.version,
        "created_by_user_id": record.created_by_user_id,
    }
    data, flow = json.loads(record.definition), json.loads(workflow.definition)
    if (
        record.agent_id != config.agent_id
        or record.owner_principal_key != owner
        or profile.agent_id != agent.id
        or profile.organisation_id != agent.owner_org_id
        or workflow.config_id != config.id
        or workflow.version != record.version
        or record.configuration_base_hash != profiles.compute_base_content_hash(config)
        or workflow.configuration_base_hash != record.configuration_base_hash
        or workflow.created_by_user_id != record.created_by_user_id
        or _hash({**bindings, "workflow": flow}) != workflow.content_hash
        or _hash({**bindings, "workflow_hash": workflow.content_hash, "policy": data})
        != record.content_hash
        or record.content_hash != config.policy_hash
        or workflow.content_hash != config.workflow_hash
    ):
        raise DelegationDenied("delegation snapshot integrity changed")
    policy, definition = DelegationDraft.model_validate(data), WorkflowDraft.model_validate(flow)
    validate_components(policy, definition)
    if config.status in (profiles.PUBLISHED, profiles.REVOKED):
        from app.services.builder_policy import require_runtime_bindings

        await require_runtime_bindings(session, config)
    return Snapshot(config, record, policy, definition)


def validate_components(policy: DelegationDraft, workflow: WorkflowDraft) -> None:
    if policy.response_categories or policy.playbooks or policy.source_collections:
        raise DelegationDenied(
            "source/category references require independently activated platform coverage"
        )
    if policy.retention_policy_reference != "platform_current_matter_v1":
        raise DelegationDenied("select the current-matter platform retention policy")
    if policy.review.primary_user_id is None:
        raise DelegationDenied("select an authorised primary reviewer")
    if policy.limits.followup_delays_seconds and policy.followup_template != "request_open_v1":
        raise DelegationDenied(
            "select the fixed enquiry follow-up template before enabling reminders"
        )
    rules = {r.id: r for r in policy.rules}
    executable = {rule.id for rule in policy.rules if rule.mode != "prohibited"}
    mapped = {step.rule_id for step in workflow.steps}
    if not executable <= mapped <= rules.keys():
        raise DelegationDenied("workflow and executable policy rule mapping is incomplete")
    for rule in policy.rules:
        if rule.action not in ACTIONS | FORBIDDEN or not set(rule.allowed_tools) <= TOOLS:
            raise DelegationDenied("workflow requests an unsupported action or tool")
        if rule.action in FORBIDDEN and rule.mode != "prohibited":
            raise DelegationDenied(
                "signing, filing, representation and financial actions are prohibited"
            )
        if (
            rule.action in {"send_individual_strategy", "accept_consultation_request"}
            and rule.mode == "automatic"
        ):
            raise DelegationDenied("this action needs professional review under platform policy")
        blocked_checks = {"selected_document_reading", "source_access", "source_freshness"}
        if not get_settings().research_claim_support_enabled:
            blocked_checks.add("claim_support")
        if set(rule.data_classes) & {"private_document", "legal_source"} or (
            set(rule.required_checks) & blocked_checks
        ):
            raise DelegationDenied("document/source processing needs activated evidence adapters")
        if (
            any(
                kind in {"research_request", "review_request", "proposal"}
                for kind in rule.request_types
            )
            and rule.mode == "automatic"
        ):
            raise DelegationDenied(
                "automatic substantive responses need activated platform categories"
            )
        if "screening_authorised" in rule.required_checks:
            raise DelegationDenied("conflict screening needs an activated evidence adapter")
        if rule.mode in ("automatic", "human_required") and "send_reply" not in rule.allowed_tools:
            raise DelegationDenied("transmission needs explicit send-reply permission")
        required_tool = {
            "ask_intake": "prepare_intake",
            "prepare_consultation": "prepare_consultation",
        }.get(rule.action)
        if rule.mode != "prohibited" and required_tool and required_tool not in rule.allowed_tools:
            raise DelegationDenied("action needs its corresponding preparation tool")
        if (
            rule.mode != "prohibited"
            and "read_catalogue" in rule.allowed_tools
            and "approved_catalogue" not in rule.data_classes
        ):
            raise DelegationDenied("catalogue context needs approved-catalogue data permission")
        if rule.mode == "human_required" and "request_review" not in rule.allowed_tools:
            raise DelegationDenied("human-review actions need request-review permission")
        routes = {
            "send_service_information": {"capability_query", "service_query"},
            "ask_intake": {"clarification_request"},
            "prepare_consultation": {"clarification_request", "proposal"},
            "send_individual_strategy": {"research_request", "review_request"},
            "accept_consultation_request": {"proposal"},
        }
        if rule.mode != "prohibited" and not set(rule.request_types) <= routes.get(
            rule.action, set()
        ):
            raise DelegationDenied("action and request-type semantics do not match")
        if rule.mode != "prohibited" and "read_catalogue" not in rule.allowed_tools:
            raise DelegationDenied(
                "the configured model context requires catalogue-read permission"
            )
        if any(channel != "agent_thread" for channel in rule.channels):
            raise DelegationDenied("this workflow currently supports consented agent threads")
    # Explicitly bounded graph loops are executable only via a fresh, authorised
    # inbound request. No graph edge itself schedules an unbounded model call.


def select_rule(policy: DelegationDraft, kind: str) -> ActionRule | None:
    return next((rule for rule in policy.rules if kind in rule.request_types), None)


def decision(
    policy: DelegationDraft,
    *,
    kind: str,
    jurisdiction: str | None,
    topic: str | None,
    recipient: str,
    facts: set[str],
    now: datetime,
    boundary: BoundaryResult | None = None,
    platform_allowed_topics: set[str] | None = None,
) -> tuple[str, tuple[str, ...]]:
    if not policy.effective_at <= now < min(policy.expires_at, policy.review_at):
        return "prohibited", ("policy_inactive_or_due_for_review",)
    rule = select_rule(policy, kind)
    if rule is None:
        return "prohibited", ("deny_default",)
    if rule.mode == "prohibited":
        return "prohibited", ("explicit_prohibition",)
    # Requirement 5.11: an overbroad owner policy cannot authorise automatic release.
    if (
        platform_allowed_topics is not None
        and rule.mode == "automatic"
        and not set(policy.topics) <= platform_allowed_topics
    ):
        return "human_required", ("owner_policy_broader_than_category",)
    clean_topic = (topic or "").strip() or None
    # Requirement 16.4: prohibit jurisdiction outside policy or a NON-EMPTY
    # category outside policy topics. Absence of category is NOT delegation_scope;
    # it is decided by Requirements 16.13 and 16.14 using the boundary validator.
    if jurisdiction not in policy.jurisdictions:
        return "prohibited", ("delegation_scope",)
    if clean_topic is not None and clean_topic not in policy.topics:
        return "prohibited", ("delegation_scope",)
    if rule.recipient_scope == "named_agents" and recipient not in rule.recipient_agent_ids:
        return "prohibited", ("recipient_not_named",)
    if facts - {"jurisdiction"} and "client_fact" not in rule.data_classes:
        return "prohibited", ("private_fields_outside_delegation",)
    if not set(rule.required_fact_keys) <= facts:
        return "prepare_only", ("required_facts_missing",)
    if not facts <= set(rule.permitted_fact_keys) or facts & set(rule.excluded_fact_keys):
        return "prohibited", ("private_fields_outside_delegation",)
    if clean_topic is None and rule.mode == "automatic" and boundary is not None:
        if boundary.conclusive_service_info:
            return "automatic", ("rule_matched",)
        return "human_required", ("missing_category_requires_review",)
    return rule.mode, ("rule_matched",)


async def lock_guard(session: AsyncSession, agent_id: str, now: datetime) -> None:
    period = now.astimezone(UTC).date()
    await session.execute(
        insert(DelegationGuard).values(agent_id=agent_id, period=period).on_conflict_do_nothing()
    )
    await session.execute(
        select(DelegationGuard)
        .where(
            DelegationGuard.agent_id == agent_id,
            DelegationGuard.period == period,
        )
        .with_for_update()
    )


async def request_context(
    session: AsyncSession,
    inbound: AgentMessage,
    config: AgentConfiguration,
    *,
    create: bool = False,
    lock: bool = True,
) -> tuple[Snapshot, Snapshot, DelegationExecution] | None:
    """lock=False is the advisory read path: no row locks and no guard/execution writes."""
    if lock is False and create:
        raise ValueError("creating a delegation execution needs locks")
    if not config.policy_revision:
        # Removing a policy must never widen an already delegated task.
        prior = await session.scalar(
            select(DelegationExecution.id)
            .where(
                DelegationExecution.thread_id == inbound.thread_id,
                DelegationExecution.agent_id == config.agent_id,
            )
            .limit(1)
        )
        if prior:
            raise DelegationDenied("task cannot silently migrate to an unbound legacy policy")
        return None
    current = await snapshot(session, config)
    chain = await tasks.validate_peer_request(session, inbound, lock=lock)
    now = await tasks.database_time(session)
    if lock:
        await lock_guard(session, config.agent_id, now)
    execution_query = select(DelegationExecution).where(
        DelegationExecution.thread_id == inbound.thread_id,
        DelegationExecution.root_task_id == chain[0].id,
    )
    if lock:
        execution_query = execution_query.with_for_update()
    execution = (
        await session.execute(execution_query.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if execution is None:
        if not create:
            raise DelegationDenied("delegated task needs an original authority ceiling")
        cap = current.policy.limits.max_active_tasks
        active = await session.scalar(
            select(func.count())
            .select_from(DelegationExecution)
            .join(
                DurableTask,
                DurableTask.id == DelegationExecution.root_task_id,
            )
            .where(
                DelegationExecution.agent_id == config.agent_id,
                DelegationExecution.state == "active",
                DelegationExecution.deadline > now,
                DurableTask.state.not_in(tasks.TERMINAL),
            )
        )
        if int(active or 0) >= cap:
            raise DelegationDenied("professional active-task capacity exhausted")
        deadline = min(
            current.policy.expires_at,
            current.policy.review_at,
            now + timedelta(seconds=current.policy.limits.lifetime_seconds),
            *[t.expires_at for t in chain if t.expires_at],
        )
        execution = DelegationExecution(
            thread_id=inbound.thread_id,
            root_task_id=chain[0].id,
            agent_id=config.agent_id,
            config_id=config.id,
            policy_id=current.record.id,
            snapshot_hash=config.content_hash,
            cursor="at:" + current.workflow.entry_step,
            deadline=deadline,
        )
        session.add(execution)
        await session.flush()
    original_config = await session.get(AgentConfiguration, execution.config_id)
    if original_config is None or original_config.content_hash != execution.snapshot_hash:
        raise DelegationDenied("original delegation ceiling changed")
    original = await snapshot(session, original_config)
    if (
        original.record.id != execution.policy_id
        or execution.state != "active"
        or execution.deadline <= now
    ):
        raise DelegationDenied("delegated task is stopped or expired")
    if (now - execution.created_at).total_seconds() >= current.policy.limits.lifetime_seconds:
        raise DelegationDenied("current policy narrowed this task's lifetime")
    eligible = list(
        (
            await session.execute(
                select(DelegationExecution.id)
                .join(
                    DurableTask,
                    DurableTask.id == DelegationExecution.root_task_id,
                )
                .where(
                    DelegationExecution.agent_id == config.agent_id,
                    DelegationExecution.state == "active",
                    DelegationExecution.deadline > now,
                    DurableTask.state.not_in(tasks.TERMINAL),
                )
                .order_by(DelegationExecution.created_at, DelegationExecution.id)
            )
        ).scalars()
    )
    cap = min(original.policy.limits.max_active_tasks, current.policy.limits.max_active_tasks)
    if execution.id not in eligible[:cap]:
        raise DelegationDenied("current active-task capacity excludes this task")
    return original, current, execution


async def effective_config(
    session: AsyncSession,
    inbound: AgentMessage,
    config: AgentConfiguration,
    *,
    create: bool = False,
    lock: bool = True,
    boundary: BoundaryResult | None = None,
) -> tuple[AgentConfiguration, tuple[str, ...]]:
    context = await request_context(session, inbound, config, create=create, lock=lock)
    if context is None:
        return config, ()
    original, current, _execution = context
    job = (
        await session.execute(select(ProcessingJob).where(ProcessingJob.message_id == inbound.id))
    ).scalar_one_or_none()
    jurisdiction, topic = (job.jurisdiction, job.category) if job else (None, None)
    # Unit callers without jobs resolve only from their already-consented matter.
    thread = await session.get(NetworkThread, inbound.thread_id)
    if job is None and thread and thread.matter_id:
        from app.models.inquiry import Inquiry

        matter = await session.get(Inquiry, thread.matter_id)
        jurisdiction, topic = (matter.jurisdiction, matter.topic) if matter else (None, None)
    body = json.loads(inbound.payload)
    facts = set(body.get("facts", {}))
    # Neither a route type nor a model plan may skip the published graph.
    workflow_step(original, _execution.cursor, inbound.message_type)
    workflow_step(current, _execution.cursor, inbound.message_type)
    current_rule = select_rule(current.policy, inbound.message_type)
    old_rule = select_rule(original.policy, inbound.message_type)
    if current_rule and old_rule and current_rule.action != old_rule.action:
        raise DelegationDenied("current workflow changes this task's original action")
    now = await tasks.database_time(session)
    choices = [
        decision(
            s.policy,
            kind=inbound.message_type,
            jurisdiction=jurisdiction,
            topic=topic,
            recipient=inbound.sender_agent_id,
            facts=facts,
            now=now,
            boundary=boundary,
        )
        for s in (original, current)
    ]
    mode = max((choice[0] for choice in choices), key=MODE_RANK.__getitem__)
    reasons = tuple(reason for _, detail in choices for reason in detail)
    # Never let a newer policy loosen escalation triggers for a running task:
    # take the stricter union of original and current escalation keywords.
    orig_kw = set(getattr(original.policy, "escalation_keywords", ()) or ())
    curr_kw = set(getattr(current.policy, "escalation_keywords", ()) or ())
    merged_triggers = (
        json.dumps(sorted(orig_kw | curr_kw))
        if (orig_kw or curr_kw)
        else config.escalation_triggers
    )
    clone = AgentConfiguration(
        id=config.id,
        profile_id=config.profile_id,
        agent_id=config.agent_id,
        display_name=config.display_name,
        version=config.version,
        status=config.status,
        policy_revision=config.policy_revision,
        policy_hash=config.policy_hash,
        workflow_hash=config.workflow_hash,
        allowed_jurisdictions=",".join(
            sorted(set(original.policy.jurisdictions) & set(current.policy.jurisdictions))
        ),
        practice_areas=",".join(sorted(set(original.policy.topics) & set(current.policy.topics))),
        approved_services=config.approved_services,
        approved_faqs=config.approved_faqs,
        intake_questions=config.intake_questions,
        availability_message=config.availability_message,
        fees=config.fees,
        action_modes=json.dumps({inbound.message_type: mode}),
        escalation_triggers=merged_triggers,
    )
    tool_sets = []
    for value in (original, current):
        selected_rule = select_rule(value.policy, inbound.message_type)
        tool_sets.append(set(selected_rule.allowed_tools) if selected_rule else set())
    allowed_tools = set.intersection(*tool_sets)
    if "prepare_intake" not in allowed_tools:
        clone.intake_questions = "[]"
    if "private_fields_outside_delegation" in reasons:
        raise DelegationDenied("request contains fields excluded by professional delegation")
    return clone, reasons


async def budget_check(
    session: AsyncSession,
    inbound: AgentMessage,
    config: AgentConfiguration,
    *,
    plan: CompletionPlan | None = None,
    message: bool = False,
    review: bool = False,
) -> None:
    context = await request_context(session, inbound, config, create=plan is not None)
    if context is None:
        return
    original, current, execution = context
    now = await tasks.database_time(session)
    start = datetime.combine(now.astimezone(UTC).date(), time.min, tzinfo=UTC)
    receipts = (
        await session.execute(
            select(ModelCall, AgentMessage.thread_id)
            .join(
                ProcessingJob,
                ProcessingJob.id == ModelCall.job_id,
            )
            .join(AgentMessage, AgentMessage.id == ProcessingJob.message_id)
            .where(
                AgentMessage.recipient_agent_id == config.agent_id,
            )
        )
    ).all()
    messages = (
        await session.execute(
            select(AgentMessage.thread_id, AgentMessage.created_at).where(
                AgentMessage.sender_agent_id == config.agent_id,
                AgentMessage.message_type.not_in(("cancel", "receipt", "error")),
            )
        )
    ).all()
    reviews = (
        await session.execute(
            select(AgentMessage.thread_id, HumanReview.created_at)
            .join(AgentMessage, AgentMessage.id == HumanReview.originating_message_id)
            .where(AgentMessage.recipient_agent_id == config.agent_id)
        )
    ).all()
    for snap in (original, current):
        for scope, limits in (
            ("task", snap.policy.limits.per_task),
            ("day", snap.policy.limits.aggregate),
        ):
            selected = [
                r
                for r, thread_id in receipts
                if (thread_id == inbound.thread_id if scope == "task" else r.created_at >= start)
            ]
            used_tokens = sum(
                r.accounted_tokens if r.accounted_tokens is not None else r.reserved_tokens
                for r in selected
            )
            used_cost = sum(
                r.accounted_cost_usd_nanos
                if r.accounted_cost_usd_nanos is not None
                else r.reserved_cost_usd_nanos
                for r in selected
            )
            used_messages = sum(
                1
                for thread_id, at in messages
                if (thread_id == inbound.thread_id if scope == "task" else at >= start)
            )
            check_capacity(
                limits,
                tokens=used_tokens,
                cost=used_cost,
                calls=len(selected),
                tools=len(selected)
                + used_messages
                + sum(
                    1
                    for thread_id, at in reviews
                    if (thread_id == inbound.thread_id if scope == "task" else at >= start)
                ),
                messages=used_messages,
                add_tokens=plan.reserved_tokens if plan else 0,
                add_cost=plan.reserved_cost_usd_nanos if plan else 0,
                add_calls=int(plan is not None),
                add_tools=int(plan is not None) + int(message) + int(review),
                add_messages=int(message),
            )
        if plan:
            job = await session.scalar(
                select(ProcessingJob).where(ProcessingJob.message_id == inbound.id)
            )
            if job and job.attempts > snap.policy.limits.max_retries + 1:
                raise ModelBudgetUnavailable("professional delegation retry limit exhausted")
        chain = await tasks.task_chain(session, inbound.task_id) if inbound.task_id else []
        if len(chain) - 1 > snap.policy.limits.max_hop_depth:
            raise DelegationDenied("professional delegation hop depth exhausted")
    if execution.deadline <= await tasks.database_time(session):
        raise DelegationDenied("professional delegation expired while waiting for capacity")


async def require_reviewer(
    session: AsyncSession, review: HumanReview, user_id: str, *, lock: bool = True,
) -> None:
    config = (
        await session.get(AgentConfiguration, review.configuration_id)
        if review.configuration_id
        else None
    )
    if config is None or not config.policy_revision:
        return
    inbound = await session.get(AgentMessage, review.originating_message_id)
    if inbound is None:
        raise DelegationDenied("review origin is missing")
    context = await request_context(session, inbound, config, lock=lock)
    assert context is not None
    now = await tasks.database_time(session)
    agent = await session.get(AgentIdentity, config.agent_id)
    assert agent is not None
    for snap in context[:2]:
        routing = snap.policy.review
        authorised = set()
        for candidate in (routing.primary_user_id, routing.backup_user_id):
            if candidate and await can_act_for_agent(
                session, candidate, agent, PERM_REVIEW, lock=lock
            ):
                authorised.add(candidate)
        selected = reviewer_choice(
            routing.primary_user_id,
            routing.backup_user_id,
            authorised,
            created_at=review.created_at,
            deadline_seconds=routing.deadline_seconds,
            now=now,
        )
        if user_id != selected:
            raise DelegationDenied("this response belongs to its assigned authorised reviewer")


async def require_thread_reviewer(
    session: AsyncSession, thread_id: str, agent_id: str, user_id: str, *, lock: bool = True,
) -> None:
    """A thread-level (pre-review) control needs one of the policy's assigned reviewers.

    The review permission alone is not enough once the published policy names a
    primary and backup reviewer, the same rule `require_reviewer` applies to a
    specific review. A policy-less (legacy) configuration keeps the permission-only
    rule it was published under.
    """
    config = await profiles.published_config_for_agent(session, agent_id)
    if config is None or not config.policy_revision:
        return
    snap = await snapshot(session, config)
    agent = await session.get(AgentIdentity, config.agent_id)
    assert agent is not None
    routing = snap.policy.review
    assigned = {routing.primary_user_id, routing.backup_user_id} - {None}
    if user_id not in assigned or not await can_act_for_agent(
        session, user_id, agent, PERM_REVIEW, lock=lock
    ):
        raise DelegationDenied("this conversation belongs to its assigned authorised reviewers")


async def admission_check(session: AsyncSession, inbound: AgentMessage) -> None:
    config = await profiles.published_config_for_agent(session, inbound.recipient_agent_id)
    if config is None:
        return
    effective, _ = await effective_config(session, inbound, config)
    if (
        config.policy_revision
        and gate.resolve_mode(effective, inbound.message_type) == "prohibited"
    ):
        raise DelegationDenied("current delegation does not permit this model request")
    await budget_check(session, inbound, config)


def workflow_step(snapshot_value: Snapshot, cursor: str, kind: str) -> str:
    nodes = {node.id: node for node in snapshot_value.workflow.steps}
    after = cursor.startswith("after:")
    key = cursor.split(":", 1)[1] if cursor.startswith(("at:", "after:")) else cursor
    if key not in nodes:
        raise DelegationDenied("workflow cursor is no longer supported")
    available = nodes[key].next_steps if after else [key]
    for step_id in available:
        rule = next(r for r in snapshot_value.policy.rules if r.id == nodes[step_id].rule_id)
        if kind in rule.request_types:
            return step_id
    raise DelegationDenied("request needs a permitted next workflow step or a renewed goal")


async def authorize_outbound(
    session: AsyncSession,
    *,
    inbound: AgentMessage,
    payload: str,
    client_message_id: str,
) -> None:
    config = await profiles.published_config_for_agent(session, inbound.recipient_agent_id)
    if config is None:
        raise DelegationDenied("professional configuration is unavailable")
    if not config.policy_revision:
        return
    effective, _ = await effective_config(session, inbound, config)
    mode = gate.resolve_mode(effective, inbound.message_type)
    if mode == "prohibited":
        raise DelegationDenied("delegation does not permit transmitting this artifact")
    # prepare_only, like human_required, may be sent only after an exact
    # assigned professional approval of the prepared draft.
    reviewed = mode in ("human_required", "prepare_only")
    body = json.loads(payload)
    content = body.get("text")
    if not isinstance(content, str):
        raise DelegationDenied("professional result needs exact text")
    if reviewed:
        review = (
            await session.execute(
                select(HumanReview).where(
                    HumanReview.originating_message_id == inbound.id,
                    HumanReview.state == "approved",
                )
            )
        ).scalar_one_or_none()
        if (
            review is None
            or review.draft_content != content
            or review.content_hash != hashlib.sha256(content.encode()).hexdigest()
            or client_message_id != f"reviewed_{review.id}"
            or not review.decided_by_user_id
        ):
            raise DelegationDenied("an exact assigned professional approval is required")
        await require_reviewer(session, review, review.decided_by_user_id)
    from app.services.durable_step import AuthorityProof

    proof = session.info.get("guarded_authority")
    if not isinstance(proof, AuthorityProof) or proof.decision != "allow":
        raise DelegationDenied("delegated delivery needs its guarded application commit")
    if reviewed:
        if (
            review is None
            or proof.action_type != "human_review_decision"
            or proof.snapshot.get("review_id") != review.id
        ):
            raise DelegationDenied("reviewed delivery is not bound to this exact decision")
    elif (
        proof.action_type != "professional_result_commit"
        or proof.snapshot.get("message_id") != inbound.id
        or proof.snapshot.get("configuration_id") != config.id
    ):
        raise DelegationDenied("automatic delivery is not bound to its prepared model result")
    await budget_check(session, inbound, config, message=True)


async def advance(session: AsyncSession, inbound: AgentMessage) -> None:
    config = await profiles.published_config_for_agent(session, inbound.recipient_agent_id)
    if config is None or not config.policy_revision:
        return
    context = await request_context(session, inbound, config)
    assert context is not None
    original, current, execution = context
    step_id = workflow_step(original, execution.cursor, inbound.message_type)
    # A current policy with a changed graph must permit the same semantic action.
    rule = select_rule(current.policy, inbound.message_type)
    old_rule = select_rule(original.policy, inbound.message_type)
    if rule is None or old_rule is None or rule.action != old_rule.action:
        raise DelegationDenied("workflow action changed; renew the goal instead")
    step = next(node for node in original.workflow.steps if node.id == step_id)
    execution.cursor = "after:" + step_id
    if step.completion:
        execution.state = "completed"
    else:
        from app.services.delegation_followup import schedule

        await schedule(session, context, inbound)


def check_capacity(
    limits: Any,
    *,
    tokens: int,
    cost: int,
    calls: int,
    tools: int,
    messages: int,
    add_tokens: int = 0,
    add_cost: int = 0,
    add_calls: int = 0,
    add_tools: int = 0,
    add_messages: int = 0,
) -> None:
    observed = {
        "tokens": tokens + add_tokens,
        "cost_usd_nanos": cost + add_cost,
        "model_calls": calls + add_calls,
        "tool_calls": tools + add_tools,
        "messages": messages + add_messages,
    }
    if any(
        type(value) is not int or value < 0 or value > getattr(limits, key)
        for key, value in observed.items()
    ):
        raise ModelBudgetUnavailable("professional delegation budget exhausted")


def reviewer_choice(
    primary: str | None,
    backup: str | None,
    authorised: set[str],
    *,
    created_at: datetime,
    deadline_seconds: int,
    now: datetime,
) -> str:
    if now >= created_at + timedelta(seconds=deadline_seconds):
        raise DelegationDenied("professional review deadline expired; silence is not approval")
    selected = primary if primary in authorised else backup if backup in authorised else None
    if selected is None:
        raise DelegationDenied("no assigned authorised reviewer is available")
    return selected
