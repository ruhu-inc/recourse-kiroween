// Typed billing API client and pure integer-safe currency utilities.
// All monetary amounts use strictly safe integer minor units in one ISO-4217
// currency; floating-point arithmetic is never used for money.
import { ApiError, req, reqRaw } from "./api";

export { ApiError };

export type PaymentStep = "manual" | "provider";
export type BillingCapabilityState = "not_built" | "disabled" | "blocked" | "available";

export interface BillingCapabilitiesSummary {
  capabilities: Record<string, BillingCapabilityState>;
  live_charging_enabled: boolean;
  agent_money_actions_allowed: boolean;
  note: string;
}

export const DEFAULT_BILLING_CAPABILITIES_BANNER =
  "Manual payment confirmation available · Automated provider charging disabled · Agents cannot move money";

/**
 * The same facts as the capabilities banner, worded for the client: how paying
 * works and that no agent can take or move their money.
 */
export function formatClientPaymentNote(
  summary: BillingCapabilitiesSummary | null | undefined,
): string {
  const agents = "No agent can take or move your money.";
  if (summary?.live_charging_enabled) {
    return `You pay securely through Recourse's payment provider. ${agents}`;
  }
  return `You pay the firm directly; they confirm here once it arrives. Recourse doesn't take payments. ${agents}`;
}

export function formatBillingCapabilitiesBanner(
  summary: BillingCapabilitiesSummary | null | undefined,
): string {
  if (!summary) return DEFAULT_BILLING_CAPABILITIES_BANNER;
  const manualState = summary.capabilities["billing.manual_payments"];
  const providerState = summary.capabilities["billing.provider_payments"];
  const manualLabel =
    manualState === "available"
      ? "Manual payment confirmation available"
      : `Manual payment confirmation ${manualState ?? "unavailable"}`;
  const providerLabel = summary.live_charging_enabled
    ? "Automated provider charging enabled"
    : providerState === "blocked"
      ? "Automated provider charging blocked"
      : "Automated provider charging disabled";
  const agentLabel = summary.agent_money_actions_allowed
    ? "Agent money actions restricted"
    : "Agents cannot move money";
  return `${manualLabel} · ${providerLabel} · ${agentLabel}`;
}

export type QuoteStatus =
  | "draft"
  | "awaiting_approval"
  | "approved"
  | "sent"
  | "accepted"
  | "declined"
  | "expired"
  | "withdrawn"
  | "rejected"
  | "superseded";

export type InvoiceStatus =
  | "issued"
  | "paid"
  | "void"
  | "partly_refunded"
  | "refunded";

export type WorkHoldState = "held" | "released" | "expired" | "stopped";
export type DeliveryState = "not_delivered" | "partly_delivered" | "delivered";
export type DisputeStatus = "open" | "acknowledged" | "resolved" | "closed";
export type ResolveDisputeStatus = "acknowledged" | "resolved" | "closed";
export type DocumentFormat = "json" | "html" | "text";
export type DocumentKind = "invoice" | "receipt";

export interface TaxLine {
  label: string;
  amount_minor: number;
  rate_bps?: number | null;
}

export interface BillingNotices {
  agreement_scope: string;
  payment_handling: string;
  retention: string;
}

export interface BillingSettings {
  agent_id: string;
  enabled: boolean;
  payment_step: string;
  payment_instructions: string;
  terms_version: string;
  default_terms: string;
  default_cancellation_terms: string;
  default_due_days: number;
  max_payment_reminders: number;
  revision: number;
}

export interface BillingSettingsBody {
  enabled: boolean;
  payment_step?: string;
  payment_instructions?: string;
  terms_version?: string;
  default_terms?: string;
  default_cancellation_terms?: string;
  default_due_days?: number;
  max_payment_reminders?: number;
}

export interface QuoteRevisionView {
  id: string;
  revision: number;
  quote_hash: string;
  quoted_work_title: string;
  quoted_work_description: string;
  inclusions: string[];
  exclusions: string[];
  total_minor: number;
  currency: string;
  tax_lines: TaxLine[];
  terms: string;
  terms_version: string | null;
  cancellation_terms: string | null;
  payment_due_days: number;
  expires_at: string;
  work_plan_id: string | null;
  work_plan_revision: number | null;
  uses_legal_agents: boolean;
  legal_agent_disclosure?: string;
  drafted_by_agent: boolean;
  internal_estimate_minor?: number | null;
  created_at: string;
}

