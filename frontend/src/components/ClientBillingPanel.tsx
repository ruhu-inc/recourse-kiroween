import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileText,
  Receipt,
  RefreshCw,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import {
  ApiError,
  billingApi,
  formatBillingCapabilitiesBanner,
  formatMinorCurrency,
  sanitizeClientQuoteView,
  type BillingCapabilitiesSummary,
  type BillingClient,
  type ClientQuoteView,
  type DownloadedBillingDocument,
  type InvoiceDocumentPayload,
  type InvoiceStatus,
  type InvoiceView,
  type QuoteStatus,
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

function invoiceStatusLabel(status: InvoiceStatus): string {
  switch (status) {
    case "issued":
      return "Issued";
    case "paid":
      return "Paid";
    case "void":
      return "Voided";
    case "partly_refunded":
      return "Partly refunded";
    case "refunded":
      return "Refunded";
  }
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

  return (
    <section className="bill-client" aria-label="Matter billing">
      <div className="bill-header">
        <h3>
          <Receipt size={16} aria-hidden="true" />
          Quotes &amp; Invoices
        </h3>
        <button
          type="button"
          className="secondary"
          onClick={() => void loadBilling()}
          disabled={loading}
        >
          <RefreshCw size={14} aria-hidden="true" />
          Refresh
        </button>
      </div>

      <div className="bill-banner bill-banner--info" role="note">
        <span className="bill-banner-title">
          <ShieldAlert size={14} aria-hidden="true" />
          Price &amp; scope agreement only
        </span>
        <p>{QUOTE_ACCEPTANCE_SCOPE_BANNER}</p>
      </div>

      <div
        className="bill-banner bill-banner--info"
        role="note"
        data-testid="billing-capabilities-banner"
      >
        <span className="bill-banner-title">
          {formatBillingCapabilitiesBanner(capabilities)}
        </span>
        {capabilities?.note && <p>{capabilities.note}</p>}
      </div>

      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="bill-banner bill-banner--success" role="status">
          {notice}
        </div>
      )}

      {loading ? (
        <p className="muted">Loading quotes and invoices…</p>
      ) : (
        <>
          {/* Quotes section */}
          <div className="bill-section">
            <h4 className="bill-section-title">Quotes ({quotes.length})</h4>
            {quotes.length === 0 ? (
              <p className="bill-empty">No quotes have been sent for this matter yet.</p>
            ) : (
              <ul className="bill-list">
                {quotes.map((quote) => {
                  const rev = quote.revision;
                  const isDeclining = decliningQuoteId === quote.id;
                  const busy = busyId !== null;
                  return (
                    <li key={quote.id} className="bill-card">
                      <div className="bill-card-head">
                        <div>
                          <h4 className="bill-card-title">{rev.quoted_work_title}</h4>
                          <div className="bill-meta-row">
                            <span>
                              {quote.payee_display_name}
                              {quote.payee_handle ? ` (@${quote.payee_handle})` : ""}
                            </span>
                            <span>Rev {rev.revision}</span>
                          </div>
                        </div>
                        <div className="bill-meta-row">
                          <span className="bill-amount bill-amount--lg">
                            {formatMinorCurrency(rev.total_minor, rev.currency)}
                          </span>
                          <span className={`bill-status bill-status--${quote.status}`}>
                            {quoteStatusLabel(quote.status)}
                          </span>
                        </div>
                      </div>

                      <p className="plain-message">{rev.quoted_work_description}</p>

                      {rev.uses_legal_agents && (
                        <div className="bill-banner bill-banner--info">
                          <p>
                            {rev.legal_agent_disclosure ??
                              "The named professional uses AI legal agents to assist with part of this quoted work and reviews what you receive."}
                          </p>
                        </div>
                      )}

                      {rev.inclusions.length > 0 && (
                        <div>
                          <div className="bill-section-title">Included</div>
                          <ul className="bill-bullets">
                            {rev.inclusions.map((item, idx) => (
                              <li key={idx}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {rev.exclusions.length > 0 && (
                        <div>
                          <div className="bill-section-title">Excluded</div>
                          <ul className="bill-bullets">
                            {rev.exclusions.map((item, idx) => (
                              <li key={idx}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {rev.tax_lines.length > 0 && (
                        <div>
                          <div className="bill-section-title">Tax breakdown</div>
                          <table className="bill-tax-table">
                            <thead>
                              <tr>
                                <th>Tax</th>
                                <th>Rate</th>
                                <th>Amount</th>
                              </tr>
                            </thead>
                            <tbody>
                              {rev.tax_lines.map((line, idx) => (
                                <tr key={idx}>
                                  <td>{line.label}</td>
                                  <td>
                                    {line.rate_bps != null ? formatRateBps(line.rate_bps) : "—"}
                                  </td>
                                  <td>{formatMinorCurrency(line.amount_minor, rev.currency)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}

                      <dl className="bill-dl">
                        <div>
                          <dt>Total</dt>
                          <dd className="bill-amount">
                            {formatMinorCurrency(rev.total_minor, rev.currency)} ({rev.currency})
                          </dd>
                        </div>
                        <div>
                          <dt>Expires</dt>
                          <dd>{formatDateTime(rev.expires_at)}</dd>
                        </div>
                        <div>
                          <dt>Payment due</dt>
                          <dd>{rev.payment_due_days} days from invoice</dd>
                        </div>
                        <div>
                          <dt>Quote hash</dt>
                          <dd>
                            <code className="bill-hash">{rev.quote_hash}</code>
                          </dd>
                        </div>
                      </dl>

                      <div>
                        <div className="bill-section-title">Terms</div>
                        <p className="plain-message small">{rev.terms}</p>
                      </div>

                      {rev.cancellation_terms && (
                        <div>
                          <div className="bill-section-title">Cancellation terms</div>
                          <p className="plain-message small">{rev.cancellation_terms}</p>
                        </div>
                      )}

                      {quote.open_for_acceptance && (
                        <div className="bill-section">
                          <div className="bill-actions">
                            <button
                              type="button"
                              className="primary"
                              disabled={busy}
                              onClick={() => void handleAcceptQuote(quote)}
                            >
                              <CheckCircle2 size={15} aria-hidden="true" />
                              {busyId === `accept:${quote.id}`
                                ? "Accepting…"
                                : "Accept exact quote"}
                            </button>
                            <button
                              type="button"
                              className="secondary danger"
                              disabled={busy}
                              onClick={() => {
                                setDecliningQuoteId(isDeclining ? null : quote.id);
                                setDeclineReason("");
                              }}
                            >
                              <XCircle size={15} aria-hidden="true" />
                              Decline
                            </button>
                          </div>

                          {isDeclining && (
                            <form
                              className="bill-form"
                              onSubmit={(e) => void handleDeclineQuote(e, quote)}
                            >
                              <label className="bill-field">
                                Reason for declining (optional)
                                <textarea
                                  rows={2}
                                  value={declineReason}
                                  onChange={(e) => setDeclineReason(e.target.value)}
                                  placeholder="Optional note for the professional"
                                />
                              </label>
                              <div className="bill-actions">
                                <button
                                  type="submit"
                                  className="secondary danger"
                                  disabled={busy}
                                >
                                  {busyId === `decline:${quote.id}`
                                    ? "Declining…"
                                    : "Confirm decline"}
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
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          {/* Invoices section */}
          <div className="bill-section">
            <h4 className="bill-section-title">Invoices ({invoices.length})</h4>
            {invoices.length === 0 ? (
              <p className="bill-empty">No invoices have been issued for this matter.</p>
            ) : (
              <ul className="bill-list">
                {invoices.map((invoice) => {
                  const disputed = hasOpenDispute(invoice);
                  const isHeld = invoice.work_hold_state === "held" || invoice.status === "issued";
                  const receiptReady = canDownloadReceipt(invoice);
                  const isDisputing = disputingInvoiceId === invoice.id;
                  const busy = busyId !== null;

                  return (
                    <li key={invoice.id} className="bill-card">
                      <div className="bill-card-head">
                        <div>
                          <h4 className="bill-card-title">
                            {invoice.invoice_number} — {invoice.quoted_work_title}
                          </h4>
                          <div className="bill-meta-row">
                            <span>
                              {invoice.payee_display_name}
                              {invoice.payee_handle ? ` (@${invoice.payee_handle})` : ""}
                            </span>
                            <span>Quote rev {invoice.quote_revision}</span>
                          </div>
                        </div>
                        <div className="bill-meta-row">
                          <span className="bill-amount bill-amount--lg">
                            {formatMinorCurrency(invoice.total_minor, invoice.currency)}
                          </span>
                          <span className={`bill-status bill-status--${invoice.status}`}>
                            {invoiceStatusLabel(invoice.status)}
                          </span>
                          {disputed && (
                            <span className="bill-status bill-status--disputed">Disputed</span>
                          )}
                        </div>
                      </div>

                      {isHeld && (
                        <div className="bill-banner bill-banner--warning" role="note">
                          <span className="bill-banner-title">
                            <AlertTriangle size={14} aria-hidden="true" />
                            Work held until payment confirmed
                          </span>
                          <p>
                            Quoted work has not started and will remain on hold until{" "}
                            {invoice.payee_display_name} confirms receipt of payment.
                          </p>
                        </div>
                      )}

                      {invoice.work_hold_state === "released" && (
                        <div className="bill-banner bill-banner--success">
                          <p>Payment confirmed. Billing hold released for quoted work.</p>
                        </div>
                      )}

                      <dl className="bill-dl">
                        <div>
                          <dt>Issued</dt>
                          <dd>{formatDateTime(invoice.issued_at)}</dd>
                        </div>
                        <div>
                          <dt>Due</dt>
                          <dd>{formatDateTime(invoice.due_at)}</dd>
                        </div>
                        {invoice.paid_at && (
                          <div>
                            <dt>Paid</dt>
                            <dd>{formatDateTime(invoice.paid_at)}</dd>
                          </div>
                        )}
                        {invoice.refunded_total_minor > 0 && (
                          <div>
                            <dt>Refunded</dt>
                            <dd className="bill-amount">
                              {formatMinorCurrency(invoice.refunded_total_minor, invoice.currency)}
                            </dd>
                          </div>
                        )}
                      </dl>

                      {invoice.payment_instructions && (
                        <div className="bill-banner">
                          <span className="bill-banner-title">Payment instructions</span>
                          <p className="plain-message">{invoice.payment_instructions}</p>
                          <p className="muted small">{invoice.notices.payment_handling}</p>
                        </div>
                      )}

                      {invoice.payment && (
                        <div className="bill-banner bill-banner--success">
                          <span className="bill-banner-title">Payment confirmed</span>
                          <p>
                            {formatMinorCurrency(
                              invoice.payment.amount_minor,
                              invoice.payment.currency,
                            )}{" "}
                            · Ref: <code>{invoice.payment.payment_reference}</code> · Recorded by{" "}
                            {invoice.payment.recorded_by_display_name}
                          </p>
                        </div>
                      )}

                      {invoice.refunds.length > 0 && (
                        <div>
                          <div className="bill-section-title">Refunds</div>
                          <div className="bill-list">
                            {invoice.refunds.map((refund) => (
                              <div key={refund.id} className="bill-refund-item">
                                <strong>
                                  {formatMinorCurrency(refund.amount_minor, refund.currency)} (
                                  {refund.refund_reference})
                                </strong>
                                <span>{refund.reason}</span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {invoice.disputes.length > 0 && (
                        <div>
                          <div className="bill-section-title">Disputes</div>
                          <div className="bill-list">
                            {invoice.disputes.map((dispute) => (
                              <div key={dispute.id} className="bill-dispute-item">
                                <div className="bill-card-head">
                                  <span className={`bill-status bill-status--${dispute.status}`}>
                                    {dispute.status}
                                  </span>
                                  <span className="muted small">
                                    {formatDateTime(dispute.created_at)}
                                  </span>
                                </div>
                                <p className="plain-message">{dispute.reason}</p>
                                {dispute.resolution_note && (
                                  <p className="muted small">
                                    Resolution: {dispute.resolution_note}
                                  </p>
                                )}
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      <div className="bill-actions">
                        <button
                          type="button"
                          className="secondary"
                          disabled={busy}
                          onClick={() => void handleViewInvoiceDocument(invoice)}
                        >
                          <FileText size={14} aria-hidden="true" />
                          View invoice
                        </button>
                        {receiptReady && (
                          <button
                            type="button"
                            className="secondary"
                            disabled={busy}
                            onClick={() => void handleDownloadReceipt(invoice)}
                          >
                            <Download size={14} aria-hidden="true" />
                            {busyId === `receipt:${invoice.id}`
                              ? "Preparing receipt…"
                              : "Download receipt"}
                          </button>
                        )}
                        <button
                          type="button"
                          className="secondary"
                          disabled={busy}
                          onClick={() => {
                            setDisputingInvoiceId(isDisputing ? null : invoice.id);
                            setDisputeReason("");
                          }}
                        >
                          <AlertTriangle size={14} aria-hidden="true" />
                          Open dispute
                        </button>
                      </div>

                      {isDisputing && (
                        <form
                          className="bill-form"
                          onSubmit={(e) => void handleOpenDispute(e, invoice)}
                        >
                          <label className="bill-field">
                            Dispute reason
                            <textarea
                              rows={3}
                              required
                              value={disputeReason}
                              onChange={(e) => setDisputeReason(e.target.value)}
                              placeholder="Describe the billing issue clearly. Do not include card numbers or banking passwords."
                            />
                          </label>
                          <p className="bill-field-hint">
                            Recourse records your dispute and delivers it to the named professional;
                            Recourse does not adjudicate billing disputes.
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
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          {docPreview && (
            <div className="bill-doc-preview" role="region" aria-label="Immutable invoice document">
              <div className="bill-card-head">
                <strong>
                  Immutable invoice document: {docPreview.invoice_number} ({docPreview.formatted_total})
                </strong>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setDocPreview(null)}
                >
                  Close
                </button>
              </div>
              <dl className="bill-dl">
                <div>
                  <dt>Payee</dt>
                  <dd>{docPreview.payee_display_name}</dd>
                </div>
                <div>
                  <dt>Payer</dt>
                  <dd>{docPreview.payer_display_name}</dd>
                </div>
                <div>
                  <dt>Status</dt>
                  <dd>{docPreview.status}</dd>
                </div>
                <div>
                  <dt>Quote hash</dt>
                  <dd>
                    <code className="bill-hash">{docPreview.quote_hash}</code>
                  </dd>
                </div>
              </dl>
              <p className="plain-message">{docPreview.quoted_work_summary}</p>
            </div>
          )}
        </>
      )}
    </section>
  );
}
