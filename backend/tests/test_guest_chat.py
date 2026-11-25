# ruff: noqa: E501, F811 - request lines read better whole; pytest injects shared fixtures by name.
"""Guest chat (.kiro/drafts/guest-chat.md): visitors chat with their personal
agent for a few free replies before signing in, are refused everywhere outside
the chat allowlist, and their chat moves into a new account when they sign in.
Unclaimed guests are deleted after expiry."""
from __future__ import annotations

import os
import time
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import guest
from app.core.config import get_settings
from app.core.deployment import deployment_errors
from app.db import session as db_session
from app.main import create_app
from app.models.conversation import ConversationRequest, ConversationTurn
from app.models.durable import DurableTask
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Fact, Inquiry
from app.services import guest_chat
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as signed_in
from tests.test_deployment import deployment_settings
from tests.test_step_migration import migrated_schema as migrated_schema
from tests.test_worker_service import SCHEDULER_SA, _worker_auth
from tests.test_worker_service import env as env  # noqa: F401
from tests.test_worker_service import worker_env as worker_env  # noqa: F401

GUEST_SECRET = "guest-only-signing-secret-not-for-deployment-0001"  # noqa: S105


@pytest.fixture
def guest_settings(monkeypatch):
    values = {
        "GUEST_CHAT_ENABLED": "true", "GUEST_TOKEN_SECRET": GUEST_SECRET,
        "GUEST_FREE_REPLIES": "2", "GUEST_RETENTION_HOURS": "24",
        "GUEST_SESSIONS_PER_IP_PER_DAY": "2", "GUEST_SESSIONS_PER_DAY": "4",
    }

    def apply(**changes: str) -> None:
        for key, value in {**values, **changes}.items():
            monkeypatch.setenv(key, value)
        get_settings.cache_clear()

    apply()
    yield apply
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def client(session, guest_settings):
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


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def start(client, network: str = "203.0.113.7") -> dict:
    res = await client.post("/v1/guest/sessions", headers={"X-Forwarded-For": f"{network}, 10.0.0.1"})
    assert res.status_code == 201, res.text
    return res.json()


async def matter_with_message(client, headers, cid: str = "guest-msg-1") -> str:
    inq = await client.post("/v1/inquiries", headers=headers, json={"topic": "tenancy"})
    assert inq.status_code == 201, inq.text
    sent = await client.post(f"/v1/inquiries/{inq.json()['id']}/messages", headers=headers,
                             json={"message": "My landlord kept my deposit.", "client_request_id": cid})
    assert sent.status_code == 202, sent.text
    return inq.json()["id"]


def problem(res, status: int, code: str, reason: str | None = None) -> None:
    assert res.status_code == status, res.text
    body = res.json()
    assert body["code"] == code
    if reason is not None:
        assert body["reason"] == reason


# --- Sessions and caps -------------------------------------------------------


@requires_pg
async def test_session_starts_a_personal_guest_and_stores_only_a_network_hash(client, session):
    started = await start(client)
    assert started["free_replies"] == 2 and started["token"]
    assert jwt.get_unverified_header(started["token"])["kid"] == "guest"
    expires = datetime.fromisoformat(started["expires_at"])
    assert timedelta(hours=23) < expires - datetime.now(UTC) <= timedelta(hours=24)

    user = (await session.execute(select(User).where(User.is_guest.is_(True)))).scalar_one()
    assert user.account_role == "personal" and user.auth_subject.startswith("guest:")
    assert user.guest_network_hash and "203.0.113.7" not in user.guest_network_hash
    assert user.guest_network_hash == guest.network_hash("203.0.113.7", get_settings())

    account = await client.get("/v1/account", headers=bearer(started["token"]))
    assert account.status_code == 200, account.text
    assert account.json()["account_role"] == "personal" and account.json()["is_guest"] is True


@requires_pg
async def test_per_network_and_overall_daily_caps(client):
    await start(client, "203.0.113.7")
    await start(client, "203.0.113.7")
    problem(await client.post("/v1/guest/sessions", headers={"X-Forwarded-For": "203.0.113.7"}),
            429, "guest_limit_reached")
    # Another network still gets in, up to the overall cap of 4 a day.
    await start(client, "198.51.100.1")
    await start(client, "198.51.100.2")
    problem(await client.post("/v1/guest/sessions", headers={"X-Forwarded-For": "198.51.100.3"}),
            429, "guest_limit_reached")


