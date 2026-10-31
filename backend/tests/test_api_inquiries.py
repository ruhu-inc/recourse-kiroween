"""HTTP API tests (R01, R02, R11) with dev-JWT auth.

Exercises the full stack: bearer auth -> principal resolution -> service -> DB.
Uses an unsigned dev token (environment=development) so no live Clerk is needed.
"""
import uuid

import jwt
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.db import session as db_session
from app.main import create_app
from tests.conftest import TEST_DB_URL, requires_pg

pytestmark = requires_pg


def _dev_token(sub: str) -> str:
    return jwt.encode({"sub": sub}, "dev-secret-key-for-local-tests-only-32b", algorithm="HS256")


def _auth(sub: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {_dev_token(sub)}"}


@pytest_asyncio.fixture
async def client(session):
    """App client sharing the test database engine/session factory."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override_session():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await engine.dispose()


async def test_coverage_is_honest_when_unactivated(client):
    r = await client.get("/v1/coverage")
    assert r.status_code == 200
    body = r.json()
    assert body["jurisdictions"] == []
    assert "not available" in body["note"]


async def test_create_and_summarise_inquiry(client):
    sub = "user_" + uuid.uuid4().hex
    r = await client.post("/v1/inquiries", headers=_auth(sub),
                          json={"jurisdiction": "configured_jurisdiction",
                                "topic": "services_contract", "conversation_language": "en"})
    assert r.status_code == 201
    inq = r.json()
    assert inq["jurisdiction"] == "configured_jurisdiction"

    # Add a user-asserted fact (confirmed) and an extracted one (candidate).
    await client.post(f"/v1/inquiries/{inq['id']}/facts", headers=_auth(sub),
                      json={"key": "amount", "value": "500000", "origin": "user_assertion"})
    await client.post(f"/v1/inquiries/{inq['id']}/facts", headers=_auth(sub),
                      json={"key": "landlord", "value": "Acme", "origin": "extracted"})

    s = await client.get(f"/v1/inquiries/{inq['id']}/summary", headers=_auth(sub))
    assert s.status_code == 200
    summary = s.json()
    assert {f["key"] for f in summary["confirmed_facts"]} == {"amount"}
    assert {f["key"] for f in summary["open_questions"]} == {"landlord"}


async def test_requires_auth(client):
    r = await client.post("/v1/inquiries", json={"topic": "x"})
    assert r.status_code == 401
    assert r.json()["code"] == "unauthorized"


async def test_other_user_cannot_read_summary(client):
    owner = "user_" + uuid.uuid4().hex
    attacker = "user_" + uuid.uuid4().hex
    r = await client.post("/v1/inquiries", headers=_auth(owner), json={"topic": "private"})
    inq_id = r.json()["id"]
    # Attacker gets 404 (not 403) — no enumeration (R02.4).
    s = await client.get(f"/v1/inquiries/{inq_id}/summary", headers=_auth(attacker))
    assert s.status_code == 404


async def test_fact_correction_via_patch(client):
    sub = "user_" + uuid.uuid4().hex
    r = await client.post("/v1/inquiries", headers=_auth(sub), json={"topic": "t"})
    inq_id = r.json()["id"]
    f = await client.post(f"/v1/inquiries/{inq_id}/facts", headers=_auth(sub),
                          json={"key": "amount", "value": "500000", "origin": "user_assertion"})
    fact_id = f.json()["id"]
    corrected = await client.patch(f"/v1/facts/{fact_id}", headers=_auth(sub),
                                   json={"new_value": "750000"})
    assert corrected.status_code == 200
    assert corrected.json()["value"] == "750000"
    # Correcting the superseded original again returns 409.
    again = await client.patch(f"/v1/facts/{fact_id}", headers=_auth(sub),
                               json={"new_value": "900000"})
    assert again.status_code == 409
    assert again.json()["code"] == "stale_fact"
