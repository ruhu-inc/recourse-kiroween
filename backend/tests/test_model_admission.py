"""Paid admission is conditionally fenced; accounting does not confer output authority."""

import json
from dataclasses import replace
from datetime import UTC, timedelta, timezone

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.base import ModelBudgetUnavailable
from app.models.durable import (
    DurableTask,
    ModelAdmission,
    ModelAllowance,
    ModelCall,
    ModelCallAllowance,
    ModelCallBudgetPolicy,
    ProcessingJob,
)
from app.models.identity import User
from app.services import model_admission, model_budget, task_service
from app.services.durable_step import hash_payload
from tests.conftest import requires_pg
from tests.test_model_budget import _plan, _result, _work

pytestmark = requires_pg


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def reserve(session, task_id, claim):
    return await model_budget.reserve(
        session,
        task_id=task_id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
        call_key="admission",
        input_hash="fixture-input",
        plan=await _plan(),
    )


async def cached(session, task_id, claim):
    return await model_budget.cached_result(
        session,
        task_id=task_id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
        call_key="admission",
        input_hash="fixture-input",
    )


async def test_admission_is_exact_and_does_not_advance_or_extend_the_workflow(session):
    root, task, claim = await _work(session)
    root_id, task_id = root.id, task.id
    await session.refresh(task)
    revision, fence, deadline = task.state_revision, task.lease_fencing_token, task.lease_expires_at
    admission = await reserve(session, task_id, claim)
    call = await session.get(ModelCall, admission.id)
    evidence = await session.get(ModelAdmission, admission.id)
    snapshot = json.loads(evidence.snapshot)
    assert hash_payload(snapshot) == evidence.snapshot_hash
    assert snapshot["decision"] == "allow" and snapshot["grants_legal_release"] is False
    assert snapshot["call"] == model_admission.call_payload(call)
    assert [row["id"] for row in snapshot["chain"]] == [root_id, task_id]
    assert "fixture-input" in evidence.snapshot and _result().text not in evidence.snapshot
    assert task.state_revision == revision and task.lease_fencing_token == fence
    assert task.lease_expires_at == deadline
    await model_admission.validate(session, call)
    await model_budget.settle(session, admission.id, _result())
    await model_admission.validate(session, await session.get(ModelCall, admission.id))
    assert (await session.get(ModelAdmission, admission.id)).snapshot == evidence.snapshot
    assert (await cached(session, task_id, claim)).text == _result().text


@pytest.mark.parametrize("offset_minutes", [60, -330])
async def test_rate_expiry_offset_survives_database_round_trip_and_cached_restart(
    session,
    offset_minutes,
):
    _, task, claim = await _work(session)
    task_id = task.id
    expiry = (await task_service.database_time(session) + timedelta(days=1)).astimezone(
        timezone(timedelta(minutes=offset_minutes)),
    )
    admitted = await model_budget.reserve(
        session,
        task_id=task_id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
        call_key="admission",
        input_hash="fixture-input",
        plan=replace(await _plan(), rate_expires_at=expiry),
    )
    evidence = await session.get(ModelAdmission, admitted.id)
    assert (
        json.loads(evidence.snapshot)["call"]["rate_expires_at"]
        == expiry.astimezone(UTC).isoformat()
    )
    await model_budget.settle(session, admitted.id, _result())
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as restarted:
        receipt = await restarted.get(ModelCall, admitted.id)
        assert receipt.rate_expires_at == expiry
        await model_admission.validate(restarted, receipt)
        result = await cached(restarted, task_id, claim)
        assert result is not None and result.text == _result().text
    assert await count(session, ModelCall) == 1


