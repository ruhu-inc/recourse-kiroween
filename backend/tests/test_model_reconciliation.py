"""Operational accounting cannot grant content access, replay work or refund twice.

Evidence references and model results here are synthetic fixtures. These tests
do not establish that a real provider response or invoice has been reviewed.
"""
import asyncio
from dataclasses import replace
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.auth import Principal
from app.core.config import get_settings
from app.db.session import get_session
from app.llm.base import ModelBudgetUnavailable
from app.main import create_app
from app.models.durable import (
    DurableTask,
    ModelAllowance,
    ModelCall,
    ModelCallAllowance,
    ModelUsageResolution,
    ProcessingJob,
)
from app.models.identity import AgentIdentity, User
from app.models.network import AgentMessage
from app.services import model_budget, task_service
from app.services import model_reconciliation as usage
from tests.conftest import auth_headers, requires_pg
from tests.test_model_budget import _plan, _result, _work

pytestmark = requires_pg


async def _pending(session):
    root, child, claim = await _work(session)
    reservation = await model_budget.reserve(
        session, task_id=child.id, job_id=claim.job_id, lease_token=claim.lease_token,
        call_key="one", input_hash="h", plan=await _plan())
    await model_budget.uncertain(session, reservation.id, error_code="provider_outcome_unknown")
    operator = User(auth_subject="usage_operator", display_name="Operational reviewer")
    session.add(operator)
    job = await session.get(ProcessingJob, claim.job_id)
    job.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    principal = Principal(operator.id, operator.auth_subject, is_operator=True)
    return root.id, child.id, claim, reservation.id, principal


async def _command(session, call_id, principal, outcome="reported_usage", **kwargs):
    record = await usage.inspect(session, call_id, principal)
    if outcome == "reported_usage":
        kwargs = {"input_tokens": 10, "output_tokens": 3, **kwargs}
    return usage.ResolutionCommand(expected_snapshot=record["snapshot"], outcome=outcome,
        evidence_reference="fixture/operational-review-1", evidence_sha256="a" * 64, **kwargs)


async def _balances(session):
    return list((await session.execute(select(ModelAllowance).execution_options(
        populate_existing=True))).scalars().all())


@pytest.mark.parametrize("overrides", [
    {"evidence_reference": "  "}, {"evidence_sha256": "not-a-digest"},
    {"input_tokens": True}, {"output_tokens": -1},
    {"outcome": "no_execution", "input_tokens": 10, "output_tokens": 0},
])
def test_resolution_requires_bounded_explicit_evidence(overrides):
    data = dict(expected_snapshot="b" * 64, outcome="reported_usage", input_tokens=10,
                output_tokens=3, evidence_reference="fixture/1", evidence_sha256="a" * 64)
    with pytest.raises(ValidationError):
        usage.ResolutionCommand(**{**data, **overrides})


async def test_operator_api_exposes_only_usage_metadata_and_derives_the_actor(session, monkeypatch):
    _root, _child, _claim, call_id, _principal = await _pending(session)
    row = await session.get(ModelCall, call_id)
    row.result_text = "Private draft must not be browsable through operations"
    row.result_hash = "private-draft-digest"
    await session.commit()
    monkeypatch.setenv("OPERATOR_SUBJECTS", "usage_operator")
    get_settings.cache_clear()
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def sessions():
        async with maker() as other:
            yield other

    app = create_app()
    app.dependency_overrides[get_session] = sessions
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
            path = f"/v1/operator/model-usage/{call_id}"
            assert (await api.get(path)).status_code == 401
            ordinary = auth_headers("ordinary_account")
            assert (await api.get(path, headers=ordinary)).status_code == 404
            assert (await api.get(path + "/observations", headers=ordinary)).status_code == 404
            assert (await api.get("/v1/operator/model-usage", headers=ordinary)).status_code == 404
            headers = auth_headers("usage_operator")
            record = (await api.get(path, headers=headers)).json()
            assert "result_text" not in record and "result_hash" not in record
            assert "Private draft" not in str(record)
            listed = (await api.get("/v1/operator/model-usage?limit=1", headers=headers)).json()
            assert listed["receipts"][0]["id"] == call_id
            assert "Private draft" not in str(listed)
            body = dict(expected_snapshot=record["snapshot"], outcome="retain_ceiling",
                        evidence_reference="fixture/1", evidence_sha256="a" * 64)
            denied = await api.post(path + "/resolve", headers=ordinary, json=body)
            assert denied.status_code == 404
            denied = await api.post(path + "/resolve", headers=headers,
                                   json={**body, "resolved_by_user_id": "someone_else"})
            assert denied.status_code == 422
            response = await api.post(path + "/resolve", headers=headers, json=body)
            assert response.status_code == 200
            assert response.json()["resolved_by_user_id"] == _principal.user_id
    finally:
        get_settings.cache_clear()


