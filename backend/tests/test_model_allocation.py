"""Historical quota reconstruction uses explicit synthetic operator evidence."""

import asyncio
import json
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.auth import Principal
from app.core.config import get_settings
from app.db.session import get_session
from app.main import create_app
from app.models.durable import (
    DurableTask,
    ModelAllocationReconstruction,
    ModelAllowance,
    ModelCall,
    ModelCallAllowance,
    ProcessingJob,
)
from app.models.identity import AgentIdentity, Organisation, User
from app.models.network import AgentMessage
from app.services import model_allocation as allocation
from app.services import model_allowance, model_budget, task_service
from app.services import model_reconciliation as usage
from app.workers import processor
from tests.conftest import auth_headers, requires_pg
from tests.test_conversation_work import accepted
from tests.test_model_budget import _plan, _result
from tests.test_model_reconciliation import _pending

pytestmark = requires_pg


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def _unallocate(session, call_id):
    # Recreate a pre-shared-quota receipt, retaining its task-level accounting.
    await session.execute(delete(ModelCallAllowance))
    await session.execute(delete(ModelAllowance))
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    receipt.allowance_status = "unassigned"
    receipt.allowance_scope_hash = None
    await session.commit()


async def legacy(session, *, settled=False):
    root_id, child_id, claim, call_id, principal = await _pending(session)
    if settled:
        await model_budget.settle(session, call_id, _result())
    job = await session.get(ProcessingJob, claim.job_id)
    message = await session.get(AgentMessage, job.message_id)
    recipient = await session.get(AgentIdentity, message.recipient_agent_id)
    historical_scope = f"user:{recipient.owner_user_id}"
    await _unallocate(session, call_id)
    return root_id, child_id, claim, call_id, principal, historical_scope


async def command(session, call_id, principal, scope=None):
    inspected = await allocation.inspect(session, call_id, principal)
    return allocation.AllocationCommand(
        expected_snapshot=inspected["snapshot"],
        evidence_reference="fixture/historical-allocation",
        evidence_sha256="a" * 64,
        historical_professional_scope=scope,
    )


