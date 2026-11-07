"""Reviewed synthetic usage conflicts never release answers or rewrite history."""

import asyncio
import json
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.db.session import get_session
from app.llm.base import ModelBudgetUnavailable
from app.main import create_app
from app.models.durable import (
    DurableTask,
    ModelAllowance,
    ModelCall,
    ModelUsageDisputeDecision,
    ModelUsageObservation,
    ModelUsageResolution,
    ProcessingJob,
)
from app.services import model_budget, task_service
from app.services import model_reconciliation as usage
from app.services import model_usage_dispute as dispute
from app.workers import processor
from tests.conftest import auth_headers, requires_pg
from tests.test_model_budget import _result
from tests.test_model_reconciliation import _command, _pending

pytestmark = requires_pg


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def balances(session):
    return list(
        (
            await session.execute(
                select(ModelAllowance).execution_options(
                    populate_existing=True,
                )
            )
        ).scalars()
    )


async def disputed(session, *, original="no_execution", result=None):
    root_id, child_id, claim, call_id, principal = await _pending(session)
    body = await _command(session, call_id, principal, original)
    resolution = await usage.resolve(session, call_id, principal, body)
    resolution_id = resolution.id
    with pytest.raises(ModelBudgetUnavailable):
        await model_budget.settle(session, call_id, result or _result())
    assert (await session.get(ModelCall, call_id, populate_existing=True)).state == "usage_disputed"
    return root_id, child_id, claim, call_id, principal, resolution_id


async def command(
    session,
    call_id,
    principal,
    *,
    outcome="reported_usage",
    operation="review-one",
    input_tokens=10,
    output_tokens=3,
):
    snapshot = await dispute.inspect(session, call_id, principal)
    return dispute.DisputeCommand(
        client_operation_id=operation,
        expected_snapshot=snapshot["snapshot"],
        evidence_reference="fixture/reviewed-provider-conflict",
        evidence_sha256="a" * 64,
        outcome=outcome,
        input_tokens=input_tokens if outcome == "reported_usage" else None,
        output_tokens=output_tokens if outcome == "reported_usage" else None,
    )


async def test_review_is_a_new_audited_decision_and_preserves_the_original(session):
    root_id, _, claim, call_id, principal, resolution_id = await disputed(session)
    body = await command(session, call_id, principal)
    record = await dispute.review(session, call_id, principal, body)
    original = await session.get(ModelUsageResolution, resolution_id, populate_existing=True)
    assert original.outcome == "no_execution" and original.tokens_accounted == 0
    assert record.revision == 1 and record.resolution_id == resolution_id
    assert record.actor_user_id == principal.user_id and record.outcome == "reported_usage"
    assert record.tokens_covered == 13 and record.cost_covered_usd_nanos == 1600
    before, result = json.loads(record.before_snapshot), json.loads(record.result_snapshot)
    assert usage._hash(before) == record.before_hash == body.expected_snapshot
    assert usage._hash(result) == record.result_hash and result["grants_execution"] is False
    assert before["observations"]["count"] == await count(session, ModelUsageObservation) == 1
    assert all(
        row.tokens_used == 13 and row.tokens_reserved == 0 for row in await balances(session)
    )
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    assert receipt.state == "reconciled" and receipt.allowance_status == "bound"
    assert receipt.result_text is None and receipt.result_hash is None
    assert receipt.usage_source == "operator_attestation"
    assert (await session.get(ProcessingJob, claim.job_id)).state == "failed"
    assert await processor.claim_job(session, claim.job_id) is None
    assert (await session.get(DurableTask, root_id)).tokens_used == 13


async def test_repeated_accepted_usage_neither_reopens_the_dispute_nor_charges_twice(session):
    _, _, _, call_id, principal, _ = await disputed(session)
    body = await command(session, call_id, principal)
    await dispute.review(session, call_id, principal, body)
    for _ in range(2):
        with pytest.raises(ModelBudgetUnavailable, match="late answer withheld"):
            await model_budget.settle(session, call_id, _result())
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    assert receipt.state == "reconciled" and receipt.allowance_status == "bound"
    assert all(row.tokens_used == 13 for row in await balances(session))
    assert await count(session, ModelUsageObservation) == 1


