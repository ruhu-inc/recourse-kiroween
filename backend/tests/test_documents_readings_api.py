"""Readings and contract-set HTTP API: flow, idempotency, isolation, no content in errors."""
import json
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.api.documents import get_storage
from app.db import session as db_session
from app.documents import jobs
from app.documents.settings import DocumentSettings, get_document_settings
from app.legal.assessment.models import ReadingRef
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.workers import processor
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth
from tests.documents_helpers import DOCX_MIME, FakeScanner, MemoryStorage, docx_bytes, para
from tests.test_documents_readings import TRACKED

pytestmark = requires_pg
S = DocumentSettings()
PRIVATE_TEXT = "CONFIDENTIAL-CLAUSE-TEXT-9f3a"


@pytest_asyncio.fixture
async def ctx(session, monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override_session():
        async with maker() as s:
            yield s

    storage = MemoryStorage()
    monkeypatch.setattr(jobs, "build_providers", lambda: jobs.Providers(
        settings=S, storage=storage, scanner=FakeScanner(), ocr=None))
    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override_session
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_document_settings] = lambda: S
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c, session
    await engine.dispose()


async def _matter(c, sub):
    r = await c.post("/v1/inquiries", headers=_auth(sub), json={"topic": "t"})
    return r.json()["id"]


async def _upload_ready(c, session, sub, matter, data):
    r = await c.post(f"/v1/matters/{matter}/documents", content=data,
                     headers={**_auth(sub), "content-type": DOCX_MIME})
    assert r.status_code == 201
    doc_id = r.json()["document"]["id"]
    for _ in range(2):  # scan, then extract: each stage is its own durable job
        assert await processor.run_once(session, MockProvider()) is not None
    return doc_id


def _body(cands, view, cid, selected=()):
    return {"client_request_id": cid, "view": view,
            "expected_extraction_hash": cands["extraction_hash"],
            "expected_revision_map_hash": cands["revision_map_hash"],
            "selected_revision_ids": list(selected)}


async def test_reading_flow_end_to_end(ctx):
    c, session = ctx
    sub = "u_" + uuid.uuid4().hex
    m = await _matter(c, sub)
    h = _auth(sub)
    doc = await _upload_ready(c, session, sub, m, docx_bytes(TRACKED))
    base = f"/v1/matters/{m}/documents/{doc}/readings"

    cands = (await c.get(base, headers=h)).json()
    assert cands["ready_for_selection"] and cands["default_view"] is None
    ids = [r["id"] for r in cands["revisions"]]

    # the version is not usable until a view is chosen and confirmed
    docs = (await c.get(f"/v1/matters/{m}/documents/{doc}", headers=h)).json()
    assert docs["versions"][0]["state"] == "needs_confirmation"

    bad = await c.post(base, headers=h, json=_body(cands, "as_authored", "r0"))
    assert bad.status_code == 422 and bad.json()["code"] == "view_not_available"

    r = await c.post(base, headers=h, json=_body(
        cands, "proposed_changes_applied", "r1", ids))
    assert r.status_code == 201
    reading = r.json()
    assert reading["state"] == "unconfirmed" and reading["confirmed"] is False
    ReadingRef.model_validate(reading["reading_ref"])

    replay = await c.post(base, headers=h, json=_body(
        cands, "proposed_changes_applied", "r1", ids))
    assert replay.status_code == 200 and replay.json()["id"] == reading["id"]
    clash = await c.post(base, headers=h, json=_body(cands, "confirmed_clean_copy", "r1"))
    assert clash.status_code == 409 and clash.json()["code"] == "idempotency_conflict"

    one = f"{base}/{reading['id']}"
    stale = await c.post(f"{one}/confirm", headers=h, json={"expected_revision": 99})
    assert stale.status_code == 409 and stale.json()["code"] == "revision_conflict"
    ok = await c.post(f"{one}/confirm", headers=h, json={"expected_revision": 1})
    assert ok.status_code == 200 and ok.json()["confirmed"] is True
    got = (await c.get(one, headers=h)).json()
    assert got["reading_hash"] == reading["reading_hash"] and got["state"] == "confirmed"
    docs = (await c.get(f"/v1/matters/{m}/documents/{doc}", headers=h)).json()
    assert docs["versions"][0]["state"] == "ready"
    listed = (await c.get(base, headers=h)).json()["readings"]
    assert [x["id"] for x in listed] == [reading["id"]]

    # contract set
    cs_url = f"/v1/matters/{m}/contract-sets"
    created = await c.post(cs_url, headers=h, json={
        "client_request_id": "cs1",
        "members": [{"reading_version_id": reading["id"], "role": "main"}]})
    assert created.status_code == 201
    cs = created.json()
    assert cs["state"] == "unconfirmed" and cs["ready_for_advice"] is False
    done = await c.post(f"{cs_url}/{cs['id']}/confirm", headers=h,
                        json={"expected_revision": cs["revision"]})
    assert done.status_code == 200 and done.json()["confirmed"] is True
    assert done.json()["ready_for_advice"] is True
    assert (await c.get(f"{cs_url}/{cs['id']}", headers=h)).json()["set_hash"] == cs["set_hash"]
    assert len((await c.get(cs_url, headers=h)).json()["contract_sets"]) == 1


