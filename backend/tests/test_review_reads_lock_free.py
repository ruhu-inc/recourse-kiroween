# ruff: noqa: F811 - pytest injects the imported shared fixtures by name.
"""The review inbox and conversation reads take no row locks (Requirement 23.7/23.8).

A decision still locks and re-checks everything, so a stale "available" never approves."""
import asyncio

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import session as db_session
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.durable import DurableTask
from app.models.identity import AgentIdentity, Membership, User
from app.models.inquiry import Inquiry
from app.models.network import HumanReview, NetworkThread
from app.models.professional import AgentConfiguration, LawyerProfile, Verification
from app.services import professional_agent as pa
from app.services import review_service, task_service, thread_control
from tests.conftest import (
    SCOPE,
    TEST_DB_URL,
    enable_autonomous_release,  # noqa: F401
    inbound_request,
    personal_agent,
    published_professional,
    requires_pg,
)
from tests.conftest import auth_headers as _auth
from tests.test_api_professional import client  # noqa: F401

pytestmark = requires_pg


@pytest_asyncio.fixture
async def world(session):
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    async with maker() as s:
        lawyer, firm, profile, config = await published_professional(
            s, action_modes={"review_request": "human_required"})
        me = await personal_agent(s)
        _, inbound = await inbound_request(s, personal=me, professional=firm,
                                           message_type="review_request")
        await pa.handle_request(s, MockProvider(), inbound=inbound, jurisdiction="j")
        review = (await s.execute(select(HumanReview))).scalar_one()
        task = (await task_service.task_chain(s, review.task_id))[-1]
        ids = {
            "review": review.id, "thread": review.thread_id, "task": task.id,
            "profile": profile.id, "config": config.id, "firm": firm.id,
            "matter": task.matter_id, "lawyer": lawyer.id, "sub": lawyer.auth_subject,
        }
        await s.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c, maker, ids
    await engine.dispose()


# (model, id key) of every row a read must not lock.
def _probe_rows(ids):
    return [
        (Inquiry, ids["matter"]), (DurableTask, ids["task"]), (HumanReview, ids["review"]),
        (LawyerProfile, ids["profile"]), (AgentConfiguration, ids["config"]),
        (AgentIdentity, ids["firm"]), (NetworkThread, ids["thread"]),
    ]


async def _reads(maker, ids):
    """Every advisory read, on one open (uncommitted) transaction."""
    s = maker()
    session = await s.__aenter__()
    entry = await review_service.inbox_view(session, ids["review"], ids["lawyer"])
    assert entry is not None and entry.content_available
    ctx = await thread_control.context(session, ids["review"], ids["lawyer"])
    assert ctx["can_reply"]
    ctx2 = await thread_control.context_for_thread(session, ids["thread"], ids["lawyer"])
    assert ctx2["thread_id"] == ids["thread"]
    return s, session


async def test_reads_leave_no_row_locks(world):
    _, maker, ids = world
    reader, _session = await _reads(maker, ids)
    try:
        async with maker() as probe:
            for model, row_id in _probe_rows(ids):
                table = model.__tablename__
                # NOWAIT fails if the open reader holds any conflicting row lock.
                await probe.execute(
                    text(f"SELECT 1 FROM {table} WHERE id = :i FOR UPDATE NOWAIT"),  # noqa: S608
                    {"i": row_id})
            verifications = (await probe.execute(
                text("SELECT id FROM verifications WHERE profile_id = :p FOR UPDATE NOWAIT"),
                {"p": ids["profile"]})).all()
            assert verifications
            await probe.rollback()
    finally:
        await reader.__aexit__(None, None, None)


