"""Durable outbox dispatcher, fenced claim, reconciliation, and B03/B04 fault tests.

Covers durable-runtime Requirements 13.6-13.12, 32.3 (B03), 32.4 (B04) and the
four fault-injection boundaries of docs/11 section 1:
1. Before task commit
2. After commit before projection
3. After dispatch claim (before send)
4. After provider acceptance before receipt (B04)
Plus revocation and takeover races (B03) and worker HTTP / reconcile sweep wiring.
"""
from __future__ import annotations

import json
import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import get_session
from app.models.durable import ApplicationStepCommit, DurableTask, OutboxEvent, TaskProjection
from app.models.network import HumanReview, NetworkThread, ProfessionalThreadControl
from app.models.screening import CONFLICT, ConflictScreening
from app.services import durable_step, lease, task_projection, task_service
from app.services.durable_step import StepConflictError, StepRequest, hash_payload
from app.services.outbox_dispatch import (
    OPERATIONAL_RESOLUTION_REASON,
    DefinitiveNotSentError,
    DeliveryAck,
    DeliveryLookup,
    DeliveryRequest,
    DestinationRegistry,
    StaleOutboxLeaseError,
    UncertainDeliveryError,
    claim_next_outbox,
    claim_outbox,
    deliver_claimed,
    process_outbox_event,
    reconcile_outbox_event,
    reconcile_outbox_rows,
    record_receipt,
)
from app.workers import dispatch as dispatch_svc
from app.workers.auth import InvokerVerifier, mint_dev_invoker_token
from app.workers.service import (
    create_worker_app,
    get_invoker_verifier,
    get_outbox_registry,
)
from tests.conftest import (
    grant_test_mandate,
    personal_agent,
    published_professional,
    requires_pg,
)

pytestmark = requires_pg


class StubDestination:
    """In-memory external provider with fault injection kept strictly in tests."""

    def __init__(
        self,
        *,
        supports_reconciliation: bool = True,
        fail_send: Exception | None = None,
        accept_then_fail: Exception | None = None,
        lookup_override: DeliveryLookup | None = None,
    ) -> None:
        self.supports_reconciliation = supports_reconciliation
        self.fail_send = fail_send
        self.accept_then_fail = accept_then_fail
        self.lookup_override = lookup_override
        self.sent: list[DeliveryRequest] = []
        self.accepted: dict[str, DeliveryAck] = {}
        self.lookups: list[str] = []

    async def send(self, request: DeliveryRequest) -> DeliveryAck:
        self.sent.append(request)
        if self.fail_send is not None:
            raise self.fail_send
        # Provider accepts idempotently under dispatch_identity.
        ack = self.accepted.get(request.dispatch_identity)
        if ack is None:
            ack = DeliveryAck(
                provider_message_id=f"prov-{len(self.accepted) + 1}",
                receipt={"dispatch_identity": request.dispatch_identity, "ok": True},
            )
            self.accepted[request.dispatch_identity] = ack
        if self.accept_then_fail is not None:
            raise self.accept_then_fail
        return ack

    async def lookup(self, dispatch_identity: str, *, action_hash: str) -> DeliveryLookup:
        self.lookups.append(dispatch_identity)
        if self.lookup_override is not None:
            return self.lookup_override
        ack = self.accepted.get(dispatch_identity)
        if ack is not None:
            return DeliveryLookup(status="delivered", ack=ack)
        return DeliveryLookup(status="not_found")


class RecordingDispatcher:
    mode = "test"

    def __init__(self) -> None:
        self.wakes: list[Any] = []

    async def dispatch(self, wake: Any) -> str:
        self.wakes.append(wake)
        return "created"