@pytest.mark.parametrize(
    "mutation",
    [
        "task_revision",
        "task_fence",
        "task_lease",
        "job_token",
        "job_revision",
        "job_lease",
    ],
)
@pytest.mark.parametrize("guard_number", [1, 2])
@pytest.mark.parametrize("operation", [reserve, cached])
async def test_conditional_guard_rejects_changes_after_python_checks_and_rolls_back(
    session,
    monkeypatch,
    mutation,
    guard_number,
    operation,
):
    _, task, claim = await _work(session)
    task_id = task.id
    original = model_admission.guard
    calls = 0

    async def changed(current, chain, **kwargs):
        nonlocal calls
        calls += 1
        if calls == guard_number:
            statements = {
                "task_revision": (
                    "UPDATE durable_tasks SET state_revision=state_revision+1 " "WHERE id=:id"
                ),
                "task_fence": (
                    "UPDATE durable_tasks SET lease_fencing_token=lease_fencing_token+1 "
                    "WHERE id=:id"
                ),
                "task_lease": (
                    "UPDATE durable_tasks SET lease_expires_at=clock_timestamp()"
                    "-interval '1 second' WHERE id=:id"
                ),
                "job_token": "UPDATE processing_jobs SET lease_token=lease_token+1 WHERE id=:id",
                "job_revision": (
                    "UPDATE processing_jobs SET task_state_revision=task_state_revision+1 "
                    "WHERE id=:id"
                ),
                "job_lease": (
                    "UPDATE processing_jobs SET lease_expires_at=clock_timestamp()"
                    "-interval '1 second' WHERE id=:id"
                ),
            }
            # Fault injection in the held transaction, after application reads.
            await current.execute(
                text(statements[mutation]),
                {
                    "id": task_id if mutation.startswith("task_") else claim.job_id,
                },
            )
        return await original(current, chain, **kwargs)

    monkeypatch.setattr(model_admission, "guard", changed)
    with pytest.raises(model_budget.ModelLeaseError, match="admission lease"):
        await operation(session, task_id, claim)
    for model in (
        ModelCall,
        ModelAdmission,
        ModelAllowance,
        ModelCallAllowance,
        ModelCallBudgetPolicy,
    ):
        assert await count(session, model) == 0
    current = await session.get(DurableTask, task_id)
    assert current.tokens_reserved == current.cost_reserved_usd_nanos == 0
    assert (await session.get(ProcessingJob, claim.job_id)).state == "running"


@pytest.mark.parametrize("boundary", ["ancestor_lifetime", "rate", "utc_day"])
async def test_final_guard_enforces_time_boundaries_after_waiting_for_capacity(
    session,
    monkeypatch,
    boundary,
):
    _, task, claim = await _work(session)
    task_id = task.id
    original = model_admission.guard

    async def boundary_passed(current, chain, **kwargs):
        if kwargs.get("period_time") is not None:
            now = await task_service.database_time(current)
            if boundary == "ancestor_lifetime":
                from sqlalchemy.orm.attributes import set_committed_value

                set_committed_value(chain[0], "expires_at", now - timedelta(seconds=1))
            elif boundary == "rate":
                kwargs["rate_expires_at"] = now - timedelta(seconds=1)
            else:
                kwargs["period_time"] = now - timedelta(days=1)
        return await original(current, chain, **kwargs)

    monkeypatch.setattr(model_admission, "guard", boundary_passed)
    with pytest.raises(model_budget.ModelLeaseError):
        await reserve(session, task_id, claim)
    assert await count(session, ModelAdmission) == await count(session, ModelCall) == 0
    assert await count(session, ModelAllowance) == 0


async def test_admission_write_failure_rolls_back_the_entire_reservation(session, monkeypatch):
    _, task, claim = await _work(session)
    task_id = task.id
    original = model_admission.record

    async def crash(*args, **kwargs):
        await original(*args, **kwargs)
        await session.flush()
        assert await count(session, ModelCall) == await count(session, ModelAdmission) == 1
        raise RuntimeError("synthetic admission commit failure")

    monkeypatch.setattr(model_admission, "record", crash)
    with pytest.raises(RuntimeError, match="admission commit failure"):
        await reserve(session, task_id, claim)
    assert await count(session, ModelCall) == await count(session, ModelAdmission) == 0
    assert await count(session, ModelAllowance) == 0
    assert (await session.get(DurableTask, task_id)).tokens_reserved == 0


@pytest.mark.parametrize("operation", [reserve, cached])
async def test_accounting_session_cannot_commit_or_flush_unrelated_application_edits(
    session,
    operation,
):
    root, task, claim = await _work(session)
    task_id, owner_id = task.id, root.owner_user_id
    owner = await session.get(User, owner_id)
    previous = owner.display_name
    owner.display_name = "An unrelated application change"
    with pytest.raises(ModelBudgetUnavailable, match="unrelated application edits"):
        await operation(session, task_id, claim)
    assert (await session.get(User, owner_id)).display_name == previous
    assert await count(session, ModelCall) == await count(session, ModelAllowance) == 0


@pytest.mark.parametrize(
    "change", ["missing", "hash", "actor", "origin", "release", "scope", "call"]
)
async def test_paid_usage_survives_bad_admission_but_cached_output_is_withheld(
    session,
    change,
):
    _, task, claim = await _work(session)
    task_id = task.id
    admitted = await reserve(session, task_id, claim)
    evidence = await session.get(ModelAdmission, admitted.id)
    if change == "missing":
        await session.delete(evidence)
    elif change == "hash":
        evidence.snapshot_hash = "f" * 64
    else:
        snapshot = json.loads(evidence.snapshot)
        if change == "actor":
            snapshot["actor_agent_id"] = "foreign-agent"
        elif change == "origin":
            snapshot["origin_id"] = "foreign-origin"
        elif change == "release":
            snapshot["grants_legal_release"] = True
        elif change == "scope":
            snapshot["scopes"] = []
        else:
            snapshot["call"]["input_hash"] = "changed-input"
        evidence.snapshot, evidence.snapshot_hash = json.dumps(snapshot), hash_payload(snapshot)
    await session.commit()
    await model_budget.settle(session, admitted.id, _result())
    task = await session.get(DurableTask, task_id)
    assert task.tokens_used == 13 and task.tokens_reserved == 0
    with pytest.raises(model_admission.AdmissionEvidenceError, match="reconciliation"):
        await cached(session, task_id, claim)
    assert await count(session, ModelCall) == 1


