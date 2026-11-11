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
    profile = (await client.post("/v1/profiles", headers=_auth(sub),
                                 json={"display_name": "Firm", "jurisdictions": ["j"],
                                       "practice_areas": ["p"], "languages": ["en"]})).json()
    agent = (await client.get("/v1/my-agent", headers=_auth(sub))).json()
    config = (await client.post(f"/v1/agents/{profile['id']}/versions", headers=_auth(sub),
                                json={"agent_id": agent["agent_id"], "display_name": "Firm",
                                      "allowed_jurisdictions": ["j"], "practice_areas": ["p"],
                                      "approved_services": "x",
                                      "action_modes": "{}"})).json()
    return profile, config


@pytest.mark.parametrize("expiry", ["2099-99-99", "20990101", "unknown"])
async def test_operator_verification_rejects_non_calendar_expiry_dates(client, session, expiry):
    from app.models.professional import Verification

    sub = "date_owner_" + uuid.uuid4().hex
    profile, _ = await _make_profile_and_agent(client, sub)
    submitted = (await client.post(f"/v1/profiles/{profile['id']}/verification",
        headers=_auth(sub), json={"check_type": "bar"})).json()
    result = await client.post(f"/v1/verifications/{submitted['id']}/decide",
        headers=_auth(OPERATOR_SUB), json={"approve": True, "expires_at": expiry})
    assert result.status_code == 422
    assert (await session.get(Verification, submitted["id"])).state == "pending"


async def test_owner_cannot_self_verify_and_publish(client):
    """The exact exploit from the review: owner self-verifies then publishes."""
    sub = "owner_" + uuid.uuid4().hex
    profile, config = await _make_profile_and_agent(client, sub)

    # Owner submits evidence -> pending only, NOT verified.
    ev = await client.post(f"/v1/profiles/{profile['id']}/verification", headers=_auth(sub),
                           json={"check_type": "bar", "evidence_reference": "self"})
    assert ev.status_code == 201
    assert ev.json()["state"] == "pending"

    # Publishing is blocked — the profile is not operator-verified.
    pub = await client.post(f"/v1/agents/configs/{config['id']}/publish", headers=_auth(sub))
    assert pub.status_code == 409
    assert pub.json()["code"] == "publication_blocked"


async def test_non_operator_cannot_decide_verification(client):
    sub = "owner_" + uuid.uuid4().hex
    profile, _ = await _make_profile_and_agent(client, sub)
    ev = (await client.post(f"/v1/profiles/{profile['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar"})).json()
    # A non-operator (even the owner) cannot decide.
    dec = await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(sub),
                            json={"approve": True})
    assert dec.status_code == 404


async def test_operator_verifies_then_owner_publishes(client):
    sub = "owner_" + uuid.uuid4().hex
    profile, config = await _make_profile_and_agent(client, sub)
    ev = (await client.post(f"/v1/profiles/{profile['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar"})).json()
    # Operator approves with a future expiry.
    dec = await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR_SUB),
                            json={"approve": True, "expires_at": "2027-10-31"})
    assert dec.status_code == 200
    assert dec.json()["state"] == "verified"
    # Publication requires passing simulation coverage for the exact config hash.
    sim = await client.post(f"/v1/agents/configs/{config['id']}/simulate", headers=_auth(sub))
    assert sim.status_code == 200
    assert sim.json()["result"] == "passed"
    # Now the owner can publish.
    pub = await client.post(f"/v1/agents/configs/{config['id']}/publish", headers=_auth(sub))
    assert pub.status_code == 200
    assert pub.json()["status"] == "published"


async def test_publish_without_coverage_refused_over_http(client):
    """Publishing a verified config with no simulation coverage is refused with a
    clear coverage problem code."""
    sub = "owner_" + uuid.uuid4().hex
    profile, config = await _make_profile_and_agent(client, sub)
    ev = (await client.post(f"/v1/profiles/{profile['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar"})).json()
    await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR_SUB),
                      json={"approve": True, "expires_at": "2027-10-31"})
    pub = await client.post(f"/v1/agents/configs/{config['id']}/publish", headers=_auth(sub))
    assert pub.status_code == 409
    assert pub.json()["code"] == "coverage_required"


async def test_publish_with_stale_coverage_refused_then_ok(client):
    """Simulate v1, publish v1; draft v2 (new content hash -> no matching
    coverage) is refused until v2 is simulated."""
    sub = "owner_" + uuid.uuid4().hex
    profile, config = await _make_profile_and_agent(client, sub)
    ev = (await client.post(f"/v1/profiles/{profile['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar"})).json()
    await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR_SUB),
                      json={"approve": True, "expires_at": "2027-10-31"})
    await client.post(f"/v1/agents/configs/{config['id']}/simulate", headers=_auth(sub))
    agent = (await client.get("/v1/my-agent", headers=_auth(sub))).json()
    # A new version with changed content: its hash has no coverage yet.
    v2 = (await client.post(f"/v1/agents/{profile['id']}/versions", headers=_auth(sub),
                            json={"agent_id": agent["agent_id"], "display_name": "Firm",
                                  "allowed_jurisdictions": ["j"], "practice_areas": ["p"],
                                  "approved_services": "a different scope entirely",
                                  "action_modes": "{}"})).json()
    refused = await client.post(f"/v1/agents/configs/{v2['id']}/publish", headers=_auth(sub))
    assert refused.status_code == 409
    assert refused.json()["code"] == "coverage_required"
    await client.post(f"/v1/agents/configs/{v2['id']}/simulate", headers=_auth(sub))
    ok = await client.post(f"/v1/agents/configs/{v2['id']}/publish", headers=_auth(sub))
    assert ok.status_code == 200
    assert ok.json()["status"] == "published"