async def _task_with_outbox(
    session: AsyncSession,
    *,
    outbox_type: str = "email_send",
    payload: dict[str, Any] | None = None,
    idem_key: str | None = None,
    with_mandate: bool = True,
    screened: bool = True,
) -> tuple[DurableTask, OutboxEvent, dict[str, Any]]:
    pa = await personal_agent(session)
    _lawyer, prof_agent, profile, config = await published_professional(
        session, action_modes={"service_query": "automatic"},
    )
    meta: dict[str, Any] = {
        "personal": pa, "professional": prof_agent, "profile": profile, "config": config,
    }
    if with_mandate:
        matter, mandate = await grant_test_mandate(
            session, personal_agent=pa, recipients=[prof_agent], screened=screened,
        )
        task = await task_service.coordination_task(session, mandate)
        await session.commit()
        meta.update(matter=matter, mandate=mandate)
    else:
        task = await task_service.create(
            session, owner_user_id=pa.owner_user_id, agent_id=pa.id,
            matter_id=None, goal="standalone outbox task",
        )
        await session.commit()

    held = await lease.acquire_lease(session, task.id)
    key = idem_key or f"outbox-{uuid.uuid4().hex}"
    body = payload if payload is not None else {"to": "client@example.test", "subject": "Update"}
    res = await durable_step.commit_step(
        session,
        StepRequest(
            task_id=task.id,
            step_id=f"step-{uuid.uuid4().hex[:8]}",
            fencing_token=held.fencing_token,
            expected_state_revision=held.state_revision,
            input_hash=hash_payload({"in": key}),
            next_state="waiting_for_user",
            outbox_type=outbox_type,
            outbox_payload=body,
            outbox_idempotency_key=key,
        ),
    )
    assert res.outbox_event_id is not None
    event = await session.get(OutboxEvent, res.outbox_event_id)
    assert event is not None
    meta["step_commit_id"] = res.commit_id
    return task, event, meta


# --- Task 3.1: Fenced claim, identity stability, and pre-claim rechecks -------------


async def test_claim_and_deliver_stores_action_hash_identity_and_receipt(session: AsyncSession):
    _task, event, _meta = await _task_with_outbox(session)
    event_id = event.id
    assert event.status == "pending"
    assert event.dispatch_identity is None and event.action_hash is None

    claim = await claim_next_outbox(session)
    assert claim is not None and claim.event_id == event_id
    assert claim.lease_token == 1 and claim.revision == 1 and claim.attempts == 1
    assert len(claim.action_hash) == 64
    assert claim.dispatch_identity.startswith(f"outbox-{event_id}-")

    # Second concurrent claim sees nothing (row is dispatching, not pending).
    assert await claim_next_outbox(session) is None
    assert await claim_outbox(session, event_id) is None

    # Before destination acknowledges, status is still dispatching (Req 13.11).
    row = await session.get(OutboxEvent, event_id, populate_existing=True)
    assert row is not None and row.status == "dispatching" and row.acknowledged_at is None

    dest = StubDestination()
    result = await deliver_claimed(session, claim, dest)
    assert result.outcome == "delivered"
    assert len(dest.sent) == 1
    assert dest.sent[0].dispatch_identity == claim.dispatch_identity

    row = await session.get(OutboxEvent, event_id, populate_existing=True)
    assert row is not None
    assert row.status == "delivered"
    assert row.acknowledged_at is not None
    assert row.receipt is not None and row.receipt_hash is not None
    assert json.loads(row.receipt)["dispatch_identity"] == claim.dispatch_identity
    assert row.revision == 2


async def test_retry_reuses_exact_dispatch_identity_and_action_hash(session: AsyncSession):
    _task, event, _meta = await _task_with_outbox(session)
    claim1 = await claim_outbox(session, event.id)
    assert claim1 is not None

    dest_fail = StubDestination(fail_send=DefinitiveNotSentError("rate_limited", retryable=True))
    res1 = await deliver_claimed(session, claim1, dest_fail)
    assert res1.outcome == "retry_pending" and res1.status == "pending"

    claim2 = await claim_outbox(session, event.id)
    assert claim2 is not None
    assert claim2.dispatch_identity == claim1.dispatch_identity
    assert claim2.action_hash == claim1.action_hash
    assert claim2.lease_token == claim1.lease_token + 1
    assert claim2.attempts == 2

    dest_ok = StubDestination()
    res2 = await deliver_claimed(session, claim2, dest_ok)
    assert res2.outcome == "delivered"
    assert dest_ok.sent[0].dispatch_identity == claim1.dispatch_identity


