"""Try again on a failed reply runs it again without resending (manual test D10)."""
from __future__ import annotations

import dataclasses
import uuid

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.llm.base import ModelRole
from app.main import create_app
from app.models.conversation import ConversationTurn
from app.workers import processor
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as signed_in
from tests.test_conversation_work import Provider

pytestmark = requires_pg


class Cut(Provider):
    def result(self, messages, text, *, role=ModelRole.PRIMARY):
        return dataclasses.replace(
            super().result(messages, text, role=role), finish_reason="length")


@pytest_asyncio.fixture
async def client(session):
    get_settings.cache_clear()
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    await engine.dispose()
    get_settings.cache_clear()


async def failed(client, session, sub: str) -> tuple[str, dict]:
    matter = await client.post("/v1/inquiries", headers=signed_in(sub), json={})
    assert matter.status_code == 201, matter.text
    matter_id = matter.json()["id"]
    sent = await client.post(f"/v1/inquiries/{matter_id}/messages", headers=signed_in(sub),
                             json={"message": "I paid 50 for a service.",
                                   "client_request_id": "one"})
    assert sent.status_code == 202, sent.text
    request = sent.json()
    claim = await processor.claim_job(session, request["job_id"])
    assert (await processor.process(session, Cut(), claim))["outcome"] == "failed"
    await session.commit()
    return matter_id, request


async def test_try_again_reruns_the_failed_reply_once(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id, request = await failed(client, session, sub)
    url = f"/v1/inquiries/{matter_id}/requests/{request['request_id']}/rerun"
    body = {"expected_task_id": request["task_id"]}
    first = await client.post(url, headers=signed_in(sub), json=body)
    assert first.status_code == 202, first.text
    rerun = first.json()
    assert rerun["request_id"] == request["request_id"] and rerun["state"] == "queued"
    assert rerun["user_turn_id"] == request["user_turn_id"]
    assert rerun["task_id"] != request["task_id"]
    # A repeated click returns the same run.
    again = await client.post(url, headers=signed_in(sub), json=body)
    assert again.status_code == 202 and again.json()["task_id"] == rerun["task_id"]
    # Another person cannot see it.
    other = await client.post(url, headers=signed_in("u_" + uuid.uuid4().hex), json=body)
    assert other.status_code == 404
    session.expire_all()  # The rerun was saved by the API's own session.
    claim = await processor.claim_job(session, rerun["job_id"])
    assert (await processor.process(session, Provider(), claim))["outcome"] == "answered"
    users = await session.scalar(select(func.count()).select_from(ConversationTurn).where(
        ConversationTurn.inquiry_id == matter_id, ConversationTurn.role == "user"))
    assert users == 1
    await session.commit()
    answered = await client.post(url, headers=signed_in(sub),
                                 json={"expected_task_id": rerun["task_id"]})
    assert answered.status_code == 409


async def test_try_again_is_refused_when_todays_allowance_is_used_up(client, session,
                                                                     monkeypatch):
    monkeypatch.setenv("MODEL_USER_DAILY_MAX_CALLS", "2")
    get_settings.cache_clear()
    try:
        sub = "u_" + uuid.uuid4().hex
        matter_id, request = await failed(client, session, sub)
        res = await client.post(
            f"/v1/inquiries/{matter_id}/requests/{request['request_id']}/rerun",
            headers=signed_in(sub), json={"expected_task_id": request["task_id"]})
        assert res.status_code == 429 and res.json()["code"] == "usage_limit_reached"
    finally:
        monkeypatch.delenv("MODEL_USER_DAILY_MAX_CALLS")
        get_settings.cache_clear()