async def test_lost_admission_does_not_erase_unknown_provider_accounting(session):
    _, task, claim = await _work(session)
    task_id = task.id
    admitted = await reserve(session, task_id, claim)
    await session.delete(await session.get(ModelAdmission, admitted.id))
    await session.commit()
    await model_budget.uncertain(session, admitted.id, error_code="fixture_provider_timeout")
    with pytest.raises(ModelBudgetUnavailable, match="unresolved"):
        await cached(session, task_id, claim)
    assert (await session.get(DurableTask, task_id)).tokens_reserved == 30


async def test_expired_rates_at_admission_do_not_leave_budget_mutations(session):
    _, task, claim = await _work(session)
    task_id = task.id
    plan = replace(
        await _plan(),
        rate_expires_at=await task_service.database_time(session) - timedelta(seconds=1),
    )
    with pytest.raises(ModelBudgetUnavailable, match="invalid or expired"):
        await model_budget.reserve(
            session,
            task_id=task_id,
            job_id=claim.job_id,
            lease_token=claim.lease_token,
            call_key="expired",
            input_hash="fixture",
            plan=plan,
        )
    assert await count(session, ModelAdmission) == await count(session, ModelAllowance) == 0


@pytest.mark.parametrize("kind", ["private", "professional"])
async def test_missing_admission_cannot_reach_private_output_or_professional_review(
    session,
    monkeypatch,
    kind,
):
    from app.llm.mock_provider import MockProvider
    from app.models.conversation import ConversationTurn
    from app.models.inquiry import Fact
    from app.models.network import HumanReview
    from app.workers import processor
    from tests.test_conversation_work import Provider, accepted

    if kind == "private":
        _, _, request, job = await accepted(session)
        task_id = request.task_id
        claim = await processor.claim_job(session, job.id)
        provider = Provider()
    else:
        _, task, claim = await _work(session)
        task_id = task.id
        provider = MockProvider()
    original = model_budget.settle

    async def missing(connection, receipt_id, result):
        await original(connection, receipt_id, result)
        evidence = await connection.get(ModelAdmission, receipt_id)
        await connection.delete(evidence)
        await connection.commit()

    monkeypatch.setattr(model_budget, "settle", missing)
    outcome = await processor.process(session, provider, claim)
    assert outcome["outcome"] == "failed" and "reconciliation" in outcome["reason"]
    assert await count(session, Fact) == await count(session, HumanReview) == 0
    turns = (await session.execute(select(ConversationTurn))).scalars().all()
    assert len(turns) == 1
    if kind == "professional":
        # The only turn is the client's `failed` event (consent-and-agent-network
        # task 5.1): fixed wording, no model output and no raw failure reason.
        (event,) = turns
        assert (event.role, event.kind, event.text) == ("event", "failed", "")
        detail = json.loads(event.data)
        assert detail["reason_code"] == "processing_failed"
        assert "reconciliation" not in event.data
    assert await count(session, ModelCall) == 1
    task = await session.get(DurableTask, task_id, populate_existing=True)
    assert task.tokens_used > 0 and task.tokens_reserved == 0


async def test_tampered_owner_policy_admission_cannot_be_hidden_by_an_unchanged_hash(session):
    from app.core.auth import Principal
    from app.services import budget_policy

    root, task, claim = await _work(session)
    task_id = task.id
    owner = await session.get(User, root.owner_user_id)
    await budget_policy.save(
        session,
        Principal(owner.id, owner.auth_subject),
        budget_policy.BudgetCommand(
            client_operation_id="limit",
            expected_revision=0,
            max_tokens=100,
            max_cost_usd_nanos=20000,
        ),
    )
    admitted = await reserve(session, task_id, claim)
    link = (await session.execute(select(ModelCallBudgetPolicy))).scalar_one()
    link.snapshot = "{}"
    await session.commit()
    await model_budget.settle(session, admitted.id, _result())
    with pytest.raises(model_admission.AdmissionEvidenceError, match="owner policy"):
        await cached(session, task_id, claim)
    assert (await session.get(DurableTask, task_id)).tokens_used == 13