async def test_reads_do_not_wait_for_a_writer(world):
    client, maker, ids = world
    async with maker() as writer:
        # A client correction / worker step: matter, task chain, review and authority rows.
        await task_service.task_chain(writer, ids["task"], lock=True)
        for model, row_id in _probe_rows(ids)[2:]:
            await writer.execute(select(model).where(model.id == row_id).with_for_update())
        await writer.execute(select(Verification).where(
            Verification.profile_id == ids["profile"]).with_for_update())
        async with maker() as reader:
            await reader.execute(text("SET LOCAL lock_timeout = '300ms'"))
            entry = await review_service.inbox_view(reader, ids["review"], ids["lawyer"])
            assert entry is not None and entry.content_available
            await thread_control.context(reader, ids["review"], ids["lawyer"])
            await thread_control.context_for_thread(reader, ids["thread"], ids["lawyer"])
        # The same through HTTP: a lock wait would stall past the timeout.
        headers = _auth(ids["sub"])
        inbox = await asyncio.wait_for(client.get("/v1/reviews/inbox", headers=headers), 5)
        assert inbox.status_code == 200 and inbox.json()["reviews"][0]["content_available"]
        for url in (f"/v1/reviews/{ids['review']}/conversation",
                    f"/v1/professional-conversations/{ids['thread']}"):
            response = await asyncio.wait_for(client.get(url, headers=headers), 5)
            assert response.status_code == 200, response.text
        await writer.rollback()


async def test_reads_write_nothing(world):
    _, maker, ids = world
    async with maker() as s:
        before = (await s.execute(text(
            "SELECT (SELECT count(*) FROM delegation_guards), "
            "(SELECT count(*) FROM delegation_executions)"))).one()
        reader, _ = await _reads(maker, ids)
        await reader.__aexit__(None, None, None)
        after = (await s.execute(text(
            "SELECT (SELECT count(*) FROM delegation_guards), "
            "(SELECT count(*) FROM delegation_executions)"))).one()
        assert before == after


async def test_decision_after_read_refuses_a_stale_review(world):
    client, maker, ids = world
    headers = _auth(ids["sub"])
    entry = (await client.get("/v1/reviews/inbox", headers=headers)).json()["reviews"][0]
    assert entry["content_available"]
    async with maker() as s:  # the client pauses the task after the read
        (await s.get(DurableTask, ids["task"])).state = "paused"
        await s.commit()
    approved = await client.post(
        f"/v1/reviews/{ids['review']}/approve", headers=headers,
        json={"reply_scope": SCOPE, "approved_content": entry["draft_content"]})
    assert approved.status_code == 409, approved.text
    async with maker() as s:
        review = await s.get(HumanReview, ids["review"])
        assert review.state != "approved" and review.sent_message_id is None


async def test_private_drafts_go_to_the_assigned_reviewer_only(world):
    client, maker, ids = world
    from app.api import reviews as reviews_api
    async with maker() as s:
        review = await s.get(HumanReview, ids["review"])
        review.state = review_service.PREPARED_PRIVATE
        await s.commit()
        owned = [ids["firm"]]
        mine = await reviews_api._private_drafts(s, ids["lawyer"], owned)
        assert [d.review_id for d in mine] == [ids["review"]]
        # A colleague without ownership is refused by the same reviewer check.
        colleague = User(auth_subject="colleague", display_name="c")
        s.add(colleague)
        await s.flush()
        assert await reviews_api._private_drafts(s, colleague.id, owned) == []


async def test_policy_prepared_review_hidden_from_an_unassigned_review_holder(
    client, session, enable_autonomous_release,
):
    """A prepare-only draft under a delegation policy now opens a pending review,
    still visible only to the assigned reviewer."""
    from app.workers import processor
    from tests.test_advanced_delegation import built, request_job
    headers, profile, _ = await built(client, session, mode="prepare_only", firm=True)
    _, _, job = await request_job(session, profile)
    result = await processor.process(
        session, MockProvider(), await processor.claim_job(session, job.id))
    agent = await session.get(AgentIdentity, profile["agent_id"])
    assigned = (await client.get("/v1/professional/firms", headers=headers)).json()["user_id"]
    outsider = User(auth_subject="firm-colleague-2", display_name="colleague")
    session.add(outsider)
    await session.flush()
    session.add(Membership(user_id=outsider.id, organisation_id=agent.owner_org_id,
                           role="staff", permissions="review", status="active"))
    await session.commit()
    assert (await session.execute(select(HumanReview).where(
        HumanReview.state == review_service.PREPARED_PRIVATE))).scalar_one_or_none() is None
    review = (await session.execute(select(HumanReview).where(
        HumanReview.reviewer_agent_id == agent.id,
        HumanReview.state == review_service.PENDING))).scalar_one_or_none()
    assert review is not None, result
    seen = await review_service.inbox_view(session, review.id, assigned)
    assert seen is not None and seen.review_id == review.id
    assert await review_service.inbox_view(session, review.id, outsider.id) is None