async def test_receipt_write_checks_lease_and_revision(session: AsyncSession):
    _task, event, _meta = await _task_with_outbox(session)
    event_id = event.id
    claim = await claim_outbox(session, event_id)
    assert claim is not None

    # Simulate a revision bump (e.g. concurrent stop or lease expiry).
    await session.execute(
        text("UPDATE outbox_events SET revision = revision + 1 WHERE id = :id"),
        {"id": event_id},
    )
    await session.commit()

    with pytest.raises(StaleOutboxLeaseError):
        await record_receipt(session, claim, DeliveryAck(provider_message_id="p1"))

    row = await session.get(OutboxEvent, event_id, populate_existing=True)
    assert row is not None and row.status == "dispatching" and row.acknowledged_at is None


@pytest.mark.scenario("B03")
async def test_pre_claim_rechecks_block_policy_takeover_screening_review_and_budget(
    session: AsyncSession,
):
    # 1. Policy no longer published
    _t1, e1, m1 = await _task_with_outbox(session)
    cfg = m1["config"]
    payload_policy = {
        "guards": {"configuration_id": cfg.id, "configuration_hash": cfg.content_hash},
    }
    await session.execute(
        text("UPDATE outbox_events SET payload = :p, payload_hash = :h WHERE id = :id"),
        {"p": json.dumps(payload_policy, sort_keys=True),
         "h": hash_payload(payload_policy), "id": e1.id},
    )
    cfg.status = "suspended"
    await session.commit()
    assert await claim_outbox(session, e1.id) is None
    r1 = await session.get(OutboxEvent, e1.id, populate_existing=True)
    assert r1 is not None and r1.status == "cancelled" and r1.last_error == "policy_not_published"

    # 2. Human thread takeover
    _t2, e2, m2 = await _task_with_outbox(session)
    thread = NetworkThread(
        initiator_agent_id=m2["personal"].id,
        recipient_agent_id=m2["professional"].id,
        matter_id=m2["matter"].id,
    )
    session.add(thread)
    await session.flush()
    session.add(ProfessionalThreadControl(
        thread_id=thread.id, controller_user_id=m2["professional"].owner_user_id,
        mode="human", revision=1,
    ))
    payload_takeover = {"guards": {"thread_id": thread.id}}
    await session.execute(
        text("UPDATE outbox_events SET payload = :p, payload_hash = :h WHERE id = :id"),
        {"p": json.dumps(payload_takeover, sort_keys=True),
         "h": hash_payload(payload_takeover), "id": e2.id},
    )
    await session.commit()
    assert await claim_outbox(session, e2.id) is None
    r2 = await session.get(OutboxEvent, e2.id, populate_existing=True)
    assert r2 is not None and r2.status == "cancelled" and r2.last_error == "thread_taken_over"

    # 3. Recipient screening revoked/conflict
    _t3, e3, m3 = await _task_with_outbox(session)
    scr = (await session.execute(
        select(ConflictScreening).where(ConflictScreening.matter_id == m3["matter"].id)
    )).scalar_one()
    payload_scr = {"guards": {"screening_id": scr.id, "screening_revision": scr.revision}}
    await session.execute(
        text("UPDATE outbox_events SET payload = :p, payload_hash = :h WHERE id = :id"),
        {"p": json.dumps(payload_scr, sort_keys=True),
         "h": hash_payload(payload_scr), "id": e3.id},
    )
    scr.state = CONFLICT
    await session.commit()
    assert await claim_outbox(session, e3.id) is None
    r3 = await session.get(OutboxEvent, e3.id, populate_existing=True)
    assert r3 is not None and r3.status == "cancelled" and r3.last_error == "screening_not_cleared"

    # 4. Review invalidated
    t4, e4, m4 = await _task_with_outbox(session)
    t4_thread = NetworkThread(
        initiator_agent_id=m4["personal"].id,
        recipient_agent_id=m4["professional"].id,
        matter_id=m4["matter"].id,
    )
    session.add(t4_thread)
    await session.flush()
    from app.models.network import AgentMessage
    msg = AgentMessage(
        thread_id=t4_thread.id, client_message_id="m-" + uuid.uuid4().hex,
        sender_agent_id=m4["personal"].id, recipient_agent_id=m4["professional"].id,
        task_id=t4.id, mandate_id=m4["mandate"].id, message_type="service_query",
        payload="hi", payload_hash=hash_payload("hi"),
    )
    session.add(msg)
    await session.flush()
    rev = HumanReview(
        task_id=t4.id, thread_id=t4_thread.id, originating_message_id=msg.id,
        originating_payload_hash=msg.payload_hash, configuration_id=m4["config"].id,
        reviewer_agent_id=m4["professional"].id, content_hash=hash_payload("draft"),
        draft_content="draft", recipient_agent_id=m4["personal"].id, state="invalidated",
    )
    session.add(rev)
    await session.flush()
    payload_rev = {"guards": {"review_id": rev.id}}
    await session.execute(
        text("UPDATE outbox_events SET payload = :p, payload_hash = :h WHERE id = :id"),
        {"p": json.dumps(payload_rev, sort_keys=True),
         "h": hash_payload(payload_rev), "id": e4.id},
    )
    await session.commit()
    assert await claim_outbox(session, e4.id) is None
    r4 = await session.get(OutboxEvent, e4.id, populate_existing=True)
    assert r4 is not None and r4.status == "cancelled" and r4.last_error == "review_not_valid"

    # 5. Budget exceeded
    t5, e5, _m5 = await _task_with_outbox(session)
    payload_budget = {"guards": {"required_message_cost": t5.max_messages + 1}}
    await session.execute(
        text("UPDATE outbox_events SET payload = :p, payload_hash = :h WHERE id = :id"),
        {"p": json.dumps(payload_budget, sort_keys=True),
         "h": hash_payload(payload_budget), "id": e5.id},
    )
    await session.commit()
    assert await claim_outbox(session, e5.id) is None
    r5 = await session.get(OutboxEvent, e5.id, populate_existing=True)
    assert (
        r5 is not None and r5.status == "cancelled" and r5.last_error == "message_budget_exceeded"
    )