async def test_reviewed_overrun_stays_accounted_and_new_usage_reopens_a_new_revision(session):
    overrun = _result(input_tokens=20, output_tokens=30)
    root_id, _, _, call_id, principal, _ = await disputed(
        session,
        original="retain_ceiling",
        result=overrun,
    )
    body = await command(session, call_id, principal, input_tokens=20, output_tokens=30)
    first = await dispute.review(session, call_id, principal, body)
    first_id = first.id
    with pytest.raises(ModelBudgetUnavailable):
        await model_budget.settle(session, call_id, overrun)
    assert (await session.get(ModelCall, call_id, populate_existing=True)).state == "reconciled"
    assert (await session.get(DurableTask, root_id, populate_existing=True)).state == "expired"
    larger = _result(input_tokens=25, output_tokens=40)
    with pytest.raises(ModelBudgetUnavailable):
        await model_budget.settle(session, call_id, larger)
    assert (await session.get(ModelCall, call_id, populate_existing=True)).state == "usage_disputed"
    assert all(
        row.tokens_used == 65 and row.cost_accounted_usd_nanos == 10500
        for row in await balances(session)
    )
    again = await command(
        session, call_id, principal, operation="review-two", input_tokens=25, output_tokens=40
    )
    second = await dispute.review(session, call_id, principal, again)
    assert second.revision == 2 and second.id != first_id
    page = await dispute.history(session, call_id, principal, limit=1)
    rest = await dispute.history(session, call_id, principal, after_revision=page[0]["revision"])
    assert [row["revision"] for row in [*page, *rest]] == [1, 2]
    assert all(row.tokens_used == 65 for row in await balances(session))


async def test_a_lower_reviewed_report_does_not_refund_existing_accounted_usage(session):
    _, _, _, call_id, principal, _ = await disputed(session)
    body = await command(session, call_id, principal, input_tokens=1, output_tokens=0)
    record = await dispute.review(session, call_id, principal, body)
    assert record.tokens_covered == 13 and record.reported_input_tokens == 1
    assert all(
        row.tokens_used == 13 and row.cost_accounted_usd_nanos == 1600
        for row in await balances(session)
    )
    with pytest.raises(ModelBudgetUnavailable):
        await model_budget.settle(session, call_id, _result())
    assert (await session.get(ModelCall, call_id, populate_existing=True)).state == "usage_disputed"
    assert all(row.tokens_used == 13 for row in await balances(session))


async def test_conservative_review_keeps_the_ceiling_without_claiming_actual_usage(session):
    _, _, _, call_id, principal = await _pending(session)
    original = await _command(session, call_id, principal, "no_execution")
    await usage.resolve(session, call_id, principal, original)
    await model_budget.uncertain(session, call_id, error_code="fixture_unknown_late_usage")
    assert (await session.get(ModelCall, call_id)).state == "usage_disputed"
    body = await command(session, call_id, principal, outcome="retain_ceiling")
    await dispute.review(session, call_id, principal, body)
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    assert receipt.actual_input_tokens is None and receipt.actual_output_tokens is None
    assert receipt.accounted_tokens == 30 and receipt.state == "reconciled"
    await model_budget.uncertain(session, call_id, error_code="fixture_unknown_again")
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    assert receipt.state == "reconciled" and receipt.accounted_tokens == 30
    assert all(
        row.tokens_used == 30 and row.tokens_reserved == 0 for row in await balances(session)
    )


async def test_exact_and_concurrent_reviews_return_one_decision(session):
    _, _, _, call_id, principal, _ = await disputed(session)
    body = await command(session, call_id, principal)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def run():
        async with maker() as other:
            return (await dispute.review(other, call_id, principal, body)).id

    first, second = await asyncio.wait_for(asyncio.gather(run(), run()), timeout=15)
    assert first == second and await count(session, ModelUsageDisputeDecision) == 1
    assert all(row.tokens_used == 13 for row in await balances(session))
    with pytest.raises(usage.UsageStateError, match="differs"):
        await dispute.review(
            session,
            call_id,
            principal,
            body.model_copy(
                update={
                    "evidence_reference": "fixture/different-review",
                }
            ),
        )


