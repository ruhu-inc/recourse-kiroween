"""Message budgets preserve earlier history without inventing owner accounting."""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.message_budget import (
    MessageAdmission,
    MessageAllowance,
    MessageBudgetEpoch,
    MessageBudgetLegacyMessage,
    MessageBudgetPolicy,
    MessageBudgetVersion,
    MessageSenderGuard,
)
from app.models.network import AgentMessage
from tests.conftest import requires_pg
from tests.test_model_allocation_migration import seed_call
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_upgrade_does_not_backfill_unknown_owner_or_control_authority(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        seed_call(session)
        message_id = session.scalar(select(AgentMessage.id))
    migrate("downgrade", "e4cda50839fb")
    migrate("upgrade", "head")
    with Session(engine) as session:
        assert session.get(AgentMessage, message_id) is not None
        for model in (
            MessageAdmission,
            MessageAllowance,
            MessageBudgetPolicy,
            MessageBudgetVersion,
            MessageBudgetEpoch,
            MessageBudgetLegacyMessage,
            MessageSenderGuard,
        ):
            assert session.scalar(select(func.count()).select_from(model)) == 0


def test_downgrade_refuses_to_discard_committed_message_receipts(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        seed_call(session)
        message_id = session.scalar(select(AgentMessage.id))
        session.add(MessageAdmission(message_id=message_id, snapshot="{}", snapshot_hash="h" * 64))
        session.commit()
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    failed = migrate("downgrade", "e4cda50839fb", success=False)
    assert "cannot preserve message budget evidence" in failed.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
        assert session.get(MessageAdmission, message_id).snapshot_hash == "h" * 64
