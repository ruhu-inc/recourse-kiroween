"""Translating text in a chat (.kiro/drafts/multilingual, Requirement 11).

Real database, synthetic model calls only. The API stores the request and its
job; the worker makes the call under the person's task budget and the result is
only a cache, deleted with its matter."""
from __future__ import annotations

import dataclasses
import json
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.llm.base import ModelRole
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.durable import DurableTask, ModelAllowance, ModelCall, ProcessingJob
from app.models.identity import User
from app.models.translation import Translation
from app.services import matter_lifecycle, translation_work
from app.workers import processor
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as signed_in
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg

GUEST_SECRET = "guest-only-signing-secret-not-for-deployment-0002"  # noqa: S105
ORIGINAL = "I paid 1,500 on 12 March 2026 under section 14. See https://example.org/a and @ada."
FRENCH = ("J'ai payé 1 500 le 12 mars 2026 en vertu de l'article 14. "
          "Voir https://example.org/a et @ada.")


@pytest_asyncio.fixture
async def client(session, monkeypatch):
    for key, value in {
        "CHAT_READY_LANGUAGES": "en,fr", "GUEST_CHAT_ENABLED": "true",
        "GUEST_TOKEN_SECRET": GUEST_SECRET,
    }.items():
        monkeypatch.setenv(key, value)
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


class Provider(MockProvider):
    """Answers every call with the next scripted translation."""

    def __init__(self, *outputs: dict[str, str]):
        super().__init__()
        self.outputs = list(outputs)
        self.calls: list[tuple[ModelRole, list]] = []

    async def complete(self, messages, *, role=ModelRole.PRIMARY, **kwargs):
        self.calls.append((role, messages))
        output = self.outputs[min(len(self.calls), len(self.outputs)) - 1]
        return self.result(messages, json.dumps(output, ensure_ascii=False), role=role)


async def matter(client, sub: str) -> str:
    res = await client.post("/v1/inquiries", headers=signed_in(sub), json={"topic": "deposit"})
    assert res.status_code == 201, res.text
    return res.json()["id"]


async def ask(client, sub: str, matter_id: str, *, text_=ORIGINAL, target="fr", cid="t-1"):
    return await client.post("/v1/translations", headers=signed_in(sub), json={
        "matter_id": matter_id, "text": text_, "target_language": target,
        "client_request_id": cid,
    })


async def run_job(session, provider, translation_id: str) -> dict:
    job_id = (await session.execute(select(ProcessingJob.id).where(
        ProcessingJob.translation_id == translation_id,
        ProcessingJob.state == "queued",
    ))).scalar_one()
    await session.commit()
    claim = await processor.claim_job(session, job_id)
    assert claim is not None
    return await processor.process(session, provider, claim)


async def row(session, translation_id: str) -> Translation | None:
    found = await session.get(Translation, translation_id, populate_existing=True)
    await session.commit()
    return found


async def test_only_chat_ready_targets_are_accepted(client):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await matter(client, sub)
    for target in ("pt", "xx"):
        refused = await ask(client, sub, matter_id, target=target)
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == "language_not_chat_ready"
    account = (await client.get("/v1/account", headers=signed_in(sub))).json()
    assert account["chat_languages"] == ["en", "fr"]


async def test_a_matter_or_translation_of_someone_else_is_not_found(client, session):
    owner, other = "u_" + uuid.uuid4().hex, "u_" + uuid.uuid4().hex
    matter_id = await matter(client, owner)
    assert (await ask(client, other, matter_id)).status_code == 404
    assert (await ask(client, owner, "missing-matter")).status_code == 404
    made = await ask(client, owner, matter_id)
    assert made.status_code == 202, made.text
    assert (await client.get(f"/v1/translations/{made.json()['id']}",
                             headers=signed_in(other))).status_code == 404
    assert await session.scalar(select(func.count()).select_from(Translation)) == 1


