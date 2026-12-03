"""Durable private conversations: real database, synthetic model calls only."""
import asyncio
import dataclasses
import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.base import ModelRole
from app.llm.mock_provider import MockProvider
from app.models.conversation import ConversationRequest, ConversationTurn
from app.models.durable import DurableTask, ModelAllowance, ModelCall, ProcessingJob
from app.services import conversation_work as work
from app.services import inquiry_service as inquiries
from app.services import task_service
from app.workers import processor
from tests.conftest import personal_agent, requires_pg

pytestmark = requires_pg


class Provider(MockProvider):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def complete(self, messages, *, role=ModelRole.PRIMARY, **kwargs):
        self.calls.append((role, messages))
        output = json.dumps({"facts": [
            {"key": "amount", "value": "50", "quote": "paid 50"},
            {"key": "invented", "value": "private", "quote": "not in the actual message"},
        ]}) if role == ModelRole.BULK else "A scoped preparation response."
        return self.result(messages, output, role=role)


async def accepted(session, *, cid="one", message="I paid 50 for a service."):
    personal = await personal_agent(session)
    matter = await inquiries.create_inquiry(session, owner_user_id=personal.owner_user_id)
    request, job = await work.enqueue(session, inquiry_id=matter.id,
                                      owner_user_id=personal.owner_user_id,
                                      client_request_id=cid, message=message)
    return personal, matter, request, job


async def test_acceptance_is_atomic_idempotent_and_does_not_call_a_provider(session):
    personal, matter, request, job = await accepted(session)
    request_id, job_id, matter_id, owner_id = request.id, job.id, matter.id, personal.owner_user_id
    repeated, same_job = await work.enqueue(
        session, inquiry_id=matter.id, owner_user_id=personal.owner_user_id,
        client_request_id="one", message="I paid 50 for a service.",
    )
    assert (repeated.id, same_job.id) == (request_id, job_id)
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    assert await session.scalar(select(func.count()).select_from(ModelCall)) == 0
    for cid, message in (("one", "changed message"), ("two", "another message")):
        with pytest.raises(work.ConversationConflict):
            await work.enqueue(session, inquiry_id=matter_id, owner_user_id=owner_id,
                               client_request_id=cid, message=message)
        await session.rollback()


async def test_worker_commits_reply_candidates_and_usage_under_private_authority(session):
    personal, matter, request, job = await accepted(session)
    task_id, matter_id, owner_id, turn_id = (
        request.task_id, matter.id, personal.owner_user_id, request.user_turn_id,
    )
    provider = Provider()
    claim = await processor.claim_job(session, job.id)
    outcome = await processor.process(session, provider, claim)
    assert outcome["outcome"] == "answered" and len(provider.calls) == 2
    task = await session.get(DurableTask, task_id, populate_existing=True)
    assert task.state == "succeeded" and task.mandate_id is None
    assert task.max_messages == task.max_hop_depth == task.messages_used == 0
    assert task.tokens_used > 0 and task.tokens_reserved == 0
    facts = await inquiries.current_facts(session, inquiry_id=matter_id, owner_user_id=owner_id)
    assert [(f.key, f.source_turn_id, f.source_quote) for f in facts] == [
        ("amount", turn_id, "paid 50"),
    ]
    assert all(f.confirmation_state == "candidate" for f in facts)
    scopes = set((await session.execute(select(ModelAllowance.scope_key))).scalars())
    assert scopes == {"platform", f"user:{owner_id}"}
    assert await session.scalar(select(func.count()).select_from(ModelCall)) == 2


async def test_context_change_before_processing_refuses_generation(session):
    personal, matter, request, job = await accepted(session)
    await inquiries.add_fact(
        session, inquiry_id=matter.id, owner_user_id=personal.owner_user_id,
        fact=inquiries.FactInput(key="amount", value="75", origin="user_assertion"),
    )
    provider = Provider()
    claim = await processor.claim_job(session, job.id)
    outcome = await processor.process(session, provider, claim)
    assert outcome["outcome"] == "failed" and "changed" in outcome["reason"]
    assert provider.calls == []
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1


