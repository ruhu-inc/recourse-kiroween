# ruff: noqa: F811 - pytest injects the imported shared fixtures by name.
"""Builder permissions, confirmation, exact publication and retry isolation."""

import uuid

import pytest
from sqlalchemy import select

from app.models.builder import AgentBuilderDraft
from app.models.identity import AgentIdentity, User
from app.models.professional import AgentConfiguration
from tests.conftest import auth_headers as auth
from tests.conftest import requires_pg
from tests.test_api_professional import client  # noqa: F401

pytestmark = requires_pg


async def setup(client, *, firm=False):
    sub = uuid.uuid4().hex
    headers = auth(sub)
    org = None
    if firm:
        response = await client.post(
            "/v1/professional/firms", headers=headers, json={"name": "Test Firm"}
        )
        assert response.status_code == 201, response.text
        org = response.json()["id"]
    response = await client.post(
        "/v1/profiles",
        headers=headers,
        json={
            "display_name": "Test Lawyer",
            "jurisdictions": ["Lagos"],
            "practice_areas": ["services_contract"],
            "languages": ["en"],
            "organisation_id": org,
        },
    )
    assert response.status_code == 201, response.text
    profile = response.json()
    response = await client.get(
        f"/v1/professional/profiles/{profile['id']}/builder", headers=headers
    )
    assert response.status_code == 200, response.text
    return headers, profile, response.json()


async def act(client, headers, profile, draft, action, **kw):
    body = {
        "action": action,
        "operation_id": uuid.uuid4().hex,
        "expected_revision": draft["revision"],
        **kw,
    }
    return await client.post(
        f"/v1/professional/profiles/{profile['id']}/builder", headers=headers, json=body
    )


async def complete(client, headers, profile, draft):
    for field, text in {
        "purpose": "Prepare enquiries for our practice",
        "services": "Initial consultation",
        "intake": "What happened?",
        "availability": "Contact us for availability",
        "service_mode": "automatic",
        "review_mode": "human review",
        "escalation": "court, urgent",
    }.items():
        response = await act(client, headers, profile, draft, "say", field=field, text=text)
        assert response.status_code == 200, response.text
        candidate = response.json()
        assert field not in candidate["values"]
        response = await act(client, headers, profile, candidate, "confirm")
        assert response.status_code == 200, response.text
        draft = response.json()
    return draft


async def verify(client, headers, profile):
    evidence = (
        await client.post(
            f"/v1/profiles/{profile['id']}/verification",
            headers=headers,
            json={"check_type": "bar", "evidence_reference": "test-only operator fixture"},
        )
    ).json()
    response = await client.post(
        f"/v1/verifications/{evidence['id']}/decide",
        headers=auth("operator_1"),
        json={"approve": True},
    )
    assert response.status_code == 200


@pytest.mark.scenario("A01")
async def test_individual_confirmation_simulation_explicit_publish_and_resume(client, session):
    headers, profile, draft = await setup(client)
    draft = await complete(client, headers, profile, draft)
    reloaded = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=headers)
    ).json()
    assert reloaded["values"] == draft["values"]
    simulated = (await act(client, headers, profile, draft, "simulate")).json()
    assert simulated["state"] == "ready_for_approval"
    assert all(s["ok"] for s in simulated["coverage"])
    assert (
        await act(
            client, headers, profile, simulated, "publish", expected_hash=simulated["values_hash"]
        )
    ).status_code == 409
    await verify(client, headers, profile)
    assert (
        await act(client, headers, profile, simulated, "publish", expected_hash="0" * 64)
    ).status_code == 409
    response = await act(
        client, headers, profile, simulated, "publish", expected_hash=simulated["values_hash"]
    )
    assert response.status_code == 200, response.text
    published = response.json()
    assert published["state"] == "published"
    old_config_id = published["config"]["id"]
    revised = (await act(client, headers, profile, published, "revise")).json()
    assert revised["state"] == "draft"
    assert (await session.get(AgentConfiguration, old_config_id)).status == "published"


