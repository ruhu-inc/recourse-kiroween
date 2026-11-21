import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileWarning,
  Lock,
  MessageSquareReply,
  Pause,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import {
  answerClarification,
  cancelWorkOrder,
  completeWorkOrder,
  createWorkOrder,
  downloadWorkProductDocx,
  formatBudgetSummary,
  formatTokenCount,
  formatUsdNanos,
  formatWorkOrderStateLabel,
  getCapabilityStatusInfo,
  getStatusBadgeTone,
  getTaskTypeLabel,
  getWorkProduct,
  getWorkProductFreshness,
  listLegalAgents,
  listWorkOrders,
  pauseLegalAgent,
  provisionLegalAgent,
  resolveWorkOrderProductId,
  resumeLegalAgent,
  usdToNanos,
  WORK_ORDER_TERMINAL_STATES,
  type CreateWorkOrderRequest,
  type LegalAgentCard,
  type LegalWorkOrder,
  type LegalWorkProduct,
  type StatusBadgeTone,
  type WorkProductRedlineChange,
  type WorkProductStatus,
} from "../lib/legalAgentsApi";
import { LegalAgentsPhasesPanel } from "./LegalAgentsPhasesPanel";
import "../styles/ux-legal-agents.css";

export interface LegalAgentsPanelProps {
  firmId?: string;
  profileId?: string;
  matterId?: string;
  onChanged?: () => void;
}

type WorkOrderStatusFilter =
  | "all"
  | "working"
  | "waiting_clarification"
  | "delivered"
  | "paused"
  | "cancelled"
  | "invalidated";

const WORK_ORDER_FILTERS: ReadonlyArray<{ id: WorkOrderStatusFilter; label: string }> = [
  { id: "all", label: "All" },
  { id: "working", label: "Working" },
  { id: "waiting_clarification", label: "Waiting clarification" },
  { id: "delivered", label: "Delivered" },
  { id: "paused", label: "Paused" },
  { id: "cancelled", label: "Cancelled" },
  { id: "invalidated", label: "Invalidated" },
];

export const FIRM_PRIVATE_WORK_PRODUCT_BANNER =
  "Firm-private work product — never released directly to clients";