@pytest.mark.parametrize("changed", ["usage", "quota"])
async def test_changed_inspection_requires_a_fresh_operator_review(session, changed):
    _, _, _, call_id, principal, _ = await disputed(session)
    body = await command(session, call_id, principal)
    if changed == "usage":
        with pytest.raises(ModelBudgetUnavailable):
            await model_budget.settle(session, call_id, _result(input_tokens=15, output_tokens=4))
    else:
        row = (await balances(session))[0]
        row.tokens_used += 1
        await session.commit()
    with pytest.raises(usage.UsageStateError, match="changed since dispute inspection"):
        await dispute.review(session, call_id, principal, body)
    assert await count(session, ModelUsageDisputeDecision) == 0


async def test_a_live_worker_blocks_dispute_closure(session):
    _, _, claim, call_id, principal, _ = await disputed(session)
    job = await session.get(ProcessingJob, claim.job_id)
    job.state = "running"
    job.lease_expires_at = await task_service.database_time(session) + timedelta(minutes=1)
    await session.commit()
    body = await command(session, call_id, principal)
    with pytest.raises(usage.UsageStateError, match="worker"):
        await dispute.review(session, call_id, principal, body)
    assert await count(session, ModelUsageDisputeDecision) == 0


async def test_commit_failure_keeps_the_dispute_and_rolls_back_extra_accounting(
    session, monkeypatch
):
    root_id, _, _, call_id, principal, _ = await disputed(session)
    body = await command(session, call_id, principal, input_tokens=20, output_tokens=30)

    async def crash():
        await session.flush()
        raise RuntimeError("synthetic dispute commit failure")

    monkeypatch.setattr(session, "commit", crash)
    with pytest.raises(RuntimeError, match="synthetic dispute"):
        await dispute.review(session, call_id, principal, body)
    receipt = await session.get(ModelCall, call_id)
    assert receipt.state == "usage_disputed" and receipt.accounted_tokens == 13
    assert (await session.get(DurableTask, root_id)).state != "expired"
    assert all(row.tokens_used == 13 for row in await balances(session))
    assert await count(session, ModelUsageDisputeDecision) == 0


@pytest.mark.parametrize("control", ["cancel", "pause"])
async def test_dispute_closure_preserves_owner_controls(session, control):
    root_id, child_id, claim, call_id, principal, _ = await disputed(session)
    root = await session.get(DurableTask, root_id)
    await getattr(task_service, control)(session, task_id=root_id, owner_user_id=root.owner_user_id)
    body = await command(session, call_id, principal)
    await dispute.review(session, call_id, principal, body)
    for identity in (root_id, child_id):
        assert (await session.get(DurableTask, identity, populate_existing=True)).state == (
            "cancelled" if control == "cancel" else "paused"
        )
    assert await processor.claim_job(session, claim.job_id) is None


async def test_a_corrupt_review_never_discards_new_paid_usage(session):
    _, _, _, call_id, principal, _ = await disputed(session)
    body = await command(session, call_id, principal)
    record = await dispute.review(session, call_id, principal, body)
    record.result_snapshot = "{}"
    await session.commit()
    with pytest.raises(ModelBudgetUnavailable):
        await model_budget.settle(session, call_id, _result(input_tokens=15, output_tokens=4))
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    assert receipt.state == "usage_disputed" and receipt.allowance_status == "disputed"
    assert receipt.error_code == "usage_dispute_decision_invalid"
    assert receipt.accounted_tokens == 19
    assert all(row.tokens_used == 19 for row in await balances(session))
    assert await count(session, ModelUsageObservation) == 2


@pytest.mark.parametrize("source", ["receipt", "resolution"])
async def test_consistently_rehashed_foreign_source_is_not_an_accepted_baseline(session, source):
    _, _, _, call_id, principal, _ = await disputed(session)
    body = await command(session, call_id, principal)
    record = await dispute.review(session, call_id, principal, body)
    before = json.loads(record.before_snapshot)
    if source == "receipt":
        before["source"]["receipt"]["id"] = "f" * 32
    else:
        before["resolution"]["id"] = "f" * 32
    record.before_snapshot = json.dumps(before)
    record.before_hash = usage._hash(before)
    await session.commit()
    with pytest.raises(ModelBudgetUnavailable):
        await model_budget.settle(session, call_id, _result())
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    assert (
        receipt.state == "usage_disputed" and receipt.error_code == "usage_dispute_decision_invalid"
    )
    assert all(row.tokens_used == 13 for row in await balances(session))


