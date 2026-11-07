"""Synthetic review records test retention, not professional or legal approval."""
import hashlib

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.durable import ApplicationStepCommit, DurableTask
from app.models.identity import AgentIdentity
from app.models.network import AgentMessage, HumanReview, NetworkThread
from app.models.professional import AgentConfiguration, LawyerProfile
from tests.conftest import requires_pg
from tests.test_step_migration import _seed
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def seed_review(session):
    task_id, step_id, _ = _seed(session)
    task = session.get(DurableTask, task_id)
    professional = AgentIdentity(owner_user_id=task.owner_user_id, agent_type="lawyer",
                                 display_name="Synthetic reviewer")
    session.add(professional)
    session.flush()
    profile = LawyerProfile(owner_user_id=task.owner_user_id, agent_id=professional.id,
                            display_name="Synthetic draft profile")
    session.add(profile)
    session.flush()
    config = AgentConfiguration(profile_id=profile.id, agent_id=professional.id,
                                version=1, status="draft", display_name="Synthetic draft")
    thread = NetworkThread(initiator_agent_id=task.agent_id, recipient_agent_id=professional.id)
    session.add_all([config, thread])
    session.flush()
    origin = AgentMessage(thread_id=thread.id, task_id=task.id, sender_agent_id=task.agent_id,
                          recipient_agent_id=professional.id, client_message_id="fixture",
                          message_type="review_request", purpose="Synthetic fixture",
                          payload="{}", payload_hash="a" * 64)
    session.add(origin)
    session.flush()
    draft = "Synthetic migration fixture, not approved for release."
    review = HumanReview(task_id=task_id, thread_id=thread.id, originating_message_id=origin.id,
                         originating_payload_hash=origin.payload_hash, configuration_id=config.id,
                         reviewer_agent_id=professional.id, recipient_agent_id=task.agent_id,
                         content_hash=hashlib.sha256(draft.encode()).hexdigest(),
                         draft_content=draft, state="pending")
    session.add(review)
    session.commit()
    return review.id, step_id


def test_legacy_review_does_not_gain_invented_generation_bindings(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        review_id, _ = seed_review(session)
    migrate("downgrade", "3f9ac5d82710")
    migrate("upgrade", "head")
    with Session(engine) as session:
        review = session.get(HumanReview, review_id)
        assert review.configuration_hash is None and review.input_hash is None
        assert review.scope_jurisdiction is None and review.scope_category is None
        assert review.state == "pending" and review.decided_by_user_id is None


@pytest.mark.parametrize("binding", ["metadata", "step"])
def test_downgrade_refuses_discarding_review_evidence(request, binding):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        review_id, step_id = seed_review(session)
        if binding == "metadata":
            session.get(HumanReview, review_id).input_hash = "b" * 64
        else:
            session.get(ApplicationStepCommit, step_id).review_id = review_id
        session.commit()
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    outcome = migrate("downgrade", "3f9ac5d82710", success=False)
    assert "cannot preserve" in outcome.stderr
    with Session(engine) as session:
        assert session.get(HumanReview, review_id).state == "pending"
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
