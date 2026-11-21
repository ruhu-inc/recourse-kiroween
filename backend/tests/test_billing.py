"""Postgres integration & invariant tests for billing (Groups 1-9).

Covers:
- Alembic migration upgrade/downgrade branching from d4f1a8c3b209
- Quote & invoice transition tables (valid and refused transitions)
- Strict integer minor-unit money enforcement (no floats, no booleans)
- Payment credential prohibition & matter-privacy content boundary (Property 10)
- Professional eligibility (refuses personal/legal agents & unverified/unpublished/suspended)
- Exact SHA-256 quote hash + revision binding, lawyer approval & permission separation
- Client acceptance, atomic sequential gap-free invoicing & idempotency
- Strict consent separation (mandates/screening/substantive/direct-chat/consultations)
- Downloadable invoice & paid receipt (JSON, HTML, text)
- Manual payment confirmation, amount-mismatch refusal with delta & idempotency
- Void + reissue immutability
- Hold-work-until-paid gate, overdue unpaid expiry, delivery receipts
- Partial/full refunds, over-refund refusal & client billing disputes
- Cross-tenant 404 isolation & people-only money enforcement
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.main import create_app
from app.models.billing import (
    INVOICE_PAID,
    INVOICE_PARTLY_REFUNDED,
    INVOICE_REFUNDED,
    INVOICE_STATES,
    INVOICE_TRANSITIONS,
    INVOICE_VOID,
    QUOTE_ACCEPTED,
    QUOTE_APPROVED,
    QUOTE_AWAITING_APPROVAL,
    QUOTE_DECLINED,
    QUOTE_DRAFT,
    QUOTE_EXPIRED,
    QUOTE_REJECTED,
    QUOTE_SENT,
    QUOTE_STATES,
    QUOTE_TRANSITIONS,
    QUOTE_WITHDRAWN,
    BillingDispute,
    BillingTimelineEvent,
    Invoice,
    PaymentRecord,
    Quote,
    QuoteAcceptance,
    QuoteRevision,
    RefundRecord,
)
from app.models.consultation import ConsultationPackage
from app.models.direct_chat import DirectChatGrant
from app.models.identity import AgentIdentity, Membership, Organisation, User
from app.models.network import NetworkThread
from app.models.professional import LawyerProfile
from app.models.screening import SubstantiveConsent
from app.services import billing as svc
from app.services import inquiry_service, professional_service
from tests.conftest import (
    auth_headers,
    clear_screening,
    grant_test_mandate,
    personal_agent,
    published_professional,
    requires_pg,
)
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


async def _http_client(session: AsyncSession) -> httpx.AsyncClient:
    app = create_app()
    maker = async_sessionmaker(session.bind, expire_on_commit=False, class_=AsyncSession)

    async def _override():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = _override
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://api.test",
    )


async def _setup_billing_actors(session: AsyncSession, *, enable_billing: bool = True):
    client_user = User(auth_subject="client_" + uuid.uuid4().hex, display_name="Ada Client")
    stranger = User(auth_subject="stranger_" + uuid.uuid4().hex, display_name="Foreign User")
    session.add_all([client_user, stranger])
    await session.flush()

    matter = await inquiry_service.create_inquiry(
        session, owner_user_id=client_user.id, topic="employment_review", jurisdiction="uk"
    )
    lawyer, prof_agent, profile, _cfg = await published_professional(
        session, action_modes={"service_query": "human_required"}
    )
    if enable_billing:
        await svc.upsert_billing_settings(
            session,
            agent_id=prof_agent.id,
            user_id=lawyer.id,
            enabled=True,
            payment_instructions="Pay directly via bank transfer quoting your invoice number.",
            terms_version="v2026-1",
            default_terms="Fixed fee for the named quoted work only.",
            default_cancellation_terms="Full refund if cancelled before work begins.",
            default_due_days=14,
        )
        await session.commit()
    return client_user, stranger, matter, lawyer, prof_agent, profile


def _quote_payload(
    matter_id: str,
    payee_agent_id: str,
    *,
    total_minor: int = 25000,
    currency: str = "GBP",
    operation_id: str | None = None,
    expires_days: int = 7,
    internal_estimate_minor: int | None = 9000,
    tax_lines: list[dict] | None = None,
    drafted_by_agent: bool = True,
    uses_legal_agents: bool = False,
    follows_quote_id: str | None = None,
) -> dict:
    default_tax = [{"label": "VAT", "amount_minor": 5000, "rate_bps": 2000}]
    payload: dict = {
        "matter_id": matter_id,
        "payee_agent_id": payee_agent_id,
        "quoted_work_title": "Fixed-Fee Contract Review",
        "quoted_work_description": (
            "Review one commercial service agreement and provide written notes."
        ),
        "inclusions": ["Review up to 15 pages", "Written risk summary"],
        "exclusions": ["Court representation", "Negotiation calls"],
        "total_minor": total_minor,
        "currency": currency,
        "tax_lines": tax_lines if tax_lines is not None else default_tax,
        "terms": "Fixed fee for the named quoted work only; no outcome promised.",
        "cancellation_terms": "Full refund before work starts.",
        "payment_due_days": 14,
        "expires_at": (datetime.now(UTC) + timedelta(days=expires_days)).isoformat(),
        "uses_legal_agents": uses_legal_agents,
        "drafted_by_agent": drafted_by_agent,
        "operation_id": operation_id or ("op_" + uuid.uuid4().hex),
    }
    if internal_estimate_minor is not None:
        payload["internal_estimate_minor"] = internal_estimate_minor
    if follows_quote_id is not None:
        payload["follows_quote_id"] = follows_quote_id
    return payload


# --- 1. Migration Upgrade & Downgrade ---


def test_billing_migration_upgrade_and_downgrade(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "d4f1a8c3b209")
    migrate("upgrade", "head")
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(Quote)) == 0
        assert s.scalar(select(func.count()).select_from(Invoice)) == 0
        assert s.scalar(select(func.count()).select_from(PaymentRecord)) == 0
        assert s.scalar(select(func.count()).select_from(RefundRecord)) == 0
        assert s.scalar(select(func.count()).select_from(BillingDispute)) == 0


# --- 2. State Machine Transition Tables ---


def test_quote_and_invoice_transition_tables():
    for src in QUOTE_STATES:
        allowed = QUOTE_TRANSITIONS[src]
        for dst in QUOTE_STATES:
            if dst in allowed:
                svc.assert_quote_transition(src, dst)
            else:
                with pytest.raises(svc.InvalidTransitionError):
                    svc.assert_quote_transition(src, dst)

    for src in INVOICE_STATES:
        allowed = INVOICE_TRANSITIONS[src]
        for dst in INVOICE_STATES:
            if dst in allowed:
                svc.assert_invoice_transition(src, dst)
            else:
                with pytest.raises(svc.InvalidTransitionError):
                    svc.assert_invoice_transition(src, dst)

    # Confirm terminal states have zero outbound edges.
    assert QUOTE_TRANSITIONS[QUOTE_ACCEPTED] == frozenset()
    assert QUOTE_TRANSITIONS[QUOTE_DECLINED] == frozenset()
    assert QUOTE_TRANSITIONS[QUOTE_EXPIRED] == frozenset()
    assert QUOTE_TRANSITIONS[QUOTE_WITHDRAWN] == frozenset()
    assert INVOICE_TRANSITIONS[INVOICE_VOID] == frozenset()
    assert INVOICE_TRANSITIONS[INVOICE_REFUNDED] == frozenset()
    assert QUOTE_AWAITING_APPROVAL in QUOTE_TRANSITIONS[QUOTE_DRAFT]
    assert QUOTE_APPROVED in QUOTE_TRANSITIONS[QUOTE_DRAFT]
    assert QUOTE_SENT in QUOTE_TRANSITIONS[QUOTE_APPROVED]
    assert QUOTE_REJECTED in QUOTE_TRANSITIONS[QUOTE_DRAFT]
    assert INVOICE_PARTLY_REFUNDED in INVOICE_TRANSITIONS[INVOICE_PAID]


# --- 3. Integer Minor Units, Credentials Prohibition & Matter Privacy ---


async def test_money_rejects_floats_booleans_and_credentials(session: AsyncSession):
    client_user, _stranger, matter, lawyer, prof_agent, _profile = await _setup_billing_actors(
        session
    )
    h_lawyer = auth_headers(lawyer.auth_subject)

    async with await _http_client(session) as http:
        # Float total_minor rejected (422).
        for bad_total in (250.5, 250.0, True, "25000", 0, -100):
            payload = _quote_payload(matter.id, prof_agent.id)
            payload["total_minor"] = bad_total
            r = await http.post("/v1/quotes", json=payload, headers=h_lawyer)
            assert r.status_code == 422, f"expected 422 for total_minor={bad_total!r}, got {r.text}"

        # Float tax line rejected (422).
        payload = _quote_payload(
            matter.id, prof_agent.id, tax_lines=[{"label": "VAT", "amount_minor": 50.5}]
        )
        assert (await http.post("/v1/quotes", json=payload, headers=h_lawyer)).status_code == 422

        # Tax sum exceeding total_minor rejected (422).
        payload = _quote_payload(
            matter.id,
            prof_agent.id,
            total_minor=1000,
            tax_lines=[{"label": "VAT", "amount_minor": 1500}],
        )
        assert (await http.post("/v1/quotes", json=payload, headers=h_lawyer)).status_code == 422

        # Lowercase or malformed ISO currency rejected (422).
        payload = _quote_payload(matter.id, prof_agent.id, currency="gbp")
        assert (await http.post("/v1/quotes", json=payload, headers=h_lawyer)).status_code == 422

        # Card number or bank credentials rejected in instructions and quote terms (422).
        r_cred = await http.put(
            f"/v1/billing/settings/{prof_agent.id}",
            json={
                "enabled": True,
                "payment_instructions": "Charge card 4111 1111 1111 1111 CVV 123",
            },
            headers=h_lawyer,
        )
        assert r_cred.status_code == 422

        # Provider payment step not enabled -> 503.
        r_prov = await http.put(
            f"/v1/billing/settings/{prof_agent.id}",
            json={"enabled": True, "payment_step": "provider"},
            headers=h_lawyer,
        )
        assert r_prov.status_code == 503

    # Service-layer guard also rejects floats directly.
    with pytest.raises(svc.BillingInputError):
        await svc.create_quote(
            session,
            user_id=lawyer.id,
            matter_id=matter.id,
            payee_agent_id=prof_agent.id,
            quoted_work_title="Review",
            quoted_work_description="Contract review",
            total_minor=123.45,  # type: ignore[arg-type]
            currency="GBP",
            terms="Terms",
            expires_at=datetime.now(UTC) + timedelta(days=5),
            operation_id="float_direct",
        )


async def test_privacy_boundary_blocks_and_never_leaks_matter_facts_or_docs(
    session: AsyncSession,
):
    client_user, _stranger, matter, lawyer, prof_agent, _profile = await _setup_billing_actors(
        session
    )
    private_fact_marker = "PRIVATE-MERGER-OMEGA-9981"
    private_doc_name = "confidential_settlement_draft_7742.pdf"
    third_party_name = "OpposingCounterpartyHoldings"

    await inquiry_service.add_fact(
        session,
        inquiry_id=matter.id,
        owner_user_id=client_user.id,
        fact=inquiry_service.FactInput(
            key="deal_code", value=private_fact_marker, origin=inquiry_service.USER_ASSERTION
        ),
    )
    await clear_screening(
        session,
        matter_id=matter.id,
        owner_user_id=client_user.id,
        recipient_agent_id=prof_agent.id,
        parties=(("Ada Client", "client"), (third_party_name, "counterparty")),
    )
    await session.commit()

    h_lawyer = auth_headers(lawyer.auth_subject)
    h_client = auth_headers(client_user.auth_subject)

    async with await _http_client(session) as http:
        # Attempting to embed private fact value, third-party name, or document filename is refused.
        bad_fact_q = _quote_payload(matter.id, prof_agent.id)
        bad_fact_q["quoted_work_description"] = f"Advise on {private_fact_marker}"
        r = await http.post("/v1/quotes", json=bad_fact_q, headers=h_lawyer)
        assert r.status_code == 422
        assert r.json()["code"] == "billing_privacy_violation"

        bad_party_q = _quote_payload(matter.id, prof_agent.id)
        bad_party_q["quoted_work_description"] = f"Dispute with {third_party_name}"
        r = await http.post("/v1/quotes", json=bad_party_q, headers=h_lawyer)
        assert r.status_code == 422
        assert r.json()["code"] == "billing_privacy_violation"

        bad_doc_q = _quote_payload(matter.id, prof_agent.id)
        bad_doc_q["quoted_work_title"] = f"Review {private_doc_name}"
        r = await http.post("/v1/quotes", json=bad_doc_q, headers=h_lawyer)
        assert r.status_code == 422
        assert r.json()["code"] == "billing_privacy_violation"

        # Clean flow completes and leaks zero private markers, internal estimates, or auth subjects.
        q_resp = await http.post(
            "/v1/quotes",
            json=_quote_payload(matter.id, prof_agent.id, internal_estimate_minor=7777),
            headers=h_lawyer,
        )
        assert q_resp.status_code == 201
        q = q_resp.json()
        assert q["revision"]["internal_estimate_minor"] == 7777

        app_resp = await http.post(
            f"/v1/quotes/{q['id']}/approve",
            json={
                "expected_revision": 1,
                "expected_quote_hash": q["current_hash"],
                "operation_id": "ap_priv",
            },
            headers=h_lawyer,
        )
        assert app_resp.status_code == 200

        # Client view never exposes internal_estimate_minor or auth_subject.
        c_quote = await http.get(f"/v1/quotes/{q['id']}", headers=h_client)
        assert c_quote.status_code == 200
        assert "internal_estimate_minor" not in c_quote.json()["revision"]
        assert "7777" not in c_quote.text

        acc = await http.post(
            f"/v1/quotes/{q['id']}/accept",
            json={
                "expected_revision": 1,
                "expected_quote_hash": q["current_hash"],
                "operation_id": "ac_priv",
            },
            headers=h_client,
        )
        assert acc.status_code == 200
        inv_id = acc.json()["invoice"]["id"]

        # Confirm payment with card number or private fact in reference refused.
        r_card_ref = await http.post(
            f"/v1/invoices/{inv_id}/confirm-payment",
            json={
                "amount_minor": 25000,
                "currency": "GBP",
                "payment_reference": "4111-1111-1111-1111",
                "operation_id": "pay_card",
            },
            headers=h_lawyer,
        )
        assert r_card_ref.status_code == 422

        r_fact_ref = await http.post(
            f"/v1/invoices/{inv_id}/confirm-payment",
            json={
                "amount_minor": 25000,
                "currency": "GBP",
                "payment_reference": private_fact_marker,
                "operation_id": "pay_fact",
            },
            headers=h_lawyer,
        )
        assert r_fact_ref.status_code == 422

        # Clean payment confirmation & downloadable receipts leak zero sensitive values.
        pay = await http.post(
            f"/v1/invoices/{inv_id}/confirm-payment",
            json={
                "amount_minor": 25000,
                "currency": "GBP",
                "payment_reference": "BACS-2026-0001",
                "operation_id": "pay_ok",
            },
            headers=h_lawyer,
        )
        assert pay.status_code == 200

        for fmt in ("json", "html", "text"):
            doc = await http.get(
                f"/v1/invoices/{inv_id}/document?kind=receipt&format={fmt}", headers=h_client
            )
            assert doc.status_code == 200
            for forbidden in (
                private_fact_marker,
                private_doc_name,
                third_party_name,
                lawyer.auth_subject,
                client_user.auth_subject,
                "7777",
            ):
                assert forbidden not in doc.text


# --- 4. Eligibility, Billing Off by Default & People-Only Money ---


async def test_eligibility_disabled_default_and_agent_refusal(session: AsyncSession):
    client_user, _stranger, matter, lawyer, prof_agent, profile = await _setup_billing_actors(
        session, enable_billing=False
    )
    pa = await personal_agent(session)
    legal_agent = AgentIdentity(
        agent_type="legal", owner_user_id=lawyer.id, display_name="Internal Legal Agent"
    )
    unverified_agent = AgentIdentity(
        agent_type="lawyer", owner_user_id=lawyer.id, display_name="Draft Lawyer"
    )
    session.add_all([legal_agent, unverified_agent])
    await session.flush()
    draft_profile = LawyerProfile(
        owner_user_id=lawyer.id,
        agent_id=unverified_agent.id,
        display_name="Draft Lawyer",
        publication_state="draft",
    )
    session.add(draft_profile)
    await session.commit()

    h_lawyer = auth_headers(lawyer.auth_subject)
    pa_owner = await session.get(User, pa.owner_user_id)
    assert pa_owner is not None
    h_pa_owner = auth_headers(pa_owner.auth_subject)

    async with await _http_client(session) as http:
        # 1. Billing disabled by default -> 503 billing_unavailable, nothing written.
        r_off = await http.post(
            "/v1/quotes",
            json=_quote_payload(matter.id, prof_agent.id),
            headers=h_lawyer,
        )
        assert r_off.status_code == 503
        assert r_off.json()["code"] == "billing_unavailable"

        # 2. Personal agent cannot create quotes -> 403.
        r_pa = await http.post(
            "/v1/quotes",
            json=_quote_payload(matter.id, pa.id),
            headers=h_pa_owner,
        )
        assert r_pa.status_code == 403
        assert r_pa.json()["code"] == "ineligible_billing_agent"

        # 3. Legal agent cannot create quotes -> 403.
        r_la = await http.post(
            "/v1/quotes",
            json=_quote_payload(matter.id, legal_agent.id),
            headers=h_lawyer,
        )
        assert r_la.status_code == 403
        assert r_la.json()["code"] == "ineligible_billing_agent"

        # 4. Unverified / unpublished professional profile cannot create quotes -> 409.
        r_unpub = await http.post(
            "/v1/quotes",
            json=_quote_payload(matter.id, unverified_agent.id),
            headers=h_lawyer,
        )
        assert r_unpub.status_code == 409

        # 5. Enable billing, create quote, then verify agent header refused (403 person_required).
        r_on = await http.put(
            f"/v1/billing/settings/{prof_agent.id}",
            json={"enabled": True, "payment_instructions": "Direct transfer"},
            headers=h_lawyer,
        )
        assert r_on.status_code == 200
        assert r_on.json()["enabled"] is True

        q = (
            await http.post(
                "/v1/quotes",
                json=_quote_payload(matter.id, prof_agent.id),
                headers=h_lawyer,
            )
        ).json()

        r_agent_approve = await http.post(
            f"/v1/quotes/{q['id']}/approve",
            json={
                "expected_revision": 1,
                "expected_quote_hash": q["current_hash"],
                "operation_id": "agent_try_approve",
            },
            headers={**h_lawyer, "X-Agent-Id": prof_agent.id},
        )
        assert r_agent_approve.status_code == 403
        assert r_agent_approve.json()["code"] == "person_required"

        # Suspended profile cannot draft new quotes (409).
        await professional_service.suspend_profile(
            session, profile_id=profile.id, operator_subject="ops_1", reason="audit"
        )
        await session.commit()
        r_susp = await http.post(
            "/v1/quotes",
            json=_quote_payload(matter.id, prof_agent.id),
            headers=h_lawyer,
        )
        assert r_susp.status_code == 409
        assert r_susp.json()["code"] == "agent_suspended"


# --- 5. Exact Hash & Revision Binding, Firm Permissions, Rejection & Withdrawal ---


async def test_hash_revision_binding_firm_permissions_and_reject_revise(session: AsyncSession):
    client_user = User(auth_subject="c_" + uuid.uuid4().hex, display_name="Client One")
    approver = User(auth_subject="app_" + uuid.uuid4().hex, display_name="Approver Lawyer")
    cashier = User(auth_subject="cash_" + uuid.uuid4().hex, display_name="Accounts Member")
    unprivileged = User(auth_subject="staff_" + uuid.uuid4().hex, display_name="No Perm Member")
    session.add_all([client_user, approver, cashier, unprivileged])
    await session.flush()

    org = Organisation(name="Beacon Chambers LLP", org_type="firm", jurisdiction="uk")
    session.add(org)
    await session.flush()

    session.add_all(
        [
            Membership(
                user_id=approver.id,
                organisation_id=org.id,
                role="partner",
                permissions="bill_approve,edit,publish,review",
            ),
            Membership(
                user_id=cashier.id,
                organisation_id=org.id,
                role="accounts",
                permissions="bill_confirm",
            ),
            Membership(
                user_id=unprivileged.id,
                organisation_id=org.id,
                role="clerk",
                permissions="connect",
            ),
        ]
    )
    await session.flush()

    # Create a verified published firm agent owned by `org`.
    firm_agent = AgentIdentity(
        agent_type="firm", owner_org_id=org.id, display_name="Beacon Agent"
    )
    session.add(firm_agent)
    await session.flush()
    profile = await professional_service.create_profile(
        session,
        owner_user_id=approver.id,
        organisation_id=org.id,
        display_name="Beacon Chambers LLP",
        jurisdictions=["uk"],
        practice_areas=["commercial"],
        languages=["en"],
        agent_id=firm_agent.id,
    )
    from app.models.professional import Verification
    from tests.conftest import governed_publish_service

    session.add(
        Verification(profile_id=profile.id, check_type="bar", reviewer="ops", state="verified")
    )
    await session.commit()
    await governed_publish_service(session, profile_id=profile.id, user_id=approver.id)
    await svc.upsert_billing_settings(
        session,
        agent_id=firm_agent.id,
        user_id=approver.id,
        enabled=True,
        payment_instructions="Pay Beacon Chambers LLP directly.",
    )
    matter = await inquiry_service.create_inquiry(
        session, owner_user_id=client_user.id, topic="commercial", jurisdiction="uk"
    )
    await session.commit()

    h_approver = auth_headers(approver.auth_subject)
    h_cashier = auth_headers(cashier.auth_subject)
    h_unpriv = auth_headers(unprivileged.auth_subject)
    h_client = auth_headers(client_user.auth_subject)

    async with await _http_client(session) as http:
        # Draft quote (v1).
        q1_resp = await http.post(
            "/v1/quotes",
            json=_quote_payload(
                matter.id, firm_agent.id, total_minor=30000, uses_legal_agents=True
            ),
            headers=h_approver,
        )
        assert q1_resp.status_code == 201
        q1 = q1_resp.json()
        assert q1["payee_display_name"] == "Beacon Chambers LLP"
        assert q1["revision"]["legal_agent_disclosure"] == svc.AI_LEGAL_AGENT_DISCLOSURE

        # Draft is private: client gets 404 before approval/send.
        assert (await http.get(f"/v1/quotes/{q1['id']}", headers=h_client)).status_code == 404
        assert (await http.get("/v1/quotes", headers=h_client)).json()["quotes"] == []

        # Cashier (bill_confirm only) and unprivileged member get 404 on approve.
        for bad_hdr in (h_cashier, h_unpriv):
            r = await http.post(
                f"/v1/quotes/{q1['id']}/approve",
                json={
                    "expected_revision": 1,
                    "expected_quote_hash": q1["current_hash"],
                    "operation_id": "bad_app_" + uuid.uuid4().hex,
                },
                headers=bad_hdr,
            )
            assert r.status_code == 404

        # Approver rejects v1 with reason -> rejected revision preserved.
        rej = await http.post(
            f"/v1/quotes/{q1['id']}/reject",
            json={
                "expected_revision": 1,
                "expected_quote_hash": q1["current_hash"],
                "reason": "Price needs revision to reflect scope.",
                "operation_id": "rej_v1",
            },
            headers=h_approver,
        )
        assert rej.status_code == 200
        assert rej.json()["quote"]["status"] == "rejected"

        # Revise quote -> v2 with new hash.
        rev2 = await http.post(
            f"/v1/quotes/{q1['id']}/revisions",
            json={
                "total_minor": 24000,
                "tax_lines": [{"label": "VAT", "amount_minor": 4000, "rate_bps": 2000}],
                "drafted_by_agent": False,
                "operation_id": "rev_v2",
            },
            headers=h_approver,
        )
        assert rev2.status_code == 201
        q2 = rev2.json()
        assert q2["current_revision"] == 2
        assert q2["current_hash"] != q1["current_hash"]
        assert q2["status"] == "draft"
        assert q2["revision"]["drafted_by_agent"] is False

        # Approving stale v1 hash/revision fails with 409 stale_quote naming revision 2.
        stale = await http.post(
            f"/v1/quotes/{q1['id']}/approve",
            json={
                "expected_revision": 1,
                "expected_quote_hash": q1["current_hash"],
                "operation_id": "stale_app",
            },
            headers=h_approver,
        )
        assert stale.status_code == 409
        assert stale.json()["code"] == "stale_quote"
        assert "2" in stale.json()["message"]

        # Approve v2 with send_immediately=False -> stays private until /send.
        app_hold = await http.post(
            f"/v1/quotes/{q1['id']}/approve",
            json={
                "expected_revision": 2,
                "expected_quote_hash": q2["current_hash"],
                "send_immediately": False,
                "operation_id": "app_v2",
            },
            headers=h_approver,
        )
        assert app_hold.status_code == 200
        assert app_hold.json()["quote"]["status"] == "approved"
        assert (await http.get(f"/v1/quotes/{q1['id']}", headers=h_client)).status_code == 404

        # Editing an approved quote creates v3 and VOIDS v2's approval!
        rev3 = await http.post(
            f"/v1/quotes/{q1['id']}/revisions",
            json={"total_minor": 22000, "operation_id": "rev_v3"},
            headers=h_approver,
        )
        assert rev3.status_code == 201
        q3 = rev3.json()
        assert q3["current_revision"] == 3
        assert q3["status"] == "draft"
        assert q3["approved_revision"] is None

        # Sending unapproved v3 fails (409 quote_not_open).
        r_send_unapp = await http.post(
            f"/v1/quotes/{q1['id']}/send",
            json={"operation_id": "send_unapp"},
            headers=h_approver,
        )
        assert r_send_unapp.status_code == 409

        # Approve & send v3.
        app3 = await http.post(
            f"/v1/quotes/{q1['id']}/approve",
            json={
                "expected_revision": 3,
                "expected_quote_hash": q3["current_hash"],
                "operation_id": "app_v3",
            },
            headers=h_approver,
        )
        assert app3.status_code == 200
        assert app3.json()["quote"]["status"] == "sent"

        # Client accepts v3 -> invoice issued.
        acc = await http.post(
            f"/v1/quotes/{q1['id']}/accept",
            json={
                "expected_revision": 3,
                "expected_quote_hash": q3["current_hash"],
                "operation_id": "acc_v3",
            },
            headers=h_client,
        )
        assert acc.status_code == 200
        inv_id = acc.json()["invoice"]["id"]

        # Approver (lacking bill_confirm) CANNOT confirm payment -> 404 (permission separation!).
        r_app_pay = await http.post(
            f"/v1/invoices/{inv_id}/confirm-payment",
            json={
                "amount_minor": 22000,
                "currency": "GBP",
                "payment_reference": "REF-SEP-1",
                "operation_id": "app_try_pay",
            },
            headers=h_approver,
        )
        assert r_app_pay.status_code == 404

        # Cashier (holding bill_confirm) CAN confirm payment -> 200.
        r_cash_pay = await http.post(
            f"/v1/invoices/{inv_id}/confirm-payment",
            json={
                "amount_minor": 22000,
                "currency": "GBP",
                "payment_reference": "REF-SEP-1",
                "operation_id": "cash_pay_1",
            },
            headers=h_cashier,
        )
        assert r_cash_pay.status_code == 200
        assert r_cash_pay.json()["invoice"]["status"] == "paid"


# --- 6. Idempotent Accept & Payment, Amount Mismatch, Void+Reissue, Refunds & Disputes ---


async def test_full_lifecycle_idempotency_mismatch_void_reissue_refund_dispute(
    session: AsyncSession,
):
    client_user, stranger, matter, lawyer, prof_agent, _profile = await _setup_billing_actors(
        session
    )
    h_lawyer = auth_headers(lawyer.auth_subject)
    h_client = auth_headers(client_user.auth_subject)
    h_stranger = auth_headers(stranger.auth_subject)

    async with await _http_client(session) as http:
        q = (
            await http.post(
                "/v1/quotes",
                json=_quote_payload(matter.id, prof_agent.id, total_minor=50000),
                headers=h_lawyer,
            )
        ).json()
        await http.post(
            f"/v1/quotes/{q['id']}/approve",
            json={
                "expected_revision": 1,
                "expected_quote_hash": q["current_hash"],
                "operation_id": "ap_lc",
            },
            headers=h_lawyer,
        )

        # Cross-tenant isolation: stranger gets 404 everywhere.
        assert (await http.get(f"/v1/quotes/{q['id']}", headers=h_stranger)).status_code == 404
        assert (
            await http.post(
                f"/v1/quotes/{q['id']}/accept",
                json={
                    "expected_revision": 1,
                    "expected_quote_hash": q["current_hash"],
                    "operation_id": "stranger_acc",
                },
                headers=h_stranger,
            )
        ).status_code == 404

        # Client accepts twice (same op_id & new op_id for same rev+hash) -> 1 acc, 1 inv.
        acc1 = await http.post(
            f"/v1/quotes/{q['id']}/accept",
            json={
                "expected_revision": 1,
                "expected_quote_hash": q["current_hash"],
                "operation_id": "acc_1",
            },
            headers=h_client,
        )
        assert acc1.status_code == 200
        acc2 = await http.post(
            f"/v1/quotes/{q['id']}/accept",
            json={
                "expected_revision": 1,
                "expected_quote_hash": q["current_hash"],
                "operation_id": "acc_1",
            },
            headers=h_client,
        )
        assert acc2.status_code == 200
        acc3 = await http.post(
            f"/v1/quotes/{q['id']}/accept",
            json={
                "expected_revision": 1,
                "expected_quote_hash": q["current_hash"],
                "operation_id": "acc_retry_new_op",
            },
            headers=h_client,
        )
        assert acc3.status_code == 200
        assert acc1.json()["acceptance"]["id"] == acc2.json()["acceptance"]["id"]
        assert acc1.json()["acceptance"]["id"] == acc3.json()["acceptance"]["id"]
        inv1 = acc1.json()["invoice"]
        assert inv1["id"] == acc2.json()["invoice"]["id"] == acc3.json()["invoice"]["id"]
        assert inv1["invoice_number"] == "INV-000001"
        assert inv1["status"] == "issued"
        assert inv1["work_hold_state"] == "held"
        assert inv1["platform_fee_minor"] == 0

        # Accepted quote cannot be revised -> 409.
        r_rev_acc = await http.post(
            f"/v1/quotes/{q['id']}/revisions",
            json={"total_minor": 60000, "operation_id": "rev_after_acc"},
            headers=h_lawyer,
        )
        assert r_rev_acc.status_code == 409

        # Stranger gets 404 on invoice & document.
        assert (await http.get(f"/v1/invoices/{inv1['id']}", headers=h_stranger)).status_code == 404
        assert (
            await http.get(f"/v1/invoices/{inv1['id']}/document", headers=h_stranger)
        ).status_code == 404
        assert (await http.get("/v1/invoices", headers=h_stranger)).json()["invoices"] == []

        # Receipt unavailable before payment -> 409.
        assert (
            await http.get(f"/v1/invoices/{inv1['id']}/receipt", headers=h_client)
        ).status_code == 409

        # Hold-work-until-paid blocks work while unpaid.
        rel_unpaid = await svc.check_quote_work_release(session, quote_id=q["id"])
        assert rel_unpaid.allowed is False
        assert rel_unpaid.reason_code == "awaiting_payment"
        for forbidden_word in ("under way", "booked", "engaged"):
            assert forbidden_word not in rel_unpaid.client_status_text.lower()

        # Void + reissue immutability: original INV-000001 becomes void, new INV-000002 issued.
        void_resp = await http.post(
            f"/v1/invoices/{inv1['id']}/void",
            json={
                "reason": "Reissuing with extended payment window",
                "reissue": True,
                "new_due_days": 21,
                "operation_id": "void_reissue_1",
            },
            headers=h_lawyer,
        )
        assert void_resp.status_code == 200
        v_data = void_resp.json()
        assert v_data["invoice"]["status"] == "void"
        assert v_data["invoice"]["invoice_number"] == "INV-000001"
        assert v_data["invoice"]["total_minor"] == 50000
        inv2 = v_data["reissued_invoice"]
        assert inv2 is not None
        assert inv2["invoice_number"] == "INV-000002"
        assert inv2["supersedes_invoice_id"] == inv1["id"]
        assert inv2["status"] == "issued"
        assert inv2["total_minor"] == 50000

        # Payment amount mismatch leaves INV-000002 issued, returns 409 with delta, logs event.
        mismatch = await http.post(
            f"/v1/invoices/{inv2['id']}/confirm-payment",
            json={
                "amount_minor": 45000,
                "currency": "GBP",
                "payment_reference": "SHORT-PAY-1",
                "operation_id": "pay_short",
            },
            headers=h_lawyer,
        )
        assert mismatch.status_code == 409
        assert mismatch.json()["code"] == "amount_mismatch"
        assert "-5000" in mismatch.json()["message"]

        inv2_after_mm = (await http.get(f"/v1/invoices/{inv2['id']}", headers=h_client)).json()
        assert inv2_after_mm["status"] == "issued"
        assert inv2_after_mm["payment"] is None
        mm_events = [
            e for e in inv2_after_mm["events"] if e["event_kind"] == "payment_amount_mismatch"
        ]
        assert len(mm_events) == 1
        assert mm_events[0]["metadata"]["delta_minor"] == -5000

        # Client cannot confirm own payment -> 404.
        assert (
            await http.post(
                f"/v1/invoices/{inv2['id']}/confirm-payment",
                json={
                    "amount_minor": 50000,
                    "currency": "GBP",
                    "payment_reference": "CLIENT-CLAIM",
                    "operation_id": "client_pay",
                },
                headers=h_client,
            )
        ).status_code == 404

        # Exact manual payment confirmation -> paid, work hold released, idempotent.
        pay1 = await http.post(
            f"/v1/invoices/{inv2['id']}/confirm-payment",
            json={
                "amount_minor": 50000,
                "currency": "GBP",
                "payment_reference": "BANK-TRF-2026-88",
                "operation_id": "pay_exact_1",
            },
            headers=h_lawyer,
        )
        assert pay1.status_code == 200
        assert pay1.json()["invoice"]["status"] == "paid"
        assert pay1.json()["invoice"]["work_hold_state"] == "released"

        pay2 = await http.post(
            f"/v1/invoices/{inv2['id']}/confirm-payment",
            json={
                "amount_minor": 50000,
                "currency": "GBP",
                "payment_reference": "BANK-TRF-2026-88",
                "operation_id": "pay_exact_retry",
            },
            headers=h_lawyer,
        )
        assert pay2.status_code == 200
        assert pay2.json()["payment_id"] == pay1.json()["payment_id"]

        # Paid invoice cannot be voided -> 409.
        assert (
            await http.post(
                f"/v1/invoices/{inv2['id']}/void",
                json={"reason": "too late", "operation_id": "void_paid"},
                headers=h_lawyer,
            )
        ).status_code == 409

        # Hold-work-until-paid now allows release AND never grants other authority.
        rel_paid = await svc.check_quote_work_release(session, quote_id=q["id"])
        assert rel_paid.allowed is True
        assert rel_paid.grants_other_authority is False
        assert "conflict_screening" in rel_paid.independent_gates_required

        # Delivery linking requires receipt and works on paid invoice.
        delivered = await svc.record_delivery(
            session,
            invoice_id=inv2["id"],
            user_id=lawyer.id,
            delivery_receipt_id="DLV-RCPT-001",
            partial=False,
        )
        await session.commit()
        assert delivered.delivery_state == "delivered"

        # Client opens billing dispute; payee resolves it.
        disp = await http.post(
            f"/v1/invoices/{inv2['id']}/disputes",
            json={"reason": "Clarify tax breakdown", "operation_id": "disp_1"},
            headers=h_client,
        )
        assert disp.status_code == 201
        disp_id = disp.json()["id"]
        assert disp.json()["status"] == "open"

        # Agent cannot open or resolve dispute -> 403.
        assert (
            await http.post(
                f"/v1/invoices/{inv2['id']}/disputes/{disp_id}/resolve",
                json={
                    "status": "resolved",
                    "resolution_note": "Clarified",
                    "operation_id": "res_agent",
                },
                headers={**h_lawyer, "X-Agent-Id": prof_agent.id},
            )
        ).status_code == 403

        res_disp = await http.post(
            f"/v1/invoices/{inv2['id']}/disputes/{disp_id}/resolve",
            json={
                "status": "resolved",
                "resolution_note": "Provided itemised VAT explanation and partial goodwill refund.",
                "operation_id": "res_1",
            },
            headers=h_lawyer,
        )
        assert res_disp.status_code == 200
        assert res_disp.json()["status"] == "resolved"

        # Partial refund -> partly_refunded; over-refund refused; remaining refund -> refunded.
        ref1 = await http.post(
            f"/v1/invoices/{inv2['id']}/refunds",
            json={
                "amount_minor": 10000,
                "currency": "GBP",
                "reason": "Partial adjustment",
                "refund_reference": "REFUND-001",
                "operation_id": "rf_1",
            },
            headers=h_lawyer,
        )
        assert ref1.status_code == 201
        assert ref1.json()["invoice"]["status"] == "partly_refunded"
        assert ref1.json()["invoice"]["refunded_total_minor"] == 10000

        ref_over = await http.post(
            f"/v1/invoices/{inv2['id']}/refunds",
            json={
                "amount_minor": 45000,
                "currency": "GBP",
                "reason": "Too much",
                "refund_reference": "REFUND-OVER",
                "operation_id": "rf_over",
            },
            headers=h_lawyer,
        )
        assert ref_over.status_code == 409
        assert ref_over.json()["code"] == "refund_exceeds_paid"

        ref2 = await http.post(
            f"/v1/invoices/{inv2['id']}/refunds",
            json={
                "amount_minor": 40000,
                "currency": "GBP",
                "reason": "Remaining refund",
                "refund_reference": "REFUND-002",
                "operation_id": "rf_2",
            },
            headers=h_lawyer,
        )
        assert ref2.status_code == 201
        assert ref2.json()["invoice"]["status"] == "refunded"
        assert ref2.json()["invoice"]["refunded_total_minor"] == 50000

    # Verify DB cardinality invariants.
    assert await session.scalar(select(func.count()).select_from(QuoteAcceptance)) == 1
    assert await session.scalar(select(func.count()).select_from(PaymentRecord)) == 1
    assert await session.scalar(select(func.count()).select_from(RefundRecord)) == 2
    assert await session.scalar(select(func.count()).select_from(BillingTimelineEvent)) >= 6


# --- 7. Overdue Unpaid Expiry, Decline & Withdraw ---


async def test_overdue_unpaid_expiry_and_decline_withdraw(session: AsyncSession):
    client_user, _stranger, matter, lawyer, prof_agent, _profile = await _setup_billing_actors(
        session
    )
    h_lawyer = auth_headers(lawyer.auth_subject)
    h_client = auth_headers(client_user.auth_subject)

    async with await _http_client(session) as http:
        # Quote A: accepted, unpaid past due date -> expired and voided.
        qa = (
            await http.post(
                "/v1/quotes",
                json=_quote_payload(matter.id, prof_agent.id, total_minor=12000),
                headers=h_lawyer,
            )
        ).json()
        await http.post(
            f"/v1/quotes/{qa['id']}/approve",
            json={
                "expected_revision": 1,
                "expected_quote_hash": qa["current_hash"],
                "operation_id": "ap_a",
            },
            headers=h_lawyer,
        )
        acc = (
            await http.post(
                f"/v1/quotes/{qa['id']}/accept",
                json={
                    "expected_revision": 1,
                    "expected_quote_hash": qa["current_hash"],
                    "operation_id": "ac_a",
                },
                headers=h_client,
            )
        ).json()
        inv_id = acc["invoice"]["id"]

        future = datetime.now(UTC) + timedelta(days=30)
        expired_ids = await svc.expire_overdue_unpaid_invoices(session, now=future)
        await session.commit()
        assert inv_id in expired_ids

        inv_row = await session.get(Invoice, inv_id)
        assert inv_row is not None
        assert inv_row.status == INVOICE_VOID
        assert inv_row.work_hold_state == "expired"
        assert inv_row.void_reason == "unpaid_at_due_date"

        rel = await svc.check_quote_work_release(session, quote_id=qa["id"], now=future)
        assert rel.allowed is False
        assert rel.reason_code == "invoice_void"

        # Quote B: sent and declined by client at no cost -> 0 new invoices.
        qb = (
            await http.post(
                "/v1/quotes",
                json=_quote_payload(matter.id, prof_agent.id, total_minor=15000),
                headers=h_lawyer,
            )
        ).json()
        await http.post(
            f"/v1/quotes/{qb['id']}/approve",
            json={
                "expected_revision": 1,
                "expected_quote_hash": qb["current_hash"],
                "operation_id": "ap_b",
            },
            headers=h_lawyer,
        )
        dec = await http.post(
            f"/v1/quotes/{qb['id']}/decline",
            json={
                "expected_revision": 1,
                "expected_quote_hash": qb["current_hash"],
                "reason": "Too expensive",
                "operation_id": "dec_b",
            },
            headers=h_client,
        )
        assert dec.status_code == 200
        assert dec.json()["status"] == "declined"

        # Quote C: sent then withdrawn -> accept fails with 409 quote_not_open.
        qc = (
            await http.post(
                "/v1/quotes",
                json=_quote_payload(matter.id, prof_agent.id, total_minor=18000),
                headers=h_lawyer,
            )
        ).json()
        await http.post(
            f"/v1/quotes/{qc['id']}/approve",
            json={
                "expected_revision": 1,
                "expected_quote_hash": qc["current_hash"],
                "operation_id": "ap_c",
            },
            headers=h_lawyer,
        )
        wd = await http.post(
            f"/v1/quotes/{qc['id']}/withdraw",
            json={"reason": "Capacity changed", "operation_id": "wd_c"},
            headers=h_lawyer,
        )
        assert wd.status_code == 200
        assert wd.json()["status"] == "withdrawn"

        acc_wd = await http.post(
            f"/v1/quotes/{qc['id']}/accept",
            json={
                "expected_revision": 1,
                "expected_quote_hash": qc["current_hash"],
                "operation_id": "ac_wd",
            },
            headers=h_client,
        )
        assert acc_wd.status_code == 409
        assert acc_wd.json()["code"] == "quote_not_open"

    # Only Quote A ever created an invoice.
    assert await session.scalar(select(func.count()).select_from(Invoice)) == 1


# --- 8. Strict Consent Separation (Req 4.3, 4.8, 7.3) ---


async def test_consent_separation_other_consents_never_create_invoices_and_vice_versa(
    session: AsyncSession,
):
    pa = await personal_agent(session)
    lawyer, prof_agent, _profile, _cfg = await published_professional(
        session, action_modes={"service_query": "human_required"}
    )
    await svc.upsert_billing_settings(
        session, agent_id=prof_agent.id, user_id=lawyer.id, enabled=True
    )
    await session.commit()

    # Grant mandate + cleared conflict screening + screening consent.
    matter, _mandate = await grant_test_mandate(
        session, personal_agent=pa, recipients=[prof_agent], screened=False
    )
    screening = await clear_screening(
        session,
        matter_id=matter.id,
        owner_user_id=pa.owner_user_id,
        recipient_agent_id=prof_agent.id,
    )
    # Record a SubstantiveConsent, DirectChatGrant, and ConsultationPackage.
    thread = NetworkThread(
        initiator_agent_id=pa.id, recipient_agent_id=prof_agent.id, matter_id=matter.id
    )
    session.add(thread)
    await session.flush()

    sub_consent = SubstantiveConsent(
        matter_id=matter.id,
        owner_user_id=pa.owner_user_id,
        recipient_agent_id=prof_agent.id,
        screening_id=screening.id,
        screening_revision=screening.revision,
        package_hash="c" * 64,
        consent_hash="f" * 64,
        purpose="legal_advice",
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    dc_grant = DirectChatGrant(
        matter_id=matter.id,
        owner_user_id=pa.owner_user_id,
        initiator_agent_id=pa.id,
        recipient_agent_id=prof_agent.id,
        thread_id=thread.id,
        purpose="chat",
        grant_hash="d" * 64,
        workflow_version="v1",
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    consult_pkg = ConsultationPackage(
        owner_user_id=pa.owner_user_id,
        matter_id=matter.id,
        recipient_agent_id=prof_agent.id,
        client_request_id="req_" + uuid.uuid4().hex,
        purpose="consultation_request",
        brief={},
        package_hash="e" * 64,
        state="approved",
    )
    session.add_all([sub_consent, dc_grant, consult_pkg])
    await session.commit()

    # None of those grants created any QuoteAcceptance or Invoice.
    assert await session.scalar(select(func.count()).select_from(QuoteAcceptance)) == 0
    assert await session.scalar(select(func.count()).select_from(Invoice)) == 0

    # Conversely, accepting & paying a quote on a fresh matter creates ZERO other consents.
    fresh_client = User(auth_subject="fresh_" + uuid.uuid4().hex, display_name="Fresh Client")
    session.add(fresh_client)
    await session.flush()
    fresh_matter = await inquiry_service.create_inquiry(
        session, owner_user_id=fresh_client.id, topic="contract", jurisdiction="uk"
    )
    await session.commit()

    q, rev = await svc.create_quote(
        session,
        user_id=lawyer.id,
        matter_id=fresh_matter.id,
        payee_agent_id=prof_agent.id,
        quoted_work_title="Fixed Review",
        quoted_work_description="Contract review only",
        total_minor=10000,
        currency="GBP",
        terms="Quoted work only.",
        expires_at=datetime.now(UTC) + timedelta(days=7),
        operation_id="sep_q",
    )
    await svc.approve_quote(
        session,
        quote_id=q.id,
        user_id=lawyer.id,
        expected_revision=1,
        expected_quote_hash=rev.quote_hash,
        operation_id="sep_app",
    )
    _q, _acc, inv = await svc.accept_quote(
        session,
        quote_id=q.id,
        user_id=fresh_client.id,
        expected_revision=1,
        expected_quote_hash=rev.quote_hash,
        operation_id="sep_acc",
    )
    await svc.confirm_payment(
        session,
        invoice_id=inv.id,
        user_id=lawyer.id,
        amount_minor=10000,
        currency="GBP",
        payment_reference="SEP-PAY-1",
        operation_id="sep_pay",
    )
    await session.commit()

    assert (
        await session.scalar(
            select(func.count())
            .select_from(SubstantiveConsent)
            .where(SubstantiveConsent.matter_id == fresh_matter.id)
        )
        == 0
    )
    assert (
        await session.scalar(
            select(func.count())
            .select_from(DirectChatGrant)
            .where(DirectChatGrant.matter_id == fresh_matter.id)
        )
        == 0
    )
    assert (
        await session.scalar(
            select(func.count())
            .select_from(ConsultationPackage)
            .where(ConsultationPackage.matter_id == fresh_matter.id)
        )
        == 0
    )
    # Check quote revision immutability row count.
    assert (
        await session.scalar(
            select(func.count()).select_from(QuoteRevision).where(QuoteRevision.quote_id == q.id)
        )
        == 1
    )


# --- 9. Gap-Free Sequential Numbering, Follow-On Quotes & Suspended Payee Hold ---


async def test_gap_free_numbering_follow_on_quote_and_suspended_payee_blocks_release(
    session: AsyncSession,
):
    client_user, _stranger, matter, lawyer, prof_agent, profile = await _setup_billing_actors(
        session
    )
    h_lawyer = auth_headers(lawyer.auth_subject)
    h_client = auth_headers(client_user.auth_subject)

    async with await _http_client(session) as http:
        q1 = (
            await http.post(
                "/v1/quotes",
                json=_quote_payload(matter.id, prof_agent.id, total_minor=10000),
                headers=h_lawyer,
            )
        ).json()
        await http.post(
            f"/v1/quotes/{q1['id']}/approve",
            json={
                "expected_revision": 1,
                "expected_quote_hash": q1["current_hash"],
                "operation_id": "ap_seq_1",
            },
            headers=h_lawyer,
        )
        inv1 = (
            await http.post(
                f"/v1/quotes/{q1['id']}/accept",
                json={
                    "expected_revision": 1,
                    "expected_quote_hash": q1["current_hash"],
                    "operation_id": "ac_seq_1",
                },
                headers=h_client,
            )
        ).json()["invoice"]
        assert inv1["invoice_number"] == "INV-000001"

        # Simulate a failed transaction that allocates a counter inside a rolled-back savepoint.
        try:
            async with session.begin_nested():
                _seq, _num = await svc._next_invoice_number(
                    session, f"user:{lawyer.id}", datetime.now(UTC)
                )
                raise RuntimeError("simulated tx failure")
        except RuntimeError:
            pass

        # Follow-on quote naming q1 gets INV-000002 with ZERO gap from the rolled-back tx!
        q2 = (
            await http.post(
                "/v1/quotes",
                json=_quote_payload(
                    matter.id,
                    prof_agent.id,
                    total_minor=15000,
                    follows_quote_id=q1["id"],
                ),
                headers=h_lawyer,
            )
        ).json()
        assert q2["follows_quote_id"] == q1["id"]
        await http.post(
            f"/v1/quotes/{q2['id']}/approve",
            json={
                "expected_revision": 1,
                "expected_quote_hash": q2["current_hash"],
                "operation_id": "ap_seq_2",
            },
            headers=h_lawyer,
        )
        inv2 = (
            await http.post(
                f"/v1/quotes/{q2['id']}/accept",
                json={
                    "expected_revision": 1,
                    "expected_quote_hash": q2["current_hash"],
                    "operation_id": "ac_seq_2",
                },
                headers=h_client,
            )
        ).json()["invoice"]
        assert inv2["invoice_number"] == "INV-000002"

        # Pay inv2, then suspend payee profile -> work release gate blocks release!
        await http.post(
            f"/v1/invoices/{inv2['id']}/confirm-payment",
            json={
                "amount_minor": 15000,
                "currency": "GBP",
                "payment_reference": "BACS-SEQ-2",
                "operation_id": "pay_seq_2",
            },
            headers=h_lawyer,
        )
        await professional_service.suspend_profile(
            session, profile_id=profile.id, operator_subject="ops_billing", reason="compliance"
        )
        await session.commit()
        rel = await svc.check_quote_work_release(session, quote_id=q2["id"])
        assert rel.allowed is False
        assert rel.reason_code == "agent_suspended"

