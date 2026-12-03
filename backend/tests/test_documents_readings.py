"""DocumentReadingVersion and ContractSetVersion (docs/11 s4, task 5.14)."""
import uuid

import pytest
from sqlalchemy import select

from app.documents import contract_sets, hashing, pipeline, readings, service, states
from app.documents.interfaces import OcrPage, OcrResult
from app.documents.settings import DocumentSettings
from app.legal.assessment.models import ReadingRef
from app.models.documents import (
    ContractSetVersion,
    DocumentReadingVersion,
    ExtractionVersion,
    ReviewScope,
)
from app.models.identity import User
from app.models.inquiry import Inquiry
from tests.conftest import requires_pg
from tests.documents_helpers import (
    DOCX_MIME,
    PNG,
    FakeScanner,
    MemoryStorage,
    docx_bytes,
    para,
)

pytestmark = requires_pg
S = DocumentSettings()

TRACKED = (
    '<w:p><w:r><w:t xml:space="preserve">Fee is </w:t></w:r>'
    '<w:ins w:id="1" w:author="A. Author" w:date="2026-01-02T00:00:00Z">'
    '<w:r><w:t>EUR 200</w:t></w:r></w:ins>'
    '<w:del w:id="2" w:author="A. Author" w:date="2026-01-02T00:00:00Z">'
    '<w:r><w:delText>EUR 100</w:delText></w:r></w:del></w:p>'
)
COMMENTS = ('<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            '><w:comment w:id="0" w:author="B"><w:p><w:r><w:t>check</w:t></w:r></w:p>'
            '</w:comment></w:comments>')


async def _user_matter(session, user=None):
    if user is None:
        user = User(auth_subject="u_" + uuid.uuid4().hex, display_name="x")
        session.add(user)
        await session.flush()
    m = Inquiry(owner_user_id=user.id, topic="t")
    session.add(m)
    await session.flush()
    return user, m


async def _doc(session, u, m, data, st=None, mime=DOCX_MIME, ocr=None):
    """Upload and run scan + extraction through the pipeline; returns (doc, version)."""
    st = st or MemoryStorage()
    doc, v, _ = await service.create_document(
        session, st, owner_user_id=u.id, matter_id=m.id, data=data, declared_mime=mime,
        settings=S)
    for _ in range(2):
        await pipeline.process_version(
            session, v.id, settings=S, storage=st, scanner=FakeScanner(), ocr=ocr)
    await session.refresh(v)
    return doc, v


async def _ext(session, v):
    return (await session.execute(select(ExtractionVersion).where(
        ExtractionVersion.document_version_id == v.id))).scalar_one()


async def _cands(session, u, m, doc):
    return await readings.candidates(
        session, owner_user_id=u.id, matter_id=m.id, document_id=doc.id)


async def _select(session, u, m, doc, view, *, cid=None, selected=None, **over):
    c = await _cands(session, u, m, doc)
    args = {
        "owner_user_id": u.id, "matter_id": m.id, "document_id": doc.id,
        "client_request_id": cid or uuid.uuid4().hex, "view": view,
        "expected_extraction_hash": c["extraction_hash"],
        "expected_revision_map_hash": c["revision_map_hash"],
        "selected_revision_ids": selected or [],
    }
    args.update(over)
    return await readings.create_reading(session, **args)


async def _confirmed(session, u, m, doc, view="as_authored", **kw):
    r, _ = await _select(session, u, m, doc, view, **kw)
    return await readings.confirm_reading(
        session, owner_user_id=u.id, matter_id=m.id, document_id=doc.id, reading_id=r.id,
        expected_revision=r.revision)


async def _rejected(coro):
    with pytest.raises(service.DocumentRejected) as exc:
        await coro
    return exc.value.code