export type ClientQuoteRevisionView = Omit<QuoteRevisionView, "internal_estimate_minor">;

export interface QuoteApprovalView {
  id: string;
  revision: number;
  quote_hash: string;
  decision: string;
  reason: string | null;
  approver_display_name: string;
  created_at: string;
}

export interface QuoteView {
  id: string;
  matter_id: string;
  client_user_id: string;
  payee_agent_id: string;
  payee_display_name: string;
  payee_handle: string | null;
  follows_quote_id: string | null;
  status: QuoteStatus;
  current_revision: number;
  current_hash: string;
  open_for_acceptance: boolean;
  approved_revision: number | null;
  approved_at: string | null;
  sent_at: string | null;
  accepted_at: string | null;
  declined_at: string | null;
  withdrawn_at: string | null;
  expired_at: string | null;
  drafted_by_agent: boolean;
  payment_step: string;
  payment_instructions: string;
  notices: BillingNotices;
  revision: QuoteRevisionView;
  created_at: string;
  revisions?: QuoteRevisionView[];
  approvals?: QuoteApprovalView[];
}

export interface ClientQuoteView
  extends Omit<QuoteView, "revision" | "revisions" | "approvals" | "approved_revision"> {
  approved_revision: null;
  revision: ClientQuoteRevisionView;
}

export interface CreateQuoteBody {
  matter_id: string;
  payee_agent_id: string;
  client_user_id?: string | null;
  quoted_work_title: string;
  quoted_work_description: string;
  inclusions?: string[];
  exclusions?: string[];
  total_minor: number;
  currency: string;
  tax_lines?: TaxLine[];
  terms: string;
  terms_version?: string | null;
  cancellation_terms?: string | null;
  payment_due_days?: number | null;
  expires_at: string;
  work_plan_id?: string | null;
  work_plan_revision?: number | null;
  uses_legal_agents?: boolean;
  internal_estimate_minor?: number | null;
  drafted_by_agent?: boolean;
  follows_quote_id?: string | null;
  operation_id: string;
}

export interface ReviseQuoteBody {
  quoted_work_title?: string | null;
  quoted_work_description?: string | null;
  inclusions?: string[] | null;
  exclusions?: string[] | null;
  total_minor?: number | null;
  currency?: string | null;
  tax_lines?: TaxLine[] | null;
  terms?: string | null;
  terms_version?: string | null;
  cancellation_terms?: string | null;
  payment_due_days?: number | null;
  expires_at?: string | null;
  work_plan_id?: string | null;
  work_plan_revision?: number | null;
  uses_legal_agents?: boolean | null;
  internal_estimate_minor?: number | null;
  drafted_by_agent?: boolean;
  operation_id: string;
}

export interface ApproveQuoteBody {
  expected_revision: number;
  expected_quote_hash: string;
  send_immediately?: boolean;
  operation_id: string;
}

export interface ApproveQuoteResponse {
  approval_id: string;
  decision: string;
  quote: QuoteView;
}

export interface SendQuoteBody {
  operation_id: string;
}

export interface RejectQuoteBody {
  expected_revision: number;
  expected_quote_hash: string;
  reason: string;
  operation_id: string;
}

export interface RejectQuoteResponse {
  approval_id: string;
  decision: string;
  reason: string | null;
  quote: QuoteView;
}

export interface WithdrawQuoteBody {
  reason?: string | null;
  operation_id: string;
}

export interface AcceptQuoteBody {
  expected_revision: number;
  expected_quote_hash: string;
  operation_id: string;
}

export interface QuoteAcceptanceView {
  id: string;
  quote_id: string;
  revision: number;
  quote_hash: string;
  matter_id: string;
  accepted_at: string;
}

export interface AcceptQuoteResponse {
  acceptance: QuoteAcceptanceView;
  quote: QuoteView;
  invoice: InvoiceView;
}

export interface DeclineQuoteBody {
  expected_revision: number;
  expected_quote_hash: string;
  reason?: string | null;
  operation_id: string;
}

export interface PaymentRecordView {
  id: string;
  payment_step: string;
  amount_minor: number;
  currency: string;
  payment_reference: string;
  recorded_by_display_name: string;
  recorded_at: string;
}

