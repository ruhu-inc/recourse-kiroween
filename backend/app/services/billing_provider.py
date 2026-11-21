"""Payment provider adapter seam, webhook verification, and billing capabilities.

Implements billing Groups 10.1 and 11.1-11.2:
- Live payment provider capability is strictly disabled by default.
- Pluggable `PaymentProviderAdapter` protocol behind the replaceable payment step.
- Minimal opaque payload builder (`build_opaque_payment_intent_payload`): transmits
  ONLY amount_minor, currency, opaque_invoice_ref, payer_payment_id,
  payee_payment_id, and payment_identity — never client names, matter facts,
  or document content.
- Constant-time HMAC-SHA256 webhook signature verification with timestamp replay
  window enforcement.
- Idempotent webhook reconciliation under one stable payment identity per invoice:
  marks an invoice paid ONLY on verified exact-invoice and exact-amount match.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import time
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.billing import (
    INVOICE_PAID,
    PAYMENT_STEP_PROVIDER,
    WORK_HOLD_HELD,
    WORK_HOLD_RELEASED,
    Invoice,
    InvoiceEvent,
    PaymentRecord,
    Quote,
)
from app.models.identity import AgentIdentity
from app.services import billing as svc
from app.services import professional_service
from app.services.task_service import database_time

CapabilityState = Literal["not_built", "disabled", "blocked", "available"]

DEFAULT_WEBHOOK_TOLERANCE_SECONDS = 300

OPAQUE_PAYLOAD_ALLOWED_KEYS = frozenset(
    {
        "amount_minor",
        "currency",
        "opaque_invoice_ref",
        "payer_payment_id",
        "payee_payment_id",
        "payment_identity",
    }
)

BILLING_CAPABILITIES_NOTE = (
    "Manual payment confirmation is available; live provider charging is disabled by default. "
    "No AI agent can approve or accept quotes, confirm payments, issue refunds, or move money."
)

_HEX_DIGEST_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_OPAQUE_INVOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_INT_TIMESTAMP_RE = re.compile(r"^[0-9]{1,18}$")


# --- Domain Errors ---


class ProviderCapabilityDisabledError(svc.BillingUnavailableError):
    """Live payment provider capability is disabled (maps to 503)."""

    code = "capability_disabled"


class InvalidWebhookSignatureError(svc.BillingError):
    """Provider webhook signature is missing, malformed, stale, or invalid (maps to 401)."""

    code = "invalid_webhook_signature"


class PaymentIdentityMismatchError(svc.BillingError):
    """Webhook payment_identity does not match the invoice's stable identity (maps to 409)."""

    code = "payment_identity_mismatch"


# --- Honest Capability Reporting (Group 10.1) ---


def build_billing_capabilities(settings: Settings) -> dict[str, Any]:
    """Return honest typed capability status without exposing any secret values."""
    webhook_configured = bool(settings.billing_provider_webhook_secret.strip())
    provider_state: CapabilityState
    if not settings.billing_live_provider_enabled:
        provider_state = "disabled"
    elif not webhook_configured:
        # Never report available from a setting alone (billing Req 16.2).
        provider_state = "blocked"
    else:
        provider_state = "available"

    live_charging_enabled = bool(settings.billing_live_provider_enabled and webhook_configured)
    capabilities: dict[str, CapabilityState] = {
        "billing.quotes": "available",
        "billing.manual_payments": "available",
        "billing.provider_payments": provider_state,
    }
    return {
        "capabilities": capabilities,
        "live_charging_enabled": live_charging_enabled,
        "agent_money_actions_allowed": False,
        "note": BILLING_CAPABILITIES_NOTE,
    }


# --- Opaque Identity & Payload Construction (Group 11.1, Req 12.3) ---


def derive_opaque_invoice_ref(invoice_id: str) -> str:
    """Build an opaque, content-free invoice reference from the unguessable invoice id."""
    cleaned = (invoice_id or "").strip()
    if not _OPAQUE_INVOICE_ID_RE.fullmatch(cleaned):
        raise svc.BillingInputError("Invoice id must be an opaque alphanumeric identifier.")
    return f"inv_{cleaned}"


