"""Professional agent handles through the API (docs/14 section 13)."""

import asyncio
import uuid

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.main import create_app
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth
from tests.test_api_network import OPERATOR, _publish_professional

pytestmark = requires_pg


@pytest_asyncio.fixture
async def client(session, monkeypatch):
    async for c in api_client(monkeypatch):
        yield c


async def api_client(monkeypatch):
    """The API against the test database, with an operator who can verify.
    Other handle test files wrap this in their own `client` fixture."""
    monkeypatch.setenv("OPERATOR_SUBJECTS", OPERATOR)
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


async def _draft(client, name="Hale Okafor", sub=None) -> dict:
    sub = sub or "lawyer_" + uuid.uuid4().hex
    prof = (
        await client.post(
            "/v1/profiles",
            headers=_auth(sub),
            json={
                "display_name": name,
                "jurisdictions": ["lagos"],
                "practice_areas": ["contracts"],
                "languages": ["en"],
            },
        )
    ).json()
    return {"sub": sub, **prof}


async def _claim(client, who, handle, **extra):
    return await client.put(
        f"/v1/profiles/{who['id']}/handle",
        headers=_auth(who["sub"]),
        json={"handle": handle, **extra},
    )


async def test_a_new_profile_holds_a_suggested_handle_it_can_change(client):
    draft = await _draft(client, "Hale Okafor")
    assert draft["handle"] == "hale-okafor" and draft["handle_state"] == "pending"
    changed = await _claim(client, draft, "@Hale-Okafor-Housing")
    assert changed.status_code == 200
    assert changed.json()["handle"] == "hale-okafor-housing"
    # The draft's earlier handle is given up at once.
    other = await _draft(client, "Someone Else")
    assert (await _claim(client, other, "hale-okafor")).status_code == 200


async def test_check_explains_taken_similar_reserved_and_invalid(client):
    owner = await _draft(client, "Hale Okafor")
    person = "lawyer_" + uuid.uuid4().hex

    async def check(value):
        return (
            await client.get("/v1/handles/check", params={"handle": value}, headers=_auth(person))
        ).json()

    assert (await check("hale-okafor"))["reason"] == "taken"
    similar = await check("ha1e-0kafor")
    assert similar["reason"] == "too_similar" and similar["similar_to"] == "hale-okafor"
    assert similar["suggestions"] and "hale-okafor" not in similar["suggestions"]
    assert (await check("admin"))["reason"] == "reserved"
    assert (await check("Hale--Okafor"))["reason"] == "invalid_format"
    assert (await check("lagos-contracts"))["available"] is True
    assert owner["handle"] == "hale-okafor"


async def test_concurrent_claims_of_one_handle_or_look_alikes_give_one_success(client):
    a, b = await _draft(client, "First"), await _draft(client, "Second")
    results = await asyncio.gather(_claim(client, a, "lagos-law"), _claim(client, b, "lagos-law"))
    assert sorted(r.status_code for r in results) == [200, 409]
    c, d = await _draft(client, "Third"), await _draft(client, "Fourth")
    results = await asyncio.gather(_claim(client, c, "abuja-law"), _claim(client, d, "abuja-1aw"))
    assert sorted(r.status_code for r in results) == [200, 409]


async def test_publishing_activates_the_handle_and_renames_keep_the_old_one_forever(client):
    firm = await _publish_professional(client, name="Lagos Contract Desk")
    me = {"sub": firm["sub"], "id": firm["profile_id"]}
    profile = (await client.get("/v1/profiles/mine", headers=_auth(firm["sub"]))).json()[0]
    assert profile["handle_state"] == "active"
    old = profile["handle"]
    renamed = await _claim(client, me, "lagos-contract-desk-new")
    assert renamed.status_code == 200 and renamed.json()["handle_rename_after"]
    # A second rename inside 30 days is refused.
    assert (await _claim(client, me, "lagos-desk-three")).status_code == 429
    # The old handle resolves with where it moved, and nobody else can take it.
    viewer = "u_" + uuid.uuid4().hex
    moved = (await client.get(f"/v1/handles/{old}", headers=_auth(viewer))).json()
    assert moved["status"] == "moved" and moved["moved_to"] == "lagos-contract-desk-new"
    stranger = await _draft(client, "Stranger")
    assert (await _claim(client, stranger, old)).status_code == 409


async def test_concurrent_renames_inside_the_cooldown_give_one_success(client):
    firm = await _publish_professional(client, name="Rename Race")
    me = {"sub": firm["sub"], "id": firm["profile_id"]}
    results = await asyncio.gather(
        _claim(client, me, "rename-race-one"), _claim(client, me, "rename-race-two")
    )
    assert sorted(r.status_code for r in results) == [200, 429]


async def test_an_expired_pending_handle_can_be_claimed_by_someone_else(client):
    first = await _draft(client, "Expiring Desk")


    engine = create_async_engine(TEST_DB_URL)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE agent_handles SET expires_at = now() - interval '1 day' WHERE handle = :h"
            ),
            {"h": first["handle"]},
        )
    await engine.dispose()
    second = await _draft(client, "Other Desk")
    assert (await _claim(client, second, first["handle"])).status_code == 200