# --- readings ----------------------------------------------------------------
async def test_clean_document_candidates_have_no_default(session):
    u, m = await _user_matter(session)
    doc, v = await _doc(session, u, m, docx_bytes(para("Clause 1")))
    c = await _cands(session, u, m, doc)
    avail = {x["view"]: x["available"] for x in c["views"]}
    assert avail == {"as_authored": True, "proposed_changes_applied": False,
                     "proposed_changes_rejected": False, "confirmed_clean_copy": True}
    assert c["default_view"] is None and c["ready_for_selection"]
    assert c["detected_features"] == [] and c["unsupported_features"] == []


async def test_confirm_clean_reading_and_ref_shape(session):
    u, m = await _user_matter(session)
    doc, v = await _doc(session, u, m, docx_bytes(para("Clause 1")))
    r = await _confirmed(session, u, m, doc)
    assert r.state == "confirmed" and r.confirmed_by_user_id == u.id and r.confirmed_at
    ref = ReadingRef.model_validate(readings.reading_json(r)["reading_ref"])
    assert ref.reading_hash == r.reading_hash and ref.document_version.hash == v.sha256
    assert ref.extraction_version.hash == (await _ext(session, v)).extraction_hash
    # idempotent confirm
    again = await readings.confirm_reading(
        session, owner_user_id=u.id, matter_id=m.id, document_id=doc.id, reading_id=r.id,
        expected_revision=1)
    assert again.id == r.id and again.revision == r.revision


async def test_hash_is_canonical_and_binds_the_view(session):
    u, m1 = await _user_matter(session)
    _, m2 = await _user_matter(session, u)
    data = docx_bytes(para("Same words"))
    d1, _ = await _doc(session, u, m1, data)
    d2, _ = await _doc(session, u, m2, data)
    a, _ = await _select(session, u, m1, d1, "as_authored")
    b, _ = await _select(session, u, m2, d2, "as_authored")
    assert a.id != b.id and a.reading_hash == b.reading_hash  # stable across matters
    assert len(a.reading_hash) == 64
    c, _ = await _select(session, u, m1, d1, "confirmed_clean_copy")
    assert c.reading_hash != a.reading_hash  # same bytes, different view
    assert hashing.canonical_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'.encode()
    assert hashing.sha256_hex({"a": 1, "b": 2}) == hashing.sha256_hex({"b": 2, "a": 1})


@pytest.mark.scenario("B13")
async def test_tracked_changes_need_explicit_view_before_ready(session):
    u, m = await _user_matter(session)
    doc, v = await _doc(session, u, m, docx_bytes(TRACKED))
    assert v.state == states.NEEDS_CONFIRMATION
    c = await _cands(session, u, m, doc)
    avail = {x["view"]: (x["available"], x["reason"]) for x in c["views"]}
    assert avail["proposed_changes_applied"] == (True, None)
    assert avail["as_authored"] == (False, "view_not_renderable")
    assert avail["proposed_changes_rejected"] == (False, "view_not_renderable")
    assert avail["confirmed_clean_copy"] == (False, "document_has_revisions")
    assert "tracked_changes" in c["detected_features"] and c["default_view"] is None
    by_kind = {r["kind"]: r for r in c["revisions"]}
    assert by_kind["delete"]["label"] == "proposed_deletion"
    assert by_kind["delete"]["text"] == "EUR 100"
    assert by_kind["delete"]["in_selected_text_when_applied"] is False
    assert by_kind["insert"]["label"] == "proposed_insertion"
    assert by_kind["insert"]["unverified_author"] == "A. Author"
    assert by_kind["insert"]["anchor_id"]
    ids = [r["id"] for r in c["revisions"]]

    # no silent choice: every refusal leaves the version unconfirmed
    assert await _rejected(_select(session, u, m, doc, "proposed_changes_applied")) \
        == "revision_selection_required"
    assert await _rejected(_select(session, u, m, doc, "proposed_changes_applied",
                                   selected=ids[:1])) == "revision_selection_unsupported"
    assert await _rejected(_select(session, u, m, doc, "as_authored")) == "view_not_available"
    assert await _rejected(_select(session, u, m, doc, "proposed_changes_rejected")) \
        == "view_not_available"

    r, _ = await _select(session, u, m, doc, "proposed_changes_applied", selected=ids)
    assert r.alternative_anchor_ids and r.revision_metadata[0]["unverified_author"] == "A. Author"
    await session.refresh(v)
    assert v.state == states.NEEDS_CONFIRMATION  # selecting alone does not release it
    r = await readings.confirm_reading(
        session, owner_user_id=u.id, matter_id=m.id, document_id=doc.id, reading_id=r.id,
        expected_revision=r.revision)
    await session.refresh(v)
    assert r.state == "confirmed" and v.state == states.READY