async def test_a_live_worker_prevents_resolution_even_after_a_provider_timeout(session):
    _, _, claim, call_id, principal = await _pending(session)
    job = await session.get(ProcessingJob, claim.job_id)
    job.lease_expires_at = await task_service.database_time(session) + timedelta(minutes=1)
    await session.commit()
    command = await _command(session, call_id, principal)
    with pytest.raises(usage.UsageStateError, match="worker"):
        await usage.resolve(session, call_id, principal, command)
    await session.rollback()
    assert all(row.tokens_reserved == 30 for row in await _balances(session))
    assert await session.scalar(select(func.count()).select_from(ModelUsageResolution)) == 0


async def test_reported_usage_is_immutable_idempotent_and_fences_the_job(session):
    root_id, child_id, claim, call_id, principal = await _pending(session)
    command = await _command(session, call_id, principal)
    resolved = await usage.resolve(session, call_id, principal, command)
    replay = await usage.resolve(session, call_id, principal, command)
    assert resolved.id == replay.id and resolved.outcome == "reported_usage"
    assert resolved.receipt_snapshot_hash == command.expected_snapshot
    for row in await _balances(session):
        assert row.tokens_used == 13 and row.tokens_reserved == 0
        assert row.cost_accounted_usd_nanos == 1600 and row.cost_reserved_usd_nanos == 0
    for task_id in (root_id, child_id):
        task = await session.get(DurableTask, task_id, populate_existing=True)
        assert task.tokens_used == 13 and task.tokens_reserved == 0
    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    assert job.state == "failed" and job.lease_token > claim.lease_token
    changed = command.model_copy(update={"evidence_reference": "fixture/different"})
    with pytest.raises(usage.UsageStateError, match="immutable"):
        await usage.resolve(session, call_id, principal, changed)


async def test_changed_receipt_requires_reinspection(session):
    _, _, _, call_id, principal = await _pending(session)
    command = await _command(session, call_id, principal)
    row = await session.get(ModelCall, call_id)
    row.error_code = "new_information"
    await session.commit()
    with pytest.raises(usage.UsageStateError, match="changed since inspection"):
        await usage.resolve(session, call_id, principal, command)


async def test_confirmed_no_execution_releases_only_this_calls_reservation(session):
    _, child_id, claim, call_id, principal = await _pending(session)
    job = await session.get(ProcessingJob, claim.job_id)
    job.state = "running"
    job.lease_expires_at = await task_service.database_time(session) + timedelta(minutes=1)
    await session.commit()
    await model_budget.reserve(session, task_id=child_id, job_id=claim.job_id,
        lease_token=claim.lease_token, call_key="two", input_hash="h2", plan=await _plan())
    job.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    command = await _command(session, call_id, principal, "no_execution")
    await usage.resolve(session, call_id, principal, command)
    assert all(row.tokens_used == 0 and row.tokens_reserved == 30
               for row in await _balances(session))


