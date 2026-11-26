"""Requirement 25 / task 8.6 tests: owner-only revisioned Matter export &
atomic whole-Matter deletion/forgetting.
"""
from __future__ import annotations

import hashlib
import json
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.documents import get_storage
from app.db import session as db_session
from app.documents import service as doc_service
from app.documents.interfaces import ObjectStorage, StorageError
from app.documents.settings import DocumentSettings
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.conversation import ConversationTurn, MatterSummary
from app.models.documents import PrivateDocument, PrivateDocumentVersion
from app.models.durable import DurableTask, OutboxEvent, ProcessingJob
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Fact, Inquiry
from app.models.matter_lifecycle import (
    EXPORT_FORMAT_VERSION,
    MatterDeletionRequest,
)
from app.models.memory import AgentMemoryItem, MemoryEmbedding
from app.models.network import (
    AgentMandate,
    AgentMessage,
    HumanReview,
    MandatePreview,
    NetworkThread,
)
from app.models.professional import AgentConfiguration, LawyerProfile
from app.models.research import LegalAssessmentRevision, ResearchPlan
from app.services import conversation_work, inquiry_service, matter_lifecycle, task_service
from app.workers import processor
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth

pytestmark = requires_pg

_MINIMAL_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


class _MemoryStorage(ObjectStorage):
    """In-memory ObjectStorage test double with optional delete failure."""

    def __init__(self, *, fail_delete: bool = False) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail_delete = fail_delete
        self.deleted_refs: list[str] = []

    async def put(self, ref: str, data: bytes) -> None:
        self.objects[ref] = data

    async def get(self, ref: str) -> bytes:
        if ref not in self.objects:
            raise StorageError("missing")
        return self.objects[ref]

    async def delete(self, ref: str) -> None:
        if self.fail_delete:
            raise StorageError("simulated storage delete failure")
        self.objects.pop(ref, None)
        self.deleted_refs.append(ref)


@pytest_asyncio.fixture
async def api_client(session):
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    storage = _MemoryStorage()

    async def _override_session():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override_session
    app.dependency_overrides[get_storage] = lambda: storage
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.maker = maker  # type: ignore[attr-defined]
        c.storage = storage  # type: ignore[attr-defined]
        c.app = app  # type: ignore[attr-defined]
        yield c
    await engine.dispose()


async def _user(session) -> User:
    u = User(auth_subject="u_" + uuid.uuid4().hex, display_name="User")
    session.add(u)
    await session.commit()
    return u