# --- Task 3.2: Reconciliation & destination without lookup --------------------------


async def test_destination_without_reconciliation_stops_for_operator(session: AsyncSession):
    _task, event, _meta = await _task_with_outbox(session)
    dest = StubDestination(
        supports_reconciliation=False,
        accept_then_fail=UncertainDeliveryError("timeout after socket write"),
    )
    registry = DestinationRegistry({"email_send": dest})
    res = await process_outbox_event(session, event.id, registry)
    assert res.outcome == "operational_resolution_required"
    assert res.status == "reconciliation_required"
    assert res.reason == OPERATIONAL_RESOLUTION_REASON

    # Reconcile sweep must NOT resend and leaves it for operator resolution.
    report = await reconcile_outbox_rows(session, registry, limit=10)
    assert report.examined == 0
    assert len(dest.sent) == 1
    row = await session.get(OutboxEvent, event.id, populate_existing=True)
    assert row is not None and row.status == "reconciliation_required"


# --- Task 3.3: B03 (revocation & takeover races) ------------------------------------


@pytest.mark.scenario("B03")
async def test_b03_revocation_blocks_not_started_and_reconciles_in_flight(session: AsyncSession):
    # Case 1: Not yet claimed -> mandate revocation blocks send (0 sends).
    _t1, e1, m1 = await _task_with_outbox(session)
    m1["mandate"].state = "revoked"
    await session.commit()
    dest1 = StubDestination()
    reg1 = DestinationRegistry({"email_send": dest1})
    res1 = await process_outbox_event(session, e1.id, reg1)
    assert res1.outcome == "blocked" and res1.status == "cancelled"
    assert len(dest1.sent) == 0

    # Case 2: Claimed & in-flight, provider ACCEPTED, then owner cancels before receipt.
    # Reconciler must report delivered without claiming false retraction (Req 13.10).
    t2, e2, _m2 = await _task_with_outbox(session)
    e2_id = e2.id
    claim2 = await claim_outbox(session, e2_id)
    assert claim2 is not None
    dest2 = StubDestination()
    # Provider accepts under original dispatch_identity.
    ack2 = await dest2.send(DeliveryRequest(
        event_id=claim2.event_id, outbox_type=claim2.outbox_type,
        idempotency_key=claim2.idempotency_key, dispatch_identity=claim2.dispatch_identity,
        action_hash=claim2.action_hash, payload=claim2.payload,
    ))
    # Owner cancels task while send was in flight!
    await task_service.cancel(session, task_id=t2.id, owner_user_id=t2.owner_user_id)
    row2 = await session.get(OutboxEvent, e2_id, populate_existing=True)
    assert row2 is not None and row2.status == "reconciliation_required"
    # Original worker's receipt write is fenced out.
    with pytest.raises(StaleOutboxLeaseError):
        await record_receipt(session, claim2, ack2)
    # Reconciler queries original dispatch_identity -> confirms delivered, no resend.
    reg2 = DestinationRegistry({"email_send": dest2})
    rec2 = await reconcile_outbox_event(session, e2_id, reg2)
    assert rec2.outcome == "reconciled_delivered" and rec2.status == "delivered"
    assert len(dest2.sent) == 1
    assert dest2.lookups == [claim2.dispatch_identity]

    # Case 3: Claimed & in-flight, provider did NOT receive it, then owner cancels.
    # Reconciler confirms not_found -> blocks as cancelled, does NOT resend!
    t3, e3, _m3 = await _task_with_outbox(session)
    e3_id = e3.id
    claim3 = await claim_outbox(session, e3_id)
    assert claim3 is not None
    await task_service.cancel(session, task_id=t3.id, owner_user_id=t3.owner_user_id)
    dest3 = StubDestination()  # never received anything
    reg3 = DestinationRegistry({"email_send": dest3})
    rec3 = await reconcile_outbox_event(session, e3_id, reg3)
    assert rec3.outcome == "reconciled_blocked" and rec3.status == "cancelled"
    assert len(dest3.sent) == 0
    assert dest3.lookups == [claim3.dispatch_identity]