def parse_opaque_invoice_ref(opaque_invoice_ref: str) -> str:
    """Extract the underlying invoice id from an opaque invoice reference."""
    cleaned = (opaque_invoice_ref or "").strip()
    if not cleaned.startswith("inv_"):
        raise svc.BillingInputError("opaque_invoice_ref must start with 'inv_'.")
    invoice_id = cleaned.removeprefix("inv_")
    if not _OPAQUE_INVOICE_ID_RE.fullmatch(invoice_id):
        raise svc.BillingInputError("opaque_invoice_ref is malformed.")
    return invoice_id


def derive_payment_identity(invoice_id: str) -> str:
    """Derive one stable, deterministic payment identity per invoice."""
    cleaned = (invoice_id or "").strip()
    if not _OPAQUE_INVOICE_ID_RE.fullmatch(cleaned):
        raise svc.BillingInputError("Invoice id must be an opaque alphanumeric identifier.")
    digest = hashlib.sha256(f"recourse:payment:{cleaned}".encode()).hexdigest()[:32]
    return f"pay_{digest}"


def derive_payer_payment_id(payer_user_id: str) -> str:
    """Derive an opaque, non-PII payer payment identifier."""
    cleaned = (payer_user_id or "").strip()
    if not cleaned:
        raise svc.BillingInputError("payer_user_id is required.")
    digest = hashlib.sha256(f"recourse:payer:{cleaned}".encode()).hexdigest()[:24]
    return f"pyr_{digest}"


def derive_payee_payment_id(payee_principal_key: str) -> str:
    """Derive an opaque, non-PII payee payment identifier."""
    cleaned = (payee_principal_key or "").strip()
    if not cleaned:
        raise svc.BillingInputError("payee_principal_key is required.")
    digest = hashlib.sha256(f"recourse:payee:{cleaned}".encode()).hexdigest()[:24]
    return f"pye_{digest}"


def build_opaque_payment_intent_payload(invoice: Invoice) -> dict[str, int | str]:
    """Construct the minimal provider intent payload with strictly zero PII or matter data.

    Allowed fields ONLY:
    - amount_minor (strict integer minor units, never float)
    - currency (3-letter uppercase ISO-4217)
    - opaque_invoice_ref
    - payer_payment_id
    - payee_payment_id
    - payment_identity
    """
    amount_minor = svc._require_minor_int(invoice.total_minor, "amount_minor")
    currency = svc._require_currency(invoice.currency)
    payload: dict[str, int | str] = {
        "amount_minor": amount_minor,
        "currency": currency,
        "opaque_invoice_ref": derive_opaque_invoice_ref(invoice.id),
        "payer_payment_id": derive_payer_payment_id(invoice.payer_user_id),
        "payee_payment_id": derive_payee_payment_id(invoice.payee_principal_key),
        "payment_identity": derive_payment_identity(invoice.id),
    }
    assert frozenset(payload.keys()) == OPAQUE_PAYLOAD_ALLOWED_KEYS
    return payload


# --- Pluggable Provider Adapter Protocol (Group 11.1) ---


@dataclass(frozen=True)
class ProviderIntentResult:
    payment_identity: str
    provider_intent_id: str
    status: Literal["pending", "requires_action", "succeeded", "failed", "uncertain"]
    opaque_invoice_ref: str
    amount_minor: int
    currency: str


@dataclass(frozen=True)
class ProviderReconciliationResult:
    payment_identity: str
    provider_payment_id: str
    opaque_invoice_ref: str
    amount_minor: int
    currency: str
    status: Literal["paid", "pending", "failed", "uncertain"]


class PaymentProviderAdapter(Protocol):
    """Pluggable provider adapter seam behind the replaceable billing payment step."""

    provider_name: str

    async def create_payment_intent(
        self, payload: dict[str, int | str]
    ) -> ProviderIntentResult: ...

    async def reconcile_payment(
        self, *, payment_identity: str
    ) -> ProviderReconciliationResult: ...

    def verify_webhook_signature(
        self,
        *,
        raw_body: bytes,
        signature_header: str | None,
        timestamp_header: str | None = None,
    ) -> int: ...


