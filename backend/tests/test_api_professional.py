"""HTTP tests for the professional flow, focused on the authority holes the
review found: an owner cannot self-verify; only an operator can decide; an
unverified profile cannot publish; expired verification does not count.
"""
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.main import create_app
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth

pytestmark = requires_pg

OPERATOR_SUB = "operator_1"




@pytest_asyncio.fixture
async def client(session, monkeypatch):
    # Configure one operator subject via settings.
    monkeypatch.setenv("OPERATOR_SUBJECTS", OPERATOR_SUB)
    monkeypatch.setenv("ENVIRONMENT", "development")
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


async def _make_profile_and_agent(client, sub):
    from tests.conftest import governed_publish_http

    profile = (await client.post("/v1/profiles", headers=_auth(sub),
                                 json={"display_name": "Firm", "jurisdictions": ["j"],
                                       "practice_areas": ["p"], "languages": ["en"]})).json()
    tested = await governed_publish_http(
        client,
        headers=_auth(sub),
        profile_id=profile["id"],
        services="x",
        service_mode="human_required",
        review_mode="human_required",
        publish=False,
    )
    return profile, tested["config"], tested["values_hash"]


@pytest.mark.parametrize("expiry", ["2099-99-99", "20990101", "unknown"])
async def test_operator_verification_rejects_non_calendar_expiry_dates(client, session, expiry):
    from app.models.professional import Verification

    sub = "date_owner_" + uuid.uuid4().hex
    profile, _, _ = await _make_profile_and_agent(client, sub)
    submitted = (await client.post(f"/v1/profiles/{profile['id']}/verification",
        headers=_auth(sub), json={"check_type": "bar"})).json()
    result = await client.post(f"/v1/verifications/{submitted['id']}/decide",
        headers=_auth(OPERATOR_SUB), json={"approve": True, "expires_at": expiry})
    assert result.status_code == 422
    assert (await session.get(Verification, submitted["id"])).state == "pending"


async def test_owner_cannot_self_verify_and_publish(client):
    """The exact exploit from the review: owner self-verifies then publishes."""
    sub = "owner_" + uuid.uuid4().hex
    profile, config, tested_hash = await _make_profile_and_agent(client, sub)

    # Owner submits evidence -> pending only, NOT verified.
    ev = await client.post(f"/v1/profiles/{profile['id']}/verification", headers=_auth(sub),
                           json={"check_type": "bar", "evidence_reference": "self"})
    assert ev.status_code == 201
    assert ev.json()["state"] == "pending"

    # Publishing is blocked — the profile is not operator-verified.
    pub = await client.post(
        f"/v1/agents/configs/{config['id']}/publish",
        headers=_auth(sub),
        json={"expected_hash": tested_hash},
    )
    assert pub.status_code == 409
    assert pub.json()["code"] == "publication_blocked"


async def test_non_operator_cannot_decide_verification(client):
    sub = "owner_" + uuid.uuid4().hex
    profile, _, _ = await _make_profile_and_agent(client, sub)
    ev = (await client.post(f"/v1/profiles/{profile['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar"})).json()
    # A non-operator (even the owner) cannot decide.
    dec = await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(sub),
                            json={"approve": True})
    assert dec.status_code == 404


async def test_operator_verifies_then_owner_publishes(client):
    sub = "owner_" + uuid.uuid4().hex
    profile, config, tested_hash = await _make_profile_and_agent(client, sub)
    ev = (await client.post(f"/v1/profiles/{profile['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar"})).json()
    # Operator approves with a future expiry.
    dec = await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR_SUB),
                            json={"approve": True, "expires_at": "2027-10-31"})
    assert dec.status_code == 200
    assert dec.json()["state"] == "verified"
    # Now the owner can publish with the exact tested hash.
    pub = await client.post(
        f"/v1/agents/configs/{config['id']}/publish",
        headers=_auth(sub),
        json={"expected_hash": tested_hash},
    )
    assert pub.status_code == 200
    assert pub.json()["status"] == "published"


async def test_publish_without_coverage_refused_over_http(client, session):
    """Publishing a verified config whose coverage record is missing is refused
    with typed code `coverage_required`."""
    from sqlalchemy import delete

    from app.models.professional import AgentCoverageRecord

    sub = "owner_" + uuid.uuid4().hex
    profile, config, tested_hash = await _make_profile_and_agent(client, sub)
    ev = (await client.post(f"/v1/profiles/{profile['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar"})).json()
    await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR_SUB),
                      json={"approve": True, "expires_at": "2027-10-31"})
    await session.execute(
        delete(AgentCoverageRecord).where(AgentCoverageRecord.config_id == config["id"])
    )
    await session.commit()
    pub = await client.post(
        f"/v1/agents/configs/{config['id']}/publish",
        headers=_auth(sub),
        json={"expected_hash": tested_hash},
    )
    assert pub.status_code == 409
    assert pub.json()["code"] == "coverage_required"


