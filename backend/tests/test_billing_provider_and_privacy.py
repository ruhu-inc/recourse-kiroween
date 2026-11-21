"""Real-DB tests for billing Groups 10.1, 11.1-11.2, and 12.2.

Covers:
- Group 10.1: `billing.provider_payments` defaults to `"disabled"`, webhook returns
  503 `capability_disabled` when disabled, honest `/v1/billing/capabilities` and
  `/v1/coverage?include_billing=true` reporting, and zero ranking/match order changes
  from quote or payment state.
- Group 11.1: pluggable `PaymentProviderAdapter` protocol + minimal opaque payload
  (`build_opaque_payment_intent_payload`) containing ONLY integer `amount_minor`,
  `currency`, `opaque_invoice_ref`, `payer_payment_id`, `payee_payment_id`, and
  `payment_identity`.
- Group 11.2: constant-time HMAC-SHA256 webhook signature verification with replay
  window enforcement (401 on missing/invalid/tampered/stale), exact-invoice and
  exact-amount idempotent webhook reconciliation (replays create ONE PaymentRecord),
  and safe handling of mismatched amounts or uncertain results.
- Group 12.2 (Property 10 Zero-PII Leak Test): seed unique canary strings in a
  matter's facts, documents, and third-party names, run the full
  quote -> approve -> send -> accept -> invoice -> payment/webhook -> receipt flow,
  and verify NONE of the canary strings appear in any invoice, receipt HTML/JSON/text,
  payment record, invoice event, timeline event, opaque provider payload, or URL.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import get_session
from app.main import create_app
from app.models.billing import (
    INVOICE_ISSUED,
    INVOICE_PAID,
    PAYMENT_STEP_PROVIDER,
    WORK_HOLD_HELD,
    WORK_HOLD_RELEASED,
    BillingTimelineEvent,
    Invoice,
    InvoiceEvent,
    PaymentRecord,
)
from app.models.documents import (
    DocumentFact,
    ExtractionVersion,
    PrivateDocument,
    PrivateDocumentAnchor,
    PrivateDocumentVersion,
)
from app.models.identity import User
from app.models.inquiry import Fact
from app.models.screening import ConflictScreening
from app.services import billing as svc
from app.services import billing_provider as bp
from app.services import inquiry_service
from tests.conftest import (
    auth_headers,
    published_professional,
    requires_pg,
)

pytestmark = requires_pg


def _test_settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)


async def _http_client(
    session: AsyncSession, *, settings_obj: Settings | None = None
) -> httpx.AsyncClient:
    app = create_app()
    maker = async_sessionmaker(session.bind, expire_on_commit=False, class_=AsyncSession)

    async def _override_session():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = _override_session
    if settings_obj is not None:
        app.dependency_overrides[get_settings] = lambda: settings_obj
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="https://api.test",
    )


async def _setup_billing_actors(
    session: AsyncSession,
    *,
    client_name: str = "Ada Client",
    firm_name: str | None = None,
    jurisdictions: list[str] | None = None,
    practice_areas: list[str] | None = None,
    enable_billing: bool = True,
):
    client_user = User(auth_subject="client_" + uuid.uuid4().hex, display_name=client_name)
    session.add(client_user)
    await session.flush()

    matter = await inquiry_service.create_inquiry(
        session, owner_user_id=client_user.id, topic="employment_review", jurisdiction="uk"
    )
    lawyer, prof_agent, profile, _cfg = await published_professional(
        session,
        jurisdictions=tuple(jurisdictions or ["uk"]),
        action_modes={"service_query": "human_required"},
    )
    if firm_name is not None:
        lawyer.display_name = firm_name
        prof_agent.display_name = firm_name
        profile.display_name = firm_name
    if practice_areas is not None:
        profile.practice_areas = list(practice_areas)
    await session.flush()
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
    return client_user, matter, lawyer, prof_agent, profile


async def _issue_invoice_via_api(
    client: httpx.AsyncClient,
    *,
    matter_id: str,
    payee_agent_id: str,
    lawyer_sub: str,
    client_sub: str,
    total_minor: int = 35000,
    currency: str = "GBP",
) -> tuple[dict[str, Any], dict[str, Any]]:
    create_resp = await client.post(
        "/v1/quotes",
        headers=auth_headers(lawyer_sub),
        json={
            "matter_id": matter_id,
            "payee_agent_id": payee_agent_id,
            "quoted_work_title": "Fixed-Fee Agreement Review",
            "quoted_work_description": (
                "Review one commercial agreement and provide written risk notes."
            ),
            "inclusions": ["Up to 15 pages reviewed", "Written summary"],
            "exclusions": ["Court representation"],
            "total_minor": total_minor,
            "currency": currency,
            "tax_lines": [{"label": "VAT", "amount_minor": 5000, "rate_bps": 2000}],
            "terms": "Fixed fee for the named quoted work only; no outcome promised.",
            "cancellation_terms": "Full refund before work begins.",
            "payment_due_days": 14,
            "expires_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
            "uses_legal_agents": False,
            "drafted_by_agent": True,
            "operation_id": "op_create_" + uuid.uuid4().hex,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    quote = create_resp.json()

    approve_resp = await client.post(
        f"/v1/quotes/{quote['id']}/approve",
        headers=auth_headers(lawyer_sub),
        json={
            "expected_revision": quote["current_revision"],
            "expected_quote_hash": quote["current_hash"],
            "send_immediately": True,
            "operation_id": "op_approve_" + uuid.uuid4().hex,
        },
    )
    assert approve_resp.status_code == 200, approve_resp.text
    approved_quote = approve_resp.json()["quote"]

    accept_resp = await client.post(
        f"/v1/quotes/{quote['id']}/accept",
        headers=auth_headers(client_sub),
        json={
            "expected_revision": approved_quote["current_revision"],
            "expected_quote_hash": approved_quote["current_hash"],
            "operation_id": "op_accept_" + uuid.uuid4().hex,
        },
    )
    assert accept_resp.status_code == 200, accept_resp.text
    accepted = accept_resp.json()
    return accepted["quote"], accepted["invoice"]


# --- Group 10.1: Honest Capability Reporting, Default-Off Seam, No Ranking Impact ---


async def test_billing_capabilities_default_off_and_honest_states(session: AsyncSession):
    default_s = _test_settings()
    assert default_s.billing_live_provider_enabled is False
    assert default_s.billing_provider_webhook_secret == ""

    async with await _http_client(session, settings_obj=default_s) as client:
        cap_resp = await client.get("/v1/billing/capabilities")
        assert cap_resp.status_code == 200
        body = cap_resp.json()
        assert body["capabilities"]["billing.quotes"] == "available"
        assert body["capabilities"]["billing.manual_payments"] == "available"
        assert body["capabilities"]["billing.provider_payments"] == "disabled"
        assert body["live_charging_enabled"] is False
        assert body["agent_money_actions_allowed"] is False
        assert "no ai agent" in body["note"].lower()
        assert "move money" in body["note"].lower()

        # Legacy `/v1/coverage` default stays unchanged; `?include_billing=true` exposes summary.
        cov_default = await client.get("/v1/coverage")
        assert cov_default.status_code == 200
        assert "billing_capabilities" not in cov_default.json()

        cov_billing = await client.get("/v1/coverage?include_billing=true")
        assert cov_billing.status_code == 200
        cov_body = cov_billing.json()
        assert cov_body["billing_capabilities"]["capabilities"]["billing.quotes"] == "available"
        assert (
            cov_body["billing_capabilities"]["capabilities"]["billing.manual_payments"]
            == "available"
        )
        assert (
            cov_body["billing_capabilities"]["capabilities"]["billing.provider_payments"]
            == "disabled"
        )
        assert cov_body["billing_capabilities"]["live_charging_enabled"] is False
        assert cov_body["billing_capabilities"]["agent_money_actions_allowed"] is False

    # Flag on WITHOUT secret must report "blocked", never "available" from setting alone.
    no_secret_s = _test_settings(
        billing_live_provider_enabled=True, billing_provider_webhook_secret=""
    )
    async with await _http_client(session, settings_obj=no_secret_s) as client:
        blocked_resp = await client.get("/v1/billing/capabilities")
        assert blocked_resp.status_code == 200
        blocked_body = blocked_resp.json()
        assert blocked_body["capabilities"]["billing.provider_payments"] == "blocked"
        assert blocked_body["live_charging_enabled"] is False

        cov_enabled = await client.get("/v1/coverage")
        assert cov_enabled.status_code == 200
        assert (
            cov_enabled.json()["billing_capabilities"]["capabilities"]["billing.provider_payments"]
            == "blocked"
        )

    # Flag on WITH secret reports "available" and never leaks the secret value.
    signing_key = "hmac_key_never_expose_" + uuid.uuid4().hex
    live_s = _test_settings(
        billing_live_provider_enabled=True,
        billing_provider_webhook_secret=signing_key,
    )
    async with await _http_client(session, settings_obj=live_s) as client:
        live_resp = await client.get("/v1/billing/capabilities")
        assert live_resp.status_code == 200
        assert signing_key not in live_resp.text
        live_body = live_resp.json()
        assert live_body["capabilities"]["billing.provider_payments"] == "available"
        assert live_body["live_charging_enabled"] is True
        assert live_body["agent_money_actions_allowed"] is False


async def test_provider_webhook_returns_503_when_disabled_and_adapter_fails_closed(
    session: AsyncSession,
):
    client_user, matter, lawyer, prof_agent, _profile = await _setup_billing_actors(session)
    signing_key = "hmac_key_disabled_" + uuid.uuid4().hex
    disabled_s = _test_settings(
        billing_live_provider_enabled=False,
        billing_provider_webhook_secret=signing_key,
    )

    async with await _http_client(session, settings_obj=disabled_s) as client:
        _quote, invoice_view = await _issue_invoice_via_api(
            client,
            matter_id=matter.id,
            payee_agent_id=prof_agent.id,
            lawyer_sub=lawyer.auth_subject,
            client_sub=client_user.auth_subject,
        )
        inv_id = invoice_view["id"]
        payload_bytes = json.dumps(
            {
                "event_id": "evt_" + uuid.uuid4().hex,
                "event_type": "payment.succeeded",
                "opaque_invoice_ref": bp.derive_opaque_invoice_ref(inv_id),
                "payment_identity": bp.derive_payment_identity(inv_id),
                "provider_payment_id": "prov_tx_disabled_01",
                "amount_minor": invoice_view["total_minor"],
                "currency": invoice_view["currency"],
            }
        ).encode("utf-8")
        sig = bp.sign_provider_webhook_payload(raw_body=payload_bytes, secret=signing_key)

        resp = await client.post(
            "/v1/billing/provider/webhook",
            content=payload_bytes,
            headers={"Content-Type": "application/json", "X-Billing-Signature": sig},
        )
        assert resp.status_code == 503
        assert resp.json()["code"] == "capability_disabled"

    # Nothing written: invoice remains issued and zero payment records exist.
    inv_row = await session.get(Invoice, inv_id)
    assert inv_row is not None
    assert inv_row.status == INVOICE_ISSUED
    assert inv_row.work_hold_state == WORK_HOLD_HELD
    pay_count = await session.scalar(
        select(func.count()).select_from(PaymentRecord).where(PaymentRecord.invoice_id == inv_id)
    )
    assert pay_count == 0

    # DisabledPaymentProviderAdapter refuses every operation cleanly.
    adapter = bp.DEFAULT_DISABLED_PROVIDER_ADAPTER
    with pytest.raises(bp.ProviderCapabilityDisabledError):
        await adapter.create_payment_intent(bp.build_opaque_payment_intent_payload(inv_row))
    with pytest.raises(bp.ProviderCapabilityDisabledError):
        await adapter.reconcile_payment(payment_identity=bp.derive_payment_identity(inv_id))
    with pytest.raises(bp.ProviderCapabilityDisabledError):
        adapter.verify_webhook_signature(raw_body=payload_bytes, signature_header=sig)


async def test_quote_and_payment_state_never_change_ranking_or_match_order(
    session: AsyncSession,
):
    client_user = User(auth_subject="rank_client_" + uuid.uuid4().hex, display_name="Rank Client")
    session.add(client_user)
    await session.flush()

    matter = await inquiry_service.create_inquiry(
        session,
        owner_user_id=client_user.id,
        topic="commercial_contract_dispute",
        jurisdiction="uk",
    )

    # Create two verified published professionals with identical jurisdiction/practice areas;
    # alphabetical tie-breaking orders Alpha before Zeta.
    lawyer_a, agent_a, prof_a, _cfg_a = await published_professional(
        session,
        jurisdictions=("uk",),
        action_modes={"service_query": "human_required"},
    )
    lawyer_a.display_name = "Alpha Chambers"
    agent_a.display_name = "Alpha Chambers"
    prof_a.display_name = "Alpha Chambers"
    prof_a.practice_areas = ["commercial_contract_dispute"]

    lawyer_z, agent_z, prof_z, _cfg_z = await published_professional(
        session,
        jurisdictions=("uk",),
        action_modes={"service_query": "human_required"},
    )
    lawyer_z.display_name = "Zeta Chambers"
    agent_z.display_name = "Zeta Chambers"
    prof_z.display_name = "Zeta Chambers"
    prof_z.practice_areas = ["commercial_contract_dispute"]
    await session.commit()

    async with await _http_client(session, settings_obj=_test_settings()) as client:
        before_matches = (
            await client.get(
                f"/v1/lawyer-matches?matter_id={matter.id}",
                headers=auth_headers(client_user.auth_subject),
            )
        )
        assert before_matches.status_code == 200
        before_order = [m["agent_id"] for m in before_matches.json()["matches"]]
        before_reasons = {m["agent_id"]: m["reasons"] for m in before_matches.json()["matches"]}
        assert agent_a.id in before_order and agent_z.id in before_order
        assert before_order.index(agent_a.id) < before_order.index(agent_z.id)

        before_registry = (
            await client.get(
                "/v1/agent-registry",
                headers=auth_headers(client_user.auth_subject),
            )
        )
        assert before_registry.status_code == 200
        before_reg_ids = [a["agent_id"] for a in before_registry.json()["agents"]]

        # Enable billing and complete a high-value paid invoice for Zeta Chambers ONLY.
        await svc.upsert_billing_settings(
            session,
            agent_id=agent_z.id,
            user_id=lawyer_z.id,
            enabled=True,
            payment_instructions="Direct bank transfer.",
        )
        await session.commit()

        _q, invoice_view = await _issue_invoice_via_api(
            client,
            matter_id=matter.id,
            payee_agent_id=agent_z.id,
            lawyer_sub=lawyer_z.auth_subject,
            client_sub=client_user.auth_subject,
            total_minor=990000,
            currency="GBP",
        )
        confirm_resp = await client.post(
            f"/v1/invoices/{invoice_view['id']}/confirm-payment",
            headers=auth_headers(lawyer_z.auth_subject),
            json={
                "amount_minor": 990000,
                "currency": "GBP",
                "payment_reference": "BANK-REF-ZETA-001",
                "operation_id": "op_pay_" + uuid.uuid4().hex,
            },
        )
        assert confirm_resp.status_code == 200
        assert confirm_resp.json()["invoice"]["status"] == INVOICE_PAID

        # Re-query matches and registry: order and reasons must be strictly identical.
        after_matches = await client.get(
            f"/v1/lawyer-matches?matter_id={matter.id}",
            headers=auth_headers(client_user.auth_subject),
        )
        assert after_matches.status_code == 200
        after_order = [m["agent_id"] for m in after_matches.json()["matches"]]
        after_reasons = {m["agent_id"]: m["reasons"] for m in after_matches.json()["matches"]}
        assert after_order == before_order
        assert after_reasons == before_reasons

        after_registry = await client.get(
            "/v1/agent-registry",
            headers=auth_headers(client_user.auth_subject),
        )
        assert after_registry.status_code == 200
        assert [a["agent_id"] for a in after_registry.json()["agents"]] == before_reg_ids


# --- Group 11.1-11.2: Minimal Opaque Payload & Verified Webhook Reconciliation ---


async def test_opaque_payment_intent_payload_strict_minimal_keys_and_integer_money(
    session: AsyncSession,
):
    client_user, matter, lawyer, prof_agent, _profile = await _setup_billing_actors(
        session,
        client_name="Sensitive Client Name XYZ",
        firm_name="Sensitive Firm Name QWE",
    )
    async with await _http_client(session, settings_obj=_test_settings()) as client:
        _q, invoice_view = await _issue_invoice_via_api(
            client,
            matter_id=matter.id,
            payee_agent_id=prof_agent.id,
            lawyer_sub=lawyer.auth_subject,
            client_sub=client_user.auth_subject,
            total_minor=42500,
            currency="EUR",
        )

    invoice = await session.get(Invoice, invoice_view["id"])
    assert invoice is not None

    payload = bp.build_opaque_payment_intent_payload(invoice)
    assert frozenset(payload.keys()) == bp.OPAQUE_PAYLOAD_ALLOWED_KEYS
    assert type(payload["amount_minor"]) is int
    assert payload["amount_minor"] == 42500
    assert payload["currency"] == "EUR"
    assert payload["opaque_invoice_ref"] == bp.derive_opaque_invoice_ref(invoice.id)
    assert payload["payment_identity"] == bp.derive_payment_identity(invoice.id)
    # Deterministic stable identity across repeated calls for the same invoice.
    assert payload == bp.build_opaque_payment_intent_payload(invoice)

    serialized = json.dumps(payload)
    for forbidden in (
        "Sensitive Client Name XYZ",
        "Sensitive Firm Name QWE",
        invoice.invoice_number,
        invoice.matter_id,
        invoice.quoted_work_title,
        invoice.quoted_work_summary,
        invoice.payer_user_id,
        invoice.payee_principal_key,
    ):
        assert forbidden not in serialized

    # Float amount must be refused even on a synthetic invoice object.
    invoice.total_minor = 425.00  # type: ignore[assignment]
    with pytest.raises(svc.BillingInputError):
        bp.build_opaque_payment_intent_payload(invoice)


async def test_webhook_rejects_missing_invalid_tampered_and_stale_signatures_with_401(
    session: AsyncSession,
):
    client_user, matter, lawyer, prof_agent, _profile = await _setup_billing_actors(session)
    signing_key = "hmac_key_sig_" + uuid.uuid4().hex
    wrong_key = "hmac_key_wrong_" + uuid.uuid4().hex
    live_s = _test_settings(
        billing_live_provider_enabled=True,
        billing_provider_webhook_secret=signing_key,
    )

    async with await _http_client(session, settings_obj=live_s) as client:
        _q, invoice_view = await _issue_invoice_via_api(
            client,
            matter_id=matter.id,
            payee_agent_id=prof_agent.id,
            lawyer_sub=lawyer.auth_subject,
            client_sub=client_user.auth_subject,
            total_minor=35000,
            currency="GBP",
        )
        inv_id = invoice_view["id"]
        body_dict = {
            "event_id": "evt_sig_" + uuid.uuid4().hex,
            "event_type": "payment.succeeded",
            "opaque_invoice_ref": bp.derive_opaque_invoice_ref(inv_id),
            "payment_identity": bp.derive_payment_identity(inv_id),
            "provider_payment_id": "prov_tx_sig_01",
            "amount_minor": 35000,
            "currency": "GBP",
        }
        raw_body = json.dumps(body_dict).encode("utf-8")

        # 1. Missing signature header -> 401
        r_missing = await client.post(
            "/v1/billing/provider/webhook",
            content=raw_body,
            headers={"Content-Type": "application/json"},
        )
        assert r_missing.status_code == 401
        assert r_missing.json()["code"] == "invalid_webhook_signature"

        # 2. Signed with wrong key -> 401
        wrong_sig = bp.sign_provider_webhook_payload(raw_body=raw_body, secret=wrong_key)
        r_wrong = await client.post(
            "/v1/billing/provider/webhook",
            content=raw_body,
            headers={"Content-Type": "application/json", "X-Billing-Signature": wrong_sig},
        )
        assert r_wrong.status_code == 401
        assert r_wrong.json()["code"] == "invalid_webhook_signature"

        # 3. Valid signature for original body, then body tampered -> 401
        valid_sig = bp.sign_provider_webhook_payload(raw_body=raw_body, secret=signing_key)
        tampered_body = json.dumps({**body_dict, "amount_minor": 35001}).encode("utf-8")
        r_tampered = await client.post(
            "/v1/billing/provider/webhook",
            content=tampered_body,
            headers={"Content-Type": "application/json", "X-Billing-Signature": valid_sig},
        )
        assert r_tampered.status_code == 401
        assert r_tampered.json()["code"] == "invalid_webhook_signature"

        # 4. Stale timestamp outside 300s replay window -> 401
        stale_ts = bp._current_unix_seconds() - 600
        stale_sig = bp.sign_provider_webhook_payload(
            raw_body=raw_body, secret=signing_key, timestamp=stale_ts
        )
        r_stale = await client.post(
            "/v1/billing/provider/webhook",
            content=raw_body,
            headers={"Content-Type": "application/json", "X-Billing-Signature": stale_sig},
        )
        assert r_stale.status_code == 401
        assert r_stale.json()["code"] == "invalid_webhook_signature"

        # 5. Far-future timestamp outside replay window -> 401
        future_ts = bp._current_unix_seconds() + 600
        future_sig = bp.sign_provider_webhook_payload(
            raw_body=raw_body, secret=signing_key, timestamp=future_ts
        )
        r_future = await client.post(
            "/v1/billing/provider/webhook",
            content=raw_body,
            headers={"Content-Type": "application/json", "X-Billing-Signature": future_sig},
        )
        assert r_future.status_code == 401
        assert r_future.json()["code"] == "invalid_webhook_signature"

    # Invoice remains unpaid and untouched after all rejected webhook attempts.
    inv_row = await session.get(Invoice, inv_id)
    assert inv_row is not None
    assert inv_row.status == INVOICE_ISSUED
    assert inv_row.work_hold_state == WORK_HOLD_HELD
    pay_count = await session.scalar(
        select(func.count()).select_from(PaymentRecord).where(PaymentRecord.invoice_id == inv_id)
    )
    assert pay_count == 0


async def test_verified_webhook_reconciles_idempotently_and_rejects_mismatches(
    session: AsyncSession,
):
    client_user, matter, lawyer, prof_agent, _profile = await _setup_billing_actors(session)
    signing_key = "hmac_key_reconcile_" + uuid.uuid4().hex
    live_s = _test_settings(
        billing_live_provider_enabled=True,
        billing_provider_webhook_secret=signing_key,
    )

    async with await _http_client(session, settings_obj=live_s) as client:
        _q, invoice_view = await _issue_invoice_via_api(
            client,
            matter_id=matter.id,
            payee_agent_id=prof_agent.id,
            lawyer_sub=lawyer.auth_subject,
            client_sub=client_user.auth_subject,
            total_minor=50000,
            currency="GBP",
        )
        inv_id = invoice_view["id"]
        opaque_ref = bp.derive_opaque_invoice_ref(inv_id)
        pay_identity = bp.derive_payment_identity(inv_id)

        async def _post_signed(payload_obj: dict[str, Any]) -> httpx.Response:
            raw = json.dumps(payload_obj).encode("utf-8")
            sig = bp.sign_provider_webhook_payload(raw_body=raw, secret=signing_key)
            return await client.post(
                "/v1/billing/provider/webhook",
                content=raw,
                headers={"Content-Type": "application/json", "X-Billing-Signature": sig},
            )

        # 1. Uncertain result leaves invoice issued and creates zero PaymentRecord.
        uncertain_payload = {
            "event_id": "evt_uncertain_1",
            "event_type": "payment.uncertain",
            "opaque_invoice_ref": opaque_ref,
            "payment_identity": pay_identity,
            "provider_payment_id": "prov_tx_reconcile_01",
            "amount_minor": 50000,
            "currency": "GBP",
        }
        r_uncertain = await _post_signed(uncertain_payload)
        assert r_uncertain.status_code == 200
        assert r_uncertain.json()["status"] == "uncertain"
        assert r_uncertain.json()["invoice_status"] == INVOICE_ISSUED
        assert r_uncertain.json()["payment_id"] is None
        assert r_uncertain.json()["idempotent_replay"] is False

        # Replaying uncertain event is idempotent.
        r_uncertain_replay = await _post_signed(uncertain_payload)
        assert r_uncertain_replay.status_code == 200
        assert r_uncertain_replay.json()["idempotent_replay"] is True

        # 2. Wrong payment_identity -> 409 payment_identity_mismatch
        r_bad_id = await _post_signed(
            {
                "event_id": "evt_bad_identity",
                "event_type": "payment.succeeded",
                "opaque_invoice_ref": opaque_ref,
                "payment_identity": "pay_" + "0" * 32,
                "provider_payment_id": "prov_tx_reconcile_01",
                "amount_minor": 50000,
                "currency": "GBP",
            }
        )
        assert r_bad_id.status_code == 409
        assert r_bad_id.json()["code"] == "payment_identity_mismatch"

        # 3. Mismatched amount -> 409 amount_mismatch; invoice stays issued!
        r_mismatch_amt = await _post_signed(
            {
                "event_id": "evt_bad_amount",
                "event_type": "payment.succeeded",
                "opaque_invoice_ref": opaque_ref,
                "payment_identity": pay_identity,
                "provider_payment_id": "prov_tx_reconcile_01",
                "amount_minor": 49900,
                "currency": "GBP",
            }
        )
        assert r_mismatch_amt.status_code == 409
        assert r_mismatch_amt.json()["code"] == "amount_mismatch"

        # 4. Mismatched currency -> 409 amount_mismatch; invoice stays issued!
        r_mismatch_cur = await _post_signed(
            {
                "event_id": "evt_bad_currency",
                "event_type": "payment.succeeded",
                "opaque_invoice_ref": opaque_ref,
                "payment_identity": pay_identity,
                "provider_payment_id": "prov_tx_reconcile_01",
                "amount_minor": 50000,
                "currency": "EUR",
            }
        )
        assert r_mismatch_cur.status_code == 409
        assert r_mismatch_cur.json()["code"] == "amount_mismatch"

        # 5. Float amount in raw JSON -> 422 billing_input_invalid!
        r_float = await _post_signed(
            {
                "event_id": "evt_float",
                "event_type": "payment.succeeded",
                "opaque_invoice_ref": opaque_ref,
                "payment_identity": pay_identity,
                "provider_payment_id": "prov_tx_reconcile_01",
                "amount_minor": 50000.0,
                "currency": "GBP",
            }
        )
        assert r_float.status_code == 422
        assert r_float.json()["code"] == "billing_input_invalid"

        # Verify invoice is STILL issued with zero PaymentRecords.
        inv_check = await client.get(
            f"/v1/invoices/{inv_id}", headers=auth_headers(client_user.auth_subject)
        )
        assert inv_check.status_code == 200
        assert inv_check.json()["status"] == INVOICE_ISSUED
        assert inv_check.json()["work_hold_state"] == WORK_HOLD_HELD
        assert inv_check.json()["payment"] is None

        # 6. Verified exact-amount webhook -> marks invoice paid and releases work hold!
        exact_payload = {
            "event_id": "evt_paid_exact_1",
            "event_type": "payment.succeeded",
            "opaque_invoice_ref": opaque_ref,
            "payment_identity": pay_identity,
            "provider_payment_id": "prov_tx_reconcile_01",
            "amount_minor": 50000,
            "currency": "GBP",
        }
        r_paid = await _post_signed(exact_payload)
        assert r_paid.status_code == 200, r_paid.text
        paid_body = r_paid.json()
        assert paid_body["status"] == "paid"
        assert paid_body["idempotent_replay"] is False
        assert paid_body["invoice_status"] == INVOICE_PAID
        assert paid_body["payment_identity"] == pay_identity
        first_payment_id = paid_body["payment_id"]
        assert first_payment_id is not None

        # 7. Exact replay (same event_id) AND duplicate delivery (new event_id, same payment):
        r_replay_1 = await _post_signed(exact_payload)
        assert r_replay_1.status_code == 200
        assert r_replay_1.json()["idempotent_replay"] is True
        assert r_replay_1.json()["payment_id"] == first_payment_id

        r_replay_2 = await _post_signed({**exact_payload, "event_id": "evt_paid_exact_retry_2"})
        assert r_replay_2.status_code == 200
        assert r_replay_2.json()["idempotent_replay"] is True
        assert r_replay_2.json()["payment_id"] == first_payment_id

        # 8. Receipt is now downloadable in JSON and HTML with payment_step="provider".
        receipt_json = await client.get(
            f"/v1/invoices/{inv_id}/receipt?format=json",
            headers=auth_headers(client_user.auth_subject),
        )
        assert receipt_json.status_code == 200
        assert receipt_json.json()["payment"]["payment_step"] == PAYMENT_STEP_PROVIDER
        assert receipt_json.json()["payment"]["payment_reference"] == "prov_tx_reconcile_01"

        receipt_html = await client.get(
            f"/v1/invoices/{inv_id}/receipt?format=html",
            headers=auth_headers(client_user.auth_subject),
        )
        assert receipt_html.status_code == 200
        assert "prov_tx_reconcile_01" in receipt_html.text

    # Database assertions: strictly ONE PaymentRecord and ONE payment_confirmed event.
    session.expire_all()
    inv_row = await session.get(Invoice, inv_id)
    assert inv_row is not None
    assert inv_row.status == INVOICE_PAID
    assert inv_row.work_hold_state == WORK_HOLD_RELEASED

    payments = (
        await session.execute(select(PaymentRecord).where(PaymentRecord.invoice_id == inv_id))
    ).scalars().all()
    assert len(payments) == 1
    assert payments[0].id == first_payment_id
    assert payments[0].payment_step == PAYMENT_STEP_PROVIDER
    assert payments[0].operation_id == pay_identity
    assert payments[0].provider_payment_id == "prov_tx_reconcile_01"
    assert payments[0].amount_minor == 50000

    confirmed_events = (
        await session.execute(
            select(InvoiceEvent).where(
                InvoiceEvent.invoice_id == inv_id,
                InvoiceEvent.event_kind == "payment_confirmed",
            )
        )
    ).scalars().all()
    assert len(confirmed_events) == 1


# --- Group 12.2: Property 10 Zero-PII Leak Test ---


async def test_property_10_zero_pii_canary_leak_across_full_billing_flow(
    session: AsyncSession,
):
    canary_fact_1 = "CANARY_FACT_SEVERANCE_981723"
    canary_fact_2 = "CANARY_FACT_WHISTLEBLOWER_442910"
    canary_doc_filename = "canary_board_minutes_77412.pdf"
    canary_doc_assertion = "CANARY_DOC_CLAUSE_RESTRICTIVE_663219"
    canary_adverse_party = "CANARY_ADVERSE_PARTY_OMEGACORP_55129"
    all_canaries = (
        canary_fact_1,
        canary_fact_2,
        canary_doc_filename,
        canary_doc_assertion,
        canary_adverse_party,
    )

    client_display_name = "CANARY_CLIENT_NAME_88123"
    firm_display_name = "CANARY_FIRM_NAME_77445"

    client_user, matter, lawyer, prof_agent, _profile = await _setup_billing_actors(
        session,
        client_name=client_display_name,
        firm_name=firm_display_name,
    )

    # Seed private matter facts, private document extraction/fact, and conflict-screening party.
    session.add_all(
        [
            Fact(
                inquiry_id=matter.id,
                key="severance_claim",
                value=canary_fact_1,
                origin="user_assertion",
                confirmation_state="confirmed",
            ),
            Fact(
                inquiry_id=matter.id,
                key="protected_disclosure",
                value=canary_fact_2,
                origin="extracted",
                confirmation_state="candidate",
            ),
        ]
    )
    doc = PrivateDocument(owner_user_id=client_user.id, matter_id=matter.id, state="active")
    session.add(doc)
    await session.flush()
    ver = PrivateDocumentVersion(
        owner_user_id=client_user.id,
        matter_id=matter.id,
        document_id=doc.id,
        sha256=hashlib.sha256(canary_doc_filename.encode()).hexdigest(),
        detected_type="pdf",
        state="ready",
    )
    session.add(ver)
    await session.flush()
    ext = ExtractionVersion(
        owner_user_id=client_user.id,
        matter_id=matter.id,
        document_version_id=ver.id,
        document_sha256=ver.sha256 or "",
        parser_version="test-1",
        extraction_hash=hashlib.sha256(canary_doc_assertion.encode()).hexdigest(),
        status="complete",
        text_content=f"{canary_doc_filename}: {canary_doc_assertion}",
    )
    session.add(ext)
    await session.flush()
    anchor = PrivateDocumentAnchor(
        owner_user_id=client_user.id,
        matter_id=matter.id,
        extraction_version_id=ext.id,
        block_kind="paragraph",
        block_ref="p1",
        byte_start=0,
        byte_end=40,
        quote_hash=hashlib.sha256(canary_doc_assertion.encode()).hexdigest(),
    )
    session.add(anchor)
    await session.flush()
    session.add(
        DocumentFact(
            owner_user_id=client_user.id,
            matter_id=matter.id,
            anchor_id=anchor.id,
            assertion=canary_doc_assertion,
            state="confirmed",
        )
    )
    session.add(
        ConflictScreening(
            matter_id=matter.id,
            owner_user_id=client_user.id,
            recipient_agent_id=prof_agent.id,
            client_request_id=uuid.uuid4().hex,
            state="cleared",
            package={
                "parties": [
                    [client_display_name, "client"],
                    [canary_adverse_party, "opposing_party"],
                ]
            },
            package_hash=hashlib.sha256(canary_adverse_party.encode()).hexdigest(),
            expires_at=datetime.now(UTC) + timedelta(days=30),
            decided_by_user_id=lawyer.id,
            decided_at=datetime.now(UTC),
            reason_code="no_conflict_found",
        )
    )
    await session.commit()

    signing_key = "hmac_key_prop10_" + uuid.uuid4().hex
    live_s = _test_settings(
        billing_live_provider_enabled=True,
        billing_provider_webhook_secret=signing_key,
    )

    urls_visited: list[str] = []

    async with await _http_client(session, settings_obj=live_s) as client:
        # Step A: Active guard refuses embedding ANY canary string into a quote.
        for idx, canary in enumerate(all_canaries):
            leak_attempt = await client.post(
                "/v1/quotes",
                headers=auth_headers(lawyer.auth_subject),
                json={
                    "matter_id": matter.id,
                    "payee_agent_id": prof_agent.id,
                    "quoted_work_title": f"Review regarding {canary}",
                    "quoted_work_description": "Fixed-fee review.",
                    "total_minor": 20000,
                    "currency": "GBP",
                    "terms": "Fixed fee only.",
                    "expires_at": (datetime.now(UTC) + timedelta(days=5)).isoformat(),
                    "operation_id": f"op_leak_{idx}_{uuid.uuid4().hex}",
                },
            )
            assert leak_attempt.status_code == 422, f"Canary {canary} was not blocked!"
            assert leak_attempt.json()["code"] == "billing_privacy_violation"

        # Step B: Run full clean quote -> approve -> send -> accept -> invoice flow.
        quote_view, invoice_view = await _issue_invoice_via_api(
            client,
            matter_id=matter.id,
            payee_agent_id=prof_agent.id,
            lawyer_sub=lawyer.auth_subject,
            client_sub=client_user.auth_subject,
            total_minor=60000,
            currency="GBP",
        )
        quote_id = quote_view["id"]
        invoice_id = invoice_view["id"]
        urls_visited.extend(
            [
                "/v1/quotes",
                f"/v1/quotes/{quote_id}/approve",
                f"/v1/quotes/{quote_id}/accept",
            ]
        )

        # Step C: Build opaque provider payment intent payload.
        inv_row = await session.get(Invoice, invoice_id)
        assert inv_row is not None
        opaque_payload = bp.build_opaque_payment_intent_payload(inv_row)

        # Step D: Attempt webhook with canary inside provider_payment_id -> actively blocked!
        bad_wh = json.dumps(
            {
                "event_id": "evt_canary_ref",
                "event_type": "payment.succeeded",
                "opaque_invoice_ref": opaque_payload["opaque_invoice_ref"],
                "payment_identity": opaque_payload["payment_identity"],
                "provider_payment_id": f"ref-{canary_fact_1}",
                "amount_minor": 60000,
                "currency": "GBP",
            }
        ).encode("utf-8")
        bad_wh_sig = bp.sign_provider_webhook_payload(raw_body=bad_wh, secret=signing_key)
        r_bad_wh = await client.post(
            "/v1/billing/provider/webhook",
            content=bad_wh,
            headers={"Content-Type": "application/json", "X-Billing-Signature": bad_wh_sig},
        )
        assert r_bad_wh.status_code == 422
        assert r_bad_wh.json()["code"] == "billing_privacy_violation"

        # Step E: Reconcile clean verified provider webhook.
        wh_url = "/v1/billing/provider/webhook"
        urls_visited.append(wh_url)
        clean_wh = json.dumps(
            {
                "event_id": "evt_clean_" + uuid.uuid4().hex[:12],
                "event_type": "payment.succeeded",
                "opaque_invoice_ref": opaque_payload["opaque_invoice_ref"],
                "payment_identity": opaque_payload["payment_identity"],
                "provider_payment_id": "prov_clean_ref_88412",
                "amount_minor": 60000,
                "currency": "GBP",
            }
        ).encode("utf-8")
        clean_wh_sig = bp.sign_provider_webhook_payload(raw_body=clean_wh, secret=signing_key)
        wh_resp = await client.post(
            wh_url,
            content=clean_wh,
            headers={"Content-Type": "application/json", "X-Billing-Signature": clean_wh_sig},
        )
        assert wh_resp.status_code == 200, wh_resp.text
        assert wh_resp.json()["invoice_status"] == INVOICE_PAID

        # Step F: Fetch invoice view and all downloadable invoice & receipt formats.
        collected_surfaces: dict[str, str] = {
            "quote_view": json.dumps(quote_view),
            "invoice_view_on_accept": json.dumps(invoice_view),
            "opaque_provider_payload": json.dumps(opaque_payload),
            "webhook_response": wh_resp.text,
        }
        for label, url in (
            ("invoice_get", f"/v1/invoices/{invoice_id}"),
            ("invoice_doc_json", f"/v1/invoices/{invoice_id}/document?format=json"),
            ("invoice_doc_html", f"/v1/invoices/{invoice_id}/document?format=html"),
            ("invoice_doc_text", f"/v1/invoices/{invoice_id}/document?format=text"),
            ("receipt_json", f"/v1/invoices/{invoice_id}/receipt?format=json"),
            ("receipt_html", f"/v1/invoices/{invoice_id}/receipt?format=html"),
            ("receipt_text", f"/v1/invoices/{invoice_id}/receipt?format=text"),
        ):
            urls_visited.append(url)
            resp = await client.get(url, headers=auth_headers(client_user.auth_subject))
            assert resp.status_code == 200, f"{label} failed: {resp.text}"
            collected_surfaces[label] = resp.text

    # Step G: Inspect persisted DB billing records directly.
    matter_id = matter.id
    session.expire_all()
    db_invoice = await session.get(Invoice, invoice_id)
    assert db_invoice is not None
    db_payment = (
        await session.execute(select(PaymentRecord).where(PaymentRecord.invoice_id == invoice_id))
    ).scalar_one()
    db_events = (
        await session.execute(select(InvoiceEvent).where(InvoiceEvent.invoice_id == invoice_id))
    ).scalars().all()
    db_timeline = (
        await session.execute(
            select(BillingTimelineEvent).where(BillingTimelineEvent.matter_id == matter_id)
        )
    ).scalars().all()

    collected_surfaces["db_invoice"] = json.dumps(
        {
            "invoice_number": db_invoice.invoice_number,
            "quoted_work_title": db_invoice.quoted_work_title,
            "quoted_work_summary": db_invoice.quoted_work_summary,
            "tax_lines": db_invoice.tax_lines,
            "payment_instructions": db_invoice.payment_instructions,
            "void_reason": db_invoice.void_reason,
            "undelivered_notes": db_invoice.undelivered_notes,
        }
    )
    collected_surfaces["db_payment"] = json.dumps(
        {
            "payment_step": db_payment.payment_step,
            "payment_reference": db_payment.payment_reference,
            "provider_payment_id": db_payment.provider_payment_id,
            "operation_id": db_payment.operation_id,
        }
    )
    collected_surfaces["db_invoice_events"] = json.dumps(
        [
            {"event_kind": e.event_kind, "reason": e.reason, "metadata": e.metadata_json}
            for e in db_events
        ]
    )
    collected_surfaces["db_timeline_events"] = json.dumps(
        [
            {"event_kind": t.event_kind, "reason_code": t.reason_code, "plain_label": t.plain_label}
            for t in db_timeline
        ]
    )
    collected_surfaces["urls"] = "\n".join(urls_visited)

    # Assert ZERO matter/document/third-party canary strings appear anywhere.
    for surface_name, content in collected_surfaces.items():
        lowered = content.lower()
        for canary in all_canaries:
            assert canary.lower() not in lowered, (
                f"Property 10 violation: canary '{canary}' leaked into '{surface_name}'"
            )

    # Assert even payer/payee names NEVER appear in opaque provider payload or webhook response.
    for provider_surface in ("opaque_provider_payload", "webhook_response"):
        text = collected_surfaces[provider_surface]
        assert client_display_name not in text
        assert firm_display_name not in text
