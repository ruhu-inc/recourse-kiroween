"""Historical paid calls are preserved without fabricating a conditional guard."""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.durable import ModelAdmission, ModelCall
from tests.conftest import requires_pg
from tests.test_model_allocation_migration import seed_call
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_upgrade_does_not_invent_admission_for_historical_paid_or_uncertain_work(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        call_id, _ = seed_call(session)
    migrate("downgrade", "c2abe38617d9")
    migrate("upgrade", "head")
    with Session(engine) as session:
        assert session.get(ModelCall, call_id).state == "uncertain"
        assert session.scalar(select(func.count()).select_from(ModelAdmission)) == 0


def test_downgrade_refuses_to_discard_conditional_admission_evidence(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        call_id, _ = seed_call(session)
        session.add(ModelAdmission(call_id=call_id, snapshot="{}", snapshot_hash="h" * 64))
        session.commit()
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    result = migrate("downgrade", "c2abe38617d9", success=False)
    assert "cannot preserve model admission evidence" in result.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
        assert session.get(ModelAdmission, call_id).snapshot == "{}"
