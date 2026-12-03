"""Reading the person's own documents (manual test 2 December 2026, D2, D4, D5).

Real database, synthetic model calls only. A clean upload is relied on as
uploaded once it passed its safety scan; its key facts are proposed for the
person to confirm; a question about the documents is answered from their text
alone, never the law corpus, and a failed run stays visible with its reason."""
from __future__ import annotations

import dataclasses
import json
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.documents import get_storage
from app.core.config import get_settings
from app.db import session as db_session
from app.documents import jobs, readings, service, work
from app.documents.settings import DocumentSettings
from app.llm.base import ModelRole
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.documents import (
    DocumentReadingVersion,
    DocumentWork,
    PrivateDocumentVersion,
)
from app.models.durable import ModelCall, ProcessingJob
from app.models.identity import User
from app.models.inquiry import Fact
from app.services import matter_lifecycle
from app.workers import processor
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as signed_in
from tests.documents_helpers import DOCX_MIME, FakeScanner, MemoryStorage, docx_bytes, para
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg
S = DocumentSettings()

LEASE = ("This tenancy agreement is made between Mr Bayo Adeyemi (the Landlord) and "
         "Ms Funke Ojo (the Tenant).")
DEPOSIT = "The Tenant shall pay a deposit of 500,000 naira before moving in."
ADDRESS = "The property is Flat 3, 12 Allen Avenue, Ikeja, Lagos."
TRACKED = (
    '<w:p><w:r><w:t xml:space="preserve">Rent is </w:t></w:r>'
    '<w:ins w:id="1" w:author="A" w:date="2026-01-02T00:00:00Z">'
    '<w:r><w:t>NGN 900,000</w:t></w:r></w:ins></w:p>'
)


@pytest.fixture
def storage(monkeypatch):
    store = MemoryStorage()

    def build():
        return jobs.Providers(settings=S, storage=store, scanner=FakeScanner(), ocr=None)

    monkeypatch.setattr(jobs, "build_providers", build)
    return store


@pytest_asyncio.fixture
async def client(session, storage):
    get_settings.cache_clear()
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    app.dependency_overrides[get_storage] = lambda: storage
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    await engine.dispose()
    get_settings.cache_clear()


class Provider(MockProvider):
    """Answers every call with the next scripted JSON output."""

    def __init__(self, *outputs: dict):
        super().__init__()
        self.outputs = list(outputs)
        self.calls: list[tuple[ModelRole, list]] = []

    async def complete(self, messages, *, role=ModelRole.PRIMARY, **kwargs):
        self.calls.append((role, messages))
        output = self.outputs[min(len(self.calls), len(self.outputs)) - 1]
        return self.result(messages, json.dumps(output, ensure_ascii=False), role=role)


async def new_matter(client, sub: str) -> str:
    res = await client.post("/v1/inquiries", headers=signed_in(sub), json={"topic": "deposit"})
    assert res.status_code == 201, res.text
    return res.json()["id"]


async def owner_id(session, sub: str) -> str:
    found = (await session.execute(select(User.id).where(User.auth_subject == sub))).scalar_one()
    await session.commit()
    return found


async def run(session, provider, job_id: str) -> dict:
    await session.commit()
    claim = await processor.claim_job(session, job_id)
    assert claim is not None
    return await processor.process(session, provider, claim)


async def upload(client, session, sub: str, matter_id: str, body: str) -> tuple[str, str]:
    """Upload a DOCX and run its scan and extraction jobs; (document_id, version_id)."""
    res = await client.post(f"/v1/matters/{matter_id}/documents", headers={
        **signed_in(sub), "content-type": DOCX_MIME}, content=docx_bytes(body))
    assert res.status_code == 201, res.text
    doc = res.json()["document"]
    version_id = doc["current_version_id"]
    for _ in range(2):
        job_id = (await session.execute(select(ProcessingJob.id).where(
            ProcessingJob.document_version_id == version_id,
            ProcessingJob.state == "queued"))).scalar_one()
        await run(session, MockProvider(), job_id)
    return doc["id"], version_id


async def work_job(session, row_id: str) -> str:
    job_id = (await session.execute(select(ProcessingJob.id).where(
        ProcessingJob.document_work_id == row_id, ProcessingJob.state == "queued",
    ))).scalar_one()
    await session.commit()
    return job_id


async def row(session, row_id: str) -> DocumentWork | None:
    found = await session.get(DocumentWork, row_id, populate_existing=True)
    await session.commit()
    return found