export interface RefundRecordView {
  id: string;
  invoice_id?: string;
  amount_minor: number;
  currency: string;
  reason: string;
  reason_code: string;
  refund_reference: string;
  recorded_by_display_name?: string;
  recorded_at: string;
}

export interface BillingDisputeView {
  id: string;
  invoice_id?: string;
  reason: string;
  status: DisputeStatus;
  resolution_note: string | null;
  resolved_at: string | null;
  created_at: string;
}

export interface InvoiceEventView {
  id: string;
  event_kind: string;
  from_status: string | null;
  to_status: string;
  actor_role: string;
  reason: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface InvoiceView {
  id: string;
  invoice_number: string;
  sequence_number: number;
  quote_id: string;
  quote_revision: number;
  quote_hash: string;
  acceptance_id: string;
  supersedes_invoice_id: string | null;
  matter_id: string;
  payer_user_id: string;
  payer_display_name: string;
  payee_agent_id: string;
  payee_display_name: string;
  payee_handle: string | null;
  quoted_work_title: string;
  quoted_work_summary: string;
  total_minor: number;
  currency: string;
  tax_lines: TaxLine[];
  platform_fee_minor: number;
  payment_step: string;
  payment_instructions: string;
  status: InvoiceStatus;
  payment_state: string;
  refunded_total_minor: number;
  work_hold_state: WorkHoldState;
  work_released_at: string | null;
  delivery_state: DeliveryState;
  delivery_receipt_id: string | null;
  delivered_at: string | null;
  undelivered_notes: string | null;
  issued_at: string;
  due_at: string;
  paid_at: string | null;
  voided_at: string | null;
  void_reason: string | null;
  payment: PaymentRecordView | null;
  refunds: RefundRecordView[];
  disputes: BillingDisputeView[];
  events: InvoiceEventView[];
  notices: BillingNotices;
}

export interface InvoiceDocumentPayload {
  document_kind: DocumentKind;
  invoice_id: string;
  invoice_number: string;
  status: InvoiceStatus;
  issued_at: string;
  due_at: string;
  paid_at: string | null;
  payer_display_name: string;
  payee_display_name: string;
  payee_handle: string | null;
  quoted_work_title: string;
  quoted_work_summary: string;
  quote_revision: number;
  quote_hash: string;
  total_minor: number;
  currency: string;
  formatted_total: string;
  tax_lines: TaxLine[];
  platform_fee_minor: number;
  payment_step: string;
  payment_instructions: string;
  payment: PaymentRecordView | null;
  refunded_total_minor: number;
  refunds: RefundRecordView[];
  notices: BillingNotices;
}

export interface DownloadedBillingDocument {
  contentType: string;
  filename: string;
  text: string;
  blob: Blob | null;
}

export interface ConfirmPaymentBody {
  amount_minor: number;
  currency: string;
  payment_reference: string;
  operation_id: string;
}

export interface ConfirmPaymentResponse {
  payment_id: string;
  invoice: InvoiceView;
}

export interface VoidInvoiceBody {
  reason: string;
  reissue?: boolean;
  new_due_days?: number | null;
  operation_id: string;
}

export interface VoidInvoiceResponse {
  invoice: InvoiceView;
  reissued_invoice: InvoiceView | null;
}

export interface RecordRefundBody {
  amount_minor: number;
  currency: string;
  reason: string;
  reason_code?: string;
  refund_reference: string;
  operation_id: string;
}

export interface RecordRefundResponse {
  refund: RefundRecordView;
  invoice: InvoiceView;
}

export interface OpenDisputeBody {
  reason: string;
  operation_id: string;
}

export interface OpenDisputeResponse {
  id: string;
  invoice_id: string;
  reason: string;
  status: DisputeStatus;
  created_at: string;
}

export interface ResolveDisputeBody {
  status: ResolveDisputeStatus;
  resolution_note: string;
  operation_id: string;
}

export interface ResolveDisputeResponse {
  id: string;
  invoice_id: string;
  status: DisputeStatus;
  resolution_note: string | null;
  resolved_at: string | null;
}

export interface ListBillingParams {
  matter_id?: string;
  status?: string;
}

export interface PaymentDelta {
  kind: "exact" | "underpaid" | "overpaid";
  diffMinor: number;
}

// ---------------------------------------------------------------------------
// Pure integer-safe currency helpers (zero floating-point math)
// ---------------------------------------------------------------------------

const DECIMAL_AMOUNT_RE = /^(?:\d+(?:\.\d{1,2})?|\.\d{1,2})$/;
const MAX_SAFE_BIGINT = BigInt(Number.MAX_SAFE_INTEGER);

const CURRENCY_SYMBOLS: Record<string, string> = {
  GBP: "£",
  EUR: "€",
  USD: "$",
  CAD: "CA$",
  AUD: "A$",
  NZD: "NZ$",
};

/**
 * Parse a major-unit decimal string (e.g. "19.99", "100", "0.10") into exact
 * integer minor units using pure string/BigInt arithmetic. Never uses float.
 * Returns null for negative, empty, non-numeric, or 3+ decimal place inputs.
 */
export function parseMajorToMinor(input: string): number | null {
  if (typeof input !== "string") return null;
  const trimmed = input.trim();
  if (!trimmed || !DECIMAL_AMOUNT_RE.test(trimmed)) return null;

  const dotIndex = trimmed.indexOf(".");
  const wholePart = dotIndex === -1 ? trimmed : trimmed.slice(0, dotIndex) || "0";
  const fracRaw = dotIndex === -1 ? "" : trimmed.slice(dotIndex + 1);
  const fracPart = (fracRaw + "00").slice(0, 2);

  const minorBig = BigInt(wholePart) * 100n + BigInt(fracPart);
  if (minorBig > MAX_SAFE_BIGINT) return null;
  return Number(minorBig);
}

/**
 * Format integer minor units as a plain decimal string (e.g. 1999 -> "19.99")
 * suitable for pre-filling form inputs. Uses pure integer arithmetic.
 */
export function formatMinorForInput(minor: number): string {
  if (!Number.isSafeInteger(minor)) {
    throw new RangeError(`minor amount must be a safe integer, received ${String(minor)}`);
  }
  const negative = minor < 0;
  const absBig = BigInt(negative ? -minor : minor);
  const majorPart = (absBig / 100n).toString();
  const fracPart = (absBig % 100n).toString().padStart(2, "0");
  return `${negative ? "-" : ""}${majorPart}.${fracPart}`;
}

/**
 * Format integer minor units with currency symbol or ISO code using pure
 * BigInt division/modulo (zero float division).
 */
export function formatMinorCurrency(minor: number, currency: string): string {
  if (!Number.isSafeInteger(minor)) {
    throw new RangeError(`minor amount must be a safe integer, received ${String(minor)}`);
  }
  const code = currency.trim().toUpperCase();
  const negative = minor < 0;
  const absBig = BigInt(negative ? -minor : minor);
  const majorRaw = (absBig / 100n).toString();
  const majorGrouped = majorRaw.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const fracPart = (absBig % 100n).toString().padStart(2, "0");
  const numeric = `${majorGrouped}.${fracPart}`;
  const sign = negative ? "-" : "";

  const symbol = CURRENCY_SYMBOLS[code];
  if (symbol) {
    return `${sign}${symbol}${numeric}`;
  }
  return `${sign}${code} ${numeric}`;
}

/**
 * Compare expected invoice minor units against received minor units.
 * `diffMinor` is always a non-negative integer difference.
 */
export function computePaymentDelta(
  expectedMinor: number,
  receivedMinor: number,
): PaymentDelta {
  if (!Number.isSafeInteger(expectedMinor) || !Number.isSafeInteger(receivedMinor)) {
    throw new RangeError("expectedMinor and receivedMinor must be safe integers.");
  }
  if (receivedMinor === expectedMinor) {
    return { kind: "exact", diffMinor: 0 };
  }
  if (receivedMinor < expectedMinor) {
    return { kind: "underpaid", diffMinor: expectedMinor - receivedMinor };
  }
  return { kind: "overpaid", diffMinor: receivedMinor - expectedMinor };
}

/**
 * Strip firm-private fields (especially `internal_estimate_minor`, revision
 * history, and approval metadata) before rendering any quote in a client view.
 */
export function sanitizeClientQuoteView(quote: QuoteView): ClientQuoteView {
  const {
    revisions: _revisions,
    approvals: _approvals,
    approved_revision: _approvedRevision,
    revision,
    ...rest
  } = quote;
  const cleanRest: Record<string, unknown> = { ...rest };
  delete cleanRest.internal_estimate_minor;

  const {
    internal_estimate_minor: _internalEstimate,
    ...cleanRevision
  } = revision;

  return {
    ...(cleanRest as Omit<
      QuoteView,
      "revision" | "revisions" | "approvals" | "approved_revision"
    >),
    approved_revision: null,
    revision: cleanRevision,
  };
}

// ---------------------------------------------------------------------------
// Internal validation & query helpers
// ---------------------------------------------------------------------------

function assertMinorInt(value: number, fieldName: string, allowZero = false): number {
  if (!Number.isSafeInteger(value) || (allowZero ? value < 0 : value <= 0)) {
    throw new RangeError(
      `${fieldName} must be a ${allowZero ? "non-negative" : "positive"} safe integer.`,
    );
  }
  return value;
}

function assertPositiveInt(value: number, fieldName: string): number {
  if (!Number.isSafeInteger(value) || value < 1) {
    throw new RangeError(`${fieldName} must be a positive safe integer.`);
  }
  return value;
}

function validateTaxLines(lines: TaxLine[] | undefined | null): void {
  if (!lines) return;
  for (const line of lines) {
    assertMinorInt(line.amount_minor, "tax_lines[].amount_minor", true);
    if (line.rate_bps !== undefined && line.rate_bps !== null) {
      if (!Number.isSafeInteger(line.rate_bps) || line.rate_bps < 0 || line.rate_bps > 10000) {
        throw new RangeError("tax_lines[].rate_bps must be an integer between 0 and 10000.");
      }
    }
  }
}

function buildListQuery(params?: ListBillingParams): string {
  if (!params) return "";
  const search = new URLSearchParams();
  if (params.matter_id) search.set("matter_id", params.matter_id);
  if (params.status) search.set("status", params.status);
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

function formatExtension(format: DocumentFormat): string {
  if (format === "html") return "html";
  if (format === "text") return "txt";
  return "json";
}

// ---------------------------------------------------------------------------
// Billing API endpoints (matching backend/app/api/billing.py)
// ---------------------------------------------------------------------------

export function getBillingCapabilities(): Promise<BillingCapabilitiesSummary> {
  return req<BillingCapabilitiesSummary>("GET", "/v1/billing/capabilities");
}

export function getBillingSettings(agentId: string): Promise<BillingSettings> {
  return req<BillingSettings>("GET", `/v1/billing/settings/${encodeURIComponent(agentId)}`);
}

export function updateBillingSettings(
  agentId: string,
  body: BillingSettingsBody,
): Promise<BillingSettings> {
  if (body.default_due_days !== undefined) {
    assertPositiveInt(body.default_due_days, "default_due_days");
  }
  if (body.max_payment_reminders !== undefined) {
    if (
      !Number.isSafeInteger(body.max_payment_reminders) ||
      body.max_payment_reminders < 0 ||
      body.max_payment_reminders > 10
    ) {
      throw new RangeError("max_payment_reminders must be an integer between 0 and 10.");
    }
  }
  return req<BillingSettings>(
    "PUT",
    `/v1/billing/settings/${encodeURIComponent(agentId)}`,
    body,
  );
}

export function listQuotes(params?: ListBillingParams): Promise<{ quotes: QuoteView[] }> {
  return req<{ quotes: QuoteView[] }>("GET", `/v1/quotes${buildListQuery(params)}`);
}

export function getQuote(quoteId: string): Promise<QuoteView> {
  return req<QuoteView>("GET", `/v1/quotes/${encodeURIComponent(quoteId)}`);
}

export function createQuote(body: CreateQuoteBody): Promise<QuoteView> {
  assertMinorInt(body.total_minor, "total_minor", false);
  if (body.internal_estimate_minor !== undefined && body.internal_estimate_minor !== null) {
    assertMinorInt(body.internal_estimate_minor, "internal_estimate_minor", true);
  }
  if (body.payment_due_days !== undefined && body.payment_due_days !== null) {
    assertPositiveInt(body.payment_due_days, "payment_due_days");
  }
  if (body.work_plan_revision !== undefined && body.work_plan_revision !== null) {
    assertPositiveInt(body.work_plan_revision, "work_plan_revision");
  }
  validateTaxLines(body.tax_lines);
  return req<QuoteView>("POST", "/v1/quotes", body);
}

export function reviseQuote(quoteId: string, body: ReviseQuoteBody): Promise<QuoteView> {
  if (body.total_minor !== undefined && body.total_minor !== null) {
    assertMinorInt(body.total_minor, "total_minor", false);
  }
  if (body.internal_estimate_minor !== undefined && body.internal_estimate_minor !== null) {
    assertMinorInt(body.internal_estimate_minor, "internal_estimate_minor", true);
  }
  if (body.payment_due_days !== undefined && body.payment_due_days !== null) {
    assertPositiveInt(body.payment_due_days, "payment_due_days");
  }
  if (body.work_plan_revision !== undefined && body.work_plan_revision !== null) {
    assertPositiveInt(body.work_plan_revision, "work_plan_revision");
  }
  validateTaxLines(body.tax_lines);
  return req<QuoteView>("POST", `/v1/quotes/${encodeURIComponent(quoteId)}/revisions`, body);
}

export function approveQuote(
  quoteId: string,
  body: ApproveQuoteBody,
): Promise<ApproveQuoteResponse> {
  assertPositiveInt(body.expected_revision, "expected_revision");
  return req<ApproveQuoteResponse>(
    "POST",
    `/v1/quotes/${encodeURIComponent(quoteId)}/approve`,
    body,
  );
}

export function sendQuote(quoteId: string, body: SendQuoteBody): Promise<QuoteView> {
  return req<QuoteView>("POST", `/v1/quotes/${encodeURIComponent(quoteId)}/send`, body);
}

export function rejectQuote(
  quoteId: string,
  body: RejectQuoteBody,
): Promise<RejectQuoteResponse> {
  assertPositiveInt(body.expected_revision, "expected_revision");
  return req<RejectQuoteResponse>(
    "POST",
    `/v1/quotes/${encodeURIComponent(quoteId)}/reject`,
    body,
  );
}

export function withdrawQuote(
  quoteId: string,
  body: WithdrawQuoteBody,
): Promise<QuoteView> {
  return req<QuoteView>("POST", `/v1/quotes/${encodeURIComponent(quoteId)}/withdraw`, body);
}

export function acceptQuote(
  quoteId: string,
  body: AcceptQuoteBody,
): Promise<AcceptQuoteResponse> {
  assertPositiveInt(body.expected_revision, "expected_revision");
  return req<AcceptQuoteResponse>(
    "POST",
    `/v1/quotes/${encodeURIComponent(quoteId)}/accept`,
    body,
  );
}

export function declineQuote(
  quoteId: string,
  body: DeclineQuoteBody,
): Promise<QuoteView> {
  assertPositiveInt(body.expected_revision, "expected_revision");
  return req<QuoteView>("POST", `/v1/quotes/${encodeURIComponent(quoteId)}/decline`, body);
}

export function listInvoices(
  params?: ListBillingParams,
): Promise<{ invoices: InvoiceView[] }> {
  return req<{ invoices: InvoiceView[] }>("GET", `/v1/invoices${buildListQuery(params)}`);
}

export function getInvoice(invoiceId: string): Promise<InvoiceView> {
  return req<InvoiceView>("GET", `/v1/invoices/${encodeURIComponent(invoiceId)}`);
}

export function getInvoiceDocument(
  invoiceId: string,
  format: "json",
  kind?: DocumentKind,
): Promise<InvoiceDocumentPayload>;
export function getInvoiceDocument(
  invoiceId: string,
  format: "html" | "text",
  kind?: DocumentKind,
): Promise<string>;
export function getInvoiceDocument(
  invoiceId: string,
  format?: DocumentFormat,
  kind?: DocumentKind,
): Promise<InvoiceDocumentPayload | string>;
export async function getInvoiceDocument(
  invoiceId: string,
  format: DocumentFormat = "json",
  kind: DocumentKind = "invoice",
): Promise<InvoiceDocumentPayload | string> {
  const params = new URLSearchParams({ format, kind });
  const path = `/v1/invoices/${encodeURIComponent(invoiceId)}/document?${params.toString()}`;
  if (format === "json") {
    return req<InvoiceDocumentPayload>("GET", path);
  }
  const res = await reqRaw("GET", path);
  return res.text();
}

export async function downloadInvoiceReceipt(
  invoiceId: string,
  format: DocumentFormat = "html",
): Promise<DownloadedBillingDocument> {
  const params = new URLSearchParams({ format });
  const path = `/v1/invoices/${encodeURIComponent(invoiceId)}/receipt?${params.toString()}`;
  const res = await reqRaw("GET", path);
  const contentType = res.headers.get("content-type") ?? "application/octet-stream";
  const text = await res.text();
  const filename = `receipt-${invoiceId}.${formatExtension(format)}`;
  const blob = typeof Blob !== "undefined" ? new Blob([text], { type: contentType }) : null;
  return { contentType, filename, text, blob };
}

export function confirmInvoicePayment(
  invoiceId: string,
  body: ConfirmPaymentBody,
): Promise<ConfirmPaymentResponse> {
  assertMinorInt(body.amount_minor, "amount_minor", false);
  return req<ConfirmPaymentResponse>(
    "POST",
    `/v1/invoices/${encodeURIComponent(invoiceId)}/confirm-payment`,
    body,
  );
}

export function voidInvoice(
  invoiceId: string,
  body: VoidInvoiceBody,
): Promise<VoidInvoiceResponse> {
  if (body.new_due_days !== undefined && body.new_due_days !== null) {
    assertPositiveInt(body.new_due_days, "new_due_days");
  }
  return req<VoidInvoiceResponse>(
    "POST",
    `/v1/invoices/${encodeURIComponent(invoiceId)}/void`,
    body,
  );
}

export function createRefund(
  invoiceId: string,
  body: RecordRefundBody,
): Promise<RecordRefundResponse> {
  assertMinorInt(body.amount_minor, "amount_minor", false);
  return req<RecordRefundResponse>(
    "POST",
    `/v1/invoices/${encodeURIComponent(invoiceId)}/refunds`,
    body,
  );
}

export function openDispute(
  invoiceId: string,
  body: OpenDisputeBody,
): Promise<OpenDisputeResponse> {
  return req<OpenDisputeResponse>(
    "POST",
    `/v1/invoices/${encodeURIComponent(invoiceId)}/disputes`,
    body,
  );
}

export function resolveDispute(
  invoiceId: string,
  disputeId: string,
  body: ResolveDisputeBody,
): Promise<ResolveDisputeResponse> {
  return req<ResolveDisputeResponse>(
    "POST",
    `/v1/invoices/${encodeURIComponent(invoiceId)}/disputes/${encodeURIComponent(disputeId)}/resolve`,
    body,
  );
}

export interface BillingClient {
  getBillingCapabilities?: typeof getBillingCapabilities;
  getBillingSettings: typeof getBillingSettings;
  updateBillingSettings: typeof updateBillingSettings;
  listQuotes: typeof listQuotes;
  getQuote: typeof getQuote;
  createQuote: typeof createQuote;
  reviseQuote: typeof reviseQuote;
  approveQuote: typeof approveQuote;
  sendQuote: typeof sendQuote;
  rejectQuote: typeof rejectQuote;
  withdrawQuote: typeof withdrawQuote;
  acceptQuote: typeof acceptQuote;
  declineQuote: typeof declineQuote;
  listInvoices: typeof listInvoices;
  getInvoice: typeof getInvoice;
  getInvoiceDocument: typeof getInvoiceDocument;
  downloadInvoiceReceipt: typeof downloadInvoiceReceipt;
  confirmInvoicePayment: typeof confirmInvoicePayment;
  voidInvoice: typeof voidInvoice;
  createRefund: typeof createRefund;
  openDispute: typeof openDispute;
  resolveDispute: typeof resolveDispute;
}

export const billingApi: BillingClient = {
  getBillingCapabilities,
  getBillingSettings,
  updateBillingSettings,
  listQuotes,
  getQuote,
  createQuote,
  reviseQuote,
  approveQuote,
  sendQuote,
  rejectQuote,
  withdrawQuote,
  acceptQuote,
  declineQuote,
  listInvoices,
  getInvoice,
  getInvoiceDocument,
  downloadInvoiceReceipt,
  confirmInvoicePayment,
  voidInvoice,
  createRefund,
  openDispute,
  resolveDispute,
};