@pytest.mark.scenario("B14")
async def test_comments_need_a_view_choice_too(session):
    u, m = await _user_matter(session)
    doc, v = await _doc(session, u, m, docx_bytes(
        para("Body"), extra={"word/comments.xml": COMMENTS}))
    assert v.state == states.NEEDS_CONFIRMATION
    c = await _cands(session, u, m, doc)
    assert "comments" in c["detected_features"]
    r = await _confirmed(session, u, m, doc, "as_authored")
    await session.refresh(v)
    assert r.detected_features == ["comments"] and v.state == states.READY


@pytest.mark.scenario("B14")
async def test_unsupported_feature_blocks_confirmation(session):
    class UncertainOcr:
        async def recognize(self, data, mime):
            return OcrResult("ocr-1", "en", [OcrPage("blurry", [0, 0, 1, 1], uncertain=True)])

    u, m = await _user_matter(session)
    doc, v = await _doc(session, u, m, PNG, mime="image/png", ocr=UncertainOcr())
    assert v.state == states.NEEDS_CONFIRMATION
    r, _ = await _select(session, u, m, doc, "as_authored")
    assert r.unsupported_features == ["ocr_uncertain_words"]
    code = await _rejected(readings.confirm_reading(
        session, owner_user_id=u.id, matter_id=m.id, document_id=doc.id, reading_id=r.id,
        expected_revision=r.revision))
    assert code == "reading_unsupported"
    await session.refresh(v)
    assert v.state == states.NEEDS_CONFIRMATION


async def test_unmapped_revisions_keep_it_unconfirmed(session):
    u, m = await _user_matter(session)
    doc, v = await _doc(session, u, m, docx_bytes(TRACKED))
    ext = await _ext(session, v)
    ext.revision_map = None  # an extraction made before revision maps existed
    await session.flush()
    c = await _cands(session, u, m, doc)
    assert "revision_map_unavailable" in c["unsupported_features"]
    assert not any(x["available"] for x in c["views"])
    assert await _rejected(_select(session, u, m, doc, "proposed_changes_applied",
                                   selected=["rev1"])) == "view_not_available"


@pytest.mark.scenario("B14")
async def test_revisions_in_unextracted_parts_are_detected_not_flattened(session):
    foot = ('<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/'
            'main"><w:footnote><w:p><w:ins w:id="9"><w:r><w:t>note</w:t></w:r></w:ins></w:p>'
            '</w:footnote></w:footnotes>')
    u, m = await _user_matter(session)
    doc, v = await _doc(session, u, m, docx_bytes(
        para("Body"), extra={"word/footnotes.xml": foot}))
    assert v.state == states.NEEDS_CONFIRMATION
    c = await _cands(session, u, m, doc)
    assert "revisions_in_unextracted_parts" in c["unsupported_features"]
    assert not any(x["available"] for x in c["views"] if x["view"] != "confirmed_clean_copy")


async def test_stale_hashes_are_refused(session):
    u, m = await _user_matter(session)
    doc, _ = await _doc(session, u, m, docx_bytes(para("x")))
    assert await _rejected(_select(
        session, u, m, doc, "as_authored", expected_extraction_hash="0" * 64)) \
        == "extraction_hash_mismatch"
    assert await _rejected(_select(
        session, u, m, doc, "as_authored", expected_revision_map_hash="0" * 64)) \
        == "revision_map_hash_mismatch"
    assert await _rejected(_select(session, u, m, doc, "bogus")) == "bad_view"