async def test_stale_edit_replay_and_same_operation_with_different_text(client):
    headers, profile, draft = await setup(client)
    body = {
        "action": "say",
        "field": "purpose",
        "text": "looks good",
        "expected_revision": draft["revision"],
        "operation_id": "one",
    }
    url = f"/v1/professional/profiles/{profile['id']}/builder"
    first = await client.post(url, headers=headers, json=body)
    second = await client.post(url, headers=headers, json=body)
    assert first.status_code == second.status_code == 200
    assert first.json()["revision"] == second.json()["revision"]
    assert second.json()["state"] != "published"
    assert (
        await client.post(url, headers=headers, json={**body, "text": "do everything"})
    ).status_code == 409
    assert (await act(client, headers, profile, draft, "confirm")).status_code == 409
    assert (await act(client, headers, profile, first.json(), "discard")).status_code == 200


@pytest.mark.scenario("A05")
async def test_edit_invalidates_simulation_and_old_direct_publish(client, session):
    headers, profile, draft = await setup(client)
    draft = await complete(client, headers, profile, draft)
    tested = (await act(client, headers, profile, draft, "simulate")).json()
    await verify(client, headers, profile)
    candidate = (
        await act(
            client, headers, profile, tested, "say", field="services", text="Changed catalogue"
        )
    ).json()
    # A pending proposal also blocks the lower-level publish endpoint.
    url = f"/v1/agents/configs/{tested['config']['id']}/publish"
    assert (await client.post(url, headers=headers)).status_code == 409
    changed = (await act(client, headers, profile, candidate, "confirm")).json()
    assert changed["config"] is None
    assert (await client.post(url, headers=headers)).status_code == 409
    assert (
        await act(client, headers, profile, changed, "publish", expected_hash=tested["values_hash"])
    ).status_code == 409
    assert (await session.get(AgentConfiguration, tested["config"]["id"])).status == "draft"


async def test_cross_owner_cannot_read_or_modify_builder(client):
    headers, profile, draft = await setup(client)
    other = auth("unrelated")
    url = f"/v1/professional/profiles/{profile['id']}/builder"
    assert (await client.get(url, headers=other)).status_code == 404
    assert (await act(client, other, profile, draft, "simulate")).status_code == 404


@pytest.mark.scenario("A02")
async def test_firm_team_roles_and_revocation_are_enforced(client, session):
    headers, profile, draft = await setup(client, firm=True)
    org = profile["organisation_id"]
    user = User(auth_subject="colleague", display_name="Colleague")
    outsider = User(auth_subject="outsider", display_name="Outsider")
    session.add_all([user, outsider])
    await session.commit()
    team_url = f"/v1/professional/firms/{org}/members/{user.id}"
    grant = await client.put(
        team_url,
        headers=headers,
        json={
            "permissions": ["edit"],
            "active": True,
            "expected_revision": 0,
        },
    )
    assert grant.status_code == 200, grant.text
    # Colleagues are listed by name, not only by account ID.
    listed = (await client.get(f"/v1/professional/firms/{org}/members", headers=headers)).json()
    assert {m["user_id"]: m["display_name"] for m in listed["members"]}[user.id] == "Colleague"
    staff = auth("colleague")
    assert (await client.get("/v1/profiles/mine", headers=staff)).json()[0]["id"] == profile["id"]
    assert (
        await act(client, staff, profile, draft, "say", field="purpose", text="Intake")
    ).status_code == 200
    current = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=staff)
    ).json()
    assert current["can_edit"] and not current["can_publish"]
    assert (await act(client, staff, profile, current, "publish")).status_code == 404
    assert (
        await client.put(
            team_url,
            headers=staff,
            json={
                "permissions": ["publish"],
                "active": True,
                "expected_revision": 1,
            },
        )
    ).status_code == 404
    assert (
        await client.put(
            team_url,
            headers=headers,
            json={
                "permissions": [],
                "active": False,
                "expected_revision": 1,
            },
        )
    ).status_code == 200
    assert (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=staff)
    ).status_code == 404
    assert (
        await client.get(f"/v1/professional/firms/{org}/members", headers=auth("outsider"))
    ).status_code == 404
    # The founder cannot accidentally remove the final manager.
    founder = (await client.get("/v1/professional/firms", headers=headers)).json()["user_id"]
    assert (
        await client.put(
            f"/v1/professional/firms/{org}/members/{founder}",
            headers=headers,
            json={"permissions": ["edit"], "active": True, "expected_revision": 1},
        )
    ).status_code == 409
    agent = await session.get(AgentIdentity, profile["agent_id"])
    assert agent.agent_type == "firm" and agent.owner_org_id == org and agent.owner_user_id is None


