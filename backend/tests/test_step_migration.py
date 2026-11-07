"""Legacy execution records remain explicit; incompatible downgrades preserve history."""
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.models.durable import ApplicationStepCommit, DurableTask, OutboxEvent
from app.models.identity import AgentIdentity, User
from tests.conftest import TEST_DB_URL, requires_pg

pytestmark = requires_pg


@pytest.fixture
def migrated_schema():
    backend = Path(__file__).resolve().parents[1]
    base = make_url(TEST_DB_URL).set(drivername="postgresql")
    schema = "recourse_step_" + uuid.uuid4().hex
    scoped = base.set(query={**base.query, "options": f"-csearch_path={schema}"})
    env = {**os.environ, "DATABASE_URL": scoped.render_as_string(hide_password=False)}

    def migrate(operation, revision, *, success=True):
        result = subprocess.run(  # noqa: S603 - fixed Alembic operations; no shell or user input
            [sys.executable, "-m", "alembic", operation, revision], cwd=backend, env=env,
            capture_output=True, text=True, timeout=60, check=False,
        )
        assert (result.returncode == 0) == success, result.stderr
        return result

    with psycopg.connect(base.render_as_string(hide_password=False), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    engine = create_engine(scoped.set(drivername="postgresql+psycopg"))
    try:
        migrate("upgrade", "head")
        yield engine, migrate
    finally:
        engine.dispose()
        with psycopg.connect(base.render_as_string(hide_password=False), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def _seed(session):
    owner = User(auth_subject="fixture_owner", display_name="Synthetic owner")
    session.add(owner)
    session.flush()
    agent = AgentIdentity(owner_user_id=owner.id, agent_type="personal", display_name="Fixture")
    session.add(agent)
    session.flush()
    task = DurableTask(owner_user_id=owner.id, agent_id=agent.id, goal="Synthetic execution",
        state="waiting_for_agent", state_revision=3, lease_fencing_token=5,
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=5), messages_used=1)
    session.add(task)
    session.flush()
    step = ApplicationStepCommit(task_id=task.id, step_id="dispatch", fencing_token=5,
        input_hash="i" * 64, request_hash="r" * 64, state_after="waiting_for_agent")
    session.add(step)
    session.flush()
    event = OutboxEvent(task_id=task.id, step_commit_id=step.id, type="peer_message",
        payload='{"fixture":true}', payload_hash="p" * 64, idempotency_key="original_action",
        status="reconciliation_required")
    session.add(event)
    session.flush()
    ids = task.id, step.id, event.id
    session.commit()
    return ids


def test_legacy_rows_do_not_gain_an_inferred_lease_intent_hash_or_action_binding(migrated_schema):
    engine, migrate = migrated_schema
    with Session(engine) as session:
        task_id, step_id, event_id = _seed(session)
    migrate("downgrade", "0a4e95d6c821")
    migrate("upgrade", "head")
    with Session(engine) as session:
        task = session.get(DurableTask, task_id)
        step = session.get(ApplicationStepCommit, step_id)
        event = session.get(OutboxEvent, event_id)
        assert task.lease_expires_at is None and task.lease_fencing_token == 5
        assert task.state_revision == 3 and task.messages_used == 1
        assert step.request_hash is None and step.input_hash == "i" * 64
        assert event.step_commit_id is None and event.status == "reconciliation_required"
        assert event.payload == '{"fixture":true}' and event.idempotency_key == "original_action"


def test_downgrade_refuses_to_collapse_distinct_task_scoped_step_ids(migrated_schema):
    engine, migrate = migrated_schema
    with Session(engine) as session:
        original_id, _, _ = _seed(session)
        original = session.get(DurableTask, original_id)
        other = DurableTask(owner_user_id=original.owner_user_id, agent_id=original.agent_id,
                            goal="Another synthetic task")
        session.add(other)
        session.flush()
        session.add(ApplicationStepCommit(task_id=other.id, step_id="dispatch", fencing_token=1,
            input_hash="n" * 64, request_hash="s" * 64, state_after="running"))
        session.commit()
        original_head = session.scalar(text("SELECT version_num FROM alembic_version"))
    result = migrate("downgrade", "0a4e95d6c821", success=False)
    assert "cannot preserve task-scoped step identities" in result.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == original_head
        assert session.scalar(select(func.count()).select_from(ApplicationStepCommit)) == 2
        assert {r.request_hash for r in session.scalars(select(ApplicationStepCommit))} == {
            "r" * 64, "s" * 64,
        }
