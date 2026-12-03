"""Document pipeline wired into durable jobs: one bounded stage per job."""
import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.api.documents import get_storage
from app.core.config import get_settings
from app.db import session as db_session
from app.documents import jobs, service, states
from app.documents.settings import DocumentSettings, get_document_settings
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.documents import PrivateDocumentVersion
from app.models.durable import ProcessingJob
from app.models.identity import User
from app.models.inquiry import Inquiry
from app.services.task_service import database_time
from app.workers import dispatch as dispatch_svc
from app.workers import processor
from app.workers.service import process_job_request
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth
from tests.documents_helpers import DOCX_MIME, FakeScanner, MemoryStorage, docx_bytes, para

pytestmark = requires_pg
S = DocumentSettings()


class FakeDispatcher:
    mode = "fake"

    def __init__(self) -> None:
        self.wakes: list[dispatch_svc.Wake] = []

    async def dispatch(self, wake):
        self.wakes.append(wake)
        return "created"


@pytest.fixture
def providers(monkeypatch):
    """Providers the worker would build; the scanner is a test double."""
    state = {"storage": MemoryStorage(), "scanner": FakeScanner(), "ocr": None}

    def build():
        return jobs.Providers(settings=S, storage=state["storage"], scanner=state["scanner"],
                              ocr=state["ocr"])

    monkeypatch.setattr(jobs, "build_providers", build)
    return state


async def _user_matter(session):
    u = User(auth_subject="u_" + uuid.uuid4().hex, display_name="x")
    session.add(u)
    await session.flush()
    m = Inquiry(owner_user_id=u.id, topic="t")
    session.add(m)
    await session.flush()
    return u, m


async def _upload(session, providers, data=None):
    u, m = await _user_matter(session)
    doc, v, _ = await service.create_document(
        session, providers["storage"], owner_user_id=u.id, matter_id=m.id,
        data=data or docx_bytes(para("Clause 1")), declared_mime=DOCX_MIME, settings=S)
    await session.commit()
    return u, m, doc, v


async def _jobs(session, version_id):
    return list((await session.execute(
        select(ProcessingJob).where(ProcessingJob.document_version_id == version_id)
        .order_by(ProcessingJob.created_at, ProcessingJob.id)
        .execution_options(populate_existing=True))).scalars())


async def _run(session):
    return await processor.run_once(session, MockProvider())


async def test_upload_enqueues_one_job_and_is_idempotent(session, providers):
    _, _, _, v = await _upload(session, providers)
    [job] = await _jobs(session, v.id)
    assert job.kind == "document_version" and job.state == "queued"
    again = await jobs.enqueue_version_job(session, v.id)
    await session.commit()
    assert again.id == job.id
    assert len(await _jobs(session, v.id)) == 1


async def test_upload_scan_extract_ready_through_real_processor(session, providers):
    _, _, _, v = await _upload(session, providers)
    first = await _run(session)
    assert first["outcome"] == "advanced" and first["state"] == states.EXTRACTING
    await session.refresh(v)
    assert v.state == states.EXTRACTING
    rows = await _jobs(session, v.id)
    assert [j.state for j in rows] == ["done", "queued"]  # next stage is its own job
    second = await _run(session)
    assert second["outcome"] == "advanced" and second["state"] == states.READY
    await session.refresh(v)
    assert v.state == states.READY
    assert [j.state for j in await _jobs(session, v.id)] == ["done", "done"]
    # Read and scanned: its key facts are queued as their own model job, and
    # nothing else (a clean upload needs no choice of how to read it).
    queued = (await session.execute(select(ProcessingJob).where(
        ProcessingJob.state == "queued"))).scalars().all()
    assert [j.kind for j in queued] == ["document_work"]
    await session.commit()
    await _run(session)
    assert await _run(session) is None  # nothing left to do
    assert providers["scanner"].calls == 1


