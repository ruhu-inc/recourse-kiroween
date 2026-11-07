"""Usage review migrations preserve original decisions and invent no follow-ups."""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.durable import ModelCall, ModelUsageDisputeDecision, ModelUsageResolution
from tests.conftest import requires_pg
from tests.test_model_allocation_migration import seed_call
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def seed_resolution(session):
    call_id, owner_id = seed_call(session)
    receipt = session.get(ModelCall, call_id)
    receipt.state = "usage_disputed"
    receipt.accounted_tokens, receipt.accounted_cost_usd_nanos = 13, 1600
    resolution = ModelUsageResolution(
        call_id=call_id,
        resolved_by_user_id=owner_id,
        request_hash="r" * 64,
        receipt_snapshot_hash="s" * 64,
        evidence_reference="fixture/original-review",
        evidence_sha256="a" * 64,
        outcome="no_execution",
        reported_input_tokens=0,
        reported_output_tokens=0,
        tokens_accounted=0,
        cost_accounted_usd_nanos=0,
    )
    session.add(resolution)
    session.commit()
    return call_id, owner_id, resolution.id


def test_upgrade_does_not_close_existing_disputes_or_invent_reviews(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        call_id, _, resolution_id = seed_resolution(session)
    migrate("downgrade", "a089c164f5b7")
    migrate("upgrade", "head")
    with Session(engine) as session:
        assert session.get(ModelCall, call_id).state == "usage_disputed"
        assert session.get(ModelUsageResolution, resolution_id).outcome == "no_execution"
        assert session.scalar(select(func.count()).select_from(ModelUsageDisputeDecision)) == 0


def test_downgrade_preserves_original_and_followup_decisions(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        call_id, owner_id, resolution_id = seed_resolution(session)
        record = ModelUsageDisputeDecision(
            call_id=call_id,
            resolution_id=resolution_id,
            revision=1,
            client_operation_id="fixture-followup",
            actor_user_id=owner_id,
            request_hash="r" * 64,
            outcome="reported_usage",
            reported_input_tokens=10,
            reported_output_tokens=3,
            tokens_covered=13,
            cost_covered_usd_nanos=1600,
            evidence_reference="fixture/dispute-review",
            evidence_sha256="b" * 64,
            before_snapshot="{}",
            before_hash="a" * 64,
            result_snapshot="{}",
            result_hash="c" * 64,
        )
        session.add(record)
        session.commit()
        record_id = record.id
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    failed = migrate("downgrade", "a089c164f5b7", success=False)
    assert "cannot preserve usage dispute evidence" in failed.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
        assert session.get(ModelUsageDisputeDecision, record_id).tokens_covered == 13
        assert session.get(ModelUsageResolution, resolution_id).tokens_accounted == 0
