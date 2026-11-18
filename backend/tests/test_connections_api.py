"""Networking HTTP permissions do not grant peer intake or private matter access."""

import uuid

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.llm.mock_provider import MockProvider
from app.models.connection import ConnectionCommand
from app.models.identity import AgentIdentity, User
from app.models.network import NetworkThread
from app.services import inbox, professional_agent
from tests.conftest import auth_headers, grant_test_mandate, personal_agent, requires_pg
from tests.test_api_network import client as client
from tests.test_connections import parties

pytestmark = [requires_pg, pytest.mark.usefixtures("client")]


async def credentials(session, values):
    result = []
    for user_id, profile_id, agent_id in values:
        user = await session.get(User, user_id)
        result.append((auth_headers(user.auth_subject), profile_id, agent_id))
    await session.commit()
    return result


def body(actor, peer=None, action="request", revision=0):
    payload = {
        "operation_id": uuid.uuid4().hex,
        "actor_profile_id": actor[1],
        "expected_revision": revision,
        "action": action,
    }
    if peer:
        payload["peer_profile_id"] = peer[1]
    return payload


async def connect(http, a, b):
    invited = await http.post("/v1/connections", headers=a[0], json=body(a, b))
    assert invited.status_code == 200, invited.text
    connection_id = invited.json()["connection"]["id"]
    accepted = await http.post(
        f"/v1/connections/{connection_id}/respond",
        headers=b[0],
        json=body(b, action="accept", revision=1),
    )
    assert accepted.status_code == 200, accepted.text
    return connection_id


async def test_real_http_invitation_recipient_response_and_exact_retry(request, session):
    http = request.getfixturevalue("client")
    a, b, outsider = await credentials(session, await parties(session, 3))
    invitation = body(a, b)
    sent = await http.post("/v1/connections", headers=a[0], json=invitation)
    assert sent.status_code == 200, sent.text
    connection_id = sent.json()["connection"]["id"]
    route = f"/v1/connections/{connection_id}/respond"
    assert (
        await http.post(route, headers=a[0], json=body(a, action="accept", revision=1))
    ).status_code == 409
    assert (
        await http.post(route, headers=outsider[0], json=body(b, action="accept", revision=1))
    ).status_code == 404
    assert (
        await http.post(route, headers=b[0], json=body(b, action="accept", revision=1))
    ).status_code == 200
    retry = await http.post("/v1/connections", headers=a[0], json=invitation)
    assert retry.json()["replayed"] and retry.json()["committed_revision"] == 1
    assert retry.json()["connection"]["state"] == "accepted"
    assert await session.scalar(select(func.count()).select_from(ConnectionCommand)) == 2
    await session.commit()
    assert (
        await http.post(route, headers=a[0], json=body(a, action="block", revision=2))
    ).status_code == 200
    directory = (await http.get(f"/v1/connections/discover?profile_id={b[1]}", headers=b[0])).json()
    assert all(p["id"] != a[1] for p in directory["profiles"])