async def test_stop_during_model_call_withholds_output_but_keeps_usage(session):
    personal, matter, request, job = await accepted(session)
    task_id, owner_id, job_id = request.task_id, personal.owner_user_id, job.id
    entered, release = asyncio.Event(), asyncio.Event()

    class Slow(Provider):
        async def complete(self, messages, **kwargs):
            entered.set()
            await release.wait()
            return await super().complete(messages, **kwargs)

    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    claim = await processor.claim_job(session, job_id)

    async def run():
        async with maker() as worker:
            return await processor.process(worker, Slow(), claim)

    running = asyncio.create_task(run())
    await asyncio.wait_for(entered.wait(), timeout=10)
    async with maker() as owner:
        await task_service.cancel(owner, task_id=task_id, owner_user_id=owner_id)
    release.set()
    with pytest.raises(processor.StaleJobLeaseError):
        await running
    await session.rollback()
    assert (await session.get(ProcessingJob, job_id, populate_existing=True)).state == "cancelled"
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    receipts = list((await session.execute(select(ModelCall))).scalars())
    assert len(receipts) == 1 and receipts[0].state == "settled"


async def test_replacement_reuses_known_model_results_and_commits_one_reply(session, monkeypatch):
    _, _, request, job = await accepted(session)
    job_id, task_id = job.id, request.task_id
    provider = Provider()
    claim = await processor.claim_job(session, job_id)
    original = processor.stage_completion

    async def interrupted(*args, **kwargs):
        raise RuntimeError("synthetic crash before application commit")

    monkeypatch.setattr(processor, "stage_completion", interrupted)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await processor.process(session, provider, claim)
    await session.rollback()
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    expired = await task_service.database_time(session) - timedelta(seconds=1)
    await session.execute(
        text("UPDATE processing_jobs SET lease_expires_at = :expired WHERE id=:id"),
        {"expired": expired, "id": job_id},
    )
    await session.execute(
        text("UPDATE durable_tasks SET lease_expires_at = :expired WHERE id=:id"),
        {"expired": expired, "id": task_id},
    )
    await session.commit()
    monkeypatch.setattr(processor, "stage_completion", original)
    replacement = await processor.claim_job(session, job_id)
    result = await processor.process(session, provider, replacement)
    assert result["outcome"] == "answered" and len(provider.calls) == 2
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 2
    assert await session.scalar(select(func.count()).select_from(ConversationRequest)) == 1


async def test_same_request_submitted_concurrently_has_one_turn_and_job(session):
    personal = await personal_agent(session)
    matter = await inquiries.create_inquiry(session, owner_user_id=personal.owner_user_id)
    owner_id, matter_id = personal.owner_user_id, matter.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def submit():
        async with maker() as connection:
            request, job = await work.enqueue(connection, inquiry_id=matter_id,
                owner_user_id=owner_id, message="A saved question", client_request_id="same-id")
            return request.id, job.id

    first, second = await asyncio.gather(submit(), submit())
    assert first == second
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    assert await session.scalar(select(func.count()).select_from(ProcessingJob)) == 1


async def test_new_fact_during_generation_withholds_both_outputs_and_keeps_usage(session):
    personal, matter, request, job = await accepted(session)
    owner_id, matter_id = personal.owner_user_id, matter.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    class Changing(Provider):
        async def complete(self, messages, *, role=ModelRole.PRIMARY, **kwargs):
            if role == ModelRole.PRIMARY:
                async with maker() as owner:
                    await inquiries.add_fact(owner, inquiry_id=matter_id, owner_user_id=owner_id,
                        fact=inquiries.FactInput(key="amount", value="75", origin="user_assertion"))
            return await super().complete(messages, role=role, **kwargs)

    provider = Changing()
    claim = await processor.claim_job(session, job.id)
    result = await processor.process(session, provider, claim)
    assert result["outcome"] == "failed" and "changed" in result["reason"]
    assert len(provider.calls) == 2
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    facts = await inquiries.current_facts(session, inquiry_id=matter_id, owner_user_id=owner_id)
    assert len(facts) == 1 and facts[0].value == "75"
    assert await session.scalar(select(func.count()).select_from(ModelCall)) == 2


