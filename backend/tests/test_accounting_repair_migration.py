"""A migration neither repairs balances by inference nor discards repair receipts."""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.durable import ModelAccountingRepair, ModelCall
from tests.conftest import requires_pg
from tests.test_model_allocation_migration import seed_call
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_upgrade_does_not_invent_repair_authority_or_change_legacy_usage(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        call_id, _ = seed_call(session)
    migrate("downgrade", "9f78b053e4a6")
    migrate("upgrade", "head")
    with Session(engine) as session:
        receipt = session.get(ModelCall, call_id)
        assert receipt.state == "uncertain" and receipt.reserved_tokens == 30
        assert receipt.allowance_status == "unassigned" and receipt.allowance_scope_hash is None
        assert session.scalar(select(func.count()).select_from(ModelAccountingRepair)) == 0


def test_downgrade_preserves_the_exact_recorded_repair(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        call_id, owner_id = seed_call(session)
        record = ModelAccountingRepair(
            call_id=call_id,
            client_operation_id="fixture-repair",
            actor_user_id=owner_id,
            request_hash="r" * 64,
            evidence_reference="fixture/accounting-review",
            evidence_sha256="a" * 64,
            before_snapshot="{}",
            before_hash="b" * 64,
            result_snapshot="{}",
            result_hash="c" * 64,
        )
        session.add(record)
        session.commit()
        record_id = record.id
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    failure = migrate("downgrade", "9f78b053e4a6", success=False)
    assert "cannot preserve model accounting repair evidence" in failure.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
        saved = session.get(ModelAccountingRepair, record_id)
        assert saved.before_hash == "b" * 64 and saved.result_hash == "c" * 64
