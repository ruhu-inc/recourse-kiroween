# ruff: noqa: F811 - pytest injects the imported shared fixtures by name.
"""Confirmed AI workflows execute only within original/current server-side authority."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.llm.mock_provider import MockProvider
from app.models.builder import BuilderRequirement
from app.models.delegation_runtime import AgentSimulationRun, DelegationExecution
from app.models.durable import ProcessingJob
from app.models.identity import AgentIdentity
from app.models.professional import AgentConfiguration
from app.services import delegation_runtime as runtime
from app.workers import processor
from tests.conftest import (  # noqa: F401
    SCOPE,  # noqa: E402
    enable_autonomous_release,
    inbound_request,
    personal_agent,
    requires_pg,
)
from tests.test_agent_builder import act, setup, verify
from tests.test_api_professional import client  # noqa: F401
from tests.test_freeform_builder import ProposalProvider, generate

pytestmark = requires_pg


def full_proposal(user_id, *, mode="automatic", completion=True):
    now = datetime.now(UTC)
    resource = {
        "messages": 6,
        "model_calls": 6,
        "tokens": 200000,
        "tool_calls": 6,
        "cost_usd_nanos": 1000000000,
    }
    rule = {
        "id": "service",
        "action": "send_service_information",
        "request_types": ["service_query"],
        "mode": mode,
        "allowed_tools": ["read_catalogue", "send_reply", "request_review"],
        "recipient_scope": "current_authorised_participant",
        "recipient_agent_ids": [],
        "channels": ["agent_thread"],
        "required_fact_keys": [],
        "required_checks": [],
        "data_classes": ["approved_catalogue"],
        "client_authority_required": True,
        "permitted_fact_keys": ["jurisdiction"],
        "excluded_fact_keys": [],
    }
    workflow = {
        "name": "Enquiry response",
        "accepted_goals": ["Answer approved service enquiries"],
        "completion_criteria": ["Answer delivered or held for exact review"],
        "entry_step": "answer",
        "steps": [{"id": "answer", "rule_id": "service", "next_steps": [], "completion": True}],
    }
    return {
        "message": "Review the proposed workflow and limits before confirming.",
        "config": {
            "purpose": "Handle enquiries",
            "services": "We offer an initial consultation.",
            "intake": "none",
            "availability": "Ask the practice",
            "service_mode": mode,
            "review_mode": "prohibited",
            "escalation": "court",
        },
        "policy": {
            "effective_at": (now - timedelta(minutes=1)).isoformat(),
            "expires_at": (now + timedelta(days=10)).isoformat(),
            "review_at": (now + timedelta(days=5)).isoformat(),
            "rules": [rule],
            "review": {
                "primary_user_id": user_id,
                "backup_user_id": None,
                "permission": "review",
                "deadline_seconds": 3600,
                "timeout_action": "stop_and_report_unresolved",
            },
            "retention_policy_reference": "platform_current_matter_v1",
            "limits": {
                "max_active_tasks": 5,
                "per_task": resource,
                "aggregate": resource,
                "aggregate_window": "utc_day",
                "lifetime_seconds": 172800,
                "max_hop_depth": 0,
                "max_retries": 1,
                "followup_delays_seconds": [],
                "quiet_hours": None,
                "stop_conditions": [
                    "owner_cancelled",
                    "mandate_revoked",
                    "permission_expired",
                    "budget_exhausted",
                ],
            },
        },
        "workflow": workflow,
        "requirements": [
            {
                "meaning": meaning,
                "source_quote": "service enquiries",
                "target": target,
                "rule_ids": ["service"] if target in ("rules", "workflow") else [],
            }
            for target, meaning in [
                ("rules", "Handle service enquiries within the approved catalogue"),
                ("review", "Use the selected authorised reviewer and deadline"),
                ("limits", "Use the confirmed resource limits"),
                ("lifecycle", "Use the confirmed dates"),
                ("workflow", "Finish the confirmed enquiry workflow"),
            ]
        ],
    }


async def built(client, session, *, mode="automatic", publish=True, transform=None, firm=False):
    headers, profile, draft = await setup(client, firm=firm)
    user_id = (await client.get("/v1/professional/firms", headers=headers)).json()["user_id"]
    if firm:
        from app.models.identity import Membership

        founder = await session.scalar(select(Membership).where(Membership.user_id == user_id))
        founder.permissions = ",".join(sorted({*founder.permissions.split(","), "review"}))
        await session.commit()
    queued = await generate(client, headers, profile, draft)
    claim = await processor.claim_job(session, queued["job_id"])
    content = full_proposal(user_id, mode=mode)
    if transform:
        transform(content)
    await processor.process(session, ProposalProvider(content), claim)
    draft = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=headers)
    ).json()
    response = await act(client, headers, profile, draft, "confirm")
    assert response.status_code == 200, response.text
    draft = response.json()
    assert not draft["blockers"], draft["blockers"]
    response = await act(client, headers, profile, draft, "simulate")
    assert response.status_code == 200, response.text
    draft = response.json()
    assert draft["state"] == "ready_for_approval", draft
    if publish:
        await verify(client, headers, profile)
        response = await act(
            client, headers, profile, draft, "publish", expected_hash=draft["values_hash"]
        )
        assert response.status_code == 200, response.text
        draft = response.json()
    return headers, profile, draft


@pytest.mark.scenario("B17")
async def test_confirmed_workflow_requires_exact_coverage_and_explicit_verified_publication(
    client, session
):
    _, _, draft = await built(client, session)
    assert draft["state"] == "published"
    config = await session.get(AgentConfiguration, draft["config"]["id"])
    snapshot = await runtime.snapshot(session, config)
    assert snapshot.policy.default_mode == "prohibited"
    runs = (
        (
            await session.execute(
                select(AgentSimulationRun).where(AgentSimulationRun.config_id == config.id)
            )
        )
        .scalars()
        .all()
    )
    assert runs and all(run.state == "passed" for run in runs)
    assert all(
        row.disposition == "mapped"
        for row in (await session.execute(select(BuilderRequirement))).scalars()
    )


async def test_actual_worker_respects_the_policy_and_records_a_closed_workflow(
    client, session, enable_autonomous_release
):
    _, profile, draft = await built(client, session)
    agent = await session.get(AgentIdentity, profile["agent_id"])
    customer = await personal_agent(session)
    thread, message = await inbound_request(
        session, personal=customer, professional=agent, category="services_contract"
    )
    job = ProcessingJob(message_id=message.id, jurisdiction="Lagos", category="services_contract")
    session.add(job)
    await session.commit()
    claim = await processor.claim_job(session, job.id)
    result = await processor.process(session, MockProvider(), claim)
    assert result["outcome"] == "answered", result
    execution = (
        await session.execute(
            select(DelegationExecution).where(DelegationExecution.thread_id == thread.id)
        )
    ).scalar_one()
    assert execution.state == "completed" and execution.cursor == "after:answer"


@pytest.mark.scenario("B17")
async def test_unsupported_requirement_stays_visible_and_blocks_simulation(client, session):
    headers, profile, draft = await setup(client)
    user_id = (await client.get("/v1/professional/firms", headers=headers)).json()["user_id"]
    queued = await generate(client, headers, profile, draft)
    content = full_proposal(user_id)
    content["requirements"].append(
        {
            "meaning": "Book meetings in an external calendar",
            "source_quote": "service enquiries",
            "target": "unsupported",
            "rule_ids": [],
            "unsupported_reason": "No calendar adapter is configured",
        }
    )
    claim = await processor.claim_job(session, queued["job_id"])
    await processor.process(session, ProposalProvider(content), claim)
    draft = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=headers)
    ).json()
    draft = (await act(client, headers, profile, draft, "confirm")).json()
    assert any("isn't something your agent can do" in item for item in draft["blockers"])
    assert [b["reason"] for b in draft["blocking"]] == ["unavailable"]
    assert draft["blocking"][0]["can_keep"] is False
    assert (await act(client, headers, profile, draft, "simulate")).status_code == 409
    row = next(r for r in draft["requirements"] if r["disposition"] == "unsupported")
    response = await act(
        client, headers, profile, draft, "withdraw_requirement", requirement_id=row["id"]
    )
    assert response.status_code == 200, response.text
    assert not response.json()["blockers"]


@pytest.mark.scenario("B19")
async def test_changing_confirmed_intent_invalidates_requirement_coverage(client, session):
    headers, profile, draft = await built(client, session, publish=False)
    proposed = (
        await act(client, headers, profile, draft, "say", field="service_mode", text="human review")
    ).json()
    changed = (await act(client, headers, profile, proposed, "confirm")).json()
    assert changed["config"] is None
    assert (
        await act(client, headers, profile, changed, "publish", expected_hash=draft["values_hash"])
    ).status_code == 409


async def request_job(session, profile):
    agent = await session.get(AgentIdentity, profile["agent_id"])
    customer = await personal_agent(session)
    thread, message = await inbound_request(
        session, personal=customer, professional=agent, category="services_contract"
    )
    job = ProcessingJob(message_id=message.id, jurisdiction="Lagos", category="services_contract")
    session.add(job)
    await session.commit()
    return thread, message, job


def followups(content):
    content["workflow"]["steps"][0].update(completion=False, next_steps=["intake"])
    content["workflow"]["steps"].append(
        {"id": "intake", "rule_id": "intake", "next_steps": [], "completion": True}
    )
    rule = {
        **content["policy"]["rules"][0],
        "id": "intake",
        "action": "ask_intake",
        "request_types": ["clarification_request"],
        "allowed_tools": ["read_catalogue", "prepare_intake", "send_reply"],
    }
    content["policy"]["rules"].append(rule)
    content["policy"]["limits"]["followup_delays_seconds"] = [60, 120]
    content["policy"]["followup_template"] = "request_open_v1"


async def test_fixed_reminder_is_fenced_budgeted_and_sent_only_once(
    client, session, enable_autonomous_release
):
    from app.models.delegation_runtime import DelegationFollowup
    from app.services import delegation_followup as followup

    _, profile, _ = await built(client, session, transform=followups)
    thread, message, job = await request_job(session, profile)
    result = await processor.process(
        session, MockProvider(), await processor.claim_job(session, job.id)
    )
    assert result["outcome"] == "answered", result
    row = await session.scalar(select(DelegationFollowup).where(DelegationFollowup.ordinal == 1))
    assert row.state == "scheduled"
    row.due_at = datetime.now(UTC) - timedelta(seconds=1)
    await session.commit()
    jobs = await followup.enqueue_due(session, limit=10)
    assert len(jobs) == 1
    assert await followup.enqueue_due(session, limit=10) == []
    result = await processor.process(
        session, MockProvider(), await processor.claim_job(session, jobs[0])
    )
    assert result["outcome"] == "send", result
    row = await session.get(DelegationFollowup, row.id, populate_existing=True)
    assert row.state == "sent" and row.result_message_id
    assert await processor.claim_job(session, jobs[0]) is None
    assert await followup.enqueue_due(session, limit=10) == []


@pytest.mark.parametrize("change", ["cancel", "permission", "reply"])
async def test_reminders_stop_when_client_authority_or_interest_changes(
    client, session, enable_autonomous_release, change
):
    from app.models.delegation_runtime import DelegationFollowup
    from app.models.network import AgentMandate, AgentMessage
    from app.services import delegation_followup as followup
    from app.services import task_service

    _, profile, _ = await built(client, session, transform=followups)
    _, origin, job = await request_job(session, profile)
    assert (
        await processor.process(session, MockProvider(), await processor.claim_job(session, job.id))
    )["outcome"] == "answered"
    row = await session.scalar(select(DelegationFollowup).where(DelegationFollowup.ordinal == 1))
    row.due_at = datetime.now(UTC) - timedelta(seconds=1)
    chain = await task_service.task_chain(session, origin.task_id)
    if change == "cancel":
        chain[0].cancel_requested = True
    elif change == "permission":
        (await session.get(AgentMandate, chain[0].mandate_id)).state = "revoked"
    else:
        session.add(
            AgentMessage(
                thread_id=origin.thread_id,
                client_message_id="fresh_client_reply",
                sender_agent_id=origin.sender_agent_id,
                recipient_agent_id=origin.recipient_agent_id,
                message_type="clarification_request",
                purpose="continuation",
                payload="{}",
                payload_hash="a" * 64,
                task_id=origin.task_id,
            )
        )
    await session.commit()
    jobs = await followup.enqueue_due(session, limit=10)
    if jobs:
        result = await processor.process(
            session, MockProvider(), await processor.claim_job(session, jobs[0])
        )
        assert result["outcome"] in ("stop", "failed"), result
    row = await session.get(DelegationFollowup, row.id, populate_existing=True)
    assert row.state == "stopped" and row.result_message_id is None


@pytest.mark.scenario("A11")
async def test_assigned_review_approval_and_timeout_never_imply_silent_approval(
    client, session, enable_autonomous_release
):
    from app.models.delegation_runtime import DelegationFollowup
    from app.models.network import HumanReview
    from app.services import delegation_followup as followup

    headers, profile, _ = await built(client, session, mode="human_required")
    _, message, job = await request_job(session, profile)
    result = await processor.process(
        session, MockProvider(), await processor.claim_job(session, job.id)
    )
    assert result["outcome"] == "review_opened", result
    review = await session.get(HumanReview, result["review_id"])
    # An unrelated user cannot approve this exact response.
    with pytest.raises(runtime.DelegationDenied):
        await runtime.require_reviewer(session, review, "unassigned_user")
    thread_id = message.thread_id
    await session.rollback()
    review = await session.get(HumanReview, result["review_id"])
    execution = await session.scalar(
        select(DelegationExecution).where(DelegationExecution.thread_id == thread_id)
    )
    execution.deadline = datetime.now(UTC) - timedelta(seconds=1)
    row = await session.scalar(
        select(DelegationFollowup).where(DelegationFollowup.kind == "review_timeout")
    )
    row.due_at = execution.deadline
    await session.commit()
    review_id, execution_id = review.id, execution.id
    jobs = await followup.enqueue_due(session, limit=10)
    assert len(jobs) == 1
    result = await processor.process(
        session, MockProvider(), await processor.claim_job(session, jobs[0])
    )
    assert result["outcome"] == "expire_review", result
    assert (
        await session.get(HumanReview, review_id, populate_existing=True)
    ).state == "invalidated"
    assert (
        await session.get(DelegationExecution, execution_id, populate_existing=True)
    ).state == "stopped"


async def test_advanced_raw_send_cannot_bypass_exact_review(
    client, session, enable_autonomous_release
):
    from app.services import inbox

    _, profile, _ = await built(client, session, mode="human_required")
    _, origin, job = await request_job(session, profile)
    result = await processor.process(
        session, MockProvider(), await processor.claim_job(session, job.id)
    )
    assert result["outcome"] == "review_opened", result
    with pytest.raises(runtime.DelegationDenied, match="exact assigned"):
        await inbox.stage_message(
            session,
            authenticated_agent_id=profile["agent_id"],
            msg=inbox.OutboundMessage(
                thread_id=origin.thread_id,
                client_message_id="forged_approval",
                recipient_agent_id=origin.sender_agent_id,
                message_type="task_update",
                purpose="attempted bypass",
                payload='{"text":"Unapproved response"}',
                in_reply_to=origin.id,
            ),
        )
    await session.rollback()


async def test_thread_level_control_needs_an_assigned_reviewer_not_just_the_permission(
    client, session, enable_autonomous_release
):
    from app.models.identity import Membership, User
    from app.services import review_service, thread_control

    headers, profile, _ = await built(client, session, mode="human_required", firm=True)
    _, message, _ = await request_job(session, profile)
    agent = await session.get(AgentIdentity, profile["agent_id"])
    assigned = (await client.get("/v1/professional/firms", headers=headers)).json()["user_id"]
    # A colleague who holds the plain review permission but is not an assigned reviewer.
    outsider = User(auth_subject="firm-colleague", display_name="colleague")
    session.add(outsider)
    await session.flush()
    session.add(Membership(user_id=outsider.id, organisation_id=agent.owner_org_id,
                           role="staff", permissions="review", status="active"))
    await session.commit()
    thread_id = message.thread_id
    ctx = await thread_control.context_for_thread(session, thread_id, assigned)
    assert ctx["thread_id"] == thread_id
    with pytest.raises(review_service.ReviewAuthorityError):
        await thread_control.context_for_thread(session, thread_id, outsider.id)
    with pytest.raises(review_service.ReviewAuthorityError):
        await thread_control.decide(
            session, None, outsider.id,
            thread_control.ControlRequest("x1", "takeover", 0, "a" * 64, message.id),
            thread_id=thread_id)


@pytest.mark.scenario("A13")
@pytest.mark.parametrize(
    "dimension", ["tokens", "cost_usd_nanos", "model_calls", "tool_calls", "messages"]
)
def test_every_operational_budget_dimension_denies_overruns(dimension):
    from app.llm.base import ModelBudgetUnavailable
    from app.services.delegation_contract import ResourceLimits

    limit = ResourceLimits(messages=1, model_calls=1, tokens=1, tool_calls=1, cost_usd_nanos=1)
    args = dict(tokens=0, cost=0, calls=0, tools=0, messages=0)
    key = {
        "tokens": "tokens",
        "cost_usd_nanos": "cost",
        "model_calls": "calls",
        "tool_calls": "tools",
        "messages": "messages",
    }[dimension]
    args[key] = 2
    with pytest.raises(ModelBudgetUnavailable):
        runtime.check_capacity(limit, **args)


def test_quiet_hours_cover_overnight_and_dst_fold():
    from app.services.delegation_followup import quiet_until

    quiet = {"timezone": "Europe/London", "start": "22:00", "end": "01:30"}
    assert quiet_until(datetime(2026, 10, 25, 0, 15, tzinfo=UTC), quiet) == datetime(
        2026, 10, 25, 1, 30, tzinfo=UTC
    )
    assert quiet_until(datetime(2026, 10, 25, 12, tzinfo=UTC), quiet) is None


@pytest.mark.scenario("B19")
async def test_compiler_dependency_change_invalidates_publication(client, session, monkeypatch):
    from app.services import builder_policy

    _, _, draft = await built(client, session)
    config = await session.get(AgentConfiguration, draft["config"]["id"])
    original = builder_policy.dependency_bindings
    monkeypatch.setattr(
        builder_policy,
        "dependency_bindings",
        lambda: {**original(), "primary_model": "changed-model"},
    )
    with pytest.raises(runtime.DelegationDenied, match="dependencies changed"):
        await runtime.snapshot(session, config)


async def test_exact_assigned_reviewer_can_approve_without_expanding_the_workflow(
    client, session, enable_autonomous_release
):
    from app.models.network import AgentMessage, HumanReview
    from app.services import review_service

    headers, profile, _ = await built(client, session, mode="human_required")
    owner = (await client.get("/v1/professional/firms", headers=headers)).json()["user_id"]
    _, _, job = await request_job(session, profile)
    result = await processor.process(
        session, MockProvider(), await processor.claim_job(session, job.id)
    )
    assert result["outcome"] == "review_opened", result
    review = await session.get(HumanReview, result["review_id"])
    outcome = await review_service.approve(
        session, review_id=review.id, reviewer_user_id=owner, reply_scope=SCOPE,
        approved_content=review.draft_content,
    )
    sent = await session.get(AgentMessage, outcome.sent_message_id)
    assert sent.provenance == "human_reviewed"


@pytest.mark.parametrize(
    "dimension,value", [("messages", 0), ("tool_calls", 1), ("model_calls", 0)]
)
async def test_runtime_budgets_cannot_be_bypassed_by_delivery(
    client, session, enable_autonomous_release, dimension, value
):
    from app.models.network import AgentMessage

    def limit(content):
        content["policy"]["limits"]["per_task"][dimension] = value

    _, profile, _ = await built(client, session, transform=limit)
    _, origin, job = await request_job(session, profile)
    outcome = await processor.process(
        session, MockProvider(), await processor.claim_job(session, job.id)
    )
    assert outcome["outcome"] == "failed", outcome
    sent = list(
        (
            await session.execute(
                select(AgentMessage).where(
                    AgentMessage.thread_id == origin.thread_id,
                    AgentMessage.sender_agent_id == profile["agent_id"],
                )
            )
        ).scalars()
    )
    assert sent == []


async def test_explicit_prohibition_does_not_need_an_executable_graph_step(client, session):
    def prohibit(content):
        content["policy"]["rules"].append(
            {
                **content["policy"]["rules"][0],
                "id": "deny_review",
                "action": "send_individual_strategy",
                "request_types": ["review_request"],
                "mode": "prohibited",
                "allowed_tools": [],
                "data_classes": [],
                "permitted_fact_keys": [],
            }
        )

    _, _, draft = await built(client, session, transform=prohibit)
    assert draft["state"] == "published"


async def test_whole_workflow_requirements_bind_the_confirmed_graph_without_model_rule_ids(
    client, session
):
    def omit_internal_ids(content):
        for requirement in content["requirements"]:
            if requirement["target"] == "workflow":
                requirement["rule_ids"] = []

    _, _, draft = await built(client, session, transform=omit_internal_ids)
    assert draft["state"] == "published"


async def test_inspection_reports_enforcement_only_for_the_bound_published_policy(client, session):
    from app.services import delegation_service

    headers, _, draft = await built(client, session)
    owner = (await client.get("/v1/professional/firms", headers=headers)).json()["user_id"]
    view = await delegation_service.inspect(session, config_id=draft["config"]["id"], user_id=owner)
    assert view["status"] == "published" and view["runtime_enforced"]
    assert "runtime_authority" not in view["pending"]


async def test_blocking_requirements_can_be_kept_and_the_draft_never_claims_complete(
    client, session
):
    """Manual test B1: a descriptive purpose and a changed requirement block simulation;
    the builder says so instead of "Draft complete", and the owner can keep each one
    (a description, or the new wording) without withdrawing it."""
    headers, profile, draft = await setup(client)
    user_id = (await client.get("/v1/professional/firms", headers=headers)).json()["user_id"]
    queued = await generate(client, headers, profile, draft)
    claim = await processor.claim_job(session, queued["job_id"])
    content = full_proposal(user_id)
    content["requirements"] += [
        {"meaning": "Help people with tenancy enquiries", "source_quote": "service enquiries",
         "target": "purpose", "rule_ids": []},
        {"meaning": "Offer an initial consultation", "source_quote": "service enquiries",
         "target": "services", "rule_ids": []},
    ]
    await processor.process(session, ProposalProvider(content), claim)
    draft = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=headers)
    ).json()
    draft = (await act(client, headers, profile, draft, "confirm")).json()
    purpose = next(b for b in draft["blocking"] if b["reason"] == "described")
    assert purpose["can_keep"] and "description" in purpose["text"]
    assert "Draft complete" not in draft["conversation"][-1]["text"]
    assert draft["conversation"][-2]["role"] == "event"
    assert (await act(client, headers, profile, draft, "simulate")).status_code == 409

    draft = (
        await act(client, headers, profile, draft, "keep_requirement", requirement_id=purpose["id"])
    ).json()
    assert draft["blocking"] == []
    assert draft["conversation"][-1]["role"] == "event"

    # Change the confirmed services wording: the services requirement now blocks.
    draft = (
        await act(client, headers, profile, draft, "say", field="services",
                  text="We offer a first consultation for a fixed fee.")
    ).json()
    draft = (await act(client, headers, profile, draft, "confirm")).json()
    changed = next(b for b in draft["blocking"] if b["reason"] == "changed")
    assert changed["can_keep"]
    draft = (
        await act(client, headers, profile, draft, "keep_requirement", requirement_id=changed["id"])
    ).json()
    assert draft["blocking"] == [] and draft["blockers"] == []
    simulated = await act(client, headers, profile, draft, "simulate")
    assert simulated.status_code == 200, simulated.text
    assert simulated.json()["state"] == "ready_for_approval", simulated.json()["coverage"]