async def test_ambiguous_provider_failure_cannot_be_retried_as_a_new_paid_call(session):
    _, _, _, job = await accepted(session)
    job_id = job.id

    class Broken(Provider):
        async def complete(self, messages, **kwargs):
            self.calls.append(messages)
            raise RuntimeError("synthetic provider outcome unknown")

    provider = Broken()
    claim = await processor.claim_job(session, job_id)
    with pytest.raises(RuntimeError, match="synthetic provider"):
        await processor.process(session, provider, claim)
    await session.rollback()
    await processor.release_after_failure(session, claim, error="synthetic transient failure")
    replacement = await processor.claim_job(session, job_id)
    result = await processor.process(session, provider, replacement)
    assert result["outcome"] == "failed" and len(provider.calls) == 1
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    receipt = (await session.execute(select(ModelCall))).scalar_one()
    assert receipt.state == "uncertain" and receipt.reserved_tokens > 0


async def test_paused_private_task_resumes_its_own_job(session):
    personal, _, request, job = await accepted(session)
    task_id, owner_id, job_id = request.task_id, personal.owner_user_id, job.id
    await task_service.pause(session, task_id=task_id, owner_user_id=owner_id)
    assert await processor.claim_job(session, job_id) is None
    await task_service.resume(session, task_id=task_id, owner_user_id=owner_id)
    claim = await processor.claim_job(session, job_id)
    assert claim is not None
    assert (await processor.process(session, Provider(), claim))["outcome"] == "answered"


async def test_graph_does_not_export_private_context_to_ambient_tracing(session, monkeypatch):
    from langsmith import client as tracing_client

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "synthetic-not-a-real-key")
    calls = []
    monkeypatch.setattr(tracing_client.Client, "create_run", lambda *a, **k: calls.append("create"))
    monkeypatch.setattr(tracing_client.Client, "batch_ingest_runs",
                        lambda *a, **k: calls.append("batch"))
    _, _, _, job = await accepted(session)
    claim = await processor.claim_job(session, job.id)
    assert (await processor.process(session, Provider(), claim))["outcome"] == "answered"
    assert calls == []


# --- The person's documents, long replies and repeated facts (manual test D3, C9, A7)


async def _document(session, owner_id, matter_id, *, text_content, state="ready",
                    doc_state="active", sha="1"):
    from app.models.documents import ExtractionVersion, PrivateDocument, PrivateDocumentVersion

    doc = PrivateDocument(owner_user_id=owner_id, matter_id=matter_id, state=doc_state)
    session.add(doc)
    await session.flush()
    version = PrivateDocumentVersion(
        document_id=doc.id, owner_user_id=owner_id, matter_id=matter_id,
        storage_ref="local/x", sha256=sha * 64, size_bytes=10, detected_type="pdf",
        page_count=1, state=state, retention_state="retained")
    session.add(version)
    await session.flush()
    session.add(ExtractionVersion(
        owner_user_id=owner_id, matter_id=matter_id, document_version_id=version.id,
        document_sha256=sha * 64, parser_version="pdf-v1", extraction_hash="2" * 64,
        status="complete", text_content=text_content))
    await session.commit()
    return doc.id