@pytest.mark.scenario("B15")
async def test_idempotency_and_supersession(session):
    u, m = await _user_matter(session)
    doc, _ = await _doc(session, u, m, docx_bytes(para("x")))
    a, created = await _select(session, u, m, doc, "as_authored", cid="req-1")
    again, created2 = await _select(session, u, m, doc, "as_authored", cid="req-1")
    assert created and not created2 and again.id == a.id
    assert await _rejected(_select(session, u, m, doc, "confirmed_clean_copy", cid="req-1")) \
        == "idempotency_conflict"
    same, created3 = await _select(session, u, m, doc, "as_authored", cid="req-2")
    assert not created3 and same.id == a.id  # identical selection: no new version
    b, created4 = await _select(session, u, m, doc, "confirmed_clean_copy", cid="req-3")
    await session.refresh(a)
    assert created4 and a.state == "superseded" and b.supersedes_id == a.id
    code = await _rejected(readings.confirm_reading(
        session, owner_user_id=u.id, matter_id=m.id, document_id=doc.id, reading_id=a.id,
        expected_revision=a.revision))
    assert code == "reading_not_current"
    live = (await session.execute(select(DocumentReadingVersion).where(
        DocumentReadingVersion.state.in_(("unconfirmed", "confirmed"))))).scalars().all()
    assert [r.id for r in live] == [b.id]


async def test_confirm_requires_expected_revision(session):
    u, m = await _user_matter(session)
    doc, _ = await _doc(session, u, m, docx_bytes(para("x")))
    r, _ = await _select(session, u, m, doc, "as_authored")
    assert await _rejected(readings.confirm_reading(
        session, owner_user_id=u.id, matter_id=m.id, document_id=doc.id, reading_id=r.id,
        expected_revision=r.revision + 5)) == "revision_conflict"


@pytest.mark.scenario("B15")
async def test_replace_invalidates_readings_sets_and_scopes(session):
    st = MemoryStorage()
    u, m = await _user_matter(session)
    doc, v = await _doc(session, u, m, docx_bytes(para("old")), st)
    r = await _confirmed(session, u, m, doc)
    v.page_count = 1  # DOCX has no page count; scopes budget pages
    cs, _ = await contract_sets.create_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, client_request_id="s1",
        members=[{"reading_version_id": r.id, "role": "main"}])
    scope = await service.create_review_scope(
        session, owner_user_id=u.id, matter_id=m.id, document_version_ids=[v.id],
        settings=S, reading_version_ids=[r.id])
    assert scope.reading_version_ids == [r.id]
    await service.replace_document(
        session, st, owner_user_id=u.id, matter_id=m.id, document_id=doc.id,
        data=docx_bytes(para("new")), declared_mime=DOCX_MIME, settings=S)
    for row in (r, cs, scope):
        await session.refresh(row)
    assert r.state == "invalidated" and cs.state == "invalidated"
    assert scope.state == "invalidated"
    # A stale confirm cannot bring it back.
    assert await _rejected(readings.confirm_reading(
        session, owner_user_id=u.id, matter_id=m.id, document_id=doc.id, reading_id=r.id,
        expected_revision=r.revision)) == "reading_not_current"
    assert await _rejected(contract_sets.confirm_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, set_id=cs.id,
        expected_revision=cs.revision)) == "set_not_current"


async def test_tombstone_invalidates_readings(session):
    st = MemoryStorage()
    u, m = await _user_matter(session)
    doc, v = await _doc(session, u, m, docx_bytes(para("x")), st)
    r = await _confirmed(session, u, m, doc)
    await service.tombstone_document(
        session, owner_user_id=u.id, matter_id=m.id, document_id=doc.id)
    await session.refresh(r)
    assert r.state == "invalidated"
    with pytest.raises(service.DocumentNotFound):
        await _cands(session, u, m, doc)


