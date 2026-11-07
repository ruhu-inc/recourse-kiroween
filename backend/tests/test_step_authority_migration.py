"""Audit rows are synthetic fixtures; downgrade must never discard them."""
import json

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.durable import AuthorityDecision, DurableTask
from app.services.durable_step import hash_payload
from tests.conftest import requires_pg
from tests.test_step_migration import _seed
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_recorded_authority_refuses_lossy_downgrade(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        task_id, step_id, _ = _seed(session)
        task = session.get(DurableTask, task_id)
        snapshot = {"schema": "synthetic-migration-fixture", "task_id": task_id}
        session.add(AuthorityDecision(
            step_commit_id=step_id, task_id=task_id, actor_agent_id=task.agent_id,
            owner_user_id=task.owner_user_id, action_type="synthetic_fixture", decision="deny",
            reason_codes='["migration_fixture"]', snapshot=json.dumps(snapshot),
            snapshot_hash=hash_payload(snapshot),
        ))
        session.commit()
        original_head = session.scalar(text("SELECT version_num FROM alembic_version"))
    result = migrate("downgrade", "2e781db934a6", success=False)
    assert "cannot preserve recorded step authority" in result.stderr
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(AuthorityDecision)) == 1
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == original_head