class DisabledPaymentProviderAdapter:
    """Fail-closed adapter used whenever live payment provider charging is disabled."""

    provider_name = "disabled"

    async def create_payment_intent(
        self, payload: dict[str, int | str]
    ) -> ProviderIntentResult:
        raise ProviderCapabilityDisabledError(
            "Live payment provider is disabled; manual confirmation must be used."
        )

    async def reconcile_payment(
        self, *, payment_identity: str
    ) -> ProviderReconciliationResult:
        raise ProviderCapabilityDisabledError(
            "Live payment provider is disabled; reconciliation is unavailable."
        )

    def verify_webhook_signature(
        self,
        *,
        raw_body: bytes,
        signature_header: str | None,
        timestamp_header: str | None = None,
    ) -> int:
        raise ProviderCapabilityDisabledError(
            "Live payment provider is disabled; webhooks are refused."
        )


DEFAULT_DISABLED_PROVIDER_ADAPTER = DisabledPaymentProviderAdapter()


# --- HMAC-SHA256 Webhook Signature Verification (Group 11.2) ---


def _current_unix_seconds() -> int:
    """Current UTC unix epoch in whole seconds using pure integer arithmetic."""
    return time.time_ns() // 1_000_000_000


def sign_provider_webhook_payload(
    *,
    raw_body: bytes,
    secret: str,
    timestamp: int | None = None,
) -> str:
    """Compute a `t=<unix_ts>,v1=<hex_hmac_sha256>` signature header for webhook payloads."""
    if not secret or not secret.strip():
        raise InvalidWebhookSignatureError("Webhook signing secret must not be empty.")
    ts = _current_unix_seconds() if timestamp is None else int(timestamp)
    signed_bytes = f"{ts}.".encode() + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_bytes, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


def _parse_signature_header(
    signature_header: str | None, timestamp_header: str | None
) -> tuple[int, str]:
    if not signature_header or not signature_header.strip():
        raise InvalidWebhookSignatureError("Missing provider webhook signature header.")

    raw_sig = signature_header.strip()
    parsed_ts: int | None = None
    parsed_digest: str | None = None

    if "," in raw_sig or raw_sig.startswith("t="):
        parts: dict[str, str] = {}
        for segment in raw_sig.split(","):
            piece = segment.strip()
            if not piece or "=" not in piece:
                raise InvalidWebhookSignatureError("Malformed webhook signature header.")
            key, val = piece.split("=", 1)
            key = key.strip()
            val = val.strip()
            if key in parts:
                raise InvalidWebhookSignatureError("Duplicate field in webhook signature header.")
            parts[key] = val
        ts_str = parts.get("t", "")
        v1_str = parts.get("v1", "")
        if not _INT_TIMESTAMP_RE.fullmatch(ts_str):
            raise InvalidWebhookSignatureError("Invalid timestamp in webhook signature header.")
        parsed_ts = int(ts_str)
        parsed_digest = v1_str
        if timestamp_header is not None and timestamp_header.strip():
            hdr_ts = timestamp_header.strip()
            if not _INT_TIMESTAMP_RE.fullmatch(hdr_ts) or int(hdr_ts) != parsed_ts:
                raise InvalidWebhookSignatureError(
                    "Webhook timestamp header does not match signature timestamp."
                )
    else:
        if not timestamp_header or not _INT_TIMESTAMP_RE.fullmatch(timestamp_header.strip()):
            raise InvalidWebhookSignatureError("Missing or invalid webhook timestamp header.")
        parsed_ts = int(timestamp_header.strip())
        parsed_digest = raw_sig.removeprefix("v1=").strip()

    if not parsed_digest or not _HEX_DIGEST_RE.fullmatch(parsed_digest):
        raise InvalidWebhookSignatureError("Malformed HMAC-SHA256 digest in webhook signature.")
    return parsed_ts, parsed_digest.lower()


