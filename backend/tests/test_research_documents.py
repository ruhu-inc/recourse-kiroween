"""Research bound to a confirmed document reading: dual (document + legal) citations
validate against the selected reading, and a fabricated document anchor is removed."""
import uuid

from sqlalchemy import select

from app.documents import pipeline, readings, service
from app.documents.settings import DocumentSettings
from app.models.documents import PrivateDocumentAnchor, ReviewScope
from app.models.research import LegalAssessmentRevision, ResearchPlan
from app.research import adapter, assessing
from app.research import service as research
from app.workers import processor
from tests.conftest import requires_pg
from tests.documents_helpers import DOCX_MIME, FakeScanner, MemoryStorage, docx_bytes, para
from tests.research_helpers import FakeAlvary, ScriptedModel, unit, world

pytestmark = requires_pg
S = DocumentSettings()
CLAUSE = "Either party may terminate this agreement on thirty days written notice."


async def reading_scope(session, user, matter):
    storage = MemoryStorage()
    doc, version, _ = await service.create_document(
        session, storage, owner_user_id=user.id, matter_id=matter.id,
        data=docx_bytes(para(CLAUSE)), declared_mime=DOCX_MIME, settings=S)
    for _ in range(2):
        await pipeline.process_version(
            session, version.id, settings=S, storage=storage, scanner=FakeScanner(), ocr=None)
    cands = await readings.candidates(
        session, owner_user_id=user.id, matter_id=matter.id, document_id=doc.id)
    reading, _ = await readings.create_reading(
        session, owner_user_id=user.id, matter_id=matter.id, document_id=doc.id,
        client_request_id=uuid.uuid4().hex, view="as_authored",
        expected_extraction_hash=cands["extraction_hash"],
        expected_revision_map_hash=cands["revision_map_hash"], selected_revision_ids=[])
    reading = await readings.confirm_reading(
        session, owner_user_id=user.id, matter_id=matter.id, document_id=doc.id,
        reading_id=reading.id, expected_revision=reading.revision)
    scope = ReviewScope(owner_user_id=user.id, matter_id=matter.id,
                        document_version_ids=[version.id], reading_version_ids=[reading.id],
                        jurisdiction="ng")
    session.add(scope)
    await session.commit()
    anchor = (await session.execute(select(PrivateDocumentAnchor).where(
        PrivateDocumentAnchor.extraction_version_id == reading.extraction_version_id,
    ))).scalars().first()
    return scope.id, anchor.id, reading.id


async def test_dual_citations_validate_and_fabricated_document_anchor_is_removed(
        session, monkeypatch):
    fake = FakeAlvary()
    fake.publish(unit("a1"))
    monkeypatch.setattr(adapter, "get_handle", fake.handle)
    user, matter = await world(session)
    scope_id, anchor_id, reading_id = await reading_scope(session, user, matter)
    model = ScriptedModel()

    def draft(evidence):
        legal = [{"anchor_id": "a1", "quote": "written notice of thirty days"}]
        return {"summary": "s", "findings": [
            {"issue_id": "i1", "claim_kind": "application",
             "statement": "The clause lines up with the cited notice rule.",
             "fact_ids": [f["fact_id"] for f in model.facts],
             "document_citations": [{"anchor_id": anchor_id, "quote": "thirty days written"}],
             "legal_citations": legal},
            {"issue_id": "i1", "claim_kind": "application",
             "statement": "A clause that does not exist.",
             "document_citations": [{"anchor_id": "no-such-anchor", "quote": "ghost"}],
             "legal_citations": legal},
        ]}

    model.draft = draft
    started = await research.start(
        session, matter_id=matter.id, owner_user_id=user.id, client_request_id="d1",
        question="Does this clause work?", current_law=True, review_scope_id=scope_id)
    plan_id = started.plan.id
    claim = await processor.claim_job(session, started.job.id)
    outcome = await processor.process(session, model, claim)
    # `application` is consequential: held for lawyer review under the interim rule.
    assert outcome["release_outcome"] == "lawyer_review"
    [row] = (await session.execute(select(LegalAssessmentRevision).where(
        LegalAssessmentRevision.plan_id == plan_id))).scalars().all()
    stored = assessing.load_assessment(row.payload)
    codes = {v["code"] for v in row.validation["violations"]}
    assert "unresolved_document_reference" in codes
    assert [f.statement for f in stored.findings] == [
        "The clause lines up with the cited notice rule."]
    kept = stored.findings[0]
    assert kept.document_refs[0].anchor_id == anchor_id and kept.legal_refs[0].anchor_id == "a1"
    assert stored.selected_readings[0].reading_version_id == reading_id
    assert row.bindings["readings"][0]["reading_version_id"] == reading_id
    assert row.bindings["documents"] and row.bindings["facts"]
    plan = await session.get(ResearchPlan, plan_id, populate_existing=True)
    assert plan.review_scope_id == scope_id and plan.reading_version_ids == [reading_id]


async def test_unconfirmed_reading_asks_the_user_first(session, monkeypatch):
    fake = FakeAlvary()
    monkeypatch.setattr(adapter, "get_handle", fake.handle)
    user, matter = await world(session)
    scope_id, _, reading_id = await reading_scope(session, user, matter)
    from app.models.documents import DocumentReadingVersion

    reading = await session.get(DocumentReadingVersion, reading_id)
    reading.state = "superseded"
    await session.commit()
    started = await research.start(
        session, matter_id=matter.id, owner_user_id=user.id, client_request_id="d2",
        question="Does this clause work?", current_law=True, review_scope_id=scope_id)
    assert started.plan.state == "ask_user"
    assert started.plan.pending_inputs == ["reading_confirmation"]
    assert fake.requests == []
