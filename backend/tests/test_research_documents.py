"""Research bound to a confirmed document reading: dual (document + legal) citations
validate against the selected reading, and a fabricated document anchor is removed."""
import uuid

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.documents import pipeline, readings, service
from app.documents.settings import DocumentSettings
from app.models.documents import PrivateDocumentAnchor, ReviewScope
from app.models.research import (
    LegalAssessmentRevision,
    ResearchDocumentCoverage,
    ResearchIssue,
    ResearchPlan,
    ResearchReadWindow,
)
from app.research import adapter, assessing, document_reading, inputs
from app.research import service as research
from app.workers import processor
from tests.conftest import requires_pg
from tests.documents_helpers import DOCX_MIME, FakeScanner, MemoryStorage, docx_bytes, para
from tests.research_helpers import FakeAlvary, ScriptedModel, unit, world

pytestmark = requires_pg
S = DocumentSettings()
CLAUSE = "Either party may terminate this agreement on thirty days written notice."


async def reading_scope(session, user, matter, body=None):
    storage = MemoryStorage()
    doc, version, _ = await service.create_document(
        session, storage, owner_user_id=user.id, matter_id=matter.id,
        data=docx_bytes(body or para(CLAUSE)), declared_mime=DOCX_MIME, settings=S)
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


@pytest.mark.scenario("RDA19")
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


# ------------------------------------------- whole documents (research-quality R5)


def contract_body(clauses=25):
    """About 100 paragraphs. Clause 23, near the end, caps liability."""
    texts = ["SERVICES AGREEMENT", "1. DEFINITIONS",
             "&#8220;Fees&#8221; means the charges set out in Schedule 2."]
    for n in range(2, clauses + 1):
        if n == 23:
            texts += ["23. LIMITATION OF LIABILITY",
                      "23.1 The Supplier&#8217;s total liability shall not exceed the Fees "
                      "paid in the twelve months before the claim.",
                      "23.2 Clause 23.1 does not apply to fraud."]
            continue
        texts.append(f"{n}. GENERAL TERMS {n}")
        texts += [f"{n}.{k} The parties shall cooperate in good faith on item {n}-{k}."
                  for k in range(1, 4)]
    return "".join(para(t) for t in texts)


def whole_settings(monkeypatch, **values):
    monkeypatch.setenv("RESEARCH_WHOLE_DOCUMENT_ENABLED", "true")
    monkeypatch.setenv("RESEARCH_DOCUMENT_PROMPT_CHARS", "2000")
    monkeypatch.setenv("RESEARCH_DOCUMENT_WINDOW_CHARS", "2500")
    for key, value in values.items():
        monkeypatch.setenv(key, str(value))
    get_settings.cache_clear()


def pick_liability(issues, units):
    return {"relevant": [{"issue_id": i["issue_id"], "unit_refs": [
        u["unit"] for u in units if "LIABILITY" in (u["heading"] or "")]} for i in issues]}


def contract_draft(model):
    def draft(evidence):
        cap = next(d for d in model.documents if "shall not exceed" in d["text"])
        head = next(d for d in model.documents if d["text"].startswith("23. LIMITATION"))
        return {"summary": "s", "findings": [
            {"issue_id": "i1", "claim_kind": "document_observation",
             "statement": "Liability is capped at twelve months of Fees.",
             "document_citations": [{"anchor_id": cap["anchor_id"],
                                     "quote": "The Supplier's total liability shall not exceed"}]},
            {"issue_id": "i1", "claim_kind": "document_observation",
             "statement": "The contract contains no break clause.",
             "document_citations": [{"anchor_id": head["anchor_id"],
                                     "quote": "23. LIMITATION OF LIABILITY"}]},
        ]}
    return draft


async def run_contract(session, monkeypatch, model):
    fake = FakeAlvary()
    fake.publish(unit("a1"))
    monkeypatch.setattr(adapter, "get_handle", fake.handle)
    user, matter = await world(session)
    scope_id, _, _ = await reading_scope(session, user, matter, body=contract_body())
    started = await research.start(
        session, matter_id=matter.id, owner_user_id=user.id, client_request_id="w1",
        question="Is the supplier's liability capped?", current_law=True,
        review_scope_id=scope_id)
    claim = await processor.claim_job(session, started.job.id)
    await processor.process(session, model, claim)
    plan = await session.get(ResearchPlan, started.plan.id, populate_existing=True)
    [row] = (await session.execute(select(LegalAssessmentRevision).where(
        LegalAssessmentRevision.plan_id == plan.id))).scalars().all()
    return plan, row, user


async def coverage(session, plan_id):
    return list((await session.execute(select(ResearchDocumentCoverage).where(
        ResearchDocumentCoverage.plan_id == plan_id).order_by(
        ResearchDocumentCoverage.position))).scalars())