# --- Task 3.3: Four fault boundaries of docs/11 section 1 & B04 ---------------------


async def test_fault_boundary_1_before_task_commit_writes_nothing(session: AsyncSession):
    pa = await personal_agent(session)
    task = await task_service.create(
        session, owner_user_id=pa.owner_user_id, agent_id=pa.id,
        matter_id=None, goal="fault boundary 1",
    )
    await session.commit()
    held = await lease.acquire_lease(session, task.id)
    # Stale fencing token causes guard to fail before commit -> 0 outbox rows.
    with pytest.raises(durable_step.StaleLeaseError):
        await durable_step.commit_step(
            session,
            StepRequest(
                task_id=task.id, step_id="s1", fencing_token=held.fencing_token + 99,
                expected_state_revision=held.state_revision,
                input_hash=hash_payload("in"), next_state="waiting_for_user",
                outbox_type="email_send", outbox_payload={"to": "a@b.test"},
                outbox_idempotency_key="fault-b1-key",
            ),
        )
    count = (await session.execute(
        text("SELECT count(*) FROM outbox_events WHERE idempotency_key = 'fault-b1-key'")
    )).scalar_one()
    assert count == 0


@pytest.mark.scenario("B02")
async def test_fault_boundary_2_after_commit_before_projection_rebuilds_and_dispatches_once(
    session: AsyncSession,
):
    task, event, meta = await _task_with_outbox(
        session, outbox_type="email_send", payload={"to": "b2@example.test"},
        idem_key="fault-b2-key",
    )
    # Step & outbox committed, but crash occurred before projection ran.
    step = await session.get(ApplicationStepCommit, meta["step_commit_id"])
    assert step is not None
    assert await session.get(TaskProjection, task.id) is None

    # Outbox dispatches once without re-running the step.
    dest = StubDestination()
    registry = DestinationRegistry({"email_send": dest})
    res = await process_outbox_event(session, event.id, registry)
    assert res.outcome == "delivered"
    assert len(dest.sent) == 1

    # Reconcile projection pass runs safely without duplicating the outbox event.
    await task_projection.reconcile(session, limit=10)
    count = (await session.execute(
        text("SELECT count(*) FROM outbox_events WHERE idempotency_key = 'fault-b2-key'")
    )).scalar_one()
    assert count == 1
    assert len(dest.sent) == 1