@pytest.mark.scenario("RDA23")
async def test_late_job_cannot_resurrect_a_reading(session):
    st = MemoryStorage()
    u, m = await _user_matter(session)
    doc, v = await _doc(session, u, m, docx_bytes(para("old")), st)
    r = await _confirmed(session, u, m, doc)
    await service.replace_document(
        session, st, owner_user_id=u.id, matter_id=m.id, document_id=doc.id,
        data=docx_bytes(para("new")), declared_mime=DOCX_MIME, settings=S)
    # The old version's late pipeline step is stale and changes nothing.
    res = await pipeline.process_version(
        session, v.id, settings=S, storage=st, scanner=FakeScanner(), ocr=None)
    assert res.outcome == "stale"
    await session.refresh(r)
    assert r.state == "invalidated"


async def test_foreign_user_and_matter_are_not_found(session):
    u, m = await _user_matter(session)
    other, om = await _user_matter(session)
    doc, _ = await _doc(session, u, m, docx_bytes(para("x")))
    r = await _confirmed(session, u, m, doc)
    for fn in (
        _cands(session, other, om, doc),
        _cands(session, other, m, doc),
        readings.confirm_reading(session, owner_user_id=other.id, matter_id=m.id,
                                 document_id=doc.id, reading_id=r.id, expected_revision=1),
        readings.load_reading(session, owner_user_id=other.id, matter_id=m.id,
                              reading_id=r.id),
    ):
        with pytest.raises(service.DocumentNotFound):
            await fn
    _, m_same_user = await _user_matter(session, u)
    with pytest.raises(service.DocumentNotFound):  # right user, wrong matter
        await readings.load_reading(
            session, owner_user_id=u.id, matter_id=m_same_user.id, reading_id=r.id)


# --- contract sets -------------------------------------------------------------
async def _anchor(session, v):
    ext = await _ext(session, v)
    from app.models.documents import PrivateDocumentAnchor

    return (await session.execute(select(PrivateDocumentAnchor).where(
        PrivateDocumentAnchor.extraction_version_id == ext.id))).scalars().first()


def _assertion(kind, readings_, anchors, statement="Signed by both parties"):
    return {"kind": kind, "statement": statement,
            "member_reading_ids": [r.id for r in readings_],
            "anchor_ids": [a.id for a in anchors], "confirmed_by_user": True}


async def _agreement(session, u, m, text="Main agreement", st=None, data=None):
    # docx_bytes embeds the build time: pass fixed bytes when two builds must match.
    doc, v = await _doc(session, u, m, data or docx_bytes(para(text)), st)
    return doc, v, await _confirmed(session, u, m, doc)


@pytest.mark.scenario("B16")
async def test_set_hash_is_order_independent_and_newest_upload_does_not_control(session):
    u, m1 = await _user_matter(session)
    _, m2 = await _user_matter(session, u)
    sets = []
    master_bytes = docx_bytes(para("Master agreement"))
    amend_bytes = docx_bytes(para("Amendment one"))
    for m in (m1, m2):
        _, mv, main = await _agreement(session, u, m, data=master_bytes)
        _, av, amend = await _agreement(session, u, m, data=amend_bytes)  # newest upload
        members = [{"reading_version_id": main.id, "role": "main"},
                   {"reading_version_id": amend.id, "role": "amendment"}]
        if m is m2:
            members.reverse()
        cs, _ = await contract_sets.create_contract_set(
            session, owner_user_id=u.id, matter_id=m.id, client_request_id="s-" + m.id,
            members=members)
        sets.append(cs)
    assert sets[0].set_hash == sets[1].set_hash
    cs = sets[0]
    # Nothing says the amendment controls: precedence is an open conflict.
    assert [c["kind"] for c in cs.unresolved_conflicts] == ["precedence"]
    assert cs.unresolved_conflicts[0]["source"] == "detected"
    view = contract_sets.contract_set_json(cs, await contract_sets.members_of(session, cs.id))
    assert view["ready_for_advice"] is False and view["contract_set_ref"]["hash"] == cs.set_hash


