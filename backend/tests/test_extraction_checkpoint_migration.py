"""Upgrades invent no model work; downgrades retain private stage evidence."""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.conversation import ConversationExtraction, ConversationRequest, ConversationTurn
from app.models.durable import ApplicationStepCommit, DurableTask
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Inquiry
from tests.conftest import requires_pg
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_upgrade_invents_no_extraction_or_continuation(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "7d569e31c284")
    migrate("upgrade", "head")
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(ConversationExtraction)) == 0


def test_downgrade_preserves_saved_extraction_evidence(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        user = User(auth_subject="synthetic_extraction_owner", display_name="Fixture")
        session.add(user)
        session.flush()
        agent = AgentIdentity(owner_user_id=user.id, agent_type="personal", display_name="Fixture")
        inquiry = Inquiry(owner_user_id=user.id)
        session.add_all([agent, inquiry])
        session.flush()
        task = DurableTask(
            owner_user_id=user.id,
            agent_id=agent.id,
            matter_id=inquiry.id,
            goal="Synthetic private request",
        )
        turn = ConversationTurn(
            inquiry_id=inquiry.id, owner_user_id=user.id, role="user", text="Fixture input"
        )
        session.add_all([task, turn])
        session.flush()
        request = ConversationRequest(
            inquiry_id=inquiry.id,
            owner_user_id=user.id,
            task_id=task.id,
            user_turn_id=turn.id,
            client_request_id="fixture",
            input_hash="i" * 64,
            context_hash="c" * 64,
            max_tokens=100,
            max_cost_usd_nanos=100,
        )
        step = ApplicationStepCommit(
            task_id=task.id,
            step_id="fixture",
            fencing_token=1,
            input_hash="c" * 64,
            state_after="running",
        )
        session.add_all([request, step])
        session.flush()
        artifact = ConversationExtraction(
            request_id=request.id,
            step_commit_id=step.id,
            candidates='{"facts":[]}',
            candidates_hash="a" * 64,
            next_call_sequence=1,
        )
        session.add(artifact)
        session.commit()
        identity = artifact.id
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    result = migrate("downgrade", "7d569e31c284", success=False)
    assert "cannot preserve private extraction evidence" in result.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
        assert session.get(ConversationExtraction, identity).candidates == '{"facts":[]}'