async def test_reply_reads_the_owners_usable_documents_and_names_pending_ones(session):
    personal, matter, request, job = await accepted(session)
    owner_id, matter_id = personal.owner_user_id, matter.id
    await _document(session, owner_id, matter_id,
                    text_content="TENANCY AGREEMENT\nThe deposit is 500,000 naira.")
    await _document(session, owner_id, matter_id, text_content="Deleted text", sha="3",
                    doc_state="tombstoned")
    await _document(session, owner_id, matter_id, text_content="Not yet scanned", sha="4",
                    state="scanning")
    other = await personal_agent(session)
    other_matter = await inquiries.create_inquiry(session, owner_user_id=other.owner_user_id)
    await _document(session, other.owner_user_id, other_matter.id,
                    text_content="Another person's secret", sha="5")
    provider = Provider()
    claim = await processor.claim_job(session, job.id)
    outcome = await processor.process(session, provider, claim)
    assert outcome["outcome"] == "answered"
    prompt = "\n".join(m.content for role, messages in provider.calls
                       if role == ModelRole.PRIMARY for m in messages)
    assert "The deposit is 500,000 naira." in prompt
    assert "Never say you cannot see" in prompt
    assert "Deleted text" not in prompt and "Not yet scanned" not in prompt
    assert "Another person's secret" not in prompt
    assert "1 more document(s) are still being checked" in prompt
    reply = (await session.execute(select(ConversationTurn).where(
        ConversationTurn.role == "agent"))).scalar_one()
    assert json.loads(reply.data)["documents_read"] == 1


def test_long_documents_contribute_their_opening_and_most_relevant_parts():
    filler = "\n".join(f"Clause {i}: general terms about maintenance." for i in range(400))
    text_content = "TENANCY AGREEMENT between A and B\n" + filler + (
        "\nThe deposit shall be returned within fourteen days.\n") + filler
    shown, shortened = work.relevant_passages(text_content, "When is my deposit returned?", 2000)
    assert shortened and len(shown) <= 2400
    assert shown.startswith("TENANCY AGREEMENT")
    assert "The deposit shall be returned within fourteen days." in shown
    assert work.relevant_passages("short", "q", 100) == ("short", False)


async def test_a_reply_cut_short_at_its_output_cap_is_kept_and_marked(session):
    _, matter, request, job = await accepted(session)
    matter_id = matter.id

    class Long(Provider):
        def result(self, messages, text, *, role=ModelRole.PRIMARY):
            result = super().result(messages, text, role=role)
            if role == ModelRole.PRIMARY:
                result = dataclasses.replace(result, finish_reason="length")
            return result

    claim = await processor.claim_job(session, job.id)
    outcome = await processor.process(session, Long(), claim)
    assert outcome["outcome"] == "answered"
    reply = (await session.execute(select(ConversationTurn).where(
        ConversationTurn.inquiry_id == matter_id, ConversationTurn.role == "agent",
    ))).scalar_one()
    # Only what the model wrote is saved; the app adds the note in the
    # person's language from `cut_short` (D9).
    assert reply.text == "A scoped preparation response."
    assert json.loads(reply.data)["cut_short"] is True
    receipts = list((await session.execute(select(ModelCall))).scalars())
    assert sorted(r.finish_reason for r in receipts) == ["length", "stop"]
    assert all(r.max_output_tokens <= 4096 for r in receipts)


async def test_a_cut_short_extraction_still_fails_rather_than_saving_half_facts(session):
    _, _, _, job = await accepted(session)

    class Cut(Provider):
        def result(self, messages, text, *, role=ModelRole.PRIMARY):
            return dataclasses.replace(
                super().result(messages, text, role=role), finish_reason="length")

    claim = await processor.claim_job(session, job.id)
    outcome = await processor.process(session, Cut(), claim)
    assert outcome["outcome"] == "failed"
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1