@pytest.mark.scenario("B04")
async def test_fault_boundary_3_crash_after_dispatch_claim_reconciles_and_sends_once(
    session: AsyncSession,
):
    _task, event, _meta = await _task_with_outbox(session)
    claim = await claim_outbox(session, event.id)
    assert claim is not None
    # Simulate worker crash immediately after claim (before calling destination.send)
    # and lease expiration.
    past = await task_service.database_time(session) - timedelta(seconds=5)
    await session.execute(
        text("UPDATE outbox_events SET lease_expires_at = :past WHERE id = :id"),
        {"past": past, "id": event.id},
    )
    await session.commit()

    dest = StubDestination()
    registry = DestinationRegistry({"email_send": dest})
    report = await reconcile_outbox_rows(session, registry, limit=10)
    assert report.examined == 1 and report.retried == 1
    assert dest.lookups == [claim.dispatch_identity]

    # Next dispatch reuses the exact same dispatch_identity and delivers once.
    res = await process_outbox_event(session, event.id, registry)
    assert res.outcome == "delivered"
    assert len(dest.sent) == 1
    assert dest.sent[0].dispatch_identity == claim.dispatch_identity


@pytest.mark.scenario("B04")
async def test_b04_fault_boundary_4_timeout_after_acceptance_and_conflict_rejected(
    session: AsyncSession,
):
    task, event, _meta = await _task_with_outbox(
        session, outbox_type="email_send", payload={"to": "a@b.test"}, idem_key="b04-key",
    )
    # Provider accepts under dispatch_identity, then times out before receipt is written.
    dest = StubDestination(accept_then_fail=TimeoutError("read timed out after provider accept"))
    registry = DestinationRegistry({"email_send": dest})
    res = await process_outbox_event(session, event.id, registry)
    assert res.outcome == "reconciliation_required"
    assert res.status == "reconciliation_required"
    assert len(dest.sent) == 1
    orig_identity = res.dispatch_identity
    assert orig_identity is not None

    # A second wake MUST reconcile, NOT resend blindly!
    dest.accept_then_fail = None
    rec = await process_outbox_event(session, event.id, registry)
    assert rec.outcome == "reconciled_delivered" and rec.status == "delivered"
    assert len(dest.sent) == 1  # ZERO blind resends
    assert dest.lookups == [orig_identity]

    # B04 part 2: duplicate idempotency key with changed payload is rejected with conflict.
    held = await lease.acquire_lease(session, task.id)
    with pytest.raises(StepConflictError):
        await durable_step.commit_step(
            session,
            StepRequest(
                task_id=task.id, step_id="b04-different-step",
                fencing_token=held.fencing_token,
                expected_state_revision=held.state_revision,
                input_hash=hash_payload("changed"), next_state="waiting_for_user",
                outbox_type="email_send", outbox_payload={"to": "different@b.test"},
                outbox_idempotency_key="b04-key",
            ),
        )