@requires_pg
async def test_socket_peer_is_used_without_forwarded_for(client, session):
    res = await client.post("/v1/guest/sessions")
    assert res.status_code == 201, res.text
    stored = (await session.execute(select(User.guest_network_hash))).scalar_one()
    assert stored == guest.network_hash("127.0.0.1", get_settings())


@requires_pg
async def test_guest_chat_off_or_without_a_secret_refuses_sessions_and_tokens(client, guest_settings):
    token = (await start(client))["token"]
    guest_settings(GUEST_CHAT_ENABLED="false")
    problem(await client.post("/v1/guest/sessions"), 404, "not_found")
    problem(await client.get("/v1/account", headers=bearer(token)), 401, "unauthorized")
    guest_settings(GUEST_TOKEN_SECRET="")
    problem(await client.post("/v1/guest/sessions"), 404, "not_found")
    problem(await client.get("/v1/account", headers=bearer(token)), 401, "unauthorized")
    guest_settings()
    assert (await client.get("/v1/account", headers=bearer(token))).status_code == 200


# --- Deny by default ---------------------------------------------------------


@requires_pg
async def test_guests_reach_only_the_chat_allowlist(client):
    headers = bearer((await start(client))["token"])
    for path in ("/v1/account", "/v1/my-agent", "/v1/coverage", "/v1/guest/status", "/v1/inquiries"):
        res = await client.get(path, headers=headers)
        assert res.status_code == 200, (path, res.text)
    inq = (await client.post("/v1/inquiries", headers=headers, json={"topic": "tenancy"})).json()
    for path in (f"/v1/inquiries/{inq['id']}/summary", f"/v1/inquiries/{inq['id']}/timeline",
                 f"/v1/inquiries/{inq['id']}/requests"):
        assert (await client.get(path, headers=headers)).status_code == 200, path

    refused = [
        client.get("/v1/my-agent/memories", headers=headers),
        client.put("/v1/account/role", headers=headers, json={"account_role": "professional"}),
        client.delete(f"/v1/inquiries/{inq['id']}", headers=headers),
        client.post(f"/v1/inquiries/{inq['id']}/facts", headers=headers,
                    json={"key": "k", "value": "v", "origin": "user_assertion"}),
        client.post(f"/v1/inquiries/{inq['id']}/exports", headers=headers),
        client.get("/v1/notifications", headers=headers),
        client.post("/v1/profiles", headers=headers, json={"display_name": "Firm", "jurisdictions": ["j"]}),
        client.post("/v1/guest/claim", headers=headers, json={"token": "x"}),
    ]
    for res in refused:
        problem(await res, 403, "sign_in_required", "account_needed")


@requires_pg
async def test_guest_and_test_tokens_never_mix(client):
    now = int(time.time())
    # Signed with the test secret but marked as a guest token: not a guest, not a test token.
    forged = jwt.encode({"sub": "guest:" + uuid.uuid4().hex, "iat": now, "exp": now + 600, "iss": "recourse-guest"},
                        os.environ["TEST_AUTH_SECRET"], algorithm="HS256", headers={"kid": "guest"})
    problem(await client.get("/v1/account", headers=bearer(forged)), 401, "unauthorized")
    # A real guest's subject in a test token cannot act as that guest.
    subject = jwt.decode((await start(client))["token"], options={"verify_signature": False})["sub"]
    problem(await client.get("/v1/inquiries", headers=signed_in(subject)), 401, "unauthorized")
    problem(await client.get("/v1/inquiries", headers=signed_in("merged:" + uuid.uuid4().hex)), 401, "unauthorized")


# --- Free replies ------------------------------------------------------------


@requires_pg
async def test_free_reply_limit_asks_to_sign_in_before_creating_anything(client, session):
    headers = bearer((await start(client))["token"])
    await matter_with_message(client, headers, "m1")
    second = await matter_with_message(client, headers, "m2")
    # A retry of an accepted message is not a new reply.
    retry = await client.post(f"/v1/inquiries/{second}/messages", headers=headers,
                              json={"message": "My landlord kept my deposit.", "client_request_id": "m2"})
    assert retry.status_code == 202, retry.text

    third = (await client.post("/v1/inquiries", headers=headers, json={"topic": "tenancy"})).json()["id"]
    refused = await client.post(f"/v1/inquiries/{third}/messages", headers=headers,
                                json={"message": "And the deposit?", "client_request_id": "m3"})
    problem(refused, 403, "sign_in_required", "free_replies_used")
    turns = (await session.execute(select(func.count()).select_from(ConversationTurn)
                                   .where(ConversationTurn.inquiry_id == third))).scalar_one()
    requests = (await session.execute(select(func.count()).select_from(ConversationRequest)
                                      .where(ConversationRequest.inquiry_id == third))).scalar_one()
    assert turns == 0 and requests == 0

    status = (await client.get("/v1/guest/status", headers=headers)).json()
    assert status["free_replies"] == 2 and status["replies_used"] == 2
    assert datetime.fromisoformat(status["expires_at"]) > datetime.now(UTC)