async def _seed_full_matter(session, owner: User, storage: _MemoryStorage):
    """Create a Matter with facts, turns, summary, preview, mandate, review,
    assessment, research plan, durable task, outbox event and private document."""
    inq = await inquiry_service.create_inquiry(
        session,
        owner_user_id=owner.id,
        jurisdiction="england_and_wales",
        topic="services_contract",
        desired_outcome="Recover unpaid deposit",
    )
    user_turn = await inquiry_service.add_turn(
        session,
        inquiry_id=inq.id,
        owner_user_id=owner.id,
        role="user",
        text="My contractor Acme Ltd kept my 500000 deposit.",
    )
    confirmed_fact = await inquiry_service.add_fact(
        session,
        inquiry_id=inq.id,
        owner_user_id=owner.id,
        fact=inquiry_service.FactInput(
            key="amount",
            value="500000",
            origin=inquiry_service.USER_ASSERTION,
            source_turn_id=user_turn.id,
            source_quote="500000 deposit",
        ),
    )
    candidate_fact = await inquiry_service.add_fact(
        session,
        inquiry_id=inq.id,
        owner_user_id=owner.id,
        fact=inquiry_service.FactInput(
            key="counterparty",
            value="Acme Ltd",
            origin=inquiry_service.EXTRACTED,
            source_turn_id=user_turn.id,
            source_quote="Acme Ltd",
        ),
    )
    # Create a superseded fact to verify export excludes superseded rows.
    old_fact = await inquiry_service.add_fact(
        session,
        inquiry_id=inq.id,
        owner_user_id=owner.id,
        fact=inquiry_service.FactInput(
            key="deadline",
            value="2026-01-01",
            origin=inquiry_service.USER_ASSERTION,
        ),
    )
    corrected_fact = await inquiry_service.correct_fact(
        session,
        fact_id=old_fact.id,
        owner_user_id=owner.id,
        new_value="2026-06-01",
        if_match="1",
    )

    summary = MatterSummary(
        inquiry_id=inq.id,
        text="Contractor Acme Ltd owes 500000 deposit.",
        stale=False,
        revision=1,
    )
    session.add(summary)

    personal = AgentIdentity(
        agent_type="personal",
        owner_user_id=owner.id,
        display_name="Personal Agent",
    )
    firm = AgentIdentity(
        agent_type="firm",
        owner_user_id=owner.id,
        display_name="Firm Agent",
    )
    session.add_all([personal, firm])
    await session.flush()

    preview = MandatePreview(
        grantor_user_id=owner.id,
        grantee_agent_id=personal.id,
        matter_id=inq.id,
        goal="Ask firm about deposit",
        question="Can you help?",
        allowed_recipient_agent_ids=firm.id,
        allowed_message_types="service_query",
        shareable_fact_keys="amount",
        jurisdiction="england_and_wales",
        preview_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        state="open",
    )
    mandate = AgentMandate(
        grantor_user_id=owner.id,
        grantee_agent_id=personal.id,
        matter_id=inq.id,
        goal="Ask firm about deposit",
        question="Can you help?",
        allowed_recipient_agent_ids=firm.id,
        allowed_message_types="service_query",
        shareable_fact_keys="amount",
        max_messages=4,
        state="active",
    )
    thread = NetworkThread(
        initiator_agent_id=personal.id,
        recipient_agent_id=firm.id,
        matter_id=inq.id,
    )
    session.add_all([preview, mandate, thread])
    await session.flush()

    task = await task_service.create(
        session,
        owner_user_id=owner.id,
        agent_id=personal.id,
        matter_id=inq.id,
        goal="Coordinate deposit inquiry",
    )
    msg = AgentMessage(
        thread_id=thread.id,
        task_id=task.id,
        mandate_id=mandate.id,
        sender_agent_id=personal.id,
        recipient_agent_id=firm.id,
        message_type="service_query",
        purpose="service query",
        payload=json.dumps({"facts": {"amount": "500000"}}),
        client_message_id="m_" + uuid.uuid4().hex,
    )
    session.add(msg)
    await session.flush()

    profile = LawyerProfile(
        owner_user_id=owner.id,
        agent_id=firm.id,
        display_name="Firm Profile",
    )
    session.add(profile)
    await session.flush()

    config = AgentConfiguration(
        profile_id=profile.id,
        agent_id=firm.id,
        version=1,
        status="published",
        display_name="Firm Agent",
        content_hash="c" * 64,
    )
    session.add(config)
    await session.flush()

    review = HumanReview(
        thread_id=thread.id,
        task_id=task.id,
        originating_message_id=msg.id,
        originating_payload_hash="d" * 64,
        configuration_id=config.id,
        reviewer_agent_id=firm.id,
        recipient_agent_id=firm.id,
        content_hash="e" * 64,
        draft_content="Draft reply",
        state="pending",
    )
    outbox = OutboxEvent(
        task_id=task.id,
        type="network.send",
        payload="{}",
        idempotency_key="idem_" + uuid.uuid4().hex,
        payload_hash="a" * 64,
        status="pending",
    )
    plan = ResearchPlan(
        owner_user_id=owner.id,
        matter_id=inq.id,
        client_request_id="rp_" + uuid.uuid4().hex,
        request_hash="f" * 64,
        state="running",
        question="Deposit recovery rights",
        jurisdiction="england_and_wales",
    )
    session.add_all([review, outbox, plan])
    await session.flush()

    assessment = LegalAssessmentRevision(
        owner_user_id=owner.id,
        matter_id=inq.id,
        plan_id=plan.id,
        run_number=1,
        revision=1,
        outcome="grounded",
        state="current",
        payload={"schema": "legal-assessment-2"},
        content_hash="b" * 64,
    )
    session.add(assessment)

    doc, doc_version, _ = await doc_service.create_document(
        session,
        storage,
        owner_user_id=owner.id,
        matter_id=inq.id,
        data=_MINIMAL_PDF,
        declared_mime="application/pdf",
        settings=DocumentSettings(),
    )
    await session.commit()
    return {
        "inquiry": inq,
        "confirmed_fact": confirmed_fact,
        "candidate_fact": candidate_fact,
        "old_fact": old_fact,
        "corrected_fact": corrected_fact,
        "summary": summary,
        "preview": preview,
        "mandate": mandate,
        "review": review,
        "task": task,
        "outbox": outbox,
        "plan": plan,
        "assessment": assessment,
        "document": doc,
        "document_version": doc_version,
    }


