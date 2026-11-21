"""Billing service (billing Groups 1-9).

Implements fixed-price quotes, lawyer approval, client acceptance, immutable
sequential invoices, downloadable invoices/receipts, replaceable payment step
with manual confirmation, hold-work-until-paid, delivery linking, refunds, and
disputes.

Core invariants:
- Money is strictly integer minor units in one ISO-4217 currency; never float.
- People only move money: agents never approve, accept, confirm payment, or
  record refunds.
- Approval and acceptance bind to the exact canonical SHA-256 quote hash and
  revision; any bound-field edit creates a new revision and voids approval.
- Consents stay strictly apart: mandates, screening, substantive consent,
  direct-chat grants, and consultations never create invoices, and quote
  acceptance or payment never grants or bypasses any other authority gate.
- Billing records contain no card numbers, bank login credentials, matter
  narratives, private fact values, third-party names, or document names.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.billing import (
    DELIVERY_DELIVERED,
    DELIVERY_PARTLY_DELIVERED,
    DISPUTE_ACKNOWLEDGED,
    DISPUTE_CLOSED,
    DISPUTE_OPEN,
    DISPUTE_RESOLVED,
    INVOICE_ISSUED,
    INVOICE_PAID,
    INVOICE_PARTLY_REFUNDED,
    INVOICE_REFUNDED,
    INVOICE_TRANSITIONS,
    INVOICE_VOID,
    PAYMENT_STEP_MANUAL,
    QUOTE_ACCEPTED,
    QUOTE_APPROVED,
    QUOTE_AWAITING_APPROVAL,
    QUOTE_DECLINED,
    QUOTE_DRAFT,
    QUOTE_EXPIRED,
    QUOTE_REJECTED,
    QUOTE_SENT,
    QUOTE_TRANSITIONS,
    QUOTE_WITHDRAWN,
    TERMINAL_QUOTE_STATES,
    WORK_HOLD_EXPIRED,
    WORK_HOLD_HELD,
    WORK_HOLD_RELEASED,
    WORK_HOLD_STOPPED,
    BillingDispute,
    BillingOperationKey,
    BillingSettings,
    BillingTimelineEvent,
    Invoice,
    InvoiceEvent,
    PayeeInvoiceCounter,
    PaymentRecord,
    Quote,
    QuoteAcceptance,
    QuoteApproval,
    QuoteRevision,
    RefundRecord,
)
from app.models.documents import DocumentFact
from app.models.identity import AgentIdentity, Membership
from app.models.inquiry import Fact, Inquiry
from app.models.notification import CONSULTATION_UPDATE, OBJ_BILLING
from app.models.professional import AgentHandle, LawyerProfile
from app.models.screening import ConflictScreening
from app.services import authority, notifications, people, professional_service
from app.services.task_service import database_time

# Dedicated billing permissions (billing Req 15, Open question 5).
PERM_BILL_APPROVE = "bill_approve"
PERM_BILL_CONFIRM = "bill_confirm"

_PAYEE_READ_PERMS = (
    PERM_BILL_APPROVE,
    PERM_BILL_CONFIRM,
    authority.PERM_EDIT,
    authority.PERM_REVIEW,
    authority.PERM_PUBLISH,
)
_PAYEE_DRAFT_PERMS = (
    PERM_BILL_APPROVE,
    authority.PERM_EDIT,
    authority.PERM_REVIEW,
)

_ISO_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._:/ -]{1,128}$")
# Reject 13-19 digit card/account sequences (with optional spaces or hyphens).
_CARD_SEQUENCE_RE = re.compile(r"(?<!\d)(?:\d[\s-]?){13,19}(?!\d)")
_CREDENTIAL_PATTERNS = (
    re.compile(r"\b(?:cvv|cvc|cid|security\s+code)\b", re.IGNORECASE),
    re.compile(r"\b(?:bank\s+password|online\s+banking\s+pin|account\s+password)\b", re.IGNORECASE),
    re.compile(r"\b(?:card\s+number|pan\s*[:=]|card\s*[:=])\b", re.IGNORECASE),
    re.compile(r"\b(?:sk_live_|sk_test_|rk_live_|pk_live_|whsec_)\S*", re.IGNORECASE),
    re.compile(r"\bbearer\s+[A-Za-z0-9._-]{16,}\b", re.IGNORECASE),
)
_REFERENCE_FORBIDDEN_WORDS = re.compile(
    r"\b(?:cvv|cvc|pin|password|passwd|secret|iban|swift|bic|routing|sort\s*code|card)\b",
    re.IGNORECASE,
)
_DOCUMENT_FILENAME_RE = re.compile(
    r"\b[A-Za-z0-9_.-]{2,128}\.(?:pdf|docx?|xlsx?|pptx?|rtf|csv)\b",
    re.IGNORECASE,
)

# Plain client-facing timeline labels keyed by fixed reason codes (Req 14.4).
TIMELINE_LABELS: dict[str, tuple[str, str]] = {
    "quote_received": ("quote_sent", "A fixed-price quote is ready for your review."),
    "quote_accepted": ("quote_accepted", "You accepted the quote."),
    "quote_declined": ("quote_declined", "You declined the quote at no cost."),
    "quote_expired": ("quote_expired", "The quote expired before acceptance."),
    "quote_withdrawn": ("quote_withdrawn", "The professional withdrew the quote."),
    "invoice_issued": (
        "invoice_issued",
        "An invoice was issued. Quoted work has not started and waits for payment confirmation.",
    ),
    "payment_recorded": ("payment_confirmed", "The professional confirmed receipt of payment."),
    "work_started": (
        "work_hold_released",
        "Payment confirmed; billing hold released for quoted work.",
    ),
    "invoice_expired_void": (
        "invoice_unpaid_expired",
        "The invoice passed its due date unpaid and was voided; no work was started.",
    ),
    "refund_recorded": ("refund_recorded", "The professional recorded a refund."),
    "dispute_raised": ("dispute_opened", "A billing dispute was recorded and sent to the payee."),
}

AI_LEGAL_AGENT_DISCLOSURE = (
    "The named professional uses AI legal agents to assist with part of this quoted work "
    "and reviews what you receive."
)
PLATFORM_NON_PARTY_NOTICE = (
    "An accepted quote is an agreement between you and the named professional for the quoted "
    "work only. Recourse is not a party to the agreement and does not give legal advice."
)
MANUAL_PAYMENT_NOTICE = (
    "You pay the named professional directly. Recourse does not handle client funds and "
    "records the professional's confirmation only."
)
RETENTION_NOTICE = (
    "Billing records are retained in accordance with applicable retention and legal obligations."
)


# --- Exceptions ---


class BillingError(RuntimeError):
    """Base error for all billing domain refusals."""

    code: str = "billing_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class BillingAccessError(BillingError):
    """Caller is not authorised to access or act on the billing object (maps to 404)."""

    code = "not_found"


class BillingUnavailableError(BillingError):
    """Billing is disabled for this agent or environment (maps to 503)."""

    code = "billing_unavailable"


class PersonRequiredError(BillingError):
    """An agent attempted a people-only money action (maps to 403)."""

    code = "person_required"


class IneligibleBillingAgentError(BillingError):
    """Agent cannot create quotes (personal/legal agent or unverified/unpublished/suspended)."""

    code = "ineligible_billing_agent"

    def __init__(self, message: str, *, code: str = "ineligible_billing_agent", status: int = 403):
        super().__init__(message, code=code)
        self.status_code = status


class BillingInputError(BillingError):
    """Invalid billing input, non-integer money, or forbidden payment credentials (maps to 422)."""

    code = "billing_input_invalid"


class BillingPrivacyError(BillingInputError):
    """Billing fields attempted to embed private matter facts or document names (maps to 422)."""

    code = "billing_privacy_violation"


class StaleQuoteError(BillingError):
    """Approval/acceptance targeted a stale revision or hash (maps to 409)."""

    code = "stale_quote"

    def __init__(self, current_revision: int, current_hash: str) -> None:
        self.current_revision = current_revision
        self.current_hash = current_hash
        super().__init__(
            f"Quote revision is stale; current revision is {current_revision}.",
            code="stale_quote",
        )


class QuoteNotOpenError(BillingError):
    """Quote is expired, withdrawn, superseded, declined, or not approved/sent (maps to 409)."""

    code = "quote_not_open"


class InvalidTransitionError(BillingError):
    """State transition violates the quote or invoice transition table (maps to 409)."""

    code = "invalid_state_transition"


class OperationConflictError(BillingError):
    """Same operation_id reused with different request parameters (maps to 409)."""

    code = "operation_conflict"


class PaymentAmountMismatchError(BillingError):
    """Confirmed payment amount or currency differs from the invoice total (maps to 409)."""

    code = "amount_mismatch"

    def __init__(
        self,
        *,
        expected_minor: int,
        received_minor: int,
        expected_currency: str,
        received_currency: str,
    ) -> None:
        self.expected_minor = expected_minor
        self.received_minor = received_minor
        self.delta_minor = received_minor - expected_minor
        self.expected_currency = expected_currency
        self.received_currency = received_currency
        super().__init__(
            f"Payment amount {received_minor} {received_currency} differs from invoice total "
            f"{expected_minor} {expected_currency} (delta: {self.delta_minor} minor units).",
            code="amount_mismatch",
        )


class RefundExceedsPaidError(BillingError):
    """Refund exceeds the remaining refundable balance of a paid invoice (maps to 409)."""

    code = "refund_exceeds_paid"


class ReceiptUnavailableError(BillingError):
    """Receipt requested for an unpaid or void invoice (maps to 409)."""

    code = "receipt_unavailable"


# --- State Machine Guards ---


def assert_quote_transition(current: str, target: str) -> None:
    """Enforce QUOTE_TRANSITIONS strictly."""
    allowed = QUOTE_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise InvalidTransitionError(
            f"Cannot transition quote from '{current}' to '{target}'."
        )


def assert_invoice_transition(current: str, target: str) -> None:
    """Enforce INVOICE_TRANSITIONS strictly."""
    allowed = INVOICE_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise InvalidTransitionError(
            f"Cannot transition invoice from '{current}' to '{target}'."
        )


# --- Validation & Hashing Helpers ---


def _require_minor_int(value: Any, field_name: str, *, allow_zero: bool = False) -> int:
    """Reject floats, booleans, strings, or negative values for monetary minor units."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise BillingInputError(
            f"{field_name} must be an integer in currency minor units; floats are not permitted."
        )
    if allow_zero and value < 0:
        raise BillingInputError(f"{field_name} must be a non-negative integer.")
    if not allow_zero and value <= 0:
        raise BillingInputError(f"{field_name} must be a positive integer.")
    return int(value)


def _require_currency(value: Any) -> str:
    if not isinstance(value, str):
        raise BillingInputError("currency must be a 3-letter uppercase ISO-4217 code.")
    code = value.strip()
    if not _ISO_CURRENCY_RE.match(code):
        raise BillingInputError("currency must be a 3-letter uppercase ISO-4217 code.")
    return code


def _reject_payment_credentials(
    text_value: str, field_name: str, *, strict_ref: bool = False
) -> str:
    cleaned = text_value.strip()
    if _CARD_SEQUENCE_RE.search(cleaned):
        raise BillingInputError(
            f"{field_name} must not contain card numbers or long account digit sequences."
        )
    for pattern in _CREDENTIAL_PATTERNS:
        if pattern.search(cleaned):
            raise BillingInputError(
                f"{field_name} must not contain card numbers, bank credentials, or secrets."
            )
    if strict_ref:
        if not cleaned or not _SAFE_REF_RE.match(cleaned):
            raise BillingInputError(
                f"{field_name} must be a short alphanumeric reference (1-128 chars)."
            )
        if _REFERENCE_FORBIDDEN_WORDS.search(cleaned):
            raise BillingInputError(
                f"{field_name} must not contain payment credentials or bank details."
            )
    return cleaned


def _validate_tax_lines(
    tax_lines: list[dict[str, Any]] | None,
    *,
    total_minor: int,
) -> list[dict[str, Any]]:
    if not tax_lines:
        return []
    if len(tax_lines) > 20:
        raise BillingInputError("At most 20 tax lines are allowed.")
    normalized: list[dict[str, Any]] = []
    tax_sum = 0
    for idx, line in enumerate(tax_lines):
        if not isinstance(line, dict):
            raise BillingInputError(f"tax_lines[{idx}] must be an object.")
        label = line.get("label")
        if not isinstance(label, str) or not label.strip() or len(label.strip()) > 100:
            raise BillingInputError(f"tax_lines[{idx}].label must be 1-100 characters.")
        clean_label = _reject_payment_credentials(label, f"tax_lines[{idx}].label")
        amount = _require_minor_int(
            line.get("amount_minor"), f"tax_lines[{idx}].amount_minor", allow_zero=True
        )
        rate_bps = line.get("rate_bps")
        if rate_bps is not None:
            rate_bps = _require_minor_int(
                rate_bps, f"tax_lines[{idx}].rate_bps", allow_zero=True
            )
            if rate_bps > 10000:
                raise BillingInputError(f"tax_lines[{idx}].rate_bps cannot exceed 10000.")
        tax_sum += amount
        entry: dict[str, Any] = {"label": clean_label, "amount_minor": amount}
        if rate_bps is not None:
            entry["rate_bps"] = rate_bps
        normalized.append(entry)
    if tax_sum > total_minor:
        raise BillingInputError("Sum of tax_lines amount_minor cannot exceed total_minor.")
    return normalized


def _validate_string_list(items: list[str] | None, field_name: str) -> list[str]:
    if not items:
        return []
    if len(items) > 50:
        raise BillingInputError(f"{field_name} cannot exceed 50 items.")
    out: list[str] = []
    for idx, item in enumerate(items):
        if not isinstance(item, str) or not item.strip():
            raise BillingInputError(f"{field_name}[{idx}] must be a non-empty string.")
        cleaned = _reject_payment_credentials(item, f"{field_name}[{idx}]")
        if len(cleaned) > 500:
            raise BillingInputError(f"{field_name}[{idx}] cannot exceed 500 characters.")
        out.append(cleaned)
    return out


def _require_operation_id(operation_id: str) -> str:
    cleaned = (operation_id or "").strip()
    if not cleaned or len(cleaned) > 128:
        raise BillingInputError("operation_id must be between 1 and 128 characters.")
    return cleaned


def _require_person(caller_is_agent: bool) -> None:
    if caller_is_agent:
        raise PersonRequiredError(
            "Only an authorised person may approve quotes, accept quotes, confirm payments, "
            "or record refunds."
        )