# --- Worker HTTP endpoint, wake dispatch, and reconcile sweep -----------------------


async def test_worker_process_outbox_and_reconcile_sweep(session: AsyncSession):
    _task, event, _meta = await _task_with_outbox(session)
    dest = StubDestination()
    registry = DestinationRegistry({"email_send": dest})
    dispatcher = RecordingDispatcher()

    # Post-commit wake dispatch (processing_jobs-style source of truth).
    outcome = await dispatch_svc.dispatch_outbox(session, dispatcher, event.id)
    assert outcome == "dispatched"
    assert len(dispatcher.wakes) == 1
    assert dispatcher.wakes[0].name == f"outbox-{event.id}-0"
    assert dispatcher.wakes[0].path == "/tasks/process-outbox"
    # Second dispatch while confirmed is already_dispatched.
    assert await dispatch_svc.dispatch_outbox(session, dispatcher, event.id) == "already_dispatched"

    # Exercise POST /tasks/process-outbox and POST /tasks/reconcile over HTTP.
    secret = "test-worker-outbox-secret-for-dev-0001"  # noqa: S105
    audience = "https://worker.test"
    invoker_sa = "tasks@proj.iam.gserviceaccount.com"
    wsettings = Settings(
        environment="development",
        worker_oidc_audience=audience,
        worker_invoker_service_accounts=invoker_sa,
        worker_tasks_service_account=invoker_sa,
        worker_dev_auth_secret=secret,
        cloud_tasks_queue="q-main",
    )
    app = create_worker_app()
    maker = async_sessionmaker(session.bind, expire_on_commit=False, class_=AsyncSession)

    async def _override_session():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_settings] = lambda: wsettings
    app.dependency_overrides[get_invoker_verifier] = lambda: InvokerVerifier(wsettings)
    app.dependency_overrides[get_outbox_registry] = lambda: registry
    app.dependency_overrides[dispatch_svc.get_dispatcher] = lambda: dispatcher

    token = mint_dev_invoker_token(wsettings)
    headers = {"Authorization": f"Bearer {token}"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://worker.test",
    ) as client:
        # Wrong wake name header is 403 forbidden.
        bad = await client.post(
            "/tasks/process-outbox",
            json={"event_id": event.id},
            headers={**headers, "X-CloudTasks-TaskName": "outbox-other-0"},
        )
        assert bad.status_code == 403

        # Valid wake delivers the outbox event once.
        ok = await client.post(
            "/tasks/process-outbox",
            json={"event_id": event.id},
            headers={
                **headers,
                "X-CloudTasks-QueueName": "q-main",
                "X-CloudTasks-TaskName": f"outbox-{event.id}-0",
            },
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["result"] == "delivered"
        assert len(dest.sent) == 1

        # Duplicate wake delivery is idempotent (already_completed, no second send).
        dup = await client.post(
            "/tasks/process-outbox", json={"event_id": event.id}, headers=headers,
        )
        assert dup.status_code == 200
        assert dup.json()["result"] == "already_completed"
        assert len(dest.sent) == 1

        # Create a second pending outbox event with no wake dispatched -> reconcile wakes it.
        _t2, e2, _m2 = await _task_with_outbox(session)
        rec = await client.post("/tasks/reconcile", headers=headers)
        assert rec.status_code == 200, rec.text
        body = rec.json()
        assert body["outbox"]["examined"] == 1
        assert body["outbox"]["dispatched"] == 1
        assert any(w.name == f"outbox-{e2.id}-0" for w in dispatcher.wakes)