async def test_reviewed_paid_execution_cannot_reuse_an_old_no_execution_retry_permission(session):
    _, child_id, claim, call_id, principal, _ = await disputed(session)
    body = await command(session, call_id, principal)
    await dispute.review(session, call_id, principal, body)
    # Fault-inject an old queue wake becoming runnable; the financial history
    # still cannot authorise repeating the paid call under its old identity.
    job = await session.get(ProcessingJob, claim.job_id)
    job.state = "queued"
    child = await session.get(DurableTask, child_id)
    child.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    restarted = await processor.claim_job(session, claim.job_id)
    assert restarted is not None
    with pytest.raises(ModelBudgetUnavailable, match="prior model attempt"):
        await model_budget.cached_result(
            session,
            task_id=child_id,
            job_id=claim.job_id,
            lease_token=restarted.lease_token,
            call_key="one",
            input_hash="h",
        )
    assert await count(session, ModelCall) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"outcome": "reported_usage", "input_tokens": None},
        {"input_tokens": True},
        {"input_tokens": 0},
        {"outcome": "retain_ceiling", "input_tokens": 10, "output_tokens": 3},
        {"evidence_reference": " "},
        {"client_operation_id": " "},
        {"evidence_sha256": "invalid"},
        {"tokens_covered": 0},
    ],
)
def test_dispute_commands_require_explicit_evidence_and_accept_no_counter_overrides(change):
    data = dict(
        client_operation_id="review-one",
        expected_snapshot="b" * 64,
        evidence_reference="fixture/provider-conflict",
        evidence_sha256="a" * 64,
        outcome="reported_usage",
        input_tokens=10,
        output_tokens=3,
    )
    with pytest.raises(ValidationError):
        dispute.DisputeCommand(**{**data, **change})


async def test_operator_api_excludes_private_answers_and_returns_current_hold_state(
    session, monkeypatch
):
    _, _, _, call_id, principal, _ = await disputed(session)
    receipt = await session.get(ModelCall, call_id)
    receipt.result_text = "Private synthetic answer must never appear in operations"
    await session.commit()
    monkeypatch.setenv("OPERATOR_SUBJECTS", principal.auth_subject)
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
            ordinary, headers = (
                auth_headers("ordinary_dispute_user"),
                auth_headers(principal.auth_subject),
            )
            assert (await api.get(path + "/dispute")).status_code == 401
            assert (await api.get(path + "/dispute", headers=ordinary)).status_code == 404
            inspected = await api.get(path + "/dispute", headers=headers)
            assert inspected.status_code == 200
            assert "Private synthetic" not in inspected.text and "result_text" not in inspected.text
            body = dict(
                client_operation_id="api-review",
                expected_snapshot=inspected.json()["snapshot"],
                evidence_reference="fixture/api-review",
                evidence_sha256="a" * 64,
                outcome="reported_usage",
                input_tokens=10,
                output_tokens=3,
            )
            assert (
                await api.post(path + "/dispute", json=body, headers=ordinary)
            ).status_code == 404
            response = await api.post(path + "/dispute", json=body, headers=headers)
            assert response.status_code == 200 and response.json()["current_state"] == "reconciled"
            assert response.json()["decision"]["actor_user_id"] == principal.user_id
            assert "Private synthetic" not in response.text
            with pytest.raises(ModelBudgetUnavailable):
                await model_budget.settle(
                    session, call_id, _result(input_tokens=15, output_tokens=4)
                )
            replayed = await api.post(path + "/dispute", json=body, headers=headers)
            assert replayed.status_code == 200
            assert replayed.json()["decision"]["id"] == response.json()["decision"]["id"]
            assert replayed.json()["current_state"] == "usage_disputed"
            assert replayed.json()["allocation_state"] == "disputed"
            history = await api.get(path + "/dispute-history?limit=1", headers=headers)
            assert history.status_code == 200 and len(history.json()["decisions"]) == 1
            assert (await api.get(path + "/dispute-history", headers=ordinary)).status_code == 404
    finally:
        get_settings.cache_clear()