async def test_conservative_resolution_after_cancel_never_reopens_task_or_caches_output(session):
    root_id, child_id, _, call_id, principal = await _pending(session)
    task = await session.get(DurableTask, root_id)
    await task_service.cancel(session, task_id=root_id, owner_user_id=task.owner_user_id)
    command = await _command(session, call_id, principal, "retain_ceiling")
    await usage.resolve(session, call_id, principal, command)
    assert all(row.tokens_used == 30 and row.tokens_reserved == 0
               for row in await _balances(session))
    for task_id in (root_id, child_id):
        stopped = await session.get(DurableTask, task_id, populate_existing=True)
        assert stopped.state == "cancelled" and stopped.cancel_requested
    row = await session.get(ModelCall, call_id, populate_existing=True)
    assert row.state == "reconciled" and row.result_text is None
    with pytest.raises(ModelBudgetUnavailable, match="late answer withheld"):
        await model_budget.settle(session, call_id, _result())
    assert all(row.tokens_used == 30 and row.cost_accounted_usd_nanos == 5000
               for row in await _balances(session))


async def test_late_overrun_is_charged_once_and_blocks_fresh_work_without_releasing_text(session):
    root_id, _, _, call_id, principal = await _pending(session)
    command = await _command(session, call_id, principal, "retain_ceiling")
    await usage.resolve(session, call_id, principal, command)
    overrun = _result(input_tokens=20, output_tokens=30)
    for result in (overrun, _result(), overrun):
        with pytest.raises(ModelBudgetUnavailable, match="late answer withheld"):
            await model_budget.settle(session, call_id, result)
    assert all(row.tokens_used == 50 and row.tokens_reserved == 0
               and row.cost_accounted_usd_nanos == 8000 for row in await _balances(session))
    task = await session.get(DurableTask, root_id, populate_existing=True)
    row = await session.get(ModelCall, call_id, populate_existing=True)
    assert task.state == "expired" and row.state == "usage_disputed"
    assert row.result_text is None
    observations = await usage.observations(session, call_id, principal)
    assert len(observations) == 2
    assert sum(item["tokens_added"] for item in observations) == 20
    assert {(item["input_tokens"], item["output_tokens"]) for item in observations} == {
        (20, 30), (10, 3),
    }
    page = await usage.observations(session, call_id, principal, limit=1)
    remainder = await usage.observations(session, call_id, principal, after_id=page[0]["id"])
    assert len(remainder) == 1 and remainder[0]["id"] != page[0]["id"]
    from app.services.model_allowance import legacy_gap
    scopes = set((await session.execute(select(ModelAllowance.scope_key))).scalars())
    assert await legacy_gap(
        session, await task_service.database_time(session), scopes, root_task_id=root_id)


async def test_provider_usage_disagreeing_with_a_no_execution_attestation_is_not_ignored(session):
    _, _, _, call_id, principal = await _pending(session)
    command = await _command(session, call_id, principal, "no_execution")
    resolution = await usage.resolve(session, call_id, principal, command)
    with pytest.raises(ModelBudgetUnavailable):
        await model_budget.settle(session, call_id, _result())
    row = await session.get(ModelCall, call_id, populate_existing=True)
    assert row.state == "usage_disputed" and row.accounted_tokens == 13
    assert resolution.tokens_accounted == 0  # Original operator attestation remains inspectable.
    assert all(row.tokens_used == 13 for row in await _balances(session))


async def test_reconciliation_does_not_guess_legacy_owners_or_repair_broken_links(session):
    _, _, _, call_id, principal = await _pending(session)
    binding = (await session.execute(select(ModelCallAllowance).where(
        ModelCallAllowance.call_id == call_id,
    ).limit(1))).scalar_one()
    await session.delete(binding)
    await session.commit()
    command = await _command(session, call_id, principal)
    with pytest.raises(usage.UsageStateError, match="reconciliation"):
        await usage.resolve(session, call_id, principal, command)
    await session.rollback()
    row = await session.get(ModelCall, call_id)
    row.allowance_status, row.allowance_scope_hash = "unassigned", None
    await session.commit()
    command = await _command(session, call_id, principal)
    with pytest.raises(usage.UsageStateError, match="original usage allocation"):
        await usage.resolve(session, call_id, principal, command)
    await session.rollback()
    assert all(row.tokens_reserved == 30 for row in await _balances(session))