@requires_pg
async def test_a_reply_that_never_arrived_does_not_use_up_a_free_reply(client, session):
    from app.models.durable import DurableTask

    headers = bearer((await start(client))["token"])
    first = await matter_with_message(client, headers, "f1")
    await matter_with_message(client, headers, "f2")
    # The first reply failed (for example the model was unreachable).
    task_id = (await session.execute(select(ConversationRequest.task_id)
                                     .where(ConversationRequest.inquiry_id == first))).scalar_one()
    await session.execute(update(DurableTask).where(DurableTask.id == task_id).values(state="failed"))
    await session.commit()

    status = (await client.get("/v1/guest/status", headers=headers)).json()
    assert status["replies_used"] == 1
    # So a third message is still allowed (in a new chat, as the failed one's
    # job record is untouched here).
    third = (await client.post("/v1/inquiries", headers=headers, json={"topic": "tenancy"})).json()["id"]
    again = await client.post(f"/v1/inquiries/{third}/messages", headers=headers,
                              json={"message": "Trying again.", "client_request_id": "f3"})
    assert again.status_code == 202, again.text


@requires_pg
async def test_signed_in_accounts_have_no_free_reply_limit(client):
    headers = signed_in("user_" + uuid.uuid4().hex)
    for cid in ("a1", "a2", "a3"):
        await matter_with_message(client, headers, cid)
    problem(await client.get("/v1/guest/status", headers=headers), 403, "sign_in_required", "account_needed")


# --- Claim -------------------------------------------------------------------


@requires_pg
async def test_new_account_adopts_the_guest_chat(client, session):
    token = (await start(client))["token"]
    matter = await matter_with_message(client, bearer(token))
    sub = "user_" + uuid.uuid4().hex
    account = signed_in(sub)
    # The new account has already been seen and has its own (empty) personal agent.
    assert (await client.get("/v1/my-agent", headers=account)).status_code == 200
    empty_id = (await session.execute(select(User.id).where(User.auth_subject == sub))).scalar_one()

    claimed = await client.post("/v1/guest/claim", headers=account, json={"token": token})
    assert claimed.status_code == 200, claimed.text
    assert claimed.json() == {"outcome": "adopted", "matter_ids": [matter]}

    listed = (await client.get("/v1/inquiries", headers=account)).json()["matters"]
    assert [m["id"] for m in listed] == [matter]
    timeline = await client.get(f"/v1/inquiries/{matter}/timeline", headers=account)
    assert timeline.status_code == 200 and timeline.json()["turns"]
    me = (await client.get("/v1/account", headers=account)).json()
    assert me["is_guest"] is False and me["account_role"] == "personal"
    # Not limited to the guest allowance any more.
    await matter_with_message(client, account, "after-claim-1")
    await matter_with_message(client, account, "after-claim-2")

    session.expire_all()
    adopted = (await session.execute(select(User).where(User.auth_subject == sub))).scalar_one()
    assert adopted.id != empty_id and adopted.guest_expires_at is None
    assert adopted.guest_network_hash is None
    tombstone = await session.get(User, empty_id)
    assert tombstone.auth_subject.startswith("merged:")
    personal = (await session.execute(select(func.count()).select_from(AgentIdentity).where(
        AgentIdentity.owner_user_id == adopted.id, AgentIdentity.agent_type == "personal"))).scalar_one()
    assert personal == 1

    # The guest token is spent; claiming again is answered the same way.
    problem(await client.get("/v1/inquiries", headers=bearer(token)), 401, "unauthorized", "guest_expired")
    again = await client.post("/v1/guest/claim", headers=account, json={"token": token})
    assert again.status_code == 200 and again.json()["outcome"] == "adopted"
    assert matter in again.json()["matter_ids"]
    # Nobody else can claim it after that.
    other = await client.post("/v1/guest/claim", headers=signed_in("user_" + uuid.uuid4().hex),
                              json={"token": token})
    problem(other, 410, "guest_expired")


