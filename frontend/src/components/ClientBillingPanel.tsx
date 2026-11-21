import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileText,
  Lock,
  Receipt,
  RefreshCw,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
import {
  ApiError,
  billingApi,
  formatBillingCapabilitiesBanner,
  formatMinorCurrency,
  sanitizeClientQuoteView,
  type BillingCapabilitiesSummary,
  type BillingClient,
  type ClientQuoteView,
  type DisputeStatus,
  type DownloadedBillingDocument,
  type InvoiceDocumentPayload,
  type InvoiceStatus,
  type InvoiceView,
  type QuoteStatus,
  type WorkHoldState,
} from "../lib/billingApi";
import "../styles/ux-billing.css";

export const QUOTE_ACCEPTANCE_SCOPE_BANNER =
  "Accepting a quote agrees to the stated price and scope only. It does not grant disclosure consent or substitute for engagement terms.";

export interface ClientBillingPanelProps {
  matterId: string;
  client?: BillingClient;
  onChanged?: () => void;
}

function makeOperationId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `op-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatRateBps(bps: number): string {
  if (!Number.isSafeInteger(bps) || bps < 0) return "";
  const whole = Math.trunc(bps / 100);
  const rem = bps % 100;
  if (rem === 0) return `${whole}%`;
  const frac = String(rem).padStart(2, "0").replace(/0+$/, "");
  return `${whole}.${frac}%`;
}

function quoteStatusLabel(status: QuoteStatus): string {
  switch (status) {
    case "awaiting_approval":
      return "Awaiting approval";
    case "draft":
      return "Draft";
    case "approved":
      return "Approved";
    case "sent":
      return "Sent";
    case "accepted":
      return "Accepted";
    case "declined":
      return "Declined";
    case "rejected":
      return "Rejected";
    case "withdrawn":
      return "Withdrawn";
    case "expired":
      return "Expired";
    case "superseded":
      return "Superseded";
  }
}

// Status pills: the tone carries meaning (docs/design-system.md, "Status pill").
type PillTone = "success" | "warning" | "danger" | "info" | "neutral";

function pillClass(tone: PillTone): string {
  return tone === "neutral" ? "pill" : `pill pill--${tone}`;
}

function quoteStatusTone(status: QuoteStatus): PillTone {
  switch (status) {
    case "accepted":
    case "approved":
      return "success";
    case "draft":
    case "awaiting_approval":
      return "warning";
    case "sent":
      return "info";
    case "declined":
    case "rejected":
      return "danger";
    default:
      return "neutral";
  }
}

// Clients read "sent" as "waiting for you", so the label says so.
function clientQuoteLabel(quote: ClientQuoteView): { label: string; tone: PillTone } {
  if (quote.status === "sent" && quote.open_for_acceptance) {
    return { label: "Awaiting your answer", tone: "warning" };
  }
  return { label: quoteStatusLabel(quote.status), tone: quoteStatusTone(quote.status) };
}

function invoiceStatusMeta(invoice: InvoiceView): { label: string; tone: PillTone } {
  const status: InvoiceStatus = invoice.status;
  switch (status) {
    case "issued": {
      const due = new Date(invoice.due_at).getTime();
      return Number.isFinite(due) && due < Date.now()
        ? { label: "Overdue", tone: "danger" }
        : { label: "Awaiting payment", tone: "warning" };
    }
    case "paid":
      return { label: "Paid", tone: "success" };
    case "void":
      return { label: "Voided", tone: "danger" };
    case "partly_refunded":
      return { label: "Partly refunded", tone: "info" };
    case "refunded":
      return { label: "Refunded", tone: "neutral" };
    default:
      return { label: String(status), tone: "neutral" };
  }
}

function invoiceStatusLabel(status: InvoiceStatus): string {
  switch (status) {
    case "issued":
      return "Awaiting payment";
    case "paid":
      return "Paid";
    case "void":
      return "Voided";
    case "partly_refunded":
      return "Partly refunded";
    case "refunded":
      return "Refunded";
    default:
      return String(status);
  }
}

function workHoldMeta(state: WorkHoldState): { label: string; tone: PillTone } | null {
  switch (state) {
    case "stopped":
      return { label: "Work stopped", tone: "danger" };
    case "expired":
      return { label: "Hold expired", tone: "neutral" };
    default:
      return null;
  }
}

function disputeMeta(status: DisputeStatus): { label: string; tone: PillTone } {
  switch (status) {
    case "open":
      return { label: "Open", tone: "danger" };
    case "acknowledged":
      return { label: "Acknowledged", tone: "warning" };
    case "resolved":
      return { label: "Resolved", tone: "success" };
    default:
      return { label: "Closed", tone: "neutral" };
  }
}

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

function hasOpenDispute(invoice: InvoiceView): boolean {
  return invoice.disputes.some((d) => d.status === "open" || d.status === "acknowledged");
}

function canDownloadReceipt(invoice: InvoiceView): boolean {
  return (
    invoice.payment !== null &&
    (invoice.status === "paid" ||
      invoice.status === "partly_refunded" ||
      invoice.status === "refunded")
  );
}

function triggerDownload(doc: DownloadedBillingDocument): void {
  if (
    typeof document === "undefined" ||
    typeof URL === "undefined" ||
    typeof URL.createObjectURL !== "function" ||
    !doc.blob
  ) {
    return;
  }
  const url = URL.createObjectURL(doc.blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = doc.filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function billingErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    if (error.status === 409) {
      return `Could not complete action: ${error.message}`;
    }
    return error.message;
  }
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

export function ClientBillingPanel({
  matterId,
  client = billingApi,
  onChanged,
}: ClientBillingPanelProps) {
  const [quotes, setQuotes] = useState<ClientQuoteView[]>([]);
  const [invoices, setInvoices] = useState<InvoiceView[]>([]);
  const [capabilities, setCapabilities] = useState<BillingCapabilitiesSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  // Per-quote decline UI state
  const [decliningQuoteId, setDecliningQuoteId] = useState<string | null>(null);
  const [declineReason, setDeclineReason] = useState("");

  // Per-invoice dispute form state
  const [disputingInvoiceId, setDisputingInvoiceId] = useState<string | null>(null);
  const [disputeReason, setDisputeReason] = useState("");

  // Invoice document preview state
  const [docPreview, setDocPreview] = useState<InvoiceDocumentPayload | null>(null);

  const loadBilling = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [quoteRes, invoiceRes] = await Promise.all([
        client.listQuotes({ matter_id: matterId }),
        client.listInvoices({ matter_id: matterId }),
      ]);
      // Strip firm-private fields defensively before storing in client state.
      setQuotes(quoteRes.quotes.map(sanitizeClientQuoteView));
      setInvoices(invoiceRes.invoices);
    } catch (err) {
      setError(billingErrorMessage(err, "Failed to load billing information."));
    } finally {
      setLoading(false);
    }
  }, [client, matterId]);

  useEffect(() => {
    void loadBilling();
  }, [loadBilling]);

  useEffect(() => {
    if (!client.getBillingCapabilities) return;
    let active = true;
    void client
      .getBillingCapabilities()
      .then((res) => {
        if (active) setCapabilities(res);
      })
      .catch(() => {
        // Keep conservative default capability banner if endpoint is unavailable.
      });
    return () => {
      active = false;
    };
  }, [client]);

  async function handleAcceptQuote(quote: ClientQuoteView) {
    setBusyId(`accept:${quote.id}`);
    setError(null);
    setNotice(null);
    try {
      const res = await client.acceptQuote(quote.id, {
        expected_revision: quote.revision.revision,
        expected_quote_hash: quote.revision.quote_hash,
        operation_id: makeOperationId(),
      });
      const cleanQuote = sanitizeClientQuoteView(res.quote);
      setQuotes((prev) => prev.map((q) => (q.id === cleanQuote.id ? cleanQuote : q)));
      setInvoices((prev) => {
        const exists = prev.some((inv) => inv.id === res.invoice.id);
        return exists
          ? prev.map((inv) => (inv.id === res.invoice.id ? res.invoice : inv))
          : [res.invoice, ...prev];
      });
      setNotice(
        `Quote accepted (revision ${res.acceptance.revision}). Invoice ${res.invoice.invoice_number} has been issued.`,
      );
      onChanged?.();
    } catch (err) {
      setError(billingErrorMessage(err, "Could not accept quote."));
    } finally {
      setBusyId(null);
    }
  }

  async function handleDeclineQuote(event: FormEvent, quote: ClientQuoteView) {
    event.preventDefault();
    setBusyId(`decline:${quote.id}`);
    setError(null);
    setNotice(null);
    try {
      const updated = await client.declineQuote(quote.id, {
        expected_revision: quote.revision.revision,
        expected_quote_hash: quote.revision.quote_hash,
        reason: declineReason.trim() || null,
        operation_id: makeOperationId(),
      });
      const cleanQuote = sanitizeClientQuoteView(updated);
      setQuotes((prev) => prev.map((q) => (q.id === cleanQuote.id ? cleanQuote : q)));
      setDecliningQuoteId(null);
      setDeclineReason("");
      setNotice("Quote declined at no cost.");
      onChanged?.();
    } catch (err) {
      setError(billingErrorMessage(err, "Could not decline quote."));
    } finally {
      setBusyId(null);
    }
  }

  async function handleDownloadReceipt(invoice: InvoiceView) {
    setBusyId(`receipt:${invoice.id}`);
    setError(null);
    setNotice(null);
    try {
      const doc = await client.downloadInvoiceReceipt(invoice.id, "html");
      triggerDownload(doc);
      setNotice(`Receipt ready for invoice ${invoice.invoice_number}.`);
    } catch (err) {
      setError(billingErrorMessage(err, "Could not download receipt."));
    } finally {
      setBusyId(null);
    }
  }

  async function handleViewInvoiceDocument(invoice: InvoiceView) {
    setBusyId(`doc:${invoice.id}`);
    setError(null);
    try {
      const doc = await client.getInvoiceDocument(invoice.id, "json", "invoice");
      setDocPreview(doc);
    } catch (err) {
      setError(billingErrorMessage(err, "Could not load invoice document."));
    } finally {
      setBusyId(null);
    }
  }

  async function handleOpenDispute(event: FormEvent, invoice: InvoiceView) {
    event.preventDefault();
    const trimmed = disputeReason.trim();
    if (!trimmed) {
      setError("Please describe the reason for the billing dispute.");
      return;
    }
    setBusyId(`dispute:${invoice.id}`);
    setError(null);
    setNotice(null);
    try {
      const created = await client.openDispute(invoice.id, {
        reason: trimmed,
        operation_id: makeOperationId(),
      });
      setInvoices((prev) =>
        prev.map((inv) =>
          inv.id === invoice.id
            ? {
                ...inv,
                disputes: [
                  ...inv.disputes,
                  {
                    id: created.id,
                    invoice_id: created.invoice_id,
                    reason: created.reason,
                    status: created.status,
                    resolution_note: null,
                    resolved_at: null,
                    created_at: created.created_at,
                  },
                ],
              }
            : inv,
        ),
      );
      setDisputingInvoiceId(null);
      setDisputeReason("");
      setNotice(`Dispute recorded on invoice ${invoice.invoice_number} and sent to the payee.`);
      onChanged?.();
    } catch (err) {
      setError(billingErrorMessage(err, "Could not open dispute."));
    } finally {
      setBusyId(null);
    }
  }


  const busy = busyId !== null;

  return (
    <section className="bill-client" aria-label="Matter billing">
      <div className="bill-client-head">
        <h3>Quotes and invoices</h3>
        <button
          type="button"
          className="icon-btn"
          aria-label="Refresh quotes and invoices"
          title="Refresh quotes and invoices"
          onClick={() => void loadBilling()}
          disabled={loading}
        >
          <RefreshCw size={16} aria-hidden="true" />
        </button>
      </div>

      <div className="bill-note bill-note--info bill-note--stack" role="note">
        <span className="bill-note-title">
          <ShieldAlert size={14} aria-hidden="true" />
          Price and scope only
        </span>
        <p>{QUOTE_ACCEPTANCE_SCOPE_BANNER}</p>
        <p className="bill-note-meta" data-testid="billing-capabilities-banner">
          <Lock size={12} aria-hidden="true" />
          <span>{formatBillingCapabilitiesBanner(capabilities)}</span>
        </p>
      </div>

      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="bill-note bill-note--success" role="status">
          <CheckCircle2 size={16} aria-hidden="true" />
          <span>{notice}</span>
        </div>
      )}

      {loading ? (
        <Skeleton label="Loading quotes and invoices" variant="cards" count={2} />
      ) : quotes.length === 0 && invoices.length === 0 ? (
        <EmptyState icon={<Receipt size={22} />} title="No quotes or invoices yet">
          When a lawyer sends you a fixed-price quote for this matter, it appears here for you to
          accept or decline.
        </EmptyState>
      ) : (
        <>
          {quotes.length > 0 && (
            <div className="bill-client-section">
              <h4 className="bill-client-section-title">
                Quotes <span className="bill-count num">{quotes.length}</span>
              </h4>
              <ul className="bill-list">
                {quotes.map((quote) => {
                  const rev = quote.revision;
                  const isDeclining = decliningQuoteId === quote.id;
                  const status = clientQuoteLabel(quote);
                  return (
                    <li key={quote.id} className="bill-card">
                      <div className="bill-card-head">
                        <div className="bill-card-heading">
                          <h5 className="bill-card-title">{rev.quoted_work_title}</h5>
                          <p className="bill-card-sub">
                            From {quote.payee_display_name}
                            {quote.payee_handle ? ` (@${quote.payee_handle})` : ""}
                          </p>
                        </div>
                        <span className={pillClass(status.tone)}>{status.label}</span>
                      </div>

                      <p className="bill-card-amount">
                        <span className="bill-amount bill-amount--lg num">
                          {formatMinorCurrency(rev.total_minor, rev.currency)}
                        </span>
                        <span className="bill-card-amount-note">fixed price</span>
                      </p>

                      <dl className="bill-facts bill-facts--compact">
                        <div>
                          <dt>Expires</dt>
                          <dd>{formatDateTime(rev.expires_at)}</dd>
                        </div>
                        <div>
                          <dt>Payment due</dt>
                          <dd>{rev.payment_due_days} days after invoice</dd>
                        </div>
                      </dl>

                      <p className="bill-prose plain-message">{rev.quoted_work_description}</p>

                      {rev.uses_legal_agents && (
                        <div className="bill-note bill-note--info">
                          <span>
                            {rev.legal_agent_disclosure ??
                              "The named professional uses AI legal agents to assist with part of this quoted work and reviews what you receive."}
                          </span>
                        </div>
                      )}

                      {rev.inclusions.length > 0 && (
                        <div className="bill-block">
                          <h6 className="bill-label">Included</h6>
                          <ul className="bill-bullets">
                            {rev.inclusions.map((item, idx) => (
                              <li key={idx}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {rev.exclusions.length > 0 && (
                        <div className="bill-block">
                          <h6 className="bill-label">Not included</h6>
                          <ul className="bill-bullets bill-bullets--muted">
                            {rev.exclusions.map((item, idx) => (
                              <li key={idx}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {rev.tax_lines.length > 0 && (
                        <table className="bill-money">
                          <caption className="sr-only">Price breakdown</caption>
                          <thead>
                            <tr>
                              <th scope="col">Item</th>
                              <th scope="col">Amount</th>
                            </tr>
                          </thead>
                          <tbody>
                            {rev.tax_lines.map((line, idx) => (
                              <tr key={idx}>
                                <td>
                                  {line.label}
                                  {line.rate_bps != null && (
                                    <span className="bill-money-rate">
                                      {" "}
                                      {formatRateBps(line.rate_bps)}
                                    </span>
                                  )}
                                </td>
                                <td className="num">
                                  {formatMinorCurrency(line.amount_minor, rev.currency)}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                          <tfoot>
                            <tr>
                              <th scope="row">Total ({rev.currency})</th>
                              <td className="num">
                                {formatMinorCurrency(rev.total_minor, rev.currency)}
                              </td>
                            </tr>
                          </tfoot>
                        </table>
                      )}

                      <div className="bill-block">
                        <h6 className="bill-label">Terms</h6>
                        <p className="bill-prose bill-prose--sm plain-message">{rev.terms}</p>
                      </div>

                      {rev.cancellation_terms && (
                        <div className="bill-block">
                          <h6 className="bill-label">Cancellation terms</h6>
                          <p className="bill-prose bill-prose--sm plain-message">
                            {rev.cancellation_terms}
                          </p>
                        </div>
                      )}

                      {quote.open_for_acceptance && (
                        <div className="bill-section">
                          <p className="muted small">
                            Accepting agrees to this exact version: the price, scope and terms
                            shown here. If the lawyer changes anything, you will be asked again.
                          </p>
                          <div className="bill-actions">
                            <button
                              type="button"
                              className="primary"
                              disabled={busy}
                              onClick={() => void handleAcceptQuote(quote)}
                            >
                              <CheckCircle2 size={16} aria-hidden="true" />
                              {busyId === `accept:${quote.id}`
                                ? "Accepting…"
                                : "Accept exact quote"}
                            </button>
                            <button
                              type="button"
                              className="secondary danger"
                              disabled={busy}
                              aria-expanded={isDeclining}
                              onClick={() => {
                                setDecliningQuoteId(isDeclining ? null : quote.id);
                                setDeclineReason("");
                              }}
                            >
                              <XCircle size={16} aria-hidden="true" />
                              Decline
                            </button>
                          </div>

                          {isDeclining && (
                            <form
                              className="bill-form bill-inline-form"
                              onSubmit={(e) => void handleDeclineQuote(e, quote)}
                            >
                              <label className="field-label bill-field">
                                Reason for declining (optional)
                                <textarea
                                  rows={2}
                                  value={declineReason}
                                  onChange={(e) => setDeclineReason(e.target.value)}
                                  placeholder="Optional note for the professional"
                                />
                              </label>
                              <p className="bill-field-hint">Declining costs nothing.</p>
                              <div className="bill-actions">
                                <button
                                  type="submit"
                                  className="secondary danger"
                                  disabled={busy}
                                >
                                  {busyId === `decline:${quote.id}`
                                    ? "Declining…"
                                    : "Decline quote"}
                                </button>
                                <button
                                  type="button"
                                  className="secondary"
                                  onClick={() => setDecliningQuoteId(null)}
                                >
                                  Cancel
                                </button>
                              </div>
                            </form>
                          )}
                        </div>
                      )}

                      <details className="tech-details">
                        <summary>Technical details</summary>
                        <dl>
                          <dt>Revision</dt>
                          <dd>{rev.revision}</dd>
                          <dt>Quote hash</dt>
                          <dd>{rev.quote_hash}</dd>
                        </dl>
                      </details>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}

          {invoices.length > 0 && (
            <div className="bill-client-section">
              <h4 className="bill-client-section-title">
                Invoices <span className="bill-count num">{invoices.length}</span>
              </h4>
              <ul className="bill-list">
                {invoices.map((invoice) => {
                  const disputed = hasOpenDispute(invoice);
                  const isHeld = invoice.work_hold_state === "held" || invoice.status === "issued";
                  const receiptReady = canDownloadReceipt(invoice);
                  const isDisputing = disputingInvoiceId === invoice.id;
                  const status = invoiceStatusMeta(invoice);
                  const hold = workHoldMeta(invoice.work_hold_state);
                  const preview = docPreview?.invoice_id === invoice.id ? docPreview : null;

                  return (
                    <li key={invoice.id} className="bill-card">
                      <div className="bill-card-head">
                        <div className="bill-card-heading">
                          <h5 className="bill-card-title">{invoice.invoice_number}</h5>
                          <p className="bill-card-sub">
                            {invoice.quoted_work_title} · {invoice.payee_display_name}
                          </p>
                        </div>
                        <span className="bill-pills">
                          <span className={pillClass(status.tone)}>{status.label}</span>
                          {disputed && <span className="pill pill--danger">Disputed</span>}
                          {hold && <span className={pillClass(hold.tone)}>{hold.label}</span>}
                        </span>
                      </div>

                      <p className="bill-card-amount">
                        <span className="bill-amount bill-amount--lg num">
                          {formatMinorCurrency(invoice.total_minor, invoice.currency)}
                        </span>
                      </p>

                      {isHeld && (
                        <div className="bill-note bill-note--warning bill-note--stack" role="note">
                          <span className="bill-note-title">
                            <AlertTriangle size={14} aria-hidden="true" />
                            Work held until payment confirmed
                          </span>
                          <p>
                            The quoted work starts once {invoice.payee_display_name} confirms
                            they have received your payment.
                          </p>
                        </div>
                      )}

                      {invoice.work_hold_state === "released" && (
                        <div className="bill-note bill-note--success">
                          <CheckCircle2 size={16} aria-hidden="true" />
                          <span>Payment confirmed. The quoted work can go ahead.</span>
                        </div>
                      )}

                      <dl className="bill-facts bill-facts--compact">
                        <div>
                          <dt>Issued</dt>
                          <dd>{formatDate(invoice.issued_at)}</dd>
                        </div>
                        <div>
                          <dt>Due</dt>
                          <dd>{formatDate(invoice.due_at)}</dd>
                        </div>
                        {invoice.paid_at && (
                          <div>
                            <dt>Paid</dt>
                            <dd>{formatDate(invoice.paid_at)}</dd>
                          </div>
                        )}
                        {invoice.refunded_total_minor > 0 && (
                          <div>
                            <dt>Refunded</dt>
                            <dd className="num">
                              {formatMinorCurrency(invoice.refunded_total_minor, invoice.currency)}
                            </dd>
                          </div>
                        )}
                      </dl>

                      {invoice.payment_instructions && isHeld && (
                        <div className="bill-block bill-instructions">
                          <h6 className="bill-label">How to pay</h6>
                          <p className="bill-prose plain-message">{invoice.payment_instructions}</p>
                          <p className="muted small">{invoice.notices.payment_handling}</p>
                        </div>
                      )}

                      {invoice.payment && (
                        <p className="muted small">
                          Payment of{" "}
                          <span className="num">
                            {formatMinorCurrency(
                              invoice.payment.amount_minor,
                              invoice.payment.currency,
                            )}
                          </span>{" "}
                          recorded by {invoice.payment.recorded_by_display_name}, reference{" "}
                          {invoice.payment.payment_reference}.
                        </p>
                      )}

                      {invoice.refunds.length > 0 && (
                        <div className="bill-block">
                          <h6 className="bill-label">Refunds</h6>
                          <ul className="bill-records">
                            {invoice.refunds.map((refund) => (
                              <li key={refund.id}>
                                <strong className="num">
                                  {formatMinorCurrency(refund.amount_minor, refund.currency)}
                                </strong>
                                <span>{refund.reason}</span>
                                <span className="bill-records-when">
                                  Reference {refund.refund_reference}
                                </span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {invoice.disputes.length > 0 && (
                        <div className="bill-block">
                          <h6 className="bill-label">Disputes</h6>
                          <ul className="bill-records">
                            {invoice.disputes.map((dispute) => {
                              const meta = disputeMeta(dispute.status);
                              return (
                                <li key={dispute.id}>
                                  <span className="bill-row">
                                    <span className={pillClass(meta.tone)}>{meta.label}</span>
                                    <span className="bill-records-when">
                                      {formatDate(dispute.created_at)}
                                    </span>
                                  </span>
                                  <p className="bill-prose plain-message">{dispute.reason}</p>
                                  {dispute.resolution_note && (
                                    <p className="muted small">
                                      Resolution: {dispute.resolution_note}
                                    </p>
                                  )}
                                </li>
                              );
                            })}
                          </ul>
                        </div>
                      )}

                      <div className="bill-actions">
                        <button
                          type="button"
                          className="secondary"
                          disabled={busy}
                          onClick={() => void handleViewInvoiceDocument(invoice)}
                        >
                          <FileText size={16} aria-hidden="true" />
                          View invoice
                        </button>
                        {receiptReady && (
                          <button
                            type="button"
                            className="secondary"
                            disabled={busy}
                            onClick={() => void handleDownloadReceipt(invoice)}
                          >
                            <Download size={16} aria-hidden="true" />
                            {busyId === `receipt:${invoice.id}`
                              ? "Preparing receipt…"
                              : "Download receipt"}
                          </button>
                        )}
                        <button
                          type="button"
                          className="link-btn"
                          disabled={busy}
                          aria-expanded={isDisputing}
                          onClick={() => {
                            setDisputingInvoiceId(isDisputing ? null : invoice.id);
                            setDisputeReason("");
                          }}
                        >
                          Open dispute
                        </button>
                      </div>

                      {preview && (
                        <div
                          className="bill-doc-preview"
                          role="region"
                          aria-label={`Invoice ${preview.invoice_number} as issued`}
                        >
                          <div className="bill-doc-head">
                            <strong>
                              Invoice {preview.invoice_number} as issued ·{" "}
                              <span className="num">{preview.formatted_total}</span>
                            </strong>
                            <button
                              type="button"
                              className="secondary"
                              onClick={() => setDocPreview(null)}
                            >
                              Close
                            </button>
                          </div>
                          <dl className="bill-facts bill-facts--compact">
                            <div>
                              <dt>From</dt>
                              <dd>{preview.payee_display_name}</dd>
                            </div>
                            <div>
                              <dt>To</dt>
                              <dd>{preview.payer_display_name}</dd>
                            </div>
                            <div>
                              <dt>Status</dt>
                              <dd>{invoiceStatusLabel(preview.status)}</dd>
                            </div>
                          </dl>
                          <p className="bill-prose plain-message">{preview.quoted_work_summary}</p>
                          <p className="muted small">This record cannot be changed after it is issued.</p>
                          <details className="tech-details">
                            <summary>Technical details</summary>
                            <dl>
                              <dt>Quote hash</dt>
                              <dd>{preview.quote_hash}</dd>
                            </dl>
                          </details>
                        </div>
                      )}

                      {isDisputing && (
                        <form
                          className="bill-form bill-inline-form"
                          onSubmit={(e) => void handleOpenDispute(e, invoice)}
                        >
                          <label className="field-label bill-field">
                            What is wrong with this invoice?
                            <textarea
                              rows={3}
                              required
                              value={disputeReason}
                              onChange={(e) => setDisputeReason(e.target.value)}
                              placeholder="Describe the billing issue clearly. Do not include card numbers or banking passwords."
                            />
                          </label>
                          <p className="bill-field-hint">
                            Recourse records your dispute and sends it to the named professional.
                            Recourse does not decide billing disputes.
                          </p>
                          <div className="bill-actions">
                            <button type="submit" className="primary" disabled={busy}>
                              {busyId === `dispute:${invoice.id}`
                                ? "Submitting…"
                                : "Submit dispute"}
                            </button>
                            <button
                              type="button"
                              className="secondary"
                              onClick={() => setDisputingInvoiceId(null)}
                            >
                              Cancel
                            </button>
                          </div>
                        </form>
                      )}

                      <details className="tech-details">
                        <summary>Technical details</summary>
                        <dl>
                          <dt>Invoice</dt>
                          <dd>{invoice.id}</dd>
                          <dt>Quote revision</dt>
                          <dd>{invoice.quote_revision}</dd>
                          <dt>Quote hash</dt>
                          <dd>{invoice.quote_hash}</dd>
                        </dl>
                      </details>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </>
      )}
    </section>
  );
}
