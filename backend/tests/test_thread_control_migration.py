"""Migration preserves explicit control evidence and grants no legacy authority."""
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.durable import DurableTask
from app.models.network import HumanReview, ProfessionalThreadControl, ThreadControlOperation
from tests.conftest import requires_pg
from tests.test_review_step_migration import seed_review
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_existing_threads_gain_no_invented_takeover_or_approved_summary(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        review_id, _ = seed_review(session)
    migrate("downgrade", "4ac02f9d8316")
    migrate("upgrade", "head")
    with Session(engine) as session:
        assert session.get(HumanReview, review_id).state == "pending"
        assert session.scalar(select(func.count()).select_from(ProfessionalThreadControl)) == 0
        assert session.scalar(select(func.count()).select_from(ThreadControlOperation)) == 0


@pytest.mark.parametrize("evidence", ["control", "operation"])
def test_downgrade_refuses_to_discard_human_control_evidence(request, evidence):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        review_id, _ = seed_review(session)
        review = session.get(HumanReview, review_id)
        task = session.get(DurableTask, review.task_id)
        if evidence == "control":
            session.add(ProfessionalThreadControl(thread_id=review.thread_id,
                review_id=review.id, controller_user_id=task.owner_user_id,
                mode="human", revision=1))
        else:
            session.add(ThreadControlOperation(thread_id=review.thread_id,
                review_id=review.id, actor_user_id=task.owner_user_id, task_id=task.id,
                originating_message_id=review.originating_message_id,
                client_operation_id="retained", action="takeover", expected_revision=0,
                exchange_hash="e" * 64, input_text="", intent_hash="i" * 64))
        session.commit()
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    outcome = migrate("downgrade", "4ac02f9d8316", success=False)
    assert "cannot preserve" in outcome.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