# --- 1. Ownership & indistinguishable 404s (Req 25.1, 25.2) ----------------


async def test_export_and_deletion_owner_only_and_indistinguishable_404(api_client):
    owner = "owner_" + uuid.uuid4().hex
    stranger = "stranger_" + uuid.uuid4().hex

    # Unauthenticated requests refused with 401.
    assert (await api_client.post("/v1/inquiries/missing/exports")).status_code == 401
    assert (await api_client.delete("/v1/inquiries/missing")).status_code == 401
    assert (await api_client.get("/v1/inquiries/missing/deletion")).status_code == 401

    inq = (
        await api_client.post(
            "/v1/inquiries", headers=_auth(owner), json={"topic": "contract"}
        )
    ).json()
    missing_id = "missing_" + uuid.uuid4().hex

    for method, suffix in (
        ("POST", "/exports"),
        ("GET", "/exports"),
        ("DELETE", ""),
        ("GET", "/deletion"),
    ):
        foreign_resp = await api_client.request(
            method, f"/v1/inquiries/{inq['id']}{suffix}", headers=_auth(stranger)
        )
        missing_resp = await api_client.request(
            method, f"/v1/inquiries/{missing_id}{suffix}", headers=_auth(stranger)
        )
        assert foreign_resp.status_code == 404
        assert missing_resp.status_code == 404
        f_body, m_body = foreign_resp.json(), missing_resp.json()
        assert f_body["code"] == m_body["code"] == "not_found"
        assert f_body["message"] == m_body["message"]
        assert f_body["retryable"] == m_body["retryable"]


# --- 2. Exact-revision immutable export & hash binding (Req 25.3, 25.4) ----


