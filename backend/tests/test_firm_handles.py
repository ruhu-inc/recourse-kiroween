"""Firm handles and firm prefix protection (professional-presence Requirements 34, 35)."""

import asyncio
import uuid

import pytest_asyncio

from tests.conftest import auth_headers as _auth
from tests.conftest import requires_pg
from tests.test_api_handles import _claim, _draft, api_client
from tests.test_api_network import OPERATOR

pytestmark = requires_pg


@pytest_asyncio.fixture
async def client(session, monkeypatch):
    async for c in api_client(monkeypatch):
        yield c


def _word() -> str:
    # Letters only, so no digit folds into a look-alike of another test's handle.
    return "".join("abcdefghjkmnpqstuvwxyz"[int(c, 16)] for c in uuid.uuid4().hex[:10])


async def _firm(client, name=None) -> dict:
    sub = "founder_" + uuid.uuid4().hex
    firm = (await client.post("/v1/professional/firms", headers=_auth(sub),
                              json={"name": name or f"Firm {_word()}"})).json()
    return {"sub": sub, **firm}


async def _firm_agent(client, firm, name, *, publish=True) -> dict:
    """A firm agent, verified and published as the console does."""
    sub = firm["sub"]
    prof = (await client.post("/v1/profiles", headers=_auth(sub), json={
        "display_name": name, "organisation_id": firm["id"], "jurisdictions": ["lagos"],
        "practice_areas": ["housing"], "languages": ["en"]})).json()
    if publish:
        from tests.conftest import governed_publish_http

        # Firm publication requires an assigned active reviewer (Requirement 16.11).
        firms_view = (await client.get("/v1/professional/firms", headers=_auth(sub))).json()
        founder_id = firms_view["user_id"]
        members_view = (
            await client.get(
                f"/v1/professional/firms/{firm['id']}/members", headers=_auth(sub)
            )
        ).json()
        founder_rev = next(
            m["revision"] for m in members_view["members"] if m["user_id"] == founder_id
        )
        await client.put(
            f"/v1/professional/firms/{firm['id']}/members/{founder_id}",
            headers=_auth(sub),
            json={
                "permissions": ["edit", "publish", "manage_team", "review"],
                "active": True,
                "expected_revision": founder_rev,
            },
        )
        ev = (await client.post(f"/v1/profiles/{prof['id']}/verification", headers=_auth(sub),
                                json={"check_type": "bar"})).json()
        await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR),
                          json={"approve": True, "expires_at": "2099-01-01"})
        await governed_publish_http(
            client,
            headers=_auth(sub),
            profile_id=prof["id"],
            services="Tenancy advice",
            service_mode="human_required",
            review_mode="human_required",
        )
    return {"sub": sub, **prof}


async def _claim_firm(client, firm, handle, sub=None, **extra):
    return await client.put(f"/v1/professional/firms/{firm['id']}/handle",
                            headers=_auth(sub or firm["sub"]), json={"handle": handle, **extra})


async def _firm_view(client, firm) -> dict:
    firms = (await client.get("/v1/professional/firms", headers=_auth(firm["sub"]))).json()
    return next(f for f in firms["firms"] if f["id"] == firm["id"])


async def test_a_firm_handle_is_pending_until_the_firm_has_a_listed_agent(client):
    firm = await _firm(client)
    handle = _word()
    claimed = await _claim_firm(client, firm, handle)
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["handle"] == handle and claimed.json()["handle_state"] == "pending"
    assert claimed.json()["handle_expires_at"]
    # Nobody resolves a pending firm handle.
    viewer = "u_" + uuid.uuid4().hex
    assert (await client.get(f"/v1/handles/{handle}", headers=_auth(viewer))).status_code == 404
    await _firm_agent(client, firm, f"{handle.title()} Housing")
    view = await _firm_view(client, firm)
    assert view["handle"] == handle and view["handle_state"] == "active"
    assert view["handle_expires_at"] is None
    resolved = (await client.get(f"/v1/handles/@{handle}", headers=_auth(viewer))).json()
    assert resolved["kind"] == "firm" and resolved["firm_name"] == firm["name"]
    assert [a["display_name"] for a in resolved["agents"]] == [f"{handle.title()} Housing"]
    assert "owner_user_id" not in str(resolved)