async def test_blocked_scanner_waits_and_reconcile_rewakes(session, providers):
    providers["scanner"] = None
    _, _, _, v = await _upload(session, providers)
    out = await _run(session)
    assert out["outcome"] == "blocked" and out["reason"] == "scanner_not_configured"
    [job] = await _jobs(session, v.id)
    await session.refresh(job)
    assert job.state == "queued" and job.attempts == 0  # waiting, attempt refunded
    assert (job.error or "").startswith("blocked:")
    await session.refresh(v)
    assert v.state == states.QUARANTINED

    # Only the reconcile sweep re-wakes it; a confirmed fresh wake is left alone.
    dispatcher = FakeDispatcher()
    report = await dispatch_svc.reconcile(
        session, dispatcher, settings=get_settings(), max_attempts=processor.MAX_ATTEMPTS)
    assert report.dispatched == 1 and dispatcher.wakes[0].job_id == job.id
    again = await dispatch_svc.reconcile(
        session, dispatcher, settings=get_settings(), max_attempts=processor.MAX_ATTEMPTS)
    assert again.examined == 0 and len(dispatcher.wakes) == 1

    # Once the scanner is configured the same job completes the stage.
    providers["scanner"] = FakeScanner()
    out = await _run(session)
    assert out["outcome"] == "advanced"
    await session.refresh(v)
    assert v.state == states.EXTRACTING


async def test_blocked_storage_waits(session, providers):
    _, _, _, v = await _upload(session, providers)
    providers["storage"] = None
    out = await _run(session)
    assert out["outcome"] == "blocked" and out["reason"] == "storage_not_configured"
    [job] = await _jobs(session, v.id)
    await session.refresh(job)
    assert job.state == "queued" and job.attempts == 0


async def test_scanner_error_waits_instead_of_looping(session, providers):
    providers["scanner"] = FakeScanner(verdict="error", result_id="e1")
    _, _, _, v = await _upload(session, providers)
    out = await _run(session)
    assert out["outcome"] == "blocked" and out["reason"] == "scan_error"
    rows = await _jobs(session, v.id)
    assert [j.state for j in rows] == ["queued"]  # no second job, no spin


async def test_blocked_ocr_waits_on_extract_stage(session, providers):
    class BrokenOcr:
        async def recognize(self, data, mime):
            raise RuntimeError("down")

    from tests.documents_helpers import PNG

    providers["ocr"] = BrokenOcr()
    u, m = await _user_matter(session)
    _, v, _ = await service.create_document(
        session, providers["storage"], owner_user_id=u.id, matter_id=m.id, data=PNG,
        declared_mime="image/png", settings=S)
    await session.commit()
    assert (await _run(session))["outcome"] == "advanced"
    out = await _run(session)
    assert out["outcome"] == "blocked" and out["reason"] == "ocr_unavailable"
    states_now = [j.state for j in await _jobs(session, v.id)]
    assert states_now == ["done", "queued"]


async def test_tombstone_during_pending_job_ends_quietly(session, providers):
    u, m, doc, v = await _upload(session, providers)
    await service.tombstone_document(
        session, owner_user_id=u.id, matter_id=m.id, document_id=doc.id)
    await session.commit()
    out = await _run(session)
    assert out["outcome"] == "stale"
    [job] = await _jobs(session, v.id)
    await session.refresh(job)
    assert job.state == "done"
    await session.refresh(v)
    assert v.state == states.QUARANTINED and providers["scanner"].calls == 0
    assert await jobs.enqueue_version_job(session, v.id) is None


async def test_replace_supersedes_pending_job_and_queues_new_one(session, providers):
    u, m, doc, v1 = await _upload(session, providers)
    v2, _ = await service.replace_document(
        session, providers["storage"], owner_user_id=u.id, matter_id=m.id,
        document_id=doc.id, data=docx_bytes(para("Clause 2")), declared_mime=DOCX_MIME,
        settings=S)
    await session.commit()
    [old_job] = await _jobs(session, v1.id)
    [new_job] = await _jobs(session, v2.id)
    assert new_job.state == "queued"
    first = await processor.claim_job(session, old_job.id)
    out = await processor.process(session, MockProvider(), first)
    assert out["outcome"] == "stale"
    await session.refresh(v1)
    assert v1.state == states.QUARANTINED and v1.superseded
    out2 = await processor.run_once(session, MockProvider())
    assert out2["state"] == states.EXTRACTING


async def test_duplicate_delivery_is_noop(session, providers):
    _, _, _, v = await _upload(session, providers)
    [job] = await _jobs(session, v.id)
    job_id, vid = job.id, v.id
    claim = await processor.claim_job(session, job_id)
    await processor.process(session, MockProvider(), claim)
    assert await processor.claim_job(session, job_id) is None  # already done
    resp = await process_job_request(session, MockProvider(), get_settings(), job_id)
    body = json.loads(resp.body)
    assert body["result"] == "already_completed"
    assert providers["scanner"].calls == 1
    assert len(await _jobs(session, vid)) == 2  # exactly the extract stage was added