function errorMessage(err: unknown): string {
  if (err instanceof Error && err.message) return err.message;
  return String(err).replace(/^Error:\s*/, "");
}

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function createIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `wo-${crypto.randomUUID()}`;
  }
  return `wo-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  let scheduledRevoke = false;
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.rel = "noopener";
    document.body.appendChild(link);
    link.click();
    link.remove();
    scheduledRevoke = true;
    setTimeout(() => URL.revokeObjectURL(url), 0);
  } finally {
    if (!scheduledRevoke) {
      URL.revokeObjectURL(url);
    }
  }
}

function badgeClass(tone: StatusBadgeTone): string {
  return `ux-legal-badge ux-legal-badge--${tone}`;
}

interface ExtractedSection {
  title: string;
  content: string;
}

function extractSummary(body: Record<string, unknown>): string | null {
  for (const key of ["summary", "executive_summary", "overview", "conclusion"]) {
    const val = body[key];
    if (typeof val === "string" && val.trim()) {
      return val.trim();
    }
  }
  return null;
}

function extractSections(body: Record<string, unknown>): ExtractedSection[] {
  const sections: ExtractedSection[] = [];
  const rawSections = body.sections;
  if (Array.isArray(rawSections)) {
    rawSections.forEach((entry, index) => {
      if (typeof entry === "string" && entry.trim()) {
        sections.push({ title: `Section ${index + 1}`, content: entry.trim() });
      } else if (entry && typeof entry === "object") {
        const record = entry as Record<string, unknown>;
        const title =
          (typeof record.title === "string" && record.title.trim()) ||
          (typeof record.heading === "string" && record.heading.trim()) ||
          `Section ${index + 1}`;
        const content =
          (typeof record.content === "string" && record.content.trim()) ||
          (typeof record.text === "string" && record.text.trim()) ||
          (typeof record.body === "string" && record.body.trim()) ||
          JSON.stringify(record, null, 2);
        sections.push({ title, content });
      }
    });
  }

  const reservedKeys = new Set([
    "summary",
    "executive_summary",
    "overview",
    "conclusion",
    "sections",
    "redlines",
    "changes",
    "archived_inert",
  ]);
  for (const [key, value] of Object.entries(body)) {
    if (reservedKeys.has(key) || value === null || value === undefined) continue;
    const label = getTaskTypeLabel(key);
    const content =
      typeof value === "string"
        ? value.trim()
        : typeof value === "number" || typeof value === "boolean"
          ? String(value)
          : JSON.stringify(value, null, 2);
    if (content) {
      sections.push({ title: label, content });
    }
  }
  return sections;
}

function extractRedlines(body: Record<string, unknown>): WorkProductRedlineChange[] {
  const candidate = Array.isArray(body.redlines)
    ? body.redlines
    : Array.isArray(body.changes)
      ? body.changes
      : [];
  return candidate.filter(
    (item): item is WorkProductRedlineChange => Boolean(item) && typeof item === "object",
  );
}

function formatEvidenceItem(item: Record<string, unknown>, index: number): {
  title: string;
  detail: string;
  meta: string | null;
} {
  const title =
    (typeof item.citation === "string" && item.citation.trim()) ||
    (typeof item.title === "string" && item.title.trim()) ||
    (typeof item.source === "string" && item.source.trim()) ||
    (typeof item.fact_key === "string" && `Fact: ${item.fact_key}`) ||
    `Evidence ${index + 1}`;
  const detail =
    (typeof item.quote === "string" && item.quote.trim()) ||
    (typeof item.excerpt === "string" && item.excerpt.trim()) ||
    (typeof item.note === "string" && item.note.trim()) ||
    (typeof item.text === "string" && item.text.trim()) ||
    JSON.stringify(item);
  const metaParts: string[] = [];
  if (typeof item.anchor_id === "string" && item.anchor_id) metaParts.push(`Anchor ${item.anchor_id}`);
  if (typeof item.reading_id === "string" && item.reading_id) metaParts.push(`Reading ${item.reading_id}`);
  if (typeof item.url === "string" && item.url) metaParts.push(item.url);
  return { title, detail, meta: metaParts.length ? metaParts.join(" · ") : null };
}

export function LegalAgentsPanel({
  firmId,
  profileId,
  matterId,
  onChanged,
}: LegalAgentsPanelProps = {}) {
  const [activeView, setActiveView] = useState<"agents" | "phases">("agents");
  const [agents, setAgents] = useState<LegalAgentCard[]>([]);
  const [workOrders, setWorkOrders] = useState<LegalWorkOrder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Section 1 — Agent controls & Provision form
  const [busyAgentId, setBusyAgentId] = useState<string | null>(null);
  const [showProvisionForm, setShowProvisionForm] = useState(false);
  const [provisionProfileId, setProvisionProfileId] = useState(profileId ?? "");
  const [provisionCapabilityId, setProvisionCapabilityId] = useState("");
  const [provisioning, setProvisioning] = useState(false);

  // Section 2 — Work orders filter, create form, clarification, cancel
  const [statusFilter, setStatusFilter] = useState<WorkOrderStatusFilter>("all");
  const [showOrderForm, setShowOrderForm] = useState(false);
  const [selectedInstanceId, setSelectedInstanceId] = useState("");
  const [orderMatterId, setOrderMatterId] = useState(matterId ?? "");
  const [orderParty, setOrderParty] = useState("");
  const [orderJurisdiction, setOrderJurisdiction] = useState("");
  const [orderSourceScope, setOrderSourceScope] = useState("official");
  const [orderDesiredOutput, setOrderDesiredOutput] = useState("legal_memo");
  const [orderInstruction, setOrderInstruction] = useState("");
  const [orderBudgetUsd, setOrderBudgetUsd] = useState("");
  const [orderBudgetTokens, setOrderBudgetTokens] = useState("");
  const [orderDeadline, setOrderDeadline] = useState("");
  const [submittingOrder, setSubmittingOrder] = useState(false);

  const [clarificationDrafts, setClarificationDrafts] = useState<Record<string, string>>({});
  const [completingOrderId, setCompletingOrderId] = useState<string | null>(null);
  const [completionStatus, setCompletionStatus] = useState<WorkProductStatus>("complete");
  const [completionSummary, setCompletionSummary] = useState("");
  const [completionLimits, setCompletionLimits] = useState("");
  const [completionUnresolved, setCompletionUnresolved] = useState("");
  const [busyOrderId, setBusyOrderId] = useState<string | null>(null);

  // Section 3 — Work product viewer
  const [selectedOrderId, setSelectedOrderId] = useState<string | null>(null);
  const [productIdInput, setProductIdInput] = useState("");
  const [workProduct, setWorkProduct] = useState<LegalWorkProduct | null>(null);
  const [loadingProduct, setLoadingProduct] = useState(false);
  const [productError, setProductError] = useState<string | null>(null);
  const [downloadingDocx, setDownloadingDocx] = useState(false);
  const [docxDownloadNotice, setDocxDownloadNotice] = useState<string | null>(null);

  const mountedRef = useRef(true);
  const productReqSeq = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      productReqSeq.current += 1;
    };
  }, []);

  useEffect(() => {
    if (profileId) setProvisionProfileId(profileId);
  }, [profileId]);

  useEffect(() => {
    if (matterId) setOrderMatterId(matterId);
  }, [matterId]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [loadedAgents, loadedOrders] = await Promise.all([
        listLegalAgents(profileId),
        listWorkOrders(matterId ? { matter_id: matterId } : undefined),
      ]);
      if (!mountedRef.current) return;
      setAgents(loadedAgents);
      setWorkOrders(loadedOrders);
      setSelectedInstanceId((prev) => {
        if (prev && loadedAgents.some((a) => a.id === prev)) return prev;
        const firstEnabled = loadedAgents.find(
          (a) => getCapabilityStatusInfo(a).canAcceptWorkOrders,
        );
        return firstEnabled?.id ?? loadedAgents[0]?.id ?? "";
      });
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, [profileId, matterId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const loadWorkProduct = useCallback(async (productId: string) => {
    const trimmed = productId.trim();
    if (!trimmed) return;
    const seq = ++productReqSeq.current;
    setLoadingProduct(true);
    setProductError(null);
    setDocxDownloadNotice(null);
    try {
      const product = await getWorkProduct(trimmed);
      if (!mountedRef.current || seq !== productReqSeq.current) return;
      setWorkProduct(product);
      setProductIdInput(product.id);
    } catch (err) {
      if (!mountedRef.current || seq !== productReqSeq.current) return;
      setWorkProduct(null);
      setProductError(errorMessage(err));
    } finally {
      if (mountedRef.current && seq === productReqSeq.current) {
        setLoadingProduct(false);
      }
    }
  }, []);

  const handleTogglePause = async (agent: LegalAgentCard) => {
    setBusyAgentId(agent.id);
    setError(null);
    setNotice(null);
    try {
      const updated =
        agent.status === "paused"
          ? await resumeLegalAgent(agent.id)
          : await pauseLegalAgent(agent.id);
      if (!mountedRef.current) return;
      setAgents((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setNotice(
        updated.status === "paused"
          ? `Paused ${updated.display_name}. In-flight work orders on this agent are paused.`
          : `Resumed ${updated.display_name}.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyAgentId(null);
    }
  };

  const handleProvisionSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const targetProfile = provisionProfileId.trim();
    if (!targetProfile) {
      setError("Profile ID is required to provision firm legal agents.");
      return;
    }
    setProvisioning(true);
    setError(null);
    setNotice(null);
    try {
      const created = await provisionLegalAgent({
        profile_id: targetProfile,
        ...(provisionCapabilityId.trim()
          ? { capability_version_id: provisionCapabilityId.trim() }
          : {}),
      });
      if (!mountedRef.current) return;
      setAgents((prev) => {
        const byId = new Map(prev.map((a) => [a.id, a]));
        for (const card of created) byId.set(card.id, card);
        return Array.from(byId.values()).sort((a, b) =>
          a.task_type.localeCompare(b.task_type),
        );
      });
      setProvisionCapabilityId("");
      setShowProvisionForm(false);
      setNotice(
        `Provisioned ${created.length} firm legal agent${created.length === 1 ? "" : "s"}. Newly provisioned task types start in draft until enabled for approved scopes.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setProvisioning(false);
    }
  };

  const selectedAgent = useMemo(
    () => agents.find((a) => a.id === selectedInstanceId) ?? null,
    [agents, selectedInstanceId],
  );

  const selectedAgentStatus = useMemo(
    () => (selectedAgent ? getCapabilityStatusInfo(selectedAgent) : null),
    [selectedAgent],
  );

  const handleCreateWorkOrder = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selectedAgent) {
      setError("Select a provisioned legal agent before submitting a work order.");
      return;
    }
    if (!orderMatterId.trim() || !orderInstruction.trim() || !orderParty.trim() || !orderJurisdiction.trim()) {
      setError("Matter ID, represented party, jurisdiction, and instructions are required.");
      return;
    }
    setSubmittingOrder(true);
    setError(null);
    setNotice(null);
    try {
      const payload: CreateWorkOrderRequest = {
        profile_id: selectedAgent.profile_id,
        matter_id: orderMatterId.trim(),
        task_type: selectedAgent.task_type,
        target_instance_id: selectedAgent.id,
        instruction: orderInstruction.trim(),
        represented_party: orderParty.trim(),
        jurisdiction: orderJurisdiction.trim(),
        source_scope: orderSourceScope.trim() || "official",
        desired_output: orderDesiredOutput.trim() || "legal_memo",
        idempotency_key: createIdempotencyKey(),
      };

      const parsedUsd = Number(orderBudgetUsd);
      if (orderBudgetUsd.trim() !== "") {
        const nanos = usdToNanos(parsedUsd);
        if (nanos === null) {
          setError("Max budget (USD) must be a positive number.");
          setSubmittingOrder(false);
          return;
        }
        payload.budget_max_cost_usd_nanos = nanos;
      }

      if (orderBudgetTokens.trim() !== "") {
        const tokens = Math.floor(Number(orderBudgetTokens));
        if (!Number.isFinite(tokens) || tokens < 1) {
          setError("Max tokens must be a positive integer.");
          setSubmittingOrder(false);
          return;
        }
        payload.budget_max_tokens = tokens;
      }

      if (orderDeadline.trim() !== "") {
        const dt = new Date(orderDeadline);
        if (Number.isNaN(dt.getTime())) {
          setError("Deadline must be a valid date and time.");
          setSubmittingOrder(false);
          return;
        }
        payload.deadline_at = dt.toISOString();
      }

      const created = await createWorkOrder(payload);
      if (!mountedRef.current) return;
      setWorkOrders((prev) => [created, ...prev.filter((o) => o.id !== created.id)]);
      setOrderInstruction("");
      setOrderBudgetUsd("");
      setOrderBudgetTokens("");
      setOrderDeadline("");
      setShowOrderForm(false);
      setNotice(
        `Work order ${created.id} submitted for ${getTaskTypeLabel(created.task_type)}. Output remains firm-private.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setSubmittingOrder(false);
    }
  };

  const handleClarificationReply = async (order: LegalWorkOrder, event: React.FormEvent) => {
    event.preventDefault();
    const text = (clarificationDrafts[order.id] ?? "").trim();
    if (!text) return;
    setBusyOrderId(order.id);
    setError(null);
    setNotice(null);
    try {
      const updated = await answerClarification(order.id, {
        direction: "answer",
        text,
      });
      if (!mountedRef.current) return;
      setWorkOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
      setClarificationDrafts((prev) => ({ ...prev, [order.id]: "" }));
      setNotice(`Clarification reply recorded for work order ${updated.id}.`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyOrderId(null);
    }
  };

  const handleCancelOrder = async (order: LegalWorkOrder) => {
    setBusyOrderId(order.id);
    setError(null);
    setNotice(null);
    try {
      const updated = await cancelWorkOrder(order.id, "cancelled_by_firm");
      if (!mountedRef.current) return;
      setWorkOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
      setNotice(`Work order ${updated.id} cancelled and budget reservation released.`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyOrderId(null);
    }
  };

  const openCompleteForm = (order: LegalWorkOrder) => {
    setCompletingOrderId((prev) => (prev === order.id ? null : order.id));
    setCompletionStatus("complete");
    setCompletionSummary("");
    setCompletionLimits("");
    setCompletionUnresolved("");
    setError(null);
  };

  const handleCompleteOrder = async (order: LegalWorkOrder, event: React.FormEvent) => {
    event.preventDefault();
    const summary = completionSummary.trim();
    if (!summary) {
      setError("Enter a firm-private work product summary before completing the work order.");
      return;
    }
    const limits = completionLimits
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    const unresolvedIssues = completionUnresolved
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);

    setBusyOrderId(order.id);
    setError(null);
    setNotice(null);
    try {
      const res = await completeWorkOrder(order.id, {
        status: completionStatus,
        body: { summary },
        limits,
        unresolved_issues: unresolvedIssues,
      });
      if (!mountedRef.current) return;
      const mergedOrder: LegalWorkOrder = {
        ...res.work_order,
        work_product_id: res.work_product.id,
      };
      setWorkOrders((prev) => prev.map((o) => (o.id === mergedOrder.id ? mergedOrder : o)));
      setSelectedOrderId(mergedOrder.id);
      setWorkProduct(res.work_product);
      setProductIdInput(res.work_product.id);
      setProductError(null);
      setCompletingOrderId(null);
      setCompletionSummary("");
      setCompletionLimits("");
      setCompletionUnresolved("");
      setNotice(
        res.archived_inert
          ? `Late result for work order ${mergedOrder.id} was archived inertly (product ${res.work_product.id}).`
          : `Work order ${mergedOrder.id} completed. Firm-private work product ${res.work_product.id} recorded (never released directly to clients).`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyOrderId(null);
    }
  };

  const handleSelectWorkOrder = (order: LegalWorkOrder) => {
    setSelectedOrderId(order.id);
    const linkedProductId = resolveWorkOrderProductId(order);
    if (linkedProductId) {
      setProductIdInput(linkedProductId);
      void loadWorkProduct(linkedProductId);
    } else {
      setWorkProduct(null);
      setProductError(null);
      setDocxDownloadNotice(null);
    }
  };

  const handleDownloadDocx = async () => {
    if (!workProduct) return;
    setDownloadingDocx(true);
    setProductError(null);
    setDocxDownloadNotice(null);
    try {
      const result = await downloadWorkProductDocx(workProduct.id);
      if (!mountedRef.current) return;
      triggerBlobDownload(result.blob, result.filename);
      const unsupportedNote =
        result.unsupportedFeatures.length > 0
          ? ` Unrepresented document features: ${result.unsupportedFeatures.join(", ")}.`
          : "";
      setDocxDownloadNotice(
        `Downloaded proposed tracked-change redline "${result.filename}". Review in Word before relying on it.${unsupportedNote}`,
      );
    } catch (err) {
      if (!mountedRef.current) return;
      setProductError(errorMessage(err));
    } finally {
      if (mountedRef.current) setDownloadingDocx(false);
    }
  };

  const filteredOrders = useMemo(() => {
    if (statusFilter === "all") return workOrders;
    if (statusFilter === "paused") {
      return workOrders.filter((o) => Boolean(o.paused_at));
    }
    return workOrders.filter((o) => o.state === statusFilter);
  }, [workOrders, statusFilter]);

  const productFreshness = useMemo(
    () => (workProduct ? getWorkProductFreshness(workProduct) : null),
    [workProduct],
  );

  const productSummary = useMemo(
    () => (workProduct ? extractSummary(workProduct.body) : null),
    [workProduct],
  );
  const productSections = useMemo(
    () => (workProduct ? extractSections(workProduct.body) : []),
    [workProduct],
  );
  const productRedlines = useMemo(
    () => (workProduct ? extractRedlines(workProduct.body) : []),
    [workProduct],
  );

  const selectedOrder = useMemo(
    () => workOrders.find((o) => o.id === selectedOrderId) ?? null,
    [workOrders, selectedOrderId],
  );

  return (
    <div className="ux-legal-panel" data-testid="legal-agents-panel" data-firm-id={firmId ?? ""}>
      <header className="ux-legal-header">
        <div className="ux-legal-header-text">
          <h2>Firm Legal Agents</h2>
          <p className="ux-legal-subtitle">
            Firm-private specialist agents, bounded work orders, and AI-prepared work products.
            Legal agents have no client-facing channel and never release work directly to clients.
          </p>
        </div>
        <div className="ux-legal-header-actions">
          {activeView === "agents" && (
            <button
              type="button"
              className="secondary"
              onClick={() => void loadAll()}
              disabled={loading}
            >
              <RefreshCw size={14} aria-hidden="true" />
              {loading ? "Refreshing…" : "Refresh"}
            </button>
          )}
        </div>
      </header>

      <div
        className="ux-legal-filter-bar"
        role="group"
        aria-label="Firm legal agent workspace views"
        data-testid="legal-agents-view-toggle"
      >
        <button
          type="button"
          className="ux-legal-filter-btn"
          aria-pressed={activeView === "agents"}
          data-testid="legal-view-toggle-agents"
          onClick={() => setActiveView("agents")}
        >
          Agents &amp; Work Orders
        </button>
        <button
          type="button"
          className="ux-legal-filter-btn"
          aria-pressed={activeView === "phases"}
          data-testid="legal-view-toggle-phases"
          onClick={() => setActiveView("phases")}
        >
          Work Plans &amp; Phases (M9/M10)
        </button>
      </div>

      {activeView === "phases" ? (
        <LegalAgentsPhasesPanel
          firmId={firmId}
          profileId={profileId}
          matterId={matterId}
          onChanged={onChanged}
        />
      ) : (
        <>
          {error && (
            <div className="error" role="alert">
              {error}
            </div>
          )}
          {notice && (
            <div className="fact-notice" role="status">
              {notice}
            </div>
          )}

          {/* ===================================================================
              Section 1 — Firm Legal Agents
              =================================================================== */}
      <section className="ux-legal-section" aria-labelledby="legal-agents-heading">
        <div className="ux-legal-section-head">
          <div>
            <h3 id="legal-agents-heading">1. Firm Legal Agents</h3>
            <p className="ux-legal-section-desc">
              Platform-supplied specialist agents bound to one task type each. Task types in{" "}
              <strong>draft</strong> are not yet enabled for live execution.
            </p>
          </div>
          <button
            type="button"
            className="secondary"
            onClick={() => setShowProvisionForm((open) => !open)}
            aria-expanded={showProvisionForm}
          >
            <Plus size={14} aria-hidden="true" />
            {showProvisionForm ? "Close provision form" : "Provision legal agents"}
          </button>
        </div>

        {showProvisionForm && (
          <form
            className="ux-legal-form"
            onSubmit={handleProvisionSubmit}
            data-testid="provision-legal-agent-form"
          >
            <h4 className="ux-legal-form-title">Provision firm legal agents</h4>
            <div className="ux-legal-form-grid">
              <label className="ux-legal-field">
                <span>Verified profile ID</span>
                <input
                  type="text"
                  value={provisionProfileId}
                  onChange={(e) => setProvisionProfileId(e.target.value)}
                  placeholder="profile-id"
                  required
                />
              </label>
              <label className="ux-legal-field">
                <span>Platform capability version ID (optional)</span>
                <input
                  type="text"
                  value={provisionCapabilityId}
                  onChange={(e) => setProvisionCapabilityId(e.target.value)}
                  placeholder="Defaults to platform capability"
                />
              </label>
            </div>
            <p className="ux-legal-agent-explanation">
              Only platform-supplied capabilities are accepted. Newly provisioned task types start
              in <strong>draft</strong> and cannot run live work orders until enabled for approved
              scopes.
            </p>
            <div className="ux-legal-form-actions">
              <button
                type="button"
                className="secondary"
                onClick={() => setShowProvisionForm(false)}
                disabled={provisioning}
              >
                Cancel
              </button>
              <button type="submit" className="primary" disabled={provisioning}>
                {provisioning ? "Provisioning…" : "Provision legal agents"}
              </button>
            </div>
          </form>
        )}

        {loading && agents.length === 0 ? (
          <p className="ux-legal-empty">Loading firm legal agents…</p>
        ) : agents.length === 0 ? (
          <p className="ux-legal-empty">
            No firm legal agents provisioned yet. Use &ldquo;Provision legal agents&rdquo; with a
            verified, published profile ID to create your firm&apos;s private specialist agents.
          </p>
        ) : (
          <div className="ux-legal-agent-grid" data-testid="legal-agents-list">
            {agents.map((agent) => {
              const statusInfo = getCapabilityStatusInfo(agent);
              const isOperatorSuspended =
                agent.status === "suspended" ||
                agent.capability_state === "suspended" ||
                agent.task_type_state === "suspended";
              const isPaused = agent.status === "paused";
              const busy = busyAgentId === agent.id;

              return (
                <article
                  key={agent.id}
                  className="ux-legal-agent-card"
                  data-testid={`legal-agent-card-${agent.task_type}`}
                >
                  <div>
                    <div className="ux-legal-agent-card-top">
                      <div>
                        <h4 className="ux-legal-agent-title">{agent.display_name}</h4>
                        <p className="ux-legal-agent-task">{getTaskTypeLabel(agent.task_type)}</p>
                      </div>
                      <span className={badgeClass(statusInfo.tone)}>{statusInfo.badgeLabel}</span>
                    </div>

                    <p className="ux-legal-agent-explanation">{statusInfo.explanation}</p>
                  </div>

                  <ul className="ux-legal-meta-list" aria-label="Agent capability metadata">
                    <li className="ux-legal-meta-chip">
                      <Lock size={11} aria-hidden="true" />
                      Firm-private · No client channel
                    </li>
                    <li className="ux-legal-meta-chip">
                      Capability: {agent.capability_state} / Task: {agent.task_type_state}
                    </li>
                    {agent.capability_version && (
                      <li className="ux-legal-meta-chip">Version: {agent.capability_version}</li>
                    )}
                    <li className="ux-legal-meta-chip">
                      {agent.enabled_scopes.length > 0
                        ? `Scopes: ${agent.enabled_scopes
                            .map((s) => `${s.jurisdiction} (${s.source_scope})`)
                            .join(", ")}`
                        : "No enabled scopes yet"}
                    </li>
                  </ul>

                  <div className="ux-legal-agent-actions">
                    <span className="muted small">Instance: {agent.status}</span>
                    {isOperatorSuspended ? (
                      <button
                        type="button"
                        className="secondary"
                        disabled
                        title="Only a platform operator can lift a capability or agent suspension."
                      >
                        <ShieldAlert size={14} aria-hidden="true" />
                        Operator suspended
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => void handleTogglePause(agent)}
                        disabled={busy}
                      >
                        {isPaused ? (
                          <>
                            <Play size={14} aria-hidden="true" />
                            {busy ? "Resuming…" : "Resume"}
                          </>
                        ) : (
                          <>
                            <Pause size={14} aria-hidden="true" />
                            {busy ? "Pausing…" : "Pause"}
                          </>
                        )}
                      </button>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {/* ===================================================================
          Section 2 — Work Orders
          =================================================================== */}
      <section className="ux-legal-section" aria-labelledby="work-orders-heading">
        <div className="ux-legal-section-head">
          <div>
            <h3 id="work-orders-heading">2. Work Orders</h3>
            <p className="ux-legal-section-desc">
              Typed, bounded assignments executed under inherited firm authority and explicit
              budget ceilings. Outputs are always firm-private.
            </p>
          </div>
          <button
            type="button"
            className="primary"
            onClick={() => setShowOrderForm((open) => !open)}
            aria-expanded={showOrderForm}
          >
            <Plus size={14} aria-hidden="true" />
            {showOrderForm ? "Close work order form" : "New work order"}
          </button>
        </div>

        {showOrderForm && (
          <form
            className="ux-legal-form"
            onSubmit={handleCreateWorkOrder}
            data-testid="submit-work-order-form"
          >
            <h4 className="ux-legal-form-title">Submit new legal work order</h4>

            {selectedAgent && selectedAgentStatus && !selectedAgentStatus.canAcceptWorkOrders && (
              <div className="ux-legal-banner ux-legal-banner--private" role="note">
                <div>
                  <span className="ux-legal-banner-title">
                    <AlertTriangle size={15} aria-hidden="true" />
                    {selectedAgentStatus.badgeLabel}
                  </span>
                  <p className="ux-legal-banner-detail">{selectedAgentStatus.explanation}</p>
                </div>
              </div>
            )}

            <div className="ux-legal-form-grid">
              <label className="ux-legal-field ux-legal-field--full">
                <span>Legal agent instance</span>
                <select
                  value={selectedInstanceId}
                  onChange={(e) => setSelectedInstanceId(e.target.value)}
                  required
                >
                  <option value="">Select a legal agent…</option>
                  {agents.map((agent) => {
                    const info = getCapabilityStatusInfo(agent);
                    return (
                      <option key={agent.id} value={agent.id}>
                        {agent.display_name} — {getTaskTypeLabel(agent.task_type)} ({info.badgeLabel})
                      </option>
                    );
                  })}
                </select>
              </label>

              <label className="ux-legal-field">
                <span>Matter ID</span>
                <input
                  type="text"
                  value={orderMatterId}
                  onChange={(e) => setOrderMatterId(e.target.value)}
                  placeholder="matter-id"
                  required
                />
              </label>

              <label className="ux-legal-field">
                <span>Represented party</span>
                <input
                  type="text"
                  value={orderParty}
                  onChange={(e) => setOrderParty(e.target.value)}
                  placeholder="e.g. Acme Holdings Ltd"
                  required
                />
              </label>

              <label className="ux-legal-field">
                <span>Jurisdiction</span>
                <input
                  type="text"
                  value={orderJurisdiction}
                  onChange={(e) => setOrderJurisdiction(e.target.value)}
                  placeholder="e.g. uk, us-ny"
                  required
                />
              </label>

              <label className="ux-legal-field">
                <span>Desired output</span>
                <input
                  type="text"
                  value={orderDesiredOutput}
                  onChange={(e) => setOrderDesiredOutput(e.target.value)}
                  placeholder="e.g. legal_memo, redline_clause"
                  required
                />
              </label>

              <label className="ux-legal-field">
                <span>Source scope</span>
                <input
                  type="text"
                  value={orderSourceScope}
                  onChange={(e) => setOrderSourceScope(e.target.value)}
                  placeholder="official"
                />
              </label>

              <label className="ux-legal-field">
                <span>Deadline (optional)</span>
                <input
                  type="datetime-local"
                  value={orderDeadline}
                  onChange={(e) => setOrderDeadline(e.target.value)}
                />
              </label>

              <label className="ux-legal-field">
                <span>Max budget in USD (optional)</span>
                <input
                  type="number"
                  min="0.01"
                  step="0.01"
                  value={orderBudgetUsd}
                  onChange={(e) => setOrderBudgetUsd(e.target.value)}
                  placeholder="e.g. 0.50"
                />
              </label>

              <label className="ux-legal-field">
                <span>Max tokens (optional)</span>
                <input
                  type="number"
                  min="1"
                  step="1"
                  value={orderBudgetTokens}
                  onChange={(e) => setOrderBudgetTokens(e.target.value)}
                  placeholder="e.g. 100000"
                />
              </label>

              <label className="ux-legal-field ux-legal-field--full">
                <span>Instructions</span>
                <textarea
                  rows={3}
                  value={orderInstruction}
                  onChange={(e) => setOrderInstruction(e.target.value)}
                  placeholder="Describe the bounded legal task, target clauses or questions, and review focus."
                  required
                />
              </label>
            </div>

            <div className="ux-legal-form-actions">
              <button
                type="button"
                className="secondary"
                onClick={() => setShowOrderForm(false)}
                disabled={submittingOrder}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="primary"
                disabled={submittingOrder || !selectedInstanceId}
              >
                {submittingOrder ? "Submitting…" : "Submit work order"}
              </button>
            </div>
          </form>
        )}

        <div className="ux-legal-filter-bar" role="group" aria-label="Filter work orders by status">
          {WORK_ORDER_FILTERS.map((filter) => {
            const count =
              filter.id === "all"
                ? workOrders.length
                : filter.id === "paused"
                  ? workOrders.filter((o) => Boolean(o.paused_at)).length
                  : workOrders.filter((o) => o.state === filter.id).length;
            return (
              <button
                key={filter.id}
                type="button"
                className="ux-legal-filter-btn"
                aria-pressed={statusFilter === filter.id}
                onClick={() => setStatusFilter(filter.id)}
              >
                {filter.label} ({count})
              </button>
            );
          })}
        </div>

        {loading && workOrders.length === 0 ? (
          <p className="ux-legal-empty">Loading work orders…</p>
        ) : filteredOrders.length === 0 ? (
          <p className="ux-legal-empty">
            No work orders match the current filter.
          </p>
        ) : (
          <div className="ux-legal-orders-list" data-testid="work-orders-list">
            {filteredOrders.map((order) => {
              const isTerminal = WORK_ORDER_TERMINAL_STATES.has(order.state);
              const isWaitingClarification =
                order.state === "waiting_clarification" && !order.paused_at;
              const linkedProductId = resolveWorkOrderProductId(order);
              const busy = busyOrderId === order.id;

              return (
                <article
                  key={order.id}
                  className="ux-legal-order-card"
                  data-selected={selectedOrderId === order.id}
                  data-testid={`work-order-card-${order.id}`}
                >
                  <div className="ux-legal-order-head">
                    <div className="ux-legal-order-title-group">
                      <h4 className="ux-legal-order-title">
                        {getTaskTypeLabel(order.task_type)}
                      </h4>
                      <span className={badgeClass(getStatusBadgeTone(order.state))}>
                        {formatWorkOrderStateLabel(order.state)}
                      </span>
                      {order.paused_at && (
                        <span className={badgeClass("warning")}>Paused</span>
                      )}
                    </div>
                    <span className="ux-legal-mono muted">Order {order.id}</span>
                  </div>

                  <p className="ux-legal-order-instruction">{order.instruction}</p>

                  <div className="ux-legal-order-stats">
                    <div className="ux-legal-stat">
                      <span className="ux-legal-stat-label">Matter &amp; Scope</span>
                      <span className="ux-legal-stat-value">
                        {order.matter_id} · {order.jurisdiction} · {order.represented_party}
                      </span>
                    </div>
                    <div className="ux-legal-stat">
                      <span className="ux-legal-stat-label">Budget (USD)</span>
                      <span className="ux-legal-stat-value">
                        {formatBudgetSummary(
                          order.budget_used_cost_usd_nanos,
                          order.budget_reserved_cost_usd_nanos,
                          order.budget_max_cost_usd_nanos,
                        )}
                      </span>
                    </div>
                    <div className="ux-legal-stat">
                      <span className="ux-legal-stat-label">Tokens</span>
                      <span className="ux-legal-stat-value">
                        Used {formatTokenCount(order.budget_used_tokens)} / Reserved{" "}
                        {formatTokenCount(order.budget_reserved_tokens)} / Cap{" "}
                        {formatTokenCount(order.budget_max_tokens)}
                      </span>
                    </div>
                    <div className="ux-legal-stat">
                      <span className="ux-legal-stat-label">Deadline</span>
                      <span className="ux-legal-stat-value">
                        {formatDateTime(order.deadline_at)}
                      </span>
                    </div>
                    {order.state_reason && (
                      <div className="ux-legal-stat">
                        <span className="ux-legal-stat-label">Waiting / state reason</span>
                        <span className="ux-legal-stat-value">
                          {order.state_reason.replace(/_/g, " ")}
                        </span>
                      </div>
                    )}
                    <div className="ux-legal-stat">
                      <span className="ux-legal-stat-label">Clarifications</span>
                      <span className="ux-legal-stat-value">
                        {order.clarification_rounds_used} / {order.max_clarification_rounds} rounds
                      </span>
                    </div>
                  </div>

                  {isWaitingClarification && (
                    <div
                      className="ux-legal-clarification-box"
                      data-testid={`clarification-box-${order.id}`}
                    >
                      <span className="ux-legal-banner-title">
                        <MessageSquareReply size={14} aria-hidden="true" />
                        Clarification requested by legal agent
                      </span>

                      {order.clarifications.length > 0 && (
                        <ul className="ux-legal-clarification-history">
                          {order.clarifications.map((entry) => (
                            <li key={entry.id} className="ux-legal-clarification-item">
                              <strong>
                                Round {entry.round} (
                                {entry.direction === "question" ? "Legal agent" : "Firm reply"}):
                              </strong>{" "}
                              {entry.text}
                            </li>
                          ))}
                        </ul>
                      )}

                      <form
                        className="ux-legal-clarification-form"
                        onSubmit={(e) => void handleClarificationReply(order, e)}
                      >
                        <label className="ux-legal-field">
                          <span>Clarification reply (firm-internal only)</span>
                          <textarea
                            rows={2}
                            value={clarificationDrafts[order.id] ?? ""}
                            onChange={(e) =>
                              setClarificationDrafts((prev) => ({
                                ...prev,
                                [order.id]: e.target.value,
                              }))
                            }
                            placeholder="Answer the legal agent's question to resume execution…"
                            required
                          />
                        </label>
                        <div className="ux-legal-form-actions">
                          <button
                            type="submit"
                            className="primary"
                            disabled={busy || !(clarificationDrafts[order.id] ?? "").trim()}
                          >
                            {busy ? "Sending…" : "Send clarification reply"}
                          </button>
                        </div>
                      </form>
                    </div>
                  )}

                  {completingOrderId === order.id && !isTerminal && (
                    <form
                      className="ux-legal-form"
                      data-testid={`complete-work-order-form-${order.id}`}
                      onSubmit={(e) => void handleCompleteOrder(order, e)}
                    >
                      <h5 className="ux-legal-form-title">
                        Record firm-private work product completion
                      </h5>
                      <div className="ux-legal-form-grid">
                        <label className="ux-legal-field">
                          <span>Completion status</span>
                          <select
                            aria-label="Completion status"
                            value={completionStatus}
                            onChange={(e) =>
                              setCompletionStatus(e.target.value as WorkProductStatus)
                            }
                          >
                            <option value="complete">Complete</option>
                            <option value="partial">Partial</option>
                            <option value="no_supported_result">No supported result</option>
                          </select>
                        </label>
                        <label className="ux-legal-field ux-legal-field--full">
                          <span>Work product summary (firm-private)</span>
                          <textarea
                            aria-label="Work product summary"
                            rows={3}
                            value={completionSummary}
                            onChange={(e) => setCompletionSummary(e.target.value)}
                            placeholder="Summarize the AI-prepared findings for internal lawyer review."
                            required
                          />
                        </label>
                        <label className="ux-legal-field">
                          <span>Limitations (one per line, optional)</span>
                          <textarea
                            aria-label="Completion limitations"
                            rows={2}
                            value={completionLimits}
                            onChange={(e) => setCompletionLimits(e.target.value)}
                          />
                        </label>
                        <label className="ux-legal-field">
                          <span>Unresolved issues (one per line, optional)</span>
                          <textarea
                            aria-label="Completion unresolved issues"
                            rows={2}
                            value={completionUnresolved}
                            onChange={(e) => setCompletionUnresolved(e.target.value)}
                          />
                        </label>
                      </div>
                      <div className="ux-legal-form-actions">
                        <button
                          type="button"
                          className="secondary"
                          onClick={() => setCompletingOrderId(null)}
                          disabled={busy}
                        >
                          Cancel
                        </button>
                        <button
                          type="submit"
                          className="primary"
                          disabled={busy || !completionSummary.trim()}
                        >
                          <CheckCircle2 size={14} aria-hidden="true" />
                          {busy ? "Recording…" : "Complete work order"}
                        </button>
                      </div>
                    </form>
                  )}

                  <div className="ux-legal-order-actions">
                    <div className="ux-legal-product-actions">
                      {(order.state === "delivered" || linkedProductId) && (
                        <button
                          type="button"
                          className="secondary"
                          onClick={() => handleSelectWorkOrder(order)}
                        >
                          {selectedOrderId === order.id
                            ? "Selected in viewer"
                            : "Inspect firm-private work product"}
                        </button>
                      )}
                      {!isTerminal && (
                        <button
                          type="button"
                          className="secondary"
                          onClick={() => openCompleteForm(order)}
                          disabled={busy}
                        >
                          <CheckCircle2 size={14} aria-hidden="true" />
                          {completingOrderId === order.id ? "Close completion" : "Record completion"}
                        </button>
                      )}
                    </div>

                    {!isTerminal && (
                      <button
                        type="button"
                        className="secondary danger"
                        onClick={() => void handleCancelOrder(order)}
                        disabled={busy}
                      >
                        <XCircle size={14} aria-hidden="true" />
                        {busy ? "Cancelling…" : "Cancel work order"}
                      </button>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {/* ===================================================================
          Section 3 — Firm-Private Work Product Viewer
          =================================================================== */}
      <section
        className="ux-legal-section"
        aria-labelledby="work-product-viewer-heading"
        data-testid="work-product-viewer"
      >
        <div className="ux-legal-section-head">
          <div>
            <h3 id="work-product-viewer-heading">3. Firm-Private Work Product Viewer</h3>
            <p className="ux-legal-section-desc">
              Inspect AI-prepared legal work products with live staleness verification and
              proposed-only tracked-change DOCX export.
            </p>
          </div>
        </div>

        <div
          className="ux-legal-banner ux-legal-banner--private"
          role="note"
          data-testid="firm-private-banner"
        >
          <div>
            <span className="ux-legal-banner-title">
              <Lock size={15} aria-hidden="true" />
              {FIRM_PRIVATE_WORK_PRODUCT_BANNER}
            </span>
            <p className="ux-legal-banner-detail">
              Every output below is AI-prepared and unreviewed until a lawyer independently verifies
              and adopts it. Nothing here is ever sent automatically to clients.
            </p>
          </div>
        </div>

        <form
          className="ux-legal-product-lookup"
          onSubmit={(e) => {
            e.preventDefault();
            void loadWorkProduct(productIdInput);
          }}
        >
          <label className="ux-legal-field">
            <span>
              Work product ID
              {selectedOrder ? ` (selected order: ${selectedOrder.id})` : ""}
            </span>
            <input
              type="text"
              value={productIdInput}
              onChange={(e) => setProductIdInput(e.target.value)}
              placeholder="Select a delivered work order or enter a work product ID"
            />
          </label>
          <button
            type="submit"
            className="secondary"
            disabled={loadingProduct || !productIdInput.trim()}
          >
            {loadingProduct ? "Checking…" : "Load work product"}
          </button>
        </form>

        {productError && (
          <div className="error" role="alert">
            {productError}
          </div>
        )}

        {docxDownloadNotice && (
          <div className="fact-notice" role="status">
            {docxDownloadNotice}
          </div>
        )}

        {loadingProduct ? (
          <p className="ux-legal-empty">Running live freshness check and loading work product…</p>
        ) : !workProduct ? (
          <p className="ux-legal-empty">
            Select a delivered work order or load a work product ID to inspect its firm-private
            content and live freshness status.
          </p>
        ) : (
          <div className="ux-legal-product-body" data-testid="work-product-detail">
            {productFreshness && (
              <div
                className={
                  productFreshness.isStale
                    ? "ux-legal-banner ux-legal-banner--danger"
                    : "ux-legal-banner ux-legal-banner--success"
                }
                role={productFreshness.isStale ? "alert" : "status"}
                data-testid="work-product-freshness"
              >
                <div>
                  <span className="ux-legal-banner-title">
                    {productFreshness.isStale ? (
                      <FileWarning size={15} aria-hidden="true" />
                    ) : (
                      <CheckCircle2 size={15} aria-hidden="true" />
                    )}
                    {productFreshness.badgeLabel}
                  </span>
                  <p className="ux-legal-banner-detail">
                    {productFreshness.explanation}
                    {workProduct.invalidated_at
                      ? ` Invalidated at ${formatDateTime(workProduct.invalidated_at)}.`
                      : ""}
                  </p>
                </div>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => void loadWorkProduct(workProduct.id)}
                  disabled={loadingProduct}
                >
                  <RefreshCw size={14} aria-hidden="true" />
                  Re-check freshness
                </button>
              </div>
            )}

            <div className="ux-legal-product-toolbar">
              <div className="ux-legal-product-badges">
                <span className={badgeClass(getStatusBadgeTone(workProduct.status))}>
                  Status: {workProduct.status.replace(/_/g, " ")}
                </span>
                <span className={badgeClass("info")}>
                  {getTaskTypeLabel(workProduct.task_type)} · v{workProduct.product_version}
                </span>
                {workProduct.ai_prepared && (
                  <span className={badgeClass("neutral")}>AI-prepared</span>
                )}
                <span className={badgeClass(workProduct.human_reviewed ? "success" : "warning")}>
                  {workProduct.human_reviewed ? "Human-reviewed" : "Not human-reviewed"}
                </span>
              </div>

              <div className="ux-legal-product-actions">
                <button
                  type="button"
                  className="primary"
                  onClick={() => void handleDownloadDocx()}
                  disabled={
                    downloadingDocx || !productFreshness?.canExportDocx
                  }
                  title={
                    productFreshness?.isStale
                      ? "Export is blocked because this work product is stale or invalidated."
                      : !workProduct.has_docx_export
                        ? "This work product does not include a tracked-change DOCX redline payload."
                        : "Download proposed tracked-change redline (.docx)"
                  }
                >
                  <Download size={14} aria-hidden="true" />
                  {downloadingDocx ? "Preparing .docx…" : "Download tracked-change .docx"}
                </button>
              </div>
            </div>

            {productSummary && (
              <div className="ux-legal-product-block">
                <h4>Summary</h4>
                <p className="plain-message">{productSummary}</p>
              </div>
            )}

            {productSections.length > 0 && (
              <div className="ux-legal-product-block">
                <h4>Sections</h4>
                {productSections.map((section, idx) => (
                  <div key={`${section.title}-${idx}`}>
                    <strong>{section.title}</strong>
                    <p className="plain-message">{section.content}</p>
                  </div>
                ))}
              </div>
            )}

            {productRedlines.length > 0 && (
              <div className="ux-legal-product-block">
                <h4>Proposed redlines (not operative text)</h4>
                <div className="ux-legal-redline-list">
                  {productRedlines.map((change, idx) => {
                    const kind = (change.kind ?? "equal").toLowerCase();
                    return (
                      <div key={idx} className="ux-legal-redline-item">
                        {kind === "ins" ? (
                          <ins className="ux-legal-redline-ins">{change.text ?? ""}</ins>
                        ) : kind === "del" ? (
                          <del className="ux-legal-redline-del">{change.text ?? ""}</del>
                        ) : (
                          <span>{change.text ?? ""}</span>
                        )}
                        {change.comment && (
                          <div className="ux-legal-redline-comment">
                            Comment ({change.author ?? "AI Legal Agent"}): {change.comment}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="ux-legal-product-block">
              <h4>Evidence ({workProduct.evidence.length})</h4>
              {workProduct.evidence.length === 0 ? (
                <p className="muted small">No structured evidence citations attached.</p>
              ) : (
                workProduct.evidence.map((item, idx) => {
                  const formatted = formatEvidenceItem(item, idx);
                  return (
                    <div key={idx} className="ux-legal-evidence-card">
                      <strong>{formatted.title}</strong>
                      <span className="plain-message">{formatted.detail}</span>
                      {formatted.meta && <span className="muted small">{formatted.meta}</span>}
                    </div>
                  );
                })
              )}
            </div>

            {(workProduct.limits.length > 0 || workProduct.unresolved_issues.length > 0) && (
              <div className="ux-legal-product-block">
                <h4>Limitations &amp; unresolved issues</h4>
                {workProduct.limits.length > 0 && (
                  <>
                    <strong className="small">Limitations</strong>
                    <ul className="ux-legal-list">
                      {workProduct.limits.map((lim, idx) => (
                        <li key={idx}>{lim}</li>
                      ))}
                    </ul>
                  </>
                )}
                {workProduct.unresolved_issues.length > 0 && (
                  <>
                    <strong className="small">Unresolved issues</strong>
                    <ul className="ux-legal-list">
                      {workProduct.unresolved_issues.map((issue, idx) => (
                        <li key={idx}>{issue}</li>
                      ))}
                    </ul>
                  </>
                )}
              </div>
            )}

            <div className="ux-legal-order-stats">
              <div className="ux-legal-stat">
                <span className="ux-legal-stat-label">Work product ID</span>
                <span className="ux-legal-stat-value ux-legal-mono">{workProduct.id}</span>
              </div>
              <div className="ux-legal-stat">
                <span className="ux-legal-stat-label">Work order</span>
                <span className="ux-legal-stat-value ux-legal-mono">
                  {workProduct.work_order_id} (rev {workProduct.work_order_revision})
                </span>
              </div>
              <div className="ux-legal-stat">
                <span className="ux-legal-stat-label">Usage</span>
                <span className="ux-legal-stat-value">
                  {typeof workProduct.usage?.cost_usd_nanos === "number"
                    ? formatUsdNanos(workProduct.usage.cost_usd_nanos)
                    : "—"}
                  {" · "}
                  {typeof workProduct.usage?.tokens_used === "number"
                    ? formatTokenCount(workProduct.usage.tokens_used)
                    : "—"}
                </span>
              </div>
              <div className="ux-legal-stat">
                <span className="ux-legal-stat-label">Manifest hash</span>
                <span className="ux-legal-stat-value ux-legal-mono">
                  {workProduct.manifest_hash}
                </span>
              </div>
              <div className="ux-legal-stat">
                <span className="ux-legal-stat-label">Content hash</span>
                <span className="ux-legal-stat-value ux-legal-mono">
                  {workProduct.content_hash}
                </span>
              </div>
            </div>
          </div>
        )}
      </section>
        </>
      )}
    </div>
  );
}