async def test_only_a_member_who_manages_the_team_can_claim(client):
    firm = await _firm(client)
    stranger = "u_" + uuid.uuid4().hex
    assert (await _claim_firm(client, firm, _word(), sub=stranger)).status_code == 404
    check = await client.get("/v1/handles/check", headers=_auth(stranger),
                             params={"handle": _word(), "organisation_id": firm["id"]})
    assert check.status_code == 404


async def test_a_firm_with_a_listed_agent_gets_an_active_handle_and_renames_are_limited(client):
    firm = await _firm(client)
    await _firm_agent(client, firm, "Desk " + _word())
    first, second, third = _word(), _word(), _word()
    claimed = (await _claim_firm(client, firm, first)).json()
    assert claimed["handle_state"] == "active" and claimed["handle_rename_after"] is None
    stale = await _claim_firm(
        client, firm, second, expected_revision=claimed["handle_revision"] + 5)
    assert stale.status_code == 409 and stale.json()["code"] == "revision_conflict"
    renamed = await _claim_firm(client, firm, second)
    assert renamed.status_code == 200 and renamed.json()["handle_rename_after"]
    assert (await _claim_firm(client, firm, third)).status_code == 429
    viewer = "u_" + uuid.uuid4().hex
    moved = (await client.get(f"/v1/handles/{first}", headers=_auth(viewer))).json()
    assert moved["status"] == "moved" and moved["moved_to"] == second
    # The previous firm handle never goes to anyone else.
    other = await _firm(client)
    assert (await _claim_firm(client, other, first)).status_code == 409
    stranger = await _draft(client, "Someone " + _word())
    assert (await _claim(client, stranger, first)).status_code == 409


async def test_a_firm_and_an_agent_never_share_a_handle(client):
    agent = await _draft(client, "Shared " + _word())
    firm = await _firm(client)
    taken = await _claim_firm(client, firm, agent["handle"])
    assert taken.status_code == 409 and taken.json()["code"] == "handle_taken"
    name = _word()
    assert (await _claim_firm(client, firm, name)).status_code == 200
    other = await _draft(client, "Other " + _word())
    assert (await _claim(client, other, name)).status_code == 409


async def test_handles_inside_an_active_firm_prefix_belong_to_the_firm(client):
    firm = await _firm(client, name="Hale Okafor Partners")
    root = _word()
    own = await _firm_agent(client, firm, "Housing desk")
    assert (await _claim_firm(client, firm, root)).json()["handle_state"] == "active"
    outsider = await _draft(client, "Outsider " + _word())
    refused = await _claim(client, outsider, f"{root}-housing")
    assert refused.status_code == 409
    assert refused.json()["message"] == (
        f"Handles that start with @{root}- belong to Hale Okafor Partners.")
    # Look-alikes of the prefix are inside it too; a run-on word is not.
    swapped = root.replace("l", "1", 1) if "l" in root else root
    assert (await _claim(client, outsider, f"{swapped}-x-desk")).status_code == 409
    assert (await _claim(client, outsider, f"{root}housing")).status_code == 200
    check = (await client.get("/v1/handles/check", headers=_auth(outsider["sub"]),
                              params={"handle": f"{root}-tax"})).json()
    assert check["reason"] == "firm_prefix" and check["similar_to"] == root
    assert all(not s.startswith(root + "-") for s in check["suggestions"])
    # The firm's own agents may use the prefix.
    me = {"sub": firm["sub"], "id": own["id"]}
    assert (await _claim(client, me, f"{root}-tenancy")).status_code == 200