async def test_exact_revision_immutable_export_and_document_metadata(session):
    owner = await _user(session)
    storage = _MemoryStorage()
    seeded = await _seed_full_matter(session, owner, storage)
    inq = seeded["inquiry"]

    # Also upload and tombstone a second document — must NOT appear in export.
    tomb_doc, _, _ = await doc_service.create_document(
        session,
        storage,
        owner_user_id=owner.id,
        matter_id=inq.id,
        data=b"%PDF-1.4\n%second\n%%EOF\n",
        declared_mime="application/pdf",
        settings=DocumentSettings(),
    )
    await doc_service.tombstone_document(
        session,
        owner_user_id=owner.id,
        matter_id=inq.id,
        document_id=tomb_doc.id,
    )
    await session.commit()
    await session.refresh(inq)
    rev_at_export = inq.revision

    pkg = await matter_lifecycle.create_matter_export(
        session, inquiry_id=inq.id, owner_user_id=owner.id
    )
    assert pkg.state == "ready"
    assert pkg.matter_revision == rev_at_export
    assert pkg.format_version == EXPORT_FORMAT_VERSION
    assert pkg.exported_at is not None
    assert pkg.package_hash is not None
    assert pkg.package_payload is not None
    assert (
        hashlib.sha256(pkg.package_payload.encode("utf-8")).hexdigest()
        == pkg.package_hash
    )

    body = json.loads(pkg.package_payload)
    assert body["matter_revision"] == rev_at_export
    assert body["matter"]["id"] == inq.id
    assert body["matter"]["jurisdiction"] == "england_and_wales"

    # Superseded fact ("2026-01-01") is excluded; current facts & provenance included.
    fact_ids = {f["id"] for f in body["facts"]}
    assert seeded["confirmed_fact"].id in fact_ids
    assert seeded["candidate_fact"].id in fact_ids
    assert seeded["corrected_fact"].id in fact_ids
    assert seeded["old_fact"].id not in fact_ids
    by_id = {f["id"]: f for f in body["facts"]}
    assert by_id[seeded["confirmed_fact"].id]["source_quote"] == "500000 deposit"
    assert by_id[seeded["corrected_fact"].id]["supersedes_id"] == seeded["old_fact"].id

    # Only active permitted document metadata is included; no storage_ref or bytes.
    assert [d["id"] for d in body["documents"]] == [seeded["document"].id]
    assert "storage_ref" not in pkg.package_payload

    # Subsequent Matter update NEVER mutates or relabels the ready package.
    await inquiry_service.update_inquiry(
        session, inquiry_id=inq.id, owner_user_id=owner.id, topic="employment"
    )
    reloaded = await matter_lifecycle.get_matter_export(
        session, inquiry_id=inq.id, export_id=pkg.id, owner_user_id=owner.id
    )
    assert reloaded.matter_revision == rev_at_export
    assert reloaded.package_hash == pkg.package_hash
    assert reloaded.state == "ready"


# --- 3. Export staleness on revision change before finalisation (Req 25.5) -


async def test_export_marked_stale_when_matter_changes_before_finalisation(session):
    owner = await _user(session)
    inq = await inquiry_service.create_inquiry(
        session, owner_user_id=owner.id, topic="contract"
    )
    rev_before = inq.revision

    pkg, snapshot = await matter_lifecycle.begin_matter_export(
        session, inquiry_id=inq.id, owner_user_id=owner.id
    )
    assert pkg.state == "preparing"
    assert pkg.matter_revision == rev_before

    # Matter changes before finalisation.
    updated = await inquiry_service.update_inquiry(
        session, inquiry_id=inq.id, owner_user_id=owner.id, topic="tenancy"
    )
    assert updated.revision == rev_before + 1

    finalised = await matter_lifecycle.finalise_matter_export(
        session, export_id=pkg.id, owner_user_id=owner.id, snapshot=snapshot
    )
    assert finalised.state == "stale"
    assert finalised.stale_reason == "matter_revision_changed"
    # Must NEVER relabel the stale package as the newer revision.
    assert finalised.matter_revision == rev_before
    assert finalised.package_hash is None
    assert finalised.package_payload is None


# --- 4. Atomic rollback on injected failure (Req 25.7) ---------------------


