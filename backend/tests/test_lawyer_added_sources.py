"""Lawyer-added legal sources tests covering B21, B22, B23, and B24
(legal-research Requirement 23, Group 9; docs/11 s6)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.db import session as db_session
from app.main import create_app
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Inquiry
from app.models.professional import LawyerProfile, Verification
from app.models.research import LegalAssessmentRevision, ResearchPlan
from app.research import ledger
from app.services import lawyer_sources as svc
from tests.conftest import auth_headers, requires_pg


@pytest_asyncio.fixture
async def client(session: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("ENVIRONMENT", "development")
    get_settings.cache_clear()

    async def _override() -> Any:
        yield session

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
    get_settings.cache_clear()


async def _seed_user_and_matter(
    session: Any, *, name: str = "Client"
) -> tuple[User, Inquiry, str]:
    sub = f"sub_{uuid.uuid4().hex[:10]}"
    user = User(auth_subject=sub, display_name=name)
    session.add(user)
    await session.flush()
    matter = Inquiry(owner_user_id=user.id, topic="contract", jurisdiction="NG")
    session.add(matter)
    await session.flush()
    return user, matter, sub


async def _seed_verified_lawyer(
    session: Any, *, name: str = "Ada Okafor SAN"
) -> tuple[User, LawyerProfile, str]:
    sub = f"lawyer_{uuid.uuid4().hex[:10]}"
    user = User(auth_subject=sub, display_name=name)
    session.add(user)
    await session.flush()
    agent = AgentIdentity(
        owner_user_id=user.id,
        agent_type="lawyer",
        display_name=name,
        status="active",
    )
    session.add(agent)
    await session.flush()
    profile = LawyerProfile(
        owner_user_id=user.id,
        agent_id=agent.id,
        display_name=name,
        jurisdictions=["NG"],
        practice_areas=["contract"],
        languages=["en"],
        publication_state="published",
    )
    session.add(profile)
    await session.flush()
    ver = Verification(
        profile_id=profile.id,
        check_type="bar_roll",
        evidence_reference="bar-roll-ref-001",
        reviewer="operator-sub-1",
        state="verified",
        checked_at=datetime.now(UTC).date().isoformat(),
        expires_at=(datetime.now(UTC) + timedelta(days=365)).date().isoformat(),
    )
    session.add(ver)
    await session.flush()
    return user, profile, sub


@requires_pg
@pytest.mark.scenario("B21")
@pytest.mark.asyncio
async def test_b21_unverified_candidates_url_no_fetch_and_model_attestation_refused(
    session: Any,
    client: AsyncClient,
) -> None:
    """B21: Pasted law, uploaded opinion, and URL reference stay `candidate` with no
    corpus ID and cannot enter EvidenceSet; model-written attestations are refused."""
    user, matter, user_sub = await _seed_user_and_matter(session)
    _lawyer, _profile, lawyer_sub = await _seed_verified_lawyer(session)
    await session.commit()

    # 1. Pasted law enters as candidate, never verified, no corpus ID.
    res = await client.post(
        f"/v1/inquiries/{matter.id}/legal-source-candidates",
        headers=auth_headers(user_sub),
        json={
            "client_request_id": "cand-pasted-1",
            "title": "Lagos Tenancy Law s.13",
            "source_kind": "pasted_law",
            "text": "Section 13(1): A yearly tenant is entitled to six months notice.",
            "jurisdiction": "NG-LA",
            "scope_label": "Lagos tenancy notice",
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["state"] == "candidate"
    assert body["corpus_id"] is None
    assert body["verified"] is False
    assert len(body["anchor_ids"]) == 1

    # 2. Unreviewed URL reference stays candidate and is never fetched.
    url_res = await client.post(
        f"/v1/inquiries/{matter.id}/legal-source-candidates",
        headers=auth_headers(user_sub),
        json={
            "client_request_id": "cand-url-1",
            "title": "External URL reference",
            "source_kind": "url_reference",
            "submitted_url": "https://example.invalid/statute-never-fetched",
            "scope_label": "URL check",
        },
    )
    assert url_res.status_code == 201, url_res.text
    assert url_res.json()["state"] == "candidate"
    assert url_res.json()["anchor_ids"] == []

    # 3. Unverified candidate NEVER enters EvidenceSet.
    facts = await svc.legal_facts_for_matter(session, matter_id=matter.id)
    assert facts == []
    ev = ledger.evidence_set([], lawyer_added=facts)
    assert ev.get_legal("lawyer_added", body["anchor_ids"][0]) is None

    # 4. Model-written attestation is strictly refused (403).
    model_att = await client.post(
        f"/v1/legal-sources/{body['source_id']}/versions/{body['version_id']}/verify",
        headers=auth_headers(lawyer_sub),
        json={
            "client_request_id": "ver-model-1",
            "expected_revision": 1,
            "provenance": "Gazette",
            "authority": "State statute",
            "jurisdiction": "NG-LA",
            "relevant_date_status": "in_force_2026",
            "currentness_state": "in_force",
            "attested_by_kind": "model",
        },
    )
    assert model_att.status_code == 403
    assert model_att.json()["code"] == "model_attestation_forbidden"

    # 5. Non-professional (plain client) cannot verify either (403).
    client_att = await client.post(
        f"/v1/legal-sources/{body['source_id']}/versions/{body['version_id']}/verify",
        headers=auth_headers(user_sub),
        json={
            "client_request_id": "ver-client-1",
            "expected_revision": 1,
            "provenance": "Gazette",
            "authority": "State statute",
            "jurisdiction": "NG-LA",
            "relevant_date_status": "in_force_2026",
            "currentness_state": "in_force",
        },
    )
    assert client_att.status_code == 403
    assert client_att.json()["code"] == "qualified_professional_required"


@requires_pg
@pytest.mark.scenario("B22")
@pytest.mark.asyncio
async def test_b22_professional_verification_receipt_evidence_and_exact_review_required(
    session: Any,
    client: AsyncClient,
) -> None:
    """B22: Qualified professional verification creates a separate receipt, exposes the
    verified anchor in EvidenceSet as `lawyer_added`, requires exact professional review
    before release, and never claims Open Alvary change-feed coverage."""
    _user, matter, user_sub = await _seed_user_and_matter(session)
    _lawyer, _profile, lawyer_sub = await _seed_verified_lawyer(session, name="Chidi Eze SAN")
    await session.commit()

    cand = (
        await client.post(
            f"/v1/inquiries/{matter.id}/legal-source-candidates",
            headers=auth_headers(user_sub),
            json={
                "client_request_id": "cand-b22",
                "title": "Companies and Allied Matters Act s.18",
                "source_kind": "pasted_law",
                "text": "Section 18(2): One person may form and incorporate a private company.",
                "jurisdiction": "NG",
                "scope_label": "Nigeria company incorporation",
            },
        )
    ).json()

    ver_res = await client.post(
        f"/v1/legal-sources/{cand['source_id']}/versions/{cand['version_id']}/verify",
        headers=auth_headers(lawyer_sub),
        json={
            "client_request_id": "ver-b22-1",
            "expected_revision": 1,
            "provenance": "Federal Republic of Nigeria Official Gazette 2020",
            "authority": "Federal Act",
            "jurisdiction": "NG",
            "relevant_date_status": "in_force_2026-12-01",
            "currentness_state": "in_force",
            "quotation_allowed": True,
            "export_allowed": True,
        },
    )
    assert ver_res.status_code == 200, ver_res.text
    ver_body = ver_res.json()
    assert ver_body["state"] == "verified"
    assert ver_body["open_alvary_feed_covered"] is False
    assert ver_body["attribution_line"].startswith("Source added and verified by Chidi Eze SAN,")

    # Verified anchor now enters EvidenceSet with provider="lawyer_added".
    facts = await svc.legal_facts_for_matter(session, matter_id=matter.id)
    assert len(facts) == 1
    ev = ledger.evidence_set([], lawyer_added=facts)
    got = ev.get_legal("lawyer_added", cand["anchor_ids"][0])
    assert got is not None
    assert got.verified is True
    assert got.verification_receipt_id == ver_body["verification_receipt_id"]
    assert ev.get_legal("open_alvary", cand["anchor_ids"][0]) is None

    # Pre-release check ALWAYS requires exact professional review (never auto-releases).
    no_review = await svc.check_release_readiness(
        session,
        matter_id=matter.id,
        referenced_version_ids=[cand["version_id"]],
        has_exact_professional_review=False,
    )
    assert no_review.ready is False
    assert no_review.requires_exact_review is True
    assert no_review.open_alvary_feed_covered is False
    assert "exact_professional_review_required" in no_review.reasons

    with_review = await svc.check_release_readiness(
        session,
        matter_id=matter.id,
        referenced_version_ids=[cand["version_id"]],
        has_exact_professional_review=True,
    )
    assert with_review.ready is True
    assert with_review.open_alvary_feed_covered is False


@requires_pg
@pytest.mark.scenario("B23")
@pytest.mark.asyncio
async def test_b23_restrict_withdraw_or_expiry_invalidates_dependants(
    session: Any,
    client: AsyncClient,
) -> None:
    """B23: Restricting, withdrawing, or expiring a lawyer-added source fails pre-release
    checks and marks dependent current assessments and plans stale in the same transaction."""
    user, matter, user_sub = await _seed_user_and_matter(session)
    _lawyer, _profile, lawyer_sub = await _seed_verified_lawyer(session)
    await session.commit()

    cand = (
        await client.post(
            f"/v1/inquiries/{matter.id}/legal-source-candidates",
            headers=auth_headers(user_sub),
            json={
                "client_request_id": "cand-b23",
                "title": "Stamp Duties Act s.22",
                "source_kind": "pasted_law",
                "text": "Section 22: Unstamped instruments are inadmissible in civil proceedings.",
                "jurisdiction": "NG",
                "scope_label": "Stamp duty admissibility",
            },
        )
    ).json()

    ver_body = (
        await client.post(
            f"/v1/legal-sources/{cand['source_id']}/versions/{cand['version_id']}/verify",
            headers=auth_headers(lawyer_sub),
            json={
                "client_request_id": "ver-b23",
                "expected_revision": 1,
                "provenance": "Gazette",
                "authority": "Federal Act",
                "jurisdiction": "NG",
                "relevant_date_status": "in_force",
                "currentness_state": "in_force",
                "expires_at": (datetime.now(UTC) + timedelta(days=5)).isoformat(),
            },
        )
    ).json()

    # Create a dependent current ResearchPlan + LegalAssessmentRevision citing this source.
    plan = ResearchPlan(
        owner_user_id=user.id,
        matter_id=matter.id,
        client_request_id="plan-b23-" + uuid.uuid4().hex,
        request_hash="h-" + uuid.uuid4().hex,
        question="Is the unstamped deed admissible?",
        jurisdiction="NG",
        state="completed",
        stage="done",
        outcome="answer",
    )
    session.add(plan)
    await session.flush()
    rev_row = LegalAssessmentRevision(
        plan_id=plan.id,
        matter_id=matter.id,
        owner_user_id=user.id,
        run_number=1,
        revision=1,
        state="current",
        outcome="answer",
        content_hash="ch-" + uuid.uuid4().hex,
        payload={
            "findings": [
                {
                    "id": "f_stamp",
                    "legal_refs": [
                        {
                            "provider": "lawyer_added",
                            "source_id": cand["source_id"],
                            "version_id": cand["version_id"],
                            "anchor_id": cand["anchor_ids"][0],
                        }
                    ],
                }
            ]
        },
        bindings={},
        validation={},
        reply={},
    )
    session.add(rev_row)
    await session.commit()

    # Check expiry in the future fails pre-release check and invalidates dependants.
    future_check = await svc.check_release_readiness(
        session,
        matter_id=matter.id,
        referenced_version_ids=[cand["version_id"]],
        has_exact_professional_review=True,
        now=datetime.now(UTC) + timedelta(days=10),
    )
    assert future_check.ready is False
    assert "lawyer_source_verification_expired" in future_check.reasons
    assert rev_row.id in future_check.staled_revision_ids

    # Reset to current and test explicit withdrawal via API.
    rev_row.state = "current"
    plan.state = "completed"
    await session.commit()

    withdraw_res = await client.post(
        f"/v1/legal-sources/{cand['source_id']}/versions/{cand['version_id']}/restrict",
        headers=auth_headers(lawyer_sub),
        json={
            "expected_revision": ver_body["revision"],
            "target_state": "withdrawn",
            "reason": "repealed_by_finance_act",
        },
    )
    assert withdraw_res.status_code == 200, withdraw_res.text
    wbody = withdraw_res.json()
    assert wbody["state"] == "withdrawn"
    assert rev_row.id in wbody["staled_assessment_revision_ids"]

    await session.refresh(rev_row)
    await session.refresh(plan)
    assert rev_row.state == "stale"
    assert plan.state == "stale"
    assert plan.outcome_reason == "lawyer_source_withdrawn"
    assert await svc.legal_facts_for_matter(session, matter_id=matter.id) == []


@requires_pg
@pytest.mark.scenario("B24")
@pytest.mark.asyncio
async def test_b24_viewer_attribution_rights_and_strict_matter_isolation(
    session: Any,
    client: AsyncClient,
) -> None:
    """B24: Viewer returns exact Requirement 23.7 attribution line, enforces quotation
    rights, and strictly isolates sources to their matter (404 on foreign/guessed IDs)."""
    _user1, matter1, user1_sub = await _seed_user_and_matter(session, name="Matter 1 Owner")
    _user2, matter2, user2_sub = await _seed_user_and_matter(session, name="Foreign Client")
    _lawyer, _profile, lawyer_sub = await _seed_verified_lawyer(session, name="Amina Bello")
    await session.commit()

    cand = (
        await client.post(
            f"/v1/inquiries/{matter1.id}/legal-source-candidates",
            headers=auth_headers(user1_sub),
            json={
                "client_request_id": "cand-b24",
                "title": "Evidence Act s.84",
                "source_kind": "pasted_law",
                "text": "Section 84(1): Computer-generated statements require a certificate.",
                "jurisdiction": "NG",
                "scope_label": "electronic evidence",
            },
        )
    ).json()

    await client.post(
        f"/v1/legal-sources/{cand['source_id']}/versions/{cand['version_id']}/verify",
        headers=auth_headers(lawyer_sub),
        json={
            "client_request_id": "ver-b24",
            "expected_revision": 1,
            "provenance": "Official Gazette",
            "authority": "Federal Act",
            "jurisdiction": "NG",
            "relevant_date_status": "in_force",
            "currentness_state": "in_force",
            "quotation_allowed": False,
            "export_allowed": False,
            "rights_attested": True,
        },
    )

    anchor_id = cand["anchor_ids"][0]
    url = f"/v1/legal-sources/{cand['source_id']}/versions/{cand['version_id']}/anchors/{anchor_id}"

    # 1. Matter owner sees exact attribution line, and text is withheld when quotation_allowed=False
    own_res = await client.get(url, headers=auth_headers(user1_sub))
    assert own_res.status_code == 200, own_res.text
    view = own_res.json()
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    assert (
        view["attribution_line"]
        == f"Source added and verified by Amina Bello, checked {today}, for electronic evidence"
    )
    assert view["quotation_allowed"] is False
    assert view["text"] is None
    assert view["open_alvary_feed_covered"] is False

    # 2. Foreign user guessing the exact source/version/anchor IDs gets 404.
    foreign_res = await client.get(url, headers=auth_headers(user2_sub))
    assert foreign_res.status_code == 404

    # 3. Source added for matter1 NEVER appears in matter2's legal evidence facts.
    assert await svc.legal_facts_for_matter(session, matter_id=matter2.id) == []
