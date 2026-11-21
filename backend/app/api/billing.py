"""Billing API routes (billing Groups 1-9).

Request payloads use strict integer minor units (never float), forbid extra
fields, and return RFC-9457 Problem bodies with stable codes. Unauthorised
access returns 404 without revealing whether a quote or invoice exists.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, TypeVar

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import BillingCapabilitiesSummary
from app.core.auth import Principal, get_principal
from app.core.config import Settings, get_settings
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.billing import BillingSettings
from app.services import billing as svc
from app.services import billing_provider

router = APIRouter(tags=["billing"])

T = TypeVar("T", bound=BaseModel)


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TaxLineBody(_Body):
    label: str = Field(min_length=1, max_length=100)
    amount_minor: StrictInt = Field(ge=0)
    rate_bps: StrictInt | None = Field(default=None, ge=0, le=10000)


class BillingSettingsBody(_Body):
    enabled: StrictBool
    payment_step: str = Field(default="manual", min_length=1, max_length=32)
    payment_instructions: str = Field(default="", max_length=2000)
    terms_version: str = Field(default="v1", min_length=1, max_length=64)
    default_terms: str = Field(default="", max_length=5000)
    default_cancellation_terms: str = Field(default="", max_length=3000)
    default_due_days: StrictInt = Field(default=14, ge=1, le=365)
    max_payment_reminders: StrictInt = Field(default=3, ge=0, le=10)


class CreateQuoteBody(_Body):
    matter_id: str = Field(min_length=1, max_length=32)
    payee_agent_id: str = Field(min_length=1, max_length=32)
    client_user_id: str | None = Field(default=None, min_length=1, max_length=32)
    quoted_work_title: str = Field(min_length=1, max_length=255)
    quoted_work_description: str = Field(min_length=1, max_length=4000)
    inclusions: list[str] = Field(default_factory=list, max_length=50)
    exclusions: list[str] = Field(default_factory=list, max_length=50)
    total_minor: StrictInt = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    tax_lines: list[TaxLineBody] = Field(default_factory=list, max_length=20)
    terms: str = Field(min_length=1, max_length=5000)
    terms_version: str | None = Field(default=None, max_length=64)
    cancellation_terms: str | None = Field(default=None, max_length=3000)
    payment_due_days: StrictInt | None = Field(default=None, ge=1, le=365)
    expires_at: datetime
    work_plan_id: str | None = Field(default=None, max_length=64)
    work_plan_revision: StrictInt | None = Field(default=None, ge=1)
    uses_legal_agents: StrictBool = False
    internal_estimate_minor: StrictInt | None = Field(default=None, ge=0)
    drafted_by_agent: StrictBool = False
    follows_quote_id: str | None = Field(default=None, max_length=32)
    operation_id: str = Field(min_length=1, max_length=128)


class ReviseQuoteBody(_Body):
    quoted_work_title: str | None = Field(default=None, min_length=1, max_length=255)
    quoted_work_description: str | None = Field(default=None, min_length=1, max_length=4000)
    inclusions: list[str] | None = Field(default=None, max_length=50)
    exclusions: list[str] | None = Field(default=None, max_length=50)
    total_minor: StrictInt | None = Field(default=None, gt=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    tax_lines: list[TaxLineBody] | None = Field(default=None, max_length=20)
    terms: str | None = Field(default=None, min_length=1, max_length=5000)
    terms_version: str | None = Field(default=None, max_length=64)
    cancellation_terms: str | None = Field(default=None, max_length=3000)
    payment_due_days: StrictInt | None = Field(default=None, ge=1, le=365)
    expires_at: datetime | None = None
    work_plan_id: str | None = Field(default=None, max_length=64)
    work_plan_revision: StrictInt | None = Field(default=None, ge=1)
    uses_legal_agents: StrictBool | None = None
    internal_estimate_minor: StrictInt | None = Field(default=None, ge=0)
    drafted_by_agent: StrictBool = False
    operation_id: str = Field(min_length=1, max_length=128)


class ApproveQuoteBody(_Body):
    expected_revision: StrictInt = Field(ge=1)
    expected_quote_hash: str = Field(min_length=64, max_length=64)
    send_immediately: StrictBool = True
    operation_id: str = Field(min_length=1, max_length=128)


class SendQuoteBody(_Body):
    operation_id: str = Field(min_length=1, max_length=128)


class RejectQuoteBody(_Body):
    expected_revision: StrictInt = Field(ge=1)
    expected_quote_hash: str = Field(min_length=64, max_length=64)
    reason: str = Field(min_length=1, max_length=2000)
    operation_id: str = Field(min_length=1, max_length=128)


class WithdrawQuoteBody(_Body):
    reason: str | None = Field(default=None, max_length=2000)
    operation_id: str = Field(min_length=1, max_length=128)


class AcceptQuoteBody(_Body):
    expected_revision: StrictInt = Field(ge=1)
    expected_quote_hash: str = Field(min_length=64, max_length=64)
    operation_id: str = Field(min_length=1, max_length=128)


class DeclineQuoteBody(_Body):
    expected_revision: StrictInt = Field(ge=1)
    expected_quote_hash: str = Field(min_length=64, max_length=64)
    reason: str | None = Field(default=None, max_length=2000)
    operation_id: str = Field(min_length=1, max_length=128)


class ConfirmPaymentBody(_Body):
    amount_minor: StrictInt = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    payment_reference: str = Field(min_length=1, max_length=128)
    operation_id: str = Field(min_length=1, max_length=128)


class VoidInvoiceBody(_Body):
    reason: str = Field(min_length=1, max_length=2000)
    reissue: StrictBool = False
    new_due_days: StrictInt | None = Field(default=None, ge=1, le=365)
    operation_id: str = Field(min_length=1, max_length=128)


class RecordRefundBody(_Body):
    amount_minor: StrictInt = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    reason: str = Field(min_length=1, max_length=2000)
    reason_code: str = Field(default="payee_decision", min_length=1, max_length=48)
    refund_reference: str = Field(min_length=1, max_length=128)
    operation_id: str = Field(min_length=1, max_length=128)


class OpenDisputeBody(_Body):
    reason: str = Field(min_length=1, max_length=2000)
    operation_id: str = Field(min_length=1, max_length=128)


class ResolveDisputeBody(_Body):
    status: Literal["acknowledged", "resolved", "closed"]
    resolution_note: str = Field(min_length=1, max_length=2000)
    operation_id: str = Field(min_length=1, max_length=128)


async def _parse(request: Request, model: type[T]) -> T:
    try:
        return model.model_validate_json(await request.body())
    except ValidationError as exc:
        raise Problem(422, "billing_input_invalid", "The billing request is not valid.") from exc


def _caller_is_agent(x_agent_id: str | None) -> bool:
    return bool(x_agent_id and x_agent_id.strip())


def _problem(exc: svc.BillingError) -> Problem:
    if isinstance(exc, svc.BillingAccessError):
        return not_found()
    if isinstance(exc, billing_provider.InvalidWebhookSignatureError):
        return Problem(401, exc.code, str(exc))
    if isinstance(exc, svc.BillingUnavailableError):
        return Problem(503, exc.code, str(exc))
    if isinstance(exc, svc.PersonRequiredError):
        return Problem(403, exc.code, str(exc))
    if isinstance(exc, svc.IneligibleBillingAgentError):
        return Problem(exc.status_code, exc.code, str(exc))
    if isinstance(exc, svc.BillingInputError):
        return Problem(422, exc.code, str(exc))
    if isinstance(
        exc,
        svc.StaleQuoteError
        | svc.QuoteNotOpenError
        | svc.InvalidTransitionError
        | svc.OperationConflictError
        | svc.PaymentAmountMismatchError
        | svc.RefundExceedsPaidError
        | svc.ReceiptUnavailableError
        | billing_provider.PaymentIdentityMismatchError,
    ):
        return Problem(409, exc.code, str(exc))
    return Problem(400, exc.code, str(exc))


def _serialize_settings(row: BillingSettings) -> dict[str, Any]:
    return {
        "agent_id": row.agent_id,
        "enabled": row.enabled,
        "payment_step": row.payment_step,
        "payment_instructions": row.payment_instructions,
        "terms_version": row.terms_version,
        "default_terms": row.default_terms,
        "default_cancellation_terms": row.default_cancellation_terms,
        "default_due_days": row.default_due_days,
        "max_payment_reminders": row.max_payment_reminders,
        "revision": row.revision,
    }


# --- Capabilities & Provider Webhook (Groups 10.1, 11.1-11.2) ---


@router.get("/v1/billing/capabilities", response_model=BillingCapabilitiesSummary)
async def get_billing_capabilities_route(
    settings: Settings = Depends(get_settings),
) -> BillingCapabilitiesSummary:
    report = billing_provider.build_billing_capabilities(settings)
    return BillingCapabilitiesSummary(
        capabilities=report["capabilities"],
        live_charging_enabled=report["live_charging_enabled"],
        agent_money_actions_allowed=report["agent_money_actions_allowed"],
        note=report["note"],
    )


@router.post("/v1/billing/provider/webhook")
async def provider_webhook_route(
    request: Request,
    x_billing_signature: str | None = Header(default=None, alias="X-Billing-Signature"),
    x_billing_timestamp: str | None = Header(default=None, alias="X-Billing-Timestamp"),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    raw_body = await request.body()
    try:
        outcome = await billing_provider.process_provider_webhook(
            session,
            raw_body=raw_body,
            signature_header=x_billing_signature,
            timestamp_header=x_billing_timestamp,
            settings=settings,
        )
        await session.commit()
    except svc.PaymentAmountMismatchError as exc:
        # Preserve the content-free amount-mismatch audit event so both sides see the delta.
        await session.commit()
        raise _problem(exc) from exc
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "status": outcome.outcome,
        "idempotent_replay": outcome.idempotent_replay,
        "invoice_id": outcome.invoice.id,
        "invoice_status": outcome.invoice.status,
        "payment_identity": outcome.payment_identity,
        "payment_id": outcome.payment.id if outcome.payment is not None else None,
    }


# --- Settings ---


@router.get("/v1/billing/settings/{agent_id}")
async def get_settings_route(
    agent_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        row = await svc.get_billing_settings(
            session, agent_id=agent_id, user_id=principal.user_id
        )
    except svc.BillingError as exc:
        raise _problem(exc) from exc
    return _serialize_settings(row)


@router.put("/v1/billing/settings/{agent_id}")
async def put_settings_route(
    agent_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, BillingSettingsBody)
    try:
        row = await svc.upsert_billing_settings(
            session,
            agent_id=agent_id,
            user_id=principal.user_id,
            enabled=body.enabled,
            payment_step=body.payment_step,
            payment_instructions=body.payment_instructions,
            terms_version=body.terms_version,
            default_terms=body.default_terms,
            default_cancellation_terms=body.default_cancellation_terms,
            default_due_days=body.default_due_days,
            max_payment_reminders=body.max_payment_reminders,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        await session.commit()
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return _serialize_settings(row)


# --- Quotes ---


@router.post("/v1/quotes", status_code=201)
async def create_quote_route(
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, CreateQuoteBody)
    try:
        quote, _rev = await svc.create_quote(
            session,
            user_id=principal.user_id,
            matter_id=body.matter_id,
            payee_agent_id=body.payee_agent_id,
            client_user_id=body.client_user_id,
            quoted_work_title=body.quoted_work_title,
            quoted_work_description=body.quoted_work_description,
            inclusions=body.inclusions,
            exclusions=body.exclusions,
            total_minor=body.total_minor,
            currency=body.currency,
            tax_lines=[line.model_dump(exclude_none=True) for line in body.tax_lines],
            terms=body.terms,
            terms_version=body.terms_version,
            cancellation_terms=body.cancellation_terms,
            payment_due_days=body.payment_due_days,
            expires_at=body.expires_at,
            work_plan_id=body.work_plan_id,
            work_plan_revision=body.work_plan_revision,
            uses_legal_agents=body.uses_legal_agents,
            internal_estimate_minor=body.internal_estimate_minor,
            drafted_by_agent=body.drafted_by_agent,
            follows_quote_id=body.follows_quote_id,
            operation_id=body.operation_id,
        )
        view = await svc.build_quote_view(session, quote=quote, viewer_role="payee")
        await session.commit()
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return view


@router.get("/v1/quotes")
async def list_quotes_route(
    matter_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    items = await svc.list_quotes(
        session, user_id=principal.user_id, matter_id=matter_id, status=status
    )
    return {"quotes": items}


@router.get("/v1/quotes/{quote_id}")
async def get_quote_route(
    quote_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await svc.get_quote_view(session, quote_id=quote_id, user_id=principal.user_id)
    except svc.BillingError as exc:
        raise _problem(exc) from exc


@router.post("/v1/quotes/{quote_id}/revisions", status_code=201)
async def revise_quote_route(
    quote_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, ReviseQuoteBody)
    try:
        quote, _rev = await svc.revise_quote(
            session,
            quote_id=quote_id,
            user_id=principal.user_id,
            operation_id=body.operation_id,
            quoted_work_title=body.quoted_work_title,
            quoted_work_description=body.quoted_work_description,
            inclusions=body.inclusions,
            exclusions=body.exclusions,
            total_minor=body.total_minor,
            currency=body.currency,
            tax_lines=(
                [line.model_dump(exclude_none=True) for line in body.tax_lines]
                if body.tax_lines is not None
                else None
            ),
            terms=body.terms,
            terms_version=body.terms_version,
            cancellation_terms=body.cancellation_terms,
            payment_due_days=body.payment_due_days,
            expires_at=body.expires_at,
            work_plan_id=body.work_plan_id,
            work_plan_revision=body.work_plan_revision,
            uses_legal_agents=body.uses_legal_agents,
            internal_estimate_minor=body.internal_estimate_minor,
            drafted_by_agent=body.drafted_by_agent,
        )
        view = await svc.build_quote_view(session, quote=quote, viewer_role="payee")
        await session.commit()
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return view


@router.post("/v1/quotes/{quote_id}/approve")
async def approve_quote_route(
    quote_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, ApproveQuoteBody)
    try:
        quote, approval = await svc.approve_quote(
            session,
            quote_id=quote_id,
            user_id=principal.user_id,
            expected_revision=body.expected_revision,
            expected_quote_hash=body.expected_quote_hash,
            operation_id=body.operation_id,
            send_immediately=body.send_immediately,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        view = await svc.build_quote_view(session, quote=quote, viewer_role="payee")
        await session.commit()
    except svc.QuoteNotOpenError as exc:
        await session.commit()
        raise _problem(exc) from exc
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "approval_id": approval.id,
        "decision": approval.decision,
        "quote": view,
    }


@router.post("/v1/quotes/{quote_id}/send")
async def send_quote_route(
    quote_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, SendQuoteBody)
    try:
        quote = await svc.send_quote(
            session,
            quote_id=quote_id,
            user_id=principal.user_id,
            operation_id=body.operation_id,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        view = await svc.build_quote_view(session, quote=quote, viewer_role="payee")
        await session.commit()
    except svc.QuoteNotOpenError as exc:
        await session.commit()
        raise _problem(exc) from exc
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return view


@router.post("/v1/quotes/{quote_id}/reject")
async def reject_quote_route(
    quote_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, RejectQuoteBody)
    try:
        quote, rejection = await svc.reject_quote(
            session,
            quote_id=quote_id,
            user_id=principal.user_id,
            expected_revision=body.expected_revision,
            expected_quote_hash=body.expected_quote_hash,
            reason=body.reason,
            operation_id=body.operation_id,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        view = await svc.build_quote_view(session, quote=quote, viewer_role="payee")
        await session.commit()
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "approval_id": rejection.id,
        "decision": rejection.decision,
        "reason": rejection.reason,
        "quote": view,
    }


@router.post("/v1/quotes/{quote_id}/withdraw")
async def withdraw_quote_route(
    quote_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, WithdrawQuoteBody)
    try:
        quote = await svc.withdraw_quote(
            session,
            quote_id=quote_id,
            user_id=principal.user_id,
            operation_id=body.operation_id,
            reason=body.reason,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        view = await svc.build_quote_view(session, quote=quote, viewer_role="payee")
        await session.commit()
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return view


@router.post("/v1/quotes/{quote_id}/accept")
async def accept_quote_route(
    quote_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, AcceptQuoteBody)
    try:
        quote, acceptance, invoice = await svc.accept_quote(
            session,
            quote_id=quote_id,
            user_id=principal.user_id,
            expected_revision=body.expected_revision,
            expected_quote_hash=body.expected_quote_hash,
            operation_id=body.operation_id,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        quote_view = await svc.build_quote_view(session, quote=quote, viewer_role="client")
        invoice_view = await svc.build_invoice_view(session, invoice)
        await session.commit()
    except svc.QuoteNotOpenError as exc:
        await session.commit()
        raise _problem(exc) from exc
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "acceptance": {
            "id": acceptance.id,
            "quote_id": acceptance.quote_id,
            "revision": acceptance.revision,
            "quote_hash": acceptance.quote_hash,
            "matter_id": acceptance.matter_id,
            "accepted_at": acceptance.created_at.isoformat(),
        },
        "quote": quote_view,
        "invoice": invoice_view,
    }


@router.post("/v1/quotes/{quote_id}/decline")
async def decline_quote_route(
    quote_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, DeclineQuoteBody)
    try:
        quote = await svc.decline_quote(
            session,
            quote_id=quote_id,
            user_id=principal.user_id,
            expected_revision=body.expected_revision,
            expected_quote_hash=body.expected_quote_hash,
            operation_id=body.operation_id,
            reason=body.reason,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        view = await svc.build_quote_view(session, quote=quote, viewer_role="client")
        await session.commit()
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return view


# --- Invoices, Documents, Payments, Void, Refunds, Disputes ---


@router.get("/v1/invoices")
async def list_invoices_route(
    matter_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    items = await svc.list_invoices(
        session, user_id=principal.user_id, matter_id=matter_id, status=status
    )
    return {"invoices": items}


@router.get("/v1/invoices/{invoice_id}")
async def get_invoice_route(
    invoice_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await svc.get_invoice_view(
            session, invoice_id=invoice_id, user_id=principal.user_id
        )
    except svc.BillingError as exc:
        raise _problem(exc) from exc


@router.get("/v1/invoices/{invoice_id}/document")
async def get_invoice_document_route(
    invoice_id: str,
    format: str = Query(default="json"),
    kind: str = Query(default="invoice"),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> Response:
    try:
        media_type, content = await svc.render_invoice_document(
            session,
            invoice_id=invoice_id,
            user_id=principal.user_id,
            kind=kind,
            doc_format=format,
        )
    except svc.BillingError as exc:
        raise _problem(exc) from exc
    if isinstance(content, dict):
        return JSONResponse(content=content)
    return Response(content=content, media_type=media_type)


@router.get("/v1/invoices/{invoice_id}/receipt")
async def get_invoice_receipt_route(
    invoice_id: str,
    format: str = Query(default="json"),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> Response:
    try:
        media_type, content = await svc.render_invoice_document(
            session,
            invoice_id=invoice_id,
            user_id=principal.user_id,
            kind="receipt",
            doc_format=format,
        )
    except svc.BillingError as exc:
        raise _problem(exc) from exc
    if isinstance(content, dict):
        return JSONResponse(content=content)
    return Response(content=content, media_type=media_type)


@router.post("/v1/invoices/{invoice_id}/confirm-payment")
async def confirm_payment_route(
    invoice_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, ConfirmPaymentBody)
    try:
        invoice, payment = await svc.confirm_payment(
            session,
            invoice_id=invoice_id,
            user_id=principal.user_id,
            amount_minor=body.amount_minor,
            currency=body.currency,
            payment_reference=body.payment_reference,
            operation_id=body.operation_id,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        view = await svc.build_invoice_view(session, invoice)
        await session.commit()
    except svc.PaymentAmountMismatchError as exc:
        # Commit the content-free mismatch audit event so both sides can inspect the delta.
        await session.commit()
        raise _problem(exc) from exc
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {"payment_id": payment.id, "invoice": view}


@router.post("/v1/invoices/{invoice_id}/void")
async def void_invoice_route(
    invoice_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, VoidInvoiceBody)
    try:
        voided, reissued = await svc.void_invoice(
            session,
            invoice_id=invoice_id,
            user_id=principal.user_id,
            reason=body.reason,
            operation_id=body.operation_id,
            reissue=body.reissue,
            new_due_days=body.new_due_days,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        voided_view = await svc.build_invoice_view(session, voided)
        reissued_view = (
            await svc.build_invoice_view(session, reissued) if reissued is not None else None
        )
        await session.commit()
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {"invoice": voided_view, "reissued_invoice": reissued_view}


@router.post("/v1/invoices/{invoice_id}/refunds", status_code=201)
async def record_refund_route(
    invoice_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, RecordRefundBody)
    try:
        invoice, refund = await svc.record_refund(
            session,
            invoice_id=invoice_id,
            user_id=principal.user_id,
            amount_minor=body.amount_minor,
            currency=body.currency,
            reason=body.reason,
            reason_code=body.reason_code,
            refund_reference=body.refund_reference,
            operation_id=body.operation_id,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        view = await svc.build_invoice_view(session, invoice)
        await session.commit()
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "refund": {
            "id": refund.id,
            "invoice_id": refund.invoice_id,
            "amount_minor": refund.amount_minor,
            "currency": refund.currency,
            "reason": refund.reason,
            "reason_code": refund.reason_code,
            "refund_reference": refund.refund_reference,
            "recorded_at": refund.recorded_at.isoformat(),
        },
        "invoice": view,
    }


@router.post("/v1/invoices/{invoice_id}/disputes", status_code=201)
async def open_dispute_route(
    invoice_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, OpenDisputeBody)
    try:
        dispute = await svc.open_dispute(
            session,
            invoice_id=invoice_id,
            user_id=principal.user_id,
            reason=body.reason,
            operation_id=body.operation_id,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        await session.commit()
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "id": dispute.id,
        "invoice_id": dispute.invoice_id,
        "reason": dispute.reason,
        "status": dispute.status,
        "created_at": dispute.created_at.isoformat(),
    }


@router.post("/v1/invoices/{invoice_id}/disputes/{dispute_id}/resolve")
async def resolve_dispute_route(
    invoice_id: str,
    dispute_id: str,
    request: Request,
    x_agent_id: str | None = Header(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    body = await _parse(request, ResolveDisputeBody)
    try:
        dispute = await svc.resolve_dispute(
            session,
            invoice_id=invoice_id,
            dispute_id=dispute_id,
            user_id=principal.user_id,
            status=body.status,
            resolution_note=body.resolution_note,
            operation_id=body.operation_id,
            caller_is_agent=_caller_is_agent(x_agent_id),
        )
        await session.commit()
    except svc.BillingError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "id": dispute.id,
        "invoice_id": dispute.invoice_id,
        "status": dispute.status,
        "resolution_note": dispute.resolution_note,
        "resolved_at": dispute.resolved_at.isoformat() if dispute.resolved_at else None,
    }
