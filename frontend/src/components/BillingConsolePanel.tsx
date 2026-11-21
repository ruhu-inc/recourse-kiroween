import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  Download,
  FileText,
  Lock,
  Plus,
  Receipt,
  RefreshCw,
  RotateCcw,
  Send,
  Settings,
  XCircle,
} from "lucide-react";
import { api, type Profile } from "../lib/api";
import {
  ApiError,
  billingApi,
  computePaymentDelta,
  formatBillingCapabilitiesBanner,
  formatMinorCurrency,
  formatMinorForInput,
  parseMajorToMinor,
  type BillingCapabilitiesSummary,
  type BillingClient,
  type BillingSettings,
  type CreateQuoteBody,
  type DownloadedBillingDocument,
  type InvoiceDocumentPayload,
  type InvoiceStatus,
  type InvoiceView,
  type QuoteStatus,
  type QuoteView,
  type ResolveDisputeStatus,
  type ReviseQuoteBody,
  type TaxLine,
} from "../lib/billingApi";
import "../styles/ux-billing.css";

export type BillingSubTab = "settings" | "quotes" | "invoices";

export interface BillingConsolePanelProps {
  profiles?: Profile[];
  onChanged?: () => void;
  client?: BillingClient;
  loadProfiles?: () => Promise<Profile[]>;
  initialSubTab?: BillingSubTab;
}

interface TaxLineDraft {
  label: string;
  amount: string;
  rateBps: string;
}

const CURRENCY_OPTIONS = ["GBP", "EUR", "USD", "CAD", "AUD", "CHF"] as const;

const REFUND_REASON_CODES = [
  { value: "payee_decision", label: "Payee decision" },
  { value: "work_stopped", label: "Work stopped" },
  { value: "overpayment", label: "Overpayment adjustment" },
  { value: "dispute_resolution", label: "Dispute resolution" },
  { value: "duplicate_payment", label: "Duplicate payment" },
] as const;

const TERMINAL_QUOTE_STATUSES = new Set<QuoteStatus>([
  "accepted",
  "declined",
  "expired",
  "withdrawn",
]);

function makeOperationId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `op-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function parseStrictInt(raw: string): number | null {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const parsed = Number.parseInt(trimmed, 10);
  return Number.isSafeInteger(parsed) ? parsed : null;
}

function defaultExpiryLocalInput(daysAhead = 14): string {
  const target = new Date(Date.now() + daysAhead * 24 * 60 * 60 * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${target.getFullYear()}-${pad(target.getMonth() + 1)}-${pad(target.getDate())}T${pad(
    target.getHours(),
  )}:${pad(target.getMinutes())}`;
}

