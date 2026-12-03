import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardList,
  Download,
  FileText,
  FileWarning,
  Lock,
  MessageSquareReply,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Scale,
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
import { api, type Profile } from "../lib/api";
import { listReferableMatters, type ReferableMatter } from "../lib/referralsApi";
import { EmptyState } from "./EmptyState";
import { LegalAgentsPhasesPanel } from "./LegalAgentsPhasesPanel";
import { MatterField, ProfileField, workOrderOptionLabel } from "./LegalFormPickers";
import { Skeleton } from "./Skeleton";
import "../styles/ux-legal-agents.css";

export interface LegalAgentsPanelProps {
  firmId?: string;
  profileId?: string;
  matterId?: string;
  onChanged?: () => void;
  /** The practice's own agent profiles, offered by name in the forms. */
  profiles?: Profile[];
  loadProfiles?: () => Promise<Profile[]>;
  /** Matters the practice already knows about, offered by name in the forms. */
  loadMatters?: (profileId: string) => Promise<{ matters: ReferableMatter[] }>;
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
  { id: "waiting_clarification", label: "Waiting for clarification" },
  { id: "delivered", label: "Delivered" },
  { id: "paused", label: "Paused" },
  { id: "cancelled", label: "Cancelled" },
  { id: "invalidated", label: "Invalidated" },
];

export const FIRM_PRIVATE_WORK_PRODUCT_BANNER =
  "Firm-private work product — never released directly to clients";

// Until the person belongs to a firm, the lists answer 404 (so outsiders cannot
// tell which agents exist). For them that means "none yet", not an error: on
// 2026-11-26 a new practice showed "Resource not accessible" above its empty state.
function noneBeforeFirm(err: unknown): never[] {
  if ((err as { status?: unknown } | null)?.status === 404) return [];
  throw err;
}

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

// Status pill from the shared design system (`.pill` in styles.css). Neutral
// has no modifier.
export function pillClass(tone: StatusBadgeTone): string {
  return tone === "neutral" ? "pill" : `pill pill--${tone}`;
}

// Raw codes such as "matter_documents" read as plain words.
export function humanizeCode(raw: string | null | undefined): string {
  const spaced = (raw ?? "").replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
  return spaced ? spaced.charAt(0).toUpperCase() + spaced.slice(1) : "";
}

// Short, sentence-case status for an agent card. The longer wording stays in
// the plain sentence below the pill (statusInfo.explanation).
function agentStatusPill(
  agent: LegalAgentCard,
  info: ReturnType<typeof getCapabilityStatusInfo>,
): { label: string; tone: StatusBadgeTone } {
  switch (info.code) {
    case "suspended":
      return { label: "Suspended", tone: "danger" };
    case "evaluated":
      return { label: "Evaluated", tone: "warning" };
    case "paused":
      return { label: "Paused", tone: "warning" };
    case "enabled":
      return { label: "Enabled", tone: "success" };
    case "draft":
    default:
      return agent.task_type_state !== "draft" && agent.capability_state !== "draft"
        ? { label: "No active scopes", tone: "warning" }
        : { label: "Draft", tone: "warning" };
  }
}

// Work order states mapped to the pill meanings used across the app.
function workOrderTone(state: string): StatusBadgeTone {
  switch (state) {
    case "cancelled":
      return "neutral";
    case "proposed":
    case "returned":
      return "warning";
    case "submitted":
    case "working":
      return "info";
    default:
      return getStatusBadgeTone(state);
  }
}

function scopeLabel(scope: { jurisdiction: string; source_scope: string }): string {
  const source = scope.source_scope === "official"
    ? "official sources"
    : (humanizeCode(scope.source_scope) || "any source").toLowerCase();
  return `${scope.jurisdiction} (${source})`;
}