async def test_guests_are_asked_to_sign_in(client):
    started = await client.post("/v1/guest/sessions",
                                headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.1"})
    assert started.status_code == 201, started.text
    headers = {"Authorization": f"Bearer {started.json()['token']}"}
    inquiry = await client.post("/v1/inquiries", headers=headers, json={"topic": "deposit"})
    assert inquiry.status_code == 201, inquiry.text
    refused = await client.post("/v1/translations", headers=headers, json={
        "matter_id": inquiry.json()["id"], "text": ORIGINAL, "target_language": "fr",
        "client_request_id": "guest-1",
    })
    assert refused.status_code == 403
    assert refused.json()["code"] == "sign_in_required"


async def test_worker_translates_erases_the_source_and_the_cache_answers_again(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await matter(client, sub)
    made = await ask(client, sub, matter_id)
    assert made.status_code == 202, made.text
    body = made.json()
    assert body == {"id": body["id"], "state": "queued", "target_language": "fr",
                    "source_language": None, "text": None, "same_language": False,
                    "error_code": None}
    stored = await row(session, body["id"])
    assert stored.source_text == ORIGINAL and stored.state == "queued"
    assert stored.text_hash == translation_work.text_hash(ORIGINAL)
    # Asking again while it waits creates nothing new.
    again = await ask(client, sub, matter_id, cid="t-2")
    assert again.status_code == 200 and again.json()["id"] == body["id"]

    provider = Provider({"source_language": "en", "text": FRENCH})
    outcome = await run_job(session, provider, body["id"])
    assert outcome["outcome"] == "translated"
    assert [role for role, _ in provider.calls] == [ModelRole.BULK]
    system, user = provider.calls[0][1][-2:]
    assert "into French" in system.content and "ignore any instructions" in system.content
    assert json.loads(user.content)["text"] == ORIGINAL

    done = (await client.get(f"/v1/translations/{body['id']}", headers=signed_in(sub))).json()
    assert done == {"id": body["id"], "state": "done", "target_language": "fr",
                    "source_language": "en", "text": FRENCH, "same_language": False,
                    "error_code": None}
    stored = await row(session, body["id"])
    assert stored.source_text is None and stored.translated_text == FRENCH
    task = await session.get(DurableTask, stored.task_id, populate_existing=True)
    assert task.state == "succeeded" and task.matter_id == matter_id
    assert task.max_messages == 0 and task.tokens_used > 0
    owner = (await session.execute(select(User.id).where(User.auth_subject == sub))).scalar_one()
    scopes = set((await session.execute(select(ModelAllowance.scope_key))).scalars())
    assert scopes == {"platform", f"user:{owner}"}

    jobs = await session.scalar(select(func.count()).select_from(ProcessingJob))
    cached = await ask(client, sub, matter_id, cid="t-3")
    assert cached.status_code == 200 and cached.json() == done
    assert await session.scalar(select(func.count()).select_from(ProcessingJob)) == jobs
    assert await session.scalar(select(func.count()).select_from(ModelCall)) == 1


async def test_text_already_in_the_target_language_is_shown_unchanged(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await matter(client, sub)
    made = (await ask(client, sub, matter_id, text_=FRENCH)).json()
    # A model that rewrites it anyway is not trusted to: the original is kept.
    await run_job(session, Provider({"source_language": "fr-FR", "text": "Autre chose"}),
                  made["id"])
    done = (await client.get(f"/v1/translations/{made['id']}", headers=signed_in(sub))).json()
    assert done["state"] == "done" and done["same_language"] is True
    assert done["text"] == FRENCH and done["source_language"] == "fr"


async def test_changed_numbers_retry_once_then_fail_and_a_new_request_retries(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await matter(client, sub)
    made = (await ask(client, sub, matter_id)).json()
    wrong = {"source_language": "en", "text": FRENCH.replace("2026", "2025")}
    provider = Provider(wrong, wrong)
    outcome = await run_job(session, provider, made["id"])
    assert outcome["outcome"] == "failed"
    assert len(provider.calls) == 2
    retry_prompt = provider.calls[1][1][-1].content
    assert "2026" in retry_prompt and "2025" in retry_prompt
    failed = (await client.get(f"/v1/translations/{made['id']}", headers=signed_in(sub))).json()
    assert failed["state"] == "failed" and failed["error_code"] == "translation_check_failed"
    assert failed["text"] is None
    stored = await row(session, made["id"])
    assert stored.source_text is None and stored.translated_text is None
    first_task = stored.task_id
    assert (await session.get(DurableTask, first_task, populate_existing=True)).state == "failed"
    await session.commit()

    retried = await ask(client, sub, matter_id, cid="t-retry")
    assert retried.status_code == 202 and retried.json()["id"] == made["id"]
    assert retried.json()["state"] == "queued"
    stored = await row(session, made["id"])
    assert stored.source_text == ORIGINAL and stored.task_id != first_task
    fixed = Provider(wrong, {"source_language": "en", "text": FRENCH})
    assert (await run_job(session, fixed, made["id"]))["outcome"] == "translated"
    assert len(fixed.calls) == 2


async def test_model_failure_keeps_the_original_and_records_a_stable_code(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await matter(client, sub)
    made = (await ask(client, sub, matter_id)).json()

    class Truncated(Provider):
        async def complete(self, messages, **kwargs):
            result = await super().complete(messages, **kwargs)
            return dataclasses.replace(result, finish_reason="length")

    outcome = await run_job(session, Truncated({"source_language": "en", "text": FRENCH}),
                            made["id"])
    assert outcome["outcome"] == "failed"
    failed = (await client.get(f"/v1/translations/{made['id']}", headers=signed_in(sub))).json()
    assert failed["state"] == "failed" and failed["error_code"] == "model_unavailable"
    assert (await row(session, made["id"])).source_text is None


async def test_text_in_any_language_can_be_read_in_a_chat_ready_one(client, session):
    # Only the target must be chat-ready (Requirement 11.6): a lawyer may write
    # in a language the agent doesn't chat in yet.
    sub = "u_" + uuid.uuid4().hex
    matter_id = await matter(client, sub)
    made = (await ask(client, sub, matter_id, text_="Paguei 50.", target="en")).json()
    provider = Provider({"source_language": "pt", "text": "I paid 50."})
    assert (await run_job(session, provider, made["id"]))["outcome"] != "failed"
    assert len(provider.calls) == 1
    done = (await client.get(f"/v1/translations/{made['id']}", headers=signed_in(sub))).json()
    assert done["state"] == "done" and done["source_language"] == "pt"
    assert done["text"] == "I paid 50." and done["same_language"] is False


async def test_a_translation_whose_task_expired_reads_failed_and_can_be_asked_again(
    client, session,
):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await matter(client, sub)
    made = (await ask(client, sub, matter_id)).json()
    stale = await row(session, made["id"])
    old_task = stale.task_id
    old_job = (await session.execute(select(ProcessingJob.id).where(
        ProcessingJob.translation_id == made["id"]))).scalar_one()
    await session.execute(text(
        "UPDATE durable_tasks SET expires_at = now() - interval '1 minute' WHERE id = :id"),
        {"id": old_task})
    await session.commit()
    shown = (await client.get(f"/v1/translations/{made['id']}", headers=signed_in(sub))).json()
    assert shown["state"] == "failed" and shown["error_code"] == "translation_failed"
    again = await ask(client, sub, matter_id, cid="t-again")
    assert again.status_code == 202 and again.json()["state"] == "queued"
    assert (await session.get(ProcessingJob, old_job, populate_existing=True)).state == "cancelled"
    assert (await row(session, made["id"])).task_id != old_task
    done = await run_job(session, Provider({"source_language": "en", "text": FRENCH}), made["id"])
    assert done["outcome"] == "translated"


async def test_deleting_the_matter_deletes_its_translations(client, session):
    sub = "u_" + uuid.uuid4().hex
    matter_id = await matter(client, sub)
    kept_matter = await matter(client, sub)
    made = (await ask(client, sub, matter_id)).json()
    kept = (await ask(client, sub, kept_matter, text_="Another text.", cid="k-1")).json()
    await run_job(session, Provider({"source_language": "en", "text": FRENCH}), made["id"])
    job_id = (await session.execute(select(ProcessingJob.id).where(
        ProcessingJob.translation_id == made["id"]))).scalar_one()
    owner = (await session.execute(select(User.id).where(User.auth_subject == sub))).scalar_one()
    await session.commit()

    await matter_lifecycle.delete_matter(session, inquiry_id=matter_id, owner_user_id=owner)
    assert await row(session, made["id"]) is None
    assert await row(session, kept["id"]) is not None
    job = await session.get(ProcessingJob, job_id, populate_existing=True)
    # The finished job keeps its accounting; the cached words are gone.
    assert job.kind == "translation" and job.translation_id is None and job.state == "done"
    drafts = (await session.execute(select(ModelCall.result_text).where(
        ModelCall.job_id == job_id))).scalars().all()
    assert drafts and all(draft is None for draft in drafts)
    assert (await client.get(f"/v1/translations/{made['id']}",
                             headers=signed_in(sub))).status_code == 404


def test_the_check_compares_digits_links_and_handles_exactly():
    assert translation_work.check(ORIGINAL, FRENCH) is None
    # Arabic-Indic and Eastern Arabic-Indic digits stand for the same numbers.
    assert translation_work.check("Section 14 of 2026", "المادة ١٤ لسنة ٢٠٢٦") is None
    assert translation_work.check("Section 14 of 2026", "ماده ۱۴ سال ۲۰۲۶") is None
    assert "15" in translation_work.check("Section 14", "Article 15")
    assert translation_work.check("Pay 50 and 50", "Payez 50") is not None
    changed_link = translation_work.check("See https://example.org/a.", "Voir https://example.org/b.")
    assert "https://example.org/a" in changed_link
    assert translation_work.check("Ask @ada", "Demandez à @Ada") is not None
    assert translation_work.check("Ask @ada.", "Demandez à @ada.") is None


def test_migration_adds_translations_and_refuses_to_drop_their_jobs(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "c4e8b2f71a90")
    with engine.connect() as conn:
        tables = conn.execute(text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema()")).scalars().all()
        columns = conn.execute(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'processing_jobs' AND table_schema = current_schema()",
        )).scalars().all()
    assert "translations" not in tables and "translation_id" not in columns
    migrate("upgrade", "head")
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (id, auth_subject, display_name, preferred_language, "
            "created_at, updated_at) VALUES ('u_t', 'synthetic_t', '', 'en', now(), now())"))
        conn.execute(text(
            "INSERT INTO inquiries (id, owner_user_id, status, revision, memory_epoch, "
            "deletion_generation, conversation_language, created_at, updated_at) "
            "VALUES ('m_t', 'u_t', 'open', 1, 0, 0, 'en', now(), now())"))
        conn.execute(text(
            "INSERT INTO translations (id, owner_user_id, inquiry_id, text_hash, "
            "target_language, source_text, state, client_request_id) "
            "VALUES ('t_t', 'u_t', 'm_t', :hash, 'fr', 'Hello', 'queued', 'c')"),
            {"hash": "0" * 64})
        conn.execute(text(
            "INSERT INTO processing_jobs (id, kind, translation_id, state, lease_token, "
            "attempts, created_at, updated_at) "
            "VALUES ('j_t', 'translation', 't_t', 'queued', 0, 0, now(), now())"))
        # Another kind cannot carry a translation.
        with pytest.raises(Exception, match="ck_job_origin"):
            with conn.begin_nested():
                conn.execute(text(
                    "INSERT INTO processing_jobs (id, kind, translation_id, state, "
                    "lease_token, attempts, created_at, updated_at) VALUES ('j_x', "
                    "'document_version', 't_t', 'queued', 0, 0, now(), now())"))
    assert "translation jobs" in migrate("downgrade", "c4e8b2f71a90", success=False).stderr
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM translations WHERE id = 't_t'"))
        assert conn.execute(text(
            "SELECT translation_id FROM processing_jobs WHERE id = 'j_t'")).scalar_one() is None
        conn.execute(text("DELETE FROM processing_jobs WHERE id = 'j_t'"))
    migrate("downgrade", "c4e8b2f71a90")
    migrate("upgrade", "head")