@requires_pg
async def test_account_with_data_cannot_adopt_and_nothing_changes(client, session):
    token = (await start(client))["token"]
    guest_matter = await matter_with_message(client, bearer(token))
    sub = "user_" + uuid.uuid4().hex
    account = signed_in(sub)
    own = (await client.post("/v1/inquiries", headers=account, json={"topic": "employment"})).json()["id"]

    refused = await client.post("/v1/guest/claim", headers=account, json={"token": token})
    problem(refused, 409, "guest_not_claimable", "account_has_data")
    assert [m["id"] for m in (await client.get("/v1/inquiries", headers=account)).json()["matters"]] == [own]
    still_guest = await client.get("/v1/inquiries", headers=bearer(token))
    assert [m["id"] for m in still_guest.json()["matters"]] == [guest_matter]


@requires_pg
async def test_expired_unknown_or_forged_tokens_are_gone(client, session):
    settings = get_settings()
    account = signed_in("user_" + uuid.uuid4().hex)
    started = await start(client)
    subject = jwt.decode(started["token"], options={"verify_signature": False})["sub"]
    past = datetime.now(UTC) - timedelta(hours=1)
    expired = guest.mint_guest_token(subject, past, settings, issued_at=past - timedelta(hours=24))
    problem(await client.post("/v1/guest/claim", headers=account, json={"token": expired}),
            410, "guest_expired")
    problem(await client.get("/v1/account", headers=bearer(expired)), 401, "unauthorized", "guest_expired")

    unknown = guest.mint_guest_token(guest.new_guest_subject(), datetime.now(UTC) + timedelta(hours=1), settings)
    problem(await client.post("/v1/guest/claim", headers=account, json={"token": unknown}),
            410, "guest_expired")
    problem(await client.get("/v1/account", headers=bearer(unknown)), 401, "unauthorized")
    problem(await client.post("/v1/guest/claim", headers=account, json={"token": "not-a-token"}),
            410, "guest_expired")

    # A guest row past its expiry is refused even while the token itself is valid.
    await session.execute(update(User).where(User.auth_subject == subject).values(guest_expires_at=past))
    await session.commit()
    problem(await client.post("/v1/guest/claim", headers=account, json={"token": started["token"]}),
            410, "guest_expired")
    problem(await client.get("/v1/account", headers=bearer(started["token"])), 401, "unauthorized")


# --- Retention ---------------------------------------------------------------


async def _expire(session, token: str, *, hours: int = 1) -> str:
    subject = jwt.decode(token, options={"verify_signature": False})["sub"]
    await session.execute(update(User).where(User.auth_subject == subject).values(
        guest_expires_at=datetime.now(UTC) - timedelta(hours=hours)))
    await session.commit()
    return (await session.execute(select(User.id).where(User.guest_subject == subject))).scalar_one()


@requires_pg
async def test_retention_sweep_deletes_unclaimed_guests_and_is_bounded(client, session, guest_settings):
    guest_settings(GUEST_SESSIONS_PER_IP_PER_DAY="10", GUEST_SESSIONS_PER_DAY="10",
                   GUEST_FREE_REPLIES="5")
    stale = (await start(client))["token"]
    stale_matters = [await matter_with_message(client, bearer(stale), f"s{i}") for i in range(2)]
    fresh = (await start(client))["token"]
    fresh_matter = await matter_with_message(client, bearer(fresh))
    claimed = (await start(client))["token"]
    await matter_with_message(client, bearer(claimed))
    assert (await client.post("/v1/guest/claim", headers=signed_in("user_" + uuid.uuid4().hex),
                              json={"token": claimed})).status_code == 200
    stale_id = await _expire(session, stale)
    # Just past expiry: left alone for the grace period, so a claim is never raced.
    just_expired = (await start(client))["token"]
    just_id = await _expire(session, just_expired, hours=0)

    # One matter per run: the stale guest needs two runs.
    first = await guest_chat.reconcile_expired_guests(session, limit=1)
    assert first == {"examined": 1, "matters_deleted": 1, "retired": 0}
    second = await guest_chat.reconcile_expired_guests(session, limit=1)
    assert second == {"examined": 1, "matters_deleted": 1, "retired": 1}
    assert await guest_chat.reconcile_expired_guests(session, limit=10) == {
        "examined": 0, "matters_deleted": 0, "retired": 0}

    session.expire_all()
    for matter in stale_matters:
        assert (await session.get(Inquiry, matter)).deletion_generation == 1
    retired = await session.get(User, stale_id)
    assert retired.auth_subject.startswith("retired-guest:") and retired.guest_network_hash is None
    assert (await session.get(Inquiry, fresh_matter)).deletion_generation == 0
    assert (await session.get(User, just_id)).auth_subject.startswith("guest:")
    problem(await client.get("/v1/inquiries", headers=bearer(stale)), 401, "unauthorized")
    problem(await client.post("/v1/guest/claim", headers=signed_in("user_" + uuid.uuid4().hex),
                              json={"token": stale}), 410, "guest_expired")
    assert (await client.get("/v1/inquiries", headers=bearer(fresh))).status_code == 200