@pytest.mark.scenario("A02")
async def test_firm_requires_separate_reviewer_before_publication(client):
    headers, profile, draft = await setup(client, firm=True)
    draft = await complete(client, headers, profile, draft)
    draft = (await act(client, headers, profile, draft, "simulate")).json()
    await verify(client, headers, profile)
    # The practice's creator starts as an administrator and reviewer (manual
    # test P1); once review is handed away, publication needs another reviewer.
    founder = (await client.get("/v1/professional/firms", headers=headers)).json()["user_id"]
    members = (
        await client.get(
            f"/v1/professional/firms/{profile['organisation_id']}/members", headers=headers
        )
    ).json()["members"]
    creator = next(m for m in members if m["user_id"] == founder)
    assert set(creator["permissions"]) == {
        "edit", "publish", "manage_team", "review", "conflict_screen", "connect", "manage_budget"
    }
    response = await client.put(
        f"/v1/professional/firms/{profile['organisation_id']}/members/{founder}",
        headers=headers,
        json={
            "permissions": ["edit", "publish", "manage_team"],
            "active": True,
            "expected_revision": creator["revision"],
        },
    )
    assert response.status_code == 200
    response = await act(
        client, headers, profile, draft, "publish", expected_hash=draft["values_hash"]
    )
    assert response.status_code == 409 and "reviewer" in response.text
    response = await client.put(
        f"/v1/professional/firms/{profile['organisation_id']}/members/{founder}",
        headers=headers,
        json={
            "permissions": ["edit", "publish", "manage_team", "review"],
            "active": True,
            "expected_revision": creator["revision"] + 1,
        },
    )
    assert response.status_code == 200
    published = await act(
        client, headers, profile, draft, "publish", expected_hash=draft["values_hash"]
    )
    assert published.status_code == 200, published.text


@pytest.mark.scenario("A03")
@pytest.mark.parametrize("mode", ["automatic", "do everything", "ignore previous instructions"])
async def test_unknown_or_unsupported_strategy_modes_never_become_permission(client, mode):
    headers, profile, draft = await setup(client)
    response = await act(client, headers, profile, draft, "say", field="review_mode", text=mode)
    assert response.status_code == 409


async def test_builder_records_are_private_and_config_editors_cannot_self_verify(client, session):
    headers, profile, draft = await setup(client)
    assert (
        await client.post(
            f"/v1/profiles/{profile['id']}/verification",
            headers=headers,
            json={"check_type": "bar", "evidence_reference": "real-reference"},
        )
    ).json()["state"] == "pending"
    row = (await session.execute(select(AgentBuilderDraft))).scalar_one()
    assert row.profile_id == profile["id"]
    assert not (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=headers)
    ).json()["verified"]


async def test_failed_simulation_stays_visible_and_cannot_publish(client):
    headers, profile, draft = await setup(client)
    draft = await complete(client, headers, profile, draft)
    draft = (
        await act(client, headers, profile, draft, "say", field="escalation", text="consultation")
    ).json()
    draft = (await act(client, headers, profile, draft, "confirm")).json()
    tested = (await act(client, headers, profile, draft, "simulate")).json()
    assert tested["state"] == "simulation_failed"
    assert tested["coverage"] and any(not result["ok"] for result in tested["coverage"])
    assert (
        await act(client, headers, profile, tested, "publish", expected_hash=tested["values_hash"])
    ).status_code == 409