async def test_a_clause_near_the_end_is_found_by_reading_the_whole_contract(
        session, monkeypatch):
    whole_settings(monkeypatch, RESEARCH_MAX_DOCUMENT_WINDOWS=50)
    try:
        model = ScriptedModel()
        model.window = pick_liability
        model.draft = contract_draft(model)
        plan, row, user = await run_contract(session, monkeypatch, model)
        assert model.kinds.count("window") >= 2
        assert any("shall not exceed" in d["text"] for d in model.documents)
        assert any(d.get("unit") and d.get("heading") for d in model.documents)
        rows = await coverage(session, plan.id)
        assert len(rows) > 10
        assert {r.state for r in rows} <= {"sent", "read"}
        windows = (await session.execute(select(ResearchReadWindow).where(
            ResearchReadWindow.plan_id == plan.id))).scalars().all()
        assert len(windows) == model.kinds.count("window")
        stored = assessing.load_assessment(row.payload)
        # The whole document was read, so a claim that a clause is absent may stand.
        assert sorted(f.statement for f in stored.findings) == [
            "Liability is capped at twelve months of Fees.",
            "The contract contains no break clause."]
        [cap] = [f for f in stored.findings if "capped" in f.statement]
        assert cap.document_refs[0].quote == "The Supplier\u2019s total liability shall not exceed"
        assert not any("Not every" in line for line in stored.limits)

        # A resumed run reuses the stored windows: no new model calls.
        calls = model.kinds.count("window")
        issues = list((await session.execute(select(ResearchIssue).where(
            ResearchIssue.plan_id == plan.id))).scalars())
        ctx = await inputs.document_context(
            session, owner_user_id=user.id, matter_id=plan.matter_id,
            reading_ids=list(plan.reading_version_ids), whole=True)

        async def commit():
            await session.commit()

        again = await document_reading.prepare(
            session, model, plan=plan, issues=issues, doc_ctx=ctx, settings=get_settings(),
            fence=commit)
        assert again.complete
        assert model.kinds.count("window") == calls

        # A run resumed after a wait has a new run number; it still reads no window
        # twice, because each window's result is stored by its prompt.
        plan.run_number += 1
        await session.commit()
        resumed = await document_reading.prepare(
            session, model, plan=plan, issues=issues, doc_ctx=ctx, settings=get_settings(),
            fence=commit)
        assert resumed.complete
        assert model.kinds.count("window") == calls
    finally:
        get_settings.cache_clear()


async def test_a_claim_that_a_clause_is_missing_needs_the_whole_document(
        session, monkeypatch):
    whole_settings(monkeypatch, RESEARCH_MAX_DOCUMENT_WINDOWS=0)
    try:
        model = ScriptedModel(plan={"issues": [{
            "question": "Is the supplier's total liability capped?",
            "phrasings": ["limitation of liability"], "document_anchor_ids": []}]})
        model.draft = contract_draft(model)
        plan, row, _ = await run_contract(session, monkeypatch, model)
        assert "window" not in model.kinds
        rows = await coverage(session, plan.id)
        assert "not_read_budget" in {r.state for r in rows}
        stored = assessing.load_assessment(row.payload)
        assert [f.statement for f in stored.findings] == [
            "Liability is capped at twelve months of Fees."]
        codes = {v["code"] for v in row.validation["violations"]}
        assert "absence_without_full_read" in codes
        [line] = [x for x in stored.limits if x.startswith("Not every part")]
        assert "GENERAL TERMS" in line
    finally:
        get_settings.cache_clear()


async def test_without_whole_document_reading_a_long_contract_is_only_partly_seen(
        session, monkeypatch):
    monkeypatch.setenv("RESEARCH_WHOLE_DOCUMENT_ENABLED", "false")
    get_settings.cache_clear()
    try:
        model = ScriptedModel()

        def draft(evidence):
            first = model.documents[0]
            return {"summary": "s", "findings": [
                {"issue_id": "i1", "claim_kind": "document_observation",
                 "statement": "The contract contains no break clause.",
                 "document_citations": [{"anchor_id": first["anchor_id"],
                                         "quote": "SERVICES AGREEMENT"}]}]}

        model.draft = draft
        plan, row, _ = await run_contract(session, monkeypatch, model)
        assert len(model.documents) == inputs.MAX_DOCUMENT_ANCHORS
        assert not any("shall not exceed" in d["text"] for d in model.documents)
        stored = assessing.load_assessment(row.payload)
        assert stored.findings == []
        assert "absence_without_full_read" in {v["code"] for v in row.validation["violations"]}
        assert any(x.startswith("Only the start") for x in stored.limits)
        assert await coverage(session, plan.id) == []
    finally:
        get_settings.cache_clear()
