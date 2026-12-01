"""Real-DB integration tests for held-assessment review handoff, reviewer API,
reconcile sweep, and professional-agent substantive admission gating.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.held_review import HeldAssessmentReviewRequest
from app.models.identity import User
from app.models.network import HumanReview
from app.models.research import EvidenceSnapshot, LegalAssessmentRevision, ResearchPlan
from app.research import adapter, held_review, reconcile
from app.research import service as research_svc
from app.services import inquiry_service
from app.services import professional_agent as pa
from app.services.durable_step import hash_payload
from app.services.release_gate import CHECK_CATEGORY_ACTIVE, ROUTE_TO_REVIEW
from app.workers import processor
from tests.conftest import (
    TEST_DB_URL,
    clear_screening,
    inbound_request,
    personal_agent,
    published_professional,
    requires_pg,
)
from tests.conftest import auth_headers as _auth
from tests.research_helpers import QUESTION, FakeAlvary, ScriptedModel, unit, world

pytestmark = requires_pg


@pytest_asyncio.fixture
async def api_env(session: AsyncSession, monkeypatch: pytest.MonkeyPatch):
    fake = FakeAlvary()
    monkeypatch.setattr(adapter, "get_handle", fake.handle)
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield {"client": client, "fake": fake, "session": session}
    await engine.dispose()


async def _run_lawyer_review_plan(session: AsyncSession, fake: FakeAlvary):
    """Execute a full research runner job that lands on outcome='lawyer_review'."""
    fake.publish(unit("a1"))
    client_user, matter = await world(session, jurisdiction="ng")
    matter.topic = "contract"
    await session.commit()
    model = ScriptedModel()

    def draft(_evidence):
        return {
            "summary": "Written notice applies to your contract termination.",
            "findings": [
                {
                    "issue_id": "i1",
                    "claim_kind": "application",
                    "statement": "HOLD-ONLY-FINDING: You must give 30 days written notice.",
                    "recommendation": "Send a formal written notice before terminating.",
                    "fact_ids": [f["fact_id"] for f in model.facts],
                    "legal_citations": [{"anchor_id": "a1", "quote": "written notice"}],
                }
            ],
        }

    model.draft = draft
    started = await research_svc.start(
        session,
        matter_id=matter.id,
        owner_user_id=client_user.id,
        client_request_id="req-" + uuid.uuid4().hex[:8],
        question=QUESTION,
        current_law=True,
    )
    assert started.job is not None
    claim = await processor.claim_job(session, started.job.id)
    assert claim is not None
    outcome = await processor.process(session, model, claim)
    row = (await session.execute(
        select(LegalAssessmentRevision).where(LegalAssessmentRevision.plan_id == started.plan.id)
    )).scalar_one()
    snap = (await session.execute(
        select(EvidenceSnapshot).where(
            EvidenceSnapshot.plan_id == started.plan.id,
            EvidenceSnapshot.anchor_id == "a1",
        )
    )).scalar_one()
    return client_user, matter, started.plan, row, snap, outcome


@pytest.mark.scenario("RDA21")
async def test_runner_emits_held_review_idempotently_and_hides_from_client(api_env):
    session: AsyncSession = api_env["session"]
    fake: FakeAlvary = api_env["fake"]
    http: AsyncClient = api_env["client"]

    client_user, _matter, _plan, row, _snap, outcome = await _run_lawyer_review_plan(session, fake)
    assert outcome["release_outcome"] == "lawyer_review"
    assert outcome["held_review_id"] is not None

    req = await session.get(
        HeldAssessmentReviewRequest, outcome["held_review_id"], populate_existing=True,
    )
    assert req is not None
    assert req.state == "pending"
    assert req.assessment_revision_id == row.id
    assert req.assessment_hash == row.content_hash
    assert "HOLD-ONLY-FINDING" in req.exact_reply_text
    assert "HOLD-ONLY-FINDING" not in str(req.client_reduced_view)

    # Idempotent re-emission returns the same row without creating a duplicate.
    again = await held_review.emit_held_assessment_review(
        session,
        assessment_row=row,
        exact_reply_text=req.exact_reply_text,
        required_reviewer_scope=req.required_reviewer_scope,
        idempotent=True,
    )
    assert again.id == req.id
    total = await session.scalar(
        select(func.count()).select_from(HeldAssessmentReviewRequest).where(
            HeldAssessmentReviewRequest.assessment_revision_id == row.id,
        )
    )
    assert total == 1

    # The non-professional client owner cannot read held findings via the reviewer API.
    client_list = await http.get(
        "/v1/reviews/held-assessments", headers=_auth(client_user.auth_subject),
    )
    assert client_list.status_code == 200
    assert client_list.json()["items"] == []
    client_detail = await http.get(
        f"/v1/reviews/held-assessments/{req.id}", headers=_auth(client_user.auth_subject),
    )
    assert client_detail.status_code == 404
    assert "HOLD-ONLY-FINDING" not in client_detail.text


@pytest.mark.scenario("RDA21")
async def test_held_assessment_reviewer_api_and_cross_firm_404_isolation(api_env):
    session: AsyncSession = api_env["session"]
    fake: FakeAlvary = api_env["fake"]
    http: AsyncClient = api_env["client"]

    client_user, matter, _plan, row, _snap, outcome = await _run_lawyer_review_plan(session, fake)
    # Remove the unassigned runner-emitted row so we test a firm-assigned review cleanly.
    auto_req = await session.get(HeldAssessmentReviewRequest, outcome["held_review_id"])
    assert auto_req is not None
    await session.delete(auto_req)
    await session.commit()

    lawyer_a, firm_a_agent, prof_a, _cfg_a = await published_professional(
        session,
        action_modes={"research_request": "human_required"},
        jurisdictions=("ng",),
    )
    prof_a.practice_areas = "contract"
    lawyer_b, _firm_b_agent, prof_b, _cfg_b = await published_professional(
        session,
        action_modes={"research_request": "human_required"},
        jurisdictions=("ng",),
    )
    prof_b.practice_areas = "contract"
    await session.commit()
    await clear_screening(
        session,
        matter_id=matter.id,
        owner_user_id=client_user.id,
        recipient_agent_id=firm_a_agent.id,
    )

    exact_reply = held_review.build_exact_reply_text(row)
    review_req = await held_review.emit_held_assessment_review(
        session,
        assessment_row=row,
        exact_reply_text=exact_reply,
        required_reviewer_scope={"jurisdictions": ["ng"], "practice_areas": ["contract"]},
        recipient_agent_id=firm_a_agent.id,
        assigned_reviewer_user_id=lawyer_a.id,
        deadline_at=datetime.now(UTC) + timedelta(hours=12),
    )

    headers_a = _auth(lawyer_a.auth_subject)
    headers_b = _auth(lawyer_b.auth_subject)

    # 1. Cross-firm isolation: Firm B sees nothing and gets 404 on every endpoint.
    list_b = await http.get("/v1/reviews/held-assessments", headers=headers_b)
    assert list_b.status_code == 200
    assert list_b.json()["items"] == []

    for method, path, body in (
        ("get", f"/v1/reviews/held-assessments/{review_req.id}", None),
        ("post", f"/v1/reviews/held-assessments/{review_req.id}/recheck", None),
        (
            "post",
            f"/v1/reviews/held-assessments/{review_req.id}/approve",
            {
                "expected_revision": row.revision,
                "expected_assessment_hash": row.content_hash,
                "expected_reply_text": exact_reply,
            },
        ),
        (
            "post",
            f"/v1/reviews/held-assessments/{review_req.id}/reject",
            {"reason": "cross_firm_attempt"},
        ),
    ):
        kw = {"json": body} if body is not None else {}
        resp = await getattr(http, method)(path, headers=headers_b, **kw)
        assert resp.status_code == 404, (method, path, resp.status_code, resp.text)
        assert "HOLD-ONLY-FINDING" not in resp.text

    # 2. Authorized Firm A reviewer lists and inspects detail + citations + live validity.
    list_a = await http.get("/v1/reviews/held-assessments?state=pending", headers=headers_a)
    assert list_a.status_code == 200
    items_a = list_a.json()["items"]
    # Each row is labelled by the opening of the exact reply the reviewer may read.
    preview = items_a[0]["reply_preview"]
    assert preview and len(preview) <= 140
    assert " ".join(exact_reply.split()).startswith(preview.rstrip("…"))
    assert [i["review_id"] for i in items_a] == [review_req.id]
    assert items_a[0]["assessment_revision"] == row.revision

    detail_a = await http.get(f"/v1/reviews/held-assessments/{review_req.id}", headers=headers_a)
    assert detail_a.status_code == 200
    detail = detail_a.json()
    assert detail["exact_reply_text"] == exact_reply
    assert detail["assessment_revision"] == row.revision
    assert detail["live_recheck"]["valid"] is True
    assert len(detail["citations"]) == 1
    assert detail["citations"][0]["anchor_id"] == "a1"
    assert detail["citations"][0]["snapshot_state"] == "active"

    # 3. Recheck endpoint confirms live validity.
    recheck_resp = await http.post(
        f"/v1/reviews/held-assessments/{review_req.id}/recheck", headers=headers_a,
    )
    assert recheck_resp.status_code == 200
    assert recheck_resp.json()["valid"] is True
    assert recheck_resp.json()["state"] == "pending"

    # 4. Strict Pydantic extra="forbid" rejects unexpected fields with 422.
    extra_resp = await http.post(
        f"/v1/reviews/held-assessments/{review_req.id}/approve",
        headers=headers_a,
        json={
            "expected_revision": row.revision,
            "expected_assessment_hash": row.content_hash,
            "expected_reply_text": exact_reply,
            "unexpected": True,
        },
    )
    assert extra_resp.status_code == 422

    # 5. Wrong revision, wrong hash, and edited reply text fail closed with 409.
    bad_rev = await http.post(
        f"/v1/reviews/held-assessments/{review_req.id}/approve",
        headers=headers_a,
        json={
            "expected_revision": row.revision + 1,
            "expected_assessment_hash": row.content_hash,
            "expected_reply_text": exact_reply,
        },
    )
    assert bad_rev.status_code == 409

    bad_text = await http.post(
        f"/v1/reviews/held-assessments/{review_req.id}/approve",
        headers=headers_a,
        json={
            "expected_revision": row.revision,
            "expected_assessment_hash": row.content_hash,
            "expected_reply_text": exact_reply + " EDITED",
        },
    )
    assert bad_text.status_code == 409

    # 6. Exact revision + hash + reply text approves cleanly.
    ok_approve = await http.post(
        f"/v1/reviews/held-assessments/{review_req.id}/approve",
        headers=headers_a,
        json={
            "expected_revision": row.revision,
            "expected_assessment_hash": row.content_hash,
            "expected_reply_text": exact_reply,
        },
    )
    assert ok_approve.status_code == 200, ok_approve.text
    assert ok_approve.json()["state"] == "approved"
    assert ok_approve.json()["decided_by_user_id"] == lawyer_a.id

    # 7. Reject flow records reason and blocks subsequent approval.
    review_req_reject = await held_review.emit_held_assessment_review(
        session,
        assessment_row=row,
        exact_reply_text=exact_reply,
        required_reviewer_scope={"jurisdictions": ["ng"], "practice_areas": ["contract"]},
        recipient_agent_id=firm_a_agent.id,
        assigned_reviewer_user_id=lawyer_a.id,
    )
    extra_rej = await http.post(
        f"/v1/reviews/held-assessments/{review_req_reject.id}/reject",
        headers=headers_a,
        json={"reason": "needs_more_facts", "extra": 1},
    )
    assert extra_rej.status_code == 422

    rej = await http.post(
        f"/v1/reviews/held-assessments/{review_req_reject.id}/reject",
        headers=headers_a,
        json={"reason": "needs_more_facts"},
    )
    assert rej.status_code == 200, rej.text
    assert rej.json()["state"] == "rejected"
    assert rej.json()["reason"] == "needs_more_facts"

    approve_after_reject = await http.post(
        f"/v1/reviews/held-assessments/{review_req_reject.id}/approve",
        headers=headers_a,
        json={
            "expected_revision": row.revision,
            "expected_assessment_hash": row.content_hash,
            "expected_reply_text": exact_reply,
        },
    )
    assert approve_after_reject.status_code == 409


async def test_snapshot_change_invalidates_and_blocks_approval_and_reconcile_sweep(api_env):
    session: AsyncSession = api_env["session"]
    fake: FakeAlvary = api_env["fake"]
    http: AsyncClient = api_env["client"]

    client_user, matter, _plan, row, snap, _outcome = await _run_lawyer_review_plan(session, fake)
    lawyer, firm_agent, prof, _cfg = await published_professional(
        session,
        action_modes={"research_request": "human_required"},
        jurisdictions=("ng",),
    )
    prof.practice_areas = "contract"
    await session.commit()
    await clear_screening(
        session,
        matter_id=matter.id,
        owner_user_id=client_user.id,
        recipient_agent_id=firm_agent.id,
    )
    exact_reply = held_review.build_exact_reply_text(row)
    review_req = await held_review.emit_held_assessment_review(
        session,
        assessment_row=row,
        exact_reply_text=exact_reply,
        required_reviewer_scope={"jurisdictions": ["ng"]},
        recipient_agent_id=firm_agent.id,
        assigned_reviewer_user_id=lawyer.id,
        deadline_at=datetime.now(UTC) + timedelta(hours=6),
    )

    # Mutate the cited snapshot's content hash (simulating a source revision change).
    snap.content_hash = hash_payload("revised statutory text")
    await session.commit()

    headers = _auth(lawyer.auth_subject)
    # GET detail reports live_recheck.valid == False without mutating state.
    detail = await http.get(f"/v1/reviews/held-assessments/{review_req.id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["live_recheck"]["valid"] is False
    assert "evidence_hash_changed" in detail.json()["live_recheck"]["reasons"]
    assert detail.json()["state"] == "pending"

    # Attempting to approve fails closed with 409 and invalidates the review.
    blocked = await http.post(
        f"/v1/reviews/held-assessments/{review_req.id}/approve",
        headers=headers,
        json={
            "expected_revision": row.revision,
            "expected_assessment_hash": row.content_hash,
            "expected_reply_text": exact_reply,
        },
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "held_assessment_invalidated"
    await session.refresh(review_req)
    assert review_req.state == "invalidated"

    # Now test reconcile.py sweep across valid, invalidated, and expired pending reviews.
    # Reset snap back to active to emit three clean pending reviews on separate plans/rows.
    now = datetime.now(UTC)
    snap.state = "active"
    await session.commit()

    # Build 2 additional independent held assessments for sweep coverage.
    async def _seed_pending(*, deadline_at: datetime | None, snap_state: str = "active"):
        c_user = User(auth_subject="sw_" + uuid.uuid4().hex, display_name="Sweep Client")
        session.add(c_user)
        await session.flush()
        m = await inquiry_service.create_inquiry(
            session, owner_user_id=c_user.id, topic="contract", jurisdiction="ng",
        )
        p = ResearchPlan(
            matter_id=m.id,
            owner_user_id=c_user.id,
            client_request_id="sw-" + uuid.uuid4().hex[:8],
            request_hash=hash_payload({"m": m.id}),
            jurisdiction="ng",
            question="Notice period?",
            reading_version_ids=[],
            state="completed",
            run_number=1,
        )
        session.add(p)
        await session.flush()
        s = EvidenceSnapshot(
            plan_id=p.id,
            owner_user_id=c_user.id,
            matter_id=m.id,
            provider="open_alvary",
            source_id="ng:statute:s1",
            anchor_id="a1",
            span_hash=hash_payload("written notice"),
            version_id="v1",
            content_hash=hash_payload("written notice"),
            state="active",
            text="written notice",
            quotation_allowed=True,
            checked_at=now,
        )
        session.add(s)
        await session.flush()
        r = LegalAssessmentRevision(
            plan_id=p.id,
            owner_user_id=c_user.id,
            matter_id=m.id,
            run_number=1,
            revision=1,
            outcome="lawyer_review",
            payload=row.payload,
            content_hash=row.content_hash,
            validation=row.validation,
            reply={},
            last_checked_at=now,
        )
        session.add(r)
        await session.flush()
        h = await held_review.emit_held_assessment_review(
            session,
            assessment_row=r,
            exact_reply_text=exact_reply,
            required_reviewer_scope={"jurisdictions": ["ng"]},
            deadline_at=deadline_at,
        )
        if snap_state != "active":
            s.state = snap_state
            await session.commit()
        return h

    rev_valid = await _seed_pending(deadline_at=now + timedelta(hours=12))
    rev_withdrawn = await _seed_pending(
        deadline_at=now + timedelta(hours=12), snap_state="withdrawn",
    )
    rev_expired = await _seed_pending(deadline_at=now - timedelta(minutes=5))

    report = await reconcile.reconcile_research(session, get_settings(), now=now, limit=50)
    held_report = report["held_reviews"]
    assert held_report["valid"] >= 1
    assert held_report["invalidated"] >= 1
    assert held_report["expired"] >= 1

    await session.refresh(rev_valid)
    await session.refresh(rev_withdrawn)
    await session.refresh(rev_expired)
    assert rev_valid.state == "pending"
    assert rev_withdrawn.state == "invalidated"
    assert rev_expired.state == "expired"


@pytest.mark.scenario("B08")
async def test_professional_agent_admission_holds_unverified_substantive_output(
    session: AsyncSession, enable_autonomous_release,
):
    """Substantive output without verified category/receipt/owner-policy admission
    is held for exact human review, while pure service info still auto-releases.
    """
    import json

    from app.services import professional_service as prof_svc

    _lawyer, firm, _profile, cfg = await published_professional(
        session,
        action_modes={"service_query": "automatic"},
        jurisdictions=("j",),
    )
    me = await personal_agent(session)

    # 1. Pure non-substantive service_query auto-releases under policy.
    _thread_info, inbound_info = await inbound_request(
        session,
        personal=me,
        professional=firm,
        message_type="service_query",
        question="Do you handle contract reviews?",
        category="p",
        cid="q-info",
    )
    info_reply = await pa.handle_request(
        session, MockProvider(), inbound=inbound_info, jurisdiction="j", category="p",
    )
    assert info_reply.outcome == "answered"
    assert info_reply.provenance == "automated_under_policy"

    # 2. A service_query whose draft contains substantive legal advice triggers
    # professional admission gating and is held for exact human review.
    _thread_mixed, inbound_mixed = await inbound_request(
        session,
        personal=me,
        professional=firm,
        message_type="service_query",
        question="Do you handle contract reviews?",
        category="p",
        cid="q-mixed",
    )
    orig_gen = pa._generate_scoped_reply

    async def _substantive_draft(*_a, **_k):
        return MockProvider().result(
            [],
            "Under section 18, you have a valid claim and we recommend that you sue immediately.",
        )

    pa._generate_scoped_reply = _substantive_draft  # type: ignore[assignment]
    try:
        mixed_prepared = await pa.prepare_request(
            session, MockProvider(), inbound=inbound_mixed, jurisdiction="j", category="p",
        )
        assert mixed_prepared.decision.decision == ROUTE_TO_REVIEW
        assert mixed_prepared.decision.admission_binding is not None
        assert mixed_prepared.decision.admission_binding["admitted"] is False
        assert CHECK_CATEGORY_ACTIVE in mixed_prepared.decision.failed_checks

        mixed_reply = await pa.handle_request(
            session, MockProvider(), inbound=inbound_mixed, jurisdiction="j", category="p",
        )
    finally:
        pa._generate_scoped_reply = orig_gen  # type: ignore[assignment]
    assert mixed_reply.outcome == "review_opened"
    assert mixed_reply.message_id is None
    assert mixed_reply.review_id is not None
    assert CHECK_CATEGORY_ACTIVE in mixed_reply.failed_checks
    review_row = await session.get(HumanReview, mixed_reply.review_id)
    assert review_row is not None and review_row.state == "pending"

    # 3. Runtime defense-in-depth: even if a published config row carries automatic
    # on a substantive research_request without verified admission evidence,
    # evaluate_professional_admission holds it for exact human review.
    cfg.action_modes = json.dumps({
        "service_query": "automatic",
        "research_request": "automatic",
    })
    cfg.content_hash = prof_svc.compute_content_hash(cfg)
    await session.commit()

    _thread_sub, inbound_sub = await inbound_request(
        session,
        personal=me,
        professional=firm,
        message_type="research_request",
        question="Under section 18, am I entitled to damages for breach of contract?",
        category="p",
        cid="q-sub",
    )
    prepared_sub = await pa.prepare_request(
        session, MockProvider(), inbound=inbound_sub, jurisdiction="j", category="p",
    )
    assert prepared_sub.decision.decision == ROUTE_TO_REVIEW
    assert prepared_sub.decision.admission_binding is not None
    assert prepared_sub.decision.admission_binding["admitted"] is False
    assert CHECK_CATEGORY_ACTIVE in prepared_sub.decision.failed_checks

    reply_sub = await pa.handle_request(
        session, MockProvider(), inbound=inbound_sub, jurisdiction="j", category="p",
    )
    assert reply_sub.outcome == "review_opened"
    assert reply_sub.message_id is None
    assert reply_sub.review_id is not None
    assert CHECK_CATEGORY_ACTIVE in reply_sub.failed_checks
