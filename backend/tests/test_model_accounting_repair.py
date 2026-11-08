"""Accounting repairs preserve authority, uncertain capacity and exact audit evidence."""

import asyncio
import json
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.db.session import get_session
from app.main import create_app
from app.models.durable import (
    DurableTask,
    ModelAccountingRepair,
    ModelAllowance,
    ModelCall,
    ModelCallAllowance,
    ProcessingJob,
)
from app.services import model_accounting_repair as repair
from app.services import model_allowance, model_budget, task_service
from app.services import model_reconciliation as usage
from app.workers import processor
from tests.conftest import auth_headers, requires_pg
from tests.test_model_budget import _plan, _result
from tests.test_model_reconciliation import _pending

pytestmark = requires_pg


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def setup(session, *, settled=False, zero=True):
    root_id, child_id, claim, call_id, principal = await _pending(session)
    if settled:
        await model_budget.settle(session, call_id, _result())
    scopes = list(
        (
            await session.execute(
                select(ModelAllowance.scope_key).order_by(
                    ModelAllowance.scope_key,
                )
            )
        ).scalars()
    )
    await session.execute(delete(ModelCallAllowance).where(ModelCallAllowance.call_id == call_id))
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    receipt.allowance_status = "unassigned"
    receipt.error_code = "allowance_binding_invalid"
    if zero:
        for identity in (root_id, child_id):
            task = await session.get(DurableTask, identity)
            for name in repair.BALANCES:
                setattr(task, name, 0)
        for row in (await session.execute(select(ModelAllowance))).scalars():
            for name in repair.BALANCES:
                setattr(row, name, 0)
    await session.commit()
    return root_id, child_id, claim, call_id, principal, scopes


async def command(session, call_id, principal, scopes, *, operation="repair-one"):
    preview = await repair.preview(
        session, call_id, principal, repair.ScopeCommand(original_scopes=scopes)
    )
    return repair.RepairCommand(
        original_scopes=scopes,
        client_operation_id=operation,
        expected_snapshot=preview["snapshot"],
        evidence_reference="fixture/accounting-investigation",
        evidence_sha256="a" * 64,
    )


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


@pytest.mark.parametrize("settled", [False, True])
async def test_preview_is_read_only_and_repair_restores_bindings_and_minimum_balances(
    session, settled
):
    root_id, child_id, claim, call_id, principal, scopes = await setup(session, settled=settled)
    body = await command(session, call_id, principal, scopes)
    assert await count(session, ModelCallAllowance) == 0
    assert all(row.tokens_used == row.tokens_reserved == 0 for row in await balances(session))
    record = await repair.repair(session, call_id, principal, body)
    assert record.actor_user_id == principal.user_id
    before, result = json.loads(record.before_snapshot), json.loads(record.result_snapshot)
    assert usage._hash(before) == record.before_hash == body.expected_snapshot
    assert usage._hash(result) == record.result_hash and result["grants_execution"] is False
    assert len(result["bindings"]) == await count(session, ModelCallAllowance) == 3
    for row in await balances(session):
        assert row.tokens_used == (13 if settled else 0)
        assert row.tokens_reserved == (0 if settled else 30)
        assert row.cost_accounted_usd_nanos == (1600 if settled else 0)
        assert row.cost_reserved_usd_nanos == (0 if settled else 5000)
    for identity in (root_id, child_id):
        task = await session.get(DurableTask, identity, populate_existing=True)
        assert task.tokens_used == (13 if settled else 0)
        assert task.tokens_reserved == (0 if settled else 30)
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    assert receipt.state == ("settled" if settled else "uncertain")
    assert receipt.allowance_status == ("bound" if settled else "disputed")
    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    assert job.state == "failed" and job.lease_token == claim.lease_token + 1
    assert await processor.claim_job(session, claim.job_id) is None