async def rows(session):
    return list(
        (
            await session.execute(
                select(ModelAllowance)
                .order_by(
                    ModelAllowance.scope_key,
                )
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )


@pytest.mark.parametrize(
    "change",
    [
        {"expected_snapshot": "bad"},
        {"evidence_reference": "  "},
        {"evidence_sha256": "bad"},
        {"historical_professional_scope": "user:arbitrary"},
        {"scope_keys": ["platform"]},
        {"tokens_accounted": 0},
    ],
)
def test_allocation_command_requires_bounded_evidence_and_accepts_no_counters(change):
    data = dict(
        expected_snapshot="b" * 64, evidence_reference="fixture/history", evidence_sha256="a" * 64
    )
    with pytest.raises(ValidationError):
        allocation.AllocationCommand(**{**data, **change})


@pytest.mark.parametrize("settled", [False, True])
async def test_reconstruction_preserves_usage_and_fences_pending_work(session, settled):
    root_id, child_id, claim, call_id, principal, scope = await legacy(session, settled=settled)
    task_before = [
        (
            task_id,
            (await session.get(DurableTask, task_id)).tokens_used,
            (await session.get(DurableTask, task_id)).tokens_reserved,
        )
        for task_id in (root_id, child_id)
    ]
    body = await command(session, call_id, principal, scope)
    record = await allocation.reconstruct(session, call_id, principal, body)
    balances = await rows(session)
    assert len(balances) == 3
    assert all(
        row.tokens_used == (13 if settled else 0) and row.tokens_reserved == (0 if settled else 30)
        for row in balances
    )
    assert all(
        row.cost_accounted_usd_nanos == (1600 if settled else 0)
        and row.cost_reserved_usd_nanos == (0 if settled else 5000)
        for row in balances
    )
    assert record.receipt_snapshot_hash == body.expected_snapshot
    assert usage._hash(json.loads(record.scope_snapshot)) == record.scope_snapshot_hash
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    assert receipt.allowance_status == "bound"
    assert receipt.state == ("settled" if settled else "uncertain")
    assert receipt.allowance_scope_hash == model_allowance.scope_hash(balances)
    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    assert job.state == "failed" and job.lease_token == claim.lease_token + 1
    assert job.lease_expires_at is None and await processor.claim_job(session, claim.job_id) is None
    assert [
        (
            task_id,
            (await session.get(DurableTask, task_id)).tokens_used,
            (await session.get(DurableTask, task_id)).tokens_reserved,
        )
        for task_id in (root_id, child_id)
    ] == task_before
    assert await count(session, ModelAllocationReconstruction) == 1


async def test_exact_replay_and_concurrent_retry_charge_once(session):
    _, _, _, call_id, principal, scope = await legacy(session)
    body = await command(session, call_id, principal, scope)
    await session.rollback()
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def repair():
        async with maker() as other:
            return (await allocation.reconstruct(other, call_id, principal, body)).id

    first, second = await asyncio.wait_for(asyncio.gather(repair(), repair()), timeout=15)
    assert first == second and all(row.tokens_reserved == 30 for row in await rows(session))
    assert await count(session, ModelAllocationReconstruction) == 1
    with pytest.raises(usage.UsageStateError, match="differs"):
        await allocation.reconstruct(
            session,
            call_id,
            principal,
            body.model_copy(
                update={
                    "evidence_reference": "fixture/changed-history",
                }
            ),
        )
    another = User(auth_subject="second_allocation_operator", display_name="Operator")
    session.add(another)
    await session.commit()
    with pytest.raises(usage.UsageStateError, match="differs"):
        await allocation.reconstruct(
            session, call_id, Principal(another.id, another.auth_subject, is_operator=True), body
        )
    assert all(row.tokens_reserved == 30 for row in await rows(session))


async def test_current_recipient_owner_is_not_used_as_historical_evidence(session):
    _, _, claim, call_id, principal, old_scope = await legacy(session)
    job = await session.get(ProcessingJob, claim.job_id)
    message = await session.get(AgentMessage, job.message_id)
    recipient = await session.get(AgentIdentity, message.recipient_agent_id)
    replacement = User(auth_subject="new_professional_owner", display_name="New owner")
    session.add(replacement)
    await session.flush()
    recipient.owner_user_id = replacement.id
    replacement_id = replacement.id
    await session.commit()
    absent = await command(session, call_id, principal)
    with pytest.raises(usage.UsageStateError, match="historical professional"):
        await allocation.reconstruct(session, call_id, principal, absent)
    body = await command(session, call_id, principal, old_scope)
    await allocation.reconstruct(session, call_id, principal, body)
    keys = {row.scope_key for row in await rows(session)}
    assert old_scope in keys and f"user:{replacement_id}" not in keys


async def test_historical_organisation_is_explicit_even_if_now_inactive(session):
    _, _, _, call_id, principal, _ = await legacy(session)
    organisation = Organisation(name="Historical fixture firm", org_type="firm", status="suspended")
    session.add(organisation)
    await session.commit()
    scope = f"organisation:{organisation.id}"
    body = await command(session, call_id, principal, scope)
    await allocation.reconstruct(session, call_id, principal, body)
    assert scope in {row.scope_key for row in await rows(session)}


async def test_private_allocation_has_no_professional_charge_or_disclosure_authority(session):
    _, _, request, job = await accepted(session)
    owner_id, task_id, job_id = request.owner_user_id, request.task_id, job.id
    claim = await processor.claim_job(session, job_id)
    reservation = await model_budget.reserve(
        session,
        task_id=task_id,
        job_id=job_id,
        lease_token=claim.lease_token,
        call_key="0",
        input_hash="fixture",
        plan=await _plan(),
    )
    await model_budget.uncertain(session, reservation.id, error_code="fixture_unknown")
    call_id = reservation.id
    operator = User(auth_subject="private_allocation_operator", display_name="Operator")
    session.add(operator)
    job = await session.get(ProcessingJob, job_id, populate_existing=True)
    job.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    principal = Principal(operator.id, operator.auth_subject, is_operator=True)
    await _unallocate(session, call_id)
    wrong = await command(session, call_id, principal, f"user:{owner_id}")
    with pytest.raises(usage.UsageStateError, match="private allocation"):
        await allocation.reconstruct(session, call_id, principal, wrong)
    body = await command(session, call_id, principal)
    await allocation.reconstruct(session, call_id, principal, body)
    assert {row.scope_key for row in await rows(session)} == {"platform", f"user:{owner_id}"}
    task = await session.get(DurableTask, task_id, populate_existing=True)
    assert task.max_messages == task.max_hop_depth == 0 and task.mandate_id is None


async def test_original_admission_day_and_narrower_existing_caps_are_preserved(session):
    _, _, _, call_id, principal, scope = await legacy(session)
    receipt = await session.get(ModelCall, call_id)
    yesterday = await task_service.database_time(session) - timedelta(days=1)
    receipt.created_at = yesterday
    row = ModelAllowance(
        scope_key="platform", period_start=yesterday.date(), max_tokens=5, max_cost_usd_nanos=50
    )
    session.add(row)
    await session.commit()
    body = await command(session, call_id, principal, scope)
    await allocation.reconstruct(session, call_id, principal, body)
    balances = await rows(session)
    assert all(row.period_start == yesterday.date() for row in balances)
    platform = next(row for row in balances if row.scope_key == "platform")
    assert platform.max_tokens == 5 and platform.max_cost_usd_nanos == 50
    assert platform.tokens_reserved == 30
    assert model_allowance.preflight_error(balances, yesterday) is not None


@pytest.mark.parametrize("damage", ["hash", "links", "binding_error", "state", "amount", "task"])
async def test_damaged_allocations_are_not_relabelled_as_legacy(session, damage):
    _, child_id, _, call_id, principal, scope = await legacy(session)
    receipt = await session.get(ModelCall, call_id)
    if damage == "hash":
        receipt.allowance_scope_hash = "a" * 64
    elif damage == "links":
        row = ModelAllowance(
            scope_key="platform",
            period_start=receipt.created_at.date(),
            max_tokens=100,
            max_cost_usd_nanos=10000,
        )
        session.add(row)
        await session.flush()
        session.add(ModelCallAllowance(call_id=call_id, allowance_id=row.id))
    elif damage == "binding_error":
        receipt.error_code = "allowance_binding_invalid"
    elif damage == "state":
        receipt.state = "usage_disputed"
    elif damage == "amount":
        receipt.reserved_tokens = 0
    else:
        task = await session.get(DurableTask, child_id)
        task.tokens_reserved = 0
    await session.commit()
    body = await command(session, call_id, principal, scope)
    before = await count(session, ModelAllowance)
    with pytest.raises(usage.UsageStateError):
        await allocation.reconstruct(session, call_id, principal, body)
    assert await count(session, ModelAllocationReconstruction) == 0
    assert await count(session, ModelAllowance) == before


async def test_settled_usage_cannot_be_allocated_below_known_cost(session):
    _, _, _, call_id, principal, scope = await legacy(session, settled=True)
    receipt = await session.get(ModelCall, call_id)
    receipt.accounted_cost_usd_nanos = 0
    await session.commit()
    body = await command(session, call_id, principal, scope)
    with pytest.raises(usage.UsageStateError, match="undercounts"):
        await allocation.reconstruct(session, call_id, principal, body)
    assert await count(session, ModelAllowance) == 0


@pytest.mark.parametrize("changed", ["receipt", "job"])
async def test_changed_inspection_requires_new_evidence_snapshot(session, changed):
    _, _, claim, call_id, principal, scope = await legacy(session)
    body = await command(session, call_id, principal, scope)
    if changed == "receipt":
        receipt = await session.get(ModelCall, call_id)
        receipt.error_code = "new_information"
    else:
        job = await session.get(ProcessingJob, claim.job_id)
        job.lease_token += 1
    await session.commit()
    with pytest.raises(usage.UsageStateError, match="changed since inspection"):
        await allocation.reconstruct(session, call_id, principal, body)
    assert await count(session, ModelAllowance) == 0


async def test_live_worker_blocks_reconstruction(session):
    _, _, claim, call_id, principal, scope = await legacy(session)
    job = await session.get(ProcessingJob, claim.job_id)
    job.lease_expires_at = await task_service.database_time(session) + timedelta(minutes=1)
    await session.commit()
    body = await command(session, call_id, principal, scope)
    with pytest.raises(usage.UsageStateError, match="worker"):
        await allocation.reconstruct(session, call_id, principal, body)
    assert await count(session, ModelAllowance) == 0


async def test_commit_failure_rolls_back_every_scope_binding_and_job_fence(session, monkeypatch):
    _, _, claim, call_id, principal, scope = await legacy(session)
    body = await command(session, call_id, principal, scope)

    async def crash():
        await session.flush()
        raise RuntimeError("synthetic failure before allocation commit")

    monkeypatch.setattr(session, "commit", crash)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        await allocation.reconstruct(session, call_id, principal, body)
    assert await count(session, ModelAllowance) == await count(session, ModelCallAllowance) == 0
    assert await count(session, ModelAllocationReconstruction) == 0
    receipt = await session.get(ModelCall, call_id)
    assert receipt.allowance_status == "unassigned" and receipt.allowance_scope_hash is None
    job = await session.get(ProcessingJob, claim.job_id)
    assert job.state == "running" and job.lease_token == claim.lease_token


async def test_unrelated_application_edit_cannot_be_committed_by_reconstruction(session):
    _, child_id, _, call_id, principal, scope = await legacy(session)
    body = await command(session, call_id, principal, scope)
    task = await session.get(DurableTask, child_id)
    previous = task.goal
    task.goal = "An unrelated change"
    with pytest.raises(usage.UsageStateError, match="unrelated"):
        await allocation.reconstruct(session, call_id, principal, body)
    assert (await session.get(DurableTask, child_id)).goal == previous
    assert await count(session, ModelAllowance) == 0


async def test_reconstruction_allows_a_separate_usage_attestation_but_never_restarts_work(session):
    _, _, claim, call_id, principal, scope = await legacy(session)
    body = await command(session, call_id, principal, scope)
    record = await allocation.reconstruct(session, call_id, principal, body)
    record_id = record.id
    inspected = await usage.inspect(session, call_id, principal)
    resolution = usage.ResolutionCommand(
        expected_snapshot=inspected["snapshot"],
        outcome="no_execution",
        evidence_reference="fixture/provider-no-execution",
        evidence_sha256="b" * 64,
    )
    await usage.resolve(session, call_id, principal, resolution)
    assert all(row.tokens_reserved == row.tokens_used == 0 for row in await rows(session))
    assert (await allocation.reconstruct(session, call_id, principal, body)).id == record_id
    assert all(row.tokens_reserved == row.tokens_used == 0 for row in await rows(session))
    assert await processor.claim_job(session, claim.job_id) is None


async def test_api_is_operator_only_and_excludes_private_model_content(session, monkeypatch):
    _, _, _, call_id, principal, scope = await legacy(session, settled=True)
    receipt = await session.get(ModelCall, call_id)
    receipt.result_text = "Private fixture narrative must not appear in operational views"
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
            path = f"/v1/operator/model-usage/{call_id}/allocation"
            assert (await api.get(path)).status_code == 401
            assert (await api.get(path, headers=auth_headers("ordinary"))).status_code == 404
            headers = auth_headers(principal.auth_subject)
            response = await api.get(path, headers=headers)
            assert response.status_code == 200
            assert "Private fixture" not in response.text
            assert "result_text" not in response.text and "result_hash" not in response.text
            body = dict(
                expected_snapshot=response.json()["snapshot"],
                evidence_reference="fixture/historical-api",
                evidence_sha256="a" * 64,
                historical_professional_scope=scope,
            )
            assert (
                await api.post(path, json=body, headers=auth_headers("ordinary"))
            ).status_code == 404
            assert (
                await api.post(path, json={**body, "tokens_reserved": 0}, headers=headers)
            ).status_code == 422
            saved = await api.post(path, json=body, headers=headers)
            assert saved.status_code == 200 and "Private fixture" not in saved.text
            assert saved.json()["resolved_by_user_id"] == principal.user_id
    finally:
        get_settings.cache_clear()


async def test_already_bound_receipts_cannot_receive_another_allocation(session):
    _, _, _, call_id, principal = await _pending(session)
    body = await command(session, call_id, principal)
    with pytest.raises(usage.UsageStateError, match="previously unallocated"):
        await allocation.reconstruct(session, call_id, principal, body)
    assert all(row.tokens_reserved == 30 for row in await rows(session))
    assert await count(session, ModelAllocationReconstruction) == 0


async def test_provider_settlement_race_cannot_double_charge_or_release_an_answer(session):
    _, _, claim, call_id, principal, scope = await legacy(session)
    body = await command(session, call_id, principal, scope)
    await session.rollback()
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def settle():
        async with maker() as other:
            await model_budget.settle(other, call_id, _result())

    async def repair():
        async with maker() as other:
            try:
                await allocation.reconstruct(other, call_id, principal, body)
            except usage.UsageStateError as exc:
                assert "changed since inspection" in str(exc)

    await asyncio.wait_for(asyncio.gather(settle(), repair()), timeout=15)
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    if receipt.allowance_status == "unassigned":
        body = await command(session, call_id, principal, scope)
        await allocation.reconstruct(session, call_id, principal, body)
    balances = await rows(session)
    assert all(
        row.tokens_used == 13 and row.tokens_reserved == 0 and row.cost_accounted_usd_nanos == 1600
        for row in balances
    )
    assert (
        await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    ).state == "failed"
    assert await count(session, ModelAllocationReconstruction) == 1


async def test_reconstruction_preserves_cancellation(session):
    root_id, child_id, _, call_id, principal, scope = await legacy(session)
    root = await session.get(DurableTask, root_id)
    await task_service.cancel(session, task_id=root_id, owner_user_id=root.owner_user_id)
    body = await command(session, call_id, principal, scope)
    await allocation.reconstruct(session, call_id, principal, body)
    for identity in (root_id, child_id):
        task = await session.get(DurableTask, identity, populate_existing=True)
        assert task.state == "cancelled" and task.cancel_requested
    assert all(row.tokens_reserved == 30 for row in await rows(session))


async def test_known_historical_overrun_is_charged_and_stops_the_task_tree(session):
    root_id, child_id, _, call_id, principal, scope = await legacy(session)
    # Recreate a legacy accounted overrun with no recorded terminal transition.
    receipt = await session.get(ModelCall, call_id)
    receipt.state = "exceeded"
    receipt.actual_input_tokens, receipt.actual_output_tokens = 10, 30
    receipt.accounted_tokens, receipt.accounted_cost_usd_nanos = 40, 7000
    for identity in (root_id, child_id):
        task = await session.get(DurableTask, identity)
        task.tokens_reserved = task.cost_reserved_usd_nanos = 0
        task.tokens_used, task.cost_accounted_usd_nanos = 40, 7000
    await session.commit()
    body = await command(session, call_id, principal, scope)
    await allocation.reconstruct(session, call_id, principal, body)
    assert all(
        row.tokens_used == 40 and row.cost_accounted_usd_nanos == 7000 and row.tokens_reserved == 0
        for row in await rows(session)
    )
    for identity in (root_id, child_id):
        assert (await session.get(DurableTask, identity, populate_existing=True)).state == "expired"