async def test_a_pending_firm_handle_protects_no_prefix_and_existing_holders_keep_theirs(client):
    firm = await _firm(client)
    root = _word()
    assert (await _claim_firm(client, firm, root)).json()["handle_state"] == "pending"
    early = await _draft(client, "Early " + _word())
    assert (await _claim(client, early, f"{root}-early")).status_code == 200
    await _firm_agent(client, firm, "Firm desk")
    assert (await _firm_view(client, firm))["handle_state"] == "active"
    # The earlier holder keeps the handle; a new outsider claim is refused.
    mine = (await client.get("/v1/profiles/mine", headers=_auth(early["sub"]))).json()[0]
    assert mine["handle"] == f"{root}-early"
    late = await _draft(client, "Late " + _word())
    assert (await _claim(client, late, f"{root}-late")).status_code == 409


async def test_a_firm_claim_and_a_prefix_claim_at_once_never_both_hold_the_prefix(client):
    firm = await _firm(client)
    await _firm_agent(client, firm, "Race desk")
    root = _word()
    outsider = await _draft(client, "Racer " + _word())
    firm_result, outsider_result = await asyncio.gather(
        _claim_firm(client, firm, root), _claim(client, outsider, f"{root}-race"))
    assert firm_result.status_code == 200
    assert outsider_result.status_code in (200, 409)
    # Whatever the order, a later outsider claim is refused and nothing failed.
    another = await _draft(client, "After " + _word())
    assert (await _claim(client, another, f"{root}-after")).status_code == 409


async def test_an_at_search_for_a_firm_lists_its_agents(client):
    firm = await _firm(client)
    root = _word()
    await _firm_agent(client, firm, "Tenancy desk")
    await _firm_agent(client, firm, "Unpublished desk", publish=False)
    await _claim_firm(client, firm, root)
    person = "u_" + uuid.uuid4().hex
    found = (await client.get("/v1/lawyer-matches", headers=_auth(person),
                              params={"q": f"@{root}"})).json()
    assert [m["display_name"] for m in found["matches"]] == ["Tenancy desk assistant"]
    assert found["matches"][0]["firm_handle"] == root


async def test_a_firm_with_no_listed_agent_does_not_resolve(client):
    firm = await _firm(client)
    root = _word()
    await _firm_agent(client, firm, "Desk", publish=True)
    await _claim_firm(client, firm, root)
    viewer = "u_" + uuid.uuid4().hex
    assert (await client.get(f"/v1/handles/{root}", headers=_auth(viewer))).status_code == 200
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from tests.conftest import TEST_DB_URL
    engine = create_async_engine(TEST_DB_URL)
    async with engine.begin() as conn:
        await conn.execute(text(
            "UPDATE verifications SET expires_at = '2000-01-01' WHERE profile_id IN "
            "(SELECT id FROM lawyer_profiles WHERE organisation_id = :o)"), {"o": firm["id"]})
    await engine.dispose()
    assert (await client.get(f"/v1/handles/{root}", headers=_auth(viewer))).status_code == 404


async def test_pending_rename_rejects_stale_editor_and_allows_reclaim_after_expiry(client, session):
    from sqlalchemy import text

    firm = await _firm(client)
    first = (await _claim_firm(client, firm, _word())).json()
    revision = first["handle_revision"]
    renamed = await _claim_firm(client, firm, _word(), expected_revision=revision)
    assert renamed.status_code == 200
    assert renamed.json()["handle_revision"] > revision
    stale = await _claim_firm(client, firm, _word(), expected_revision=revision)
    assert stale.status_code == 409
    await session.execute(text(
        "UPDATE agent_handles SET expires_at = now() - interval '1 day' "
        "WHERE organisation_id = :firm AND state = 'pending'"
    ), {"firm": firm["id"]})
    await session.commit()
    view = await _firm_view(client, firm)
    assert view["handle"] is None and view["handle_revision"] == renamed.json()["handle_revision"]
    reclaimed = await _claim_firm(client, firm, _word(), expected_revision=view["handle_revision"])
    assert reclaimed.status_code == 200 and reclaimed.json()["handle_revision"] > revision