async def test_uncertain_repair_remains_blocked_until_a_separate_usage_decision(session):
    root_id, _, claim, call_id, principal, scopes = await setup(session)
    body = await command(session, call_id, principal, scopes)
    await repair.repair(session, call_id, principal, body)
    assert await model_allowance.legacy_gap(
        session, await task_service.database_time(session), set(scopes),
        root_task_id=root_id)
    inspected = await usage.inspect(session, call_id, principal)
    resolution = usage.ResolutionCommand(
        expected_snapshot=inspected["snapshot"],
        outcome="no_execution",
        evidence_reference="fixture/provider-no-execution",
        evidence_sha256="b" * 64,
    )
    await usage.resolve(session, call_id, principal, resolution)
    assert all(row.tokens_used == row.tokens_reserved == 0 for row in await balances(session))
    assert not await model_allowance.legacy_gap(
        session, await task_service.database_time(session), set(scopes),
        root_task_id=root_id)
    assert await processor.claim_job(session, claim.job_id) is None
    await repair.repair(session, call_id, principal, body)
    assert all(row.tokens_used == row.tokens_reserved == 0 for row in await balances(session))


async def test_higher_balances_are_never_refunded_or_used_to_enlarge_task_limits(session):
    root_id, _, _, call_id, principal, scopes = await setup(session)
    root = await session.get(DurableTask, root_id)
    max_tokens, max_cost = root.max_tokens, root.max_cost_usd_nanos
    root.tokens_reserved = 100
    for row in await balances(session):
        row.tokens_reserved = 100
    await session.commit()
    body = await command(session, call_id, principal, scopes)
    await repair.repair(session, call_id, principal, body)
    assert all(row.tokens_reserved == 100 for row in await balances(session))
    root = await session.get(DurableTask, root_id, populate_existing=True)
    assert root.tokens_reserved == 100 and root.max_tokens == max_tokens
    assert root.max_cost_usd_nanos == max_cost


async def test_multiple_receipts_are_counted_once_before_any_capacity_can_be_released(session):
    root_id, child_id, claim, call_id, principal = await _pending(session)
    job = await session.get(ProcessingJob, claim.job_id)
    job.lease_expires_at = await task_service.database_time(session) + timedelta(minutes=1)
    await session.commit()
    other = await model_budget.reserve(
        session,
        task_id=child_id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
        call_key="second",
        input_hash="second",
        plan=await _plan(),
    )
    await model_budget.uncertain(session, other.id, error_code="fixture_unknown")
    scopes = list((await session.execute(select(ModelAllowance.scope_key))).scalars())
    await session.execute(delete(ModelCallAllowance).where(ModelCallAllowance.call_id == call_id))
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    receipt.allowance_status = "unassigned"
    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    job.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    for identity in (root_id, child_id):
        task = await session.get(DurableTask, identity)
        task.tokens_reserved = task.cost_reserved_usd_nanos = 0
    for row in await balances(session):
        row.tokens_reserved = row.cost_reserved_usd_nanos = 0
    await session.commit()
    body = await command(session, call_id, principal, scopes)
    await repair.repair(session, call_id, principal, body)
    assert all(row.tokens_reserved == 60 for row in await balances(session))
    inspected = await usage.inspect(session, call_id, principal)
    await usage.resolve(
        session,
        call_id,
        principal,
        usage.ResolutionCommand(
            expected_snapshot=inspected["snapshot"],
            outcome="no_execution",
            evidence_reference="fixture/no-first-execution",
            evidence_sha256="b" * 64,
        ),
    )
    assert all(row.tokens_reserved == 30 for row in await balances(session))


async def test_exact_and_concurrent_retries_keep_one_audited_repair(session):
    _, _, _, call_id, principal, scopes = await setup(session)
    body = await command(session, call_id, principal, scopes)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def perform():
        async with maker() as other:
            return (await repair.repair(other, call_id, principal, body)).id

    first, second = await asyncio.wait_for(asyncio.gather(perform(), perform()), timeout=15)
    assert first == second and await count(session, ModelAccountingRepair) == 1
    assert all(row.tokens_reserved == 30 for row in await balances(session))
    with pytest.raises(usage.UsageStateError, match="differs"):
        await repair.repair(
            session,
            call_id,
            principal,
            body.model_copy(
                update={
                    "evidence_reference": "fixture/changed-evidence",
                }
            ),
        )