async def test_recorded_provider_usage_cannot_be_replaced_with_zero(session):
    _, _, _, call_id, principal = await _pending(session)
    row = await session.get(ModelCall, call_id)
    row.actual_input_tokens, row.actual_output_tokens = 10, 3
    await session.commit()
    command = await _command(session, call_id, principal, "no_execution")
    with pytest.raises(usage.UsageStateError, match="contradicts"):
        await usage.resolve(session, call_id, principal, command)


async def test_provider_and_operator_cannot_both_spend_the_reservation(session):
    _, _, _, call_id, principal = await _pending(session)
    command = await _command(session, call_id, principal)
    await session.commit()
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def provider():
        async with maker() as other:
            try:
                await model_budget.settle(other, call_id, _result())
            except ModelBudgetUnavailable:
                pass  # Operator closed the uncertainty first; output is withheld.

    async def operator():
        async with maker() as other:
            try:
                await usage.resolve(other, call_id, principal, command)
            except usage.UsageStateError:
                pass  # A settled provider receipt wins over stale operator evidence.

    await asyncio.wait_for(asyncio.gather(provider(), operator()), timeout=10)
    assert all(row.tokens_used == 13 and row.tokens_reserved == 0
               for row in await _balances(session))


async def test_manual_reported_overrun_records_full_usage_and_expires_the_task(session):
    root_id, _, _, call_id, principal = await _pending(session)
    command = await _command(session, call_id, principal, input_tokens=15, output_tokens=25)
    await usage.resolve(session, call_id, principal, command)
    task = await session.get(DurableTask, root_id, populate_existing=True)
    assert task.state == "expired"
    assert all(row.tokens_used == 40 and row.cost_accounted_usd_nanos == 6500
               for row in await _balances(session))


async def test_invalid_late_usage_does_not_erase_an_operator_decision(session):
    _, _, _, call_id, principal = await _pending(session)
    command = await _command(session, call_id, principal, "retain_ceiling")
    await usage.resolve(session, call_id, principal, command)
    with pytest.raises(ModelBudgetUnavailable, match="resolution retained"):
        await model_budget.settle(session, call_id, replace(_result(), input_tokens=None))
    await session.rollback()
    row = await session.get(ModelCall, call_id, populate_existing=True)
    assert row.state == "reconciled" and row.accounted_tokens == 30


async def test_unknown_late_usage_after_zero_restores_conservative_accounting(session):
    _, _, _, call_id, principal = await _pending(session)
    command = await _command(session, call_id, principal, "no_execution")
    await usage.resolve(session, call_id, principal, command)
    with pytest.raises(ModelBudgetUnavailable):
        await model_budget.settle(session, call_id, replace(_result(), input_tokens=None))
    row = await session.get(ModelCall, call_id, populate_existing=True)
    assert row.state == "usage_disputed" and row.accounted_tokens == 30
    assert row.error_code == "late_usage_unavailable"
    observations = await usage.observations(session, call_id, principal)
    assert observations[0]["input_tokens"] is None
    assert observations[0]["tokens_added"] == 30
    assert all(row.tokens_used == 30 and row.cost_accounted_usd_nanos == 5000
               for row in await _balances(session))


async def test_partial_recorded_usage_accepts_only_matching_reported_values(session):
    _, _, _, call_id, principal = await _pending(session)
    row = await session.get(ModelCall, call_id)
    row.actual_input_tokens = 10
    await session.commit()
    command = await _command(session, call_id, principal)
    await usage.resolve(session, call_id, principal, command)
    assert all(row.tokens_used == 13 for row in await _balances(session))


async def test_late_provider_failure_after_zero_keeps_uncertainty_visible(session):
    _, _, _, call_id, principal = await _pending(session)
    command = await _command(session, call_id, principal, "no_execution")
    await usage.resolve(session, call_id, principal, command)
    await model_budget.uncertain(session, call_id, error_code="provider_outcome_unknown")
    row = await session.get(ModelCall, call_id, populate_existing=True)
    assert row.state == "usage_disputed" and row.accounted_tokens == 30
    assert all(row.tokens_used == 30 and row.tokens_reserved == 0
               for row in await _balances(session))