function todayDateInput(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

function toLocalDateTimeInput(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return defaultExpiryLocalInput(14);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())}T${pad(
    parsed.getHours(),
  )}:${pad(parsed.getMinutes())}`;
}

function toIsoTimestamp(localValue: string): string | null {
  const trimmed = localValue.trim();
  if (!trimmed) return null;
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed.toISOString();
}

function splitLines(raw: string): string[] {
  return raw
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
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

function errorText(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

export function BillingConsolePanel({
  profiles: profilesProp,
  onChanged,
  client = billingApi,
  loadProfiles = api.myProfiles,
  initialSubTab = "quotes",
}: BillingConsolePanelProps) {
  const [subTab, setSubTab] = useState<BillingSubTab>(initialSubTab);

  // Profiles & Settings state
  const [profiles, setProfiles] = useState<Profile[]>(profilesProp ?? []);
  const [selectedAgentId, setSelectedAgentId] = useState<string>(
    profilesProp?.[0]?.agent_id ?? "",
  );
  const [settings, setSettings] = useState<BillingSettings | null>(null);
  const [settingsLoading, setSettingsLoading] = useState(false);
  const [settingsSaving, setSettingsSaving] = useState(false);
  const [settingsEnabled, setSettingsEnabled] = useState(false);
  const [settingsPaymentStep, setSettingsPaymentStep] = useState("manual");
  const [settingsInstructions, setSettingsInstructions] = useState("");
  const [settingsTermsVersion, setSettingsTermsVersion] = useState("v1");
  const [settingsTerms, setSettingsTerms] = useState("");
  const [settingsCancelTerms, setSettingsCancelTerms] = useState("");
  const [settingsDueDays, setSettingsDueDays] = useState("14");
  const [settingsMaxReminders, setSettingsMaxReminders] = useState("3");

  // Quotes state
  const [quotes, setQuotes] = useState<QuoteView[]>([]);
  const [quotesLoading, setQuotesLoading] = useState(false);
  const [quoteStatusFilter, setQuoteStatusFilter] = useState<string>("all");
  const [selectedQuoteId, setSelectedQuoteId] = useState<string | null>(null);
  const [quoteFormMode, setQuoteFormMode] = useState<"closed" | "create" | "revise">("closed");
  const [qMatterId, setQMatterId] = useState("");
  const [qPayeeAgentId, setQPayeeAgentId] = useState("");
  const [qTitle, setQTitle] = useState("");
  const [qDescription, setQDescription] = useState("");
  const [qInclusions, setQInclusions] = useState("");
  const [qExclusions, setQExclusions] = useState("");
  const [qTotal, setQTotal] = useState("");
  const [qCurrency, setQCurrency] = useState("GBP");
  const [qTaxLines, setQTaxLines] = useState<TaxLineDraft[]>([]);
  const [qInternalEstimate, setQInternalEstimate] = useState("");
  const [qTerms, setQTerms] = useState("");
  const [qTermsVersion, setQTermsVersion] = useState("v1");
  const [qCancelTerms, setQCancelTerms] = useState("");
  const [qDueDays, setQDueDays] = useState("14");
  const [qExpiresAt, setQExpiresAt] = useState(() => defaultExpiryLocalInput(14));
  const [qUsesLegalAgents, setQUsesLegalAgents] = useState(false);
  const [approveSendImmediately, setApproveSendImmediately] = useState(true);
  const [rejectReason, setRejectReason] = useState("");
  const [showRejectForm, setShowRejectForm] = useState(false);
  const [withdrawReason, setWithdrawReason] = useState("");
  const [showWithdrawForm, setShowWithdrawForm] = useState(false);

  // Invoices & Payments state
  const [invoices, setInvoices] = useState<InvoiceView[]>([]);
  const [invoicesLoading, setInvoicesLoading] = useState(false);
  const [invoiceStatusFilter, setInvoiceStatusFilter] = useState<string>("all");
  const [selectedInvoiceId, setSelectedInvoiceId] = useState<string | null>(null);
  const [docPreview, setDocPreview] = useState<InvoiceDocumentPayload | null>(null);
  const [docTextPreview, setDocTextPreview] = useState<string | null>(null);

  // Confirm Manual Payment form state
  const [payAmountInput, setPayAmountInput] = useState("");
  const [payReference, setPayReference] = useState("");
  const [payDate, setPayDate] = useState(() => todayDateInput());

  // Void form state
  const [showVoidForm, setShowVoidForm] = useState(false);
  const [voidReason, setVoidReason] = useState("");
  const [voidReissue, setVoidReissue] = useState(false);
  const [voidNewDueDays, setVoidNewDueDays] = useState("14");

  // Refund form state
  const [showRefundForm, setShowRefundForm] = useState(false);
  const [refundAmountInput, setRefundAmountInput] = useState("");
  const [refundReference, setRefundReference] = useState("");
  const [refundReasonCode, setRefundReasonCode] = useState("payee_decision");
  const [refundReason, setRefundReason] = useState("");

  // Dispute resolution state (keyed by disputeId)
  const [disputeStatuses, setDisputeStatuses] = useState<Record<string, ResolveDisputeStatus>>({});
  const [disputeNotes, setDisputeNotes] = useState<Record<string, string>>({});

  // Shared status feedback
  const [capabilities, setCapabilities] = useState<BillingCapabilitiesSummary | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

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

  // Sync profiles prop or load from backend
  useEffect(() => {
    if (profilesProp) {
      setProfiles(profilesProp);
      if (!selectedAgentId && profilesProp.length > 0) {
        setSelectedAgentId(profilesProp[0].agent_id);
      }
      return;
    }
    let active = true;
    void loadProfiles()
      .then((loaded) => {
        if (!active) return;
        setProfiles(loaded);
        if (loaded.length > 0) {
          setSelectedAgentId((prev) => prev || loaded[0].agent_id);
        }
      })
      .catch(() => {
        // Profiles may be unavailable if the user has not created one yet.
      });
    return () => {
      active = false;
    };
  }, [profilesProp, loadProfiles, selectedAgentId]);

  const applySettingsToForm = useCallback((row: BillingSettings) => {
    setSettings(row);
    setSettingsEnabled(row.enabled);
    setSettingsPaymentStep(row.payment_step || "manual");
    setSettingsInstructions(row.payment_instructions ?? "");
    setSettingsTermsVersion(row.terms_version || "v1");
    setSettingsTerms(row.default_terms ?? "");
    setSettingsCancelTerms(row.default_cancellation_terms ?? "");
    setSettingsDueDays(String(row.default_due_days ?? 14));
    setSettingsMaxReminders(String(row.max_payment_reminders ?? 3));
  }, []);

  const fetchSettings = useCallback(
    async (agentId: string) => {
      if (!agentId) return;
      setSettingsLoading(true);
      setError(null);
      try {
        const row = await client.getBillingSettings(agentId);
        applySettingsToForm(row);
      } catch (err) {
        setError(errorText(err, "Failed to load billing settings."));
      } finally {
        setSettingsLoading(false);
      }
    },
    [client, applySettingsToForm],
  );

  useEffect(() => {
    if (selectedAgentId) {
      void fetchSettings(selectedAgentId);
      setQPayeeAgentId((prev) => prev || selectedAgentId);
    }
  }, [selectedAgentId, fetchSettings]);

  const fetchQuotes = useCallback(async () => {
    setQuotesLoading(true);
    setError(null);
    try {
      const params = quoteStatusFilter === "all" ? undefined : { status: quoteStatusFilter };
      const res = await client.listQuotes(params);
      setQuotes(res.quotes);
      setSelectedQuoteId((prev) => {
        if (prev && res.quotes.some((q) => q.id === prev)) return prev;
        return res.quotes[0]?.id ?? null;
      });
    } catch (err) {
      setError(errorText(err, "Failed to load quotes."));
    } finally {
      setQuotesLoading(false);
    }
  }, [client, quoteStatusFilter]);

  const fetchInvoices = useCallback(async () => {
    setInvoicesLoading(true);
    setError(null);
    try {
      const params =
        invoiceStatusFilter === "all" ? undefined : { status: invoiceStatusFilter };
      const res = await client.listInvoices(params);
      setInvoices(res.invoices);
      setSelectedInvoiceId((prev) => {
        if (prev && res.invoices.some((inv) => inv.id === prev)) return prev;
        return res.invoices[0]?.id ?? null;
      });
    } catch (err) {
      setError(errorText(err, "Failed to load invoices."));
    } finally {
      setInvoicesLoading(false);
    }
  }, [client, invoiceStatusFilter]);

  useEffect(() => {
    void fetchQuotes();
  }, [fetchQuotes]);

  useEffect(() => {
    void fetchInvoices();
  }, [fetchInvoices]);

  const selectedQuote = useMemo(
    () => quotes.find((q) => q.id === selectedQuoteId) ?? null,
    [quotes, selectedQuoteId],
  );

  const selectedInvoice = useMemo(
    () => invoices.find((inv) => inv.id === selectedInvoiceId) ?? null,
    [invoices, selectedInvoiceId],
  );

  // Reset per-invoice form state when switching selected invoice
  useEffect(() => {
    setDocPreview(null);
    setDocTextPreview(null);
    setPayAmountInput("");
    setPayReference("");
    setPayDate(todayDateInput());
    setShowVoidForm(false);
    setVoidReason("");
    setVoidReissue(false);
    setShowRefundForm(false);
    setRefundAmountInput("");
    setRefundReference("");
    setRefundReason("");
  }, [selectedInvoiceId]);

  // Reset per-quote secondary forms when switching selected quote
  useEffect(() => {
    setShowRejectForm(false);
    setRejectReason("");
    setShowWithdrawForm(false);
    setWithdrawReason("");
  }, [selectedQuoteId]);

  // Live parsed money & payment delta (strict integer math only)
  const parsedQuoteTotal = useMemo(() => parseMajorToMinor(qTotal), [qTotal]);
  const parsedInternalEstimate = useMemo(() => {
    if (!qInternalEstimate.trim()) return null;
    return parseMajorToMinor(qInternalEstimate);
  }, [qInternalEstimate]);

  const parsedPaymentMinor = useMemo(
    () => (payAmountInput.trim() ? parseMajorToMinor(payAmountInput) : null),
    [payAmountInput],
  );

  const paymentDelta = useMemo(() => {
    if (!selectedInvoice || parsedPaymentMinor === null) return null;
    return computePaymentDelta(selectedInvoice.total_minor, parsedPaymentMinor);
  }, [selectedInvoice, parsedPaymentMinor]);

  const remainingRefundableMinor = useMemo(() => {
    if (!selectedInvoice) return 0;
    return Math.max(0, selectedInvoice.total_minor - selectedInvoice.refunded_total_minor);
  }, [selectedInvoice]);

  const parsedRefundMinor = useMemo(
    () => (refundAmountInput.trim() ? parseMajorToMinor(refundAmountInput) : null),
    [refundAmountInput],
  );

  // -------------------------------------------------------------------------
  // Settings handlers
  // -------------------------------------------------------------------------

  async function handleSaveSettings(event: FormEvent) {
    event.preventDefault();
    if (!selectedAgentId) {
      setError("Select an agent profile first.");
      return;
    }
    const dueDays = parseStrictInt(settingsDueDays);
    if (dueDays === null || dueDays < 1 || dueDays > 365) {
      setError("Default due days must be a whole number between 1 and 365.");
      return;
    }
    const maxReminders = parseStrictInt(settingsMaxReminders);
    if (maxReminders === null || maxReminders < 0 || maxReminders > 10) {
      setError("Max payment reminders must be a whole number between 0 and 10.");
      return;
    }
    setSettingsSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await client.updateBillingSettings(selectedAgentId, {
        enabled: settingsEnabled,
        payment_step: settingsPaymentStep,
        payment_instructions: settingsInstructions,
        terms_version: settingsTermsVersion.trim() || "v1",
        default_terms: settingsTerms,
        default_cancellation_terms: settingsCancelTerms,
        default_due_days: dueDays,
        max_payment_reminders: maxReminders,
      });
      applySettingsToForm(updated);
      setNotice(
        updated.enabled
          ? `Billing settings saved (rev ${updated.revision}). Billing is enabled.`
          : `Billing settings saved (rev ${updated.revision}). Billing is off.`,
      );
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "Failed to update billing settings."));
    } finally {
      setSettingsSaving(false);
    }
  }

  // -------------------------------------------------------------------------
  // Quote create / revise / lifecycle handlers
  // -------------------------------------------------------------------------

  function openCreateQuoteForm() {
    setQuoteFormMode("create");
    setQMatterId("");
    setQPayeeAgentId(selectedAgentId || profiles[0]?.agent_id || "");
    setQTitle("");
    setQDescription("");
    setQInclusions("");
    setQExclusions("");
    setQTotal("");
    setQCurrency("GBP");
    setQTaxLines([]);
    setQInternalEstimate("");
    setQTerms(settings?.default_terms ?? "");
    setQTermsVersion(settings?.terms_version ?? "v1");
    setQCancelTerms(settings?.default_cancellation_terms ?? "");
    setQDueDays(String(settings?.default_due_days ?? 14));
    setQExpiresAt(defaultExpiryLocalInput(14));
    setQUsesLegalAgents(false);
    setError(null);
    setNotice(null);
  }

  function openReviseQuoteForm(quote: QuoteView) {
    const rev = quote.revision;
    setQuoteFormMode("revise");
    setQMatterId(quote.matter_id);
    setQPayeeAgentId(quote.payee_agent_id);
    setQTitle(rev.quoted_work_title);
    setQDescription(rev.quoted_work_description);
    setQInclusions(rev.inclusions.join("\n"));
    setQExclusions(rev.exclusions.join("\n"));
    setQTotal(formatMinorForInput(rev.total_minor));
    setQCurrency(rev.currency);
    setQTaxLines(
      rev.tax_lines.map((line) => ({
        label: line.label,
        amount: formatMinorForInput(line.amount_minor),
        rateBps: line.rate_bps != null ? String(line.rate_bps) : "",
      })),
    );
    setQInternalEstimate(
      rev.internal_estimate_minor != null
        ? formatMinorForInput(rev.internal_estimate_minor)
        : "",
    );
    setQTerms(rev.terms);
    setQTermsVersion(rev.terms_version ?? "v1");
    setQCancelTerms(rev.cancellation_terms ?? "");
    setQDueDays(String(rev.payment_due_days));
    setQExpiresAt(toLocalDateTimeInput(rev.expires_at));
    setQUsesLegalAgents(rev.uses_legal_agents);
    setError(null);
    setNotice(null);
  }

  function buildValidatedTaxLines(): TaxLine[] | null {
    const out: TaxLine[] = [];
    for (const row of qTaxLines) {
      if (!row.label.trim() && !row.amount.trim()) continue;
      if (!row.label.trim()) {
        setError("Each tax line requires a label.");
        return null;
      }
      const minor = parseMajorToMinor(row.amount);
      if (minor === null) {
        setError(`Invalid tax amount for "${row.label.trim()}". Use up to 2 decimal places.`);
        return null;
      }
      const taxLine: TaxLine = { label: row.label.trim(), amount_minor: minor };
      if (row.rateBps.trim()) {
        const bps = parseStrictInt(row.rateBps);
        if (bps === null || bps < 0 || bps > 10000) {
          setError(`Tax rate (bps) for "${row.label.trim()}" must be an integer 0–10000.`);
          return null;
        }
        taxLine.rate_bps = bps;
      }
      out.push(taxLine);
    }
    return out;
  }

  async function handleSubmitQuoteForm(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setNotice(null);

    const totalMinor = parseMajorToMinor(qTotal);
    if (totalMinor === null || totalMinor <= 0) {
      setError("Enter a valid positive fixed price (up to 2 decimal places, e.g. 250.00).");
      return;
    }

    let internalEstimateMinor: number | null = null;
    if (qInternalEstimate.trim()) {
      const parsedEst = parseMajorToMinor(qInternalEstimate);
      if (parsedEst === null) {
        setError("Internal estimate must be a non-negative amount with up to 2 decimal places.");
        return;
      }
      internalEstimateMinor = parsedEst;
    }

    const taxLines = buildValidatedTaxLines();
    if (taxLines === null) return;

    const dueDays = parseStrictInt(qDueDays);
    if (dueDays === null || dueDays < 1 || dueDays > 365) {
      setError("Payment due days must be an integer between 1 and 365.");
      return;
    }

    const expiresIso = toIsoTimestamp(qExpiresAt);
    if (!expiresIso) {
      setError("Provide a valid expiry date and time.");
      return;
    }

    if (!qTitle.trim() || !qDescription.trim() || !qTerms.trim()) {
      setError("Title, scope description, and terms are required.");
      return;
    }

    setBusyAction("quote-submit");
    try {
      if (quoteFormMode === "create") {
        if (!qMatterId.trim() || !qPayeeAgentId.trim()) {
          setError("Matter ID and payee agent are required.");
          return;
        }
        const body: CreateQuoteBody = {
          matter_id: qMatterId.trim(),
          payee_agent_id: qPayeeAgentId.trim(),
          quoted_work_title: qTitle.trim(),
          quoted_work_description: qDescription.trim(),
          inclusions: splitLines(qInclusions),
          exclusions: splitLines(qExclusions),
          total_minor: totalMinor,
          currency: qCurrency.trim().toUpperCase(),
          tax_lines: taxLines,
          terms: qTerms.trim(),
          terms_version: qTermsVersion.trim() || null,
          cancellation_terms: qCancelTerms.trim() || null,
          payment_due_days: dueDays,
          expires_at: expiresIso,
          uses_legal_agents: qUsesLegalAgents,
          internal_estimate_minor: internalEstimateMinor,
          drafted_by_agent: false,
          operation_id: makeOperationId(),
        };
        const created = await client.createQuote(body);
        setQuotes((prev) => [created, ...prev]);
        setSelectedQuoteId(created.id);
        setQuoteFormMode("closed");
        setNotice(`Draft quote "${created.revision.quoted_work_title}" created (rev ${created.current_revision}).`);
        onChanged?.();
      } else if (quoteFormMode === "revise" && selectedQuote) {
        const body: ReviseQuoteBody = {
          quoted_work_title: qTitle.trim(),
          quoted_work_description: qDescription.trim(),
          inclusions: splitLines(qInclusions),
          exclusions: splitLines(qExclusions),
          total_minor: totalMinor,
          currency: qCurrency.trim().toUpperCase(),
          tax_lines: taxLines,
          terms: qTerms.trim(),
          terms_version: qTermsVersion.trim() || null,
          cancellation_terms: qCancelTerms.trim() || null,
          payment_due_days: dueDays,
          expires_at: expiresIso,
          uses_legal_agents: qUsesLegalAgents,
          internal_estimate_minor: internalEstimateMinor,
          drafted_by_agent: false,
          operation_id: makeOperationId(),
        };
        const revised = await client.reviseQuote(selectedQuote.id, body);
        setQuotes((prev) => prev.map((q) => (q.id === revised.id ? revised : q)));
        setQuoteFormMode("closed");
        setNotice(`Quote revised to revision ${revised.current_revision}. Fresh approval is required before sending.`);
        onChanged?.();
      }
    } catch (err) {
      setError(errorText(err, "Failed to save quote."));
    } finally {
      setBusyAction(null);
    }
  }

  async function handleApproveQuote(quote: QuoteView) {
    setBusyAction("quote-approve");
    setError(null);
    setNotice(null);
    try {
      const res = await client.approveQuote(quote.id, {
        expected_revision: quote.current_revision,
        expected_quote_hash: quote.current_hash,
        send_immediately: approveSendImmediately,
        operation_id: makeOperationId(),
      });
      setQuotes((prev) => prev.map((q) => (q.id === res.quote.id ? res.quote : q)));
      setNotice(
        res.quote.status === "sent"
          ? `Quote rev ${quote.current_revision} approved and sent to client.`
          : `Quote rev ${quote.current_revision} approved.`,
      );
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "Failed to approve quote."));
    } finally {
      setBusyAction(null);
    }
  }

  async function handleSendQuote(quote: QuoteView) {
    setBusyAction("quote-send");
    setError(null);
    setNotice(null);
    try {
      const updated = await client.sendQuote(quote.id, {
        operation_id: makeOperationId(),
      });
      setQuotes((prev) => prev.map((q) => (q.id === updated.id ? updated : q)));
      setNotice(`Quote rev ${updated.current_revision} sent to client.`);
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "Failed to send quote."));
    } finally {
      setBusyAction(null);
    }
  }

  async function handleRejectQuote(event: FormEvent, quote: QuoteView) {
    event.preventDefault();
    if (!rejectReason.trim()) {
      setError("A rejection reason is required.");
      return;
    }
    setBusyAction("quote-reject");
    setError(null);
    setNotice(null);
    try {
      const res = await client.rejectQuote(quote.id, {
        expected_revision: quote.current_revision,
        expected_quote_hash: quote.current_hash,
        reason: rejectReason.trim(),
        operation_id: makeOperationId(),
      });
      setQuotes((prev) => prev.map((q) => (q.id === res.quote.id ? res.quote : q)));
      setShowRejectForm(false);
      setRejectReason("");
      setNotice("Quote draft rejected.");
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "Failed to reject quote."));
    } finally {
      setBusyAction(null);
    }
  }

  async function handleWithdrawQuote(event: FormEvent, quote: QuoteView) {
    event.preventDefault();
    setBusyAction("quote-withdraw");
    setError(null);
    setNotice(null);
    try {
      const updated = await client.withdrawQuote(quote.id, {
        reason: withdrawReason.trim() || null,
        operation_id: makeOperationId(),
      });
      setQuotes((prev) => prev.map((q) => (q.id === updated.id ? updated : q)));
      setShowWithdrawForm(false);
      setWithdrawReason("");
      setNotice("Quote withdrawn.");
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "Failed to withdraw quote."));
    } finally {
      setBusyAction(null);
    }
  }

  // -------------------------------------------------------------------------
  // Invoice, Payment, Void, Refund & Dispute handlers
  // -------------------------------------------------------------------------

  async function handleViewInvoiceDoc(invoice: InvoiceView, format: "json" | "text") {
    setBusyAction(`invoice-doc-${format}`);
    setError(null);
    try {
      if (format === "json") {
        const doc = await client.getInvoiceDocument(invoice.id, "json", "invoice");
        setDocPreview(doc);
        setDocTextPreview(null);
      } else {
        const text = await client.getInvoiceDocument(invoice.id, "text", "invoice");
        setDocTextPreview(text);
        setDocPreview(null);
      }
    } catch (err) {
      setError(errorText(err, "Could not load immutable invoice document."));
    } finally {
      setBusyAction(null);
    }
  }

  async function handleDownloadReceipt(invoice: InvoiceView) {
    setBusyAction("invoice-receipt");
    setError(null);
    setNotice(null);
    try {
      const doc = await client.downloadInvoiceReceipt(invoice.id, "html");
      triggerDownload(doc);
      setNotice(`Receipt prepared for ${invoice.invoice_number}.`);
    } catch (err) {
      setError(errorText(err, "Could not download payment receipt."));
    } finally {
      setBusyAction(null);
    }
  }

  async function handleConfirmPayment(event: FormEvent, invoice: InvoiceView) {
    event.preventDefault();
    setError(null);
    setNotice(null);

    const amountMinor = parseMajorToMinor(payAmountInput);
    if (amountMinor === null || amountMinor <= 0) {
      setError("Enter a valid positive received amount (up to 2 decimal places).");
      return;
    }
    const cleanRef = payReference.trim();
    if (!cleanRef) {
      setError("Enter a payment reference (no card numbers or banking credentials).");
      return;
    }

    setBusyAction("invoice-confirm-payment");
    try {
      const res = await client.confirmInvoicePayment(invoice.id, {
        amount_minor: amountMinor,
        currency: invoice.currency,
        payment_reference: cleanRef,
        operation_id: makeOperationId(),
      });
      setInvoices((prev) => prev.map((inv) => (inv.id === res.invoice.id ? res.invoice : inv)));
      setPayAmountInput("");
      setPayReference("");
      setNotice(
        `Payment confirmed for ${res.invoice.invoice_number} (ID ${res.payment_id}). Work hold released.`,
      );
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "Could not confirm manual payment."));
    } finally {
      setBusyAction(null);
    }
  }

  async function handleVoidInvoice(event: FormEvent, invoice: InvoiceView) {
    event.preventDefault();
    if (!voidReason.trim()) {
      setError("A reason is required to void an invoice.");
      return;
    }
    let dueDays: number | null = null;
    if (voidReissue) {
      dueDays = parseStrictInt(voidNewDueDays);
      if (dueDays === null || dueDays < 1 || dueDays > 365) {
        setError("New due days must be an integer between 1 and 365.");
        return;
      }
    }
    setBusyAction("invoice-void");
    setError(null);
    setNotice(null);
    try {
      const res = await client.voidInvoice(invoice.id, {
        reason: voidReason.trim(),
        reissue: voidReissue,
        new_due_days: voidReissue ? dueDays : null,
        operation_id: makeOperationId(),
      });
      setInvoices((prev) => {
        const updated = prev.map((inv) => (inv.id === res.invoice.id ? res.invoice : inv));
        return res.reissued_invoice ? [res.reissued_invoice, ...updated] : updated;
      });
      if (res.reissued_invoice) {
        setSelectedInvoiceId(res.reissued_invoice.id);
      }
      setShowVoidForm(false);
      setVoidReason("");
      setVoidReissue(false);
      setNotice(
        res.reissued_invoice
          ? `Invoice ${res.invoice.invoice_number} voided and reissued as ${res.reissued_invoice.invoice_number}.`
          : `Invoice ${res.invoice.invoice_number} voided.`,
      );
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "Could not void invoice."));
    } finally {
      setBusyAction(null);
    }
  }

  async function handleRecordRefund(event: FormEvent, invoice: InvoiceView) {
    event.preventDefault();
    setError(null);
    setNotice(null);

    const amountMinor = parseMajorToMinor(refundAmountInput);
    if (amountMinor === null || amountMinor <= 0) {
      setError("Enter a valid positive refund amount (up to 2 decimal places).");
      return;
    }
    if (amountMinor > remainingRefundableMinor) {
      setError(
        `Refund exceeds remaining refundable balance (${formatMinorCurrency(
          remainingRefundableMinor,
          invoice.currency,
        )}).`,
      );
      return;
    }
    if (!refundReference.trim() || !refundReason.trim()) {
      setError("Refund reference and reason are required.");
      return;
    }

    setBusyAction("invoice-refund");
    try {
      const res = await client.createRefund(invoice.id, {
        amount_minor: amountMinor,
        currency: invoice.currency,
        reason: refundReason.trim(),
        reason_code: refundReasonCode,
        refund_reference: refundReference.trim(),
        operation_id: makeOperationId(),
      });
      setInvoices((prev) => prev.map((inv) => (inv.id === res.invoice.id ? res.invoice : inv)));
      setShowRefundForm(false);
      setRefundAmountInput("");
      setRefundReference("");
      setRefundReason("");
      setNotice(
        `Recorded refund of ${formatMinorCurrency(res.refund.amount_minor, res.refund.currency)} on ${res.invoice.invoice_number}.`,
      );
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "Could not record refund."));
    } finally {
      setBusyAction(null);
    }
  }

  async function handleResolveDispute(
    event: FormEvent,
    invoice: InvoiceView,
    disputeId: string,
  ) {
    event.preventDefault();
    const status: ResolveDisputeStatus = disputeStatuses[disputeId] ?? "resolved";
    const note = (disputeNotes[disputeId] ?? "").trim();
    if (!note) {
      setError("Enter a resolution note before updating the dispute.");
      return;
    }
    setBusyAction(`dispute:${disputeId}`);
    setError(null);
    setNotice(null);
    try {
      const res = await client.resolveDispute(invoice.id, disputeId, {
        status,
        resolution_note: note,
        operation_id: makeOperationId(),
      });
      setInvoices((prev) =>
        prev.map((inv) =>
          inv.id === invoice.id
            ? {
                ...inv,
                disputes: inv.disputes.map((d) =>
                  d.id === disputeId
                    ? {
                        ...d,
                        status: res.status,
                        resolution_note: res.resolution_note,
                        resolved_at: res.resolved_at,
                      }
                    : d,
                ),
              }
            : inv,
        ),
      );
      setNotice(`Dispute updated to "${res.status}".`);
      onChanged?.();
    } catch (err) {
      setError(errorText(err, "Could not resolve dispute."));
    } finally {
      setBusyAction(null);
    }
  }

  const openDisputeCount = useMemo(
    () =>
      invoices.reduce(
        (sum, inv) =>
          sum + inv.disputes.filter((d) => d.status === "open" || d.status === "acknowledged").length,
        0,
      ),
    [invoices],
  );

  const busy = busyAction !== null;

  return (
    <section className="bill-console" aria-label="Professional billing console">
      <div className="bill-header">
        <h2>
          <Receipt size={18} aria-hidden="true" />
          Billing
        </h2>
        <div className="bill-subtabs" role="tablist" aria-label="Billing sections">
          <button
            type="button"
            role="tab"
            className="bill-subtab"
            aria-selected={subTab === "settings"}
            onClick={() => setSubTab("settings")}
          >
            <Settings size={14} aria-hidden="true" />
            Settings
          </button>
          <button
            type="button"
            role="tab"
            className="bill-subtab"
            aria-selected={subTab === "quotes"}
            onClick={() => setSubTab("quotes")}
          >
            <FileText size={14} aria-hidden="true" />
            Quotes
            <span className="bill-subtab-count">{quotes.length}</span>
          </button>
          <button
            type="button"
            role="tab"
            className="bill-subtab"
            aria-selected={subTab === "invoices"}
            onClick={() => setSubTab("invoices")}
          >
            <Receipt size={14} aria-hidden="true" />
            Invoices &amp; Payments
            <span className="bill-subtab-count">{invoices.length}</span>
            {openDisputeCount > 0 && (
              <span className="bill-status bill-status--disputed">
                {openDisputeCount} dispute{openDisputeCount === 1 ? "" : "s"}
              </span>
            )}
          </button>
        </div>
      </div>

      <div
        className="bill-banner bill-banner--info"
        role="note"
        data-testid="billing-capabilities-banner"
      >
        <span className="bill-banner-title">
          <Lock size={14} aria-hidden="true" />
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

      {/* =====================================================================
          SETTINGS SUB-TAB
         ===================================================================== */}
      {subTab === "settings" && (
        <div className="bill-pane" role="tabpanel" aria-label="Billing settings">
          <div className="bill-toolbar">
            <div>
              <h3>Billing settings</h3>
              <p className="muted small">
                Billing is off by default. People only approve quotes, confirm payments, or record
                refunds.
              </p>
            </div>
            {selectedAgentId && (
              <button
                type="button"
                className="secondary"
                disabled={settingsLoading}
                onClick={() => void fetchSettings(selectedAgentId)}
              >
                <RefreshCw size={14} aria-hidden="true" />
                Reload
              </button>
            )}
          </div>

          <label className="bill-field">
            Agent profile
            {profiles.length > 0 ? (
              <select
                value={selectedAgentId}
                onChange={(e) => setSelectedAgentId(e.target.value)}
              >
                {profiles.map((p) => (
                  <option key={p.agent_id} value={p.agent_id}>
                    {p.display_name}
                    {p.handle ? ` (@${p.handle})` : ""} — {p.agent_id}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                value={selectedAgentId}
                onChange={(e) => setSelectedAgentId(e.target.value)}
                placeholder="Enter professional agent ID"
              />
            )}
          </label>

          {settingsLoading ? (
            <p className="muted">Loading billing settings…</p>
          ) : (
            <form className="bill-form" onSubmit={(e) => void handleSaveSettings(e)}>
              <label className="bill-checkbox">
                <input
                  type="checkbox"
                  checked={settingsEnabled}
                  onChange={(e) => setSettingsEnabled(e.target.checked)}
                />
                <span>
                  <strong>Enable billing for this agent</strong> (off by default — required before
                  drafting quotes)
                </span>
              </label>

              <div className="bill-form-grid">
                <label className="bill-field">
                  Payment step
                  <select
                    value={settingsPaymentStep}
                    onChange={(e) => setSettingsPaymentStep(e.target.value)}
                  >
                    <option value="manual">Manual payment confirmation</option>
                  </select>
                  <span className="bill-field-hint">
                    Clients pay your practice directly. Recourse records your confirmation only.
                  </span>
                </label>

                <label className="bill-field">
                  Terms version
                  <input
                    type="text"
                    value={settingsTermsVersion}
                    onChange={(e) => setSettingsTermsVersion(e.target.value)}
                    placeholder="v1"
                  />
                </label>
              </div>

              <label className="bill-field">
                Payment instructions
                <textarea
                  rows={3}
                  value={settingsInstructions}
                  onChange={(e) => setSettingsInstructions(e.target.value)}
                  placeholder="How clients should pay your firm directly (never enter card numbers, CVVs, or banking passwords)"
                />
              </label>

              <label className="bill-field">
                Default quote terms
                <textarea
                  rows={3}
                  value={settingsTerms}
                  onChange={(e) => setSettingsTerms(e.target.value)}
                  placeholder="Standard fixed-price terms applied to new quotes"
                />
              </label>

              <label className="bill-field">
                Default cancellation terms
                <textarea
                  rows={2}
                  value={settingsCancelTerms}
                  onChange={(e) => setSettingsCancelTerms(e.target.value)}
                  placeholder="Cancellation and refund policy for quoted work"
                />
              </label>

              <div className="bill-form-grid">
                <label className="bill-field">
                  Default due days (1–365)
                  <input
                    type="text"
                    inputMode="numeric"
                    value={settingsDueDays}
                    onChange={(e) => setSettingsDueDays(e.target.value)}
                  />
                </label>
                <label className="bill-field">
                  Max payment reminders (0–10)
                  <input
                    type="text"
                    inputMode="numeric"
                    value={settingsMaxReminders}
                    onChange={(e) => setSettingsMaxReminders(e.target.value)}
                  />
                </label>
              </div>

              <div className="bill-actions">
                <button
                  type="submit"
                  className="primary"
                  disabled={settingsSaving || !selectedAgentId}
                >
                  {settingsSaving ? "Saving…" : "Save billing settings"}
                </button>
                {settings && (
                  <span className="muted small">Current revision: {settings.revision}</span>
                )}
              </div>
            </form>
          )}
        </div>
      )}

      {/* =====================================================================
          QUOTES SUB-TAB
         ===================================================================== */}
      {subTab === "quotes" && (
        <div className="bill-split" role="tabpanel" aria-label="Firm quotes">
          <div className="bill-pane">
            <div className="bill-toolbar">
              <h3>Quotes</h3>
              <div className="bill-toolbar-controls">
                <select
                  aria-label="Filter quotes by status"
                  value={quoteStatusFilter}
                  onChange={(e) => setQuoteStatusFilter(e.target.value)}
                >
                  <option value="all">All statuses</option>
                  <option value="draft">Draft</option>
                  <option value="awaiting_approval">Awaiting approval</option>
                  <option value="approved">Approved</option>
                  <option value="sent">Sent</option>
                  <option value="accepted">Accepted</option>
                  <option value="declined">Declined</option>
                  <option value="rejected">Rejected</option>
                  <option value="withdrawn">Withdrawn</option>
                  <option value="expired">Expired</option>
                </select>
                <button
                  type="button"
                  className="secondary"
                  disabled={quotesLoading}
                  onClick={() => void fetchQuotes()}
                >
                  <RefreshCw size={14} aria-hidden="true" />
                  Refresh
                </button>
                <button type="button" className="primary" onClick={openCreateQuoteForm}>
                  <Plus size={14} aria-hidden="true" />
                  New quote
                </button>
              </div>
            </div>

            {quotesLoading ? (
              <p className="muted">Loading quotes…</p>
            ) : quotes.length === 0 ? (
              <p className="bill-empty">No quotes match the current filter.</p>
            ) : (
              <ul className="bill-list">
                {quotes.map((quote) => (
                  <li key={quote.id}>
                    <button
                      type="button"
                      className="bill-list-btn"
                      aria-current={
                        quoteFormMode === "closed" && selectedQuoteId === quote.id
                          ? "true"
                          : undefined
                      }
                      onClick={() => {
                        setSelectedQuoteId(quote.id);
                        setQuoteFormMode("closed");
                      }}
                    >
                      <div className="bill-card-head">
                        <span className="bill-card-title">{quote.revision.quoted_work_title}</span>
                        <span className={`bill-status bill-status--${quote.status}`}>
                          {quoteStatusLabel(quote.status)}
                        </span>
                      </div>
                      <div className="bill-meta-row">
                        <span className="bill-amount">
                          {formatMinorCurrency(quote.revision.total_minor, quote.revision.currency)}
                        </span>
                        <span>Rev {quote.current_revision}</span>
                        <span>Matter {quote.matter_id}</span>
                      </div>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="bill-pane">
            {quoteFormMode !== "closed" ? (
              <form className="bill-form" onSubmit={(e) => void handleSubmitQuoteForm(e)}>
                <div className="bill-toolbar">
                  <h3>
                    {quoteFormMode === "create"
                      ? "Draft new fixed-price quote"
                      : `Revise quote (new revision ${(selectedQuote?.current_revision ?? 0) + 1})`}
                  </h3>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setQuoteFormMode("closed")}
                  >
                    Cancel
                  </button>
                </div>

                {quoteFormMode === "create" && (
                  <div className="bill-form-grid">
                    <label className="bill-field">
                      Matter ID
                      <input
                        type="text"
                        required
                        value={qMatterId}
                        onChange={(e) => setQMatterId(e.target.value)}
                        placeholder="Matter ID"
                      />
                    </label>
                    <label className="bill-field">
                      Payee agent
                      {profiles.length > 0 ? (
                        <select
                          value={qPayeeAgentId}
                          onChange={(e) => setQPayeeAgentId(e.target.value)}
                        >
                          {profiles.map((p) => (
                            <option key={p.agent_id} value={p.agent_id}>
                              {p.display_name} ({p.agent_id})
                            </option>
                          ))}
                        </select>
                      ) : (
                        <input
                          type="text"
                          required
                          value={qPayeeAgentId}
                          onChange={(e) => setQPayeeAgentId(e.target.value)}
                          placeholder="Payee agent ID"
                        />
                      )}
                    </label>
                  </div>
                )}

                <label className="bill-field">
                  Quoted work title
                  <input
                    type="text"
                    required
                    value={qTitle}
                    onChange={(e) => setQTitle(e.target.value)}
                    placeholder="e.g. Tenancy deposit letter before action"
                  />
                </label>

                <label className="bill-field">
                  Scope description
                  <textarea
                    rows={3}
                    required
                    value={qDescription}
                    onChange={(e) => setQDescription(e.target.value)}
                    placeholder="Describe the fixed-price work without repeating private matter facts or filenames"
                  />
                </label>

                <div className="bill-form-grid">
                  <label className="bill-field">
                    Inclusions (one per line)
                    <textarea
                      rows={3}
                      value={qInclusions}
                      onChange={(e) => setQInclusions(e.target.value)}
                      placeholder="Review agreement&#10;Draft formal letter"
                    />
                  </label>
                  <label className="bill-field">
                    Exclusions (one per line)
                    <textarea
                      rows={3}
                      value={qExclusions}
                      onChange={(e) => setQExclusions(e.target.value)}
                      placeholder="Court filing fees&#10;Hearing representation"
                    />
                  </label>
                </div>

                <div className="bill-form-grid">
                  <label className="bill-field">
                    Fixed total amount
                    <input
                      type="text"
                      inputMode="decimal"
                      required
                      value={qTotal}
                      onChange={(e) => setQTotal(e.target.value)}
                      placeholder="250.00"
                    />
                    {qTotal.trim() ? (
                      parsedQuoteTotal !== null && parsedQuoteTotal > 0 ? (
                        <span className="bill-field-hint">
                          Exact minor units: {parsedQuoteTotal} (
                          {formatMinorCurrency(parsedQuoteTotal, qCurrency)})
                        </span>
                      ) : (
                        <span className="error">
                          Invalid amount. Enter a positive decimal with up to 2 decimal places.
                        </span>
                      )
                    ) : null}
                  </label>

                  <label className="bill-field">
                    Currency (ISO-4217)
                    <select value={qCurrency} onChange={(e) => setQCurrency(e.target.value)}>
                      {CURRENCY_OPTIONS.map((code) => (
                        <option key={code} value={code}>
                          {code}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

                {/* Tax lines editor */}
                <div className="bill-section">
                  <div className="bill-card-head">
                    <span className="bill-section-title">Tax lines (optional)</span>
                    <button
                      type="button"
                      className="secondary"
                      onClick={() =>
                        setQTaxLines((prev) => [...prev, { label: "", amount: "", rateBps: "" }])
                      }
                    >
                      <Plus size={14} aria-hidden="true" />
                      Add tax line
                    </button>
                  </div>
                  {qTaxLines.map((row, idx) => (
                    <div key={idx} className="bill-tax-editor-row">
                      <label className="bill-field">
                        Label
                        <input
                          type="text"
                          value={row.label}
                          onChange={(e) =>
                            setQTaxLines((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, label: e.target.value } : item,
                              ),
                            )
                          }
                          placeholder="VAT"
                        />
                      </label>
                      <label className="bill-field">
                        Amount
                        <input
                          type="text"
                          inputMode="decimal"
                          value={row.amount}
                          onChange={(e) =>
                            setQTaxLines((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, amount: e.target.value } : item,
                              ),
                            )
                          }
                          placeholder="50.00"
                        />
                      </label>
                      <label className="bill-field">
                        Rate (bps)
                        <input
                          type="text"
                          inputMode="numeric"
                          value={row.rateBps}
                          onChange={(e) =>
                            setQTaxLines((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, rateBps: e.target.value } : item,
                              ),
                            )
                          }
                          placeholder="2000"
                        />
                      </label>
                      <button
                        type="button"
                        className="secondary danger"
                        onClick={() =>
                          setQTaxLines((prev) => prev.filter((_, i) => i !== idx))
                        }
                      >
                        Remove
                      </button>
                    </div>
                  ))}
                </div>

                <div className="bill-banner bill-banner--private">
                  <label className="bill-field">
                    <span className="bill-banner-title">
                      <Lock size={14} aria-hidden="true" />
                      Firm-private internal estimate — hidden from client
                    </span>
                    <input
                      type="text"
                      inputMode="decimal"
                      value={qInternalEstimate}
                      onChange={(e) => setQInternalEstimate(e.target.value)}
                      placeholder="Optional internal cost estimate (e.g. 120.00)"
                    />
                    {qInternalEstimate.trim() && parsedInternalEstimate === null && (
                      <span className="error">
                        Invalid internal estimate. Use a non-negative amount with up to 2 decimal
                        places.
                      </span>
                    )}
                  </label>
                </div>

                <label className="bill-field">
                  Quote terms
                  <textarea
                    rows={3}
                    required
                    value={qTerms}
                    onChange={(e) => setQTerms(e.target.value)}
                    placeholder="Fixed-price billing terms"
                  />
                </label>

                <div className="bill-form-grid">
                  <label className="bill-field">
                    Terms version
                    <input
                      type="text"
                      value={qTermsVersion}
                      onChange={(e) => setQTermsVersion(e.target.value)}
                    />
                  </label>
                  <label className="bill-field">
                    Payment due days (1–365)
                    <input
                      type="text"
                      inputMode="numeric"
                      value={qDueDays}
                      onChange={(e) => setQDueDays(e.target.value)}
                    />
                  </label>
                </div>

                <label className="bill-field">
                  Cancellation terms
                  <textarea
                    rows={2}
                    value={qCancelTerms}
                    onChange={(e) => setQCancelTerms(e.target.value)}
                    placeholder="Optional cancellation terms"
                  />
                </label>

                <label className="bill-field">
                  Quote expires at
                  <input
                    type="datetime-local"
                    required
                    value={qExpiresAt}
                    onChange={(e) => setQExpiresAt(e.target.value)}
                  />
                </label>

                <label className="bill-checkbox">
                  <input
                    type="checkbox"
                    checked={qUsesLegalAgents}
                    onChange={(e) => setQUsesLegalAgents(e.target.checked)}
                  />
                  <span>AI legal agents assist with part of this quoted work</span>
                </label>

                <div className="bill-actions">
                  <button type="submit" className="primary" disabled={busy}>
                    {busyAction === "quote-submit"
                      ? "Saving…"
                      : quoteFormMode === "create"
                        ? "Create quote draft"
                        : "Save new revision"}
                  </button>
                </div>
              </form>
            ) : selectedQuote ? (
              <>
                <div className="bill-card-head">
                  <div>
                    <h3 className="bill-card-title">{selectedQuote.revision.quoted_work_title}</h3>
                    <div className="bill-meta-row">
                      <span>Matter {selectedQuote.matter_id}</span>
                      <span>Revision {selectedQuote.current_revision}</span>
                      <span>Created {formatDateTime(selectedQuote.created_at)}</span>
                    </div>
                  </div>
                  <div className="bill-meta-row">
                    <span className="bill-amount bill-amount--lg">
                      {formatMinorCurrency(
                        selectedQuote.revision.total_minor,
                        selectedQuote.revision.currency,
                      )}
                    </span>
                    <span className={`bill-status bill-status--${selectedQuote.status}`}>
                      {quoteStatusLabel(selectedQuote.status)}
                    </span>
                  </div>
                </div>

                <p className="plain-message">{selectedQuote.revision.quoted_work_description}</p>

                {selectedQuote.revision.internal_estimate_minor != null && (
                  <div className="bill-banner bill-banner--private">
                    <span className="bill-banner-title">
                      <Lock size={14} aria-hidden="true" />
                      Firm-private internal estimate — hidden from client
                    </span>
                    <p className="bill-amount">
                      {formatMinorCurrency(
                        selectedQuote.revision.internal_estimate_minor,
                        selectedQuote.revision.currency,
                      )}
                    </p>
                  </div>
                )}

                <dl className="bill-dl">
                  <div>
                    <dt>Quote hash (rev {selectedQuote.current_revision})</dt>
                    <dd>
                      <code className="bill-hash">{selectedQuote.current_hash}</code>
                    </dd>
                  </div>
                  <div>
                    <dt>Expires</dt>
                    <dd>{formatDateTime(selectedQuote.revision.expires_at)}</dd>
                  </div>
                  <div>
                    <dt>Payment due</dt>
                    <dd>{selectedQuote.revision.payment_due_days} days</dd>
                  </div>
                  <div>
                    <dt>Revisions</dt>
                    <dd>{selectedQuote.revisions?.length ?? selectedQuote.current_revision}</dd>
                  </div>
                </dl>

                {selectedQuote.revision.inclusions.length > 0 && (
                  <div>
                    <div className="bill-section-title">Included</div>
                    <ul className="bill-bullets">
                      {selectedQuote.revision.inclusions.map((item, idx) => (
                        <li key={idx}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {selectedQuote.revision.exclusions.length > 0 && (
                  <div>
                    <div className="bill-section-title">Excluded</div>
                    <ul className="bill-bullets">
                      {selectedQuote.revision.exclusions.map((item, idx) => (
                        <li key={idx}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {selectedQuote.revision.tax_lines.length > 0 && (
                  <table className="bill-tax-table">
                    <thead>
                      <tr>
                        <th>Tax</th>
                        <th>Amount</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedQuote.revision.tax_lines.map((line, idx) => (
                        <tr key={idx}>
                          <td>{line.label}</td>
                          <td>
                            {formatMinorCurrency(
                              line.amount_minor,
                              selectedQuote.revision.currency,
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}

                <div>
                  <div className="bill-section-title">Terms</div>
                  <p className="plain-message small">{selectedQuote.revision.terms}</p>
                </div>

                {selectedQuote.revision.cancellation_terms && (
                  <div>
                    <div className="bill-section-title">Cancellation terms</div>
                    <p className="plain-message small">
                      {selectedQuote.revision.cancellation_terms}
                    </p>
                  </div>
                )}

                {/* Quote approval & lifecycle controls */}
                {!TERMINAL_QUOTE_STATUSES.has(selectedQuote.status) && (
                  <div className="bill-section">
                    <h4 className="bill-section-title">Quote actions</h4>

                    {(selectedQuote.status === "draft" ||
                      selectedQuote.status === "awaiting_approval") && (
                      <label className="bill-checkbox">
                        <input
                          type="checkbox"
                          checked={approveSendImmediately}
                          onChange={(e) => setApproveSendImmediately(e.target.checked)}
                        />
                        <span>Send to client immediately upon approval</span>
                      </label>
                    )}

                    <div className="bill-actions">
                      {(selectedQuote.status === "draft" ||
                        selectedQuote.status === "awaiting_approval") && (
                        <button
                          type="button"
                          className="primary"
                          disabled={busy}
                          onClick={() => void handleApproveQuote(selectedQuote)}
                        >
                          <CheckCircle2 size={15} aria-hidden="true" />
                          {busyAction === "quote-approve"
                            ? "Approving…"
                            : "Approve exact quote"}
                        </button>
                      )}

                      {selectedQuote.status === "approved" && (
                        <button
                          type="button"
                          className="primary"
                          disabled={busy}
                          onClick={() => void handleSendQuote(selectedQuote)}
                        >
                          <Send size={15} aria-hidden="true" />
                          {busyAction === "quote-send" ? "Sending…" : "Send to client"}
                        </button>
                      )}

                      <button
                        type="button"
                        className="secondary"
                        disabled={busy}
                        onClick={() => openReviseQuoteForm(selectedQuote)}
                      >
                        Revise quote
                      </button>

                      {(selectedQuote.status === "draft" ||
                        selectedQuote.status === "awaiting_approval") && (
                        <button
                          type="button"
                          className="secondary danger"
                          disabled={busy}
                          onClick={() => {
                            setShowRejectForm((prev) => !prev);
                            setShowWithdrawForm(false);
                          }}
                        >
                          <XCircle size={15} aria-hidden="true" />
                          Reject
                        </button>
                      )}

                      <button
                        type="button"
                        className="secondary danger"
                        disabled={busy}
                        onClick={() => {
                          setShowWithdrawForm((prev) => !prev);
                          setShowRejectForm(false);
                        }}
                      >
                        <Ban size={15} aria-hidden="true" />
                        Withdraw
                      </button>
                    </div>

                    {showRejectForm && (
                      <form
                        className="bill-form"
                        onSubmit={(e) => void handleRejectQuote(e, selectedQuote)}
                      >
                        <label className="bill-field">
                          Rejection reason
                          <textarea
                            rows={2}
                            required
                            value={rejectReason}
                            onChange={(e) => setRejectReason(e.target.value)}
                            placeholder="Why is this draft rejected?"
                          />
                        </label>
                        <div className="bill-actions">
                          <button type="submit" className="secondary danger" disabled={busy}>
                            Confirm reject
                          </button>
                          <button
                            type="button"
                            className="secondary"
                            onClick={() => setShowRejectForm(false)}
                          >
                            Cancel
                          </button>
                        </div>
                      </form>
                    )}

                    {showWithdrawForm && (
                      <form
                        className="bill-form"
                        onSubmit={(e) => void handleWithdrawQuote(e, selectedQuote)}
                      >
                        <label className="bill-field">
                          Withdrawal reason (optional)
                          <textarea
                            rows={2}
                            value={withdrawReason}
                            onChange={(e) => setWithdrawReason(e.target.value)}
                            placeholder="Optional note for withdrawal"
                          />
                        </label>
                        <div className="bill-actions">
                          <button type="submit" className="secondary danger" disabled={busy}>
                            Confirm withdraw
                          </button>
                          <button
                            type="button"
                            className="secondary"
                            onClick={() => setShowWithdrawForm(false)}
                          >
                            Cancel
                          </button>
                        </div>
                      </form>
                    )}
                  </div>
                )}

                {selectedQuote.approvals && selectedQuote.approvals.length > 0 && (
                  <div className="bill-section">
                    <h4 className="bill-section-title">Approval history</h4>
                    <ul className="bill-list">
                      {selectedQuote.approvals.map((app) => (
                        <li key={app.id} className="bill-dispute-item">
                          <div className="bill-card-head">
                            <strong>
                              {app.decision} (rev {app.revision}) by {app.approver_display_name}
                            </strong>
                            <span className="muted small">{formatDateTime(app.created_at)}</span>
                          </div>
                          {app.reason && <span>{app.reason}</span>}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </>
            ) : (
              <p className="bill-empty">
                Select a quote to inspect or click &ldquo;New quote&rdquo; to draft one.
              </p>
            )}
          </div>
        </div>
      )}

      {/* =====================================================================
          INVOICES & PAYMENTS SUB-TAB
         ===================================================================== */}
      {subTab === "invoices" && (
        <div className="bill-split" role="tabpanel" aria-label="Invoices and payments">
          <div className="bill-pane">
            <div className="bill-toolbar">
              <h3>Invoices</h3>
              <div className="bill-toolbar-controls">
                <select
                  aria-label="Filter invoices by status"
                  value={invoiceStatusFilter}
                  onChange={(e) => setInvoiceStatusFilter(e.target.value)}
                >
                  <option value="all">All statuses</option>
                  <option value="issued">Issued (unpaid)</option>
                  <option value="paid">Paid</option>
                  <option value="partly_refunded">Partly refunded</option>
                  <option value="refunded">Refunded</option>
                  <option value="void">Voided</option>
                </select>
                <button
                  type="button"
                  className="secondary"
                  disabled={invoicesLoading}
                  onClick={() => void fetchInvoices()}
                >
                  <RefreshCw size={14} aria-hidden="true" />
                  Refresh
                </button>
              </div>
            </div>

            {invoicesLoading ? (
              <p className="muted">Loading invoices…</p>
            ) : invoices.length === 0 ? (
              <p className="bill-empty">No invoices match the current filter.</p>
            ) : (
              <ul className="bill-list">
                {invoices.map((inv) => {
                  const hasActiveDispute = inv.disputes.some(
                    (d) => d.status === "open" || d.status === "acknowledged",
                  );
                  return (
                    <li key={inv.id}>
                      <button
                        type="button"
                        className="bill-list-btn"
                        aria-current={selectedInvoiceId === inv.id ? "true" : undefined}
                        onClick={() => setSelectedInvoiceId(inv.id)}
                      >
                        <div className="bill-card-head">
                          <span className="bill-card-title">{inv.invoice_number}</span>
                          <div className="bill-meta-row">
                            <span className={`bill-status bill-status--${inv.status}`}>
                              {invoiceStatusLabel(inv.status)}
                            </span>
                            {hasActiveDispute && (
                              <span className="bill-status bill-status--disputed">Disputed</span>
                            )}
                          </div>
                        </div>
                        <span className="muted small">{inv.quoted_work_title}</span>
                        <div className="bill-meta-row">
                          <span className="bill-amount">
                            {formatMinorCurrency(inv.total_minor, inv.currency)}
                          </span>
                          <span>Payer: {inv.payer_display_name}</span>
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="bill-pane">
            {selectedInvoice ? (
              <>
                <div className="bill-card-head">
                  <div>
                    <h3 className="bill-card-title">
                      {selectedInvoice.invoice_number} — {selectedInvoice.quoted_work_title}
                    </h3>
                    <div className="bill-meta-row">
                      <span>Payer: {selectedInvoice.payer_display_name}</span>
                      <span>Matter {selectedInvoice.matter_id}</span>
                      <span>Quote rev {selectedInvoice.quote_revision}</span>
                    </div>
                  </div>
                  <div className="bill-meta-row">
                    <span className="bill-amount bill-amount--lg">
                      {formatMinorCurrency(selectedInvoice.total_minor, selectedInvoice.currency)}
                    </span>
                    <span className={`bill-status bill-status--${selectedInvoice.status}`}>
                      {invoiceStatusLabel(selectedInvoice.status)}
                    </span>
                    <span
                      className={`bill-status bill-status--${selectedInvoice.work_hold_state}`}
                    >
                      Work: {selectedInvoice.work_hold_state}
                    </span>
                  </div>
                </div>

                <dl className="bill-dl">
                  <div>
                    <dt>Issued</dt>
                    <dd>{formatDateTime(selectedInvoice.issued_at)}</dd>
                  </div>
                  <div>
                    <dt>Due</dt>
                    <dd>{formatDateTime(selectedInvoice.due_at)}</dd>
                  </div>
                  <div>
                    <dt>Paid</dt>
                    <dd>{formatDateTime(selectedInvoice.paid_at)}</dd>
                  </div>
                  <div>
                    <dt>Refunded</dt>
                    <dd className="bill-amount">
                      {formatMinorCurrency(
                        selectedInvoice.refunded_total_minor,
                        selectedInvoice.currency,
                      )}
                    </dd>
                  </div>
                </dl>

                <div className="bill-actions">
                  <button
                    type="button"
                    className="secondary"
                    disabled={busy}
                    onClick={() => void handleViewInvoiceDoc(selectedInvoice, "json")}
                  >
                    <FileText size={14} aria-hidden="true" />
                    View immutable invoice document
                  </button>
                  <button
                    type="button"
                    className="secondary"
                    disabled={busy}
                    onClick={() => void handleViewInvoiceDoc(selectedInvoice, "text")}
                  >
                    Plain text view
                  </button>
                  {selectedInvoice.payment !== null &&
                    (selectedInvoice.status === "paid" ||
                      selectedInvoice.status === "partly_refunded" ||
                      selectedInvoice.status === "refunded") && (
                      <button
                        type="button"
                        className="secondary"
                        disabled={busy}
                        onClick={() => void handleDownloadReceipt(selectedInvoice)}
                      >
                        <Download size={14} aria-hidden="true" />
                        Download receipt
                      </button>
                    )}
                </div>

                {docPreview && (
                  <div className="bill-doc-preview">
                    <div className="bill-card-head">
                      <strong>
                        Immutable invoice {docPreview.invoice_number} ({docPreview.formatted_total})
                      </strong>
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => setDocPreview(null)}
                      >
                        Close
                      </button>
                    </div>
                    <p className="plain-message">{docPreview.quoted_work_summary}</p>
                    <code className="bill-hash">Quote hash: {docPreview.quote_hash}</code>
                  </div>
                )}

                {docTextPreview && (
                  <div className="bill-doc-preview">
                    <div className="bill-card-head">
                      <strong>Immutable invoice text</strong>
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => setDocTextPreview(null)}
                      >
                        Close
                      </button>
                    </div>
                    <pre className="bill-doc-pre">{docTextPreview}</pre>
                  </div>
                )}

                {selectedInvoice.payment && (
                  <div className="bill-banner bill-banner--success">
                    <span className="bill-banner-title">Payment confirmed</span>
                    <p>
                      {formatMinorCurrency(
                        selectedInvoice.payment.amount_minor,
                        selectedInvoice.payment.currency,
                      )}{" "}
                      · Ref: <code>{selectedInvoice.payment.payment_reference}</code> · Recorded by{" "}
                      {selectedInvoice.payment.recorded_by_display_name} on{" "}
                      {formatDateTime(selectedInvoice.payment.recorded_at)}
                    </p>
                  </div>
                )}

                {/* Confirm Manual Payment form (for issued / unpaid invoices) */}
                {selectedInvoice.status === "issued" && (
                  <div className="bill-section">
                    <h4 className="bill-section-title">Confirm Manual Payment</h4>
                    <form
                      className="bill-form"
                      onSubmit={(e) => void handleConfirmPayment(e, selectedInvoice)}
                    >
                      <p className="muted small">
                        Expected invoice total:{" "}
                        <strong>
                          {formatMinorCurrency(
                            selectedInvoice.total_minor,
                            selectedInvoice.currency,
                          )}
                        </strong>{" "}
                        ({selectedInvoice.currency}). Only an exact match releases the work hold.
                      </p>

                      <div className="bill-form-grid">
                        <label className="bill-field">
                          Received amount ({selectedInvoice.currency})
                          <input
                            type="text"
                            inputMode="decimal"
                            required
                            value={payAmountInput}
                            onChange={(e) => setPayAmountInput(e.target.value)}
                            placeholder={formatMinorForInput(selectedInvoice.total_minor)}
                          />
                        </label>
                        <label className="bill-field">
                          Payment date
                          <input
                            type="date"
                            value={payDate}
                            onChange={(e) => setPayDate(e.target.value)}
                          />
                        </label>
                      </div>

                      <label className="bill-field">
                        Payment reference
                        <input
                          type="text"
                          required
                          value={payReference}
                          onChange={(e) => setPayReference(e.target.value)}
                          placeholder="e.g. BACS-2026-0042 (no card numbers or banking secrets)"
                        />
                      </label>

                      {payAmountInput.trim() && parsedPaymentMinor === null && (
                        <div className="error" role="alert">
                          Invalid received amount. Use up to 2 decimal places (no negative values).
                        </div>
                      )}

                      {paymentDelta && (
                        <div
                          className={`bill-delta bill-delta--${paymentDelta.kind}`}
                          role="status"
                        >
                          {paymentDelta.kind === "exact" && (
                            <>
                              Exact match:{" "}
                              {formatMinorCurrency(
                                selectedInvoice.total_minor,
                                selectedInvoice.currency,
                              )}{" "}
                              matches the invoice total.
                            </>
                          )}
                          {paymentDelta.kind === "underpaid" && (
                            <>
                              <AlertTriangle size={14} aria-hidden="true" /> Underpaid by{" "}
                              <strong>
                                {formatMinorCurrency(
                                  paymentDelta.diffMinor,
                                  selectedInvoice.currency,
                                )}
                              </strong>
                              . Confirming a mismatched amount will be refused and logged.
                            </>
                          )}
                          {paymentDelta.kind === "overpaid" && (
                            <>
                              <AlertTriangle size={14} aria-hidden="true" /> Overpaid by{" "}
                              <strong>
                                {formatMinorCurrency(
                                  paymentDelta.diffMinor,
                                  selectedInvoice.currency,
                                )}
                              </strong>
                              . Confirming a mismatched amount will be refused and logged.
                            </>
                          )}
                        </div>
                      )}

                      <div className="bill-actions">
                        <button type="submit" className="primary" disabled={busy}>
                          <CheckCircle2 size={15} aria-hidden="true" />
                          {busyAction === "invoice-confirm-payment"
                            ? "Confirming…"
                            : "Confirm manual payment"}
                        </button>
                        <button
                          type="button"
                          className="secondary danger"
                          disabled={busy}
                          onClick={() => setShowVoidForm((prev) => !prev)}
                        >
                          <Ban size={14} aria-hidden="true" />
                          Void unpaid invoice
                        </button>
                      </div>
                    </form>

                    {showVoidForm && (
                      <form
                        className="bill-form"
                        onSubmit={(e) => void handleVoidInvoice(e, selectedInvoice)}
                      >
                        <label className="bill-field">
                          Void reason
                          <textarea
                            rows={2}
                            required
                            value={voidReason}
                            onChange={(e) => setVoidReason(e.target.value)}
                            placeholder="Explain why this unpaid invoice is being voided"
                          />
                        </label>
                        <label className="bill-checkbox">
                          <input
                            type="checkbox"
                            checked={voidReissue}
                            onChange={(e) => setVoidReissue(e.target.checked)}
                          />
                          <span>Immediately reissue replacement invoice</span>
                        </label>
                        {voidReissue && (
                          <label className="bill-field">
                            New due days (1–365)
                            <input
                              type="text"
                              inputMode="numeric"
                              value={voidNewDueDays}
                              onChange={(e) => setVoidNewDueDays(e.target.value)}
                            />
                          </label>
                        )}
                        <div className="bill-actions">
                          <button type="submit" className="secondary danger" disabled={busy}>
                            Confirm void invoice
                          </button>
                          <button
                            type="button"
                            className="secondary"
                            onClick={() => setShowVoidForm(false)}
                          >
                            Cancel
                          </button>
                        </div>
                      </form>
                    )}
                  </div>
                )}

                {/* Record Refund section (for paid or partly_refunded invoices) */}
                {(selectedInvoice.status === "paid" ||
                  selectedInvoice.status === "partly_refunded") && (
                  <div className="bill-section">
                    <div className="bill-card-head">
                      <h4 className="bill-section-title">Refunds</h4>
                      <button
                        type="button"
                        className="secondary"
                        disabled={busy}
                        onClick={() => setShowRefundForm((prev) => !prev)}
                      >
                        <RotateCcw size={14} aria-hidden="true" />
                        Record refund
                      </button>
                    </div>
                    <p className="muted small">
                      Remaining refundable balance:{" "}
                      <strong>
                        {formatMinorCurrency(remainingRefundableMinor, selectedInvoice.currency)}
                      </strong>
                    </p>

                    {showRefundForm && (
                      <form
                        className="bill-form"
                        onSubmit={(e) => void handleRecordRefund(e, selectedInvoice)}
                      >
                        <div className="bill-form-grid">
                          <label className="bill-field">
                            Refund amount ({selectedInvoice.currency})
                            <input
                              type="text"
                              inputMode="decimal"
                              required
                              value={refundAmountInput}
                              onChange={(e) => setRefundAmountInput(e.target.value)}
                              placeholder={formatMinorForInput(remainingRefundableMinor)}
                            />
                            {refundAmountInput.trim() && parsedRefundMinor === null && (
                              <span className="error">Invalid refund amount.</span>
                            )}
                          </label>
                          <label className="bill-field">
                            Reason code
                            <select
                              value={refundReasonCode}
                              onChange={(e) => setRefundReasonCode(e.target.value)}
                            >
                              {REFUND_REASON_CODES.map((opt) => (
                                <option key={opt.value} value={opt.value}>
                                  {opt.label}
                                </option>
                              ))}
                            </select>
                          </label>
                        </div>
                        <label className="bill-field">
                          Refund reference
                          <input
                            type="text"
                            required
                            value={refundReference}
                            onChange={(e) => setRefundReference(e.target.value)}
                            placeholder="e.g. REFUND-2026-001"
                          />
                        </label>
                        <label className="bill-field">
                          Refund reason
                          <textarea
                            rows={2}
                            required
                            value={refundReason}
                            onChange={(e) => setRefundReason(e.target.value)}
                            placeholder="Reason for recording this refund"
                          />
                        </label>
                        <div className="bill-actions">
                          <button type="submit" className="primary" disabled={busy}>
                            Submit refund
                          </button>
                          <button
                            type="button"
                            className="secondary"
                            onClick={() => setShowRefundForm(false)}
                          >
                            Cancel
                          </button>
                        </div>
                      </form>
                    )}

                    {selectedInvoice.refunds.length > 0 && (
                      <div className="bill-list">
                        {selectedInvoice.refunds.map((ref) => (
                          <div key={ref.id} className="bill-refund-item">
                            <div className="bill-card-head">
                              <strong>
                                {formatMinorCurrency(ref.amount_minor, ref.currency)} (
                                {ref.refund_reference})
                              </strong>
                              <span className="muted small">
                                {formatDateTime(ref.recorded_at)}
                              </span>
                            </div>
                            <span>{ref.reason}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Disputes & Resolution section */}
                <div className="bill-section">
                  <h4 className="bill-section-title">
                    Disputes ({selectedInvoice.disputes.length})
                  </h4>
                  {selectedInvoice.disputes.length === 0 ? (
                    <p className="muted small">No billing disputes recorded on this invoice.</p>
                  ) : (
                    <div className="bill-list">
                      {selectedInvoice.disputes.map((dispute) => {
                        const actionable =
                          dispute.status === "open" || dispute.status === "acknowledged";
                        const targetStatus = disputeStatuses[dispute.id] ?? "resolved";
                        const noteValue = disputeNotes[dispute.id] ?? "";
                        return (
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
                                Resolution: {dispute.resolution_note} (
                                {formatDateTime(dispute.resolved_at)})
                              </p>
                            )}
                            {actionable && (
                              <form
                                className="bill-form"
                                onSubmit={(e) =>
                                  void handleResolveDispute(e, selectedInvoice, dispute.id)
                                }
                              >
                                <div className="bill-form-grid">
                                  <label className="bill-field">
                                    Resolution status
                                    <select
                                      value={targetStatus}
                                      onChange={(e) =>
                                        setDisputeStatuses((prev) => ({
                                          ...prev,
                                          [dispute.id]: e.target.value as ResolveDisputeStatus,
                                        }))
                                      }
                                    >
                                      <option value="acknowledged">Acknowledged</option>
                                      <option value="resolved">Resolved</option>
                                      <option value="closed">Closed</option>
                                    </select>
                                  </label>
                                  <label className="bill-field">
                                    Resolution note
                                    <input
                                      type="text"
                                      required
                                      value={noteValue}
                                      onChange={(e) =>
                                        setDisputeNotes((prev) => ({
                                          ...prev,
                                          [dispute.id]: e.target.value,
                                        }))
                                      }
                                      placeholder="Document the resolution"
                                    />
                                  </label>
                                </div>
                                <div className="bill-actions">
                                  <button type="submit" className="primary" disabled={busy}>
                                    {busyAction === `dispute:${dispute.id}`
                                      ? "Updating…"
                                      : "Resolve dispute"}
                                  </button>
                                </div>
                              </form>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </>
            ) : (
              <p className="bill-empty">Select an invoice to view details and record actions.</p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