def compute_operation_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_quote_hash(
    *,
    matter_id: str,
    client_user_id: str,
    payee_agent_id: str,
    payee_principal_key: str,
    payee_display_name: str,
    payee_handle: str,
    revision: int,
    quoted_work_title: str,
    quoted_work_description: str,
    inclusions: list[str],
    exclusions: list[str],
    total_minor: int,
    currency: str,
    tax_lines: list[dict[str, Any]],
    terms: str,
    terms_version: str,
    cancellation_terms: str,
    payment_due_days: int,
    expires_at: datetime,
    work_plan_id: str | None,
    work_plan_revision: int | None,
    uses_legal_agents: bool,
    follows_quote_id: str | None,
) -> str:
    """Canonical SHA-256 over all client-bound fields of a quote revision.

    Firm-private `internal_estimate_minor` is intentionally excluded.
    """
    payload = {
        "matter_id": matter_id,
        "client_user_id": client_user_id,
        "payee_agent_id": payee_agent_id,
        "payee_principal_key": payee_principal_key,
        "payee_display_name": payee_display_name,
        "payee_handle": payee_handle,
        "revision": revision,
        "quoted_work_title": quoted_work_title,
        "quoted_work_description": quoted_work_description,
        "inclusions": list(inclusions),
        "exclusions": list(exclusions),
        "total_minor": total_minor,
        "currency": currency,
        "tax_lines": [
            {
                "label": line["label"],
                "amount_minor": line["amount_minor"],
                "rate_bps": line.get("rate_bps"),
            }
            for line in tax_lines
        ],
        "terms": terms,
        "terms_version": terms_version,
        "cancellation_terms": cancellation_terms,
        "payment_due_days": payment_due_days,
        "expires_at": expires_at.astimezone(UTC).isoformat(),
        "work_plan_id": work_plan_id,
        "work_plan_revision": work_plan_revision,
        "uses_legal_agents": uses_legal_agents,
        "follows_quote_id": follows_quote_id,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _check_no_private_matter_leakage(
    session: AsyncSession,
    *,
    matter_id: str,
    texts: list[str],
) -> None:
    """Refuse billing lines/references embedding private matter facts, party or document names."""
    combined = "\n".join(t for t in texts if t)
    if not combined:
        return
    if _DOCUMENT_FILENAME_RE.search(combined):
        raise BillingPrivacyError(
            "Billing lines and references must not contain private document names."
        )
    combined_lower = combined.lower()
    fact_values = (
        await session.execute(
            select(Fact.value).where(Fact.inquiry_id == matter_id, Fact.deleted_at.is_(None))
        )
    ).scalars().all()
    for val in fact_values:
        marker = (val or "").strip()
        if len(marker) >= 6 and marker.lower() in combined_lower:
            raise BillingPrivacyError(
                "Billing lines and references must not contain private matter fact values."
            )
    doc_assertions = (
        await session.execute(
            select(DocumentFact.assertion).where(DocumentFact.matter_id == matter_id)
        )
    ).scalars().all()
    for assertion in doc_assertions:
        marker = (assertion or "").strip()
        if len(marker) >= 6 and marker.lower() in combined_lower:
            raise BillingPrivacyError(
                "Billing lines and references must not contain private document facts."
            )
    screenings: list[Any] = list(
        (
            await session.execute(
                select(ConflictScreening.package).where(ConflictScreening.matter_id == matter_id)
            )
        ).scalars().all()
    )
    for pkg in screenings:
        if not isinstance(pkg, dict):
            continue
        for entry in pkg.get("parties") or ():
            if isinstance(entry, list | tuple) and len(entry) >= 2:
                party_name, role = str(entry[0]).strip(), str(entry[1]).strip().lower()
                if (
                    role != "client"
                    and len(party_name) >= 6
                    and party_name.lower() in combined_lower
                ):
                    raise BillingPrivacyError(
                        "Billing lines and references must not contain third-party names."
                    )


# --- Authority & Identity Helpers ---


def _payee_principal_key(agent: AgentIdentity) -> str:
    if agent.owner_org_id:
        return f"org:{agent.owner_org_id}"
    if agent.owner_user_id:
        return f"user:{agent.owner_user_id}"
    raise IneligibleBillingAgentError("Agent has no accountable owner.", status=409)


async def _active_handle_for_agent(
    session: AsyncSession, agent: AgentIdentity, profile: LawyerProfile | None
) -> str:
    if agent.owner_org_id:
        firm_handle = await session.scalar(
            select(AgentHandle.handle)
            .where(
                AgentHandle.organisation_id == agent.owner_org_id,
                AgentHandle.state == "active",
            )
            .limit(1)
        )
        if firm_handle:
            return f"@{firm_handle}"
    if profile is not None:
        prof_handle = await session.scalar(
            select(AgentHandle.handle)
            .where(AgentHandle.profile_id == profile.id, AgentHandle.state == "active")
            .limit(1)
        )
        if prof_handle:
            return f"@{prof_handle}"
    return ""


async def _can_user_act_any_permission(
    session: AsyncSession,
    user_id: str,
    agent: AgentIdentity,
    permissions: tuple[str, ...],
    *,
    lock: bool = False,
) -> bool:
    for perm in permissions:
        if await authority.can_act_for_agent(session, user_id, agent, perm, lock=lock):
            return True
    return False


async def _check_agent_ownership_for_non_professional(
    session: AsyncSession, user_id: str, agent: AgentIdentity
) -> bool:
    """True if user owns/belongs to a non-professional agent (so we return 403 instead of 404)."""
    if agent.owner_user_id == user_id:
        return True
    if agent.owner_org_id is not None:
        m = await session.scalar(
            select(Membership.id).where(
                Membership.user_id == user_id,
                Membership.organisation_id == agent.owner_org_id,
                Membership.status == "active",
            )
        )
        return m is not None
    return False


async def _require_eligible_payee_agent(
    session: AsyncSession,
    *,
    agent_id: str,
    user_id: str,
    permissions: tuple[str, ...],
    require_billing_enabled: bool = True,
    lock: bool = False,
) -> tuple[AgentIdentity, LawyerProfile, BillingSettings | None]:
    agent = await session.get(AgentIdentity, agent_id)
    if agent is None:
        raise BillingAccessError("Resource not accessible")

    if agent.agent_type not in authority.PROFESSIONAL_TYPES:
        if await _check_agent_ownership_for_non_professional(session, user_id, agent):
            raise IneligibleBillingAgentError(
                "Personal and legal agents cannot create or manage billing quotes.",
                code="ineligible_billing_agent",
                status=403,
            )
        raise BillingAccessError("Resource not accessible")

    if not await _can_user_act_any_permission(session, user_id, agent, permissions, lock=lock):
        raise BillingAccessError("Resource not accessible")

    status = await professional_service.agent_may_act_now(session, agent.id, lock=lock)
    if not status.allowed or status.profile is None:
        raise IneligibleBillingAgentError(
            status.reason or "Professional agent is not verified, published, and active.",
            code=status.code or "agent_not_eligible",
            status=409,
        )

    settings = (
        await session.execute(select(BillingSettings).where(BillingSettings.agent_id == agent.id))
    ).scalar_one_or_none()
    if require_billing_enabled and (settings is None or not settings.enabled):
        raise BillingUnavailableError(
            "Billing is not enabled for this professional agent."
        )
    return agent, status.profile, settings


async def _payee_display_name(session: AsyncSession, agent: AgentIdentity) -> str:
    """Resolve safe legal payee name (lawyer or firm, never an agent or platform)."""
    return await people.owner_name(session, agent)


async def _payer_display_name(session: AsyncSession, user_id: str) -> str:
    return (await people.person_name(session, user_id)) or "Client"


async def _write_timeline_event(
    session: AsyncSession,
    *,
    matter_id: str,
    event_kind: str,
    quote_id: str | None = None,
    invoice_id: str | None = None,
    actor_user_id: str | None = None,
    now: datetime,
) -> BillingTimelineEvent:
    reason_code, plain_label = TIMELINE_LABELS.get(
        event_kind, (event_kind, "Billing status updated.")
    )
    row = BillingTimelineEvent(
        matter_id=matter_id,
        quote_id=quote_id,
        invoice_id=invoice_id,
        event_kind=event_kind,
        reason_code=reason_code,
        plain_label=plain_label,
        actor_user_id=actor_user_id,
        created_at=now,
    )
    session.add(row)
    return row


async def _check_operation_key(
    session: AsyncSession,
    *,
    scope: str,
    target_id: str,
    operation_id: str,
    operation_hash: str,
) -> BillingOperationKey | None:
    existing = (
        await session.execute(
            select(BillingOperationKey).where(
                BillingOperationKey.scope == scope,
                BillingOperationKey.target_id == target_id,
                BillingOperationKey.operation_id == operation_id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        return None
    if existing.operation_hash != operation_hash:
        raise OperationConflictError(
            "This operation_id was already used with different parameters."
        )
    return existing


async def _record_operation_key(
    session: AsyncSession,
    *,
    scope: str,
    target_id: str,
    operation_id: str,
    operation_hash: str,
    result_json: dict[str, Any],
    now: datetime,
) -> None:
    session.add(
        BillingOperationKey(
            scope=scope,
            target_id=target_id,
            operation_id=operation_id,
            operation_hash=operation_hash,
            result_json=result_json,
            created_at=now,
        )
    )


async def _next_invoice_number(
    session: AsyncSession, payee_principal_key: str, now: datetime
) -> tuple[int, str]:
    """Allocate the next gap-free sequential invoice number per Payee inside this transaction."""
    await session.execute(
        pg_insert(PayeeInvoiceCounter)
        .values(payee_principal_key=payee_principal_key, next_sequence=1, updated_at=now)
        .on_conflict_do_nothing(index_elements=[PayeeInvoiceCounter.payee_principal_key])
    )
    counter = (
        await session.execute(
            select(PayeeInvoiceCounter)
            .where(PayeeInvoiceCounter.payee_principal_key == payee_principal_key)
            .with_for_update()
        )
    ).scalar_one()
    seq = counter.next_sequence
    counter.next_sequence = seq + 1
    counter.updated_at = now
    await session.flush()
    return seq, f"INV-{seq:06d}"


# --- Replaceable Payment Step Interface (Req 6.8) ---


@dataclass(frozen=True)
class PaymentVerificationResult:
    payment_step: str
    amount_minor: int
    currency: str
    payment_reference: str
    recorded_by_user_id: str
    recorded_at: datetime
    provider_payment_id: str | None = None


class PaymentStep(Protocol):
    """Replaceable payment step contract: only changes how `paid` is reached."""

    step_name: str

    async def verify_payment(
        self,
        session: AsyncSession,
        *,
        invoice: Invoice,
        actor_user_id: str,
        amount_minor: int,
        currency: str,
        payment_reference: str,
        now: datetime,
    ) -> PaymentVerificationResult: ...


class ManualPaymentStep:
    """Manual confirmation step: authorised payee member confirms direct payment receipt."""

    step_name = PAYMENT_STEP_MANUAL

    async def verify_payment(
        self,
        session: AsyncSession,
        *,
        invoice: Invoice,
        actor_user_id: str,
        amount_minor: int,
        currency: str,
        payment_reference: str,
        now: datetime,
    ) -> PaymentVerificationResult:
        agent = await session.get(AgentIdentity, invoice.payee_agent_id)
        if agent is None or not await authority.can_act_for_agent(
            session, actor_user_id, agent, PERM_BILL_CONFIRM, lock=True
        ):
            raise BillingAccessError("Resource not accessible")

        clean_ref = _reject_payment_credentials(
            payment_reference, "payment_reference", strict_ref=True
        )
        await _check_no_private_matter_leakage(
            session, matter_id=invoice.matter_id, texts=[clean_ref]
        )

        if amount_minor != invoice.total_minor or currency != invoice.currency:
            delta = amount_minor - invoice.total_minor
            session.add(
                InvoiceEvent(
                    invoice_id=invoice.id,
                    event_kind="payment_amount_mismatch",
                    from_status=invoice.status,
                    to_status=invoice.status,
                    actor_user_id=actor_user_id,
                    actor_role="payee_member",
                    reason="amount_mismatch",
                    metadata_json={
                        "expected_minor": invoice.total_minor,
                        "received_minor": amount_minor,
                        "delta_minor": delta,
                        "expected_currency": invoice.currency,
                        "received_currency": currency,
                    },
                    created_at=now,
                )
            )
            await session.flush()
            raise PaymentAmountMismatchError(
                expected_minor=invoice.total_minor,
                received_minor=amount_minor,
                expected_currency=invoice.currency,
                received_currency=currency,
            )

        return PaymentVerificationResult(
            payment_step=self.step_name,
            amount_minor=amount_minor,
            currency=currency,
            payment_reference=clean_ref,
            recorded_by_user_id=actor_user_id,
            recorded_at=now,
        )


DEFAULT_MANUAL_PAYMENT_STEP = ManualPaymentStep()


# --- Billing Settings ---


async def get_billing_settings(
    session: AsyncSession, *, agent_id: str, user_id: str
) -> BillingSettings:
    agent = await session.get(AgentIdentity, agent_id)
    if agent is None:
        raise BillingAccessError("Resource not accessible")
    if agent.agent_type not in authority.PROFESSIONAL_TYPES:
        if await _check_agent_ownership_for_non_professional(session, user_id, agent):
            raise IneligibleBillingAgentError(
                "Personal and legal agents cannot have billing settings.", status=403
            )
        raise BillingAccessError("Resource not accessible")
    if not await _can_user_act_any_permission(session, user_id, agent, _PAYEE_READ_PERMS):
        raise BillingAccessError("Resource not accessible")
    row = (
        await session.execute(select(BillingSettings).where(BillingSettings.agent_id == agent.id))
    ).scalar_one_or_none()
    if row is None:
        return BillingSettings(
            agent_id=agent.id,
            enabled=False,
            payment_step=PAYMENT_STEP_MANUAL,
            payment_instructions="",
            terms_version="v1",
            default_terms="",
            default_cancellation_terms="",
            default_due_days=14,
            max_payment_reminders=3,
        )
    return row


async def upsert_billing_settings(
    session: AsyncSession,
    *,
    agent_id: str,
    user_id: str,
    enabled: bool,
    payment_step: str = PAYMENT_STEP_MANUAL,
    payment_instructions: str = "",
    terms_version: str = "v1",
    default_terms: str = "",
    default_cancellation_terms: str = "",
    default_due_days: int = 14,
    max_payment_reminders: int = 3,
    caller_is_agent: bool = False,
) -> BillingSettings:
    _require_person(caller_is_agent)
    agent = await session.get(AgentIdentity, agent_id)
    if agent is None:
        raise BillingAccessError("Resource not accessible")
    if agent.agent_type not in authority.PROFESSIONAL_TYPES:
        if await _check_agent_ownership_for_non_professional(session, user_id, agent):
            raise IneligibleBillingAgentError(
                "Personal and legal agents cannot enable billing.", status=403
            )
        raise BillingAccessError("Resource not accessible")
    if not await _can_user_act_any_permission(
        session, user_id, agent, (PERM_BILL_APPROVE, PERM_BILL_CONFIRM, authority.PERM_PUBLISH),
        lock=True,
    ):
        raise BillingAccessError("Resource not accessible")
    if payment_step != PAYMENT_STEP_MANUAL:
        raise BillingUnavailableError(
            "Provider payment is not configured; only manual confirmation is available."
        )
    if isinstance(default_due_days, bool) or not isinstance(default_due_days, int) or not (
        1 <= default_due_days <= 365
    ):
        raise BillingInputError("default_due_days must be an integer between 1 and 365.")
    if isinstance(max_payment_reminders, bool) or not isinstance(
        max_payment_reminders, int
    ) or not (0 <= max_payment_reminders <= 10):
        raise BillingInputError("max_payment_reminders must be an integer between 0 and 10.")

    clean_instructions = _reject_payment_credentials(payment_instructions, "payment_instructions")
    clean_terms = _reject_payment_credentials(default_terms, "default_terms")
    clean_cancel = _reject_payment_credentials(
        default_cancellation_terms, "default_cancellation_terms"
    )
    clean_ver = (terms_version or "v1").strip()[:64] or "v1"

    row = (
        await session.execute(
            select(BillingSettings)
            .where(BillingSettings.agent_id == agent.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        row = BillingSettings(
            agent_id=agent.id,
            enabled=bool(enabled),
            payment_step=payment_step,
            payment_instructions=clean_instructions,
            terms_version=clean_ver,
            default_terms=clean_terms,
            default_cancellation_terms=clean_cancel,
            default_due_days=default_due_days,
            max_payment_reminders=max_payment_reminders,
            updated_by_user_id=user_id,
        )
        session.add(row)
    else:
        row.enabled = bool(enabled)
        row.payment_step = payment_step
        row.payment_instructions = clean_instructions
        row.terms_version = clean_ver
        row.default_terms = clean_terms
        row.default_cancellation_terms = clean_cancel
        row.default_due_days = default_due_days
        row.max_payment_reminders = max_payment_reminders
        row.updated_by_user_id = user_id
        row.revision += 1
    await session.flush()
    return row


# --- Quotes: Draft & Revise ---


async def create_quote(
    session: AsyncSession,
    *,
    user_id: str,
    matter_id: str,
    payee_agent_id: str,
    quoted_work_title: str,
    quoted_work_description: str,
    total_minor: int,
    currency: str,
    terms: str,
    expires_at: datetime,
    operation_id: str,
    inclusions: list[str] | None = None,
    exclusions: list[str] | None = None,
    tax_lines: list[dict[str, Any]] | None = None,
    terms_version: str | None = None,
    cancellation_terms: str | None = None,
    payment_due_days: int | None = None,
    work_plan_id: str | None = None,
    work_plan_revision: int | None = None,
    uses_legal_agents: bool = False,
    internal_estimate_minor: int | None = None,
    drafted_by_agent: bool = False,
    follows_quote_id: str | None = None,
    client_user_id: str | None = None,
) -> tuple[Quote, QuoteRevision]:
    """Draft a fixed-price quote (private to the firm until approved and sent)."""
    op_id = _require_operation_id(operation_id)
    amount = _require_minor_int(total_minor, "total_minor")
    curr = _require_currency(currency)
    clean_tax = _validate_tax_lines(tax_lines, total_minor=amount)
    clean_inc = _validate_string_list(inclusions, "inclusions")
    clean_exc = _validate_string_list(exclusions, "exclusions")

    if internal_estimate_minor is not None:
        internal_estimate_minor = _require_minor_int(
            internal_estimate_minor, "internal_estimate_minor", allow_zero=True
        )

    title = _reject_payment_credentials(quoted_work_title, "quoted_work_title")
    desc = _reject_payment_credentials(quoted_work_description, "quoted_work_description")
    clean_terms = _reject_payment_credentials(terms, "terms")
    if not title or len(title) > 255:
        raise BillingInputError("quoted_work_title must be 1-255 characters.")
    if not desc:
        raise BillingInputError("quoted_work_description is required.")
    if not clean_terms:
        raise BillingInputError("terms is required.")

    if expires_at.tzinfo is None:
        raise BillingInputError("expires_at must be timezone-aware.")

    agent, profile, settings = await _require_eligible_payee_agent(
        session,
        agent_id=payee_agent_id,
        user_id=user_id,
        permissions=_PAYEE_DRAFT_PERMS,
        require_billing_enabled=True,
    )
    assert settings is not None

    matter = await session.get(Inquiry, matter_id)
    if matter is None or matter.deleted_at is not None:
        raise BillingAccessError("Resource not accessible")
    if client_user_id is not None and client_user_id != matter.owner_user_id:
        raise BillingAccessError("Resource not accessible")

    if follows_quote_id is not None:
        prev_quote = await session.get(Quote, follows_quote_id)
        if (
            prev_quote is None
            or prev_quote.matter_id != matter.id
            or prev_quote.payee_agent_id != agent.id
        ):
            raise BillingAccessError("Resource not accessible")

    due_days = payment_due_days if payment_due_days is not None else settings.default_due_days
    if isinstance(due_days, bool) or not isinstance(due_days, int) or not (1 <= due_days <= 365):
        raise BillingInputError("payment_due_days must be an integer between 1 and 365.")

    raw_cancel = (
        cancellation_terms
        if cancellation_terms is not None
        else settings.default_cancellation_terms
    )
    clean_cancel = _reject_payment_credentials(raw_cancel, "cancellation_terms")
    clean_terms_ver = (terms_version or settings.terms_version or "v1").strip()[:64] or "v1"

    await _check_no_private_matter_leakage(
        session,
        matter_id=matter.id,
        texts=[title, desc, *clean_inc, *clean_exc, *(t["label"] for t in clean_tax)],
    )

    now = await database_time(session)
    if expires_at <= now:
        raise BillingInputError("expires_at must be in the future.")

    op_hash = compute_operation_hash(
        {
            "matter_id": matter.id,
            "payee_agent_id": agent.id,
            "quoted_work_title": title,
            "quoted_work_description": desc,
            "inclusions": clean_inc,
            "exclusions": clean_exc,
            "total_minor": amount,
            "currency": curr,
            "tax_lines": clean_tax,
            "terms": clean_terms,
            "terms_version": clean_terms_ver,
            "cancellation_terms": clean_cancel,
            "payment_due_days": due_days,
            "expires_at": expires_at.astimezone(UTC).isoformat(),
            "work_plan_id": work_plan_id,
            "work_plan_revision": work_plan_revision,
            "uses_legal_agents": bool(uses_legal_agents),
            "internal_estimate_minor": internal_estimate_minor,
            "drafted_by_agent": bool(drafted_by_agent),
            "follows_quote_id": follows_quote_id,
        }
    )

    existing_quote = (
        await session.execute(
            select(Quote).where(Quote.payee_agent_id == agent.id, Quote.operation_id == op_id)
        )
    ).scalar_one_or_none()
    if existing_quote is not None:
        if existing_quote.operation_hash != op_hash:
            raise OperationConflictError(
                "This operation_id was already used to create a different quote."
            )
        existing_rev = (
            await session.execute(
                select(QuoteRevision).where(
                    QuoteRevision.quote_id == existing_quote.id, QuoteRevision.revision == 1
                )
            )
        ).scalar_one()
        return existing_quote, existing_rev

    principal_key = _payee_principal_key(agent)
    payee_name = await _payee_display_name(session, agent)
    payee_handle = await _active_handle_for_agent(session, agent, profile)

    q_hash = compute_quote_hash(
        matter_id=matter.id,
        client_user_id=matter.owner_user_id,
        payee_agent_id=agent.id,
        payee_principal_key=principal_key,
        payee_display_name=payee_name,
        payee_handle=payee_handle,
        revision=1,
        quoted_work_title=title,
        quoted_work_description=desc,
        inclusions=clean_inc,
        exclusions=clean_exc,
        total_minor=amount,
        currency=curr,
        tax_lines=clean_tax,
        terms=clean_terms,
        terms_version=clean_terms_ver,
        cancellation_terms=clean_cancel,
        payment_due_days=due_days,
        expires_at=expires_at,
        work_plan_id=work_plan_id,
        work_plan_revision=work_plan_revision,
        uses_legal_agents=bool(uses_legal_agents),
        follows_quote_id=follows_quote_id,
    )

    quote = Quote(
        matter_id=matter.id,
        client_user_id=matter.owner_user_id,
        payee_agent_id=agent.id,
        payee_principal_key=principal_key,
        payee_display_name=payee_name,
        payee_handle=payee_handle,
        follows_quote_id=follows_quote_id,
        current_revision=1,
        current_hash=q_hash,
        status=QUOTE_DRAFT,
        created_by_user_id=user_id,
        drafted_by_agent=bool(drafted_by_agent),
        operation_id=op_id,
        operation_hash=op_hash,
    )
    session.add(quote)
    await session.flush()

    rev = QuoteRevision(
        quote_id=quote.id,
        revision=1,
        quote_hash=q_hash,
        quoted_work_title=title,
        quoted_work_description=desc,
        inclusions=clean_inc,
        exclusions=clean_exc,
        total_minor=amount,
        currency=curr,
        tax_lines=clean_tax,
        terms=clean_terms,
        terms_version=clean_terms_ver,
        cancellation_terms=clean_cancel,
        payment_due_days=due_days,
        expires_at=expires_at.astimezone(UTC),
        work_plan_id=work_plan_id,
        work_plan_revision=work_plan_revision,
        uses_legal_agents=bool(uses_legal_agents),
        internal_estimate_minor=internal_estimate_minor,
        drafted_by_agent=bool(drafted_by_agent),
        drafted_by_user_id=user_id,
        operation_id=op_id,
        operation_hash=op_hash,
        created_at=now,
    )
    session.add(rev)
    await session.flush()
    return quote, rev


async def revise_quote(
    session: AsyncSession,
    *,
    quote_id: str,
    user_id: str,
    operation_id: str,
    quoted_work_title: str | None = None,
    quoted_work_description: str | None = None,
    inclusions: list[str] | None = None,
    exclusions: list[str] | None = None,
    total_minor: int | None = None,
    currency: str | None = None,
    tax_lines: list[dict[str, Any]] | None = None,
    terms: str | None = None,
    terms_version: str | None = None,
    cancellation_terms: str | None = None,
    payment_due_days: int | None = None,
    expires_at: datetime | None = None,
    work_plan_id: str | None = None,
    work_plan_revision: int | None = None,
    uses_legal_agents: bool | None = None,
    internal_estimate_minor: int | None = None,
    drafted_by_agent: bool = False,
) -> tuple[Quote, QuoteRevision]:
    """Create a new immutable revision of an unaccepted quote; voids any prior approval."""
    op_id = _require_operation_id(operation_id)
    quote = (
        await session.execute(select(Quote).where(Quote.id == quote_id).with_for_update())
    ).scalar_one_or_none()
    if quote is None:
        raise BillingAccessError("Resource not accessible")

    await _require_eligible_payee_agent(
        session,
        agent_id=quote.payee_agent_id,
        user_id=user_id,
        permissions=_PAYEE_DRAFT_PERMS,
        require_billing_enabled=True,
    )

    prev = (
        await session.execute(
            select(QuoteRevision).where(
                QuoteRevision.quote_id == quote.id,
                QuoteRevision.revision == quote.current_revision,
            )
        )
    ).scalar_one()

    new_title = (
        _reject_payment_credentials(quoted_work_title, "quoted_work_title")
        if quoted_work_title is not None
        else prev.quoted_work_title
    )
    new_desc = (
        _reject_payment_credentials(quoted_work_description, "quoted_work_description")
        if quoted_work_description is not None
        else prev.quoted_work_description
    )
    new_inc = (
        _validate_string_list(inclusions, "inclusions")
        if inclusions is not None
        else list(prev.inclusions)
    )
    new_exc = (
        _validate_string_list(exclusions, "exclusions")
        if exclusions is not None
        else list(prev.exclusions)
    )
    new_total = (
        _require_minor_int(total_minor, "total_minor")
        if total_minor is not None
        else prev.total_minor
    )
    new_currency = _require_currency(currency) if currency is not None else prev.currency
    new_tax = (
        _validate_tax_lines(tax_lines, total_minor=new_total)
        if tax_lines is not None
        else _validate_tax_lines(list(prev.tax_lines), total_minor=new_total)
    )
    new_terms = (
        _reject_payment_credentials(terms, "terms") if terms is not None else prev.terms
    )
    new_terms_ver = (
        (terms_version.strip()[:64] or "v1") if terms_version is not None else prev.terms_version
    )
    new_cancel = (
        _reject_payment_credentials(cancellation_terms, "cancellation_terms")
        if cancellation_terms is not None
        else prev.cancellation_terms
    )
    new_due_days = payment_due_days if payment_due_days is not None else prev.payment_due_days
    if isinstance(new_due_days, bool) or not isinstance(new_due_days, int) or not (
        1 <= new_due_days <= 365
    ):
        raise BillingInputError("payment_due_days must be an integer between 1 and 365.")
    new_expires = expires_at if expires_at is not None else prev.expires_at
    if new_expires.tzinfo is None:
        raise BillingInputError("expires_at must be timezone-aware.")
    new_plan_id = work_plan_id if work_plan_id is not None else prev.work_plan_id
    new_plan_rev = work_plan_revision if work_plan_revision is not None else prev.work_plan_revision
    new_uses_la = (
        bool(uses_legal_agents) if uses_legal_agents is not None else prev.uses_legal_agents
    )
    new_est = (
        _require_minor_int(internal_estimate_minor, "internal_estimate_minor", allow_zero=True)
        if internal_estimate_minor is not None
        else prev.internal_estimate_minor
    )

    if not new_title or len(new_title) > 255:
        raise BillingInputError("quoted_work_title must be 1-255 characters.")
    if not new_desc or not new_terms:
        raise BillingInputError("quoted_work_description and terms are required.")

    op_hash = compute_operation_hash(
        {
            "quote_id": quote.id,
            "quoted_work_title": new_title,
            "quoted_work_description": new_desc,
            "inclusions": new_inc,
            "exclusions": new_exc,
            "total_minor": new_total,
            "currency": new_currency,
            "tax_lines": new_tax,
            "terms": new_terms,
            "terms_version": new_terms_ver,
            "cancellation_terms": new_cancel,
            "payment_due_days": new_due_days,
            "expires_at": new_expires.astimezone(UTC).isoformat(),
            "work_plan_id": new_plan_id,
            "work_plan_revision": new_plan_rev,
            "uses_legal_agents": new_uses_la,
            "internal_estimate_minor": new_est,
            "drafted_by_agent": bool(drafted_by_agent),
        }
    )

    existing_rev = (
        await session.execute(
            select(QuoteRevision).where(
                QuoteRevision.quote_id == quote.id, QuoteRevision.operation_id == op_id
            )
        )
    ).scalar_one_or_none()
    if existing_rev is not None:
        if existing_rev.operation_hash != op_hash:
            raise OperationConflictError(
                "This operation_id was already used for a different quote revision."
            )
        return quote, existing_rev

    if quote.status in TERMINAL_QUOTE_STATES:
        raise InvalidTransitionError(
            f"Quote in status '{quote.status}' cannot be revised; create a new follow-on quote."
        )
    if quote.status != QUOTE_DRAFT:
        assert_quote_transition(quote.status, QUOTE_DRAFT)

    await _check_no_private_matter_leakage(
        session,
        matter_id=quote.matter_id,
        texts=[new_title, new_desc, *new_inc, *new_exc, *(t["label"] for t in new_tax)],
    )

    now = await database_time(session)
    if new_expires <= now:
        raise BillingInputError("expires_at must be in the future.")

    next_rev_num = quote.current_revision + 1
    new_hash = compute_quote_hash(
        matter_id=quote.matter_id,
        client_user_id=quote.client_user_id,
        payee_agent_id=quote.payee_agent_id,
        payee_principal_key=quote.payee_principal_key,
        payee_display_name=quote.payee_display_name,
        payee_handle=quote.payee_handle,
        revision=next_rev_num,
        quoted_work_title=new_title,
        quoted_work_description=new_desc,
        inclusions=new_inc,
        exclusions=new_exc,
        total_minor=new_total,
        currency=new_currency,
        tax_lines=new_tax,
        terms=new_terms,
        terms_version=new_terms_ver,
        cancellation_terms=new_cancel,
        payment_due_days=new_due_days,
        expires_at=new_expires,
        work_plan_id=new_plan_id,
        work_plan_revision=new_plan_rev,
        uses_legal_agents=new_uses_la,
        follows_quote_id=quote.follows_quote_id,
    )

    rev = QuoteRevision(
        quote_id=quote.id,
        revision=next_rev_num,
        quote_hash=new_hash,
        quoted_work_title=new_title,
        quoted_work_description=new_desc,
        inclusions=new_inc,
        exclusions=new_exc,
        total_minor=new_total,
        currency=new_currency,
        tax_lines=new_tax,
        terms=new_terms,
        terms_version=new_terms_ver,
        cancellation_terms=new_cancel,
        payment_due_days=new_due_days,
        expires_at=new_expires.astimezone(UTC),
        work_plan_id=new_plan_id,
        work_plan_revision=new_plan_rev,
        uses_legal_agents=new_uses_la,
        internal_estimate_minor=new_est,
        drafted_by_agent=bool(drafted_by_agent),
        drafted_by_user_id=user_id,
        operation_id=op_id,
        operation_hash=op_hash,
        created_at=now,
    )
    session.add(rev)

    # Void prior approval on the quote head while preserving historical approval rows append-only.
    quote.current_revision = next_rev_num
    quote.current_hash = new_hash
    quote.status = QUOTE_DRAFT
    quote.approved_revision = None
    quote.approved_hash = None
    quote.approved_at = None
    await session.flush()
    return quote, rev


# --- Quotes: Approve, Send, Reject, Withdraw ---


async def approve_quote(
    session: AsyncSession,
    *,
    quote_id: str,
    user_id: str,
    expected_revision: int,
    expected_quote_hash: str,
    operation_id: str,
    send_immediately: bool = True,
    caller_is_agent: bool = False,
) -> tuple[Quote, QuoteApproval]:
    """Approve an exact quote revision and hash (human with `bill_approve` only)."""
    _require_person(caller_is_agent)
    op_id = _require_operation_id(operation_id)
    if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or (
        expected_revision < 1
    ):
        raise BillingInputError("expected_revision must be a positive integer.")

    quote = (
        await session.execute(select(Quote).where(Quote.id == quote_id).with_for_update())
    ).scalar_one_or_none()
    if quote is None:
        raise BillingAccessError("Resource not accessible")

    await _require_eligible_payee_agent(
        session,
        agent_id=quote.payee_agent_id,
        user_id=user_id,
        permissions=(PERM_BILL_APPROVE,),
        require_billing_enabled=True,
        lock=True,
    )

    op_hash = compute_operation_hash(
        {
            "action": "approve",
            "quote_id": quote.id,
            "expected_revision": expected_revision,
            "expected_quote_hash": expected_quote_hash,
            "send_immediately": bool(send_immediately),
        }
    )

    existing = (
        await session.execute(
            select(QuoteApproval).where(
                QuoteApproval.quote_id == quote.id, QuoteApproval.operation_id == op_id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.operation_hash != op_hash:
            raise OperationConflictError(
                "This operation_id was already used for a different approval decision."
            )
        return quote, existing

    if quote.current_revision != expected_revision or quote.current_hash != expected_quote_hash:
        raise StaleQuoteError(quote.current_revision, quote.current_hash)

    rev = (
        await session.execute(
            select(QuoteRevision).where(
                QuoteRevision.quote_id == quote.id,
                QuoteRevision.revision == quote.current_revision,
            )
        )
    ).scalar_one()

    now = await database_time(session)
    if rev.expires_at <= now:
        if quote.status in (QUOTE_DRAFT, QUOTE_AWAITING_APPROVAL, QUOTE_APPROVED, QUOTE_SENT):
            assert_quote_transition(quote.status, QUOTE_EXPIRED)
            quote.status = QUOTE_EXPIRED
            quote.expired_at = now
            await session.flush()
        raise QuoteNotOpenError("This quote has expired and cannot be approved.")

    assert_quote_transition(quote.status, QUOTE_APPROVED)
    approval = QuoteApproval(
        quote_id=quote.id,
        quote_revision_id=rev.id,
        revision=rev.revision,
        quote_hash=rev.quote_hash,
        approver_user_id=user_id,
        decision="approved",
        reason=None,
        operation_id=op_id,
        operation_hash=op_hash,
        created_at=now,
    )
    session.add(approval)

    quote.status = QUOTE_APPROVED
    quote.approved_revision = rev.revision
    quote.approved_hash = rev.quote_hash
    quote.approved_at = now

    if send_immediately:
        assert_quote_transition(quote.status, QUOTE_SENT)
        quote.status = QUOTE_SENT
        quote.sent_revision = rev.revision
        quote.sent_at = now
        await _write_timeline_event(
            session,
            matter_id=quote.matter_id,
            quote_id=quote.id,
            event_kind="quote_received",
            actor_user_id=user_id,
            now=now,
        )
        await notifications.create_notification(
            session,
            principal_id=quote.client_user_id,
            notification_type=CONSULTATION_UPDATE,
            object_type=OBJ_BILLING,
            object_id=quote.id,
            status_code="quote_sent",
            revision=f"sent_{rev.revision}",
        )

    await session.flush()
    return quote, approval


async def send_quote(
    session: AsyncSession,
    *,
    quote_id: str,
    user_id: str,
    operation_id: str,
    caller_is_agent: bool = False,
) -> Quote:
    """Send an approved quote revision to the client; refuses any unapproved revision."""
    _require_person(caller_is_agent)
    op_id = _require_operation_id(operation_id)
    quote = (
        await session.execute(select(Quote).where(Quote.id == quote_id).with_for_update())
    ).scalar_one_or_none()
    if quote is None:
        raise BillingAccessError("Resource not accessible")

    await _require_eligible_payee_agent(
        session,
        agent_id=quote.payee_agent_id,
        user_id=user_id,
        permissions=(PERM_BILL_APPROVE,),
        require_billing_enabled=True,
        lock=True,
    )

    op_hash = compute_operation_hash({"action": "send", "quote_id": quote.id})
    existing = await _check_operation_key(
        session, scope="quote_send", target_id=quote.id, operation_id=op_id, operation_hash=op_hash
    )
    if existing is not None:
        return quote

    # Invariant 1: verify an approval record exists for this exact revision & hash.
    rev = (
        await session.execute(
            select(QuoteRevision).where(
                QuoteRevision.quote_id == quote.id,
                QuoteRevision.revision == quote.current_revision,
            )
        )
    ).scalar_one()
    approval = (
        await session.execute(
            select(QuoteApproval).where(
                QuoteApproval.quote_revision_id == rev.id,
                QuoteApproval.decision == "approved",
                QuoteApproval.quote_hash == quote.current_hash,
            )
        )
    ).scalar_one_or_none()
    if (
        approval is None
        or quote.approved_revision != quote.current_revision
        or quote.approved_hash != quote.current_hash
    ):
        raise QuoteNotOpenError("Quote cannot be sent without approval of the current revision.")

    now = await database_time(session)
    if rev.expires_at <= now:
        assert_quote_transition(quote.status, QUOTE_EXPIRED)
        quote.status = QUOTE_EXPIRED
        quote.expired_at = now
        await session.flush()
        raise QuoteNotOpenError("This quote has expired and cannot be sent.")

    assert_quote_transition(quote.status, QUOTE_SENT)
    quote.status = QUOTE_SENT
    quote.sent_revision = rev.revision
    quote.sent_at = now
    await _write_timeline_event(
        session,
        matter_id=quote.matter_id,
        quote_id=quote.id,
        event_kind="quote_received",
        actor_user_id=user_id,
        now=now,
    )
    await _record_operation_key(
        session,
        scope="quote_send",
        target_id=quote.id,
        operation_id=op_id,
        operation_hash=op_hash,
        result_json={"quote_id": quote.id, "sent_revision": rev.revision},
        now=now,
    )
    await notifications.create_notification(
        session,
        principal_id=quote.client_user_id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_BILLING,
        object_id=quote.id,
        status_code="quote_sent",
        revision=f"sent_{rev.revision}",
    )
    await session.flush()
    return quote


async def reject_quote(
    session: AsyncSession,
    *,
    quote_id: str,
    user_id: str,
    expected_revision: int,
    expected_quote_hash: str,
    reason: str,
    operation_id: str,
    caller_is_agent: bool = False,
) -> tuple[Quote, QuoteApproval]:
    """Reject a draft quote revision with a reason, preserving the rejected revision."""
    _require_person(caller_is_agent)
    op_id = _require_operation_id(operation_id)
    clean_reason = _reject_payment_credentials(reason, "reason")
    if not clean_reason:
        raise BillingInputError("A rejection reason is required.")
    if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or (
        expected_revision < 1
    ):
        raise BillingInputError("expected_revision must be a positive integer.")

    quote = (
        await session.execute(select(Quote).where(Quote.id == quote_id).with_for_update())
    ).scalar_one_or_none()
    if quote is None:
        raise BillingAccessError("Resource not accessible")

    await _require_eligible_payee_agent(
        session,
        agent_id=quote.payee_agent_id,
        user_id=user_id,
        permissions=(PERM_BILL_APPROVE,),
        require_billing_enabled=False,
        lock=True,
    )

    op_hash = compute_operation_hash(
        {
            "action": "reject",
            "quote_id": quote.id,
            "expected_revision": expected_revision,
            "expected_quote_hash": expected_quote_hash,
            "reason": clean_reason,
        }
    )
    existing = (
        await session.execute(
            select(QuoteApproval).where(
                QuoteApproval.quote_id == quote.id, QuoteApproval.operation_id == op_id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.operation_hash != op_hash:
            raise OperationConflictError(
                "This operation_id was already used for a different approval decision."
            )
        return quote, existing

    if quote.current_revision != expected_revision or quote.current_hash != expected_quote_hash:
        raise StaleQuoteError(quote.current_revision, quote.current_hash)

    assert_quote_transition(quote.status, QUOTE_REJECTED)
    rev = (
        await session.execute(
            select(QuoteRevision).where(
                QuoteRevision.quote_id == quote.id,
                QuoteRevision.revision == quote.current_revision,
            )
        )
    ).scalar_one()
    now = await database_time(session)

    rejection = QuoteApproval(
        quote_id=quote.id,
        quote_revision_id=rev.id,
        revision=rev.revision,
        quote_hash=rev.quote_hash,
        approver_user_id=user_id,
        decision="rejected",
        reason=clean_reason,
        operation_id=op_id,
        operation_hash=op_hash,
        created_at=now,
    )
    session.add(rejection)
    quote.status = QUOTE_REJECTED
    quote.approved_revision = None
    quote.approved_hash = None
    quote.approved_at = None
    await session.flush()
    return quote, rejection


async def withdraw_quote(
    session: AsyncSession,
    *,
    quote_id: str,
    user_id: str,
    operation_id: str,
    reason: str | None = None,
    caller_is_agent: bool = False,
) -> Quote:
    """Withdraw a quote before acceptance (authorised payee member only)."""
    _require_person(caller_is_agent)
    op_id = _require_operation_id(operation_id)
    clean_reason = _reject_payment_credentials(reason, "reason") if reason else ""

    quote = (
        await session.execute(select(Quote).where(Quote.id == quote_id).with_for_update())
    ).scalar_one_or_none()
    if quote is None:
        raise BillingAccessError("Resource not accessible")

    agent = await session.get(AgentIdentity, quote.payee_agent_id)
    if agent is None or not await _can_user_act_any_permission(
        session, user_id, agent, _PAYEE_DRAFT_PERMS, lock=True
    ):
        raise BillingAccessError("Resource not accessible")

    op_hash = compute_operation_hash(
        {"action": "withdraw", "quote_id": quote.id, "reason": clean_reason}
    )
    existing = await _check_operation_key(
        session,
        scope="quote_withdraw",
        target_id=quote.id,
        operation_id=op_id,
        operation_hash=op_hash,
    )
    if existing is not None:
        return quote

    assert_quote_transition(quote.status, QUOTE_WITHDRAWN)
    now = await database_time(session)
    was_sent = quote.sent_at is not None
    quote.status = QUOTE_WITHDRAWN
    quote.withdrawn_at = now
    quote.approved_revision = None
    quote.approved_hash = None
    if was_sent:
        await _write_timeline_event(
            session,
            matter_id=quote.matter_id,
            quote_id=quote.id,
            event_kind="quote_withdrawn",
            actor_user_id=user_id,
            now=now,
        )
    await _record_operation_key(
        session,
        scope="quote_withdraw",
        target_id=quote.id,
        operation_id=op_id,
        operation_hash=op_hash,
        result_json={"quote_id": quote.id, "status": QUOTE_WITHDRAWN},
        now=now,
    )
    await session.flush()
    return quote


# --- Quotes: Client Acceptance & Decline ---


async def accept_quote(
    session: AsyncSession,
    *,
    quote_id: str,
    user_id: str,
    expected_revision: int,
    expected_quote_hash: str,
    operation_id: str,
    caller_is_agent: bool = False,
) -> tuple[Quote, QuoteAcceptance, Invoice]:
    """Client accepts exact approved/sent/unexpired revision; atomically issues 1 invoice."""
    _require_person(caller_is_agent)
    op_id = _require_operation_id(operation_id)
    if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or (
        expected_revision < 1
    ):
        raise BillingInputError("expected_revision must be a positive integer.")

    quote = (
        await session.execute(select(Quote).where(Quote.id == quote_id).with_for_update())
    ).scalar_one_or_none()
    if quote is None or quote.client_user_id != user_id:
        raise BillingAccessError("Resource not accessible")

    # Never reveal an unsent draft to a client.
    if quote.sent_at is None:
        raise BillingAccessError("Resource not accessible")

    op_hash = compute_operation_hash(
        {
            "action": "accept",
            "quote_id": quote.id,
            "expected_revision": expected_revision,
            "expected_quote_hash": expected_quote_hash,
        }
    )

    # Idempotency check 1: same operation_id.
    existing_by_op = (
        await session.execute(
            select(QuoteAcceptance).where(
                QuoteAcceptance.quote_id == quote.id, QuoteAcceptance.operation_id == op_id
            )
        )
    ).scalar_one_or_none()
    if existing_by_op is not None:
        if existing_by_op.operation_hash != op_hash:
            raise OperationConflictError(
                "This operation_id was already used for a different acceptance."
            )
        inv = (
            await session.execute(
                select(Invoice)
                .where(Invoice.acceptance_id == existing_by_op.id)
                .order_by(Invoice.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
        return quote, existing_by_op, inv

    # Idempotency check 2 (Req 4.7 / Property 2): repeated acceptance of the exact same
    # revision and hash returns the original Acceptance and Invoice.
    if quote.status == QUOTE_ACCEPTED:
        existing_acc = (
            await session.execute(
                select(QuoteAcceptance).where(QuoteAcceptance.quote_id == quote.id)
            )
        ).scalar_one_or_none()
        if (
            existing_acc is not None
            and existing_acc.revision == expected_revision
            and existing_acc.quote_hash == expected_quote_hash
            and existing_acc.client_user_id == user_id
        ):
            inv = (
                await session.execute(
                    select(Invoice)
                    .where(Invoice.acceptance_id == existing_acc.id)
                    .order_by(Invoice.created_at.desc())
                    .limit(1)
                )
            ).scalar_one()
            return quote, existing_acc, inv
        raise QuoteNotOpenError("This quote has already been accepted and is no longer open.")

    if quote.status != QUOTE_SENT:
        raise QuoteNotOpenError(
            "This quote is no longer open for acceptance."
        )

    if quote.current_revision != expected_revision or quote.current_hash != expected_quote_hash:
        raise StaleQuoteError(quote.current_revision, quote.current_hash)

    rev = (
        await session.execute(
            select(QuoteRevision).where(
                QuoteRevision.quote_id == quote.id,
                QuoteRevision.revision == quote.current_revision,
            )
        )
    ).scalar_one()

    now = await database_time(session)
    if rev.expires_at <= now:
        assert_quote_transition(quote.status, QUOTE_EXPIRED)
        quote.status = QUOTE_EXPIRED
        quote.expired_at = now
        await _write_timeline_event(
            session,
            matter_id=quote.matter_id,
            quote_id=quote.id,
            event_kind="quote_expired",
            actor_user_id=None,
            now=now,
        )
        await session.flush()
        raise QuoteNotOpenError("This quote has expired and is no longer open.")

    # Verify live approval still matches exact revision and hash.
    approval = (
        await session.execute(
            select(QuoteApproval).where(
                QuoteApproval.quote_revision_id == rev.id,
                QuoteApproval.decision == "approved",
                QuoteApproval.quote_hash == rev.quote_hash,
            )
        )
    ).scalar_one_or_none()
    if (
        approval is None
        or quote.approved_revision != rev.revision
        or quote.approved_hash != rev.quote_hash
    ):
        raise QuoteNotOpenError("This quote no longer has a valid approval and is not open.")

    # Revalidate payee eligibility at acceptance time.
    act_status = await professional_service.agent_may_act_now(
        session, quote.payee_agent_id, lock=True
    )
    if not act_status.allowed:
        raise QuoteNotOpenError(
            "The professional agent is currently unavailable; this quote is no longer open."
        )

    assert_quote_transition(quote.status, QUOTE_ACCEPTED)

    acceptance = QuoteAcceptance(
        quote_id=quote.id,
        quote_revision_id=rev.id,
        revision=rev.revision,
        quote_hash=rev.quote_hash,
        client_user_id=user_id,
        matter_id=quote.matter_id,
        operation_id=op_id,
        operation_hash=op_hash,
        created_at=now,
    )
    session.add(acceptance)
    quote.status = QUOTE_ACCEPTED
    quote.accepted_at = now
    await session.flush()

    # Atomically issue exactly one immutable invoice in the same transaction (Req 5.1).
    settings = (
        await session.execute(
            select(BillingSettings).where(BillingSettings.agent_id == quote.payee_agent_id)
        )
    ).scalar_one_or_none()
    payment_step = settings.payment_step if settings else PAYMENT_STEP_MANUAL
    payment_instructions = settings.payment_instructions if settings else ""

    seq_num, inv_number = await _next_invoice_number(session, quote.payee_principal_key, now)
    payer_name = await _payer_display_name(session, user_id)
    due_at = now + timedelta(days=rev.payment_due_days)

    invoice = Invoice(
        payee_principal_key=quote.payee_principal_key,
        sequence_number=seq_num,
        invoice_number=inv_number,
        quote_id=quote.id,
        quote_revision_id=rev.id,
        quote_revision=rev.revision,
        quote_hash=rev.quote_hash,
        acceptance_id=acceptance.id,
        matter_id=quote.matter_id,
        payer_user_id=user_id,
        payer_display_name=payer_name,
        payee_agent_id=quote.payee_agent_id,
        payee_display_name=quote.payee_display_name,
        payee_handle=quote.payee_handle,
        quoted_work_title=rev.quoted_work_title,
        quoted_work_summary=rev.quoted_work_description,
        total_minor=rev.total_minor,
        currency=rev.currency,
        tax_lines=list(rev.tax_lines),
        platform_fee_minor=0,
        payment_step=payment_step,
        payment_instructions=payment_instructions,
        status=INVOICE_ISSUED,
        issued_at=now,
        due_at=due_at,
        work_hold_state=WORK_HOLD_HELD,
    )
    session.add(invoice)
    await session.flush()

    session.add(
        InvoiceEvent(
            invoice_id=invoice.id,
            event_kind="invoice_issued",
            from_status=None,
            to_status=INVOICE_ISSUED,
            actor_user_id=user_id,
            actor_role="client",
            reason="quote_accepted",
            metadata_json={
                "invoice_number": invoice.invoice_number,
                "quote_revision": rev.revision,
                "total_minor": invoice.total_minor,
                "currency": invoice.currency,
            },
            created_at=now,
        )
    )
    await _write_timeline_event(
        session,
        matter_id=quote.matter_id,
        quote_id=quote.id,
        invoice_id=invoice.id,
        event_kind="quote_accepted",
        actor_user_id=user_id,
        now=now,
    )
    await _write_timeline_event(
        session,
        matter_id=quote.matter_id,
        quote_id=quote.id,
        invoice_id=invoice.id,
        event_kind="invoice_issued",
        actor_user_id=user_id,
        now=now,
    )
    await notifications.notify_agent_principals_any(
        session,
        agent_id=quote.payee_agent_id,
        permissions=_PAYEE_READ_PERMS,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_BILLING,
        object_id=quote.id,
        status_code="quote_accepted",
        revision=f"accepted_{rev.revision}",
    )
    await notifications.create_notification(
        session,
        principal_id=invoice.payer_user_id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_BILLING,
        object_id=invoice.id,
        status_code="invoice_issued",
        revision="issued",
    )
    await session.flush()
    return quote, acceptance, invoice


async def decline_quote(
    session: AsyncSession,
    *,
    quote_id: str,
    user_id: str,
    expected_revision: int,
    expected_quote_hash: str,
    operation_id: str,
    reason: str | None = None,
    caller_is_agent: bool = False,
) -> Quote:
    """Client declines a sent quote at no cost."""
    _require_person(caller_is_agent)
    op_id = _require_operation_id(operation_id)
    if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or (
        expected_revision < 1
    ):
        raise BillingInputError("expected_revision must be a positive integer.")

    quote = (
        await session.execute(select(Quote).where(Quote.id == quote_id).with_for_update())
    ).scalar_one_or_none()
    if quote is None or quote.client_user_id != user_id or quote.sent_at is None:
        raise BillingAccessError("Resource not accessible")

    clean_reason = _reject_payment_credentials(reason, "reason") if reason else ""
    op_hash = compute_operation_hash(
        {
            "action": "decline",
            "quote_id": quote.id,
            "expected_revision": expected_revision,
            "expected_quote_hash": expected_quote_hash,
            "reason": clean_reason,
        }
    )
    existing = await _check_operation_key(
        session,
        scope="quote_decline",
        target_id=quote.id,
        operation_id=op_id,
        operation_hash=op_hash,
    )
    if existing is not None:
        return quote

    if quote.status != QUOTE_SENT:
        raise QuoteNotOpenError("This quote is no longer open to decline.")
    if quote.current_revision != expected_revision or quote.current_hash != expected_quote_hash:
        raise StaleQuoteError(quote.current_revision, quote.current_hash)

    assert_quote_transition(quote.status, QUOTE_DECLINED)
    now = await database_time(session)
    quote.status = QUOTE_DECLINED
    quote.declined_at = now
    await _write_timeline_event(
        session,
        matter_id=quote.matter_id,
        quote_id=quote.id,
        event_kind="quote_declined",
        actor_user_id=user_id,
        now=now,
    )
    await _record_operation_key(
        session,
        scope="quote_decline",
        target_id=quote.id,
        operation_id=op_id,
        operation_hash=op_hash,
        result_json={"quote_id": quote.id, "status": QUOTE_DECLINED},
        now=now,
    )
    await notifications.notify_agent_principals_any(
        session,
        agent_id=quote.payee_agent_id,
        permissions=_PAYEE_READ_PERMS,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_BILLING,
        object_id=quote.id,
        status_code="quote_declined",
        revision=f"declined_{quote.current_revision}",
    )
    await session.flush()
    return quote


# --- Quotes: Read & List ---


async def _user_payee_agent_ids(session: AsyncSession, user_id: str) -> set[str]:
    found: set[str] = set()
    for perm in _PAYEE_READ_PERMS:
        found.update(await authority.agents_user_can_act_for(session, user_id, perm))
    return found


def _serialize_revision(
    rev: QuoteRevision, *, include_internal_estimate: bool
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": rev.id,
        "revision": rev.revision,
        "quote_hash": rev.quote_hash,
        "quoted_work_title": rev.quoted_work_title,
        "quoted_work_description": rev.quoted_work_description,
        "inclusions": list(rev.inclusions or ()),
        "exclusions": list(rev.exclusions or ()),
        "total_minor": rev.total_minor,
        "currency": rev.currency,
        "tax_lines": list(rev.tax_lines or ()),
        "terms": rev.terms,
        "terms_version": rev.terms_version,
        "cancellation_terms": rev.cancellation_terms,
        "payment_due_days": rev.payment_due_days,
        "expires_at": rev.expires_at.isoformat(),
        "work_plan_id": rev.work_plan_id,
        "work_plan_revision": rev.work_plan_revision,
        "uses_legal_agents": rev.uses_legal_agents,
        "drafted_by_agent": rev.drafted_by_agent,
        "created_at": rev.created_at.isoformat(),
    }
    if rev.uses_legal_agents:
        data["legal_agent_disclosure"] = AI_LEGAL_AGENT_DISCLOSURE
    if include_internal_estimate:
        data["internal_estimate_minor"] = rev.internal_estimate_minor
    return data


async def build_quote_view(
    session: AsyncSession, *, quote: Quote, viewer_role: str
) -> dict[str, Any]:
    is_payee = viewer_role == "payee"
    if not is_payee and quote.sent_at is None:
        raise BillingAccessError("Resource not accessible")

    if is_payee:
        display_rev_num = quote.current_revision
        display_status = quote.status
    elif quote.status in (
        QUOTE_SENT,
        QUOTE_ACCEPTED,
        QUOTE_DECLINED,
        QUOTE_EXPIRED,
        QUOTE_WITHDRAWN,
    ):
        display_rev_num = quote.sent_revision or quote.current_revision
        display_status = quote.status
    else:
        # A previously sent quote is currently being revised in draft: never expose draft fields.
        if quote.sent_revision is None:
            raise BillingAccessError("Resource not accessible")
        display_rev_num = quote.sent_revision
        display_status = "superseded"

    rev = (
        await session.execute(
            select(QuoteRevision).where(
                QuoteRevision.quote_id == quote.id, QuoteRevision.revision == display_rev_num
            )
        )
    ).scalar_one()

    settings = (
        await session.execute(
            select(BillingSettings).where(BillingSettings.agent_id == quote.payee_agent_id)
        )
    ).scalar_one_or_none()

    out: dict[str, Any] = {
        "id": quote.id,
        "matter_id": quote.matter_id,
        "client_user_id": quote.client_user_id,
        "payee_agent_id": quote.payee_agent_id,
        "payee_display_name": quote.payee_display_name,
        "payee_handle": quote.payee_handle,
        "follows_quote_id": quote.follows_quote_id,
        "status": display_status,
        "current_revision": rev.revision,
        "current_hash": rev.quote_hash,
        "open_for_acceptance": quote.status == QUOTE_SENT
        and quote.sent_revision == quote.current_revision,
        "approved_revision": quote.approved_revision if is_payee else None,
        "approved_at": quote.approved_at.isoformat() if quote.approved_at else None,
        "sent_at": quote.sent_at.isoformat() if quote.sent_at else None,
        "accepted_at": quote.accepted_at.isoformat() if quote.accepted_at else None,
        "declined_at": quote.declined_at.isoformat() if quote.declined_at else None,
        "withdrawn_at": quote.withdrawn_at.isoformat() if quote.withdrawn_at else None,
        "expired_at": quote.expired_at.isoformat() if quote.expired_at else None,
        "drafted_by_agent": quote.drafted_by_agent,
        "payment_step": settings.payment_step if settings else PAYMENT_STEP_MANUAL,
        "payment_instructions": settings.payment_instructions if settings else "",
        "notices": {
            "agreement_scope": PLATFORM_NON_PARTY_NOTICE,
            "payment_handling": MANUAL_PAYMENT_NOTICE,
            "retention": RETENTION_NOTICE,
        },
        "revision": _serialize_revision(rev, include_internal_estimate=is_payee),
        "created_at": quote.created_at.isoformat(),
    }

    if is_payee:
        revisions = (
            await session.execute(
                select(QuoteRevision)
                .where(QuoteRevision.quote_id == quote.id)
                .order_by(QuoteRevision.revision.asc())
            )
        ).scalars().all()
        approvals = (
            await session.execute(
                select(QuoteApproval)
                .where(QuoteApproval.quote_id == quote.id)
                .order_by(QuoteApproval.created_at.asc())
            )
        ).scalars().all()
        out["revisions"] = [
            _serialize_revision(r, include_internal_estimate=True) for r in revisions
        ]
        out["approvals"] = [
            {
                "id": a.id,
                "revision": a.revision,
                "quote_hash": a.quote_hash,
                "decision": a.decision,
                "reason": a.reason,
                "approver_display_name": await people.acting_person_name(
                    session, a.approver_user_id
                ),
                "created_at": a.created_at.isoformat(),
            }
            for a in approvals
        ]
    return out


async def get_quote_view(
    session: AsyncSession, *, quote_id: str, user_id: str
) -> dict[str, Any]:
    quote = await session.get(Quote, quote_id)
    if quote is None:
        raise BillingAccessError("Resource not accessible")
    agent = await session.get(AgentIdentity, quote.payee_agent_id)
    if agent is not None and await _can_user_act_any_permission(
        session, user_id, agent, _PAYEE_READ_PERMS
    ):
        return await build_quote_view(session, quote=quote, viewer_role="payee")
    if quote.client_user_id == user_id and quote.sent_at is not None:
        return await build_quote_view(session, quote=quote, viewer_role="client")
    raise BillingAccessError("Resource not accessible")


async def list_quotes(
    session: AsyncSession,
    *,
    user_id: str,
    matter_id: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    payee_agents = await _user_payee_agent_ids(session, user_id)
    conditions = [and_(Quote.client_user_id == user_id, Quote.sent_at.is_not(None))]
    if payee_agents:
        conditions.append(Quote.payee_agent_id.in_(payee_agents))

    stmt = select(Quote).where(or_(*conditions)).order_by(Quote.created_at.desc())
    if matter_id is not None:
        stmt = stmt.where(Quote.matter_id == matter_id)
    if status is not None:
        stmt = stmt.where(Quote.status == status)

    rows = (await session.execute(stmt)).scalars().all()
    views: list[dict[str, Any]] = []
    for q in rows:
        role = "payee" if q.payee_agent_id in payee_agents else "client"
        views.append(await build_quote_view(session, quote=q, viewer_role=role))
    return views


# --- Invoices: Read, List, Document & Receipt ---


async def _authorize_invoice_reader(
    session: AsyncSession, invoice: Invoice, user_id: str
) -> str:
    agent = await session.get(AgentIdentity, invoice.payee_agent_id)
    if agent is not None and await _can_user_act_any_permission(
        session, user_id, agent, _PAYEE_READ_PERMS
    ):
        return "payee"
    if invoice.payer_user_id == user_id:
        return "client"
    raise BillingAccessError("Resource not accessible")


async def build_invoice_view(session: AsyncSession, invoice: Invoice) -> dict[str, Any]:
    payment = (
        await session.execute(
            select(PaymentRecord).where(PaymentRecord.invoice_id == invoice.id)
        )
    ).scalar_one_or_none()
    refunds = (
        await session.execute(
            select(RefundRecord)
            .where(RefundRecord.invoice_id == invoice.id)
            .order_by(RefundRecord.recorded_at.asc())
        )
    ).scalars().all()
    disputes = (
        await session.execute(
            select(BillingDispute)
            .where(BillingDispute.invoice_id == invoice.id)
            .order_by(BillingDispute.created_at.asc())
        )
    ).scalars().all()
    events = (
        await session.execute(
            select(InvoiceEvent)
            .where(InvoiceEvent.invoice_id == invoice.id)
            .order_by(InvoiceEvent.created_at.asc())
        )
    ).scalars().all()

    payment_view: dict[str, Any] | None = None
    if payment is not None:
        recorder_name = await people.acting_person_name(session, payment.recorded_by_user_id)
        payment_view = {
            "id": payment.id,
            "payment_step": payment.payment_step,
            "amount_minor": payment.amount_minor,
            "currency": payment.currency,
            "payment_reference": payment.payment_reference,
            "recorded_by_display_name": recorder_name,
            "recorded_at": payment.recorded_at.isoformat(),
        }

    refund_views = [
        {
            "id": r.id,
            "amount_minor": r.amount_minor,
            "currency": r.currency,
            "reason": r.reason,
            "reason_code": r.reason_code,
            "refund_reference": r.refund_reference,
            "recorded_by_display_name": await people.acting_person_name(
                session, r.recorded_by_user_id
            ),
            "recorded_at": r.recorded_at.isoformat(),
        }
        for r in refunds
    ]

    dispute_views = [
        {
            "id": d.id,
            "reason": d.reason,
            "status": d.status,
            "resolution_note": d.resolution_note,
            "resolved_at": d.resolved_at.isoformat() if d.resolved_at else None,
            "created_at": d.created_at.isoformat(),
        }
        for d in disputes
    ]

    event_views = [
        {
            "id": e.id,
            "event_kind": e.event_kind,
            "from_status": e.from_status,
            "to_status": e.to_status,
            "actor_role": e.actor_role,
            "reason": e.reason,
            "metadata": dict(e.metadata_json or {}),
            "created_at": e.created_at.isoformat(),
        }
        for e in events
    ]

    payment_state = (
        "unpaid"
        if invoice.status == INVOICE_ISSUED
        else "void"
        if invoice.status == INVOICE_VOID
        else invoice.status
    )

    return {
        "id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "sequence_number": invoice.sequence_number,
        "quote_id": invoice.quote_id,
        "quote_revision": invoice.quote_revision,
        "quote_hash": invoice.quote_hash,
        "acceptance_id": invoice.acceptance_id,
        "supersedes_invoice_id": invoice.supersedes_invoice_id,
        "matter_id": invoice.matter_id,
        "payer_user_id": invoice.payer_user_id,
        "payer_display_name": invoice.payer_display_name,
        "payee_agent_id": invoice.payee_agent_id,
        "payee_display_name": invoice.payee_display_name,
        "payee_handle": invoice.payee_handle,
        "quoted_work_title": invoice.quoted_work_title,
        "quoted_work_summary": invoice.quoted_work_summary,
        "total_minor": invoice.total_minor,
        "currency": invoice.currency,
        "tax_lines": list(invoice.tax_lines or ()),
        "platform_fee_minor": invoice.platform_fee_minor,
        "payment_step": invoice.payment_step,
        "payment_instructions": invoice.payment_instructions,
        "status": invoice.status,
        "payment_state": payment_state,
        "refunded_total_minor": invoice.refunded_total_minor,
        "work_hold_state": invoice.work_hold_state,
        "work_released_at": invoice.work_released_at.isoformat()
        if invoice.work_released_at
        else None,
        "delivery_state": invoice.delivery_state,
        "delivery_receipt_id": invoice.delivery_receipt_id,
        "delivered_at": invoice.delivered_at.isoformat() if invoice.delivered_at else None,
        "undelivered_notes": invoice.undelivered_notes,
        "issued_at": invoice.issued_at.isoformat(),
        "due_at": invoice.due_at.isoformat(),
        "paid_at": invoice.paid_at.isoformat() if invoice.paid_at else None,
        "voided_at": invoice.voided_at.isoformat() if invoice.voided_at else None,
        "void_reason": invoice.void_reason,
        "payment": payment_view,
        "refunds": refund_views,
        "disputes": dispute_views,
        "events": event_views,
        "notices": {
            "payment_handling": MANUAL_PAYMENT_NOTICE,
            "agreement_scope": PLATFORM_NON_PARTY_NOTICE,
            "retention": RETENTION_NOTICE,
        },
    }


async def get_invoice_view(
    session: AsyncSession, *, invoice_id: str, user_id: str
) -> dict[str, Any]:
    invoice = await session.get(Invoice, invoice_id)
    if invoice is None:
        raise BillingAccessError("Resource not accessible")
    await _authorize_invoice_reader(session, invoice, user_id)
    return await build_invoice_view(session, invoice)


async def list_invoices(
    session: AsyncSession,
    *,
    user_id: str,
    matter_id: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    payee_agents = await _user_payee_agent_ids(session, user_id)
    conditions = [Invoice.payer_user_id == user_id]
    if payee_agents:
        conditions.append(Invoice.payee_agent_id.in_(payee_agents))
    stmt = select(Invoice).where(or_(*conditions)).order_by(Invoice.issued_at.desc())
    if matter_id is not None:
        stmt = stmt.where(Invoice.matter_id == matter_id)
    if status is not None:
        stmt = stmt.where(Invoice.status == status)
    rows = (await session.execute(stmt)).scalars().all()
    return [await build_invoice_view(session, inv) for inv in rows]


def _format_minor_display(minor: int, currency: str) -> str:
    """Format integer minor units as decimal display string using pure integer arithmetic."""
    sign = "-" if minor < 0 else ""
    abs_minor = abs(minor)
    major, frac = divmod(abs_minor, 100)
    return f"{sign}{major}.{frac:02d} {currency}"


async def render_invoice_document(
    session: AsyncSession,
    *,
    invoice_id: str,
    user_id: str,
    kind: str = "invoice",
    doc_format: str = "json",
) -> tuple[str, str | dict[str, Any]]:
    """Build downloadable invoice or paid receipt in json, html, or text format."""
    if kind not in ("invoice", "receipt"):
        raise BillingInputError("kind must be 'invoice' or 'receipt'.")
    if doc_format not in ("json", "html", "text"):
        raise BillingInputError("format must be 'json', 'html', or 'text'.")

    invoice = await session.get(Invoice, invoice_id)
    if invoice is None:
        raise BillingAccessError("Resource not accessible")
    await _authorize_invoice_reader(session, invoice, user_id)

    view = await build_invoice_view(session, invoice)
    if kind == "receipt":
        if view["payment"] is None or invoice.status not in (
            INVOICE_PAID,
            INVOICE_PARTLY_REFUNDED,
            INVOICE_REFUNDED,
        ):
            raise ReceiptUnavailableError(
                "A payment receipt is only available once payment has been confirmed."
            )

    payload: dict[str, Any] = {
        "document_kind": kind,
        "invoice_id": view["id"],
        "invoice_number": view["invoice_number"],
        "status": view["status"],
        "issued_at": view["issued_at"],
        "due_at": view["due_at"],
        "paid_at": view["paid_at"],
        "payer_display_name": view["payer_display_name"],
        "payee_display_name": view["payee_display_name"],
        "payee_handle": view["payee_handle"],
        "quoted_work_title": view["quoted_work_title"],
        "quoted_work_summary": view["quoted_work_summary"],
        "quote_revision": view["quote_revision"],
        "quote_hash": view["quote_hash"],
        "total_minor": view["total_minor"],
        "currency": view["currency"],
        "formatted_total": _format_minor_display(invoice.total_minor, invoice.currency),
        "tax_lines": view["tax_lines"],
        "platform_fee_minor": view["platform_fee_minor"],
        "payment_step": view["payment_step"],
        "payment_instructions": view["payment_instructions"],
        "payment": view["payment"],
        "refunded_total_minor": view["refunded_total_minor"],
        "refunds": view["refunds"],
        "notices": view["notices"],
    }

    if doc_format == "json":
        return "application/json", payload

    heading = "PAYMENT RECEIPT" if kind == "receipt" else "INVOICE"
    payee_line = (
        f"{invoice.payee_display_name} ({invoice.payee_handle})"
        if invoice.payee_handle
        else invoice.payee_display_name
    )
    formatted_total = _format_minor_display(invoice.total_minor, invoice.currency)

    if doc_format == "text":
        lines = [
            f"{heading} {invoice.invoice_number}",
            f"Status: {invoice.status}",
            f"Payee: {payee_line}",
            f"Payer: {invoice.payer_display_name}",
            f"Issued: {view['issued_at']}",
            f"Due: {view['due_at']}",
            f"Quoted Work: {invoice.quoted_work_title}",
            f"Description: {invoice.quoted_work_summary}",
            f"Quote Revision: {invoice.quote_revision} ({invoice.quote_hash[:16]})",
            f"Total: {formatted_total} ({invoice.total_minor} minor units)",
        ]
        for tax in view["tax_lines"]:
            lines.append(
                f"Tax - {tax['label']}: "
                f"{_format_minor_display(tax['amount_minor'], invoice.currency)}"
            )
        if view["payment"] is not None:
            p = view["payment"]
            lines.extend(
                [
                    f"Payment Method: {p['payment_step']}",
                    f"Payment Reference: {p['payment_reference']}",
                    f"Paid At: {p['recorded_at']}",
                    f"Recorded By: {p['recorded_by_display_name']}",
                ]
            )
        elif invoice.payment_instructions:
            lines.append(f"Payment Instructions: {invoice.payment_instructions}")
        lines.extend(["", MANUAL_PAYMENT_NOTICE, PLATFORM_NON_PARTY_NOTICE])
        return "text/plain; charset=utf-8", "\n".join(lines)

    # Clean printable HTML (all dynamic strings escaped).
    e = html.escape
    tax_rows = "".join(
        f"<tr><td>{e(str(t['label']))}</td>"
        f"<td>{e(_format_minor_display(int(t['amount_minor']), invoice.currency))}</td></tr>"
        for t in view["tax_lines"]
    )
    payment_block = ""
    if view["payment"] is not None:
        p = view["payment"]
        payment_block = (
            "<section><h2>Payment Confirmation</h2>"
            f"<p><strong>Method:</strong> {e(str(p['payment_step']))}</p>"
            f"<p><strong>Reference:</strong> {e(str(p['payment_reference']))}</p>"
            f"<p><strong>Date:</strong> {e(str(p['recorded_at']))}</p>"
            f"<p><strong>Recorded by:</strong> {e(str(p['recorded_by_display_name']))}</p>"
            "</section>"
        )
    elif invoice.payment_instructions:
        payment_block = (
            "<section><h2>How to Pay</h2>"
            f"<p>{e(invoice.payment_instructions)}</p></section>"
        )

    doc_html = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>{e(heading)} {e(invoice.invoice_number)}</title></head><body>"
        f"<h1>{e(heading)} {e(invoice.invoice_number)}</h1>"
        f"<p><strong>Status:</strong> {e(invoice.status)}</p>"
        f"<p><strong>Payee:</strong> {e(payee_line)}</p>"
        f"<p><strong>Payer:</strong> {e(invoice.payer_display_name)}</p>"
        f"<p><strong>Issued:</strong> {e(view['issued_at'])}</p>"
        f"<p><strong>Due:</strong> {e(view['due_at'])}</p>"
        "<section><h2>Quoted Work</h2>"
        f"<p><strong>{e(invoice.quoted_work_title)}</strong></p>"
        f"<p>{e(invoice.quoted_work_summary)}</p>"
        f"<p>Quote revision {invoice.quote_revision} "
        f"(hash {e(invoice.quote_hash[:16])})</p></section>"
        "<section><h2>Amount</h2><table>"
        f"<tr><th>Total</th><td>{e(formatted_total)}</td></tr>"
        f"{tax_rows}</table></section>"
        f"{payment_block}"
        f"<footer><p>{e(MANUAL_PAYMENT_NOTICE)}</p>"
        f"<p>{e(PLATFORM_NON_PARTY_NOTICE)}</p></footer>"
        "</body></html>"
    )
    return "text/html; charset=utf-8", doc_html


# --- Manual Payment Confirmation & Work Release ---


async def confirm_payment(
    session: AsyncSession,
    *,
    invoice_id: str,
    user_id: str,
    amount_minor: int,
    currency: str,
    payment_reference: str,
    operation_id: str,
    caller_is_agent: bool = False,
    payment_step: PaymentStep = DEFAULT_MANUAL_PAYMENT_STEP,
) -> tuple[Invoice, PaymentRecord]:
    """Confirm payment via the configured PaymentStep; idempotent and exact-amount only."""
    _require_person(caller_is_agent)
    op_id = _require_operation_id(operation_id)
    amount = _require_minor_int(amount_minor, "amount_minor")
    curr = _require_currency(currency)

    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if invoice is None:
        raise BillingAccessError("Resource not accessible")

    # Enforce live billing confirmation permission before any state inspection.
    agent = await session.get(AgentIdentity, invoice.payee_agent_id)
    if agent is None or not await authority.can_act_for_agent(
        session, user_id, agent, PERM_BILL_CONFIRM, lock=True
    ):
        raise BillingAccessError("Resource not accessible")

    clean_ref = _reject_payment_credentials(payment_reference, "payment_reference", strict_ref=True)
    op_hash = compute_operation_hash(
        {
            "action": "confirm_payment",
            "invoice_id": invoice.id,
            "amount_minor": amount,
            "currency": curr,
            "payment_reference": clean_ref,
        }
    )

    existing_payment = (
        await session.execute(
            select(PaymentRecord).where(PaymentRecord.invoice_id == invoice.id)
        )
    ).scalar_one_or_none()
    if existing_payment is not None:
        if existing_payment.operation_id == op_id:
            if existing_payment.operation_hash != op_hash:
                raise OperationConflictError(
                    "This operation_id was already used with different payment details."
                )
            return invoice, existing_payment
        # Repeated payment report for the exact same payment returns the original record (Req 6.7).
        if (
            existing_payment.amount_minor == amount
            and existing_payment.currency == curr
            and existing_payment.payment_reference == clean_ref
        ):
            return invoice, existing_payment
        if amount != invoice.total_minor or curr != invoice.currency:
            raise PaymentAmountMismatchError(
                expected_minor=invoice.total_minor,
                received_minor=amount,
                expected_currency=invoice.currency,
                received_currency=curr,
            )
        raise InvalidTransitionError("Invoice already has a confirmed payment record.")

    assert_invoice_transition(invoice.status, INVOICE_PAID)
    now = await database_time(session)

    verified = await payment_step.verify_payment(
        session,
        invoice=invoice,
        actor_user_id=user_id,
        amount_minor=amount,
        currency=curr,
        payment_reference=clean_ref,
        now=now,
    )

    payment = PaymentRecord(
        invoice_id=invoice.id,
        payment_step=verified.payment_step,
        amount_minor=verified.amount_minor,
        currency=verified.currency,
        payment_reference=verified.payment_reference,
        recorded_by_user_id=verified.recorded_by_user_id,
        recorded_at=verified.recorded_at,
        provider_payment_id=verified.provider_payment_id,
        operation_id=op_id,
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
            actor_user_id=user_id,
            actor_role="payee_member",
            reason="manual_confirmation",
            metadata_json={
                "payment_id": payment.id,
                "payment_step": payment.payment_step,
                "amount_minor": payment.amount_minor,
                "currency": payment.currency,
                "payment_reference": payment.payment_reference,
            },
            created_at=now,
        )
    )
    await _write_timeline_event(
        session,
        matter_id=invoice.matter_id,
        quote_id=invoice.quote_id,
        invoice_id=invoice.id,
        event_kind="payment_recorded",
        actor_user_id=user_id,
        now=now,
    )

    # Revalidate payee and quote state before releasing work hold (Req 7.2).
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
                actor_user_id=user_id,
                actor_role="system",
                reason="invoice_paid",
                metadata_json={"grants_other_authority": False},
                created_at=now,
            )
        )
        await _write_timeline_event(
            session,
            matter_id=invoice.matter_id,
            quote_id=invoice.quote_id,
            invoice_id=invoice.id,
            event_kind="work_started",
            actor_user_id=user_id,
            now=now,
        )

    await notifications.create_notification(
        session,
        principal_id=invoice.payer_user_id,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_BILLING,
        object_id=invoice.id,
        status_code="invoice_paid",
        revision="paid",
    )
    await session.flush()
    return invoice, payment


# --- Void & Optional Reissue (Req 5.3) ---


async def void_invoice(
    session: AsyncSession,
    *,
    invoice_id: str,
    user_id: str,
    reason: str,
    operation_id: str,
    reissue: bool = False,
    new_due_days: int | None = None,
    caller_is_agent: bool = False,
) -> tuple[Invoice, Invoice | None]:
    """Void an issued invoice with reason; never edits original. Optionally reissues a new one."""
    _require_person(caller_is_agent)
    op_id = _require_operation_id(operation_id)
    clean_reason = _reject_payment_credentials(reason, "reason")
    if not clean_reason:
        raise BillingInputError("A reason is required to void an invoice.")

    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if invoice is None:
        raise BillingAccessError("Resource not accessible")

    agent = await session.get(AgentIdentity, invoice.payee_agent_id)
    if agent is None or not await authority.can_act_for_agent(
        session, user_id, agent, PERM_BILL_CONFIRM, lock=True
    ):
        raise BillingAccessError("Resource not accessible")

    if new_due_days is not None and (
        isinstance(new_due_days, bool)
        or not isinstance(new_due_days, int)
        or not (1 <= new_due_days <= 365)
    ):
        raise BillingInputError("new_due_days must be an integer between 1 and 365.")

    op_hash = compute_operation_hash(
        {
            "action": "void_invoice",
            "invoice_id": invoice.id,
            "reason": clean_reason,
            "reissue": bool(reissue),
            "new_due_days": new_due_days,
        }
    )
    existing = await _check_operation_key(
        session,
        scope="invoice_void",
        target_id=invoice.id,
        operation_id=op_id,
        operation_hash=op_hash,
    )
    if existing is not None:
        reissued_id = existing.result_json.get("reissued_invoice_id")
        reissued = await session.get(Invoice, reissued_id) if reissued_id else None
        return invoice, reissued

    assert_invoice_transition(invoice.status, INVOICE_VOID)
    now = await database_time(session)

    invoice.status = INVOICE_VOID
    invoice.voided_at = now
    invoice.void_reason = clean_reason
    invoice.work_hold_state = WORK_HOLD_STOPPED if reissue else WORK_HOLD_EXPIRED

    session.add(
        InvoiceEvent(
            invoice_id=invoice.id,
            event_kind="invoice_voided",
            from_status=INVOICE_ISSUED,
            to_status=INVOICE_VOID,
            actor_user_id=user_id,
            actor_role="payee_member",
            reason=clean_reason,
            metadata_json={"reissue": bool(reissue)},
            created_at=now,
        )
    )
    await session.flush()

    reissued_invoice: Invoice | None = None
    if reissue:
        rev = await session.get(QuoteRevision, invoice.quote_revision_id)
        due_days = (
            new_due_days
            if new_due_days is not None
            else (rev.payment_due_days if rev is not None else 14)
        )
        seq_num, inv_number = await _next_invoice_number(
            session, invoice.payee_principal_key, now
        )
        reissued_invoice = Invoice(
            payee_principal_key=invoice.payee_principal_key,
            sequence_number=seq_num,
            invoice_number=inv_number,
            quote_id=invoice.quote_id,
            quote_revision_id=invoice.quote_revision_id,
            quote_revision=invoice.quote_revision,
            quote_hash=invoice.quote_hash,
            acceptance_id=invoice.acceptance_id,
            supersedes_invoice_id=invoice.id,
            matter_id=invoice.matter_id,
            payer_user_id=invoice.payer_user_id,
            payer_display_name=invoice.payer_display_name,
            payee_agent_id=invoice.payee_agent_id,
            payee_display_name=invoice.payee_display_name,
            payee_handle=invoice.payee_handle,
            quoted_work_title=invoice.quoted_work_title,
            quoted_work_summary=invoice.quoted_work_summary,
            total_minor=invoice.total_minor,
            currency=invoice.currency,
            tax_lines=list(invoice.tax_lines),
            platform_fee_minor=0,
            payment_step=invoice.payment_step,
            payment_instructions=invoice.payment_instructions,
            status=INVOICE_ISSUED,
            issued_at=now,
            due_at=now + timedelta(days=due_days),
            work_hold_state=WORK_HOLD_HELD,
        )
        session.add(reissued_invoice)
        await session.flush()
        session.add(
            InvoiceEvent(
                invoice_id=reissued_invoice.id,
                event_kind="invoice_reissued",
                from_status=None,
                to_status=INVOICE_ISSUED,
                actor_user_id=user_id,
                actor_role="payee_member",
                reason=clean_reason,
                metadata_json={
                    "supersedes_invoice_id": invoice.id,
                    "invoice_number": reissued_invoice.invoice_number,
                },
                created_at=now,
            )
        )
        await _write_timeline_event(
            session,
            matter_id=invoice.matter_id,
            quote_id=invoice.quote_id,
            invoice_id=reissued_invoice.id,
            event_kind="invoice_issued",
            actor_user_id=user_id,
            now=now,
        )

    await _record_operation_key(
        session,
        scope="invoice_void",
        target_id=invoice.id,
        operation_id=op_id,
        operation_hash=op_hash,
        result_json={
            "voided_invoice_id": invoice.id,
            "reissued_invoice_id": reissued_invoice.id if reissued_invoice else None,
        },
        now=now,
    )
    await session.flush()
    return invoice, reissued_invoice


# --- Hold-Work-Until-Paid Gate & Expiry (Req 7.1-7.7) ---


@dataclass(frozen=True)
class WorkReleaseDecision:
    allowed: bool
    reason_code: str
    client_status_text: str
    quote_id: str
    invoice_id: str | None
    invoice_status: str | None
    work_hold_state: str
    grants_other_authority: bool = False
    independent_gates_required: tuple[str, ...] = (
        "conflict_screening",
        "substantive_consent",
        "release_gate",
    )


async def check_quote_work_release(
    session: AsyncSession,
    *,
    quote_id: str,
    now: datetime | None = None,
) -> WorkReleaseDecision:
    """Evaluate whether quoted work may start (billing hold only; never bypasses other gates)."""
    current_time = now or await database_time(session)
    quote = await session.get(Quote, quote_id)
    if quote is None or quote.status != QUOTE_ACCEPTED:
        return WorkReleaseDecision(
            allowed=False,
            reason_code="quote_not_accepted",
            client_status_text="Work has not started because no quote has been accepted.",
            quote_id=quote_id,
            invoice_id=None,
            invoice_status=None,
            work_hold_state=WORK_HOLD_HELD,
        )

    acceptance = (
        await session.execute(
            select(QuoteAcceptance).where(QuoteAcceptance.quote_id == quote.id)
        )
    ).scalar_one_or_none()
    if acceptance is None:
        return WorkReleaseDecision(
            allowed=False,
            reason_code="acceptance_missing",
            client_status_text="Work has not started because quote acceptance is missing.",
            quote_id=quote.id,
            invoice_id=None,
            invoice_status=None,
            work_hold_state=WORK_HOLD_HELD,
        )

    invoice = (
        await session.execute(
            select(Invoice)
            .where(Invoice.acceptance_id == acceptance.id, Invoice.status != INVOICE_VOID)
            .order_by(Invoice.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if invoice is None:
        return WorkReleaseDecision(
            allowed=False,
            reason_code="invoice_void",
            client_status_text="Work has not started because the invoice was voided.",
            quote_id=quote.id,
            invoice_id=None,
            invoice_status=INVOICE_VOID,
            work_hold_state=WORK_HOLD_EXPIRED,
        )

    if invoice.work_hold_state == WORK_HOLD_STOPPED:
        return WorkReleaseDecision(
            allowed=False,
            reason_code="work_stopped",
            client_status_text="Work was stopped and cannot proceed.",
            quote_id=quote.id,
            invoice_id=invoice.id,
            invoice_status=invoice.status,
            work_hold_state=invoice.work_hold_state,
        )

    if invoice.status == INVOICE_ISSUED:
        if invoice.due_at <= current_time:
            return WorkReleaseDecision(
                allowed=False,
                reason_code="invoice_overdue",
                client_status_text=(
                    "Work has not started because the invoice passed its due date unpaid."
                ),
                quote_id=quote.id,
                invoice_id=invoice.id,
                invoice_status=invoice.status,
                work_hold_state=WORK_HOLD_EXPIRED,
            )
        return WorkReleaseDecision(
            allowed=False,
            reason_code="awaiting_payment",
            client_status_text=(
                "Work has not started. Payment confirmation on the issued invoice is required "
                "before quoted work can begin."
            ),
            quote_id=quote.id,
            invoice_id=invoice.id,
            invoice_status=invoice.status,
            work_hold_state=invoice.work_hold_state,
        )

    if invoice.status in (INVOICE_PARTLY_REFUNDED, INVOICE_REFUNDED):
        return WorkReleaseDecision(
            allowed=False,
            reason_code="invoice_refunded",
            client_status_text="This invoice has been refunded; work is not released.",
            quote_id=quote.id,
            invoice_id=invoice.id,
            invoice_status=invoice.status,
            work_hold_state=invoice.work_hold_state,
        )

    payment = (
        await session.execute(
            select(PaymentRecord).where(PaymentRecord.invoice_id == invoice.id)
        )
    ).scalar_one_or_none()
    if (
        payment is None
        or payment.amount_minor != invoice.total_minor
        or payment.currency != invoice.currency
    ):
        return WorkReleaseDecision(
            allowed=False,
            reason_code="payment_record_missing",
            client_status_text="Work has not started because no matching payment record exists.",
            quote_id=quote.id,
            invoice_id=invoice.id,
            invoice_status=invoice.status,
            work_hold_state=WORK_HOLD_HELD,
        )

    act_status = await professional_service.agent_may_act_now(session, quote.payee_agent_id)
    if not act_status.allowed:
        return WorkReleaseDecision(
            allowed=False,
            reason_code=act_status.code or "payee_ineligible",
            client_status_text="Work is paused because the professional agent is not active.",
            quote_id=quote.id,
            invoice_id=invoice.id,
            invoice_status=invoice.status,
            work_hold_state=invoice.work_hold_state,
        )

    if invoice.work_hold_state == WORK_HOLD_HELD:
        invoice.work_hold_state = WORK_HOLD_RELEASED
        invoice.work_released_at = current_time
        session.add(
            InvoiceEvent(
                invoice_id=invoice.id,
                event_kind="work_hold_released",
                from_status=invoice.status,
                to_status=invoice.status,
                actor_user_id=None,
                actor_role="system",
                reason="payment_revalidated",
                metadata_json={"grants_other_authority": False},
                created_at=current_time,
            )
        )
        await _write_timeline_event(
            session,
            matter_id=invoice.matter_id,
            quote_id=invoice.quote_id,
            invoice_id=invoice.id,
            event_kind="work_started",
            actor_user_id=None,
            now=current_time,
        )
        await session.flush()

    return WorkReleaseDecision(
        allowed=True,
        reason_code="paid_ready",
        client_status_text=(
            "Payment is confirmed and the billing hold is released. Quoted work remains subject "
            "to all screening, consent, and review gates."
        ),
        quote_id=quote.id,
        invoice_id=invoice.id,
        invoice_status=invoice.status,
        work_hold_state=invoice.work_hold_state,
        grants_other_authority=False,
    )


async def expire_overdue_unpaid_invoices(
    session: AsyncSession, *, now: datetime | None = None
) -> list[str]:
    """Expire held unpaid invoices past due_at: void invoice, expire hold, notify timeline."""
    current_time = now or await database_time(session)
    overdue = (
        await session.execute(
            select(Invoice)
            .where(Invoice.status == INVOICE_ISSUED, Invoice.due_at <= current_time)
            .with_for_update(skip_locked=True)
        )
    ).scalars().all()
    expired_ids: list[str] = []
    for inv in overdue:
        assert_invoice_transition(inv.status, INVOICE_VOID)
        inv.status = INVOICE_VOID
        inv.voided_at = current_time
        inv.void_reason = "unpaid_at_due_date"
        inv.work_hold_state = WORK_HOLD_EXPIRED
        session.add(
            InvoiceEvent(
                invoice_id=inv.id,
                event_kind="work_hold_expired",
                from_status=INVOICE_ISSUED,
                to_status=INVOICE_VOID,
                actor_user_id=None,
                actor_role="system",
                reason="unpaid_at_due_date",
                metadata_json={"due_at": inv.due_at.isoformat()},
                created_at=current_time,
            )
        )
        await _write_timeline_event(
            session,
            matter_id=inv.matter_id,
            quote_id=inv.quote_id,
            invoice_id=inv.id,
            event_kind="invoice_expired_void",
            actor_user_id=None,
            now=current_time,
        )
        expired_ids.append(inv.id)
    if expired_ids:
        await session.flush()
    return expired_ids


async def expire_overdue_quotes(
    session: AsyncSession, *, now: datetime | None = None
) -> list[str]:
    """Expire open quotes whose current revision passed expires_at."""
    current_time = now or await database_time(session)
    candidates = (
        await session.execute(
            select(Quote)
            .where(
                Quote.status.in_(
                    (QUOTE_DRAFT, QUOTE_AWAITING_APPROVAL, QUOTE_APPROVED, QUOTE_SENT)
                )
            )
            .with_for_update(skip_locked=True)
        )
    ).scalars().all()
    expired_ids: list[str] = []
    for q in candidates:
        rev = (
            await session.execute(
                select(QuoteRevision).where(
                    QuoteRevision.quote_id == q.id, QuoteRevision.revision == q.current_revision
                )
            )
        ).scalar_one_or_none()
        if rev is not None and rev.expires_at <= current_time:
            assert_quote_transition(q.status, QUOTE_EXPIRED)
            was_sent = q.sent_at is not None
            q.status = QUOTE_EXPIRED
            q.expired_at = current_time
            if was_sent:
                await _write_timeline_event(
                    session,
                    matter_id=q.matter_id,
                    quote_id=q.id,
                    event_kind="quote_expired",
                    actor_user_id=None,
                    now=current_time,
                )
            expired_ids.append(q.id)
    if expired_ids:
        await session.flush()
    return expired_ids


async def stop_paid_work(
    session: AsyncSession,
    *,
    invoice_id: str,
    user_id: str,
    reason_code: str,
    caller_is_agent: bool = False,
) -> Invoice:
    """Stop paid work (client cancellation before start, conflict, withdrawal, suspension)."""
    _require_person(caller_is_agent)
    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if invoice is None:
        raise BillingAccessError("Resource not accessible")
    role = await _authorize_invoice_reader(session, invoice, user_id)
    if invoice.status != INVOICE_PAID:
        raise InvalidTransitionError("Only paid invoices can have active paid work stopped.")
    now = await database_time(session)
    invoice.work_hold_state = WORK_HOLD_STOPPED
    session.add(
        InvoiceEvent(
            invoice_id=invoice.id,
            event_kind="work_stopped",
            from_status=invoice.status,
            to_status=invoice.status,
            actor_user_id=user_id,
            actor_role="payee_member" if role == "payee" else "client",
            reason=reason_code[:64],
            metadata_json={"reason_code": reason_code[:64]},
            created_at=now,
        )
    )
    await session.flush()
    return invoice


async def record_delivery(
    session: AsyncSession,
    *,
    invoice_id: str,
    user_id: str,
    delivery_receipt_id: str,
    partial: bool = False,
    undelivered_notes: str | None = None,
    caller_is_agent: bool = False,
) -> Invoice:
    """Link a verified delivery receipt to a paid invoice (never on agent assertion alone)."""
    _require_person(caller_is_agent)
    receipt_id = _reject_payment_credentials(
        delivery_receipt_id, "delivery_receipt_id", strict_ref=True
    )
    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if invoice is None:
        raise BillingAccessError("Resource not accessible")
    agent = await session.get(AgentIdentity, invoice.payee_agent_id)
    if agent is None or not await _can_user_act_any_permission(
        session, user_id, agent, (PERM_BILL_APPROVE, PERM_BILL_CONFIRM, authority.PERM_REVIEW),
        lock=True,
    ):
        raise BillingAccessError("Resource not accessible")
    if invoice.status != INVOICE_PAID:
        raise InvalidTransitionError("Delivery can only be linked to a paid invoice.")
    now = await database_time(session)
    invoice.delivery_state = DELIVERY_PARTLY_DELIVERED if partial else DELIVERY_DELIVERED
    invoice.delivery_receipt_id = receipt_id
    invoice.delivered_at = now
    invoice.undelivered_notes = (
        _reject_payment_credentials(undelivered_notes, "undelivered_notes")
        if undelivered_notes
        else None
    )
    session.add(
        InvoiceEvent(
            invoice_id=invoice.id,
            event_kind="delivery_recorded",
            from_status=invoice.status,
            to_status=invoice.status,
            actor_user_id=user_id,
            actor_role="payee_member",
            reason=invoice.delivery_state,
            metadata_json={"delivery_receipt_id": receipt_id, "partial": bool(partial)},
            created_at=now,
        )
    )
    await session.flush()
    return invoice


# --- Refunds & Disputes (Req 9.4-9.8) ---


async def record_refund(
    session: AsyncSession,
    *,
    invoice_id: str,
    user_id: str,
    amount_minor: int,
    currency: str,
    reason: str,
    refund_reference: str,
    operation_id: str,
    reason_code: str = "payee_decision",
    caller_is_agent: bool = False,
) -> tuple[Invoice, RefundRecord]:
    """Record a full or partial refund on a paid invoice (human with `bill_confirm`)."""
    _require_person(caller_is_agent)
    op_id = _require_operation_id(operation_id)
    amount = _require_minor_int(amount_minor, "amount_minor")
    curr = _require_currency(currency)
    clean_reason = _reject_payment_credentials(reason, "reason")
    clean_ref = _reject_payment_credentials(refund_reference, "refund_reference", strict_ref=True)
    if not clean_reason:
        raise BillingInputError("A refund reason is required.")

    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if invoice is None:
        raise BillingAccessError("Resource not accessible")

    agent = await session.get(AgentIdentity, invoice.payee_agent_id)
    if agent is None or not await authority.can_act_for_agent(
        session, user_id, agent, PERM_BILL_CONFIRM, lock=True
    ):
        raise BillingAccessError("Resource not accessible")

    await _check_no_private_matter_leakage(
        session, matter_id=invoice.matter_id, texts=[clean_ref]
    )

    op_hash = compute_operation_hash(
        {
            "action": "record_refund",
            "invoice_id": invoice.id,
            "amount_minor": amount,
            "currency": curr,
            "reason": clean_reason,
            "reason_code": reason_code,
            "refund_reference": clean_ref,
        }
    )

    existing = (
        await session.execute(
            select(RefundRecord).where(
                RefundRecord.invoice_id == invoice.id, RefundRecord.operation_id == op_id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.operation_hash != op_hash:
            raise OperationConflictError(
                "This operation_id was already used for a different refund."
            )
        return invoice, existing

    if invoice.status not in (INVOICE_PAID, INVOICE_PARTLY_REFUNDED):
        raise InvalidTransitionError(
            f"Cannot record a refund for an invoice in status '{invoice.status}'."
        )
    if curr != invoice.currency:
        raise BillingInputError(
            f"Refund currency '{curr}' must match invoice currency '{invoice.currency}'."
        )

    new_refunded_total = invoice.refunded_total_minor + amount
    if new_refunded_total > invoice.total_minor:
        raise RefundExceedsPaidError(
            f"Refund of {amount} exceeds remaining refundable balance "
            f"({invoice.total_minor - invoice.refunded_total_minor} minor units)."
        )

    target_status = (
        INVOICE_REFUNDED if new_refunded_total == invoice.total_minor else INVOICE_PARTLY_REFUNDED
    )
    assert_invoice_transition(invoice.status, target_status)
    now = await database_time(session)

    refund = RefundRecord(
        invoice_id=invoice.id,
        amount_minor=amount,
        currency=curr,
        reason=clean_reason,
        reason_code=reason_code[:48],
        refund_reference=clean_ref,
        recorded_by_user_id=user_id,
        recorded_at=now,
        operation_id=op_id,
        operation_hash=op_hash,
        created_at=now,
    )
    session.add(refund)
    await session.flush()

    prev_status = invoice.status
    invoice.refunded_total_minor = new_refunded_total
    invoice.status = target_status
    if target_status == INVOICE_REFUNDED:
        invoice.work_hold_state = WORK_HOLD_STOPPED

    session.add(
        InvoiceEvent(
            invoice_id=invoice.id,
            event_kind="refund_recorded",
            from_status=prev_status,
            to_status=target_status,
            actor_user_id=user_id,
            actor_role="payee_member",
            reason=reason_code[:48],
            metadata_json={
                "refund_id": refund.id,
                "amount_minor": amount,
                "currency": curr,
                "refunded_total_minor": new_refunded_total,
                "refund_reference": clean_ref,
            },
            created_at=now,
        )
    )
    await _write_timeline_event(
        session,
        matter_id=invoice.matter_id,
        quote_id=invoice.quote_id,
        invoice_id=invoice.id,
        event_kind="refund_recorded",
        actor_user_id=user_id,
        now=now,
    )
    await session.flush()
    return invoice, refund


async def open_dispute(
    session: AsyncSession,
    *,
    invoice_id: str,
    user_id: str,
    reason: str,
    operation_id: str,
    caller_is_agent: bool = False,
) -> BillingDispute:
    """Client raises a billing dispute on an invoice; platform records and never decides."""
    _require_person(caller_is_agent)
    op_id = _require_operation_id(operation_id)
    clean_reason = _reject_payment_credentials(reason, "reason")
    if not clean_reason:
        raise BillingInputError("A dispute reason is required.")

    invoice = (
        await session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    ).scalar_one_or_none()
    if invoice is None or invoice.payer_user_id != user_id:
        raise BillingAccessError("Resource not accessible")

    op_hash = compute_operation_hash(
        {"action": "open_dispute", "invoice_id": invoice.id, "reason": clean_reason}
    )
    existing = (
        await session.execute(
            select(BillingDispute).where(
                BillingDispute.invoice_id == invoice.id, BillingDispute.operation_id == op_id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.operation_hash != op_hash:
            raise OperationConflictError(
                "This operation_id was already used for a different dispute."
            )
        return existing

    now = await database_time(session)
    dispute = BillingDispute(
        invoice_id=invoice.id,
        opened_by_user_id=user_id,
        reason=clean_reason,
        status=DISPUTE_OPEN,
        operation_id=op_id,
        operation_hash=op_hash,
    )
    session.add(dispute)
    await session.flush()

    session.add(
        InvoiceEvent(
            invoice_id=invoice.id,
            event_kind="dispute_opened",
            from_status=invoice.status,
            to_status=invoice.status,
            actor_user_id=user_id,
            actor_role="client",
            reason="dispute_opened",
            metadata_json={"dispute_id": dispute.id},
            created_at=now,
        )
    )
    await _write_timeline_event(
        session,
        matter_id=invoice.matter_id,
        quote_id=invoice.quote_id,
        invoice_id=invoice.id,
        event_kind="dispute_raised",
        actor_user_id=user_id,
        now=now,
    )
    await notifications.notify_agent_principals_any(
        session,
        agent_id=invoice.payee_agent_id,
        permissions=_PAYEE_READ_PERMS,
        notification_type=CONSULTATION_UPDATE,
        object_type=OBJ_BILLING,
        object_id=invoice.id,
        status_code="invoice_disputed",
        revision=f"dispute_{dispute.id}",
    )
    await session.flush()
    return dispute


async def resolve_dispute(
    session: AsyncSession,
    *,
    invoice_id: str,
    dispute_id: str,
    user_id: str,
    status: str,
    resolution_note: str,
    operation_id: str,
    caller_is_agent: bool = False,
) -> BillingDispute:
    """Record acknowledgement, resolution, or closure of a billing dispute."""
    _require_person(caller_is_agent)
    op_id = _require_operation_id(operation_id)
    if status not in (DISPUTE_ACKNOWLEDGED, DISPUTE_RESOLVED, DISPUTE_CLOSED):
        raise BillingInputError("status must be 'acknowledged', 'resolved', or 'closed'.")
    clean_note = _reject_payment_credentials(resolution_note, "resolution_note")
    if not clean_note:
        raise BillingInputError("resolution_note is required.")

    invoice = await session.get(Invoice, invoice_id)
    if invoice is None:
        raise BillingAccessError("Resource not accessible")

    dispute = (
        await session.execute(
            select(BillingDispute)
            .where(BillingDispute.id == dispute_id, BillingDispute.invoice_id == invoice.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if dispute is None:
        raise BillingAccessError("Resource not accessible")

    agent = await session.get(AgentIdentity, invoice.payee_agent_id)
    is_payee_confirm = agent is not None and await authority.can_act_for_agent(
        session, user_id, agent, PERM_BILL_CONFIRM, lock=True
    )
    is_payer = invoice.payer_user_id == user_id
    if not is_payee_confirm and not is_payer:
        raise BillingAccessError("Resource not accessible")
    if is_payer and not is_payee_confirm and status != DISPUTE_CLOSED:
        raise BillingAccessError("Resource not accessible")

    op_hash = compute_operation_hash(
        {
            "action": "resolve_dispute",
            "dispute_id": dispute.id,
            "status": status,
            "resolution_note": clean_note,
        }
    )
    existing = await _check_operation_key(
        session,
        scope="dispute_resolve",
        target_id=dispute.id,
        operation_id=op_id,
        operation_hash=op_hash,
    )
    if existing is not None:
        return dispute

    if dispute.status in (DISPUTE_RESOLVED, DISPUTE_CLOSED):
        raise InvalidTransitionError(f"Dispute is already '{dispute.status}'.")

    now = await database_time(session)
    dispute.status = status
    dispute.resolution_note = clean_note
    dispute.resolved_by_user_id = user_id
    dispute.resolved_at = now

    session.add(
        InvoiceEvent(
            invoice_id=invoice.id,
            event_kind="dispute_resolved",
            from_status=invoice.status,
            to_status=invoice.status,
            actor_user_id=user_id,
            actor_role="payee_member" if is_payee_confirm else "client",
            reason=status,
            metadata_json={"dispute_id": dispute.id, "dispute_status": status},
            created_at=now,
        )
    )
    await _record_operation_key(
        session,
        scope="dispute_resolve",
        target_id=dispute.id,
        operation_id=op_id,
        operation_hash=op_hash,
        result_json={"dispute_id": dispute.id, "status": status},
        now=now,
    )
    await session.flush()
    return dispute