async def test_repeated_facts_are_merged_where_they_are_noted(session):
    personal = await personal_agent(session)
    owner_id = personal.owner_user_id
    matter = await inquiries.create_inquiry(session, owner_user_id=owner_id)
    matter_id = matter.id

    def fact(key, value):
        return inquiries.FactInput(key=key, value=value, origin=inquiries.EXTRACTED,
                                   source_quote=value, controlled_key=True)

    first = await work.add_candidates(session, matter_id=matter_id, owner_user_id=owner_id,
        candidates=[fact("contract_type", "tenancy agreement"), fact("counterparty", "Landlord")])
    await session.commit()
    again = await work.add_candidates(session, matter_id=matter_id, owner_user_id=owner_id,
        candidates=[fact("contract_type", "Tenancy  Agreement."), fact("counterparty", "Agent")])
    await session.commit()
    assert len(first) == 2 and len(again) == 1, "the same contract type is not noted twice"
    newer = await work.add_candidates(session, matter_id=matter_id, owner_user_id=owner_id,
        candidates=[fact("contract_type", "flat rental")])
    await session.commit()
    assert len(newer) == 1
    facts = await inquiries.current_facts(session, inquiry_id=matter_id, owner_user_id=owner_id)
    assert sorted((f.key, f.value) for f in facts) == [
        ("contract_type", "flat rental"), ("counterparty", "Agent"), ("counterparty", "Landlord"),
    ], "one contract type waits for an answer; parties may be several"


# --- D10: "Try again" runs a failed reply again, without resending ------------
class _Cut(Provider):
    """Every call stops at its output cap: the extraction fails the reply."""

    def result(self, messages, text, *, role=ModelRole.PRIMARY):
        return dataclasses.replace(
            super().result(messages, text, role=role), finish_reason="length")


async def failed_reply(session, provider=None):
    personal, matter, request, job = await accepted(session)
    ids = (personal.owner_user_id, matter.id, request.id, request.task_id, job.id)
    claim = await processor.claim_job(session, job.id)
    outcome = await processor.process(session, provider or _Cut(), claim)
    assert outcome["outcome"] == "failed"
    return ids


async def test_a_failed_reply_runs_again_for_the_same_message(session):
    owner_id, matter_id, request_id, old_task, job_id = await failed_reply(session)
    request, job = await work.rerun(session, inquiry_id=matter_id, owner_user_id=owner_id,
                                    request_id=request_id, expected_task_id=old_task)
    assert (request.id, job.id) == (request_id, job_id)
    assert request.task_id != old_task and job.state == "queued" and job.attempts == 0
    assert (await session.get(DurableTask, old_task, populate_existing=True)).state == "failed"
    provider = Provider()
    claim = await processor.claim_job(session, job_id)
    assert (await processor.process(session, provider, claim))["outcome"] == "answered"
    assert len(provider.calls) == 2
    turns = list((await session.execute(select(ConversationTurn.role).where(
        ConversationTurn.inquiry_id == matter_id).order_by(ConversationTurn.seq))).scalars())
    assert turns == ["user", "agent"]  # The message is not sent twice.
    assert await session.scalar(select(func.count()).select_from(ConversationRequest)) == 1
    # The failed attempt's usage stays with its own task.
    calls = list((await session.execute(select(ModelCall.task_id))).scalars())
    assert old_task in calls and calls.count(request.task_id) == 2


async def test_running_again_is_idempotent_and_refused_once_answered(session):
    owner_id, matter_id, request_id, old_task, _ = await failed_reply(session)
    first, _ = await work.rerun(session, inquiry_id=matter_id, owner_user_id=owner_id,
                                request_id=request_id, expected_task_id=old_task)
    new_task = first.task_id
    again, job = await work.rerun(session, inquiry_id=matter_id, owner_user_id=owner_id,
                                  request_id=request_id, expected_task_id=old_task)
    assert again.task_id == new_task and job.state == "queued"
    assert await session.scalar(select(func.count()).select_from(DurableTask)) == 2
    claim = await processor.claim_job(session, job.id)
    await processor.process(session, Provider(), claim)
    with pytest.raises(work.RerunRefused, match="failed"):
        await work.rerun(session, inquiry_id=matter_id, owner_user_id=owner_id,
                         request_id=request_id, expected_task_id=new_task)
    await session.rollback()