@requires_pg
async def test_retention_sweep_empties_what_the_guest_wrote(client, session):
    token = (await start(client))["token"]
    matter = await matter_with_message(client, bearer(token))
    session.add(Fact(inquiry_id=matter, key="deposit", value="900 pounds", origin="user",
                     source_quote="My landlord kept my deposit."))
    await session.commit()
    guest_id = await _expire(session, token)
    kept = await matter_with_message(client, signed_in("user_" + uuid.uuid4().hex))

    assert (await guest_chat.reconcile_expired_guests(session, limit=10))["retired"] == 1

    session.expire_all()
    turns = (await session.execute(select(ConversationTurn.text, ConversationTurn.data).where(
        ConversationTurn.inquiry_id == matter))).all()
    assert turns and all(t == ("", "{}") for t in turns)
    facts = (await session.execute(select(Fact.value, Fact.source_quote).where(
        Fact.inquiry_id == matter))).all()
    assert facts == [("", None)]
    goals = (await session.execute(select(DurableTask.goal).where(
        DurableTask.owner_user_id == guest_id))).scalars().all()
    assert goals and all(g == "" for g in goals)
    # An account's chat is untouched.
    own = (await session.execute(select(ConversationTurn.text).where(
        ConversationTurn.inquiry_id == kept))).scalars().all()
    assert "My landlord kept my deposit." in own


@requires_pg
async def test_worker_sweep_runs_guest_retention(guest_settings, env):
    api = env["api"]
    token = (await start(api))["token"]
    matter = await matter_with_message(api, bearer(token))
    async with env["maker"]() as s:
        guest_id = await _expire(s, token)
    rec = await env["worker"].post("/tasks/reconcile", headers=_worker_auth(email=SCHEDULER_SA))
    assert rec.status_code == 200, rec.text
    assert rec.json()["guest_retention"] == {"examined": 1, "matters_deleted": 1, "retired": 1}
    assert "guest_retention" not in rec.json()["sweep_errors"]
    async with env["maker"]() as s:
        assert (await s.get(Inquiry, matter)).deletion_generation == 1
        assert (await s.get(User, guest_id)).auth_subject.startswith("retired-guest:")


@requires_pg
def test_migration_marks_existing_accounts_as_not_guests(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "b4f1c8e2a7d3")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id, auth_subject, display_name, preferred_language, "
                          "created_at, updated_at) "
                          "VALUES ('u_existing', 'synthetic_existing', '', 'en', now(), now())"))
    migrate("upgrade", "head")
    with engine.connect() as conn:
        row = conn.execute(text("SELECT is_guest, guest_subject, guest_expires_at, guest_network_hash "
                                "FROM users WHERE id = 'u_existing'")).one()
    assert tuple(row) == (False, None, None, None)
    migrate("downgrade", "b4f1c8e2a7d3")
    with engine.connect() as conn:
        columns = conn.execute(text("SELECT column_name FROM information_schema.columns "
                                    "WHERE table_name = 'users' "
                                    "AND table_schema = current_schema()")).scalars().all()
    assert not any(c.startswith("guest_") or c == "is_guest" for c in columns)
    migrate("upgrade", "head")


# --- Deployment --------------------------------------------------------------


@pytest.mark.parametrize("component", ["api", "worker"])
def test_deployed_guest_chat_needs_a_long_secret(component):
    assert deployment_errors(deployment_settings(), component) == []
    issues = deployment_errors(deployment_settings(guest_chat_enabled=True), component)
    assert any("GUEST_TOKEN_SECRET" in issue for issue in issues)
    short = deployment_errors(deployment_settings(guest_chat_enabled=True, guest_token_secret="short"), component)  # noqa: S106
    assert any("GUEST_TOKEN_SECRET" in issue for issue in short)
    assert all("short" not in issue for issue in short)
    assert deployment_errors(deployment_settings(guest_chat_enabled=True, guest_token_secret="g" * 40), component) == []