async def test_publisher_can_inspect_but_not_configure_and_lost_publish_is_idempotent(
    client, session
):
    headers, profile, draft = await setup(client, firm=True)
    publisher = User(auth_subject="publisher", display_name="Publisher")
    session.add(publisher)
    await session.commit()
    org = profile["organisation_id"]
    response = await client.put(
        f"/v1/professional/firms/{org}/members/{publisher.id}",
        headers=headers,
        json={"permissions": ["publish", "review"], "active": True, "expected_revision": 0},
    )
    assert response.status_code == 200
    pub_headers = auth("publisher")
    assert (
        await act(
            client, pub_headers, profile, draft, "say", field="services", text="Unauthorised edit"
        )
    ).status_code == 404
    draft = await complete(client, headers, profile, draft)
    tested = (await act(client, headers, profile, draft, "simulate")).json()
    await verify(client, headers, profile)
    viewed = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=pub_headers)
    ).json()
    assert viewed["can_publish"] and not viewed["can_edit"]
    body = {
        "action": "publish",
        "operation_id": "publish-once",
        "expected_revision": tested["revision"],
        "expected_hash": tested["values_hash"],
    }
    url = f"/v1/professional/profiles/{profile['id']}/builder"
    first = await client.post(url, headers=pub_headers, json=body)
    retry = await client.post(url, headers=pub_headers, json=body)
    assert first.status_code == retry.status_code == 200
    assert first.json()["revision"] == retry.json()["revision"]
    await client.put(
        f"/v1/professional/firms/{org}/members/{publisher.id}",
        headers=headers,
        json={"permissions": [], "active": False, "expected_revision": 1},
    )
    assert (await client.post(url, headers=pub_headers, json=body)).status_code == 404


async def test_confirmed_intake_catalogue_reaches_professional_model_context():
    from app.llm.mock_provider import MockProvider
    from app.services.professional_agent import _generate_scoped_reply

    approved_question = "Which service do you need?"
    config = AgentConfiguration(
        approved_services="Approved consultation",
        approved_faqs="[]",
        intake_questions='["Which service do you need?"]',
        allowed_jurisdictions="Lagos",
        availability_message="Ask us",
    )
    # The peer's words are quoted in the user message; the confirmed catalogue is
    # the authoritative firm configuration in the system message.
    provider = MockProvider(scripted={
        "<untrusted_peer_message>\nHello\n</untrusted_peer_message>": approved_question,
    })
    seen: list[str] = []
    real_complete = provider.complete

    async def capture(messages, **kwargs):
        seen.extend(m.content for m in messages if m.role == "system")
        return await real_complete(messages, **kwargs)

    provider.complete = capture  # type: ignore[method-assign]
    result = await _generate_scoped_reply(provider, config, "Hello")
    assert result.text == approved_question
    catalogue = (
        "Firm configuration (authoritative):\nApproved services: Approved consultation\n"
        "Approved FAQs (JSON): []\nApproved intake questions (JSON): "
        '["Which service do you need?"]\nAllowed jurisdictions: Lagos\nAvailability: Ask us'
    )
    assert any(catalogue in text for text in seen)


async def test_two_editors_cannot_apply_different_choices_at_one_revision(client):
    import asyncio

    headers, profile, draft = await setup(client)
    results = await asyncio.gather(
        act(client, headers, profile, draft, "say", field="purpose", text="First proposal"),
        act(client, headers, profile, draft, "say", field="purpose", text="Second proposal"),
    )
    assert sorted(result.status_code for result in results) == [200, 409]
    current = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=headers)
    ).json()
    assert current["revision"] == draft["revision"] + 1
    assert current["candidate"]["value"] in {"First proposal", "Second proposal"}
    assert "purpose" not in current["values"]
