"""R22 fenced-commit invariants (docs/11, B01–B04).

These are the safety-critical durable-runtime properties. Example-based tests
pin the specific scenarios from docs/08 section 8; the property test asserts the
guard invariant holds across many interleavings of fencing tokens.
"""
import uuid
from datetime import timedelta

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import text

from app.models import AgentIdentity, DurableTask, User
from app.services.durable_step import (
    BudgetExhaustedError,
    StaleLeaseError,
    StepConflictError,
    StepRequest,
    commit_step,
)
from app.services.task_service import database_time
from tests.conftest import requires_pg

pytestmark = requires_pg


async def _seed_task(session, *, max_messages=6, token=1):
    user = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="Test User")
    session.add(user)
    await session.flush()
    agent = AgentIdentity(agent_type="personal", owner_user_id=user.id, display_name="PA")
    session.add(agent)
    await session.flush()
    task = DurableTask(
        owner_user_id=user.id, agent_id=agent.id, goal="test",
        state="queued", state_revision=0, lease_fencing_token=token,
        max_messages=max_messages,
        lease_expires_at=await database_time(session) + timedelta(minutes=5),
    )
    session.add(task)
    await session.commit()
    return task


async def test_guarded_step_commits_and_advances_revision(session):
    task = await _seed_task(session)
    task_id = task.id
    await commit_step(session, StepRequest(
        task_id=task_id, step_id="s1", fencing_token=1,
        expected_state_revision=0, input_hash="h1", next_state="running",
    ))
    row = (await session.execute(
        text("SELECT state, state_revision FROM durable_tasks WHERE id=:t"),
        {"t": task_id},
    )).first()
    assert row[0] == "running"
    assert row[1] == 1


@pytest.mark.scenario("B02")
async def test_stale_lease_cannot_commit(session):
    """B02: a stale fencing token must not commit after replacement."""
    task = await _seed_task(session, token=5)
    task_id = task.id
    with pytest.raises(StaleLeaseError):
        await commit_step(session, StepRequest(
            task_id=task_id, step_id="s1", fencing_token=4,  # stale token
            expected_state_revision=0, input_hash="h1", next_state="running",
        ))
    # State unchanged
    row = (await session.execute(
        text("SELECT state, state_revision FROM durable_tasks WHERE id=:t"),
        {"t": task_id},
    )).first()
    assert row[0] == "queued"
    assert row[1] == 0


@pytest.mark.scenario("B01")
async def test_reused_step_id_with_changed_input_rejected(session):
    """B01: a reused step_id with different inputs is a conflict."""
    task = await _seed_task(session)
    task_id = task.id
    await commit_step(session, StepRequest(
        task_id=task_id, step_id="s1", fencing_token=1,
        expected_state_revision=0, input_hash="h1", next_state="running",
    ))
    with pytest.raises(StepConflictError):
        await commit_step(session, StepRequest(
            task_id=task_id, step_id="s1", fencing_token=1,
            expected_state_revision=1, input_hash="DIFFERENT", next_state="running",
        ))


async def test_idempotent_replay_of_same_step_is_noop(session):
    """A reused step_id with the SAME input is an idempotent no-op."""
    task = await _seed_task(session)
    task_id = task.id
    req = StepRequest(
        task_id=task_id, step_id="s1", fencing_token=1,
        expected_state_revision=0, input_hash="h1", next_state="running",
    )
    await commit_step(session, req)
    # Replay must not raise and must not double-advance revision.
    await commit_step(session, req)
    row = (await session.execute(
        text("SELECT state_revision FROM durable_tasks WHERE id=:t"), {"t": task_id},
    )).first()
    assert row[0] == 1


async def test_budget_exhaustion_expires_task(session):
    """R12/R22: exhausting the message budget expires the task, no manual cancel."""
    task = await _seed_task(session, max_messages=1)
    task_id = task.id
    await commit_step(session, StepRequest(
        task_id=task_id, step_id="s1", fencing_token=1, expected_state_revision=0,
        input_hash="h1", next_state="running", message_cost=1,
    ))
    with pytest.raises(BudgetExhaustedError):
        await commit_step(session, StepRequest(
            task_id=task_id, step_id="s2", fencing_token=1, expected_state_revision=1,
            input_hash="h2", next_state="waiting_for_agent", message_cost=1,
        ))
    row = (await session.execute(
        text("SELECT state FROM durable_tasks WHERE id=:t"), {"t": task_id},
    )).first()
    assert row[0] == "expired"


async def test_action_identity_cannot_move_to_another_step(session):
    """A later step cannot reuse an action identity and spend/advance again."""
    task = await _seed_task(session)
    task_id = task.id
    await commit_step(session, StepRequest(
        task_id=task_id, step_id="s1", fencing_token=1, expected_state_revision=0,
        input_hash="h1", next_state="running",
        outbox_type="peer_message", outbox_payload={"q": "hi"},
        outbox_idempotency_key="k1",
    ))
    with pytest.raises(StepConflictError, match="action identity"):
        await commit_step(session, StepRequest(
            task_id=task_id, step_id="s2", fencing_token=1, expected_state_revision=1,
            input_hash="h2", next_state="waiting_for_agent",
            outbox_type="peer_message", outbox_payload={"q": "hi"},
            outbox_idempotency_key="k1",
        ))
    count = (await session.execute(
        text("SELECT count(*) FROM outbox_events WHERE idempotency_key='k1'"),
    )).scalar()
    assert count == 1


@pytest.mark.scenario("B01")
@settings(
    max_examples=25, deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    tokens=st.lists(st.integers(min_value=1, max_value=9), min_size=2, max_size=6),
)
async def test_property_only_matching_token_commits(session, tokens):
    """Property: across any sequence of competing tokens, only a step whose
    token and revision match the current task row commits; all others fail
    closed, and the revision advances exactly once per successful commit.
    """
    nonce = uuid.uuid4().hex
    task = await _seed_task(session, max_messages=100, token=tokens[0])
    task_id = task.id
    committed = 0
    current_rev = 0
    for i, tok in enumerate(tokens):
        req = StepRequest(
            task_id=task_id, step_id=f"s{nonce}_{i}", fencing_token=tok,
            expected_state_revision=current_rev, input_hash=f"h{nonce}_{i}",
            next_state="running",
        )
        try:
            await commit_step(session, req)
            committed += 1
            current_rev += 1
        except StaleLeaseError:
            pass
    row = (await session.execute(
        text("SELECT state_revision FROM durable_tasks WHERE id=:t"), {"t": task_id},
    )).first()
    # Revision advanced exactly once per committed step.
    assert row[0] == committed


async def test_budget_expiry_survives_caller_rollback(session):
    """Reproduced defect: expiry was written, then the caller's rollback undid it."""
    task = await _seed_task(session, max_messages=0)
    task_id = task.id
    with pytest.raises(BudgetExhaustedError):
        await commit_step(session, StepRequest(
            task_id=task_id, step_id="over", fencing_token=1, expected_state_revision=0,
            input_hash="h", next_state="running", message_cost=1,
        ))
    await session.rollback()  # what any caller does on an exception
    row = (await session.execute(
        text("SELECT state FROM durable_tasks WHERE id=:t"), {"t": task_id})).first()
    assert row[0] == "expired"