async def test_only_the_latest_messages_failed_reply_runs_again(session):
    owner_id, matter_id, request_id, old_task, _ = await failed_reply(session)
    await work.enqueue(session, inquiry_id=matter_id, owner_user_id=owner_id,
                       client_request_id="two", message="Something else.")
    with pytest.raises(work.ConversationConflict):
        await work.rerun(session, inquiry_id=matter_id, owner_user_id=owner_id,
                         request_id=request_id, expected_task_id=old_task)
    await session.rollback()
    with pytest.raises(inquiries.OwnershipError):
        await work.rerun(session, inquiry_id=matter_id, owner_user_id=(
            await personal_agent(session)).owner_user_id,
            request_id=request_id, expected_task_id=old_task)
    await session.rollback()


async def test_a_newer_message_refuses_running_an_older_reply_again(session):
    owner_id, matter_id, request_id, old_task, _ = await failed_reply(session)
    # A newer message whose reply also failed: only that one can run again.
    second, job = await work.enqueue(session, inquiry_id=matter_id, owner_user_id=owner_id,
                                     client_request_id="two", message="Something else.")
    claim = await processor.claim_job(session, job.id)
    await processor.process(session, _Cut(), claim)
    with pytest.raises(work.RerunRefused, match="newer message"):
        await work.rerun(session, inquiry_id=matter_id, owner_user_id=owner_id,
                         request_id=request_id, expected_task_id=old_task)
    await session.rollback()


async def test_running_again_after_an_unknown_provider_outcome_is_a_new_paid_attempt(session):
    # Automatic retries never repeat a call whose outcome is unknown; the
    # person's own Try again does, under a new task, keeping the old hold.
    class Broken(Provider):
        async def complete(self, messages, **kwargs):
            raise RuntimeError("synthetic provider outcome unknown")

    personal, matter, request, job = await accepted(session)
    owner_id, matter_id, request_id, old_task, job_id = (
        personal.owner_user_id, matter.id, request.id, request.task_id, job.id)
    claim = await processor.claim_job(session, job_id)
    with pytest.raises(RuntimeError):
        await processor.process(session, Broken(), claim)
    await session.rollback()
    await processor.release_after_failure(session, claim, error="synthetic")
    replacement = await processor.claim_job(session, job_id)
    assert (await processor.process(session, Broken(), replacement))["outcome"] == "failed"
    await work.rerun(session, inquiry_id=matter_id, owner_user_id=owner_id,
                     request_id=request_id, expected_task_id=old_task)
    claim = await processor.claim_job(session, job_id)
    assert (await processor.process(session, Provider(), claim))["outcome"] == "answered"
    states = sorted((await session.execute(select(ModelCall.state))).scalars())
    assert states.count("uncertain") == 1 and states.count("settled") == 2


async def test_a_reply_that_failed_after_its_facts_were_read_runs_again_cleanly(session):
    class Filtered(Provider):
        def result(self, messages, text, *, role=ModelRole.PRIMARY):
            result = super().result(messages, text, role=role)
            return (dataclasses.replace(result, finish_reason="content_filter")
                    if role == ModelRole.PRIMARY else result)

    from app.models.conversation import ConversationExtraction

    owner_id, matter_id, request_id, old_task, job_id = await failed_reply(session, Filtered())
    assert await session.scalar(select(func.count()).select_from(ConversationExtraction)) == 1
    await work.rerun(session, inquiry_id=matter_id, owner_user_id=owner_id,
                     request_id=request_id, expected_task_id=old_task)
    claim = await processor.claim_job(session, job_id)
    assert (await processor.process(session, Provider(), claim))["outcome"] == "answered"
    facts = await inquiries.current_facts(session, inquiry_id=matter_id, owner_user_id=owner_id)
    assert [f.key for f in facts] == ["amount"]