@pytest.mark.parametrize("change", ["counter", "job", "source"])
async def test_changed_preview_cannot_authorise_a_later_repair(session, change):
    root_id, _, claim, call_id, principal, scopes = await setup(session)
    body = await command(session, call_id, principal, scopes)
    if change == "counter":
        task = await session.get(DurableTask, root_id)
        task.tokens_reserved = 1
    elif change == "job":
        job = await session.get(ProcessingJob, claim.job_id)
        job.lease_token += 1
    else:
        receipt = await session.get(ModelCall, call_id)
        receipt.error_code = "changed_source"
    await session.commit()
    with pytest.raises(usage.UsageStateError, match="changed since preview"):
        await repair.repair(session, call_id, principal, body)
    assert (
        await count(session, ModelAccountingRepair) == await count(session, ModelCallAllowance) == 0
    )


@pytest.mark.parametrize("damage", ["missing_hash", "wrong_scopes", "missing_row", "wrong_link"])
async def test_unproven_or_unexpected_bindings_require_investigation(session, damage):
    _, _, _, call_id, principal, scopes = await setup(session)
    receipt = await session.get(ModelCall, call_id)
    if damage == "missing_hash":
        receipt.allowance_scope_hash = None
    elif damage == "wrong_scopes":
        scopes[-1] = "user:" + "a" * 32
    elif damage == "missing_row":
        row = (await balances(session))[0]
        await session.delete(row)
    else:
        other = ModelAllowance(
            scope_key="user:" + "b" * 32,
            period_start=receipt.created_at.date(),
            max_tokens=100,
            max_cost_usd_nanos=10000,
        )
        session.add(other)
        await session.flush()
        session.add(ModelCallAllowance(call_id=call_id, allowance_id=other.id))
    await session.commit()
    with pytest.raises(usage.UsageStateError):
        await command(session, call_id, principal, scopes)
    assert await count(session, ModelAccountingRepair) == 0


async def test_live_worker_cannot_be_repaired_from_an_expired_preview(session):
    _, _, claim, call_id, principal, scopes = await setup(session)
    body = await command(session, call_id, principal, scopes)
    job = await session.get(ProcessingJob, claim.job_id)
    job.lease_expires_at = await task_service.database_time(session) + timedelta(minutes=1)
    await session.commit()
    with pytest.raises(usage.UsageStateError, match="worker"):
        await repair.repair(session, call_id, principal, body)
    assert await count(session, ModelCallAllowance) == 0


async def test_a_failure_rolls_back_links_counters_job_fence_and_audit(session, monkeypatch):
    _, _, claim, call_id, principal, scopes = await setup(session)
    body = await command(session, call_id, principal, scopes)

    async def crash():
        await session.flush()
        raise RuntimeError("synthetic accounting repair failure")

    monkeypatch.setattr(session, "commit", crash)
    with pytest.raises(RuntimeError, match="synthetic accounting"):
        await repair.repair(session, call_id, principal, body)
    assert (
        await count(session, ModelCallAllowance) == await count(session, ModelAccountingRepair) == 0
    )
    assert all(row.tokens_reserved == 0 for row in await balances(session))
    assert (await session.get(ProcessingJob, claim.job_id)).lease_token == claim.lease_token


@pytest.mark.parametrize("control", ["pause", "cancel"])
async def test_cancellation_and_pauses_are_not_undone_by_counter_repair(session, control):
    root_id, child_id, _, call_id, principal, scopes = await setup(session)
    root = await session.get(DurableTask, root_id)
    await getattr(task_service, control)(session, task_id=root_id, owner_user_id=root.owner_user_id)
    body = await command(session, call_id, principal, scopes)
    await repair.repair(session, call_id, principal, body)
    for identity in (root_id, child_id):
        task = await session.get(DurableTask, identity, populate_existing=True)
        assert task.state == ("paused" if control == "pause" else "cancelled")
        assert task.cancel_requested == (control == "cancel")