async def test_accepted_connection_cannot_enumerate_peer_intake_or_private_client_data(
    request, session
):
    http = request.getfixturevalue("client")
    a, b = await credentials(session, await parties(session))
    person = await personal_agent(session)
    professional = await session.get(AgentIdentity, b[2])
    matter, mandate = await grant_test_mandate(
        session,
        personal_agent=person,
        recipients=[professional],
        question="A private intake question",
        facts={"client_identity": "Synthetic confidential client"},
        shareable=("client_identity",),
    )
    thread = NetworkThread(
        initiator_agent_id=person.id, recipient_agent_id=professional.id, matter_id=matter.id
    )
    session.add(thread)
    await session.commit()
    from tests.conftest import send_approved_request
    message = await send_approved_request(
        session,
        authenticated_agent_id=person.id,
        msg=inbox.OutboundMessage(
            thread_id=thread.id,
            recipient_agent_id=professional.id,
            client_message_id="private-intake",
            message_type="service_query",
            purpose="Intake",
            mandate_id=mandate.id,
            payload=mandate.question,
            disclosed_fact_keys=("client_identity",),
        ),
    )
    await professional_agent.handle_request(
        session, MockProvider(), inbound=message, jurisdiction="j", category="p"
    )
    matter_id, thread_id = matter.id, thread.id
    await session.commit()
    await connect(http, a, b)
    assert (
        await http.get(f"/v1/agent-network/threads/{thread_id}", headers=a[0])
    ).status_code == 404
    assert (
        await http.get(f"/v1/agent-network/threads/{thread_id}", headers=b[0])
    ).status_code == 200
    assert (await http.get("/v1/reviews/inbox", headers=a[0])).json()["reviews"] == []
    for party in (a, b):
        assert (
            await http.get(f"/v1/inquiries/{matter_id}/summary", headers=party[0])
        ).status_code == 404
        assert (await http.get("/v1/inquiries", headers=party[0])).json() == {"matters": []}
        status = await http.get(f"/v1/connections?profile_id={party[1]}", headers=party[0])
        assert status.status_code == 200
        assert "Synthetic confidential client" not in status.text
        assert "client_identity" not in status.text
        assert "matter_id" not in status.text


async def test_connection_payload_rejects_client_content_and_anonymous_or_wrong_principals(
    request, session
):
    http = request.getfixturevalue("client")
    a, b = await credentials(session, await parties(session))
    assert (await http.get(f"/v1/connections?profile_id={a[1]}")).status_code == 401
    assert (await http.get(f"/v1/connections?profile_id={a[1]}", headers=b[0])).status_code == 404
    assert (
        await http.post(
            "/v1/connections",
            headers=a[0],
            json={**body(a, b), "client_name": "Synthetic confidential client"},
        )
    ).status_code == 422
    assert (
        await http.post("/v1/connections", headers=a[0], json=body(a, b, action="accept"))
    ).status_code == 422
    assert await session.scalar(select(func.count()).select_from(ConnectionCommand)) == 0


async def test_connection_pages_and_directory_cursors_keep_actor_scope(request, session):
    http = request.getfixturevalue("client")
    a, b, c, d = await credentials(session, await parties(session, 4))
    for peer in (b, c):
        assert (
            await http.post("/v1/connections", headers=a[0], json=body(a, peer))
        ).status_code == 200
    first = (await http.get(f"/v1/connections?profile_id={a[1]}&limit=1", headers=a[0])).json()
    second = (
        await http.get(
            f"/v1/connections?profile_id={a[1]}&limit=1&before={first['before']}", headers=a[0]
        )
    ).json()
    assert first["connections"][0]["id"] != second["connections"][0]["id"]
    assert second["before"] is None
    assert (
        await http.get(f"/v1/connections?profile_id={d[1]}&before={first['before']}", headers=d[0])
    ).status_code == 404
    people = (
        await http.get(f"/v1/connections/discover?profile_id={a[1]}&limit=1", headers=a[0])
    ).json()
    more = (
        await http.get(
            f"/v1/connections/discover?profile_id={a[1]}&after={people['after']}", headers=a[0]
        )
    ).json()
    assert all(p["id"] != people["profiles"][0]["id"] for p in more["profiles"])
    assert (
        await http.get(f"/v1/connections?profile_id={a[1]}&limit=51", headers=a[0])
    ).status_code == 422


async def test_http_rate_limit_is_explicit_and_does_not_stop_a_restricting_block(
    request, session, monkeypatch
):
    http = request.getfixturevalue("client")
    a, b, c = await credentials(session, await parties(session, 3))
    monkeypatch.setenv("CONNECTION_REQUESTS_PER_DAY", "1")
    get_settings.cache_clear()
    try:
        assert (
            await http.post("/v1/connections", headers=a[0], json=body(a, b))
        ).status_code == 200
        limited = await http.post("/v1/connections", headers=a[0], json=body(a, c))
        assert limited.status_code == 429 and limited.json()["code"] == "connection_rate_limit"
        assert (
            await http.post("/v1/connections", headers=a[0], json=body(a, c, "block"))
        ).status_code == 200
    finally:
        get_settings.cache_clear()