async def test_publishing_without_a_handle_is_refused(client):
    sub = "lawyer_" + uuid.uuid4().hex
    # Fill the account's three pending handles, so a fourth profile gets none.
    drafts = [await _draft(client, f"Desk {n}", sub=sub) for n in ("one", "two", "three")]
    assert all(d["handle_state"] == "pending" for d in drafts)
    fourth = await _draft(client, "Desk four", sub=sub)
    assert fourth["handle"] is None
    assert (await _claim(client, fourth, "desk-four")).status_code == 429
    ev = (
        await client.post(
            f"/v1/profiles/{fourth['id']}/verification",
            headers=_auth(sub),
            json={"check_type": "bar"},
        )
    ).json()
    await client.post(
        f"/v1/verifications/{ev['id']}/decide",
        headers=_auth(OPERATOR),
        json={"approve": True, "expires_at": "2099-01-01"},
    )
    from tests.conftest import governed_publish_http

    tested = await governed_publish_http(
        client,
        headers=_auth(sub),
        profile_id=fourth["id"],
        services="Contract review",
        service_mode="human_required",
        review_mode="human_required",
        publish=False,
    )
    published = await client.post(
        f"/v1/professional/profiles/{fourth['id']}/builder",
        headers=_auth(sub),
        json={
            "action": "publish",
            "expected_revision": tested["revision"],
            "operation_id": uuid.uuid4().hex,
            "expected_hash": tested["values_hash"],
        },
    )
    assert published.status_code == 409 and "handle" in published.text


async def test_handles_appear_where_agents_do_and_never_expose_account_ids(client):
    firm = await _publish_professional(client, name="Shown Desk")
    viewer = "u_" + uuid.uuid4().hex
    registry = await client.get("/v1/agent-registry", headers=_auth(viewer))
    listed = next(a for a in registry.json()["agents"] if a["agent_id"] == firm["agent_id"])
    assert listed["handle"] == "shown-desk" and firm["sub"] not in registry.text
    matches = (
        await client.get("/v1/lawyer-matches", params={"q": "contract"}, headers=_auth(viewer))
    ).json()["matches"]
    assert any(m["handle"] == "shown-desk" for m in matches)
    resolved = await client.get("/v1/handles/@Shown-Desk", headers=_auth(viewer))
    assert resolved.status_code == 200 and resolved.json()["status"] == "active"
    assert firm["sub"] not in resolved.text


async def test_someone_elses_draft_and_unknown_handles_do_not_resolve(client):
    draft = await _draft(client, "Hidden Draft")
    viewer = "u_" + uuid.uuid4().hex
    assert (
        await client.get(f"/v1/handles/{draft['handle']}", headers=_auth(viewer))
    ).status_code == 404
    assert (await client.get(f"/v1/handles/{draft['handle']}", headers=_auth(draft["sub"]))).json()[
        "status"
    ] == "active"
    assert (await client.get("/v1/handles/no-such-desk", headers=_auth(viewer))).status_code == 404


async def test_a_person_cannot_take_an_agent_handle_by_profile(client):
    owner = await _draft(client, "Owned Desk")
    person = "u_" + uuid.uuid4().hex
    taken = await client.put(
        f"/v1/profiles/{owner['id']}/handle",
        headers=_auth(person),
        json={"handle": "personal-handle"},
    )
    assert taken.status_code == 404
    # The person has a private handle of their own instead (D54).
    account = (await client.get("/v1/account", headers=_auth(person))).json()
    assert account["handle"] and account["handle"] != "personal-handle"


async def test_checks_are_rate_limited(client):
    from app.api import professional

    person = "u_" + uuid.uuid4().hex
    professional._check_log.pop(person, None)
    codes = [
        (
            await client.get(
                "/v1/handles/check", params={"handle": f"desk-{n}"}, headers=_auth(person)
            )
        ).status_code
        for n in range(61)
    ]
    assert codes[:60] == [200] * 60 and codes[60] == 429


async def test_an_at_search_finds_the_exact_agent_and_follows_a_rename(client):
    firm = await _publish_professional(client, name="Search Desk")
    viewer = "u_" + uuid.uuid4().hex
    found = (
        await client.get("/v1/lawyer-matches", params={"q": "@search-desk"}, headers=_auth(viewer))
    ).json()["matches"]
    assert [m["handle"] for m in found] == ["search-desk"]
    await _claim(client, {"sub": firm["sub"], "id": firm["profile_id"]}, "search-desk-lagos")
    moved = (
        await client.get("/v1/lawyer-matches", params={"q": "@search-desk"}, headers=_auth(viewer))
    ).json()["matches"]
    assert moved[0]["handle"] == "search-desk-lagos"
    assert moved[0]["reasons"] == ["@search-desk is now @search-desk-lagos"]