@pytest.mark.scenario("RDA17")
async def test_isolation_and_no_content_in_errors(ctx):
    c, session = ctx
    sub, other = "u_" + uuid.uuid4().hex, "u_" + uuid.uuid4().hex
    m = await _matter(c, sub)
    om = await _matter(c, other)
    doc = await _upload_ready(c, session, sub, m, docx_bytes(para("Clause")))
    base = f"/v1/matters/{m}/documents/{doc}/readings"
    cands = (await c.get(base, headers=_auth(sub))).json()
    reading = (await c.post(base, headers=_auth(sub), json=_body(
        cands, "as_authored", "r1"))).json()
    one = f"{base}/{reading['id']}"

    for method, url, body in (
        ("get", base, None), ("get", one, None),
        ("post", base, _body(cands, "as_authored", "x")),
        ("post", f"{one}/confirm", {"expected_revision": 1}),
        ("get", f"/v1/matters/{m}/contract-sets", None),
        ("post", f"/v1/matters/{m}/contract-sets", {
            "client_request_id": "c", "members": [
                {"reading_version_id": reading["id"], "role": "main"}]}),
    ):
        r = await c.request(method, url, headers=_auth(other), json=body)
        assert r.status_code == 404, (method, url)
    # right user, wrong matter
    r = await c.get(f"/v1/matters/{om}/documents/{doc}/readings", headers=_auth(other))
    assert r.status_code == 404

    # submitted text never comes back in an error body
    r = await c.post(f"/v1/matters/{m}/contract-sets", headers=_auth(sub), json={
        "client_request_id": "c9", "members": [
            {"reading_version_id": reading["id"], "role": "main"}],
        "assertions": [{"kind": "precedence", "statement": PRIVATE_TEXT,
                        "member_reading_ids": [reading["id"]], "anchor_ids": [],
                        "confirmed_by_user": True}]})
    assert r.status_code == 422 and PRIVATE_TEXT not in r.text
    r = await c.post(f"/v1/matters/{m}/contract-sets", headers=_auth(sub), content=PRIVATE_TEXT,
                     )
    assert r.status_code == 422 and PRIVATE_TEXT not in r.text
    r = await c.post(f"/v1/matters/{m}/contract-sets", headers=_auth(sub), json={
        "client_request_id": "c10", "members": [
            {"reading_version_id": reading["id"], "role": "main"}],
        "assertions": [{"kind": "precedence", "statement": PRIVATE_TEXT,
                        "member_reading_ids": [reading["id"]], "anchor_ids": ["nope"],
                        "confirmed_by_user": False}]})
    assert r.status_code in (404, 409, 422) and PRIVATE_TEXT not in r.text
    r = await c.post(f"/v1/matters/{m}/contract-sets", headers=_auth(sub),
                     json={"client_request_id": "c11", "members": [
                         {"reading_version_id": reading["id"], "role": "main"}],
                           "surprise": PRIVATE_TEXT})
    assert r.status_code == 422 and PRIVATE_TEXT not in r.text
    assert json.loads(r.text)["code"] == "invalid_request"


@pytest.mark.parametrize("path", ["documents/y/readings", "contract-sets"])
async def test_requires_authentication(ctx, path):
    c, _ = ctx
    assert (await c.get(f"/v1/matters/x/{path}")).status_code == 401
    assert (await c.post(f"/v1/matters/x/{path}", json={})).status_code == 401