async def test_reconciliation_keeps_original_day_and_owner_allocation(session, monkeypatch):
    _, _, claim, call_id, principal = await _pending(session)
    originals = {(row.scope_key, row.period_start) for row in await _balances(session)}
    job = await session.get(ProcessingJob, claim.job_id)
    message = await session.get(AgentMessage, job.message_id)
    actor = await session.get(AgentIdentity, message.recipient_agent_id)
    new_owner = User(auth_subject="new_professional_owner", display_name="New owner")
    session.add(new_owner)
    await session.flush()
    actor.owner_user_id = new_owner.id
    await session.commit()
    tomorrow = await task_service.database_time(session) + timedelta(days=1)

    async def clock(_session):
        return tomorrow

    monkeypatch.setattr(task_service, "database_time", clock)
    command = await _command(session, call_id, principal)
    await usage.resolve(session, call_id, principal, command)
    balances = await _balances(session)
    assert {(row.scope_key, row.period_start) for row in balances} == originals
    assert all(row.tokens_used == 13 and row.tokens_reserved == 0 for row in balances)


async def test_damaged_reservation_counters_are_not_released_or_repaired_by_guessing(session):
    _, child_id, _, call_id, principal = await _pending(session)
    child = await session.get(DurableTask, child_id)
    child.tokens_reserved = 0
    await session.commit()
    command = await _command(session, call_id, principal)
    with pytest.raises(usage.UsageStateError, match="counters need investigation"):
        await usage.resolve(session, call_id, principal, command)
    await session.rollback()
    assert all(row.tokens_reserved == 30 for row in await _balances(session))
    assert await session.scalar(select(func.count()).select_from(ModelUsageResolution)) == 0


async def test_a_released_call_does_not_block_reconciling_its_neighbours(session):
    """A provider rejection (rate limit, bad request) releases its call as
    `no_execution`. Every ledger check walks the calls sharing the task tree and
    the day's allowance rows, so that receipt must count as nothing instead of
    stopping the operator from resolving a later uncertain call."""
    root, child, claim = await _work(session)
    released = await model_budget.reserve(
        session, task_id=child.id, job_id=claim.job_id, lease_token=claim.lease_token,
        call_key="rejected", input_hash="h0", plan=await _plan())
    await model_budget.release_unexecuted(
        session, released.id, error_code="provider_rate_limited")
    pending = await model_budget.reserve(
        session, task_id=child.id, job_id=claim.job_id, lease_token=claim.lease_token,
        call_key="one", input_hash="h", plan=await _plan())
    await model_budget.uncertain(session, pending.id, error_code="provider_outcome_unknown")
    operator = User(auth_subject="usage_operator", display_name="Operational reviewer")
    session.add(operator)
    job = await session.get(ProcessingJob, claim.job_id)
    job.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    principal = Principal(operator.id, operator.auth_subject, is_operator=True)
    states = {r.id: r.state for r in (await session.execute(select(ModelCall))).scalars()}
    assert states == {released.id: "no_execution", pending.id: "uncertain"}

    command = await _command(session, pending.id, principal)
    resolved = await usage.resolve(session, pending.id, principal, command)
    assert resolved.outcome == "reported_usage"
    for row in await _balances(session):
        assert row.tokens_used == 13 and row.tokens_reserved == 0
    untouched = await session.get(ModelCall, released.id, populate_existing=True)
    assert untouched.state == "no_execution" and untouched.accounted_tokens == 0


async def test_a_released_call_with_recorded_usage_still_needs_investigation(session):
    from app.services import model_allocation

    _, child, claim = await _work(session)
    released = await model_budget.reserve(
        session, task_id=child.id, job_id=claim.job_id, lease_token=claim.lease_token,
        call_key="rejected", input_hash="h0", plan=await _plan())
    await model_budget.release_unexecuted(
        session, released.id, error_code="provider_rate_limited")
    receipt = await session.get(ModelCall, released.id, populate_existing=True)
    assert model_allocation._charges(receipt) == (0, 0, 0, 0)
    receipt.accounted_tokens = 5
    with pytest.raises(usage.UsageStateError, match="conflicting accounted amounts"):
        model_allocation._charges(receipt)
    await session.rollback()
