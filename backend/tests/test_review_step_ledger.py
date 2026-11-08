"""Exact human decisions and rollback boundaries; synthetic data, not legal validation."""
import hashlib
import json
from dataclasses import replace

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.mock_provider import MockProvider
from app.models.durable import (
    ApplicationStepCommit,
    AuthorityDecision,
    DurableTask,
    ModelCall,
    TaskProjection,
)
from app.models.identity import AgentIdentity, Membership, Organisation
from app.models.inquiry import Inquiry
from app.models.network import AgentMandate, AgentMessage, HumanReview
from app.models.professional import AgentConfiguration, Verification
from app.services import review_service as reviews
from app.services import task_projection
from app.services.durable_step import commit_step, hash_payload
from app.workers import processor
from tests.conftest import SCOPE, requires_pg
from tests.test_model_budget import _work

pytestmark = requires_pg


async def pending(session):
    _, task, claim = await _work(session)
    task_id = task.id
    outcome = await processor.process(session, MockProvider(), claim)
    review = await session.get(HumanReview, outcome["review_id"])
    agent = await session.get(AgentIdentity, review.reviewer_agent_id)
    return task_id, review.id, agent.owner_user_id, review.draft_content


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def human_step(session, review_id):
    return (await session.execute(select(ApplicationStepCommit).where(
        ApplicationStepCommit.review_id == review_id,
    ))).scalar_one()


async def test_exact_approval_records_actor_bindings_and_one_reply_even_after_retry(session):
    task_id, review_id, user_id, text = await pending(session)
    outcome = await reviews.approve(session, review_id=review_id, reviewer_user_id=user_id,
                                     reply_scope=SCOPE, approved_content=text)
    replay = await reviews.approve(session, review_id=review_id, reviewer_user_id=user_id,
                                    reply_scope=SCOPE, approved_content=text)
    assert replay == outcome and outcome.state == "approved"
    step = await human_step(session, review_id)
    decision = (await session.execute(select(AuthorityDecision).where(
        AuthorityDecision.step_commit_id == step.id,
    ))).scalar_one()
    review = await session.get(HumanReview, review_id)
    task = await session.get(DurableTask, task_id)
    authority = json.loads(decision.snapshot)
    assert decision.action_type == "human_review_decision" and decision.decision == "allow"
    assert decision.actor_agent_id == review.reviewer_agent_id != task.agent_id
    assert authority["actor_user_id"] == review.decided_by_user_id == user_id
    assert authority["content_hash"] == hashlib.sha256(text.encode()).hexdigest()
    assert authority["configuration_hash"] == review.configuration_hash
    assert authority["prepared_input_hash"] == review.input_hash
    assert hash_payload(authority) == decision.snapshot_hash == step.authority_hash
    assert text not in decision.snapshot and text not in step.output_snapshot
    assert step.job_id is None and task.state_revision == step.state_revision == 2
    assert task.lease_expires_at is None and task.state == "waiting_for_user"
    assert (await session.get(TaskProjection, task_id)).step_commit_id == step.id
    assert await count(session, ModelCall) == 1 and await count(session, AgentMessage) == 2
    assert await count(session, ApplicationStepCommit) == 2


async def test_rejection_is_negative_and_can_stop_work_under_a_revoked_mandate(session):
    task_id, review_id, user_id, _ = await pending(session)
    task = await session.get(DurableTask, task_id)
    root = await session.get(DurableTask, task.parent_task_id)
    mandate = await session.get(AgentMandate, root.mandate_id)
    mandate.state = "revoked"
    await session.commit()
    outcome = await reviews.reject(session, review_id=review_id, reviewer_user_id=user_id)
    assert await reviews.reject(session, review_id=review_id, reviewer_user_id=user_id) == outcome
    step = await human_step(session, review_id)
    decision = (await session.execute(select(AuthorityDecision).where(
        AuthorityDecision.step_commit_id == step.id,
    ))).scalar_one()
    assert outcome.state == "rejected" and outcome.sent_message_id is None
    assert decision.decision == "deny"
    assert json.loads(decision.snapshot)["permitted_effects"] == ["record_review_decision"]
    assert (await session.get(TaskProjection, task_id)).step_commit_id == step.id
    assert await count(session, AgentMessage) == 1 and await count(session, ModelCall) == 1


@pytest.mark.parametrize("change", ["configuration", "verification", "matter", "input", "legacy"])
async def test_stale_generation_bindings_produce_invalidation_not_approval(session, change):
    task_id, review_id, user_id, content = await pending(session)
    review = await session.get(HumanReview, review_id)
    if change == "configuration":
        config = await session.get(AgentConfiguration, review.configuration_id)
        config.approved_services = "Changed scope"
    elif change == "verification":
        record = (await session.execute(select(Verification))).scalar_one()
        record.state = "revoked"
    elif change == "matter":
        task = await session.get(DurableTask, task_id)
        matter = await session.get(Inquiry, task.matter_id)
        matter.revision += 1
    elif change == "input":
        origin = await session.get(AgentMessage, review.originating_message_id)
        origin.payload = '{"question":"changed"}'
    else:
        review.input_hash = review.configuration_hash = None
    await session.commit()
    with pytest.raises(reviews.ReviewStateError, match="invalidated"):
        await reviews.approve(session, review_id=review_id, reviewer_user_id=user_id,
                              reply_scope=SCOPE, approved_content=content)
    await session.refresh(review)
    assert review.state == "invalidated" and review.sent_message_id is None
    step = await human_step(session, review_id)
    decision = (await session.execute(select(AuthorityDecision).where(
        AuthorityDecision.step_commit_id == step.id,
    ))).scalar_one()
    assert decision.decision == "deny" and decision.actor_agent_id == review.reviewer_agent_id
    assert await count(session, AgentMessage) == 1
    assert (await session.get(TaskProjection, task_id)).step_commit_id == step.id


