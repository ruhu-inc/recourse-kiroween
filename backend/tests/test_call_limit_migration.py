"""Call limits preserve unknown grants and recorded instruction hashes."""

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.durable import DurableTask, ModelCall
from tests.conftest import requires_pg
from tests.test_model_allocation_migration import seed_call
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_upgrade_preserves_unknown_count_grants_and_actual_paid_receipts(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        call_id, _ = seed_call(session)
        task_id = session.get(ModelCall, call_id).task_id
    migrate("downgrade", "d3bcf49728ea")
    migrate("upgrade", "head")
    with Session(engine) as session:
        assert session.get(DurableTask, task_id).max_model_calls is None
        assert session.get(ModelCall, call_id).state == "uncertain"
        assert session.scalar(text("SELECT count(*) FROM model_calls")) == 1


def test_downgrade_refuses_to_discard_a_recorded_call_limit(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        call_id, _ = seed_call(session)
        task = session.get(DurableTask, session.get(ModelCall, call_id).task_id)
        task.max_model_calls = 2
        task_id = task.id
        session.commit()
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    result = migrate("downgrade", "d3bcf49728ea", success=False)
    assert "cannot preserve recorded model-call limits" in result.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
        assert session.get(DurableTask, task_id).max_model_calls == 2