def verify_provider_webhook_signature(
    *,
    raw_body: bytes,
    signature_header: str | None,
    secret: str,
    timestamp_header: str | None = None,
    tolerance_seconds: int = DEFAULT_WEBHOOK_TOLERANCE_SECONDS,
    now: int | None = None,
) -> int:
    """Verify HMAC-SHA256 signature and timestamp replay window in constant time."""
    if not secret or not secret.strip():
        raise InvalidWebhookSignatureError("Webhook verification secret is not configured.")
    if isinstance(tolerance_seconds, bool) or not isinstance(tolerance_seconds, int) or (
        tolerance_seconds < 0
    ):
        raise InvalidWebhookSignatureError("Invalid webhook replay tolerance.")

    ts, provided_digest = _parse_signature_header(signature_header, timestamp_header)
    current_ts = _current_unix_seconds() if now is None else int(now)
    if abs(current_ts - ts) > tolerance_seconds:
        raise InvalidWebhookSignatureError(
            "Webhook timestamp is outside the allowed replay window."
        )

    signed_bytes = f"{ts}.".encode() + raw_body
    expected_digest = hmac.new(secret.encode("utf-8"), signed_bytes, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_digest, provided_digest):
        raise InvalidWebhookSignatureError("Invalid provider webhook signature.")
    return ts


# --- Idempotent Webhook Reconciliation (Group 11.2, Req 6.4 & 6.7) ---


class ProviderWebhookPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=128)
    event_type: Literal[
        "payment.succeeded",
        "payment.pending",
        "payment.failed",
        "payment.uncertain",
    ]
    opaque_invoice_ref: str = Field(min_length=1, max_length=128)
    payment_identity: str = Field(min_length=1, max_length=128)
    provider_payment_id: str = Field(min_length=1, max_length=128)
    amount_minor: StrictInt = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    invoice_id: str | None = Field(default=None, min_length=1, max_length=64)


@dataclass(frozen=True)
class WebhookReconciliationOutcome:
    outcome: Literal["paid", "pending", "failed", "uncertain"]
    idempotent_replay: bool
    invoice: Invoice
    payment: PaymentRecord | None
    payment_identity: str


