"""Pre-review controls retain honest nullable review links across schema upgrades."""
import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.durable import DurableTask
from app.models.identity import AgentIdentity
from app.models.network import (
    AgentMessage,
    NetworkThread,
    ProfessionalThreadControl,
    ThreadControlOperation,
)
from tests.conftest import requires_pg
from tests.test_step_migration import _seed
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


@pytest.mark.parametrize("record", ["control", "operation"])
def test_downgrade_refuses_to_fabricate_a_review_for_existing_control(request, record):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        task_id, _, _ = _seed(session)
        task = session.get(DurableTask, task_id)
        professional = AgentIdentity(owner_user_id=task.owner_user_id, agent_type="lawyer",
                                     display_name="Synthetic professional")
        session.add(professional)
        session.flush()
        thread = NetworkThread(initiator_agent_id=task.agent_id, recipient_agent_id=professional.id)
        session.add(thread)
        session.flush()
        if record == "control":
            session.add(ProfessionalThreadControl(thread_id=thread.id,
                controller_user_id=task.owner_user_id, mode="human", revision=1))
        else:
            origin = AgentMessage(thread_id=thread.id, task_id=task.id,
                sender_agent_id=task.agent_id, recipient_agent_id=professional.id,
                client_message_id="synthetic", message_type="service_query", purpose="Fixture",
                payload="{}", payload_hash="p" * 64)
            session.add(origin)
            session.flush()
            session.add(ThreadControlOperation(thread_id=thread.id, task_id=task.id,
                actor_user_id=task.owner_user_id, originating_message_id=origin.id,
                client_operation_id="synthetic", action="takeover", expected_revision=0,
                exchange_hash="e" * 64, input_text="", intent_hash="i" * 64))
        session.commit()
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    result = migrate("downgrade", "5b347c19a062", success=False)
    assert "cannot preserve conversation control without a review" in result.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
        model = ProfessionalThreadControl if record == "control" else ThreadControlOperation
        assert session.scalar(select(model.review_id)) is None