function instanceStateLabel(status: string): string {
  switch (status) {
    case "active":
      return "Active";
    case "paused":
      return "Paused by your firm";
    case "suspended":
      return "Suspended by the platform";
    default:
      return humanizeCode(status) || "Unknown";
  }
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
  profiles: profilesProp,
  loadProfiles = api.myProfiles,
  loadMatters = listReferableMatters,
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

  // Pickers: the practice's profiles and the matters it knows about. Either can
  // be unavailable, in which case the forms keep a typed ID field.
  const [profiles, setProfiles] = useState<Profile[]>(profilesProp ?? []);
  const [matters, setMatters] = useState<ReferableMatter[] | null>(null);
  const [typingProductId, setTypingProductId] = useState(false);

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
    if (profilesProp) {
      setProfiles(profilesProp);
      return;
    }
    let active = true;
    Promise.resolve()
      .then(() => loadProfiles())
      .then((loaded) => {
        if (active && Array.isArray(loaded)) setProfiles(loaded);
      })
      .catch(() => {
        // No profiles listed: the forms keep a typed profile ID.
      });
    return () => {
      active = false;
    };
  }, [profilesProp, loadProfiles]);

  const pickerProfileId = profileId || profiles[0]?.id || "";
  useEffect(() => {
    if (!pickerProfileId) {
      setMatters(null);
      return;
    }
    let active = true;
    Promise.resolve()
      .then(() => loadMatters(pickerProfileId))
      .then((res) => {
        if (active) setMatters(Array.isArray(res?.matters) ? res.matters : null);
      })
      .catch(() => {
        if (active) setMatters(null);
      });
    return () => {
      active = false;
    };
  }, [pickerProfileId, loadMatters]);

  useEffect(() => {
    if (matterId) setOrderMatterId(matterId);
  }, [matterId]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [loadedAgents, loadedOrders] = await Promise.all([
        listLegalAgents(profileId).catch(noneBeforeFirm),
        listWorkOrders(matterId ? { matter_id: matterId } : undefined).catch(noneBeforeFirm),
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
      setError("Choose the verified profile to provision firm legal agents for.");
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
      setError("Matter, represented party, jurisdiction, and instructions are required.");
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

  // Delivered work orders that already link a work product, offered by name.
  const productChoices = useMemo(() => {
    const seen = new Set<string>();
    const out: Array<{ productId: string; label: string }> = [];
    for (const order of workOrders) {
      const productId = resolveWorkOrderProductId(order);
      if (!productId || seen.has(productId)) continue;
      seen.add(productId);
      out.push({ productId, label: workOrderOptionLabel(order) });
    }
    return out;
  }, [workOrders]);

  return (
    <div className="ux-legal-panel" data-testid="legal-agents-panel" data-firm-id={firmId ?? ""}>
      <div className="ux-legal-intro">
        <p className="ux-legal-lede">
          Legal work is done by agents that work only for your firm: they prepare research, reviews
          and drafts for your lawyers. Clients never talk to them, and their work never goes to a
          client directly. The agents that answer clients are under Client Agents.
        </p>
        <div
          className="ux-legal-segmented"
          role="group"
          aria-label="Legal agent views"
          data-testid="legal-agents-view-toggle"
        >
          <button
            type="button"
            className="ux-legal-segment"
            aria-pressed={activeView === "agents"}
            data-testid="legal-view-toggle-agents"
            onClick={() => setActiveView("agents")}
          >
            Agents and work orders
          </button>
          <button
            type="button"
            className="ux-legal-segment"
            aria-pressed={activeView === "phases"}
            data-testid="legal-view-toggle-phases"
            onClick={() => setActiveView("phases")}
          >
            Work plans and phases
          </button>
        </div>
      </div>

      {activeView === "phases" ? (
        <LegalAgentsPhasesPanel
          firmId={firmId}
          profileId={profileId}
          matterId={matterId}
          onChanged={onChanged}
          profiles={profiles}
          matters={matters}
          workOrders={workOrders}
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

          {/* Section 1 — Firm legal agents */}
          <section className="console-step ux-legal-section" aria-labelledby="legal-agents-heading">
            <div className="console-step-head">
              <h2 id="legal-agents-heading">Your Legal Work Agents</h2>
              <div className="ux-legal-head-actions">
                <button
                  type="button"
                  className="ux-legal-quiet-btn"
                  onClick={() => void loadAll()}
                  disabled={loading}
                >
                  <RefreshCw size={14} aria-hidden="true" />
                  {loading ? "Refreshing…" : "Refresh"}
                </button>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setShowProvisionForm((open) => !open)}
                  aria-expanded={showProvisionForm}
                >
                  <Plus size={16} aria-hidden="true" />
                  {showProvisionForm ? "Close provision form" : "Provision legal agents"}
                </button>
              </div>
            </div>
            <p className="muted">
              Each agent handles one kind of task. An agent in draft can&apos;t take work orders
              until the platform enables it for your jurisdictions.
            </p>

            {showProvisionForm && (
              <form
                className="ux-legal-form"
                onSubmit={handleProvisionSubmit}
                data-testid="provision-legal-agent-form"
              >
                <h3 className="ux-legal-form-title">Provision firm legal agents</h3>
                <div className="ux-legal-form-grid">
                  <ProfileField
                    label="Verified profile"
                    value={provisionProfileId}
                    onChange={setProvisionProfileId}
                    profiles={profiles}
                    hint="Agents are provisioned for a verified, published profile."
                    required
                  />
                </div>
                <p className="ux-legal-hint">
                  Only platform-supplied capabilities are accepted. New agents start in draft and
                  can&apos;t run live work orders until they are enabled for approved scopes.
                </p>
                <details className="ux-legal-advanced">
                  <summary>Advanced</summary>
                  <div className="ux-legal-form-grid">
                    <label className="ux-legal-field">
                      <span>Platform capability version ID (optional)</span>
                      <input
                        type="text"
                        value={provisionCapabilityId}
                        onChange={(e) => setProvisionCapabilityId(e.target.value)}
                        aria-describedby="provision-capability-hint"
                        autoComplete="off"
                        spellCheck={false}
                      />
                      <span className="ux-legal-field-hint" id="provision-capability-hint">
                        Leave blank to use the current platform capability. Only set this if the
                        platform team gave you a specific version.
                      </span>
                    </label>
                  </div>
                </details>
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
              <Skeleton label="Loading legal agents" variant="cards" count={3} />
            ) : agents.length === 0 ? (
              <EmptyState icon={<Scale size={22} />} title="No legal agents yet">
                Use &ldquo;Provision legal agents&rdquo; with a verified, published profile to
                create your firm&apos;s private specialist agents.
              </EmptyState>
            ) : (
              <div className="ux-legal-agent-grid" data-testid="legal-agents-list">
                {agents.map((agent) => {
                  const statusInfo = getCapabilityStatusInfo(agent);
                  const pill = agentStatusPill(agent, statusInfo);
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
                      <div className="ux-legal-agent-body">
                        <h3 className="ux-legal-agent-title">{agent.display_name}</h3>
                        <div className="ux-legal-agent-meta">
                          <span className="ux-legal-agent-task">
                            {getTaskTypeLabel(agent.task_type)}
                          </span>
                          <span className={pillClass(pill.tone)}>{pill.label}</span>
                        </div>
                        <p className="ux-legal-agent-explanation">{statusInfo.explanation}</p>
                        <p className="ux-legal-agent-scopes">
                          {agent.enabled_scopes.length > 0
                            ? `Works in ${agent.enabled_scopes.map(scopeLabel).join(", ")}`
                            : "No jurisdictions enabled yet"}
                        </p>
                        <p className="ux-legal-private-note">
                          <Lock size={12} aria-hidden="true" />
                          Firm-private · no client channel
                        </p>
                        <details className="tech-details">
                          <summary>Technical details</summary>
                          <dl>
                            {agent.capability_version && (
                              <>
                                <dt>Version</dt>
                                <dd>{agent.capability_version}</dd>
                              </>
                            )}
                            <dt>Capability</dt>
                            <dd>{agent.capability_state}</dd>
                            <dt>Task type</dt>
                            <dd>{agent.task_type_state}</dd>
                            <dt>Instance</dt>
                            <dd>{agent.id}</dd>
                          </dl>
                        </details>
                      </div>

                      <div className="ux-legal-agent-actions">
                        <span className="ux-legal-agent-state">
                          {instanceStateLabel(agent.status)}
                        </span>
                        {isOperatorSuspended ? (
                          <button
                            type="button"
                            className="secondary ux-legal-btn-sm"
                            disabled
                            title="Only a platform operator can lift a capability or agent suspension."
                          >
                            <ShieldAlert size={14} aria-hidden="true" />
                            Operator suspended
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="secondary ux-legal-btn-sm"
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

          {/* Section 2 — Work orders */}
          <section className="console-step ux-legal-section" aria-labelledby="work-orders-heading">
            <div className="console-step-head">
              <h2 id="work-orders-heading">Work orders</h2>
              <div className="ux-legal-head-actions">
                <button
                  type="button"
                  className="primary"
                  onClick={() => setShowOrderForm((open) => !open)}
                  aria-expanded={showOrderForm}
                >
                  <Plus size={16} aria-hidden="true" />
                  {showOrderForm ? "Close work order form" : "New work order"}
                </button>
              </div>
            </div>
            <p className="muted">
              A work order is one bounded task for an agent, with a budget cap. Results stay
              firm-private until a lawyer reviews them.
            </p>

            {showOrderForm && (
              <form
                className="ux-legal-form"
                onSubmit={handleCreateWorkOrder}
                data-testid="submit-work-order-form"
              >
                <h3 className="ux-legal-form-title">New legal work order</h3>

                {selectedAgent && selectedAgentStatus && !selectedAgentStatus.canAcceptWorkOrders && (
                  <div className="ux-legal-banner ux-legal-banner--warning" role="note">
                    <div>
                      <span className="ux-legal-banner-title">
                        <AlertTriangle size={16} aria-hidden="true" />
                        {selectedAgentStatus.badgeLabel}
                      </span>
                      <p className="ux-legal-banner-detail">{selectedAgentStatus.explanation}</p>
                    </div>
                  </div>
                )}

                <div className="ux-legal-form-grid">
                  <label className="ux-legal-field ux-legal-field--full">
                    <span>Legal agent</span>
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

                  <MatterField
                    value={orderMatterId}
                    onChange={setOrderMatterId}
                    matters={matters}
                    required
                  />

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
                    data-empty={count === 0 && filter.id !== "all" ? "true" : undefined}
                    onClick={() => setStatusFilter(filter.id)}
                  >
                    {filter.label} <span className="num">({count})</span>
                  </button>
                );
              })}
            </div>

            {loading && workOrders.length === 0 ? (
              <Skeleton label="Loading work orders" variant="lines" count={3} />
            ) : filteredOrders.length === 0 ? (
              <EmptyState
                icon={<ClipboardList size={22} />}
                title={statusFilter === "all" ? "No work orders yet" : "No work orders match this filter"}
              >
                {statusFilter === "all"
                  ? "Use “New work order” to give an enabled agent a bounded task."
                  : "Choose another status, or All, to see the rest."}
              </EmptyState>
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
                        <h3 className="ux-legal-order-title">
                          {getTaskTypeLabel(order.task_type)}
                        </h3>
                        <span className={pillClass(workOrderTone(order.state))}>
                          {formatWorkOrderStateLabel(order.state)}
                        </span>
                        {order.paused_at && <span className={pillClass("warning")}>Paused</span>}
                      </div>

                      <p className="ux-legal-order-instruction">{order.instruction}</p>

                      <dl className="ux-legal-order-stats">
                        <div className="ux-legal-stat">
                          <dt className="ux-legal-stat-label">Matter</dt>
                          <dd className="ux-legal-stat-value">
                            {order.matter_id} · {order.jurisdiction}
                          </dd>
                        </div>
                        <div className="ux-legal-stat">
                          <dt className="ux-legal-stat-label">Acting for</dt>
                          <dd className="ux-legal-stat-value">{order.represented_party}</dd>
                        </div>
                        <div className="ux-legal-stat">
                          <dt className="ux-legal-stat-label">Budget used</dt>
                          <dd className="ux-legal-stat-value num">
                            {formatUsdNanos(order.budget_used_cost_usd_nanos)} of{" "}
                            {formatUsdNanos(order.budget_max_cost_usd_nanos)}
                          </dd>
                        </div>
                        <div className="ux-legal-stat">
                          <dt className="ux-legal-stat-label">Tokens used</dt>
                          <dd className="ux-legal-stat-value num">
                            {formatTokenCount(order.budget_used_tokens)} of{" "}
                            {formatTokenCount(order.budget_max_tokens).replace(/ tokens$/, "")}
                          </dd>
                        </div>
                        <div className="ux-legal-stat">
                          <dt className="ux-legal-stat-label">Deadline</dt>
                          <dd className="ux-legal-stat-value num">
                            {formatDateTime(order.deadline_at)}
                          </dd>
                        </div>
                        <div className="ux-legal-stat">
                          <dt className="ux-legal-stat-label">Clarifications</dt>
                          <dd className="ux-legal-stat-value num">
                            {order.clarification_rounds_used} of {order.max_clarification_rounds} rounds
                          </dd>
                        </div>
                        {order.state_reason && (
                          <div className="ux-legal-stat ux-legal-stat--wide">
                            <dt className="ux-legal-stat-label">Reason</dt>
                            <dd className="ux-legal-stat-value">{humanizeCode(order.state_reason)}</dd>
                          </div>
                        )}
                      </dl>

                      {isWaitingClarification && (
                        <div
                          className="ux-legal-clarification-box"
                          data-testid={`clarification-box-${order.id}`}
                        >
                          <span className="ux-legal-banner-title">
                            <MessageSquareReply size={16} aria-hidden="true" />
                            The agent asked a question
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
                              <span>Your reply (stays inside the firm)</span>
                              <textarea
                                rows={2}
                                value={clarificationDrafts[order.id] ?? ""}
                                onChange={(e) =>
                                  setClarificationDrafts((prev) => ({
                                    ...prev,
                                    [order.id]: e.target.value,
                                  }))
                                }
                                placeholder="Answer the agent's question so it can carry on…"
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
                          <h4 className="ux-legal-form-title">Record the finished work product</h4>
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
                              <CheckCircle2 size={16} aria-hidden="true" />
                              {busy ? "Recording…" : "Complete work order"}
                            </button>
                          </div>
                        </form>
                      )}

                      <details className="tech-details">
                        <summary>Technical details</summary>
                        <dl>
                          <dt>Work order</dt>
                          <dd>{order.id}</dd>
                          <dt>Budget</dt>
                          <dd>
                            {formatBudgetSummary(
                              order.budget_used_cost_usd_nanos,
                              order.budget_reserved_cost_usd_nanos,
                              order.budget_max_cost_usd_nanos,
                            )}
                          </dd>
                          <dt>Reserved tokens</dt>
                          <dd>{formatTokenCount(order.budget_reserved_tokens)}</dd>
                          <dt>State</dt>
                          <dd>{order.state}</dd>
                        </dl>
                      </details>

                      {((order.state === "delivered" || linkedProductId) || !isTerminal) && (
                        <div className="ux-legal-order-actions">
                          <div className="ux-legal-product-actions">
                            {(order.state === "delivered" || linkedProductId) && (
                              <button
                                type="button"
                                className="secondary ux-legal-btn-sm"
                                onClick={() => handleSelectWorkOrder(order)}
                                aria-pressed={selectedOrderId === order.id}
                              >
                                <FileText size={14} aria-hidden="true" />
                                {selectedOrderId === order.id
                                  ? "Selected in viewer"
                                  : "Inspect firm-private work product"}
                              </button>
                            )}
                            {!isTerminal && (
                              <button
                                type="button"
                                className="secondary ux-legal-btn-sm"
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
                              className="secondary danger ux-legal-btn-sm"
                              onClick={() => void handleCancelOrder(order)}
                              disabled={busy}
                            >
                              <XCircle size={14} aria-hidden="true" />
                              {busy ? "Cancelling…" : "Cancel work order"}
                            </button>
                          )}
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </section>

          {/* Section 3 — Firm-private work product viewer */}
          <section
            className="console-step ux-legal-section"
            aria-labelledby="work-product-viewer-heading"
            data-testid="work-product-viewer"
          >
            <div className="console-step-head">
              <h2 id="work-product-viewer-heading">Work product</h2>
            </div>
            <p className="muted">
              Read what an agent prepared, check it still matches the matter, and download proposed
              tracked changes.
            </p>

            <div
              className="ux-legal-banner ux-legal-banner--warning"
              role="note"
              data-testid="firm-private-banner"
            >
              <div>
                <span className="ux-legal-banner-title">
                  <Lock size={16} aria-hidden="true" />
                  {FIRM_PRIVATE_WORK_PRODUCT_BANNER}
                </span>
                <p className="ux-legal-banner-detail">
                  Everything here is AI-prepared and needs a lawyer to check and approve it before
                  anyone relies on it. Nothing is ever sent to clients automatically.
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
              {productChoices.length > 0 && !typingProductId ? (
                <label className="ux-legal-field">
                  <span>Work product</span>
                  <select
                    value={
                      productChoices.some((c) => c.productId === productIdInput)
                        ? productIdInput
                        : ""
                    }
                    onChange={(e) => {
                      if (e.target.value === "__other__") {
                        setTypingProductId(true);
                        setProductIdInput("");
                      } else {
                        setProductIdInput(e.target.value);
                      }
                    }}
                  >
                    <option value="">Choose a delivered work order…</option>
                    {productChoices.map((c) => (
                      <option key={c.productId} value={c.productId}>
                        {c.label}
                      </option>
                    ))}
                    <option value="__other__">Another work product (enter its ID)</option>
                  </select>
                </label>
              ) : (
                <label className="ux-legal-field">
                  <span>Work product ID</span>
                  <input
                    type="text"
                    value={productIdInput}
                    onChange={(e) => setProductIdInput(e.target.value)}
                    aria-describedby="work-product-id-hint"
                    autoComplete="off"
                    spellCheck={false}
                  />
                  <span className="ux-legal-field-hint" id="work-product-id-hint">
                    {productChoices.length > 0 ? (
                      <button
                        type="button"
                        className="link-btn"
                        onClick={() => setTypingProductId(false)}
                      >
                        Choose from delivered work orders instead
                      </button>
                    ) : (
                      "Choose “Inspect firm-private work product” on a delivered work order, or paste the ID from its Technical details."
                    )}
                  </span>
                </label>
              )}
              <button
                type="submit"
                className="secondary"
                disabled={loadingProduct || !productIdInput.trim()}
              >
                {loadingProduct ? "Checking…" : "Load work product"}
              </button>
            </form>

            {selectedOrder && !resolveWorkOrderProductId(selectedOrder) && (
              <p className="ux-legal-hint" role="status">
                The selected work order ({workOrderOptionLabel(selectedOrder)}) has no work product
                yet.
              </p>
            )}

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
              <Skeleton label="Checking the work product is current and loading it" variant="lines" count={4} />
            ) : !workProduct ? (
              <EmptyState icon={<FileText size={22} />} title="No work product open">
                Choose &ldquo;Inspect firm-private work product&rdquo; on a delivered work order, or
                enter a work product ID.
              </EmptyState>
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
                          <FileWarning size={16} aria-hidden="true" />
                        ) : (
                          <CheckCircle2 size={16} aria-hidden="true" />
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
                      className="secondary ux-legal-btn-sm"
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
                    <span className="ux-legal-product-kind">
                      {getTaskTypeLabel(workProduct.task_type)}
                      <span className="num"> · version {workProduct.product_version}</span>
                    </span>
                    <span className={pillClass(getStatusBadgeTone(workProduct.status))}>
                      {humanizeCode(workProduct.status)}
                    </span>
                    <span className={pillClass("neutral")}>
                      {workProduct.ai_prepared ? "AI-prepared" : "Prepared by a person"}
                    </span>
                    <span className={pillClass(workProduct.human_reviewed ? "success" : "warning")}>
                      {workProduct.human_reviewed ? "Reviewed by a lawyer" : "Needs lawyer review"}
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
                      <Download size={16} aria-hidden="true" />
                      {downloadingDocx ? "Preparing .docx…" : "Download tracked-change .docx"}
                    </button>
                  </div>
                </div>

                {productSummary && (
                  <div className="ux-legal-product-block">
                    <h3>Summary</h3>
                    <p className="plain-message">{productSummary}</p>
                  </div>
                )}

                {productSections.length > 0 && (
                  <div className="ux-legal-product-block">
                    <h3>Sections</h3>
                    {productSections.map((section, idx) => (
                      <div key={`${section.title}-${idx}`} className="ux-legal-product-section">
                        <h4>{section.title}</h4>
                        <p className="plain-message">{section.content}</p>
                      </div>
                    ))}
                  </div>
                )}

                {productRedlines.length > 0 && (
                  <div className="ux-legal-product-block">
                    <h3>Proposed redlines (not operative text)</h3>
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
                  <h3>
                    Evidence <span className="num">({workProduct.evidence.length})</span>
                  </h3>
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
                    <h3>Limitations and unresolved issues</h3>
                    {workProduct.limits.length > 0 && (
                      <>
                        <h4>Limitations</h4>
                        <ul className="ux-legal-list">
                          {workProduct.limits.map((lim, idx) => (
                            <li key={idx}>{lim}</li>
                          ))}
                        </ul>
                      </>
                    )}
                    {workProduct.unresolved_issues.length > 0 && (
                      <>
                        <h4>Unresolved issues</h4>
                        <ul className="ux-legal-list">
                          {workProduct.unresolved_issues.map((issue, idx) => (
                            <li key={idx}>{issue}</li>
                          ))}
                        </ul>
                      </>
                    )}
                  </div>
                )}

                <p className="ux-legal-hint num">
                  Usage:{" "}
                  {typeof workProduct.usage?.cost_usd_nanos === "number"
                    ? formatUsdNanos(workProduct.usage.cost_usd_nanos)
                    : "—"}
                  {" · "}
                  {typeof workProduct.usage?.tokens_used === "number"
                    ? formatTokenCount(workProduct.usage.tokens_used)
                    : "—"}
                </p>

                <details className="tech-details">
                  <summary>Technical details</summary>
                  <dl>
                    <dt>Work product</dt>
                    <dd>{workProduct.id}</dd>
                    <dt>Work order</dt>
                    <dd>
                      {workProduct.work_order_id} (rev {workProduct.work_order_revision})
                    </dd>
                    <dt>Manifest hash</dt>
                    <dd>{workProduct.manifest_hash}</dd>
                    <dt>Content hash</dt>
                    <dd>{workProduct.content_hash}</dd>
                  </dl>
                </details>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