@pytest.mark.parametrize(
    "stage",
    ["invalidate_dependents", "cancel_queued_work", "tombstone_documents", "before_commit"],
)
async def test_matter_deletion_rolls_back_atomically_on_failure(session, stage):
    owner = await _user(session)
    storage = _MemoryStorage()
    seeded = await _seed_full_matter(session, owner, storage)
    inq = seeded["inquiry"]
    inq_id = inq.id
    rev_before = inq.revision
    fact_id = seeded["confirmed_fact"].id
    preview_id = seeded["preview"].id
    mandate_id = seeded["mandate"].id
    review_id = seeded["review"].id
    task_id = seeded["task"].id
    doc_id = seeded["document"].id

    def _boom(current_stage: str) -> None:
        if current_stage == stage:
            raise RuntimeError(f"injected failure at {stage}")

    with pytest.raises(matter_lifecycle.MatterDeletionError):
        await matter_lifecycle.delete_matter(
            session,
            inquiry_id=inq_id,
            owner_user_id=owner.id,
            _inject_failure=_boom,
        )

    # Pre-request state is completely preserved.
    refreshed_inq = await session.get(Inquiry, inq_id, populate_existing=True)
    assert refreshed_inq is not None
    assert refreshed_inq.deletion_generation == 0
    assert refreshed_inq.revision == rev_before
    assert refreshed_inq.status == "draft"

    refreshed_fact = await session.get(Fact, fact_id, populate_existing=True)
    assert refreshed_fact is not None
    assert refreshed_fact.retention_state == "normal"
    assert refreshed_fact.confirmation_state == inquiry_service.CONFIRMED

    refreshed_preview = await session.get(
        MandatePreview, preview_id, populate_existing=True
    )
    assert refreshed_preview is not None and refreshed_preview.state == "open"

    refreshed_mandate = await session.get(
        AgentMandate, mandate_id, populate_existing=True
    )
    assert refreshed_mandate is not None and refreshed_mandate.state == "active"

    refreshed_review = await session.get(HumanReview, review_id, populate_existing=True)
    assert refreshed_review is not None and refreshed_review.state == "pending"

    refreshed_task = await session.get(DurableTask, task_id, populate_existing=True)
    assert refreshed_task is not None and refreshed_task.state == "queued"

    refreshed_doc = await session.get(PrivateDocument, doc_id, populate_existing=True)
    assert refreshed_doc is not None and refreshed_doc.state == "active"

    reqs = (
        await session.execute(
            select(MatterDeletionRequest).where(
                MatterDeletionRequest.matter_id == inq_id
            )
        )
    ).scalars().all()
    assert reqs == []


# --- 5. Complete invalidation, cancellation, handoff & truthful status -----