async def test_publish_with_stale_coverage_refused_then_ok(client):
    """Simulate v1, edit the draft (staling coverage/tested hash), then re-simulate
    and publish v2."""
    from tests.conftest import governed_publish_http

    sub = "owner_" + uuid.uuid4().hex
    profile, config, tested_hash = await _make_profile_and_agent(client, sub)
    ev = (await client.post(f"/v1/profiles/{profile['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar"})).json()
    await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR_SUB),
                      json={"approve": True, "expires_at": "2027-10-31"})
    # Changing the draft invalidates v1's tested hash and coverage.
    url = f"/v1/professional/profiles/{profile['id']}/builder"
    draft = (await client.get(url, headers=_auth(sub))).json()
    cand = (
        await client.post(
            url,
            headers=_auth(sub),
            json={
                "action": "say",
                "field": "services",
                "text": "a different scope entirely",
                "expected_revision": draft["revision"],
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).json()
    await client.post(
        url,
        headers=_auth(sub),
        json={
            "action": "confirm",
            "expected_revision": cand["revision"],
            "operation_id": uuid.uuid4().hex,
        },
    )
    refused = await client.post(
        f"/v1/agents/configs/{config['id']}/publish",
        headers=_auth(sub),
        json={"expected_hash": tested_hash},
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "publication_blocked"
    v2 = await governed_publish_http(
        client,
        headers=_auth(sub),
        profile_id=profile["id"],
        services="a different scope entirely",
        publish=False,
    )
    ok = await client.post(
        f"/v1/agents/configs/{v2['config']['id']}/publish",
        headers=_auth(sub),
        json={"expected_hash": v2["values_hash"]},
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "published"


async def test_operator_lists_pending_verifications_with_firm_and_evidence(client):
    """Manual test O1: operators pick pending checks from a list, not by pasted ID."""
    sub = "queue_owner_" + uuid.uuid4().hex
    firm = (await client.post("/v1/professional/firms", headers=_auth(sub),
                              json={"name": "Queue Chambers"})).json()
    profile = (await client.post("/v1/profiles", headers=_auth(sub), json={
        "display_name": "Queue Practice", "organisation_id": firm["id"],
        "jurisdictions": ["lagos"], "practice_areas": ["housing"], "languages": ["en"],
    })).json()
    ev = (await client.post(f"/v1/profiles/{profile['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar", "evidence_reference": "NBA-123"})).json()

    # Not an operator surface for anyone else.
    assert (await client.get("/v1/verifications/pending", headers=_auth(sub))).status_code == 404

    listed = await client.get("/v1/verifications/pending", headers=_auth(OPERATOR_SUB))
    assert listed.status_code == 200
    row = next(r for r in listed.json() if r["id"] == ev["id"])
    assert row["display_name"] == "Queue Practice"
    assert row["organisation_name"] == "Queue Chambers"
    assert row["evidence_reference"] == "NBA-123"
    assert row["submitted_at"] and row["own"] is False

    dec = await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR_SUB),
                            json={"approve": True})
    assert dec.status_code == 200
    after = (await client.get("/v1/verifications/pending", headers=_auth(OPERATOR_SUB))).json()
    assert all(r["id"] != ev["id"] for r in after)


async def test_pending_queue_marks_the_operators_own_firm_and_still_refuses_it(client):
    firm = (await client.post("/v1/professional/firms", headers=_auth(OPERATOR_SUB),
                              json={"name": "Operator's Own Chambers"})).json()
    profile = (await client.post("/v1/profiles", headers=_auth(OPERATOR_SUB), json={
        "display_name": "Own Practice " + uuid.uuid4().hex[:6], "organisation_id": firm["id"],
        "jurisdictions": ["lagos"], "practice_areas": ["housing"], "languages": ["en"],
    })).json()
    ev = (await client.post(f"/v1/profiles/{profile['id']}/verification",
                            headers=_auth(OPERATOR_SUB), json={"check_type": "bar"})).json()
    listed = (await client.get("/v1/verifications/pending", headers=_auth(OPERATOR_SUB))).json()
    assert next(r for r in listed if r["id"] == ev["id"])["own"] is True
    dec = await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR_SUB),
                            json={"approve": True})
    assert dec.status_code == 409
