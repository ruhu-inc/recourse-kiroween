"""Reconstruction migrations preserve receipts without inventing allocation evidence."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.durable import (
    DurableTask,
    ModelAllocationReconstruction,
    ModelCall,
    ProcessingJob,
)
from app.models.identity import AgentIdentity
from app.models.network import AgentMessage, NetworkThread
from tests.conftest import requires_pg
from tests.test_step_migration import _seed
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def seed_call(session):
    task_id, _, _ = _seed(session)
    task = session.get(DurableTask, task_id)
    peer = AgentIdentity(
        owner_user_id=task.owner_user_id, agent_type="lawyer", display_name="Fixture"
    )
    session.add(peer)
    session.flush()
    thread = NetworkThread(initiator_agent_id=task.agent_id, recipient_agent_id=peer.id)
    session.add(thread)
    session.flush()
    message = AgentMessage(
        thread_id=thread.id,
        sender_agent_id=task.agent_id,
        recipient_agent_id=peer.id,
        client_message_id="allocation-fixture",
        task_id=task.id,
        message_type="service_query",
        purpose="Fixture",
        payload="{}",
        payload_hash="fixture",
    )
    session.add(message)
    session.flush()
    job = ProcessingJob(message_id=message.id, state="failed")
    session.add(job)
    session.flush()
    receipt = ModelCall(
        task_id=task.id,
        job_id=job.id,
        lease_token=1,
        call_key="fixture",
        input_hash="fixture",
        model="mock/primary",
        location="test_fixture",
        count_source="test_fixture",
        counted_input_tokens=10,
        max_output_tokens=20,
        input_rate_usd_nanos=100,
        output_rate_usd_nanos=200,
        rate_source="test_fixture",
        rate_expires_at=datetime.now(UTC) + timedelta(days=1),
        reserved_tokens=30,
        reserved_cost_usd_nanos=5000,
        state="uncertain",
        allowance_status="unassigned",
    )
    session.add(receipt)
    session.commit()
    return receipt.id, task.owner_user_id


def test_upgrade_preserves_unallocated_receipts_without_inventing_history(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        call_id, _ = seed_call(session)
    migrate("downgrade", "8e67af42d395")
    migrate("upgrade", "head")
    with Session(engine) as session:
        receipt = session.get(ModelCall, call_id)
        assert receipt.state == "uncertain" and receipt.allowance_status == "unassigned"
        assert receipt.allowance_scope_hash is None
        assert session.scalar(select(func.count()).select_from(ModelAllocationReconstruction)) == 0


def test_downgrade_preserves_recorded_allocation_attestations(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        call_id, owner_id = seed_call(session)
        record = ModelAllocationReconstruction(
            call_id=call_id,
            resolved_by_user_id=owner_id,
            request_hash="r" * 64,
            receipt_snapshot_hash="s" * 64,
            evidence_reference="fixture/historical-scope",
            evidence_sha256="a" * 64,
            scope_snapshot="[]",
            scope_snapshot_hash="h" * 64,
            tokens_reserved=30,
            cost_reserved_usd_nanos=5000,
            tokens_accounted=0,
            cost_accounted_usd_nanos=0,
        )
        session.add(record)
        session.commit()
        record_id = record.id
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    failure = migrate("downgrade", "8e67af42d395", success=False)
    assert "cannot preserve allocation reconstruction evidence" in failure.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
        assert session.get(ModelAllocationReconstruction, record_id).tokens_reserved == 30