async def process_provider_webhook(
    session: AsyncSession,
    *,
    raw_body: bytes,
    signature_header: str | None,
    settings: Settings,
    timestamp_header: str | None = None,
    tolerance_seconds: int = DEFAULT_WEBHOOK_TOLERANCE_SECONDS,
    now_epoch: int | None = None,
    allow_disabled_override: bool = False,
) -> WebhookReconciliationOutcome:
    """Verify and idempotently reconcile a payment provider webhook against one invoice.

    Invariants:
    - Refuses with `ProviderCapabilityDisabledError` (503) when
      `settings.billing_live_provider_enabled` is False unless explicit test override.
    - Verifies constant-time HMAC-SHA256 signature and timestamp replay window before
      reading or writing any database state.
    - Marks an invoice `paid` ONLY on a verified `payment.succeeded` event matching the
      exact invoice, stable `payment_identity`, exact integer `amount_minor`, and exact
      `currency`.
    - Records at most ONE `PaymentRecord` per invoice under its stable `payment_identity`;
      replays return the original record without creating duplicates.
    - Uncertain, pending, or failed provider results never mark the invoice paid and never
      trigger a blind second charge.
    """
    if not settings.billing_live_provider_enabled and not allow_disabled_override:
        raise ProviderCapabilityDisabledError(
            "Live payment provider webhooks are disabled in this environment."
        )

    verify_provider_webhook_signature(
        raw_body=raw_body,
        signature_header=signature_header,
        secret=settings.billing_provider_webhook_secret,
        timestamp_header=timestamp_header,
        tolerance_seconds=tolerance_seconds,
        now=now_epoch,
    )

    try:
        payload = ProviderWebhookPayload.model_validate_json(raw_body)
    except ValidationError as exc:
        raise svc.BillingInputError("Provider webhook payload is not valid.") from exc

    amount_minor = svc._require_minor_int(payload.amount_minor, "amount_minor")
    currency = svc._require_currency(payload.currency)
    clean_event_id = svc._reject_payment_credentials(
        payload.event_id, "event_id", strict_ref=True
    )
    clean_provider_pid = svc._reject_payment_credentials(
        payload.provider_payment_id, "provider_payment_id", strict_ref=True
    )
    invoice_id = parse_opaque_invoice_ref(payload.opaque_invoice_ref)
    if payload.invoice_id is not None and payload.invoice_id != invoice_id:
        raise svc.BillingInputError(
            "invoice_id does not match opaque_invoice_ref."
        )

    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if invoice is None:
        raise svc.BillingAccessError("Resource not accessible")

    expected_payment_identity = derive_payment_identity(invoice.id)
    if payload.payment_identity != expected_payment_identity:
        raise PaymentIdentityMismatchError(
            "Webhook payment_identity does not match the invoice's stable payment identity."
        )

    await svc._check_no_private_matter_leakage(
        session,
        matter_id=invoice.matter_id,
        texts=[clean_event_id, clean_provider_pid],
    )

    now = await database_time(session)

    # Non-paid provider states: reconcile under the same identity, never mark paid.
    if payload.event_type != "payment.succeeded":
        outcome_map: dict[str, Literal["pending", "failed", "uncertain"]] = {
            "payment.pending": "pending",
            "payment.failed": "failed",
            "payment.uncertain": "uncertain",
        }
        non_paid_outcome = outcome_map[payload.event_type]
        ev_hash = svc.compute_operation_hash(
            {
                "action": "provider_webhook_reconcile",
                "invoice_id": invoice.id,
                "event_type": payload.event_type,
                "payment_identity": expected_payment_identity,
                "provider_payment_id": clean_provider_pid,
                "amount_minor": amount_minor,
                "currency": currency,
            }
        )
        existing_op = await svc._check_operation_key(
            session,
            scope="provider_webhook_event",
            target_id=invoice.id,
            operation_id=clean_event_id,
            operation_hash=ev_hash,
        )
        if existing_op is not None:
            return WebhookReconciliationOutcome(
                outcome=non_paid_outcome,
                idempotent_replay=True,
                invoice=invoice,
                payment=None,
                payment_identity=expected_payment_identity,
            )

        session.add(
            InvoiceEvent(
                invoice_id=invoice.id,
                event_kind="provider_payment_reconciliation",
                from_status=invoice.status,
                to_status=invoice.status,
                actor_user_id=None,
                actor_role="payment_provider",
                reason=payload.event_type,
                metadata_json={
                    "event_id": clean_event_id,
                    "payment_identity": expected_payment_identity,
                    "provider_payment_id": clean_provider_pid,
                    "reconciliation_required": non_paid_outcome == "uncertain",
                },
                created_at=now,
            )
        )
        await svc._record_operation_key(
            session,
            scope="provider_webhook_event",
            target_id=invoice.id,
            operation_id=clean_event_id,
            operation_hash=ev_hash,
            result_json={"outcome": non_paid_outcome, "invoice_id": invoice.id},
            now=now,
        )
        await session.flush()
        return WebhookReconciliationOutcome(
            outcome=non_paid_outcome,
            idempotent_replay=False,
            invoice=invoice,
            payment=None,
            payment_identity=expected_payment_identity,
        )

    # Verified payment.succeeded: enforce idempotency and exact amount/currency match.
    op_hash = svc.compute_operation_hash(
        {
            "action": "provider_webhook_paid",
            "invoice_id": invoice.id,
            "payment_identity": expected_payment_identity,
            "provider_payment_id": clean_provider_pid,
            "amount_minor": amount_minor,
            "currency": currency,
        }
    )

    existing_payment = (
        await session.execute(
            select(PaymentRecord).where(PaymentRecord.invoice_id == invoice.id)
        )
    ).scalar_one_or_none()
    if existing_payment is not None:
        if (
            existing_payment.payment_step == PAYMENT_STEP_PROVIDER
            and existing_payment.operation_id == expected_payment_identity
            and existing_payment.provider_payment_id == clean_provider_pid
            and existing_payment.amount_minor == amount_minor
            and existing_payment.currency == currency
        ):
            return WebhookReconciliationOutcome(
                outcome="paid",
                idempotent_replay=True,
                invoice=invoice,
                payment=existing_payment,
                payment_identity=expected_payment_identity,
            )
        if amount_minor != invoice.total_minor or currency != invoice.currency:
            raise svc.PaymentAmountMismatchError(
                expected_minor=invoice.total_minor,
                received_minor=amount_minor,
                expected_currency=invoice.currency,
                received_currency=currency,
            )
        if existing_payment.operation_id == expected_payment_identity:
            raise svc.OperationConflictError(
                "This payment_identity was already reconciled with different provider details."
            )
        raise svc.InvalidTransitionError("Invoice already has a confirmed payment record.")

    if amount_minor != invoice.total_minor or currency != invoice.currency:
        delta = amount_minor - invoice.total_minor
        session.add(
            InvoiceEvent(
                invoice_id=invoice.id,
                event_kind="payment_amount_mismatch",
                from_status=invoice.status,
                to_status=invoice.status,
                actor_user_id=None,
                actor_role="payment_provider",
                reason="provider_amount_mismatch",
                metadata_json={
                    "expected_minor": invoice.total_minor,
                    "received_minor": amount_minor,
                    "delta_minor": delta,
                    "expected_currency": invoice.currency,
                    "received_currency": currency,
                    "payment_identity": expected_payment_identity,
                    "provider_payment_id": clean_provider_pid,
                },
                created_at=now,
            )
        )
        await session.flush()
        raise svc.PaymentAmountMismatchError(
            expected_minor=invoice.total_minor,
            received_minor=amount_minor,
            expected_currency=invoice.currency,
            received_currency=currency,
        )

    svc.assert_invoice_transition(invoice.status, INVOICE_PAID)

    agent = await session.get(AgentIdentity, invoice.payee_agent_id)
    quote = await session.get(Quote, invoice.quote_id)
    recorder_user_id = (
        (agent.owner_user_id if agent is not None and agent.owner_user_id else None)
        or (quote.created_by_user_id if quote is not None else None)
        or invoice.payer_user_id
    )

    payment = PaymentRecord(
        invoice_id=invoice.id,
        payment_step=PAYMENT_STEP_PROVIDER,
        amount_minor=amount_minor,
        currency=currency,
        payment_reference=clean_provider_pid,
        recorded_by_user_id=recorder_user_id,
        recorded_at=now,
        provider_payment_id=clean_provider_pid,
        operation_id=expected_payment_identity,
        operation_hash=op_hash,
        created_at=now,
    )
    session.add(payment)
    await session.flush()

    prev_status = invoice.status
    invoice.status = INVOICE_PAID
    invoice.paid_at = now

    session.add(
        InvoiceEvent(
            invoice_id=invoice.id,
            event_kind="payment_confirmed",
            from_status=prev_status,
            to_status=INVOICE_PAID,
            actor_user_id=None,
            actor_role="payment_provider",
            reason="provider_webhook_verified",
            metadata_json={
                "payment_id": payment.id,
                "payment_step": PAYMENT_STEP_PROVIDER,
                "amount_minor": payment.amount_minor,
                "currency": payment.currency,
                "payment_reference": payment.payment_reference,
                "payment_identity": expected_payment_identity,
                "event_id": clean_event_id,
            },
            created_at=now,
        )
    )
    await svc._write_timeline_event(
        session,
        matter_id=invoice.matter_id,
        quote_id=invoice.quote_id,
        invoice_id=invoice.id,
        event_kind="payment_recorded",
        actor_user_id=None,
        now=now,
    )

    act_status = await professional_service.agent_may_act_now(
        session, invoice.payee_agent_id, lock=True
    )
    if invoice.work_hold_state == WORK_HOLD_HELD and act_status.allowed:
        invoice.work_hold_state = WORK_HOLD_RELEASED
        invoice.work_released_at = now
        session.add(
            InvoiceEvent(
                invoice_id=invoice.id,
                event_kind="work_hold_released",
                from_status=INVOICE_PAID,
                to_status=INVOICE_PAID,
                actor_user_id=None,
                actor_role="system",
                reason="invoice_paid",
                metadata_json={"grants_other_authority": False},
                created_at=now,
            )
        )
        await svc._write_timeline_event(
            session,
            matter_id=invoice.matter_id,
            quote_id=invoice.quote_id,
            invoice_id=invoice.id,
            event_kind="work_started",
            actor_user_id=None,
            now=now,
        )

    await session.flush()
    return WebhookReconciliationOutcome(
        outcome="paid",
        idempotent_replay=False,
        invoice=invoice,
        payment=payment,
        payment_identity=expected_payment_identity,
    )
