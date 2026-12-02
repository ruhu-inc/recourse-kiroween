"""A private handle for every person (D54, identity-and-organisations Requirement 22)."""

import asyncio
import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest_asyncio
from sqlalchemy import select, text

from app.models.identity import User
from app.models.professional import AgentHandle
from app.services import handle_words
from tests.conftest import auth_headers as _auth
from tests.conftest import requires_pg
from tests.test_api_handles import _claim, _draft, api_client
from tests.test_firm_handles import _claim_firm, _firm, _firm_agent, _word

pytestmark = requires_pg

AUTOMATIC = re.compile(r"^[a-z]+-[a-z]+-[1-9][0-9]{2}$")


@pytest_asyncio.fixture
async def client(session, monkeypatch):
    async for c in api_client(monkeypatch):
        yield c


async def _account(client, sub) -> dict:
    response = await client.get("/v1/account", headers=_auth(sub))
    assert response.status_code == 200
    return response.json()


async def _rename(client, sub, handle):
    return await client.put("/v1/account/handle", headers=_auth(sub), json={"handle": handle})


async def _check(client, sub, handle, **params):
    return (
        await client.get(
            "/v1/handles/check", headers=_auth(sub), params={"handle": handle, **params}
        )
    ).json()


async def _cooldown_over(session, sub):
    await session.execute(
        text(
            "UPDATE users SET handle_renamed_at = now() - interval '31 days' "
            "WHERE auth_subject = :sub"
        ),
        {"sub": sub},
    )
    await session.commit()


async def test_every_account_gets_one_private_automatic_handle_on_first_use(client, session):
    sub = "person_" + uuid.uuid4().hex
    first = await _account(client, sub)
    assert AUTOMATIC.fullmatch(first["handle"])
    adjective, noun, _ = first["handle"].split("-")
    assert adjective in handle_words.ADJECTIVES and noun in handle_words.NOUNS
    assert sub not in first["handle"]
    assert (await _account(client, sub))["handle"] == first["handle"]
    # Concurrent first calls for one new account give it exactly one handle.
    other = "person_" + uuid.uuid4().hex
    seen = await asyncio.gather(*(_account(client, other) for _ in range(4)))
    assert len({a["handle"] for a in seen}) == 1
    user_id = await session.scalar(select(User.id).where(User.auth_subject == other))
    rows = (
        await session.execute(select(AgentHandle).where(AgentHandle.account_user_id == user_id))
    ).scalars().all()
    assert [r.state for r in rows] == ["active"]


async def test_a_person_renames_once_freely_then_once_every_30_days(client, session):
    sub = "person_" + uuid.uuid4().hex
    first = await _account(client, sub)
    automatic = first["handle"]
    assert first["handle_rename_after"] is None
    mine = "ada-" + _word()
    renamed = await _rename(client, sub, "@" + mine.upper())
    assert renamed.status_code == 200 and renamed.json()["handle"] == mine
    # The account says when the next change is allowed: about 30 days away.
    after = datetime.fromisoformat(renamed.json()["handle_rename_after"])
    assert timedelta(days=29) < after - datetime.now(UTC) <= timedelta(days=30)
    assert (await _account(client, sub))["handle_rename_after"] == renamed.json()[
        "handle_rename_after"]
    # Naming the handle you already hold changes nothing and is not limited.
    assert (await _rename(client, sub, mine)).status_code == 200
    soon = await _rename(client, sub, "ada-" + _word())
    assert soon.status_code == 429 and soon.json()["code"] == "rename_too_soon"
    # After the limit you may take back your own previous handle.
    await _cooldown_over(session, sub)
    assert (await _account(client, sub))["handle_rename_after"] is None
    back = await _rename(client, sub, automatic)
    assert back.status_code == 200 and back.json()["handle"] == automatic


async def test_a_person_handle_is_never_given_to_anyone_else(client, session):
    holder = "person_" + uuid.uuid4().hex
    old = (await _account(client, holder))["handle"]
    new = "ada-" + _word()
    assert (await _rename(client, holder, new)).status_code == 200
    stranger = "person_" + uuid.uuid4().hex
    for handle in (old, new):
        taken = await _rename(client, stranger, handle)
        assert taken.status_code == 409 and taken.json()["code"] == "handle_taken"
    # Nor to an agent or a firm: people, agents and firms share one namespace.
    lawyer = await _draft(client, "Namespace Desk")
    assert (await _claim(client, lawyer, new)).status_code == 409
    firm = await _firm(client)
    assert (await _claim_firm(client, firm, old)).status_code == 409


async def test_a_person_handle_resolves_for_nobody_and_is_never_named_as_a_look_alike(
    client,
):
    sub = "person_" + uuid.uuid4().hex
    root = _word()
    mine = f"{root}-lagos"
    assert (await _rename(client, sub, mine)).status_code == 200
    for viewer in (sub, "viewer_" + uuid.uuid4().hex):
        resolved = await client.get(f"/v1/handles/{mine}", headers=_auth(viewer))
        assert resolved.status_code == 404
        matches = (
            await client.get("/v1/lawyer-matches", params={"q": "@" + mine}, headers=_auth(viewer))
        ).json()["matches"]
        assert matches == []
    # A look-alike is refused without naming the person's handle.
    look_alike = mine.replace("l", "1", 1)
    lawyer = await _draft(client, "Look Alike Desk")
    refused = await _claim(client, lawyer, look_alike)
    assert refused.status_code == 409 and mine not in refused.text
    checked = await _check(client, lawyer["sub"], look_alike)
    assert checked["reason"] == "too_similar" and checked["similar_to"] is None
    assert mine not in str(checked)
    other = await _rename(client, "person_" + uuid.uuid4().hex, look_alike)
    assert other.status_code == 409 and mine not in other.text


async def test_the_account_check_counts_your_own_handles_as_available(client, session):
    sub = "person_" + uuid.uuid4().hex
    automatic = (await _account(client, sub))["handle"]
    assert (await _check(client, sub, automatic, account="true"))["available"] is True
    assert (await _check(client, sub, automatic))["available"] is False
    mine = "ada-" + _word()
    await _rename(client, sub, mine)
    assert (await _check(client, sub, automatic, account="true"))["available"] is True
    stranger = "person_" + uuid.uuid4().hex
    assert (await _check(client, stranger, mine, account="true"))["reason"] == "taken"
    assert (await _check(client, sub, "admin", account="true"))["reason"] == "reserved"


async def test_invalid_reserved_and_firm_prefixed_handles_are_refused(client):
    sub = "person_" + uuid.uuid4().hex
    bad = await _rename(client, sub, "Ada--Lovelace")
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_format"
    reserved = await _rename(client, sub, "recourse-ada")
    assert reserved.status_code == 422 and reserved.json()["code"] == "reserved"
    firm = await _firm(client, name="Prefix Partners")
    root = _word()
    await _firm_agent(client, firm, "Housing desk")
    assert (await _claim_firm(client, firm, root)).json()["handle_state"] == "active"
    inside = await _rename(client, sub, f"{root}-ada")
    assert inside.status_code == 409
    assert inside.json()["message"] == (
        f"Handles that start with @{root}- belong to Prefix Partners.")


async def test_an_agent_owner_still_cannot_take_a_handle_through_someone_elses_profile(client):
    owner = await _draft(client, "Owned Desk")
    person = "u_" + uuid.uuid4().hex
    taken = await client.put(
        f"/v1/profiles/{owner['id']}/handle", headers=_auth(person), json={"handle": "person-x"}
    )
    assert taken.status_code == 404
    account = await _account(client, person)
    assert AUTOMATIC.fullmatch(account["handle"])