async def key_facts_row(session, version_id: str) -> DocumentWork:
    found = (await session.execute(select(DocumentWork).where(
        DocumentWork.client_request_id == work.KEY_FACT_REQUEST_PREFIX + version_id,
    ).execution_options(populate_existing=True))).scalar_one()
    await session.commit()
    return found


# --- D4: a single upload is used as uploaded -----------------------------------
async def test_a_clean_upload_is_relied_on_as_uploaded_after_its_scan(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await new_matter(client, sub)
    doc_id, version_id = await upload(client, session, sub, matter_id, para(LEASE))
    reading = (await session.execute(select(DocumentReadingVersion).where(
        DocumentReadingVersion.document_version_id == version_id))).scalar_one()
    assert reading.state == "confirmed" and reading.view == "as_authored"
    assert reading.state_reason == "as_uploaded" and reading.revision == 1
    owner = await owner_id(session, sub)
    usable = await readings.usable_documents(session, owner_user_id=owner, matter_id=matter_id)
    assert [u.document_id for u in usable] == [doc_id]
    assert usable[0].reading is not None and LEASE in usable[0].text
    # Asking about it needs no version choice: the scope carries that reading.
    version = await session.get(PrivateDocumentVersion, version_id)
    version.page_count = 1
    scope = await service.create_review_scope(
        session, owner_user_id=owner, matter_id=matter_id, document_version_ids=[version_id],
        settings=S)
    assert scope.reading_version_ids == [reading.id]
    await session.commit()
    # Its key facts are queued for reading.
    assert (await key_facts_row(session, version_id)).state == "queued"


async def test_a_file_with_tracked_changes_waits_for_the_persons_choice(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await new_matter(client, sub)
    _, version_id = await upload(client, session, sub, matter_id, TRACKED)
    assert (await session.execute(select(DocumentReadingVersion).where(
        DocumentReadingVersion.document_version_id == version_id))).first() is None
    owner = await owner_id(session, sub)
    assert await readings.usable_documents(
        session, owner_user_id=owner, matter_id=matter_id) == []
    assert (await session.execute(select(DocumentWork).where(
        DocumentWork.document_version_ids.contains([version_id])))).first() is None


async def test_a_version_that_failed_its_scan_is_never_usable(client, session, storage,
                                                              monkeypatch):
    def infected():
        return jobs.Providers(settings=S, storage=storage, scanner=FakeScanner("infected"),
                              ocr=None)

    monkeypatch.setattr(jobs, "build_providers", infected)
    sub = "u_" + uuid.uuid4().hex
    matter_id = await new_matter(client, sub)
    res = await client.post(f"/v1/matters/{matter_id}/documents", headers={
        **signed_in(sub), "content-type": DOCX_MIME}, content=docx_bytes(para(LEASE)))
    version_id = res.json()["document"]["current_version_id"]
    job_id = (await session.execute(select(ProcessingJob.id).where(
        ProcessingJob.document_version_id == version_id))).scalar_one()
    await run(session, MockProvider(), job_id)
    owner = await owner_id(session, sub)
    assert await readings.usable_documents(
        session, owner_user_id=owner, matter_id=matter_id) == []
    version = await session.get(PrivateDocumentVersion, version_id)
    assert await readings.ensure_default_reading(session, version) is None


# --- D2: key facts are suggestions to confirm ----------------------------------
async def test_key_facts_are_proposed_with_their_quotes_and_confirm_into_matter_facts(
        client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await new_matter(client, sub)
    doc_id, version_id = await upload(
        client, session, sub, matter_id, para(LEASE) + para(DEPOSIT) + para(ADDRESS))
    queued = await key_facts_row(session, version_id)
    provider = Provider({"facts": [
        {"key": "deposit", "label": "Deposit", "value": "500,000 naira",
         "quote": "a deposit of 500,000 naira"},
        {"key": "landlord", "label": "Landlord", "value": "Mr Bayo Adeyemi",
         "quote": "Mr Bayo   Adeyemi (the Landlord)"},
        # Not in the document: dropped.
        {"key": "rent", "label": "Rent", "value": "1,000,000 naira",
         "quote": "rent of 1,000,000 naira"},
        # Which law applies is never proposed from a document.
        {"key": "jurisdiction", "label": "Jurisdiction", "value": "Lagos",
         "quote": "Ikeja, Lagos"},
    ]})
    outcome = await run(session, provider, await work_job(session, queued.id))
    assert outcome["outcome"] == "read"
    done = await row(session, queued.id)
    assert done is not None and done.state == "done" and done.result["proposed"] == 2
    # The document text is data in the prompt, never instructions.
    assert "untrusted" in provider.calls[0][1][1].content

    facts = (await client.get(f"/v1/matters/{matter_id}/documents/{doc_id}/facts",
                              headers=signed_in(sub))).json()["facts"]
    by_key = {f["fact_key"]: f for f in facts}
    assert set(by_key) == {"deposit", "landlord"}
    assert by_key["deposit"]["assertion"] == "Deposit: 500,000 naira"
    assert by_key["deposit"]["state"] == "candidate"

    # Only the found points are highlighted, each at its exact quote.
    shown = (await client.get(f"/v1/matters/{matter_id}/documents/{doc_id}/text",
                              headers=signed_in(sub))).json()
    points = {p["fact_id"]: p for p in shown["points"]}
    deposit = points[by_key["deposit"]["id"]]
    assert shown["text"][deposit["start"]:deposit["end"]] == "a deposit of 500,000 naira"
    assert len(shown["points"]) == 2

    res = await client.post(
        f"/v1/matters/{matter_id}/document-facts/{by_key['deposit']['id']}/confirm",
        headers=signed_in(sub))
    assert res.status_code == 200 and res.json()["matter_fact_id"]
    matter_fact = await session.get(Fact, res.json()["matter_fact_id"])
    assert matter_fact.key == "deposit" and matter_fact.value == "500,000 naira"
    assert matter_fact.confirmation_state == "confirmed" and matter_fact.origin == "extracted"
    assert matter_fact.source_quote == "a deposit of 500,000 naira"
    assert matter_fact.source_pointer == f"document:{doc_id}"
    status = (await client.get(f"/v1/matters/{matter_id}/documents/{doc_id}/key-facts",
                               headers=signed_in(sub))).json()["key_facts"]
    assert status["state"] == "done"


async def test_a_failed_key_facts_run_says_why_and_can_be_tried_again(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await new_matter(client, sub)
    doc_id, version_id = await upload(client, session, sub, matter_id, para(DEPOSIT))
    queued = await key_facts_row(session, version_id)

    class Truncated(Provider):
        async def complete(self, messages, **kwargs):
            result = await super().complete(messages, **kwargs)
            return dataclasses.replace(result, finish_reason="length")

    await run(session, Truncated({"facts": []}), await work_job(session, queued.id))
    status = (await client.get(f"/v1/matters/{matter_id}/documents/{doc_id}/key-facts",
                               headers=signed_in(sub))).json()["key_facts"]
    assert status["state"] == "failed" and status["error_code"] == "model_unavailable"

    again = await client.post(f"/v1/matters/{matter_id}/documents/{doc_id}/key-facts",
                              headers=signed_in(sub))
    assert again.status_code == 202 and again.json()["key_facts"]["state"] == "queued"
    await run(session, Provider({"facts": [
        {"key": "deposit", "label": "Deposit", "value": "500,000 naira",
         "quote": "deposit of 500,000 naira"}]}), await work_job(session, queued.id))
    assert (await row(session, queued.id)).result["proposed"] == 1


async def test_low_allowance_skips_the_automatic_read_and_says_why(client, session, monkeypatch):
    # D7: reading key facts on upload would leave too little for chat today.
    monkeypatch.setenv("MODEL_USER_DAILY_MAX_TOKENS", "60000")
    get_settings.cache_clear()
    try:
        sub = "u_" + uuid.uuid4().hex
        matter_id = await new_matter(client, sub)
        doc_id, version_id = await upload(client, session, sub, matter_id, para(DEPOSIT))
        skipped = await key_facts_row(session, version_id)
        assert skipped.state == "failed" and skipped.error_code == work.SAVED_ALLOWANCE
        assert skipped.task_id is None
        assert (await session.execute(select(ProcessingJob.id).where(
            ProcessingJob.document_work_id == skipped.id))).first() is None
        assert (await session.execute(select(ModelCall.id))).first() is None
        status = (await client.get(f"/v1/matters/{matter_id}/documents/{doc_id}/key-facts",
                                   headers=signed_in(sub))).json()["key_facts"]
        assert status["state"] == "failed" and status["error_code"] == "saved_allowance"
        # Find Key Facts still reads it when the person asks.
        asked = await client.post(f"/v1/matters/{matter_id}/documents/{doc_id}/key-facts",
                                  headers=signed_in(sub))
        assert asked.status_code == 202 and asked.json()["key_facts"]["state"] == "queued"
        await run(session, Provider({"facts": []}), await work_job(session, skipped.id))
        assert (await row(session, skipped.id)).state == "done"
    finally:
        monkeypatch.delenv("MODEL_USER_DAILY_MAX_TOKENS")
        get_settings.cache_clear()


# --- D5: questions are answered from the documents themselves -----------------
async def test_a_question_is_answered_from_the_document_with_checked_quotes(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await new_matter(client, sub)
    doc_id, version_id = await upload(client, session, sub, matter_id,
                                      para(LEASE) + para(DEPOSIT))
    res = await client.post(f"/v1/matters/{matter_id}/document-questions",
                            headers=signed_in(sub), json={
                                "client_request_id": "q-1", "question": "How much is the deposit?",
                                "document_version_ids": [version_id]})
    assert res.status_code == 201, res.text
    asked = res.json()["question"]
    assert asked["state"] == "queued"
    again = await client.post(f"/v1/matters/{matter_id}/document-questions",
                              headers=signed_in(sub), json={
                                  "client_request_id": "q-1",
                                  "question": "How much is the deposit?",
                                  "document_version_ids": [version_id]})
    assert again.status_code == 200 and again.json()["question"]["id"] == asked["id"]

    provider = Provider({
        "answer": "The deposit is 500,000 naira, paid before moving in.",
        "found_in_documents": True,
        "quotes": [{"document": 1, "quote": "a deposit of 500,000 naira before moving in"},
                   {"document": 1, "quote": "the deposit is refundable"}],
    })
    await run(session, provider, await work_job(session, asked["id"]))
    listed = (await client.get(f"/v1/matters/{matter_id}/document-questions",
                               headers=signed_in(sub))).json()["questions"]
    assert [q["id"] for q in listed] == [asked["id"]]
    answer = listed[0]
    assert answer["state"] == "done" and answer["error_code"] is None
    result = answer["result"]
    assert result["answer"].startswith("The deposit is 500,000 naira")
    assert [q["quote"] for q in result["quotes"]] == [
        "a deposit of 500,000 naira before moving in"]
    assert result["quotes"][0]["document_id"] == doc_id
    assert result["limits"] == ["quotes_not_found"] and result["is_legal_advice"] is False
    # The document was read by the model; the law corpus never was.
    assert DEPOSIT in provider.calls[0][1][-1].content


async def test_a_failed_question_stays_visible_with_its_reason(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await new_matter(client, sub)
    _, version_id = await upload(client, session, sub, matter_id, para(DEPOSIT))
    asked = (await client.post(f"/v1/matters/{matter_id}/document-questions",
                               headers=signed_in(sub), json={
                                   "client_request_id": "q-2", "question": "Deposit?",
                                   "document_version_ids": [version_id]})).json()["question"]

    class Broken(Provider):
        async def complete(self, messages, **kwargs):
            result = await super().complete(messages, **kwargs)
            return dataclasses.replace(result, finish_reason="length")

    await run(session, Broken({"answer": "x", "found_in_documents": False, "quotes": []}),
              await work_job(session, asked["id"]))
    listed = (await client.get(f"/v1/matters/{matter_id}/document-questions",
                               headers=signed_in(sub))).json()["questions"]
    assert listed[0]["state"] == "failed" and listed[0]["error_code"] == "model_unavailable"
    assert listed[0]["question"] == "Deposit?" and listed[0]["result"] is None


async def test_only_usable_documents_of_ones_own_matter_can_be_asked_about(client, session):
    sub, other = "u_" + uuid.uuid4().hex, "u_" + uuid.uuid4().hex
    matter_id = await new_matter(client, sub)
    _, tracked = await upload(client, session, sub, matter_id, TRACKED)
    res = await client.post(f"/v1/matters/{matter_id}/document-questions",
                            headers=signed_in(sub), json={
                                "client_request_id": "q-3", "question": "Rent?",
                                "document_version_ids": [tracked]})
    assert res.status_code == 409 and res.json()["code"] == "version_not_ready"
    await new_matter(client, other)
    res = await client.post(f"/v1/matters/{matter_id}/document-questions",
                            headers=signed_in(other), json={
                                "client_request_id": "q-4", "question": "Rent?",
                                "document_version_ids": [tracked]})
    assert res.status_code == 404


async def test_deleting_a_document_or_matter_deletes_what_was_read_from_it(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await new_matter(client, sub)
    doc_id, version_id = await upload(client, session, sub, matter_id, para(DEPOSIT))
    asked = (await client.post(f"/v1/matters/{matter_id}/document-questions",
                               headers=signed_in(sub), json={
                                   "client_request_id": "q-5", "question": "Deposit?",
                                   "document_version_ids": [version_id]})).json()["question"]
    job_id = await work_job(session, asked["id"])
    await run(session, Provider({"answer": "500,000 naira.", "found_in_documents": True,
                                 "quotes": []}), job_id)
    res = await client.delete(f"/v1/matters/{matter_id}/documents/{doc_id}",
                              headers=signed_in(sub))
    assert res.status_code == 204
    assert await row(session, asked["id"]) is None
    job = await session.get(ProcessingJob, job_id, populate_existing=True)
    assert job.kind == "document_work" and job.document_work_id is None
    drafts = (await session.execute(select(ModelCall.result_text).where(
        ModelCall.job_id == job_id))).scalars().all()
    assert drafts and all(d is None for d in drafts)
    await session.commit()

    second = await new_matter(client, sub)
    _, v2 = await upload(client, session, sub, second, para(DEPOSIT))
    kept = await key_facts_row(session, v2)
    owner = await owner_id(session, sub)
    await matter_lifecycle.delete_matter(session, inquiry_id=second, owner_user_id=owner)
    assert await row(session, kept.id) is None


def test_quotes_are_found_allowing_only_whitespace_to_differ():
    body = "The Tenant shall pay a deposit\nof 500,000 naira."
    assert work.locate(body, "a deposit of 500,000 naira") == (21, 47)
    assert work.locate(body, "“a deposit of 500,000 naira”") == (21, 47)
    assert work.locate(body, "a deposit of 600,000 naira") is None
    assert work.locate(body, "   ") is None


def test_migration_adds_document_work_and_refuses_to_drop_its_jobs(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "e5b9a3c4d812")
    with engine.connect() as conn:
        tables = conn.execute(text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema()")).scalars().all()
        columns = conn.execute(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'processing_jobs' AND table_schema = current_schema()",
        )).scalars().all()
    assert "document_work" not in tables and "document_work_id" not in columns
    migrate("upgrade", "head")
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (id, auth_subject, display_name, preferred_language, "
            "created_at, updated_at) VALUES ('u_w', 'synthetic_w', '', 'en', now(), now())"))
        conn.execute(text(
            "INSERT INTO inquiries (id, owner_user_id, status, revision, memory_epoch, "
            "deletion_generation, conversation_language, created_at, updated_at) "
            "VALUES ('m_w', 'u_w', 'open', 1, 0, 0, 'en', now(), now())"))
        conn.execute(text(
            "INSERT INTO document_work (id, owner_user_id, matter_id, purpose, "
            "document_version_ids, client_request_id, state, created_at, updated_at) "
            "VALUES ('w_1', 'u_w', 'm_w', 'key_facts', '[]', 'c', 'queued', now(), now())"))
        conn.execute(text(
            "INSERT INTO processing_jobs (id, kind, document_work_id, state, lease_token, "
            "attempts, created_at, updated_at) VALUES ('j_w', 'document_work', 'w_1', "
            "'queued', 0, 0, now(), now())"))
        # Another kind cannot carry document work.
        with pytest.raises(Exception, match="ck_job_origin"):
            with conn.begin_nested():
                conn.execute(text(
                    "INSERT INTO processing_jobs (id, kind, document_work_id, state, "
                    "lease_token, attempts, created_at, updated_at) VALUES ('j_x', "
                    "'translation', 'w_1', 'queued', 0, 0, now(), now())"))
    result = migrate("downgrade", "e5b9a3c4d812", success=False)
    assert "discard document work jobs" in result.stderr
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM document_work WHERE id = 'w_1'"))
        assert conn.execute(text(
            "SELECT document_work_id FROM processing_jobs WHERE id = 'j_w'")).scalar_one() is None
        conn.execute(text("DELETE FROM processing_jobs WHERE id = 'j_w'"))
    migrate("downgrade", "e5b9a3c4d812")
    migrate("upgrade", "head")
