"""Documents HTTP API: auth, isolation, limits, blocked storage, lifecycle."""
import uuid

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.api.documents import get_storage
from app.db import session as db_session
from app.documents.settings import DocumentSettings, get_document_settings
from app.main import create_app
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth
from tests.documents_helpers import DOCX_MIME, PNG, MemoryStorage, docx_bytes, para

pytestmark = requires_pg


@pytest_asyncio.fixture
async def ctx(session):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override_session():
        async with maker() as s:
            yield s

    storage = MemoryStorage()
    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override_session
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_document_settings] = lambda: DocumentSettings(
        max_file_bytes=200_000)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c, app, storage
    await engine.dispose()


async def _matter(c, sub):
    r = await c.post("/v1/inquiries", headers=_auth(sub), json={"topic": "t"})
    assert r.status_code == 201
    return r.json()["id"]


def _post(c, matter, sub, data, mime=DOCX_MIME, suffix=""):
    return c.post(f"/v1/matters/{matter}/documents{suffix}", content=data,
                  headers={**_auth(sub), "content-type": mime})


async def test_upload_list_detail_delete_and_limits(ctx):
    c, _, storage = ctx
    sub = "u_" + uuid.uuid4().hex
    m = await _matter(c, sub)
    r = await _post(c, m, sub, docx_bytes(para("hello")))
    assert r.status_code == 201
    body = r.json()
    assert body["limits"]["max_pages_per_review"] == 100 * 2
    assert body["limits"]["max_pages_per_file"] == 100
    assert body["deduplicated"] is False
    doc = body["document"]
    assert doc["versions"][0]["state"] == "quarantined"
    assert doc["versions"][0]["model_eligible"] is False
    assert "hello" not in r.text

    again = await _post(c, m, sub, docx_bytes(para("hello")))
    assert again.status_code == 200 and again.json()["deduplicated"] is True

    lst = await c.get(f"/v1/matters/{m}/documents", headers=_auth(sub))
    assert [d["id"] for d in lst.json()["documents"]] == [doc["id"]]
    det = await c.get(f"/v1/matters/{m}/documents/{doc['id']}", headers=_auth(sub))
    assert det.status_code == 200

    d = await c.delete(f"/v1/matters/{m}/documents/{doc['id']}", headers=_auth(sub))
    assert d.status_code == 204 and storage.objects == {}
    gone = await c.get(f"/v1/matters/{m}/documents/{doc['id']}", headers=_auth(sub))
    assert gone.status_code == 404
    lst2 = await c.get(f"/v1/matters/{m}/documents", headers=_auth(sub))
    assert lst2.json()["documents"] == []


async def test_cross_user_and_cross_matter_are_404(ctx):
    c, _, _ = ctx
    a, b = "u_" + uuid.uuid4().hex, "u_" + uuid.uuid4().hex
    ma, mb = await _matter(c, a), await _matter(c, b)
    ma2 = await _matter(c, a)
    doc = (await _post(c, ma, a, docx_bytes(para("x")))).json()["document"]["id"]
    base = f"/v1/matters/{ma}/documents"
    assert (await c.get(f"{base}/{doc}", headers=_auth(b))).status_code == 404
    assert (await c.get(f"/v1/matters/{mb}/documents/{doc}", headers=_auth(b))).status_code == 404
    assert (await c.get(f"/v1/matters/{ma2}/documents/{doc}", headers=_auth(a))).status_code == 404
    assert (await c.delete(f"{base}/{doc}", headers=_auth(b))).status_code == 404
    assert (await _post(c, ma, b, docx_bytes(para("y")))).status_code == 404
    assert (await _post(c, ma, b, docx_bytes(para("y")), suffix=f"/{doc}/replace")
            ).status_code == 404
    assert (await c.post(f"/v1/matters/{ma}/document-facts/{uuid.uuid4().hex}/confirm",
                         headers=_auth(a))).status_code == 404
    assert (await c.get(f"{base}/{doc}", headers=_auth(a))).status_code == 200


async def test_requires_auth(ctx):
    c, _, _ = ctx
    r = await c.post("/v1/matters/abc/documents", content=b"x")
    assert r.status_code == 401


async def test_validation_errors_carry_no_content(ctx):
    c, _, _ = ctx
    sub = "u_" + uuid.uuid4().hex
    m = await _matter(c, sub)
    assert (await _post(c, m, sub, b"")).status_code == 400
    r = await _post(c, m, sub, b"SECRET-CONTENT plain text", "text/plain")
    assert r.status_code == 415 and "SECRET" not in r.text
    assert (await _post(c, m, sub, PNG, DOCX_MIME)).status_code == 415
    big = await _post(c, m, sub, b"\x89PNG\r\n\x1a\n" + b"0" * 300_000, "image/png")
    assert big.status_code == 413
    assert big.json()["code"] == "file_too_large"


async def test_storage_unconfigured_is_blocked_503(ctx):
    c, app, _ = ctx
    sub = "u_" + uuid.uuid4().hex
    m = await _matter(c, sub)
    app.dependency_overrides[get_storage] = lambda: None
    r = await _post(c, m, sub, docx_bytes(para("x")))
    assert r.status_code == 503 and r.json()["code"] == "document_storage_blocked"
    lst = await c.get(f"/v1/matters/{m}/documents", headers=_auth(sub))
    assert lst.json()["documents"] == []


async def test_replace_endpoint_supersedes(ctx):
    c, _, storage = ctx
    sub = "u_" + uuid.uuid4().hex
    m = await _matter(c, sub)
    doc = (await _post(c, m, sub, docx_bytes(para("one")))).json()["document"]
    r = await _post(c, m, sub, docx_bytes(para("two")), suffix=f"/{doc['id']}/replace")
    assert r.status_code == 201
    versions = r.json()["document"]["versions"]
    assert len(versions) == 2 and versions[0]["superseded"] is True
    assert versions[1]["supersedes_id"] == versions[0]["id"]
    assert r.json()["document"]["current_version_id"] == versions[1]["id"]
    assert len(storage.objects) == 2


async def test_capability_report_documents_blocked(ctx):
    from app.core.capabilities import capability_report
    from app.core.config import get_settings
    rep = capability_report(get_settings())["capabilities"]["documents"]
    assert rep["malware_scanner"]["state"] == "blocked"
    assert rep["ocr"]["state"] == "blocked"
    assert rep["pdf_parser"]["state"] == "available"
    assert rep["state"] == "blocked"
