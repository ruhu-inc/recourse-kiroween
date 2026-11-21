import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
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
  XCircle,
} from "lucide-react";
import { api, type Profile } from "../lib/api";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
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
  type DisputeStatus,
  type DownloadedBillingDocument,
  type InvoiceDocumentPayload,
  type InvoiceStatus,
  type InvoiceView,
  type QuoteStatus,
  type QuoteView,
  type ResolveDisputeStatus,
  type ReviseQuoteBody,
  type TaxLine,
  type WorkHoldState,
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

// Status pills: the tone carries meaning (see the "Status pill" rules in
// docs/design-system.md), the label stays in plain sentence case.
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

function isOverdue(invoice: InvoiceView): boolean {
  if (invoice.status !== "issued") return false;
  const due = new Date(invoice.due_at).getTime();
  return Number.isFinite(due) && due < Date.now();
}

function invoiceStatusMeta(invoice: InvoiceView): { label: string; tone: PillTone } {
  const status: InvoiceStatus = invoice.status;
  switch (status) {
    case "issued":
      return isOverdue(invoice)
        ? { label: "Overdue", tone: "danger" }
        : { label: "Awaiting payment", tone: "warning" };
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

function workHoldMeta(state: WorkHoldState): { label: string; tone: PillTone } {
  switch (state) {
    case "held":
      return { label: "Work on hold", tone: "warning" };
    case "released":
      return { label: "Work released", tone: "success" };
    case "stopped":
      return { label: "Work stopped", tone: "danger" };
    default:
      return { label: "Hold expired", tone: "neutral" };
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

function sentenceCase(raw: string): string {
  const words = raw.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1).toLowerCase() : raw;
}

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

function formatRateBps(bps: number): string {
  if (!Number.isSafeInteger(bps) || bps < 0) return "";
  const whole = Math.trunc(bps / 100);
  const rem = bps % 100;
  if (rem === 0) return `${whole}%`;
  const frac = String(rem).padStart(2, "0").replace(/0+$/, "");
  return `${whole}.${frac}%`;
}

function quoteNextStep(status: QuoteStatus): string {
  switch (status) {
    case "draft":
    case "awaiting_approval":
      return "Check the price, scope and terms. Approving locks this exact version; the client only sees it once it is sent.";
    case "approved":
      return "Approved and ready to send to the client.";
    case "sent":
      return "Waiting for the client. A revision creates a new version that needs your approval again.";
    default:
      return "";
  }
}

const BILLING_SECTIONS: { id: BillingSubTab; label: string; short?: string }[] = [
  { id: "quotes", label: "Quotes" },
  { id: "invoices", label: "Invoices", short: " & payments" },
  { id: "settings", label: "Settings" },
];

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
  const baseId = useId();
  const sectionRefs = useRef<Partial<Record<BillingSubTab, HTMLButtonElement | null>>>({});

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
      setError("Payment due must be a whole number of days between 1 and 365.");
      return;
    }
    const maxReminders = parseStrictInt(settingsMaxReminders);
    if (maxReminders === null || maxReminders < 0 || maxReminders > 10) {
      setError("Payment reminders must be a whole number between 0 and 10.");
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
          ? "Billing settings saved. Billing is on."
          : "Billing settings saved. Billing is off.",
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
          setError(`Tax rate for "${row.label.trim()}" must be a whole number of basis points from 0 to 10000.`);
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
      setError("Payment due must be a whole number of days between 1 and 365.");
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
          setError("Add the matter reference and choose who is paid.");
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
        setNotice(`Draft quote "${created.revision.quoted_work_title}" created. Approve it when it is ready to send.`);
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
        setNotice("Quote revised. Approve the new version before it is sent.");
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
          ? "Quote approved and sent to the client."
          : "Quote approved. Send it to the client when you are ready.",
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
      setNotice("Quote sent to the client.");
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
      setError(errorText(err, "Could not load the invoice record."));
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
        `Payment confirmed for ${res.invoice.invoice_number}. The work hold is released.`,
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
        setError("New payment due must be a whole number of days between 1 and 365.");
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
      setNotice(`Dispute marked as ${disputeMeta(res.status).label.toLowerCase()}.`);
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

  const sectionCounts: Partial<Record<BillingSubTab, number>> = {
    quotes: quotes.length,
    invoices: invoices.length,
  };

  function selectSection(id: BillingSubTab) {
    setSubTab(id);
  }

  // WAI-ARIA tabs keyboard model: arrows, Home and End move between sections.
  function handleSectionKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const last = BILLING_SECTIONS.length - 1;
    const next =
      event.key === "ArrowRight"
        ? index === last ? 0 : index + 1
        : event.key === "ArrowLeft"
          ? index === 0 ? last : index - 1
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? last
              : null;
    if (next === null) return;
    event.preventDefault();
    const id = BILLING_SECTIONS[next].id;
    selectSection(id);
    sectionRefs.current[id]?.focus();
  }

  const tabId = (id: BillingSubTab) => `${baseId}-section-${id}`;
  const panelId = (id: BillingSubTab) => `${baseId}-panel-${id}`;

  return (
    <section className="bill-console" aria-label="Professional billing console">
      <div className="bill-head">
        <div className="bill-head-text">
          <h2>Billing</h2>
          <p className="muted">
            Send fixed-price quotes, record payments clients make to you directly, and keep
            invoices in order.
          </p>
        </div>
        <div className="bill-seg" role="tablist" aria-label="Billing sections">
          {BILLING_SECTIONS.map((section, index) => {
            const active = subTab === section.id;
            const count = sectionCounts[section.id];
            return (
              <button
                key={section.id}
                ref={(el) => {
                  sectionRefs.current[section.id] = el;
                }}
                type="button"
                role="tab"
                id={tabId(section.id)}
                className="bill-seg-btn"
                aria-selected={active}
                aria-controls={panelId(section.id)}
                tabIndex={active ? 0 : -1}
                onClick={() => selectSection(section.id)}
                onKeyDown={(e) => handleSectionKey(e, index)}
              >
                <span>
                  {section.label}
                  {section.short && <span className="bill-seg-long">{section.short}</span>}
                </span>
                {count !== undefined && (
                  <span className="bill-seg-count num" aria-label={`${count} total`}>
                    {count}
                  </span>
                )}
                {section.id === "invoices" && openDisputeCount > 0 && (
                  <span className="pill pill--danger">
                    {openDisputeCount} dispute{openDisputeCount === 1 ? "" : "s"}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      <p className="bill-capabilities" role="note" data-testid="billing-capabilities-banner">
        <Lock size={14} aria-hidden="true" />
        <span>{formatBillingCapabilitiesBanner(capabilities)}</span>
      </p>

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

      {/* =====================================================================
          QUOTES
         ===================================================================== */}
      {subTab === "quotes" && (
        <div
          className="bill-split"
          role="tabpanel"
          id={panelId("quotes")}
          aria-labelledby={tabId("quotes")}
        >
          <div className="bill-pane bill-pane--list">
            <div className="bill-pane-head">
              <h3>Quotes</h3>
              <button
                type="button"
                className="icon-btn"
                aria-label="Refresh quotes"
                title="Refresh quotes"
                disabled={quotesLoading}
                onClick={() => void fetchQuotes()}
              >
                <RefreshCw size={16} aria-hidden="true" />
              </button>
            </div>
            <div className="bill-toolbar">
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
              <button type="button" className="primary" onClick={openCreateQuoteForm}>
                <Plus size={16} aria-hidden="true" />
                New quote
              </button>
            </div>

            {quotesLoading ? (
              <Skeleton label="Loading quotes" variant="cards" count={2} />
            ) : quotes.length === 0 ? (
              <EmptyState
                icon={<FileText size={22} />}
                title={quoteStatusFilter === "all" ? "No quotes yet" : "No quotes with this status"}
              >
                {quoteStatusFilter === "all"
                  ? "Quotes you draft appear here. Each one needs your approval before the client sees it."
                  : "Choose another status to see more quotes."}
              </EmptyState>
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
                      <span className="bill-row">
                        <span className="bill-row-title">{quote.revision.quoted_work_title}</span>
                        <span className="bill-amount num">
                          {formatMinorCurrency(quote.revision.total_minor, quote.revision.currency)}
                        </span>
                      </span>
                      <span className="bill-row bill-row--meta">
                        <span className={pillClass(quoteStatusTone(quote.status))}>
                          {quoteStatusLabel(quote.status)}
                        </span>
                        <span>
                          {quote.current_revision > 1 ? `Revised · ` : ""}
                          Created {formatDate(quote.created_at)}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="bill-pane bill-pane--detail">
            {quoteFormMode !== "closed" ? (
              <form className="bill-form" onSubmit={(e) => void handleSubmitQuoteForm(e)}>
                <div className="bill-pane-head">
                  <div>
                    <h3>
                      {quoteFormMode === "create" ? "New fixed-price quote" : "Revise quote"}
                    </h3>
                    <p className="muted small">
                      {quoteFormMode === "create"
                        ? "Saved as a draft. Nothing reaches the client until you approve and send it."
                        : "Saving creates a new version. It needs your approval again before the client sees it."}
                    </p>
                  </div>
                  <button
                    type="button"
                    className="link-btn"
                    onClick={() => setQuoteFormMode("closed")}
                  >
                    Cancel
                  </button>
                </div>

                <fieldset className="bill-group">
                  <legend>The work</legend>
                  {quoteFormMode === "create" && (
                    <div className="bill-form-grid">
                      <label className="field-label bill-field">
                        Matter reference
                        <input
                          type="text"
                          required
                          value={qMatterId}
                          onChange={(e) => setQMatterId(e.target.value)}
                          placeholder="Matter ID"
                          aria-describedby={`${baseId}-matter-hint`}
                        />
                        <span className="bill-field-hint" id={`${baseId}-matter-hint`}>
                          Shown under Technical details on the matter.
                        </span>
                      </label>
                      <label className="field-label bill-field">
                        Paid to
                        {profiles.length > 0 ? (
                          <select
                            value={qPayeeAgentId}
                            onChange={(e) => setQPayeeAgentId(e.target.value)}
                          >
                            {profiles.map((p) => (
                              <option key={p.agent_id} value={p.agent_id}>
                                {p.display_name}
                                {p.handle ? ` (@${p.handle})` : ""}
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

                  <label className="field-label bill-field">
                    Title
                    <input
                      type="text"
                      required
                      value={qTitle}
                      onChange={(e) => setQTitle(e.target.value)}
                      placeholder="e.g. Tenancy deposit letter before action"
                    />
                  </label>

                  <label className="field-label bill-field">
                    What the work covers
                    <textarea
                      rows={3}
                      required
                      value={qDescription}
                      onChange={(e) => setQDescription(e.target.value)}
                      placeholder="Describe the fixed-price work without repeating private matter facts or filenames"
                    />
                  </label>

                  <div className="bill-form-grid">
                    <label className="field-label bill-field">
                      Included
                      <textarea
                        rows={3}
                        value={qInclusions}
                        onChange={(e) => setQInclusions(e.target.value)}
                        placeholder="Review agreement&#10;Draft formal letter"
                      />
                      <span className="bill-field-hint">One item per line.</span>
                    </label>
                    <label className="field-label bill-field">
                      Not included
                      <textarea
                        rows={3}
                        value={qExclusions}
                        onChange={(e) => setQExclusions(e.target.value)}
                        placeholder="Court filing fees&#10;Hearing representation"
                      />
                      <span className="bill-field-hint">One item per line.</span>
                    </label>
                  </div>
                </fieldset>

                <fieldset className="bill-group">
                  <legend>Price</legend>
                  <div className="bill-form-grid">
                    <label className="field-label bill-field">
                      Fixed price
                      <input
                        type="text"
                        inputMode="decimal"
                        required
                        value={qTotal}
                        onChange={(e) => setQTotal(e.target.value)}
                        placeholder="250.00"
                        className="num"
                      />
                      {qTotal.trim() ? (
                        parsedQuoteTotal !== null && parsedQuoteTotal > 0 ? (
                          <span className="bill-field-hint">
                            The client sees{" "}
                            <span className="num">
                              {formatMinorCurrency(parsedQuoteTotal, qCurrency)}
                            </span>
                            .
                          </span>
                        ) : (
                          <span className="bill-field-error">
                            Enter a positive amount with up to 2 decimal places.
                          </span>
                        )
                      ) : null}
                    </label>

                    <label className="field-label bill-field">
                      Currency
                      <select value={qCurrency} onChange={(e) => setQCurrency(e.target.value)}>
                        {CURRENCY_OPTIONS.map((code) => (
                          <option key={code} value={code}>
                            {code}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>

                  <div className="bill-subgroup">
                    <div className="bill-subgroup-head">
                      <span className="bill-label">Tax lines (optional)</span>
                      <button
                        type="button"
                        className="link-btn"
                        onClick={() =>
                          setQTaxLines((prev) => [...prev, { label: "", amount: "", rateBps: "" }])
                        }
                      >
                        <Plus size={14} aria-hidden="true" />
                        Add tax line
                      </button>
                    </div>
                    {qTaxLines.length > 0 && (
                      <span className="bill-field-hint">
                        Rates are in basis points: 2000 is 20%.
                      </span>
                    )}
                    {qTaxLines.map((row, idx) => (
                      <div key={idx} className="bill-tax-editor-row">
                        <label className="field-label bill-field">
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
                        <label className="field-label bill-field">
                          Amount
                          <input
                            type="text"
                            inputMode="decimal"
                            className="num"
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
                        <label className="field-label bill-field">
                          Rate
                          <input
                            type="text"
                            inputMode="numeric"
                            className="num"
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
                          aria-label={`Remove tax line ${idx + 1}`}
                          onClick={() =>
                            setQTaxLines((prev) => prev.filter((_, i) => i !== idx))
                          }
                        >
                          Remove
                        </button>
                      </div>
                    ))}
                  </div>

                  <div className="bill-note bill-note--private">
                    <label className="field-label bill-field">
                      <span className="bill-note-title">
                        <Lock size={14} aria-hidden="true" />
                        Firm-private internal estimate — hidden from client
                      </span>
                      <input
                        type="text"
                        inputMode="decimal"
                        className="num"
                        value={qInternalEstimate}
                        onChange={(e) => setQInternalEstimate(e.target.value)}
                        placeholder="Optional internal cost estimate (e.g. 120.00)"
                      />
                      {qInternalEstimate.trim() && parsedInternalEstimate === null && (
                        <span className="bill-field-error">
                          Use a non-negative amount with up to 2 decimal places.
                        </span>
                      )}
                    </label>
                  </div>
                </fieldset>

                <fieldset className="bill-group">
                  <legend>Terms</legend>
                  <label className="field-label bill-field">
                    Quote terms
                    <textarea
                      rows={3}
                      required
                      value={qTerms}
                      onChange={(e) => setQTerms(e.target.value)}
                      placeholder="Fixed-price billing terms"
                    />
                  </label>

                  <label className="field-label bill-field">
                    Cancellation terms (optional)
                    <textarea
                      rows={2}
                      value={qCancelTerms}
                      onChange={(e) => setQCancelTerms(e.target.value)}
                      placeholder="Optional cancellation terms"
                    />
                  </label>

                  <div className="bill-form-grid bill-form-grid--3">
                    <label className="field-label bill-field">
                      Payment due
                      <input
                        type="text"
                        inputMode="numeric"
                        className="num"
                        value={qDueDays}
                        onChange={(e) => setQDueDays(e.target.value)}
                      />
                      <span className="bill-field-hint">Days after the invoice, 1 to 365.</span>
                    </label>
                    <label className="field-label bill-field">
                      Quote expires
                      <input
                        type="datetime-local"
                        required
                        value={qExpiresAt}
                        onChange={(e) => setQExpiresAt(e.target.value)}
                      />
                    </label>
                    <label className="field-label bill-field">
                      Terms version
                      <input
                        type="text"
                        value={qTermsVersion}
                        onChange={(e) => setQTermsVersion(e.target.value)}
                      />
                    </label>
                  </div>

                  <label className="bill-checkbox">
                    <input
                      type="checkbox"
                      checked={qUsesLegalAgents}
                      onChange={(e) => setQUsesLegalAgents(e.target.checked)}
                    />
                    <span>
                      AI legal agents assist with part of this work
                      <span className="bill-field-hint">
                        The client is told before they accept.
                      </span>
                    </span>
                  </label>
                </fieldset>

                <div className="bill-actions">
                  <button type="submit" className="primary" disabled={busy}>
                    {busyAction === "quote-submit"
                      ? "Saving…"
                      : quoteFormMode === "create"
                        ? "Create quote draft"
                        : "Save new revision"}
                  </button>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setQuoteFormMode("closed")}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            ) : selectedQuote ? (
              <>
                <div className="bill-detail-head">
                  <div className="bill-detail-heading">
                    <h3>{selectedQuote.revision.quoted_work_title}</h3>
                    <p className="bill-detail-sub">
                      {selectedQuote.payee_display_name} · Created{" "}
                      {formatDate(selectedQuote.created_at)}
                    </p>
                  </div>
                  <div className="bill-detail-total">
                    <span className="bill-amount bill-amount--lg num">
                      {formatMinorCurrency(
                        selectedQuote.revision.total_minor,
                        selectedQuote.revision.currency,
                      )}
                    </span>
                    <span className={pillClass(quoteStatusTone(selectedQuote.status))}>
                      {quoteStatusLabel(selectedQuote.status)}
                    </span>
                  </div>
                </div>

                <dl className="bill-facts">
                  <div>
                    <dt>Expires</dt>
                    <dd>{formatDateTime(selectedQuote.revision.expires_at)}</dd>
                  </div>
                  <div>
                    <dt>Payment due</dt>
                    <dd>{selectedQuote.revision.payment_due_days} days after invoice</dd>
                  </div>
                  {selectedQuote.revision.uses_legal_agents && (
                    <div>
                      <dt>AI assistance</dt>
                      <dd>Disclosed to the client</dd>
                    </div>
                  )}
                </dl>

                <p className="bill-prose plain-message">
                  {selectedQuote.revision.quoted_work_description}
                </p>

                {selectedQuote.revision.internal_estimate_minor != null && (
                  <div className="bill-note bill-note--private bill-note--row">
                    <span className="bill-note-title">
                      <Lock size={14} aria-hidden="true" />
                      Firm-private internal estimate — hidden from client
                    </span>
                    <span className="bill-amount num">
                      {formatMinorCurrency(
                        selectedQuote.revision.internal_estimate_minor,
                        selectedQuote.revision.currency,
                      )}
                    </span>
                  </div>
                )}

                {(selectedQuote.revision.inclusions.length > 0 ||
                  selectedQuote.revision.exclusions.length > 0) && (
                  <div className="bill-scope">
                    {selectedQuote.revision.inclusions.length > 0 && (
                      <div>
                        <h4 className="bill-label">Included</h4>
                        <ul className="bill-bullets">
                          {selectedQuote.revision.inclusions.map((item, idx) => (
                            <li key={idx}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {selectedQuote.revision.exclusions.length > 0 && (
                      <div>
                        <h4 className="bill-label">Not included</h4>
                        <ul className="bill-bullets bill-bullets--muted">
                          {selectedQuote.revision.exclusions.map((item, idx) => (
                            <li key={idx}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )}

                {selectedQuote.revision.tax_lines.length > 0 && (
                  <table className="bill-money">
                    <caption className="sr-only">Price breakdown</caption>
                    <thead>
                      <tr>
                        <th scope="col">Item</th>
                        <th scope="col">Amount</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedQuote.revision.tax_lines.map((line, idx) => (
                        <tr key={idx}>
                          <td>
                            {line.label}
                            {line.rate_bps != null && (
                              <span className="bill-money-rate"> {formatRateBps(line.rate_bps)}</span>
                            )}
                          </td>
                          <td className="num">
                            {formatMinorCurrency(
                              line.amount_minor,
                              selectedQuote.revision.currency,
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    <tfoot>
                      <tr>
                        <th scope="row">Total</th>
                        <td className="num">
                          {formatMinorCurrency(
                            selectedQuote.revision.total_minor,
                            selectedQuote.revision.currency,
                          )}
                        </td>
                      </tr>
                    </tfoot>
                  </table>
                )}

                <div className="bill-block">
                  <h4 className="bill-label">Terms</h4>
                  <p className="bill-prose bill-prose--sm plain-message">
                    {selectedQuote.revision.terms}
                  </p>
                </div>

                {selectedQuote.revision.cancellation_terms && (
                  <div className="bill-block">
                    <h4 className="bill-label">Cancellation terms</h4>
                    <p className="bill-prose bill-prose--sm plain-message">
                      {selectedQuote.revision.cancellation_terms}
                    </p>
                  </div>
                )}

                {!TERMINAL_QUOTE_STATUSES.has(selectedQuote.status) && (
                  <div className="bill-section">
                    <h4 className="bill-section-title">Next step</h4>
                    <p className="muted small">{quoteNextStep(selectedQuote.status)}</p>

                    {(selectedQuote.status === "draft" ||
                      selectedQuote.status === "awaiting_approval") && (
                      <label className="bill-checkbox">
                        <input
                          type="checkbox"
                          checked={approveSendImmediately}
                          onChange={(e) => setApproveSendImmediately(e.target.checked)}
                        />
                        <span>Send to the client as soon as I approve</span>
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
                          <CheckCircle2 size={16} aria-hidden="true" />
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
                          <Send size={16} aria-hidden="true" />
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
                          aria-expanded={showRejectForm}
                          onClick={() => {
                            setShowRejectForm((prev) => !prev);
                            setShowWithdrawForm(false);
                          }}
                        >
                          <XCircle size={16} aria-hidden="true" />
                          Reject
                        </button>
                      )}

                      <button
                        type="button"
                        className="secondary danger"
                        disabled={busy}
                        aria-expanded={showWithdrawForm}
                        onClick={() => {
                          setShowWithdrawForm((prev) => !prev);
                          setShowRejectForm(false);
                        }}
                      >
                        <Ban size={16} aria-hidden="true" />
                        Withdraw
                      </button>
                    </div>

                    {showRejectForm && (
                      <form
                        className="bill-form bill-inline-form"
                        onSubmit={(e) => void handleRejectQuote(e, selectedQuote)}
                      >
                        <label className="field-label bill-field">
                          Why are you rejecting this draft?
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
                            Reject draft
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
                        className="bill-form bill-inline-form"
                        onSubmit={(e) => void handleWithdrawQuote(e, selectedQuote)}
                      >
                        <label className="field-label bill-field">
                          Reason for withdrawing (optional)
                          <textarea
                            rows={2}
                            value={withdrawReason}
                            onChange={(e) => setWithdrawReason(e.target.value)}
                            placeholder="Optional note for withdrawal"
                          />
                        </label>
                        <div className="bill-actions">
                          <button type="submit" className="secondary danger" disabled={busy}>
                            Withdraw quote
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
                    <h4 className="bill-section-title">History</h4>
                    <ol className="bill-history">
                      {selectedQuote.approvals.map((app) => (
                        <li key={app.id}>
                          <span className="bill-history-what">
                            {sentenceCase(app.decision)} by {app.approver_display_name}
                          </span>
                          <span className="bill-history-when">
                            {formatDateTime(app.created_at)} · revision {app.revision}
                          </span>
                          {app.reason && <span className="bill-history-note">{app.reason}</span>}
                        </li>
                      ))}
                    </ol>
                  </div>
                )}

                <details className="tech-details">
                  <summary>Technical details</summary>
                  <dl>
                    <dt>Matter</dt>
                    <dd>{selectedQuote.matter_id}</dd>
                    <dt>Quote</dt>
                    <dd>{selectedQuote.id}</dd>
                    <dt>Revision</dt>
                    <dd>
                      {selectedQuote.current_revision} of{" "}
                      {selectedQuote.revisions?.length ?? selectedQuote.current_revision}
                    </dd>
                    <dt>Quote hash</dt>
                    <dd>{selectedQuote.current_hash}</dd>
                    <dt>Payee agent</dt>
                    <dd>{selectedQuote.payee_agent_id}</dd>
                  </dl>
                </details>
              </>
            ) : (
              <EmptyState icon={<FileText size={22} />} title="No quote selected">
                Choose a quote to see its details, or start a new one.
              </EmptyState>
            )}
          </div>
        </div>
      )}

      {/* =====================================================================
          INVOICES & PAYMENTS
         ===================================================================== */}
      {subTab === "invoices" && (
        <div
          className="bill-split"
          role="tabpanel"
          id={panelId("invoices")}
          aria-labelledby={tabId("invoices")}
        >
          <div className="bill-pane bill-pane--list">
            <div className="bill-pane-head">
              <h3>Invoices</h3>
              <button
                type="button"
                className="icon-btn"
                aria-label="Refresh invoices"
                title="Refresh invoices"
                disabled={invoicesLoading}
                onClick={() => void fetchInvoices()}
              >
                <RefreshCw size={16} aria-hidden="true" />
              </button>
            </div>
            <div className="bill-toolbar">
              <select
                aria-label="Filter invoices by status"
                value={invoiceStatusFilter}
                onChange={(e) => setInvoiceStatusFilter(e.target.value)}
              >
                <option value="all">All statuses</option>
                <option value="issued">Awaiting payment</option>
                <option value="paid">Paid</option>
                <option value="partly_refunded">Partly refunded</option>
                <option value="refunded">Refunded</option>
                <option value="void">Voided</option>
              </select>
            </div>

            {invoicesLoading ? (
              <Skeleton label="Loading invoices" variant="cards" count={2} />
            ) : invoices.length === 0 ? (
              <EmptyState
                icon={<Receipt size={22} />}
                title={invoiceStatusFilter === "all" ? "No invoices yet" : "No invoices with this status"}
              >
                {invoiceStatusFilter === "all"
                  ? "An invoice is issued when a client accepts one of your quotes."
                  : "Choose another status to see more invoices."}
              </EmptyState>
            ) : (
              <ul className="bill-list">
                {invoices.map((inv) => {
                  const hasActiveDispute = inv.disputes.some(
                    (d) => d.status === "open" || d.status === "acknowledged",
                  );
                  const meta = invoiceStatusMeta(inv);
                  return (
                    <li key={inv.id}>
                      <button
                        type="button"
                        className="bill-list-btn"
                        aria-current={selectedInvoiceId === inv.id ? "true" : undefined}
                        onClick={() => setSelectedInvoiceId(inv.id)}
                      >
                        <span className="bill-row">
                          <span className="bill-row-title">{inv.invoice_number}</span>
                          <span className="bill-amount num">
                            {formatMinorCurrency(inv.total_minor, inv.currency)}
                          </span>
                        </span>
                        <span className="bill-row-sub">
                          {inv.quoted_work_title} · {inv.payer_display_name}
                        </span>
                        <span className="bill-row bill-row--meta">
                          <span className="bill-pills">
                            <span className={pillClass(meta.tone)}>{meta.label}</span>
                            {hasActiveDispute && (
                              <span className="pill pill--danger">Disputed</span>
                            )}
                          </span>
                          <span>
                            {inv.paid_at
                              ? `Paid ${formatDate(inv.paid_at)}`
                              : `Due ${formatDate(inv.due_at)}`}
                          </span>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="bill-pane bill-pane--detail">
            {selectedInvoice ? (
              <>
                <div className="bill-detail-head">
                  <div className="bill-detail-heading">
                    <h3>{selectedInvoice.invoice_number}</h3>
                    <p className="bill-detail-sub">{selectedInvoice.quoted_work_title}</p>
                  </div>
                  <div className="bill-detail-total">
                    <span className="bill-amount bill-amount--lg num">
                      {formatMinorCurrency(selectedInvoice.total_minor, selectedInvoice.currency)}
                    </span>
                    <span className="bill-pills">
                      <span className={pillClass(invoiceStatusMeta(selectedInvoice).tone)}>
                        {invoiceStatusMeta(selectedInvoice).label}
                      </span>
                      <span className={pillClass(workHoldMeta(selectedInvoice.work_hold_state).tone)}>
                        {workHoldMeta(selectedInvoice.work_hold_state).label}
                      </span>
                    </span>
                  </div>
                </div>

                <dl className="bill-facts">
                  <div>
                    <dt>Billed to</dt>
                    <dd>{selectedInvoice.payer_display_name}</dd>
                  </div>
                  <div>
                    <dt>Issued</dt>
                    <dd>{formatDate(selectedInvoice.issued_at)}</dd>
                  </div>
                  <div>
                    <dt>Due</dt>
                    <dd>{formatDate(selectedInvoice.due_at)}</dd>
                  </div>
                  {selectedInvoice.paid_at && (
                    <div>
                      <dt>Paid</dt>
                      <dd>{formatDate(selectedInvoice.paid_at)}</dd>
                    </div>
                  )}
                  {selectedInvoice.refunded_total_minor > 0 && (
                    <div>
                      <dt>Refunded</dt>
                      <dd className="num">
                        {formatMinorCurrency(
                          selectedInvoice.refunded_total_minor,
                          selectedInvoice.currency,
                        )}
                      </dd>
                    </div>
                  )}
                </dl>

                <div className="bill-actions">
                  <button
                    type="button"
                    className="secondary"
                    disabled={busy}
                    onClick={() => void handleViewInvoiceDoc(selectedInvoice, "json")}
                  >
                    <FileText size={16} aria-hidden="true" />
                    View issued invoice
                  </button>
                  <button
                    type="button"
                    className="link-btn"
                    disabled={busy}
                    onClick={() => void handleViewInvoiceDoc(selectedInvoice, "text")}
                  >
                    Plain text version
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
                        <Download size={16} aria-hidden="true" />
                        Download receipt
                      </button>
                    )}
                </div>

                {docPreview && (
                  <div className="bill-doc-preview" role="region" aria-label="Issued invoice">
                    <div className="bill-doc-head">
                      <strong>
                        Invoice {docPreview.invoice_number} as issued ·{" "}
                        <span className="num">{docPreview.formatted_total}</span>
                      </strong>
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => setDocPreview(null)}
                      >
                        Close
                      </button>
                    </div>
                    <p className="muted small">This record cannot be changed after it is issued.</p>
                    <p className="bill-prose plain-message">{docPreview.quoted_work_summary}</p>
                    <details className="tech-details">
                      <summary>Technical details</summary>
                      <dl>
                        <dt>Quote hash</dt>
                        <dd>{docPreview.quote_hash}</dd>
                      </dl>
                    </details>
                  </div>
                )}

                {docTextPreview && (
                  <div className="bill-doc-preview" role="region" aria-label="Invoice as plain text">
                    <div className="bill-doc-head">
                      <strong>Invoice as plain text</strong>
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
                  <div className="bill-note bill-note--success">
                    <CheckCircle2 size={16} aria-hidden="true" />
                    <span>
                      <strong>Payment confirmed: </strong>
                      <span className="num">
                        {formatMinorCurrency(
                          selectedInvoice.payment.amount_minor,
                          selectedInvoice.payment.currency,
                        )}
                      </span>
                      , reference {selectedInvoice.payment.payment_reference}. Recorded by{" "}
                      {selectedInvoice.payment.recorded_by_display_name} on{" "}
                      {formatDateTime(selectedInvoice.payment.recorded_at)}.
                    </span>
                  </div>
                )}

                {selectedInvoice.status === "issued" && (
                  <div className="bill-section">
                    <h4 className="bill-section-title">Confirm a payment you received</h4>
                    <form
                      className="bill-form"
                      onSubmit={(e) => void handleConfirmPayment(e, selectedInvoice)}
                    >
                      <p className="muted small">
                        The client pays you directly. Once the money is in your account, record
                        it here. Only the exact invoice total of{" "}
                        <strong className="num">
                          {formatMinorCurrency(
                            selectedInvoice.total_minor,
                            selectedInvoice.currency,
                          )}
                        </strong>{" "}
                        releases the work hold.
                      </p>

                      <div className="bill-form-grid">
                        <label className="field-label bill-field">
                          Amount received ({selectedInvoice.currency})
                          <input
                            type="text"
                            inputMode="decimal"
                            required
                            className="num"
                            value={payAmountInput}
                            onChange={(e) => setPayAmountInput(e.target.value)}
                            placeholder={formatMinorForInput(selectedInvoice.total_minor)}
                          />
                        </label>
                        <label className="field-label bill-field">
                          Date received
                          <input
                            type="date"
                            value={payDate}
                            onChange={(e) => setPayDate(e.target.value)}
                          />
                        </label>
                      </div>

                      <label className="field-label bill-field">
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
                          Enter the amount with up to 2 decimal places, and no negative values.
                        </div>
                      )}

                      {paymentDelta && (
                        <div
                          className={`bill-delta bill-delta--${paymentDelta.kind}`}
                          role="status"
                        >
                          {paymentDelta.kind === "exact" && (
                            <>
                              <CheckCircle2 size={16} aria-hidden="true" />
                              <span>
                                Exact match:{" "}
                                <span className="num">
                                  {formatMinorCurrency(
                                    selectedInvoice.total_minor,
                                    selectedInvoice.currency,
                                  )}
                                </span>{" "}
                                matches the invoice total.
                              </span>
                            </>
                          )}
                          {paymentDelta.kind === "underpaid" && (
                            <>
                              <AlertTriangle size={16} aria-hidden="true" />
                              <span>
                                Underpaid by{" "}
                                <strong className="num">
                                  {formatMinorCurrency(
                                    paymentDelta.diffMinor,
                                    selectedInvoice.currency,
                                  )}
                                </strong>
                                . A different amount will be refused and logged.
                              </span>
                            </>
                          )}
                          {paymentDelta.kind === "overpaid" && (
                            <>
                              <AlertTriangle size={16} aria-hidden="true" />
                              <span>
                                Overpaid by{" "}
                                <strong className="num">
                                  {formatMinorCurrency(
                                    paymentDelta.diffMinor,
                                    selectedInvoice.currency,
                                  )}
                                </strong>
                                . A different amount will be refused and logged.
                              </span>
                            </>
                          )}
                        </div>
                      )}

                      <div className="bill-actions">
                        <button type="submit" className="primary" disabled={busy}>
                          <CheckCircle2 size={16} aria-hidden="true" />
                          {busyAction === "invoice-confirm-payment"
                            ? "Confirming…"
                            : "Confirm manual payment"}
                        </button>
                        <button
                          type="button"
                          className="secondary danger"
                          disabled={busy}
                          aria-expanded={showVoidForm}
                          onClick={() => setShowVoidForm((prev) => !prev)}
                        >
                          <Ban size={16} aria-hidden="true" />
                          Void unpaid invoice
                        </button>
                      </div>
                    </form>

                    {showVoidForm && (
                      <form
                        className="bill-form bill-inline-form"
                        onSubmit={(e) => void handleVoidInvoice(e, selectedInvoice)}
                      >
                        <label className="field-label bill-field">
                          Why are you voiding this invoice?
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
                          <span>Issue a replacement invoice straight away</span>
                        </label>
                        {voidReissue && (
                          <label className="field-label bill-field">
                            Replacement payment due
                            <input
                              type="text"
                              inputMode="numeric"
                              className="num"
                              value={voidNewDueDays}
                              onChange={(e) => setVoidNewDueDays(e.target.value)}
                            />
                            <span className="bill-field-hint">Days after issue, 1 to 365.</span>
                          </label>
                        )}
                        <div className="bill-actions">
                          <button type="submit" className="secondary danger" disabled={busy}>
                            Void invoice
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

                {(selectedInvoice.status === "paid" ||
                  selectedInvoice.status === "partly_refunded") && (
                  <div className="bill-section">
                    <div className="bill-section-head">
                      <h4 className="bill-section-title">Refunds</h4>
                      <button
                        type="button"
                        className="secondary"
                        disabled={busy}
                        aria-expanded={showRefundForm}
                        onClick={() => setShowRefundForm((prev) => !prev)}
                      >
                        <RotateCcw size={16} aria-hidden="true" />
                        Record refund
                      </button>
                    </div>
                    <p className="muted small">
                      Up to{" "}
                      <strong className="num">
                        {formatMinorCurrency(remainingRefundableMinor, selectedInvoice.currency)}
                      </strong>{" "}
                      can still be refunded. Record a refund after you have sent the money back.
                    </p>

                    {showRefundForm && (
                      <form
                        className="bill-form bill-inline-form"
                        onSubmit={(e) => void handleRecordRefund(e, selectedInvoice)}
                      >
                        <div className="bill-form-grid">
                          <label className="field-label bill-field">
                            Amount refunded ({selectedInvoice.currency})
                            <input
                              type="text"
                              inputMode="decimal"
                              required
                              className="num"
                              value={refundAmountInput}
                              onChange={(e) => setRefundAmountInput(e.target.value)}
                              placeholder={formatMinorForInput(remainingRefundableMinor)}
                            />
                            {refundAmountInput.trim() && parsedRefundMinor === null && (
                              <span className="bill-field-error">
                                Enter an amount with up to 2 decimal places.
                              </span>
                            )}
                          </label>
                          <label className="field-label bill-field">
                            Reason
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
                        <label className="field-label bill-field">
                          Refund reference
                          <input
                            type="text"
                            required
                            value={refundReference}
                            onChange={(e) => setRefundReference(e.target.value)}
                            placeholder="e.g. REFUND-2026-001"
                          />
                        </label>
                        <label className="field-label bill-field">
                          Note for the record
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
                            Record refund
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
                      <ul className="bill-records">
                        {selectedInvoice.refunds.map((ref) => (
                          <li key={ref.id}>
                            <span className="bill-row">
                              <strong className="num">
                                {formatMinorCurrency(ref.amount_minor, ref.currency)}
                              </strong>
                              <span className="bill-records-when">
                                {formatDateTime(ref.recorded_at)}
                              </span>
                            </span>
                            <span>{ref.reason}</span>
                            <span className="bill-records-when">Reference {ref.refund_reference}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}

                <div className="bill-section">
                  <h4 className="bill-section-title">Disputes</h4>
                  {selectedInvoice.disputes.length === 0 ? (
                    <p className="muted small">The client has not raised a dispute on this invoice.</p>
                  ) : (
                    <ul className="bill-records">
                      {selectedInvoice.disputes.map((dispute) => {
                        const actionable =
                          dispute.status === "open" || dispute.status === "acknowledged";
                        const targetStatus = disputeStatuses[dispute.id] ?? "resolved";
                        const noteValue = disputeNotes[dispute.id] ?? "";
                        const meta = disputeMeta(dispute.status);
                        return (
                          <li key={dispute.id}>
                            <span className="bill-row">
                              <span className={pillClass(meta.tone)}>{meta.label}</span>
                              <span className="bill-records-when">
                                Raised {formatDateTime(dispute.created_at)}
                              </span>
                            </span>
                            <p className="bill-prose plain-message">{dispute.reason}</p>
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
                                  <label className="field-label bill-field">
                                    Mark as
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
                                  <label className="field-label bill-field">
                                    What was done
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
                                  <button type="submit" className="secondary" disabled={busy}>
                                    {busyAction === `dispute:${dispute.id}`
                                      ? "Updating…"
                                      : "Update dispute"}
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

                <details className="tech-details">
                  <summary>Technical details</summary>
                  <dl>
                    <dt>Matter</dt>
                    <dd>{selectedInvoice.matter_id}</dd>
                    <dt>Invoice</dt>
                    <dd>{selectedInvoice.id}</dd>
                    <dt>Quote</dt>
                    <dd>
                      {selectedInvoice.quote_id}, revision {selectedInvoice.quote_revision}
                    </dd>
                    <dt>Quote hash</dt>
                    <dd>{selectedInvoice.quote_hash}</dd>
                    {selectedInvoice.payment && (
                      <>
                        <dt>Payment</dt>
                        <dd>{selectedInvoice.payment.id}</dd>
                      </>
                    )}
                  </dl>
                </details>
              </>
            ) : (
              <EmptyState icon={<Receipt size={22} />} title="No invoice selected">
                Choose an invoice to see it and record payments, refunds or disputes.
              </EmptyState>
            )}
          </div>
        </div>
      )}

      {/* =====================================================================
          SETTINGS
         ===================================================================== */}
      {subTab === "settings" && (
        <div
          className="bill-pane bill-pane--settings"
          role="tabpanel"
          id={panelId("settings")}
          aria-labelledby={tabId("settings")}
        >
          <div className="bill-pane-head">
            <div>
              <h3>Billing settings</h3>
              <p className="muted small">
                Billing is off until you turn it on. You approve every quote and confirm every
                payment yourself.
              </p>
            </div>
            {selectedAgentId && (
              <button
                type="button"
                className="icon-btn"
                aria-label="Reload settings"
                title="Reload settings"
                disabled={settingsLoading}
                onClick={() => void fetchSettings(selectedAgentId)}
              >
                <RefreshCw size={16} aria-hidden="true" />
              </button>
            )}
          </div>

          <label className="field-label bill-field bill-field--narrow">
            Agent
            {profiles.length > 0 ? (
              <select
                value={selectedAgentId}
                onChange={(e) => setSelectedAgentId(e.target.value)}
              >
                {profiles.map((p) => (
                  <option key={p.agent_id} value={p.agent_id}>
                    {p.display_name}
                    {p.handle ? ` (@${p.handle})` : ""}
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
            <Skeleton label="Loading billing settings" variant="lines" count={4} />
          ) : (
            <form className="bill-form" onSubmit={(e) => void handleSaveSettings(e)}>
              <label className="bill-checkbox bill-checkbox--card">
                <input
                  type="checkbox"
                  checked={settingsEnabled}
                  onChange={(e) => setSettingsEnabled(e.target.checked)}
                />
                <span>
                  <strong>Turn on billing for this agent</strong>
                  <span className="bill-field-hint">
                    Off by default. Needed before you can draft quotes.
                  </span>
                </span>
              </label>

              <fieldset className="bill-group">
                <legend>Payments</legend>
                <label className="field-label bill-field bill-field--narrow">
                  How clients pay
                  <select
                    value={settingsPaymentStep}
                    onChange={(e) => setSettingsPaymentStep(e.target.value)}
                  >
                    <option value="manual">Manual payment confirmation</option>
                  </select>
                  <span className="bill-field-hint">
                    Clients pay your practice directly. Recourse only records your confirmation.
                  </span>
                </label>

                <label className="field-label bill-field">
                  Payment instructions
                  <textarea
                    rows={3}
                    value={settingsInstructions}
                    onChange={(e) => setSettingsInstructions(e.target.value)}
                    placeholder="How clients should pay your firm directly (never enter card numbers, CVVs, or banking passwords)"
                  />
                </label>

                <div className="bill-form-grid bill-form-grid--compact">
                  <label className="field-label bill-field">
                    Payment due
                    <input
                      type="text"
                      inputMode="numeric"
                      className="num"
                      value={settingsDueDays}
                      onChange={(e) => setSettingsDueDays(e.target.value)}
                    />
                    <span className="bill-field-hint">Days after the invoice, 1 to 365.</span>
                  </label>
                  <label className="field-label bill-field">
                    Payment reminders
                    <input
                      type="text"
                      inputMode="numeric"
                      className="num"
                      value={settingsMaxReminders}
                      onChange={(e) => setSettingsMaxReminders(e.target.value)}
                    />
                    <span className="bill-field-hint">The most the client is sent, 0 to 10.</span>
                  </label>
                </div>
              </fieldset>

              <fieldset className="bill-group">
                <legend>Default terms for new quotes</legend>
                <label className="field-label bill-field">
                  Quote terms
                  <textarea
                    rows={3}
                    value={settingsTerms}
                    onChange={(e) => setSettingsTerms(e.target.value)}
                    placeholder="Standard fixed-price terms applied to new quotes"
                  />
                </label>

                <label className="field-label bill-field">
                  Cancellation terms
                  <textarea
                    rows={2}
                    value={settingsCancelTerms}
                    onChange={(e) => setSettingsCancelTerms(e.target.value)}
                    placeholder="Cancellation and refund policy for quoted work"
                  />
                </label>

                <label className="field-label bill-field bill-field--narrow">
                  Terms version
                  <input
                    type="text"
                    value={settingsTermsVersion}
                    onChange={(e) => setSettingsTermsVersion(e.target.value)}
                    placeholder="v1"
                  />
                </label>
              </fieldset>

              <div className="bill-actions">
                <button
                  type="submit"
                  className="primary"
                  disabled={settingsSaving || !selectedAgentId}
                >
                  {settingsSaving ? "Saving…" : "Save billing settings"}
                </button>
              </div>

              {settings && (
                <details className="tech-details">
                  <summary>Technical details</summary>
                  <dl>
                    <dt>Agent</dt>
                    <dd>{settings.agent_id}</dd>
                    <dt>Settings revision</dt>
                    <dd>{settings.revision}</dd>
                  </dl>
                </details>
              )}
            </form>
          )}
        </div>
      )}
    </section>
  );
}