@pytest.mark.scenario("B16")
async def test_precedence_assertion_with_anchor_resolves_the_conflict(session):
    u, m = await _user_matter(session)
    _, mv, main = await _agreement(session, u, m, "Master agreement")
    _, av, amend = await _agreement(session, u, m, "Amendment one")
    anchor = await _anchor(session, av)
    cs, _ = await contract_sets.create_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, client_request_id="s1",
        members=[{"reading_version_id": main.id, "role": "main"},
                 {"reading_version_id": amend.id, "role": "amendment"}],
        assertions=[_assertion("precedence", [main, amend], [anchor],
                               "Amendment prevails on conflict")])
    assert cs.unresolved_conflicts == [] and cs.gaps == []
    assert cs.assertions[0]["confirmed_by_user"] is True
    cs = await contract_sets.confirm_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, set_id=cs.id,
        expected_revision=cs.revision)
    view = contract_sets.contract_set_json(cs, await contract_sets.members_of(session, cs.id))
    assert cs.state == "confirmed" and view["ready_for_advice"] is True


@pytest.mark.scenario("RDA13")
async def test_missing_schedule_is_recorded_as_a_gap_never_filled(session):
    u, m = await _user_matter(session)
    _, _, main = await _agreement(session, u, m, "Fees are set out in Schedule A and Annex 2.")
    cs, _ = await contract_sets.create_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, client_request_id="s1",
        members=[{"reading_version_id": main.id, "role": "main"}],
        declared_gaps=[{"kind": "amendment", "label": "Amendment 2025"}])
    gaps = {(g["kind"], g["label"], g["source"]) for g in cs.gaps}
    assert gaps == {("missing_schedule", "Schedule A", "detected"),
                    ("missing_schedule", "Annex 2", "detected"),
                    ("missing_amendment", "Amendment 2025", "declared")}
    assert len(await contract_sets.members_of(session, cs.id)) == 1
    view = contract_sets.contract_set_json(cs, await contract_sets.members_of(session, cs.id))
    assert view["ready_for_advice"] is False


async def test_supplied_schedule_closes_only_its_own_gap(session):
    u, m = await _user_matter(session)
    _, _, main = await _agreement(session, u, m, "See Schedule A and Schedule B.")
    _, _, sched = await _agreement(session, u, m, "Schedule A: fees")
    cs, _ = await contract_sets.create_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, client_request_id="s1",
        members=[{"reading_version_id": main.id, "role": "main"},
                 {"reading_version_id": sched.id, "role": "schedule", "label": "Schedule A"}])
    assert [g["label"] for g in cs.gaps] == ["Schedule B"]
    assert cs.unresolved_conflicts == []  # schedules do not compete for precedence


async def test_set_validation(session):
    u, m = await _user_matter(session)
    _, mv, main = await _agreement(session, u, m, "Master")
    _, av, amend = await _agreement(session, u, m, "Amendment")
    unconfirmed_doc, _ = await _doc(session, u, m, docx_bytes(para("Draft")))
    pending, _ = await _select(session, u, m, unconfirmed_doc, "as_authored")
    anchor_main = await _anchor(session, mv)
    anchor_amend = await _anchor(session, av)

    async def make(**kw):
        args = {"owner_user_id": u.id, "matter_id": m.id,
                "client_request_id": uuid.uuid4().hex}
        args.update(kw)
        return await contract_sets.create_contract_set(session, **args)

    mem = {"reading_version_id": main.id, "role": "main"}
    assert await _rejected(make(members=[{**mem, "role": "amendment"}])) == "one_main_required"
    assert await _rejected(make(members=[mem, {**mem, "role": "schedule"}])) \
        == "duplicate_member"
    assert await _rejected(make(members=[{**mem, "role": "boss"}])) == "bad_role"
    assert await _rejected(make(members=[mem, {"reading_version_id": pending.id,
                                               "role": "side_letter"}])) == "member_not_confirmed"
    two = [mem, {"reading_version_id": amend.id, "role": "amendment"}]
    assert await _rejected(make(members=two, assertions=[
        {**_assertion("amendment", [amend], [anchor_amend]), "confirmed_by_user": False}])) \
        == "assertion_not_confirmed"
    assert await _rejected(make(members=two, assertions=[
        _assertion("amendment", [amend], [])])) == "assertion_anchor_required"
    assert await _rejected(make(members=two, assertions=[
        {**_assertion("amendment", [amend], [anchor_amend]), "kind": "vibes"}])) \
        == "bad_assertion"
    assert await _rejected(make(members=two, assertions=[
        {**_assertion("amendment", [amend], [anchor_amend]), "date": "yesterday"}])) \
        == "bad_assertion"
    with pytest.raises(service.DocumentNotFound):  # anchor from a non-member extraction
        await make(members=two, assertions=[_assertion("amendment", [amend], [anchor_main])])
    with pytest.raises(service.DocumentNotFound):
        await make(members=[{"reading_version_id": "nope", "role": "main"}])