async def test_atomic_deletion_invalidates_cancels_and_tracks_pending_to_completed(
    session,
):
    owner = await _user(session)
    storage = _MemoryStorage(fail_delete=True)
    seeded = await _seed_full_matter(session, owner, storage)
    inq = seeded["inquiry"]

    # Commit atomic deletion — because a document original exists, status starts pending.
    req = await matter_lifecycle.delete_matter(
        session, inquiry_id=inq.id, owner_user_id=owner.id
    )
    assert req.state == "pending"
    assert req.completed_at is None
    assert req.outstanding_retention_classes == ["documents_and_extractions"]
    assert all(w["erased"] is False for w in req.retained_windows)

    # Matter excluded from active lists and reads.
    assert await inquiry_service.list_inquiries(session, owner_user_id=owner.id) == []
    with pytest.raises(inquiry_service.OwnershipError):
        await inquiry_service.current_facts(
            session, inquiry_id=inq.id, owner_user_id=owner.id
        )

    # All facts deleted, turns excluded, summary stale & cleared.
    fact = await session.get(Fact, seeded["confirmed_fact"].id, populate_existing=True)
    assert fact is not None and fact.retention_state == "deleted"
    # Requirement 25.6: the matter's memory items go too. On 2026-11-26 four
    # deleted chats left their facts listed in "What my agent remembers".
    items = (await session.execute(
        select(AgentMemoryItem).where(AgentMemoryItem.inquiry_id == inq.id)
        .execution_options(populate_existing=True)
    )).scalars().all()
    assert items, "the seeded facts are mirrored as memory items"
    assert all(i.state == "deleted" and i.value is None and i.source_quote is None for i in items)
    assert (await session.execute(
        select(MemoryEmbedding).where(MemoryEmbedding.item_id.in_([i.id for i in items]))
    )).scalars().all() == []
    turn = (
        await session.execute(
            select(ConversationTurn).where(ConversationTurn.inquiry_id == inq.id).limit(1)
        )
    ).scalar_one()
    assert turn.excluded_from_context is True
    summary = await session.get(
        MatterSummary, seeded["summary"].id, populate_existing=True
    )
    assert summary is not None and summary.stale is True and summary.text == ""

    # Every Dependent invalidated.
    assert (
        await session.get(MandatePreview, seeded["preview"].id, populate_existing=True)
    ).state == "stale"
    mandate = await session.get(
        AgentMandate, seeded["mandate"].id, populate_existing=True
    )
    assert mandate.state == "revoked" and mandate.needs_reconsent is True
    assert (
        await session.get(HumanReview, seeded["review"].id, populate_existing=True)
    ).state == "invalidated"
    assert (
        await session.get(
            LegalAssessmentRevision, seeded["assessment"].id, populate_existing=True
        )
    ).state == "stale"
    assert (
        await session.get(ResearchPlan, seeded["plan"].id, populate_existing=True)
    ).state == "cancelled"

    # Queued task, outbox and document_version job all cancelled.
    task = await session.get(DurableTask, seeded["task"].id, populate_existing=True)
    assert task.state == "cancelled" and task.cancel_requested is True
    assert (
        await session.get(OutboxEvent, seeded["outbox"].id, populate_existing=True)
    ).status == "cancelled"
    doc_job = (
        await session.execute(
            select(ProcessingJob).where(
                ProcessingJob.document_version_id == seeded["document_version"].id
            )
        )
    ).scalar_one()
    assert doc_job.state == "cancelled"

    # Document tombstoned, original still in storage because delete hasn't succeeded yet.
    doc = await session.get(
        PrivateDocument, seeded["document"].id, populate_existing=True
    )
    assert doc.state == "tombstoned"
    version = await session.get(
        PrivateDocumentVersion, seeded["document_version"].id, populate_existing=True
    )
    assert version.retention_state == "tombstoned"
    assert version.storage_ref is not None

    # Reconciliation while storage fails keeps status truthfully `pending`.
    still_pending = await matter_lifecycle.reconcile_matter_deletion(
        session, storage, inquiry_id=inq.id, owner_user_id=owner.id
    )
    assert still_pending.state == "pending"
    assert still_pending.completed_at is None
    assert still_pending.outstanding_retention_classes == ["documents_and_extractions"]

    # Once storage succeeds, reconciliation purges originals and completes deletion.
    storage.fail_delete = False
    completed = await matter_lifecycle.reconcile_matter_deletion(
        session, storage, inquiry_id=inq.id, owner_user_id=owner.id
    )
    assert completed.state == "completed"
    assert completed.completed_at is not None
    assert completed.outstanding_retention_classes == []
    # Backup and soft-delete windows are STILL truthfully disclosed as not erased early.
    assert len(completed.retained_windows) >= 2
    assert all(w["erased"] is False for w in completed.retained_windows)

    version_after = await session.get(
        PrivateDocumentVersion, seeded["document_version"].id, populate_existing=True
    )
    assert version_after.storage_ref is None
    assert len(storage.deleted_refs) == 1

    # No deleted content leaked into intents or deletion request.
    _, intents = await matter_lifecycle.get_matter_deletion(
        session, inquiry_id=inq.id, owner_user_id=owner.id
    )
    serialized = json.dumps(
        [
            {
                "target": i.target,
                "retention_class": i.retention_class,
                "receipt": i.receipt_reference,
                "error": i.last_error_code,
            }
            for i in intents
        ]
        + completed.retained_windows
    )
    assert "Acme Ltd" not in serialized
    assert "500000" not in serialized


# --- 6. No stale resurrection by late worker or stale checkpoint (Req 25.9) -


