"""M1 headline proof: restart recovery and owner cancellation (R12, R22).

These integration tests exercise the exact docs/08 §8 runtime scenarios:
- A worker restarts; a replacement resumes and the stale worker cannot commit.
- A late reply/commit after cancellation does not produce new outward action.
- No duplicate outbox delivery across the handover.
"""
import uuid

import pytest
from sqlalchemy import text

from app.models.durable import DurableTask
from app.models.identity import AgentIdentity, User
from app.services.durable_step import StaleLeaseError, StepRequest, commit_step
from app.services.lease import LeaseUnavailableError, acquire_lease, request_cancel
from tests.conftest import requires_pg

pytestmark = requires_pg


async def _seed(session, *, max_messages=10):
    u = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="U")
    session.add(u)
    await session.flush()
    a = AgentIdentity(agent_type="personal", owner_user_id=u.id, display_name="PA")
    session.add(a)
    await session.flush()
    t = DurableTask(owner_user_id=u.id, agent_id=a.id, goal="g",
                    state="queued", state_revision=0, lease_fencing_token=0,
                    max_messages=max_messages)
    session.add(t)
    await session.commit()
    return t


async def _outbox_count(session, task_id, key):
    return (await session.execute(
        text("SELECT count(*) FROM outbox_events WHERE task_id=:t AND idempotency_key=:k"),
        {"t": task_id, "k": key},
    )).scalar()


@pytest.mark.scenario("A12")
async def test_worker_restart_resumes_without_stale_commit(session):
    task = await _seed(session)
    task_id = task.id

    # Worker A acquires a lease and dispatches a peer message (one outbox event).
    lease_a = await acquire_lease(session, task.id)
    await commit_step(session, StepRequest(
        task_id=task.id, step_id="dispatch", fencing_token=lease_a.fencing_token,
        expected_state_revision=lease_a.state_revision, input_hash="h1",
        next_state="waiting_for_agent",
        outbox_type="peer_message", outbox_payload={"q": "handle this?"},
        outbox_idempotency_key="dispatch_1",
    ))
    assert await _outbox_count(session, task.id, "dispatch_1") == 1

    # --- Worker A "crashes". Worker B restarts and acquires a fresh lease. ---
    lease_b = await acquire_lease(session, task_id)
    assert lease_b.fencing_token > lease_a.fencing_token

    # Worker A wakes late and tries to re-dispatch under its STALE token.
    with pytest.raises(StaleLeaseError):
        await commit_step(session, StepRequest(
            task_id=task_id, step_id="dispatch_late", fencing_token=lease_a.fencing_token,
            expected_state_revision=lease_a.state_revision, input_hash="h1",
            next_state="waiting_for_agent",
            outbox_type="peer_message", outbox_payload={"q": "handle this?"},
            outbox_idempotency_key="dispatch_1",  # same key — must NOT double-deliver
        ))
    # Still exactly one outbox event — no duplicate delivery across handover.
    assert await _outbox_count(session, task_id, "dispatch_1") == 1

    # Worker B resumes correctly from the current revision.
    await commit_step(session, StepRequest(
        task_id=task_id, step_id="resume", fencing_token=lease_b.fencing_token,
        expected_state_revision=lease_b.state_revision, input_hash="h2",
        next_state="running",
    ))
    state = (await session.execute(
        text("SELECT state FROM durable_tasks WHERE id=:t"), {"t": task_id},
    )).scalar()
    assert state == "running"


async def test_cancellation_blocks_further_dispatch(session):
    """Owner cancellation (authority independent of mandate) stops new work."""
    task = await _seed(session)
    task_id = task.id
    lease = await acquire_lease(session, task.id)

    # Owner cancels.
    await request_cancel(session, task.id)

    # Any further step under the held lease fails closed.
    with pytest.raises(StaleLeaseError):
        await commit_step(session, StepRequest(
            task_id=task.id, step_id="after_cancel", fencing_token=lease.fencing_token,
            expected_state_revision=lease.state_revision, input_hash="h1",
            next_state="running",
        ))

    # A cancelled task cannot be re-leased.
    with pytest.raises(LeaseUnavailableError):
        await acquire_lease(session, task_id)