async def test_set_idempotency_supersession_and_cascade(session):
    u, m = await _user_matter(session)
    doc, v, main = await _agreement(session, u, m, "Master")
    _, _, side = await _agreement(session, u, m, "Side letter")
    mem = [{"reading_version_id": main.id, "role": "main"}]
    a, created = await contract_sets.create_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, client_request_id="s1", members=mem)
    again, created2 = await contract_sets.create_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, client_request_id="s1", members=mem)
    assert created and not created2 and again.id == a.id
    assert await _rejected(contract_sets.create_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, client_request_id="s1",
        members=mem + [{"reading_version_id": side.id, "role": "side_letter"}])) \
        == "idempotency_conflict"
    b, created3 = await contract_sets.create_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, client_request_id="s2",
        members=mem + [{"reading_version_id": side.id, "role": "side_letter"}])
    await session.refresh(a)
    assert created3 and a.state == "superseded" and b.supersedes_id == a.id

    # Changing the view of a member reading invalidates the set built on it.
    changed, _ = await _select(session, u, m, doc, "confirmed_clean_copy")
    await session.refresh(b)
    assert changed.id != main.id and b.state == "invalidated"
    assert await _rejected(contract_sets.confirm_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, set_id=b.id,
        expected_revision=b.revision)) == "set_not_current"


async def test_scope_requires_confirmed_readings_and_a_confirmed_set(session):
    u, m = await _user_matter(session)
    _, mv, main = await _agreement(session, u, m, "Fees in Schedule A")
    mv.page_count = 1
    cs, _ = await contract_sets.create_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, client_request_id="s1",
        members=[{"reading_version_id": main.id, "role": "main"}])
    kw = {"owner_user_id": u.id, "matter_id": m.id, "settings": S}
    code = await _rejected(service.create_review_scope(
        session, document_version_ids=[mv.id], contract_set_version_id=cs.id, **kw))
    assert code == "set_not_current"  # not confirmed yet
    cs = await contract_sets.confirm_contract_set(
        session, owner_user_id=u.id, matter_id=m.id, set_id=cs.id,
        expected_revision=cs.revision)
    scope = await service.create_review_scope(
        session, document_version_ids=[mv.id], contract_set_version_id=cs.id, **kw)
    assert scope.reading_version_ids == [main.id]
    assert scope.missing_schedules == ["Schedule A"]  # the gap travels with the scope
    assert await _rejected(service.create_review_scope(
        session, document_version_ids=[], reading_version_ids=[main.id], **kw)) \
        == "reading_not_in_scope"
    # Nothing chosen by hand: the version's confirmed reading is used.
    plain = await service.create_review_scope(session, document_version_ids=[mv.id], **kw)
    assert plain.reading_version_ids == [main.id] and plain.contract_set_version_id is None
    scopes = (await session.execute(select(ReviewScope))).scalars().all()
    assert len(scopes) == 2
    row = (await session.execute(select(ContractSetVersion))).scalar_one()
    assert row.state == "confirmed"