async def test_stale_revision_rolls_back_lease_without_staging_reply(session, monkeypatch):
    task_id, review_id, user_id, content = await pending(session)
    task = await session.get(DurableTask, task_id)
    fence = task.lease_fencing_token
    writes = []

    async def stale(connection, req, *, authorize, apply):
        async def observed():
            writes.append(True)
            return await apply()
        return await commit_step(connection, replace(req, expected_state_revision=99),
                                 authorize=authorize, apply=observed)

    monkeypatch.setattr(reviews, "commit_step", stale)
    with pytest.raises(reviews.ReviewStateError, match="task changed"):
        await reviews.approve(session, review_id=review_id, reviewer_user_id=user_id,
                              reply_scope=SCOPE, approved_content=content)
    task = await session.get(DurableTask, task_id, populate_existing=True)
    assert task.lease_fencing_token == fence and task.state_revision == 1
    assert not writes and (await session.get(HumanReview, review_id)).state == "pending"
    assert await count(session, ApplicationStepCommit) == 1
    assert await count(session, AgentMessage) == 1


async def test_failure_after_staging_reply_rolls_back_review_step_and_lease(session, monkeypatch):
    task_id, review_id, user_id, content = await pending(session)
    task = await session.get(DurableTask, task_id)
    fence = task.lease_fencing_token
    original = reviews._stage_reply

    async def interrupted(*args, **kwargs):
        await original(*args, **kwargs)
        raise RuntimeError("synthetic crash before human decision commit")

    monkeypatch.setattr(reviews, "_stage_reply", interrupted)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await reviews.approve(session, review_id=review_id, reviewer_user_id=user_id,
                              reply_scope=SCOPE, approved_content=content)
    assert await count(session, ApplicationStepCommit) == 1
    assert await count(session, AuthorityDecision) == 1
    assert await count(session, AgentMessage) == 1 and await count(session, ModelCall) == 1
    assert (await session.get(HumanReview, review_id)).state == "pending"
    assert (await session.get(DurableTask, task_id)).lease_fencing_token == fence


async def test_post_commit_retry_recovers_progress_without_a_second_approval(session, monkeypatch):
    task_id, review_id, user_id, content = await pending(session)
    original = task_projection.recover_review

    async def interrupted(*args, **kwargs):
        raise RuntimeError("synthetic crash before human progress projection")

    monkeypatch.setattr(task_projection, "recover_review", interrupted)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await reviews.approve(session, review_id=review_id, reviewer_user_id=user_id,
                              reply_scope=SCOPE, approved_content=content)
    assert (await session.get(HumanReview, review_id)).state == "approved"
    step = await human_step(session, review_id)
    step_id = step.id
    assert step.projection_state == "pending"
    monkeypatch.setattr(task_projection, "recover_review", original)
    outcome = await reviews.approve(session, review_id=review_id, reviewer_user_id=user_id,
                                     reply_scope=SCOPE, approved_content=content)
    assert outcome.state == "approved"
    assert (await session.get(TaskProjection, task_id)).step_commit_id == step_id
    assert await count(session, AgentMessage) == await count(session, ApplicationStepCommit) == 2


async def test_membership_revocation_prevents_any_decision(session, monkeypatch):
    task_id, review_id, user_id, content = await pending(session)
    review = await session.get(HumanReview, review_id)
    agent = await session.get(AgentIdentity, review.reviewer_agent_id)
    org = Organisation(name="Synthetic firm", org_type="firm")
    session.add(org)
    await session.flush()
    agent.owner_user_id, agent.owner_org_id = None, org.id
    member = Membership(user_id=user_id, organisation_id=org.id, role="reviewer",
                        permissions="review", status="active")
    session.add(member)
    await session.commit()
    member_id = member.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    original = reviews.stage_lease

    async def revoke_after_lease(*args, **kwargs):
        lease = await original(*args, **kwargs)
        async with maker() as other:
            current = await other.get(Membership, member_id)
            current.status = "revoked"
            await other.commit()
        return lease

    monkeypatch.setattr(reviews, "stage_lease", revoke_after_lease)
    with pytest.raises(reviews.ReviewAuthorityError):
        await reviews.approve(session, review_id=review_id, reviewer_user_id=user_id,
                              reply_scope=SCOPE, approved_content=content)
    assert (await session.get(HumanReview, review_id)).state == "pending"
    assert (await session.get(DurableTask, task_id)).state_revision == 1
    assert await count(session, AgentMessage) == 1 and await count(session, AuthorityDecision) == 1