@pytest.mark.parametrize("field", ["before_snapshot", "result_snapshot"])
async def test_changed_audit_snapshots_cannot_be_replayed(session, field):
    _, _, _, call_id, principal, scopes = await setup(session)
    body = await command(session, call_id, principal, scopes)
    record = await repair.repair(session, call_id, principal, body)
    setattr(record, field, "{}")
    await session.commit()
    with pytest.raises(usage.UsageStateError, match="investigation"):
        await repair.repair(session, call_id, principal, body)
    assert all(row.tokens_reserved == 30 for row in await balances(session))


@pytest.mark.parametrize(
    "field,value",
    [
        ("original_scopes", ["platform", "platform"]),
        ("original_scopes", ["platform", "unknown"]),
        ("tokens_reserved", 0),
        ("evidence_reference", " "),
        ("client_operation_id", " "),
    ],
)
def test_repair_body_accepts_no_counter_overrides_and_requires_evidence(field, value):
    body = dict(
        original_scopes=["platform", "user:" + "a" * 32],
        client_operation_id="one",
        expected_snapshot="b" * 64,
        evidence_reference="fixture/investigation",
        evidence_sha256="a" * 64,
    )
    with pytest.raises(ValidationError):
        repair.RepairCommand(**{**body, field: value})


async def test_api_uses_operator_authority_and_returns_no_private_model_answers(
    session, monkeypatch
):
    _, _, _, call_id, principal, scopes = await setup(session)
    receipt = await session.get(ModelCall, call_id)
    receipt.result_text = "Private synthetic model answer"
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
            args = {"original_scopes": scopes}
            assert (await api.post(path + "/repair-preview", json=args)).status_code == 401
            ordinary = auth_headers("ordinary_repair_user")
            assert (
                await api.post(path + "/repair-preview", json=args, headers=ordinary)
            ).status_code == 404
            headers = auth_headers(principal.auth_subject)
            preview = await api.post(path + "/repair-preview", json=args, headers=headers)
            assert preview.status_code == 200
            assert "Private synthetic" not in preview.text and "result_text" not in preview.text
            assert "result_hash" not in preview.text
            body = {
                **args,
                "client_operation_id": "api-repair",
                "evidence_reference": "fixture/api",
                "evidence_sha256": "a" * 64,
                "expected_snapshot": preview.json()["snapshot"],
            }
            assert (
                await api.post(path + "/repair", json=body, headers=ordinary)
            ).status_code == 404
            response = await api.post(path + "/repair", json=body, headers=headers)
            assert (
                response.status_code == 200
                and response.json()["actor_user_id"] == principal.user_id
            )
            assert "Private synthetic" not in response.text
            assert (await api.get(path + "/repairs", headers=ordinary)).status_code == 404
            history = await api.get(path + "/repairs?limit=1", headers=headers)
            assert history.status_code == 200 and len(history.json()["repairs"]) == 1
            assert "Private synthetic" not in history.text
    finally:
        get_settings.cache_clear()


async def test_usage_resolution_cannot_release_another_calls_unbacked_reservation(session):
    root_id, child_id, claim, call_id, principal = await _pending(session)
    job = await session.get(ProcessingJob, claim.job_id)
    job.lease_expires_at = await task_service.database_time(session) + timedelta(minutes=1)
    await session.commit()
    second = await model_budget.reserve(
        session,
        task_id=child_id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
        call_key="second",
        input_hash="second",
        plan=await _plan(),
    )
    second_id = second.id
    await model_budget.uncertain(session, second_id, error_code="fixture_unknown")
    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    job.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    for identity in (root_id, child_id):
        task = await session.get(DurableTask, identity)
        task.tokens_reserved, task.cost_reserved_usd_nanos = 30, 5000
    for row in await balances(session):
        row.tokens_reserved, row.cost_reserved_usd_nanos = 30, 5000
    await session.commit()
    inspected = await usage.inspect(session, call_id, principal)
    resolve = usage.ResolutionCommand(
        expected_snapshot=inspected["snapshot"],
        outcome="no_execution",
        evidence_reference="fixture/no-first-execution",
        evidence_sha256="b" * 64,
    )
    with pytest.raises(usage.UsageStateError, match="counters need investigation"):
        await usage.resolve(session, call_id, principal, resolve)
    await session.rollback()
    assert all(row.tokens_reserved == 30 for row in await balances(session))
    scopes = [row.scope_key for row in await balances(session)]
    body = await command(session, call_id, principal, scopes)
    await repair.repair(session, call_id, principal, body)
    assert all(row.tokens_reserved == 60 for row in await balances(session))
    inspected = await usage.inspect(session, call_id, principal)
    await usage.resolve(
        session,
        call_id,
        principal,
        resolve.model_copy(
            update={
                "expected_snapshot": inspected["snapshot"],
            }
        ),
    )
    assert all(row.tokens_reserved == 30 for row in await balances(session))
    assert (await session.get(ModelCall, second_id)).state == "uncertain"