async def test_concurrent_claim_is_leased_elsewhere(session, providers):
    _, _, _, v = await _upload(session, providers)
    [job] = await _jobs(session, v.id)
    assert await processor.claim_job(session, job.id) is not None
    resp = await process_job_request(session, MockProvider(), get_settings(), job.id)
    assert json.loads(resp.body)["result"] == "leased_elsewhere"


async def test_worker_response_reports_waiting_for_blocked(session, providers):
    providers["scanner"] = None
    _, _, _, v = await _upload(session, providers)
    [job] = await _jobs(session, v.id)
    resp = await process_job_request(session, MockProvider(), get_settings(), job.id)
    body = json.loads(resp.body)
    assert resp.status_code == 200
    assert body["result"] == "waiting" and body["state"] == "queued"
    assert body["reason"] == "scanner_not_configured"


async def test_superseded_lease_rolls_back_stage(session, providers):
    _, _, _, v = await _upload(session, providers)
    [job] = await _jobs(session, v.id)
    stale = await processor.claim_job(session, job.id)
    row = await session.get(ProcessingJob, job.id, populate_existing=True)
    row.lease_expires_at = (await database_time(session)) - timedelta(seconds=5)
    await session.commit()
    fresh = await processor.claim_job(session, job.id)
    assert fresh is not None and fresh.lease_token == stale.lease_token + 1
    with pytest.raises(processor.StaleJobLeaseError):
        await processor.process(session, MockProvider(), stale)
    await session.rollback()
    await session.refresh(v)
    assert v.state == states.QUARANTINED  # the stale worker's stage rolled back
    assert len(await _jobs(session, v.id)) == 1
    out = await processor.process(session, MockProvider(), fresh)
    assert out["outcome"] == "advanced"


async def test_next_stage_is_dispatched_after_commit(session, providers, monkeypatch):
    dispatcher = FakeDispatcher()
    monkeypatch.setattr(dispatch_svc, "get_dispatcher", lambda: dispatcher)
    _, _, _, v = await _upload(session, providers)
    out = await _run(session)
    assert out["outcome"] == "advanced" and "next_job_id" not in out
    rows = await _jobs(session, v.id)
    assert [w.job_id for w in dispatcher.wakes] == [rows[1].id]
    await session.refresh(rows[1])
    assert rows[1].dispatched_at is not None


async def test_api_upload_and_replace_dispatch_after_commit(session, providers):
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override_session():
        async with maker() as s:
            yield s

    dispatcher = FakeDispatcher()
    storage = providers["storage"]
    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override_session
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_document_settings] = lambda: DocumentSettings()
    app.dependency_overrides[dispatch_svc.get_dispatcher] = lambda: dispatcher
    sub = "u_" + uuid.uuid4().hex
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        m = (await c.post("/v1/inquiries", headers=_auth(sub), json={"topic": "t"})).json()["id"]
        hdr = {**_auth(sub), "content-type": DOCX_MIME}
        r = await c.post(f"/v1/matters/{m}/documents", content=docx_bytes(para("a")),
                         headers=hdr)
        assert r.status_code == 201
        doc = r.json()["document"]
        assert len(dispatcher.wakes) == 1
        r2 = await c.post(f"/v1/matters/{m}/documents/{doc['id']}/replace",
                          content=docx_bytes(para("b")), headers=hdr)
        assert r2.status_code == 201
        assert len(dispatcher.wakes) == 2
        r3 = await c.post(f"/v1/matters/{m}/documents", content=docx_bytes(para("b")),
                          headers=hdr)
        assert r3.status_code == 200 and r3.json()["deduplicated"] is True
        assert len(dispatcher.wakes) == 2  # a deduplicated upload queues nothing new
    async with maker() as s:
        n = (await s.execute(select(func.count()).select_from(ProcessingJob).where(
            ProcessingJob.kind == "document_version"))).scalar()
        assert n == 2
        versions = (await s.execute(select(PrivateDocumentVersion))).scalars().all()
        assert len(versions) == 2
    await engine.dispose()
