"""Real-DB integration tests for Legal Agents Phase 2 (M9), Phase 3 (M10), and Work Plans.

Covers:
1. Work Plans + Internal Cost Estimates (Groups 5.4, 8.3-8.4):
   - `firm_internal_cost` labeling (never client price), billing estimate exposure.
   - Payment-before-start gate via `billing.check_quote_work_release`.
   - DAG dependency enforcement (refusal on missing, partial, failed, or invalidated
     work products; pass-by-reference on valid complete work products).
   - Quoted scope ceiling (`quoted_step_count`), legal-agent read/start prohibition,
     pause/cancel propagation, and cross-firm 404 isolation.
2. M9 Bulk Review (Group 10.1):
   - Per-document matter, readiness, and screening/substantive-consent authority validation.
   - Staged budget approval gate (`approved_stages` / `total_stages`).
   - Per-document coverage transitions (`unread` | `read` | `partial` | `failed`).
   - Refusal of set-level conclusion unless 100% `read` and not sampled.
3. M9 Open-Web Research (Group 10.2):
   - Query minimization stripping client/party names, emails, and monetary amounts.
   - Rejection of URLs sourced from untrusted documents/messages or targeting private/loopback
     networks or carrying embedded credentials.
   - Strict `untrusted_web_finding` provenance (never official authority, no corpus ID,
     always `requires_exact_human_review=True`) preserved even after professional verification.
4. M10 Negotiation Support (Group 11.1):
   - Matter-bound `NegotiationAuthority` with exact client-hash approval.
   - Legal agent strictly blocked from external contact (`external_contact_blocked=True`).
   - Default-prohibited `negotiate` policy enforcement & firm-approved channel check.
   - Binding/settlement positions require `human_required` AND both client + professional
     exact-terms approval before dispatch.
5. M10 Filing Preparation & Submission (Group 11.2):
   - Agent-computed deadlines start as `unconfirmed_candidate` until professional confirmation.
   - `FilingSubmission.action_mode` is ALWAYS `human_required` (never automatic).
   - Exact client authorization, professional package approval, forum/deadline/fee confirmation,
     and separate fee payment authority gates.
   - Idempotent `action_identity` (no double-filing) + reconciliation of `uncertain` submissions.
6. Cross-firm 404 isolation across all routers & Alembic chain check
   (`c9f3a6d4e204 -> b8e4c1a7f302`).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.db import session as db_session
from app.main import create_app
from app.models.documents import PrivateDocument, PrivateDocumentVersion
from app.models.durable import DurableTask
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Fact, Inquiry
from app.models.legal_agents import LegalTaskTypeVersion, LegalWorkOrder
from app.models.legal_agents_phases import (
    COST_LABEL_FIRM_INTERNAL,
    PHASE_TASK_TYPES,
    WEB_FINDING_PROVENANCE,
    FilingSubmission,
    WebResearchFinding,
)
from app.models.professional import LawyerProfile
from app.models.screening import ConflictScreening, SubstantiveConsent
from app.research.jurisdictions.registry import build_registry
from app.services import billing as billing_svc
from app.services import legal_agents as m8_svc
from app.services import legal_agents_phases as svc
from app.services.durable_step import hash_payload
from tests.conftest import (
    TEST_DB_URL,
    auth_headers,
    clear_screening,
    governed_publish_service,
    published_professional,
    requires_pg,
)

pytestmark = requires_pg

OPERATOR_SUB = "operator_legal_m9_m10"
DEFAULT_MODES: dict[str, str] = {
    "service_query": "human_required",
    "research_request": "human_required",
    "review_request": "human_required",
    "proposal": "prohibited",
}


@pytest_asyncio.fixture
async def client(session: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("OPERATOR_SUBJECTS", OPERATOR_SUB)
    monkeypatch.setenv("ENVIRONMENT", "development")
    get_settings.cache_clear()

    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override() -> Any:
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    await engine.dispose()
    get_settings.cache_clear()


async def _create_client_matter(
    session: Any,
    *,
    facts: dict[str, str] | None = None,
    topic: str = "Commercial dispute & regulatory review",
) -> tuple[User, Inquiry, dict[str, Fact]]:
    client_user = User(auth_subject="client_" + uuid.uuid4().hex, display_name="Client Jordan")
    session.add(client_user)
    await session.flush()
    matter = Inquiry(owner_user_id=client_user.id, topic=topic, jurisdiction="uk")
    session.add(matter)
    await session.flush()
    fact_map: dict[str, Fact] = {}
    for k, v in (facts or {"jurisdiction": "uk", "contract_value": "75000"}).items():
        f = Fact(
            inquiry_id=matter.id,
            key=k,
            value=v,
            origin="user_assertion",
            confirmation_state="confirmed",
            version=1,
        )
        session.add(f)
        await session.flush()
        fact_map[k] = f
    await session.commit()
    return client_user, matter, fact_map


async def _grant_screening_and_consent(
    session: Any,
    *,
    matter: Inquiry,
    client_user: User,
    recipient_agent: AgentIdentity,
    fact_keys: list[str] | None = None,
    file_ids: list[str] | None = None,
    files_allowed: bool = True,
) -> tuple[ConflictScreening, SubstantiveConsent]:
    scr = await clear_screening(
        session,
        matter_id=matter.id,
        owner_user_id=client_user.id,
        recipient_agent_id=recipient_agent.id,
    )
    scr.files_allowed = files_allowed
    await session.flush()
    now = datetime.now(UTC)
    fk = list(fact_keys if fact_keys is not None else ["jurisdiction", "contract_value"])
    fi = list(file_ids or [])
    pkg_hash = hash_payload(
        {"matter_id": matter.id, "fact_keys": sorted(fk), "file_ids": sorted(fi)}
    )
    consent = SubstantiveConsent(
        matter_id=matter.id,
        owner_user_id=client_user.id,
        recipient_agent_id=recipient_agent.id,
        screening_id=scr.id,
        screening_revision=scr.revision,
        purpose="legal_work",
        permitted_fields=["facts", "documents"],
        fact_keys=fk,
        file_ids=fi,
        excerpt_ids=[],
        package_hash=pkg_hash,
        package_revision=1,
        reply_scope=None,
        expires_at=now + timedelta(days=30),
        consent_hash=hash_payload({"pkg": pkg_hash, "scr": scr.id}),
    )
    session.add(consent)
    await session.commit()
    return scr, consent


async def _create_document(
    session: Any,
    *,
    owner_user_id: str,
    matter_id: str,
    doc_state: str = "ready",
) -> tuple[PrivateDocument, PrivateDocumentVersion]:
    doc = PrivateDocument(owner_user_id=owner_user_id, matter_id=matter_id, state="active")
    session.add(doc)
    await session.flush()
    sha = hashlib.sha256(f"doc-{doc.id}".encode()).hexdigest()
    ver = PrivateDocumentVersion(
        owner_user_id=owner_user_id,
        matter_id=matter_id,
        document_id=doc.id,
        sha256=sha,
        state=doc_state,
        retention_state="retained",
    )
    session.add(ver)
    await session.commit()
    return doc, ver


async def _setup_firm_with_enabled_tasks(
    session: Any,
    *,
    task_types: tuple[str, ...],
    action_modes: dict[str, str] | None = None,
    jurisdiction: str = "uk",
) -> tuple[User, AgentIdentity, LawyerProfile]:
    lawyer, prof_agent, profile, _ = await published_professional(
        session,
        action_modes=action_modes or DEFAULT_MODES,
        jurisdictions=(jurisdiction,),
    )
    cap, _ = await svc.ensure_phase_catalogue_seeded(session)
    for tt in task_types:
        await svc.enable_phase_task_type_scope(
            session,
            task_type=tt,
            capability_version_id=cap.id,
            jurisdiction=jurisdiction,
            source_scope="official",
            operator_subject=OPERATOR_SUB,
            evaluation_evidence_refs=["LA-suite-verified-2026-11-21"],
        )
    await m8_svc.provision_legal_agents(
        session, profile_id=profile.id, actor_user_id=lawyer.id, capability_version_id=cap.id
    )
    await svc.provision_phase_legal_agents(
        session, profile_id=profile.id, actor_user_id=lawyer.id, capability_version_id=cap.id
    )
    await session.commit()
    return lawyer, prof_agent, profile


async def _create_accepted_quote_with_invoice(
    session: Any,
    *,
    lawyer: User,
    prof_agent: AgentIdentity,
    client_user: User,
    matter: Inquiry,
    total_minor: int = 50000,
) -> tuple[str, str]:
    await billing_svc.upsert_billing_settings(
        session,
        agent_id=prof_agent.id,
        user_id=lawyer.id,
        enabled=True,
        payment_step="manual",
        payment_instructions="Wire transfer to firm client account",
        default_terms="Fixed fee for scoped legal review",
        default_cancellation_terms="Cancel before work starts",
        default_due_days=14,
    )
    quote, _ = await billing_svc.create_quote(
        session,
        user_id=lawyer.id,
        matter_id=matter.id,
        payee_agent_id=prof_agent.id,
        quoted_work_title="Contract review & research plan",
        quoted_work_description="Fixed fee for multi-step legal work plan",
        inclusions=["Contract review", "Follow-up research"],
        exclusions=["Litigation"],
        total_minor=total_minor,
        currency="USD",
        tax_lines=[],
        terms="Fixed fee payable before work starts",
        cancellation_terms="Cancel prior to start",
        payment_due_days=14,
        expires_at=datetime.now(UTC) + timedelta(days=7),
        operation_id="q-create-" + uuid.uuid4().hex[:8],
    )
    quote, _ = await billing_svc.approve_quote(
        session,
        quote_id=quote.id,
        user_id=lawyer.id,
        expected_revision=quote.current_revision,
        expected_quote_hash=quote.current_hash,
        operation_id="q-approve-" + uuid.uuid4().hex[:8],
        send_immediately=True,
    )
    quote, _, invoice = await billing_svc.accept_quote(
        session,
        quote_id=quote.id,
        user_id=client_user.id,
        expected_revision=quote.current_revision,
        expected_quote_hash=quote.current_hash,
        operation_id="q-accept-" + uuid.uuid4().hex[:8],
    )
    await session.commit()
    return quote.id, invoice.id


# ===========================================================================
# 1. WORK PLANS & INTERNAL COST ESTIMATES
# ===========================================================================


@pytest.mark.asyncio
async def test_work_plan_estimates_dependencies_invalidation_and_payment_gate(
    session: Any, client: AsyncClient
) -> None:
    lawyer, prof_agent, profile = await _setup_firm_with_enabled_tasks(
        session,
        task_types=("contract_review", "legal_research", "citation_check"),
    )
    other_lawyer, _, _ = await _setup_firm_with_enabled_tasks(
        session, task_types=("contract_review",)
    )
    client_user, matter, fact_map = await _create_client_matter(session)
    await _grant_screening_and_consent(
        session, matter=matter, client_user=client_user, recipient_agent=prof_agent
    )
    quote_id, invoice_id = await _create_accepted_quote_with_invoice(
        session,
        lawyer=lawyer,
        prof_agent=prof_agent,
        client_user=client_user,
        matter=matter,
    )

    # Create a 3-step plan with payment gate AND quoted_step_count=2 (Step 3 exceeds quote).
    create_res = await client.post(
        "/v1/legal-work-plans",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "profile_id": profile.id,
            "matter_id": matter.id,
            "title": "Commercial Contract Review -> Research -> Citation Check",
            "jurisdiction": "uk",
            "represented_party": "Client Jordan",
            "currency": "USD",
            "requires_payment_before_start": True,
            "quote_id": quote_id,
            "invoice_id": invoice_id,
            "quoted_step_count": 2,
            "steps": [
                {
                    "task_type": "contract_review",
                    "instruction": "Review main supplier agreement obligations.",
                    "desired_output": "clause_matrix",
                    "input_scope_refs": {"fact_keys": ["jurisdiction", "contract_value"]},
                },
                {
                    "task_type": "legal_research",
                    "instruction": "Research remedies based on step 1 work product.",
                    "desired_output": "legal_memo",
                    "depends_on_step_orders": [1],
                    "input_scope_refs": {"fact_keys": ["jurisdiction"]},
                },
                {
                    "task_type": "citation_check",
                    "instruction": "Check citations on final memo.",
                    "desired_output": "citation_report",
                    "depends_on_step_orders": [2],
                    "input_scope_refs": {"fact_keys": ["jurisdiction"]},
                },
            ],
        },
    )
    assert create_res.status_code == 201, create_res.text
    plan = create_res.json()
    assert plan["cost_label"] == COST_LABEL_FIRM_INTERNAL
    assert plan["is_client_price"] is False
    assert plan["grants_authority"] is False
    assert plan["readable_by_legal_agents"] is False
    assert isinstance(plan["estimated_cost_minor"], int) and plan["estimated_cost_minor"] > 0
    assert plan["estimated_duration_seconds"] > 0
    assert len(plan["steps"]) == 3
    step1, step2, step3 = plan["steps"]
    assert step2["depends_on_step_ids"] == [step1["id"]]
    assert step3["depends_on_step_ids"] == [step2["id"]]

    # Cross-firm and client read isolation -> 404 (no enumeration).
    for outsider in (other_lawyer, client_user):
        r404 = await client.get(
            f"/v1/legal-work-plans/{plan['id']}", headers=auth_headers(outsider.auth_subject)
        )
        assert r404.status_code == 404

    # Billing estimate endpoint exposes internal cost without creating/sending a quote.
    est_res = await client.get(
        f"/v1/legal-work-plans/{plan['id']}/billing-estimate",
        headers=auth_headers(lawyer.auth_subject),
    )
    assert est_res.status_code == 200
    est = est_res.json()
    assert est["cost_label"] == COST_LABEL_FIRM_INTERNAL
    assert est["is_client_price"] is False
    assert est["creates_or_sends_quote"] is False
    assert est["estimated_cost_minor"] == plan["estimated_cost_minor"]

    # Legal agent cannot start a work plan step (403).
    la_block = await client.post(
        f"/v1/legal-work-plans/{plan['id']}/steps/{step1['id']}/start",
        headers=auth_headers(lawyer.auth_subject),
        json={"idempotency_key": "la-start-1", "caller_is_legal_agent": True},
    )
    assert la_block.status_code == 403

    # Payment gate: unpaid invoice MUST hold step 1 with 409 payment_required.
    unpaid_res = await client.post(
        f"/v1/legal-work-plans/{plan['id']}/steps/{step1['id']}/start",
        headers=auth_headers(lawyer.auth_subject),
        json={"idempotency_key": "plan-step-1"},
    )
    assert unpaid_res.status_code == 409
    assert unpaid_res.json()["code"] == "payment_required"

    # Confirm payment on invoice via billing service -> step 1 can now start!
    await billing_svc.confirm_payment(
        session,
        invoice_id=invoice_id,
        user_id=lawyer.id,
        amount_minor=50000,
        currency="USD",
        payment_reference="WIRE-1001",
        operation_id="pay-confirm-" + uuid.uuid4().hex[:8],
    )
    await session.commit()

    start1 = await client.post(
        f"/v1/legal-work-plans/{plan['id']}/steps/{step1['id']}/start",
        headers=auth_headers(lawyer.auth_subject),
        json={"idempotency_key": "plan-step-1"},
    )
    assert start1.status_code == 200, start1.text
    wo1_id = start1.json()["work_order_id"]

    # Step 2 CANNOT start while step 1 work product is missing.
    dep_missing = await client.post(
        f"/v1/legal-work-plans/{plan['id']}/steps/{step2['id']}/start",
        headers=auth_headers(lawyer.auth_subject),
        json={"idempotency_key": "plan-step-2"},
    )
    assert dep_missing.status_code == 409
    assert dep_missing.json()["code"] == "dependency_not_satisfied"

    # Complete step 1 with status="partial" -> Step 2 STILL refused!
    comp_partial = await client.post(
        f"/v1/legal-work-orders/{wo1_id}/complete",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "status": "partial",
            "body": {"summary": "Partial review only"},
            "validation_results": {"passed": True},
        },
    )
    assert comp_partial.status_code == 200
    dep_partial = await client.post(
        f"/v1/legal-work-plans/{plan['id']}/steps/{step2['id']}/start",
        headers=auth_headers(lawyer.auth_subject),
        json={"idempotency_key": "plan-step-2-partial"},
    )
    assert dep_partial.status_code == 409
    assert dep_partial.json()["code"] == "dependency_not_satisfied"

    # Complete step 1 with status="complete" & passed validation -> Step 2 succeeds!
    comp_ok = await client.post(
        f"/v1/legal-work-orders/{wo1_id}/complete",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "status": "complete",
            "body": {"summary": "Full clause matrix"},
            "validation_results": {"passed": True},
        },
    )
    assert comp_ok.status_code == 200
    wp1_id = comp_ok.json()["work_product"]["id"]

    start2 = await client.post(
        f"/v1/legal-work-plans/{plan['id']}/steps/{step2['id']}/start",
        headers=auth_headers(lawyer.auth_subject),
        json={"idempotency_key": "plan-step-2-ok"},
    )
    assert start2.status_code == 200, start2.text
    wo2_id = start2.json()["work_order_id"]
    wo2 = await session.get(LegalWorkOrder, wo2_id, populate_existing=True)
    assert wo2 is not None
    # Step 1 work product was passed to Step 2 by reference in its resolved manifest.
    manifest_wp_ids = [w["work_product_id"] for w in wo2.resolved_manifest["work_products"]]
    assert wp1_id in manifest_wp_ids

    # Complete step 2, then attempt step 3 -> refused because quoted_step_count == 2!
    comp2 = await client.post(
        f"/v1/legal-work-orders/{wo2_id}/complete",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "status": "complete",
            "body": {"memo": "Completed research"},
            "validation_results": {"passed": True},
        },
    )
    assert comp2.status_code == 200
    over_scope = await client.post(
        f"/v1/legal-work-plans/{plan['id']}/steps/{step3['id']}/start",
        headers=auth_headers(lawyer.auth_subject),
        json={"idempotency_key": "plan-step-3"},
    )
    assert over_scope.status_code == 409
    assert over_scope.json()["code"] == "scope_exceeds_quote"

    # Test invalidation propagation on a second plan: mutate confirmed fact after step 1 completes.
    plan2_res = await client.post(
        "/v1/legal-work-plans",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "profile_id": profile.id,
            "matter_id": matter.id,
            "title": "Invalidation test plan",
            "jurisdiction": "uk",
            "represented_party": "Client Jordan",
            "steps": [
                {
                    "task_type": "contract_review",
                    "instruction": "Review obligations.",
                    "desired_output": "clause_matrix",
                    "input_scope_refs": {"fact_keys": ["contract_value"]},
                },
                {
                    "task_type": "legal_research",
                    "instruction": "Research remedies.",
                    "desired_output": "memo",
                    "depends_on_step_orders": [1],
                    "input_scope_refs": {"fact_keys": ["jurisdiction"]},
                },
            ],
        },
    )
    assert plan2_res.status_code == 201
    p2 = plan2_res.json()
    p2_s1, p2_s2 = p2["steps"]
    p2_start1 = await client.post(
        f"/v1/legal-work-plans/{p2['id']}/steps/{p2_s1['id']}/start",
        headers=auth_headers(lawyer.auth_subject),
        json={"idempotency_key": "p2-s1"},
    )
    assert p2_start1.status_code == 200
    p2_wo1_id = p2_start1.json()["work_order_id"]
    p2_comp1 = await client.post(
        f"/v1/legal-work-orders/{p2_wo1_id}/complete",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "status": "complete",
            "body": {"summary": "Valid before fact change"},
            "validation_results": {"passed": True},
        },
    )
    assert p2_comp1.status_code == 200

    # Mutate confirmed fact -> step 1's work product becomes stale/invalidated live!
    f_val = await session.get(Fact, fact_map["contract_value"].id, populate_existing=True)
    assert f_val is not None
    f_val.value = "99000"
    f_val.version += 1
    await session.commit()

    p2_start2 = await client.post(
        f"/v1/legal-work-plans/{p2['id']}/steps/{p2_s2['id']}/start",
        headers=auth_headers(lawyer.auth_subject),
        json={"idempotency_key": "p2-s2"},
    )
    assert p2_start2.status_code == 409
    assert p2_start2.json()["code"] == "dependency_not_satisfied"

    # Pause & cancel plan.
    pause_res = await client.post(
        f"/v1/legal-work-plans/{p2['id']}/pause",
        headers=auth_headers(lawyer.auth_subject),
        json={"reason": "client_requested_hold"},
    )
    assert pause_res.status_code == 200
    assert pause_res.json()["status"] == "paused"

    cancel_res = await client.post(
        f"/v1/legal-work-plans/{p2['id']}/cancel",
        headers=auth_headers(lawyer.auth_subject),
        json={"reason": "matter_settled"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"


# ===========================================================================
# 2. M9 BULK REVIEW
# ===========================================================================


@pytest.mark.asyncio
async def test_bulk_review_screening_staged_budget_coverage_and_conclusion_gate(
    session: Any, client: AsyncClient
) -> None:
    lawyer, prof_agent, profile = await _setup_firm_with_enabled_tasks(
        session, task_types=("bulk_review",)
    )
    other_lawyer, _, _ = await _setup_firm_with_enabled_tasks(
        session, task_types=("bulk_review",)
    )
    client_user, matter_a, _ = await _create_client_matter(session)
    client_b, matter_b, _ = await _create_client_matter(session)

    doc1, _ = await _create_document(session, owner_user_id=client_user.id, matter_id=matter_a.id)
    doc2, _ = await _create_document(session, owner_user_id=client_user.id, matter_id=matter_a.id)
    doc_unconsented, _ = await _create_document(
        session, owner_user_id=client_user.id, matter_id=matter_a.id
    )
    doc_unready, _ = await _create_document(
        session, owner_user_id=client_user.id, matter_id=matter_a.id, doc_state="uploaded"
    )
    doc_other_matter, _ = await _create_document(
        session, owner_user_id=client_b.id, matter_id=matter_b.id
    )

    await _grant_screening_and_consent(
        session,
        matter=matter_a,
        client_user=client_user,
        recipient_agent=prof_agent,
        file_ids=[doc1.id, doc2.id],
    )

    # Reject cross-matter document (403).
    r_cross = await client.post(
        "/v1/legal-bulk-reviews",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "profile_id": profile.id,
            "matter_id": matter_a.id,
            "title": "Bad cross-matter set",
            "document_ids": [doc1.id, doc_other_matter.id],
        },
    )
    assert r_cross.status_code == 403
    assert r_cross.json()["code"] == "cross_matter_access_denied"

    # Reject unready upload (403).
    r_unready = await client.post(
        "/v1/legal-bulk-reviews",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "profile_id": profile.id,
            "matter_id": matter_a.id,
            "title": "Bad unready set",
            "document_ids": [doc1.id, doc_unready.id],
        },
    )
    assert r_unready.status_code == 403
    assert r_unready.json()["code"] == "unscreened_upload_denied"

    # Reject document outside substantive consent (403).
    r_uncons = await client.post(
        "/v1/legal-bulk-reviews",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "profile_id": profile.id,
            "matter_id": matter_a.id,
            "title": "Bad unconsented set",
            "document_ids": [doc1.id, doc_unconsented.id],
        },
    )
    assert r_uncons.status_code == 403
    assert r_uncons.json()["code"] == "authority_missing"

    # Valid 2-stage bulk review set over doc1 + doc2.
    create_res = await client.post(
        "/v1/legal-bulk-reviews",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "profile_id": profile.id,
            "matter_id": matter_a.id,
            "title": "Vendor MSA Bulk Review",
            "document_ids": [doc1.id, doc2.id],
            "total_stages": 2,
            "stage_budget_minor": 1500,
        },
    )
    assert create_res.status_code == 201, create_res.text
    bset = create_res.json()
    assert bset["total_documents"] == 2
    assert bset["total_stages"] == 2
    assert bset["approved_stages"] == 0
    assert bset["conclusion_allowed"] is False
    assert bset["cost_label"] == COST_LABEL_FIRM_INTERNAL
    assert bset["max_delegation_depth"] == 0
    docs_by_stage = {d["stage_number"]: d["document_id"] for d in bset["documents"]}
    stage1_doc = docs_by_stage[1]
    stage2_doc = docs_by_stage[2]

    # Cross-firm & client 404 isolation.
    for outsider in (other_lawyer, client_user):
        r404 = await client.get(
            f"/v1/legal-bulk-reviews/{bset['id']}",
            headers=auth_headers(outsider.auth_subject),
        )
        assert r404.status_code == 404

    # Coverage update before Stage 1 approval -> refused 409 stage_approval_required.
    unapproved = await client.post(
        f"/v1/legal-bulk-reviews/{bset['id']}/documents/{stage1_doc}/coverage",
        headers=auth_headers(lawyer.auth_subject),
        json={"coverage_status": "read"},
    )
    assert unapproved.status_code == 409
    assert unapproved.json()["code"] == "stage_approval_required"

    # Approve Stage 1 -> doc in Stage 1 succeeds, doc in Stage 2 still blocked!
    ap1 = await client.post(
        f"/v1/legal-bulk-reviews/{bset['id']}/approve-stage",
        headers=auth_headers(lawyer.auth_subject),
        json={"stages_to_approve": 1},
    )
    assert ap1.status_code == 200
    assert ap1.json()["approved_stages"] == 1

    cov1 = await client.post(
        f"/v1/legal-bulk-reviews/{bset['id']}/documents/{stage1_doc}/coverage",
        headers=auth_headers(lawyer.auth_subject),
        json={"coverage_status": "read", "findings_summary": {"indemnity_cap": "12 months"}},
    )
    assert cov1.status_code == 200
    assert cov1.json()["bulk_review_set"]["conclusion_allowed"] is False

    stage2_blocked = await client.post(
        f"/v1/legal-bulk-reviews/{bset['id']}/documents/{stage2_doc}/coverage",
        headers=auth_headers(lawyer.auth_subject),
        json={"coverage_status": "read"},
    )
    assert stage2_blocked.status_code == 409
    assert stage2_blocked.json()["code"] == "stage_approval_required"

    # Attempt set-level conclusion while doc2 is unread -> refused!
    conc_unread = await client.post(
        f"/v1/legal-bulk-reviews/{bset['id']}/conclude",
        headers=auth_headers(lawyer.auth_subject),
        json={"conclusion": "All contracts clean"},
    )
    assert conc_unread.status_code == 409
    assert conc_unread.json()["code"] == "partial_coverage_conclusion_forbidden"

    # Approve Stage 2, test partial & failed still block set-level conclusion.
    ap2 = await client.post(
        f"/v1/legal-bulk-reviews/{bset['id']}/approve-stage",
        headers=auth_headers(lawyer.auth_subject),
        json={"stages_to_approve": 1},
    )
    assert ap2.status_code == 200
    assert ap2.json()["approved_stages"] == 2

    for bad_status in ("partial", "failed"):
        c_bad = await client.post(
            f"/v1/legal-bulk-reviews/{bset['id']}/documents/{stage2_doc}/coverage",
            headers=auth_headers(lawyer.auth_subject),
            json={"coverage_status": bad_status, "failure_reason": "ocr_incomplete"},
        )
        assert c_bad.status_code == 200
        assert c_bad.json()["bulk_review_set"]["conclusion_allowed"] is False
        r_conc = await client.post(
            f"/v1/legal-bulk-reviews/{bset['id']}/conclude",
            headers=auth_headers(lawyer.auth_subject),
            json={"conclusion": "Premature conclusion"},
        )
        assert r_conc.status_code == 409
        assert r_conc.json()["code"] == "partial_coverage_conclusion_forbidden"

    # Mark stage2_doc as read -> 100% read -> conclusion_allowed is True and conclusion succeeds!
    cov2 = await client.post(
        f"/v1/legal-bulk-reviews/{bset['id']}/documents/{stage2_doc}/coverage",
        headers=auth_headers(lawyer.auth_subject),
        json={"coverage_status": "read", "findings_summary": {"indemnity_cap": "24 months"}},
    )
    assert cov2.status_code == 200
    assert cov2.json()["bulk_review_set"]["conclusion_allowed"] is True

    conc_ok = await client.post(
        f"/v1/legal-bulk-reviews/{bset['id']}/conclude",
        headers=auth_headers(lawyer.auth_subject),
        json={"conclusion": "Reviewed 2/2 documents; caps range 12-24 months."},
    )
    assert conc_ok.status_code == 200
    assert conc_ok.json()["status"] == "completed"

    # Sampled set NEVER permits a whole-set conclusion even when sampled docs are read.
    sampled_res = await client.post(
        "/v1/legal-bulk-reviews",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "profile_id": profile.id,
            "matter_id": matter_a.id,
            "title": "Sampled Review",
            "document_ids": [doc1.id],
            "is_sampled": True,
            "sampling_label": "10% stratified sample",
        },
    )
    assert sampled_res.status_code == 201
    s_id = sampled_res.json()["id"]
    await client.post(
        f"/v1/legal-bulk-reviews/{s_id}/approve-stage",
        headers=auth_headers(lawyer.auth_subject),
        json={"stages_to_approve": 1},
    )
    await client.post(
        f"/v1/legal-bulk-reviews/{s_id}/documents/{doc1.id}/coverage",
        headers=auth_headers(lawyer.auth_subject),
        json={"coverage_status": "read"},
    )
    conc_sampled = await client.post(
        f"/v1/legal-bulk-reviews/{s_id}/conclude",
        headers=auth_headers(lawyer.auth_subject),
        json={"conclusion": "Whole set conclusion from sample"},
    )
    assert conc_sampled.status_code == 409
    assert conc_sampled.json()["code"] == "partial_coverage_conclusion_forbidden"


# ===========================================================================
# 3. M9 OPEN-WEB RESEARCH
# ===========================================================================


@pytest.mark.asyncio
async def test_open_web_research_minimization_url_rejection_provenance_and_verification(
    session: Any, client: AsyncClient
) -> None:
    lawyer, prof_agent, profile = await _setup_firm_with_enabled_tasks(
        session, task_types=("web_research",)
    )
    other_lawyer, _, _ = await _setup_firm_with_enabled_tasks(
        session, task_types=("web_research",)
    )
    client_user, matter, _ = await _create_client_matter(session)
    await _grant_screening_and_consent(
        session, matter=matter, client_user=client_user, recipient_agent=prof_agent
    )

    wo, _ = await svc.submit_any_legal_work_order(
        session,
        profile_id=profile.id,
        actor_user_id=lawyer.id,
        matter_id=matter.id,
        task_type="web_research",
        instruction="Locate EU GDPR right to erasure official guidance.",
        represented_party="Acme Holdings Ltd",
        jurisdiction="uk",
        relevant_dates={},
        desired_output="web_findings",
        input_scope_refs={"fact_keys": ["jurisdiction"]},
        idempotency_key="web-wo-1",
    )
    await session.commit()

    # Reject URL extracted from an untrusted document (403).
    bad_src = await client.post(
        "/v1/legal-web-research/execute",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "work_order_id": wo.id,
            "query": "GDPR Article 17 right to erasure",
            "supplied_urls": [
                {
                    "url": "https://example.org/untrusted-doc-link",
                    "url_source": "document",
                }
            ],
        },
    )
    assert bad_src.status_code == 403
    assert bad_src.json()["code"] == "untrusted_url_source_forbidden"

    # Reject loopback / private / metadata / credential URLs (403).
    for bad_url in (
        "http://127.0.0.1:8080/admin",
        "http://169.254.169.254/latest/meta-data/",
        "https://user:secret@example.org/doc",
        "http://internal.service.local/api",
    ):
        r_priv = await client.post(
            "/v1/legal-web-research/execute",
            headers=auth_headers(lawyer.auth_subject),
            json={
                "work_order_id": wo.id,
                "query": "GDPR Article 17 right to erasure",
                "supplied_urls": [{"url": bad_url, "url_source": "firm_member"}],
            },
        )
        assert r_priv.status_code == 403

    # Execute through JurisdictionRegistry with test HTTP transport returning an EUR-Lex hit
    # AND verify query minimization strips client PII & represented party before outbound call!
    captured_queries: list[str] = []

    def _eurlex_handler(request: httpx.Request) -> httpx.Response:
        captured_queries.append(str(request.url))
        sparql_payload = {
            "results": {
                "bindings": [
                    {
                        "work": {"value": "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32016R0679"},
                        "celex": {"value": "32016R0679"},
                        "title": {
                            "value": "Regulation (EU) 2016/679 General Data Protection Regulation"
                        },
                        "date": {"value": "2016-04-27"},
                    }
                ]
            }
        }
        return httpx.Response(200, content=json.dumps(sparql_payload).encode("utf-8"))

    test_settings = Settings(
        eu_us_legal_adapters_enabled=True,
        web_grounding_enabled=False,
    )
    registry = build_registry(
        test_settings,
        eurlex_transport=httpx.MockTransport(_eurlex_handler),
    )

    res = await svc.execute_web_research(
        session,
        work_order_id=wo.id,
        actor_user_id=lawyer.id,
        query=(
            "My client John Doe at john.doe@example.com from Acme Holdings Ltd "
            "paid $50000 and asks about GDPR Article 17 data erasure rights"
        ),
        jurisdictions=["EU"],
        supplied_urls=[
            {
                "url": "https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/",
                "url_source": "firm_member",
                "title": "ICO UK GDPR Guidance",
                "snippet": "ICO guidance on right to erasure under UK GDPR.",
            }
        ],
        registry=registry,
    )
    await session.commit()

    assert "john.doe@example.com" not in res["minimized_query"].lower()
    assert "acme holdings" not in res["minimized_query"].lower()
    assert "john doe" not in res["minimized_query"].lower()
    assert "50000" not in res["minimized_query"]
    assert captured_queries, "Expected EUR-Lex search adapter to be invoked"
    assert "john.doe" not in captured_queries[0].lower()
    assert "acme" not in captured_queries[0].lower()

    findings: list[WebResearchFinding] = res["findings"]
    assert len(findings) >= 2
    sources = {f.url_source for f in findings}
    assert sources == {"search_adapter", "firm_member"}
    for f in findings:
        assert f.provenance_class == WEB_FINDING_PROVENANCE
        assert f.is_official_authority is False
        assert f.corpus_identifier is None
        assert f.requires_exact_human_review is True
        assert f.retrieved_at is not None
        assert len(f.content_sha256) == 64

    finding_id = findings[0].id
    # Cross-firm & client 404 isolation.
    for outsider in (other_lawyer, client_user):
        r404 = await client.get(
            f"/v1/legal-web-research/findings/{finding_id}",
            headers=auth_headers(outsider.auth_subject),
        )
        assert r404.status_code == 404

    # Professional verification preserves untrusted provenance & exact human review requirement.
    ver_res = await client.post(
        f"/v1/legal-web-research/findings/{finding_id}/verify",
        headers=auth_headers(lawyer.auth_subject),
        json={"verification_notes": "Confirmed URL matches official EUR-Lex text as of today."},
    )
    assert ver_res.status_code == 200, ver_res.text
    verified = ver_res.json()
    assert verified["verified_by_professional_id"] == lawyer.id
    assert verified["verified_at"] is not None
    assert verified["provenance_class"] == WEB_FINDING_PROVENANCE
    assert verified["is_official_authority"] is False
    assert verified["corpus_identifier"] is None
    assert verified["requires_exact_human_review"] is True


# ===========================================================================
# 4. M10 NEGOTIATION SUPPORT
# ===========================================================================


@pytest.mark.asyncio
async def test_negotiation_authority_legal_agent_block_policy_channel_and_binding_approvals(
    session: Any, client: AsyncClient
) -> None:
    # Start with default action modes (NO `negotiate` rule -> defaults to prohibited!).
    lawyer, prof_agent, profile = await _setup_firm_with_enabled_tasks(
        session,
        task_types=("negotiation_support",),
        action_modes=dict(DEFAULT_MODES),
    )
    other_lawyer, _, _ = await _setup_firm_with_enabled_tasks(
        session, task_types=("negotiation_support",)
    )
    client_user, matter, _ = await _create_client_matter(session)

    # Create draft NegotiationAuthority.
    auth_res = await client.post(
        "/v1/negotiations/authorities",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "profile_id": profile.id,
            "matter_id": matter.id,
            "engagement_reference": "ENG-2026-0042",
            "counterparty_name": "Northwind Logistics PLC",
            "approved_channel": "counsel-email:legal@northwind.example",
            "objectives": ["Recover unpaid invoice balance", "Avoid court litigation"],
            "limits": {"min_settlement_minor": 4000000, "currency": "USD"},
            "allowed_concessions": ["Up to 30-day installment schedule"],
            "excluded_terms": ["Mutual IP assignment", "Admission of liability"],
            "expires_at": (datetime.now(UTC) + timedelta(days=14)).isoformat(),
        },
    )
    assert auth_res.status_code == 201, auth_res.text
    auth_data = auth_res.json()
    assert auth_data["status"] == "draft"
    assert auth_data["client_approved_hash"] is None

    # Cross-firm 404 isolation; matter client CAN read their own authority.
    assert (
        await client.get(
            f"/v1/negotiations/authorities/{auth_data['id']}",
            headers=auth_headers(other_lawyer.auth_subject),
        )
    ).status_code == 404
    assert (
        await client.get(
            f"/v1/negotiations/authorities/{auth_data['id']}",
            headers=auth_headers(client_user.auth_subject),
        )
    ).status_code == 200

    # Drafting a position BEFORE client approves authority -> refused 403.
    pre_draft = await client.post(
        f"/v1/negotiations/authorities/{auth_data['id']}/positions",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "position_kind": "settlement_offer",
            "summary": "Initial settlement proposal",
            "terms_body": {"settlement_minor": 4500000},
            "is_binding_or_settlement": True,
        },
    )
    assert pre_draft.status_code == 403
    assert pre_draft.json()["code"] == "negotiation_authority_inactive"

    # Client approval with wrong hash -> 409; with exact hash -> active.
    bad_hash = await client.post(
        f"/v1/negotiations/authorities/{auth_data['id']}/client-approve",
        headers=auth_headers(client_user.auth_subject),
        json={"expected_authority_hash": "0" * 64},
    )
    assert bad_hash.status_code == 409

    approve_auth = await client.post(
        f"/v1/negotiations/authorities/{auth_data['id']}/client-approve",
        headers=auth_headers(client_user.auth_subject),
        json={"expected_authority_hash": auth_data["authority_hash"]},
    )
    assert approve_auth.status_code == 200
    assert approve_auth.json()["status"] == "active"

    # Binding/settlement position CANNOT be automatic (403).
    bad_auto = await client.post(
        f"/v1/negotiations/authorities/{auth_data['id']}/positions",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "position_kind": "settlement_offer",
            "summary": "Attempt automatic settlement",
            "terms_body": {"settlement_minor": 4500000},
            "is_binding_or_settlement": True,
            "action_mode": "automatic",
        },
    )
    assert bad_auto.status_code == 403
    assert bad_auto.json()["code"] == "binding_position_requires_human"

    # Legal agent drafts settlement position (human_required, external_contact_blocked=True).
    draft_res = await client.post(
        f"/v1/negotiations/authorities/{auth_data['id']}/positions",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "position_kind": "settlement_offer",
            "summary": "Offer to settle for $45,000 payable in 14 days",
            "terms_body": {"settlement_minor": 4500000, "currency": "USD", "days": 14},
            "is_binding_or_settlement": True,
        },
    )
    assert draft_res.status_code == 201, draft_res.text
    pos = draft_res.json()
    assert pos["action_mode"] == "human_required"
    assert pos["is_binding_or_settlement"] is True
    assert pos["external_contact_blocked"] is True
    assert pos["channel_approved"] is True

    # Legal agent attempting external dispatch -> strictly blocked 403!
    la_dispatch = await client.post(
        f"/v1/negotiations/positions/{pos['id']}/dispatch",
        headers=auth_headers(lawyer.auth_subject),
        json={"actor_type": "legal_agent"},
    )
    assert la_dispatch.status_code == 403

    # Dispatch while `negotiate` policy is missing (defaults to prohibited!) -> 403.
    policy_blocked = await client.post(
        f"/v1/negotiations/positions/{pos['id']}/dispatch",
        headers=auth_headers(lawyer.auth_subject),
        json={"actor_type": "professional_human"},
    )
    assert policy_blocked.status_code == 403
    assert policy_blocked.json()["code"] == "negotiation_policy_prohibited"

    # Publish policy explicitly enabling `proposal` (negotiation) as `human_required`.
    await governed_publish_service(
        session,
        profile_id=profile.id,
        user_id=lawyer.id,
        mode_overrides={**DEFAULT_MODES, "proposal": "human_required"},
        scope_override={"jurisdictions": ["uk"]},
    )
    await session.commit()

    # Dispatch on unapproved channel -> 403 channel_not_approved.
    bad_ch = await client.post(
        f"/v1/negotiations/positions/{pos['id']}/dispatch",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "actor_type": "professional_human",
            "channel": "unapproved-personal-chat@rogue.example",
        },
    )
    assert bad_ch.status_code == 403
    assert bad_ch.json()["code"] == "channel_not_approved"

    # Professional approves exact terms, but client has NOT approved -> STILL refused 409!
    prof_ap = await client.post(
        f"/v1/negotiations/positions/{pos['id']}/professional-approve",
        headers=auth_headers(lawyer.auth_subject),
        json={"expected_terms_hash": pos["terms_hash"]},
    )
    assert prof_ap.status_code == 200
    assert prof_ap.json()["status"] == "awaiting_approvals"

    missing_client_ap = await client.post(
        f"/v1/negotiations/positions/{pos['id']}/dispatch",
        headers=auth_headers(lawyer.auth_subject),
        json={"actor_type": "professional_human"},
    )
    assert missing_client_ap.status_code == 409
    assert missing_client_ap.json()["code"] == "exact_approvals_required"

    # Client approves exact terms_hash -> NOW dispatch succeeds with client-visible receipt!
    cli_ap = await client.post(
        f"/v1/negotiations/positions/{pos['id']}/client-approve",
        headers=auth_headers(client_user.auth_subject),
        json={"expected_terms_hash": pos["terms_hash"]},
    )
    assert cli_ap.status_code == 200
    assert cli_ap.json()["status"] == "approved"

    disp_ok = await client.post(
        f"/v1/negotiations/positions/{pos['id']}/dispatch",
        headers=auth_headers(lawyer.auth_subject),
        json={"actor_type": "professional_human"},
    )
    assert disp_ok.status_code == 200, disp_ok.text
    dispatched = disp_ok.json()
    assert dispatched["status"] == "dispatched"
    assert dispatched["dispatched_by_actor_type"] == "professional_human"
    assert dispatched["outbox_receipt_reference"] is not None
    assert dispatched["client_visible_receipt"] is True
    assert dispatched["external_contact_blocked"] is True


# ===========================================================================
# 5. M10 FILING PREPARATION & SUBMISSION
# ===========================================================================


@pytest.mark.asyncio
async def test_filing_package_unconfirmed_deadline_human_only_idempotency_and_reconciliation(
    session: Any, client: AsyncClient
) -> None:
    lawyer, _, profile = await _setup_firm_with_enabled_tasks(
        session, task_types=("filing_preparation",)
    )
    other_lawyer, _, other_profile = await _setup_firm_with_enabled_tasks(
        session, task_types=("filing_preparation",)
    )
    client_user, matter, _ = await _create_client_matter(session)

    # Reject float money (StrictInt enforced -> 422).
    float_fee = await client.post(
        "/v1/filings/packages",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "profile_id": profile.id,
            "matter_id": matter.id,
            "engagement_reference": "ENG-FILE-01",
            "forum": "High Court of Justice (Business & Property Courts)",
            "jurisdiction": "uk",
            "title": "Claim Form N1",
            "filing_fee_minor": 350.5,
            "filing_fee_currency": "GBP",
        },
    )
    assert float_fee.status_code == 422

    # Create FilingPackage with agent-computed deadline and court fee.
    pkg_res = await client.post(
        "/v1/filings/packages",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "profile_id": profile.id,
            "matter_id": matter.id,
            "engagement_reference": "ENG-FILE-01",
            "forum": "High Court of Justice (Business & Property Courts)",
            "jurisdiction": "uk",
            "title": "Claim Form N1 & Particulars of Claim",
            "forms_and_bundles": [
                {"form": "N1", "sha256": hashlib.sha256(b"form-n1").hexdigest()}
            ],
            "checklist": [{"item": "Statement of truth signed", "checked": True}],
            "computed_deadline_at": (datetime.now(UTC) + timedelta(days=10)).isoformat(),
            "filing_fee_minor": 45500,
            "filing_fee_currency": "GBP",
        },
    )
    assert pkg_res.status_code == 201, pkg_res.text
    pkg = pkg_res.json()
    assert pkg["deadline_status"] == "unconfirmed_candidate"
    assert pkg["professional_confirmed_forum_deadline_fees"] is False

    # Cross-firm 404 isolation.
    assert (
        await client.get(
            f"/v1/filings/packages/{pkg['id']}",
            headers=auth_headers(other_lawyer.auth_subject),
        )
    ).status_code == 404

    # Filing submission can NEVER be automatic (422) and legal agents NEVER file (403).
    auto_file = await client.post(
        f"/v1/filings/packages/{pkg['id']}/submissions",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "action_identity": "file-auto-attempt",
            "submission_channel": "verified_forum_adapter",
            "action_mode": "automatic",
        },
    )
    assert auto_file.status_code == 422
    assert auto_file.json()["code"] == "filing_always_human_required"

    la_file = await client.post(
        f"/v1/filings/packages/{pkg['id']}/submissions",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "action_identity": "file-la-attempt",
            "submission_channel": "verified_forum_adapter",
            "caller_is_legal_agent": True,
        },
    )
    assert la_file.status_code == 403

    # Gate 1: missing client authorization -> 409.
    r_no_client = await client.post(
        f"/v1/filings/packages/{pkg['id']}/submissions",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "action_identity": "file-op-1",
            "submission_channel": "verified_forum_adapter",
        },
    )
    assert r_no_client.status_code == 409
    assert r_no_client.json()["code"] == "client_authorization_required"

    # Client authorizes exact package (without fee authority yet).
    c_auth = await client.post(
        f"/v1/filings/packages/{pkg['id']}/client-authorize",
        headers=auth_headers(client_user.auth_subject),
        json={"expected_package_hash": pkg["package_hash"]},
    )
    assert c_auth.status_code == 200

    # Gate 2: missing professional approval -> 409.
    r_no_prof = await client.post(
        f"/v1/filings/packages/{pkg['id']}/submissions",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "action_identity": "file-op-1",
            "submission_channel": "verified_forum_adapter",
        },
    )
    assert r_no_prof.status_code == 409
    assert r_no_prof.json()["code"] == "professional_approval_required"

    # Gate 3: professional approves package WITHOUT confirming forum/deadline/fees -> 409.
    p_ap_unconf = await client.post(
        f"/v1/filings/packages/{pkg['id']}/professional-approve",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "expected_package_hash": pkg["package_hash"],
            "confirm_forum_deadline_fees": False,
        },
    )
    assert p_ap_unconf.status_code == 200
    assert p_ap_unconf.json()["deadline_status"] == "unconfirmed_candidate"

    r_unconf_dl = await client.post(
        f"/v1/filings/packages/{pkg['id']}/submissions",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "action_identity": "file-op-1",
            "submission_channel": "verified_forum_adapter",
        },
    )
    assert r_unconf_dl.status_code == 409
    assert r_unconf_dl.json()["code"] == "forum_deadline_fees_unconfirmed"

    # Gate 4: professional confirms forum/deadline/fees,
    # but separate fee authority is missing -> 409!
    p_ap_conf = await client.post(
        f"/v1/filings/packages/{pkg['id']}/professional-approve",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "expected_package_hash": pkg["package_hash"],
            "confirm_forum_deadline_fees": True,
        },
    )
    assert p_ap_conf.status_code == 200
    assert p_ap_conf.json()["deadline_status"] == "confirmed"
    assert p_ap_conf.json()["professional_confirmed_forum_deadline_fees"] is True

    r_no_fee_auth = await client.post(
        f"/v1/filings/packages/{pkg['id']}/submissions",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "action_identity": "file-op-1",
            "submission_channel": "verified_forum_adapter",
        },
    )
    assert r_no_fee_auth.status_code == 409
    assert r_no_fee_auth.json()["code"] == "fee_authority_required"

    # Provide separate fee payment authority and submit -> recorded as `uncertain`.
    fee_auth = await client.post(
        f"/v1/filings/packages/{pkg['id']}/client-authorize",
        headers=auth_headers(client_user.auth_subject),
        json={
            "expected_package_hash": pkg["package_hash"],
            "fee_authority_reference": "FEE-AUTH-2026-991",
        },
    )
    assert fee_auth.status_code == 200

    sub1 = await client.post(
        f"/v1/filings/packages/{pkg['id']}/submissions",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "action_identity": "file-op-1",
            "submission_channel": "verified_forum_adapter",
            "initial_status": "uncertain",
        },
    )
    assert sub1.status_code == 201, sub1.text
    s1 = sub1.json()
    assert s1["action_mode"] == "human_required"
    assert s1["status"] == "uncertain"
    assert s1["replayed"] is False

    # Idempotent retry with SAME action_identity returns existing record (NO double-filing!).
    sub_retry = await client.post(
        f"/v1/filings/packages/{pkg['id']}/submissions",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "action_identity": "file-op-1",
            "submission_channel": "verified_forum_adapter",
            "initial_status": "submitted",
        },
    )
    assert sub_retry.status_code == 201
    assert sub_retry.json()["id"] == s1["id"]
    assert sub_retry.json()["replayed"] is True
    assert sub_retry.json()["status"] == "uncertain"

    all_subs = list(
        (
            await session.execute(
                select(FilingSubmission).where(FilingSubmission.filing_package_id == pkg["id"])
            )
        ).scalars()
    )
    assert len(all_subs) == 1

    # Cross-firm collision on action_identity returns 404 (no enumeration).
    _, other_matter, _ = await _create_client_matter(session)
    other_pkg = await client.post(
        "/v1/filings/packages",
        headers=auth_headers(other_lawyer.auth_subject),
        json={
            "profile_id": other_profile.id,
            "matter_id": other_matter.id,
            "engagement_reference": "ENG-OTHER",
            "forum": "County Court",
            "jurisdiction": "uk",
            "title": "Other firm filing",
        },
    )
    assert other_pkg.status_code == 201
    cross_idem = await client.post(
        f"/v1/filings/packages/{other_pkg.json()['id']}/submissions",
        headers=auth_headers(other_lawyer.auth_subject),
        json={
            "action_identity": "file-op-1",
            "submission_channel": "verified_forum_adapter",
        },
    )
    assert cross_idem.status_code == 404

    # Reconcile uncertain submission -> confirmed with court receipt.
    rec_res = await client.post(
        f"/v1/filings/submissions/{s1['id']}/reconcile",
        headers=auth_headers(lawyer.auth_subject),
        json={
            "reconciled_status": "confirmed",
            "receipt_reference": "CE-FILE-2026-88412",
            "reconciliation_notes": "Confirmed via CE-File docket query; no resend needed.",
        },
    )
    assert rec_res.status_code == 200, rec_res.text
    rec = rec_res.json()
    assert rec["status"] == "confirmed"
    assert rec["receipt_reference"] == "CE-FILE-2026-88412"
    assert rec["reconciled_at"] is not None

    pkg_after = await client.get(
        f"/v1/filings/packages/{pkg['id']}",
        headers=auth_headers(lawyer.auth_subject),
    )
    assert pkg_after.status_code == 200
    assert pkg_after.json()["status"] == "confirmed"


# ===========================================================================
# 6. ALEMBIC CHAIN & DRAFT SEED CHECK
# ===========================================================================


@pytest.mark.asyncio
async def test_phase_task_types_seeded_as_draft_and_alembic_chains_cleanly(
    session: Any,
) -> None:
    await svc.ensure_phase_catalogue_seeded(session)
    await session.commit()

    rows = list(
        (
            await session.execute(
                select(LegalTaskTypeVersion).where(
                    LegalTaskTypeVersion.task_type.in_(PHASE_TASK_TYPES)
                )
            )
        ).scalars()
    )
    assert {r.task_type for r in rows} == set(PHASE_TASK_TYPES)
    for r in rows:
        assert r.state == "draft"
        assert r.enabled_scopes == []

    # Verify Alembic revision chain: c9f3a6d4e204 -> b8e4c1a7f302.
    mig_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "db"
        / "migrations"
        / "versions"
        / "c9f3a6d4e204_legal_agents_m9_m10_and_work_plans.py"
    )
    spec = importlib.util.spec_from_file_location("m9_m10_mig", mig_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "c9f3a6d4e204"
    assert mod.down_revision == "b8e4c1a7f302"
    assert callable(mod.upgrade)
    assert callable(mod.downgrade)


@pytest.mark.asyncio
async def test_phase_work_plan_step_parent_task_isolation_and_state_transition(
    session: Any, client: AsyncClient
) -> None:
    """Cross-firm/cross-matter parent_task_id on Phase 2/3 work plan steps MUST return 404
    and leave the foreign DurableTask untouched; stopped same-firm parent returns 409;
    executable same-firm/same-matter parent transitions to waiting_for_agent.
    """
    lawyer_a, agent_a, profile_a = await _setup_firm_with_enabled_tasks(
        session, task_types=("web_research",)
    )
    lawyer_b, agent_b, _ = await _setup_firm_with_enabled_tasks(
        session, task_types=("web_research",)
    )
    client_user, matter_1, _ = await _create_client_matter(session)
    _, matter_2, _ = await _create_client_matter(session)
    await _grant_screening_and_consent(
        session, matter=matter_1, client_user=client_user, recipient_agent=agent_a
    )

    plan_res = await client.post(
        "/v1/legal-work-plans",
        headers=auth_headers(lawyer_a.auth_subject),
        json={
            "profile_id": profile_a.id,
            "matter_id": matter_1.id,
            "title": "Phase 2 Parent Task Isolation Plan",
            "jurisdiction": "uk",
            "represented_party": "Client Jordan",
            "steps": [
                {
                    "task_type": "web_research",
                    "instruction": "Locate public regulatory guidance.",
                    "desired_output": "web_findings",
                    "input_scope_refs": {"fact_keys": ["jurisdiction"]},
                }
            ],
        },
    )
    assert plan_res.status_code == 201, plan_res.text
    plan = plan_res.json()
    step_id = plan["steps"][0]["id"]

    foreign_running = DurableTask(
        owner_user_id=lawyer_b.id,
        agent_id=agent_b.id,
        matter_id=matter_1.id,
        goal="Firm B running task",
        state="running",
    )
    foreign_stopped = DurableTask(
        owner_user_id=lawyer_b.id,
        agent_id=agent_b.id,
        matter_id=matter_1.id,
        goal="Firm B cancelled task",
        state="cancelled",
    )
    other_matter_task = DurableTask(
        owner_user_id=lawyer_a.id,
        agent_id=agent_a.id,
        matter_id=matter_2.id,
        goal="Firm A other matter task",
        state="running",
    )
    own_stopped = DurableTask(
        owner_user_id=lawyer_a.id,
        agent_id=agent_a.id,
        matter_id=matter_1.id,
        goal="Firm A cancelled parent task",
        state="cancelled",
    )
    own_running = DurableTask(
        owner_user_id=lawyer_a.id,
        agent_id=agent_a.id,
        matter_id=matter_1.id,
        goal="Firm A active parent task",
        state="running",
    )
    session.add_all(
        [foreign_running, foreign_stopped, other_matter_task, own_stopped, own_running]
    )
    await session.commit()

    # Cross-firm and cross-matter parent tasks -> 404 without mutating state or state_revision.
    for idx, bad_parent in enumerate((foreign_running, foreign_stopped, other_matter_task)):
        init_state = bad_parent.state
        init_rev = bad_parent.state_revision
        r404 = await client.post(
            f"/v1/legal-work-plans/{plan['id']}/steps/{step_id}/start",
            headers=auth_headers(lawyer_a.auth_subject),
            json={
                "idempotency_key": f"phase-bad-parent-{idx}",
                "parent_task_id": bad_parent.id,
            },
        )
        assert r404.status_code == 404
        reloaded = await session.get(DurableTask, bad_parent.id, populate_existing=True)
        assert reloaded is not None
        assert reloaded.state == init_state
        assert reloaded.state_revision == init_rev

    # Stopped same-firm/same-matter parent task -> 409 parent_task_stopped.
    r_stopped = await client.post(
        f"/v1/legal-work-plans/{plan['id']}/steps/{step_id}/start",
        headers=auth_headers(lawyer_a.auth_subject),
        json={
            "idempotency_key": "phase-stopped-parent",
            "parent_task_id": own_stopped.id,
        },
    )
    assert r_stopped.status_code == 409
    assert r_stopped.json()["code"] == "parent_task_stopped"

    # Executable same-firm/same-matter parent task -> succeeds & transitions to waiting_for_agent.
    init_own_rev = own_running.state_revision
    r_ok = await client.post(
        f"/v1/legal-work-plans/{plan['id']}/steps/{step_id}/start",
        headers=auth_headers(lawyer_a.auth_subject),
        json={
            "idempotency_key": "phase-valid-parent",
            "parent_task_id": own_running.id,
        },
    )
    assert r_ok.status_code == 200, r_ok.text
    reloaded_own = await session.get(DurableTask, own_running.id, populate_existing=True)
    assert reloaded_own is not None
    assert reloaded_own.state == "waiting_for_agent"
    assert reloaded_own.state_revision == init_own_rev + 1