async def test_known_usage_overrun_stays_held_until_separate_accounting_and_never_restarts(session):
    root_id, _, claim, call_id, principal, scopes = await setup(session)
    receipt = await session.get(ModelCall, call_id)
    receipt.actual_input_tokens, receipt.actual_output_tokens = 10, 30
    receipt.usage_source = "test_fixture"
    await session.commit()
    body = await command(session, call_id, principal, scopes)
    await repair.repair(session, call_id, principal, body)
    assert (await session.get(DurableTask, root_id, populate_existing=True)).state == "expired"
    assert await model_allowance.legacy_gap(
        session, await task_service.database_time(session), set(scopes),
        root_task_id=root_id)
    inspected = await usage.inspect(session, call_id, principal)
    await usage.resolve(
        session,
        call_id,
        principal,
        usage.ResolutionCommand(
            expected_snapshot=inspected["snapshot"],
            outcome="reported_usage",
            input_tokens=10,
            output_tokens=30,
            evidence_reference="fixture/known-provider-overrun",
            evidence_sha256="b" * 64,
        ),
    )
    assert all(
        row.tokens_used == 40 and row.cost_accounted_usd_nanos == 7000 and row.tokens_reserved == 0
        for row in await balances(session)
    )
    assert (await session.get(DurableTask, root_id, populate_existing=True)).state == "expired"
    assert await processor.claim_job(session, claim.job_id) is None


async def test_new_damage_requires_a_new_reviewed_operation_and_preserves_history(session):
    _, _, _, call_id, principal, scopes = await setup(session)
    first_body = await command(session, call_id, principal, scopes)
    first = await repair.repair(session, call_id, principal, first_body)
    first_id = first.id
    for row in await balances(session):
        row.tokens_reserved = 0
    await session.commit()
    with pytest.raises(usage.UsageStateError, match="counters need investigation"):
        await repair.repair(session, call_id, principal, first_body)
    second_body = await command(session, call_id, principal, scopes, operation="repair-two")
    second = await repair.repair(session, call_id, principal, second_body)
    second_id = second.id
    assert second_id != first_id and all(
        row.tokens_reserved == 30 for row in await balances(session)
    )
    page = await repair.history(session, call_id, principal, limit=1)
    rest = await repair.history(session, call_id, principal, after_id=page[0]["id"], limit=1)
    assert {page[0]["id"], rest[0]["id"]} == {first_id, second_id}
    assert await count(session, ModelAccountingRepair) == 2


async def test_a_consistently_rehashed_execution_claim_is_never_a_repair_receipt(session):
    _, _, _, call_id, principal, scopes = await setup(session)
    body = await command(session, call_id, principal, scopes)
    record = await repair.repair(session, call_id, principal, body)
    result = json.loads(record.result_snapshot)
    result["grants_execution"] = True
    record.result_snapshot = json.dumps(result)
    record.result_hash = usage._hash(result)
    await session.commit()
    with pytest.raises(usage.UsageStateError, match="investigation"):
        await repair.repair(session, call_id, principal, body)
    assert all(row.tokens_reserved == 30 for row in await balances(session))