async def test_deleted_matter_cannot_be_resurrected_by_late_worker(session):
    owner = await _user(session)
    inq = await inquiry_service.create_inquiry(
        session, owner_user_id=owner.id, topic="contract"
    )
    request, job = await conversation_work.enqueue(
        session,
        inquiry_id=inq.id,
        owner_user_id=owner.id,
        message="My contractor owes me 500000.",
        client_request_id="req_" + uuid.uuid4().hex,
    )
    # Worker claims job BEFORE deletion commits.
    task_id = request.task_id
    claim = await processor.claim_job(session, job.id)

    # Owner deletes the Matter while the worker holds the old claim.
    req = await matter_lifecycle.delete_matter(
        session, inquiry_id=inq.id, owner_user_id=owner.id
    )
    assert req.state == "completed"

    # Late worker attempts to process using the stale claim -> rejected, nothing written!
    with pytest.raises(
        (processor.StaleJobLeaseError, task_service.TaskStateError, inquiry_service.OwnershipError)
    ):
        await processor.process(session, MockProvider(), claim)

    # Direct authority check also fails after deletion.
    task = await session.get(DurableTask, task_id, populate_existing=True)
    with pytest.raises(task_service.TaskPermissionError):
        await conversation_work.require_personal_authority(session, task)

    # No agent reply turn or new fact was written after deletion.
    turns = (
        await session.execute(
            select(ConversationTurn).where(ConversationTurn.inquiry_id == inq.id)
        )
    ).scalars().all()
    assert all(t.role != "agent" for t in turns)
    assert all(t.excluded_from_context is True for t in turns)


# --- 7. Full HTTP lifecycle: export -> delete -> status --------------------


async def test_http_export_and_deletion_endpoints(api_client):
    owner = "http_owner_" + uuid.uuid4().hex
    stranger = "http_stranger_" + uuid.uuid4().hex

    inq = (
        await api_client.post(
            "/v1/inquiries",
            headers=_auth(owner),
            json={"jurisdiction": "lagos", "topic": "contract"},
        )
    ).json()
    await api_client.post(
        f"/v1/inquiries/{inq['id']}/facts",
        headers=_auth(owner),
        json={"key": "amount", "value": "500000", "origin": "user_assertion"},
    )

    # Export succeeds for owner with exact revision & hash.
    exp_resp = await api_client.post(
        f"/v1/inquiries/{inq['id']}/exports", headers=_auth(owner)
    )
    assert exp_resp.status_code == 201, exp_resp.text
    exp = exp_resp.json()
    assert exp["state"] == "ready"
    assert exp["matter_revision"] == 1
    assert exp["package_hash"]
    assert exp["package"]["matter"]["id"] == inq["id"]

    # List & get export are owner-only.
    list_resp = await api_client.get(
        f"/v1/inquiries/{inq['id']}/exports", headers=_auth(owner)
    )
    assert list_resp.status_code == 200
    assert [e["id"] for e in list_resp.json()["exports"]] == [exp["id"]]
    assert (
        await api_client.get(
            f"/v1/inquiries/{inq['id']}/exports/{exp['id']}", headers=_auth(stranger)
        )
    ).status_code == 404

    # Delete Matter with no documents -> 200 completed with truthful retained windows.
    del_resp = await api_client.delete(
        f"/v1/inquiries/{inq['id']}", headers=_auth(owner)
    )
    assert del_resp.status_code == 200, del_resp.text
    status_body = del_resp.json()
    assert status_body["state"] == "completed"
    assert status_body["outstanding_retention_classes"] == []
    assert all(w["erased"] is False for w in status_body["retained_windows"])

    # Matter is gone from list, summary, timeline, export.
    assert (
        await api_client.get("/v1/inquiries", headers=_auth(owner))
    ).json()["matters"] == []
    assert (
        await api_client.get(f"/v1/inquiries/{inq['id']}/summary", headers=_auth(owner))
    ).status_code == 404
    assert (
        await api_client.post(
            f"/v1/inquiries/{inq['id']}/exports", headers=_auth(owner)
        )
    ).status_code == 404

    # Owner can still inspect deletion status; stranger still gets 404.
    get_del = await api_client.get(
        f"/v1/inquiries/{inq['id']}/deletion", headers=_auth(owner)
    )
    assert get_del.status_code == 200
    assert get_del.json()["state"] == "completed"
    assert (
        await api_client.get(
            f"/v1/inquiries/{inq['id']}/deletion", headers=_auth(stranger)
        )
    ).status_code == 404

    # Repeated DELETE by owner is idempotent.
    del_again = await api_client.delete(
        f"/v1/inquiries/{inq['id']}", headers=_auth(owner)
    )
    assert del_again.status_code == 200
    assert del_again.json()["deletion_generation"] == 1
