import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  FileCheck2,
  FolderSearch,
  Globe,
  ListChecks,
  Lock,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Scale,
  Send,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import { getTaskTypeLabel, type StatusBadgeTone } from "../lib/legalAgentsApi";
import {
  approveBulkReviewStage,
  cancelWorkPlan,
  clientApproveNegotiationAuthority,
  clientApproveNegotiationPosition,
  clientAuthorizeFilingPackage,
  concludeBulkReview,
  createBulkReview,
  createFilingPackage,
  createNegotiationAuthority,
  createWorkPlan,
  dispatchNegotiationPosition,
  draftNegotiationPosition,
  evaluateBulkReviewConclusionGate,
  executeWebResearch,
  FILING_HUMAN_REQUIRED_NOTICE,
  formatDurationSeconds,
  formatFirmInternalCost,
  formatMinorAmount,
  getBulkReview,
  getFilingDeadlineInfo,
  getFilingPackage,
  getFilingSubmissionGate,
  getNegotiationAuthority,
  getNegotiationDualApprovalStatus,
  getNegotiationPosition,
  getPhaseStatusTone,
  getWebFindingSafetyInfo,
  getWorkPlan,
  getWorkPlanBillingEstimate,
  isSafeHttpUrl,
  listWebResearchFindings,
  listWorkPlans,
  NEGOTIATION_NO_DIRECT_CONTACT_NOTICE,
  pauseWorkPlan,
  professionalApproveFilingPackage,
  professionalApproveNegotiationPosition,
  reconcileFilingSubmission,
  recordBulkDocumentCoverage,
  revokeNegotiationAuthority,
  startWorkPlanStep,
  submitFilingPackage,
  UNTRUSTED_WEB_FINDING_WARNING,
  verifyWebResearchFinding,
  type BulkCoverageStatus,
  type BulkReviewSet,
  type ExecuteWebResearchResponse,
  type FilingPackage,
  type FilingSubmission,
  type FilingSubmissionChannel,
  type LegalWorkPlan,
  type NegotiationActionMode,
  type NegotiationAuthority,
  type NegotiationPosition,
  type WebResearchFinding,
  type WorkPlanBillingEstimate,
  type WorkPlanStepInput,
} from "../lib/legalAgentsPhasesApi";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
import "../styles/ux-legal-agents.css";

export type PhasesSubTab =
  | "work_plans"
  | "bulk_review"
  | "web_research"
  | "negotiation"
  | "filing";

export interface LegalAgentsPhasesPanelProps {
  firmId?: string;
  profileId?: string;
  matterId?: string;
  initialTab?: PhasesSubTab;
  initialBulkReviewSetId?: string;
  initialNegotiationAuthorityId?: string;
  initialNegotiationPositionId?: string;
  initialFilingPackageId?: string;
  onChanged?: () => void;
}

const SUB_TABS: ReadonlyArray<{ id: PhasesSubTab; label: string }> = [
  { id: "work_plans", label: "Work plans" },
  { id: "bulk_review", label: "Bulk review" },
  { id: "web_research", label: "Web research" },
  { id: "negotiation", label: "Negotiation" },
  { id: "filing", label: "Filing" },
];

const WORK_PLAN_TASK_TYPE_OPTIONS: ReadonlyArray<string> = [
  "legal_research",
  "contract_review",
  "document_summary",
  "document_comparison",
  "legal_drafting",
  "citation_check",
  "bulk_review",
  "web_research",
  "negotiation_support",
  "filing_preparation",
];

const POSITION_KINDS: ReadonlyArray<{ value: string; label: string; bindingDefault: boolean }> = [
  { value: "opening_offer", label: "Opening offer", bindingDefault: false },
  { value: "counter_proposal", label: "Counter-proposal", bindingDefault: false },
  { value: "clarification", label: "Clarification", bindingDefault: false },
  { value: "settlement_offer", label: "Settlement offer (binding)", bindingDefault: true },
  { value: "acceptance", label: "Acceptance (binding)", bindingDefault: true },
  { value: "waiver", label: "Waiver (binding)", bindingDefault: true },
  { value: "binding_agreement", label: "Binding agreement", bindingDefault: true },
];

// Status pill from the shared design system (`.pill` in styles.css).
function pillClass(tone: StatusBadgeTone): string {
  return tone === "neutral" ? "pill" : `pill pill--${tone}`;
}

// Raw codes such as "matter_documents" read as plain words.
function humanize(raw: string | null | undefined): string {
  const spaced = (raw ?? "").replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
  return spaced ? spaced.charAt(0).toUpperCase() + spaced.slice(1) : "—";
}

const STATUS_LABELS: Readonly<Record<string, string>> = {
  blocked_dependency: "Waiting on earlier step",
  held_payment: "Waiting for payment",
  awaiting_stage_approval: "Awaiting stage approval",
  awaiting_approvals: "Awaiting approvals",
  unconfirmed_candidate: "Unconfirmed",
};

function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? humanize(status);
}

// Pill meaning: draft and pending wait on someone (warning); sent work is
// in progress (info). Everything else follows getPhaseStatusTone.
function statusTone(status: string): StatusBadgeTone {
  switch (status) {
    case "draft":
    case "pending":
      return "warning";
    case "submitted":
      return "info";
    default:
      return getPhaseStatusTone(status);
  }
}

function minorAmount(minor: number | null | undefined, currency: string): string {
  return formatMinorAmount(minor, currency);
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

function shortHash(hash: string | null | undefined): string {
  if (!hash) return "—";
  return hash.length > 16 ? `${hash.slice(0, 16)}…` : hash;
}

function makeClientKey(prefix: string): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${prefix}-${crypto.randomUUID()}`;
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function splitList(raw: string): string[] {
  return raw
    .split(/[\n,]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

interface DraftPlanStepRow {
  task_type: string;
  instruction: string;
  desired_output: string;
  source_scope: string;
  depends_on_csv: string;
}

interface LinkedPhaseRefs {
  bulkReviewIds: string[];
  negotiationAuthorityIds: string[];
  negotiationPositionIds: string[];
  filingPackageIds: string[];
}

function extractLinkedRefs(plans: LegalWorkPlan[]): LinkedPhaseRefs {
  const bulk = new Set<string>();
  const negAuth = new Set<string>();
  const negPos = new Set<string>();
  const filing = new Set<string>();
  for (const plan of plans) {
    for (const step of plan.steps) {
      const refs = step.input_scope_refs ?? {};
      if (typeof refs.bulk_review_set_id === "string" && refs.bulk_review_set_id.trim()) {
        bulk.add(refs.bulk_review_set_id.trim());
      }
      if (
        typeof refs.negotiation_authority_id === "string" &&
        refs.negotiation_authority_id.trim()
      ) {
        negAuth.add(refs.negotiation_authority_id.trim());
      }
      if (
        typeof refs.negotiation_position_id === "string" &&
        refs.negotiation_position_id.trim()
      ) {
        negPos.add(refs.negotiation_position_id.trim());
      }
      if (typeof refs.filing_package_id === "string" && refs.filing_package_id.trim()) {
        filing.add(refs.filing_package_id.trim());
      }
    }
  }
  return {
    bulkReviewIds: Array.from(bulk),
    negotiationAuthorityIds: Array.from(negAuth),
    negotiationPositionIds: Array.from(negPos),
    filingPackageIds: Array.from(filing),
  };
}

export function LegalAgentsPhasesPanel({
  firmId,
  profileId,
  matterId,
  initialTab = "work_plans",
  initialBulkReviewSetId,
  initialNegotiationAuthorityId,
  initialNegotiationPositionId,
  initialFilingPackageId,
  onChanged,
}: LegalAgentsPhasesPanelProps = {}) {
  const [activeTab, setActiveTab] = useState<PhasesSubTab>(initialTab);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // -------------------------------------------------------------------------
  // 1. Work Plans state
  // -------------------------------------------------------------------------
  const [workPlans, setWorkPlans] = useState<LegalWorkPlan[]>([]);
  const [loadingPlans, setLoadingPlans] = useState(false);
  const [busyPlanId, setBusyPlanId] = useState<string | null>(null);
  const [busyStepId, setBusyStepId] = useState<string | null>(null);
  const [estimatesByPlanId, setEstimatesByPlanId] = useState<
    Record<string, WorkPlanBillingEstimate>
  >({});
  const [showCreatePlanForm, setShowCreatePlanForm] = useState(false);
  const [planProfileId, setPlanProfileId] = useState(profileId ?? "");
  const [planMatterId, setPlanMatterId] = useState(matterId ?? "");
  const [planTitle, setPlanTitle] = useState("");
  const [planJurisdiction, setPlanJurisdiction] = useState("England & Wales");
  const [planParty, setPlanParty] = useState("");
  const [planCurrency, setPlanCurrency] = useState("USD");
  const [planRequirePayment, setPlanRequirePayment] = useState(false);
  const [planQuoteId, setPlanQuoteId] = useState("");
  const [planInvoiceId, setPlanInvoiceId] = useState("");
  const [planQuotedSteps, setPlanQuotedSteps] = useState("");
  const [planStepsDraft, setPlanStepsDraft] = useState<DraftPlanStepRow[]>([
    {
      task_type: "legal_research",
      instruction: "",
      desired_output: "legal_memo",
      source_scope: "official",
      depends_on_csv: "",
    },
  ]);

  // -------------------------------------------------------------------------
  // 2. Bulk Review state
  // -------------------------------------------------------------------------
  const [bulkLookupId, setBulkLookupId] = useState(initialBulkReviewSetId ?? "");
  const [bulkSet, setBulkSet] = useState<BulkReviewSet | null>(null);
  const [loadingBulk, setLoadingBulk] = useState(false);
  const [busyBulk, setBusyBulk] = useState(false);
  const [showCreateBulkForm, setShowCreateBulkForm] = useState(false);
  const [bulkProfileId, setBulkProfileId] = useState(profileId ?? "");
  const [bulkMatterId, setBulkMatterId] = useState(matterId ?? "");
  const [bulkTitle, setBulkTitle] = useState("");
  const [bulkDocIdsRaw, setBulkDocIdsRaw] = useState("");
  const [bulkTotalStages, setBulkTotalStages] = useState("1");
  const [bulkStageBudgetMinor, setBulkStageBudgetMinor] = useState("0");
  const [bulkIsSampled, setBulkIsSampled] = useState(false);
  const [bulkSamplingLabel, setBulkSamplingLabel] = useState("");
  const [bulkWorkOrderId, setBulkWorkOrderId] = useState("");
  const [docCoverageDrafts, setDocCoverageDrafts] = useState<
    Record<string, { status: BulkCoverageStatus; failureReason: string }>
  >({});
  const [bulkConclusionDraft, setBulkConclusionDraft] = useState("");

  // -------------------------------------------------------------------------
  // 3. Web Research state
  // -------------------------------------------------------------------------
  const [findings, setFindings] = useState<WebResearchFinding[]>([]);
  const [loadingFindings, setLoadingFindings] = useState(false);
  const [findingsLoadedOnce, setFindingsLoadedOnce] = useState(false);
  const [findingsWorkOrderFilter, setFindingsWorkOrderFilter] = useState("");
  const [webWorkOrderId, setWebWorkOrderId] = useState("");
  const [webQuery, setWebQuery] = useState("");
  const [webJurisdictionsRaw, setWebJurisdictionsRaw] = useState("UK");
  const [webTopic, setWebTopic] = useState("");
  const [webPrivateTermsRaw, setWebPrivateTermsRaw] = useState("");
  const [webSuppliedUrl, setWebSuppliedUrl] = useState("");
  const [webIncludeGrounding, setWebIncludeGrounding] = useState(false);
  const [webLimit, setWebLimit] = useState("4");
  const [runningWebResearch, setRunningWebResearch] = useState(false);
  const [lastWebRun, setLastWebRun] = useState<ExecuteWebResearchResponse | null>(null);
  const [verifyDrafts, setVerifyDrafts] = useState<Record<string, string>>({});
  const [verifyingFindingId, setVerifyingFindingId] = useState<string | null>(null);

  // -------------------------------------------------------------------------
  // 4. Negotiation state
  // -------------------------------------------------------------------------
  const [authorityLookupId, setAuthorityLookupId] = useState(initialNegotiationAuthorityId ?? "");
  const [authority, setAuthority] = useState<NegotiationAuthority | null>(null);
  const [positionLookupId, setPositionLookupId] = useState(initialNegotiationPositionId ?? "");
  const [position, setPosition] = useState<NegotiationPosition | null>(null);
  const [loadingNeg, setLoadingNeg] = useState(false);
  const [busyNeg, setBusyNeg] = useState(false);
  const [showCreateAuthorityForm, setShowCreateAuthorityForm] = useState(false);
  const [authProfileId, setAuthProfileId] = useState(profileId ?? "");
  const [authMatterId, setAuthMatterId] = useState(matterId ?? "");
  const [authEngagementRef, setAuthEngagementRef] = useState("");
  const [authCounterparty, setAuthCounterparty] = useState("");
  const [authChannel, setAuthChannel] = useState("firm_email_gateway");
  const [authObjectivesRaw, setAuthObjectivesRaw] = useState("");
  const [authConcessionsRaw, setAuthConcessionsRaw] = useState("");
  const [authExcludedRaw, setAuthExcludedRaw] = useState("");
  const [authExpiresAt, setAuthExpiresAt] = useState("2026-12-31T17:00");
  const [showDraftPositionForm, setShowDraftPositionForm] = useState(false);
  const [posKind, setPosKind] = useState("counter_proposal");
  const [posSummary, setPosSummary] = useState("");
  const [posTermsText, setPosTermsText] = useState("");
  const [posBinding, setPosBinding] = useState(false);
  const [posActionMode, setPosActionMode] = useState<NegotiationActionMode>("human_required");
  const [posChannel, setPosChannel] = useState("");
  const [posWorkOrderId, setPosWorkOrderId] = useState("");
  const [profApproveChannel, setProfApproveChannel] = useState("");
  const [dispatchActorType, setDispatchActorType] = useState<
    "professional_human" | "professional_agent"
  >("professional_human");
  const [dispatchChannel, setDispatchChannel] = useState("");
  const [dispatchReceiptRef, setDispatchReceiptRef] = useState("");

  // -------------------------------------------------------------------------
  // 5. Filing state
  // -------------------------------------------------------------------------
  const [filingLookupId, setFilingLookupId] = useState(initialFilingPackageId ?? "");
  const [filingPkg, setFilingPkg] = useState<FilingPackage | null>(null);
  const [loadingFiling, setLoadingFiling] = useState(false);
  const [busyFiling, setBusyFiling] = useState(false);
  const [showCreateFilingForm, setShowCreateFilingForm] = useState(false);
  const [filingProfileId, setFilingProfileId] = useState(profileId ?? "");
  const [filingMatterId, setFilingMatterId] = useState(matterId ?? "");
  const [filingEngagementRef, setFilingEngagementRef] = useState("");
  const [filingForum, setFilingForum] = useState("");
  const [filingJurisdiction, setFilingJurisdiction] = useState("England & Wales");
  const [filingTitle, setFilingTitle] = useState("");
  const [filingDeadlineInput, setFilingDeadlineInput] = useState("");
  const [filingFeeMinor, setFilingFeeMinor] = useState("0");
  const [filingFeeCurrency, setFilingFeeCurrency] = useState("USD");
  const [filingFeeAuthRef, setFilingFeeAuthRef] = useState("");
  const [filingWorkOrderId, setFilingWorkOrderId] = useState("");
  const [profConfirmForumDeadlineFees, setProfConfirmForumDeadlineFees] = useState(false);
  const [profFeeAuthRef, setProfFeeAuthRef] = useState("");
  const [submitActionIdentity, setSubmitActionIdentity] = useState(() =>
    makeClientKey("filing-sub"),
  );
  const [submitChannel, setSubmitChannel] =
    useState<FilingSubmissionChannel>("manual_with_receipt");
  const [submitReceiptRef, setSubmitReceiptRef] = useState("");
  const [submitInitialStatus, setSubmitInitialStatus] = useState<
    "submitted" | "confirmed" | "uncertain"
  >("submitted");
  const [reconcileDrafts, setReconcileDrafts] = useState<
    Record<string, { status: "confirmed" | "failed"; receipt: string; notes: string }>
  >({});

  // Sync incoming props into default form inputs
  useEffect(() => {
    if (profileId) {
      setPlanProfileId((prev) => prev || profileId);
      setBulkProfileId((prev) => prev || profileId);
      setAuthProfileId((prev) => prev || profileId);
      setFilingProfileId((prev) => prev || profileId);
    }
  }, [profileId]);

  useEffect(() => {
    if (matterId) {
      setPlanMatterId((prev) => prev || matterId);
      setBulkMatterId((prev) => prev || matterId);
      setAuthMatterId((prev) => prev || matterId);
      setFilingMatterId((prev) => prev || matterId);
    }
  }, [matterId]);

  // -------------------------------------------------------------------------
  // Loaders
  // -------------------------------------------------------------------------
  const loadWorkPlans = useCallback(async () => {
    setLoadingPlans(true);
    setError(null);
    try {
      const list = await listWorkPlans(matterId ? { matter_id: matterId } : undefined);
      if (!mountedRef.current) return;
      setWorkPlans(list);
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setLoadingPlans(false);
    }
  }, [matterId]);

  const loadBulkReviewById = useCallback(async (id: string) => {
    const clean = id.trim();
    if (!clean) return;
    setLoadingBulk(true);
    setError(null);
    try {
      const loaded = await getBulkReview(clean);
      if (!mountedRef.current) return;
      setBulkSet(loaded);
      setBulkLookupId(loaded.id);
      const nextDrafts: Record<string, { status: BulkCoverageStatus; failureReason: string }> = {};
      for (const doc of loaded.documents ?? []) {
        nextDrafts[doc.document_id] = {
          status: doc.coverage_status,
          failureReason: doc.failure_reason ?? "",
        };
      }
      setDocCoverageDrafts(nextDrafts);
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setLoadingBulk(false);
    }
  }, []);

  const loadFindings = useCallback(async (workOrderFilter?: string) => {
    setLoadingFindings(true);
    setError(null);
    try {
      const trimmed = (workOrderFilter ?? "").trim();
      const list = await listWebResearchFindings(trimmed ? { work_order_id: trimmed } : undefined);
      if (!mountedRef.current) return;
      setFindings(list);
      setFindingsLoadedOnce(true);
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setLoadingFindings(false);
    }
  }, []);

  const loadAuthorityById = useCallback(async (id: string) => {
    const clean = id.trim();
    if (!clean) return;
    setLoadingNeg(true);
    setError(null);
    try {
      const loaded = await getNegotiationAuthority(clean);
      if (!mountedRef.current) return;
      setAuthority(loaded);
      setAuthorityLookupId(loaded.id);
      if (loaded.approved_channel) {
        setPosChannel((prev) => prev || loaded.approved_channel || "");
        setProfApproveChannel((prev) => prev || loaded.approved_channel || "");
        setDispatchChannel((prev) => prev || loaded.approved_channel || "");
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setLoadingNeg(false);
    }
  }, []);

  const loadPositionById = useCallback(async (id: string) => {
    const clean = id.trim();
    if (!clean) return;
    setLoadingNeg(true);
    setError(null);
    try {
      const loaded = await getNegotiationPosition(clean);
      if (!mountedRef.current) return;
      setPosition(loaded);
      setPositionLookupId(loaded.id);
      if (loaded.channel) {
        setProfApproveChannel((prev) => prev || loaded.channel || "");
        setDispatchChannel((prev) => prev || loaded.channel || "");
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setLoadingNeg(false);
    }
  }, []);

  const loadFilingById = useCallback(async (id: string) => {
    const clean = id.trim();
    if (!clean) return;
    setLoadingFiling(true);
    setError(null);
    try {
      const loaded = await getFilingPackage(clean);
      if (!mountedRef.current) return;
      setFilingPkg(loaded);
      setFilingLookupId(loaded.id);
      setProfConfirmForumDeadlineFees(loaded.professional_confirmed_forum_deadline_fees);
      if (loaded.fee_authority_reference) {
        setProfFeeAuthRef((prev) => prev || loaded.fee_authority_reference || "");
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setLoadingFiling(false);
    }
  }, []);

  // Initial loads
  useEffect(() => {
    void loadWorkPlans();
  }, [loadWorkPlans]);

  useEffect(() => {
    if (initialBulkReviewSetId) {
      void loadBulkReviewById(initialBulkReviewSetId);
    }
  }, [initialBulkReviewSetId, loadBulkReviewById]);

  useEffect(() => {
    if (initialNegotiationAuthorityId) {
      void loadAuthorityById(initialNegotiationAuthorityId);
    }
  }, [initialNegotiationAuthorityId, loadAuthorityById]);

  useEffect(() => {
    if (initialNegotiationPositionId) {
      void loadPositionById(initialNegotiationPositionId);
    }
  }, [initialNegotiationPositionId, loadPositionById]);

  useEffect(() => {
    if (initialFilingPackageId) {
      void loadFilingById(initialFilingPackageId);
    }
  }, [initialFilingPackageId, loadFilingById]);

  useEffect(() => {
    if (activeTab === "web_research" && !findingsLoadedOnce) {
      void loadFindings(findingsWorkOrderFilter);
    }
  }, [activeTab, findingsLoadedOnce, findingsWorkOrderFilter, loadFindings]);

  const linkedRefs = useMemo(() => extractLinkedRefs(workPlans), [workPlans]);

  // Auto-load linked phase refs discovered from loaded work plans when switching tabs
  useEffect(() => {
    if (activeTab === "bulk_review" && !bulkSet && !loadingBulk && linkedRefs.bulkReviewIds[0]) {
      void loadBulkReviewById(linkedRefs.bulkReviewIds[0]);
    }
    if (activeTab === "negotiation" && !loadingNeg) {
      if (!authority && linkedRefs.negotiationAuthorityIds[0]) {
        void loadAuthorityById(linkedRefs.negotiationAuthorityIds[0]);
      }
      if (!position && linkedRefs.negotiationPositionIds[0]) {
        void loadPositionById(linkedRefs.negotiationPositionIds[0]);
      }
    }
    if (activeTab === "filing" && !filingPkg && !loadingFiling && linkedRefs.filingPackageIds[0]) {
      void loadFilingById(linkedRefs.filingPackageIds[0]);
    }
  }, [
    activeTab,
    authority,
    bulkSet,
    filingPkg,
    linkedRefs,
    loadAuthorityById,
    loadBulkReviewById,
    loadFilingById,
    loadPositionById,
    loadingBulk,
    loadingFiling,
    loadingNeg,
    position,
  ]);

  // -------------------------------------------------------------------------
  // 1. Work Plan handlers
  // -------------------------------------------------------------------------
  const handleCreateWorkPlan = async (event: React.FormEvent) => {
    event.preventDefault();
    if (
      !planProfileId.trim() ||
      !planMatterId.trim() ||
      !planTitle.trim() ||
      !planJurisdiction.trim() ||
      !planParty.trim()
    ) {
      setError("Profile ID, matter ID, title, jurisdiction, and represented party are required.");
      return;
    }
    const steps: WorkPlanStepInput[] = [];
    for (let i = 0; i < planStepsDraft.length; i += 1) {
      const row = planStepsDraft[i];
      if (!row.instruction.trim() || !row.desired_output.trim()) {
        setError(`Step ${i + 1} requires both an instruction and a desired output.`);
        return;
      }
      const depOrders = splitList(row.depends_on_csv)
        .map((n) => Number(n))
        .filter((n) => Number.isSafeInteger(n) && n >= 1);
      steps.push({
        task_type: row.task_type,
        instruction: row.instruction.trim(),
        desired_output: row.desired_output.trim(),
        source_scope: row.source_scope.trim() || "official",
        ...(depOrders.length > 0 ? { depends_on_step_orders: depOrders } : {}),
      });
    }
    let quotedStepCount: number | undefined;
    if (planQuotedSteps.trim() !== "") {
      const parsed = Number(planQuotedSteps.trim());
      if (!Number.isSafeInteger(parsed) || parsed < 1) {
        setError("Quoted step count must be a positive integer.");
        return;
      }
      quotedStepCount = parsed;
    }

    setBusyPlanId("new");
    setError(null);
    setNotice(null);
    try {
      const created = await createWorkPlan({
        profile_id: planProfileId.trim(),
        matter_id: planMatterId.trim(),
        title: planTitle.trim(),
        jurisdiction: planJurisdiction.trim(),
        represented_party: planParty.trim(),
        currency: (planCurrency.trim() || "USD").toUpperCase(),
        requires_payment_before_start: planRequirePayment,
        ...(planQuoteId.trim() ? { quote_id: planQuoteId.trim() } : {}),
        ...(planInvoiceId.trim() ? { invoice_id: planInvoiceId.trim() } : {}),
        ...(quotedStepCount !== undefined ? { quoted_step_count: quotedStepCount } : {}),
        steps,
      });
      if (!mountedRef.current) return;
      setWorkPlans((prev) => [created, ...prev.filter((p) => p.id !== created.id)]);
      setPlanTitle("");
      setPlanStepsDraft([
        {
          task_type: "legal_research",
          instruction: "",
          desired_output: "legal_memo",
          source_scope: "official",
          depends_on_csv: "",
        },
      ]);
      setShowCreatePlanForm(false);
      setNotice(
        `Created work plan ${created.id} (${formatFirmInternalCost(created.estimated_cost_minor, created.currency, created.cost_label)}).`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyPlanId(null);
    }
  };

  const handleLoadBillingEstimate = async (planId: string) => {
    setBusyPlanId(planId);
    setError(null);
    try {
      const estimate = await getWorkPlanBillingEstimate(planId);
      if (!mountedRef.current) return;
      setEstimatesByPlanId((prev) => ({ ...prev, [planId]: estimate }));
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyPlanId(null);
    }
  };

  const handleStartStep = async (planId: string, stepId: string) => {
    setBusyStepId(stepId);
    setError(null);
    setNotice(null);
    try {
      const result = await startWorkPlanStep(planId, stepId, {
        idempotency_key: makeClientKey("wps"),
        caller_is_legal_agent: false,
      });
      if (!mountedRef.current) return;
      const refreshed = await getWorkPlan(planId);
      if (!mountedRef.current) return;
      setWorkPlans((prev) => prev.map((p) => (p.id === refreshed.id ? refreshed : p)));
      setNotice(
        `Started work plan step ${result.step.step_order} as independent work order ${result.work_order_id}.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyStepId(null);
    }
  };

  const handlePlanStateAction = async (planId: string, action: "pause" | "cancel") => {
    setBusyPlanId(planId);
    setError(null);
    setNotice(null);
    try {
      const updated =
        action === "pause"
          ? await pauseWorkPlan(planId, "paused_by_firm")
          : await cancelWorkPlan(planId, "cancelled_by_firm");
      if (!mountedRef.current) return;
      setWorkPlans((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      setNotice(`Work plan ${updated.id} is now ${updated.status}.`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyPlanId(null);
    }
  };

  // -------------------------------------------------------------------------
  // 2. Bulk Review handlers
  // -------------------------------------------------------------------------
  const handleCreateBulkReview = async (event: React.FormEvent) => {
    event.preventDefault();
    const docIds = splitList(bulkDocIdsRaw);
    if (!bulkProfileId.trim() || !bulkMatterId.trim() || !bulkTitle.trim() || docIds.length === 0) {
      setError("Profile ID, matter ID, title, and at least one document ID are required.");
      return;
    }
    const totalStages = Number(bulkTotalStages.trim() || "1");
    const stageBudget = Number(bulkStageBudgetMinor.trim() || "0");
    if (!Number.isSafeInteger(totalStages) || totalStages < 1) {
      setError("Total stages must be a positive integer.");
      return;
    }
    if (!Number.isSafeInteger(stageBudget) || stageBudget < 0) {
      setError("Stage budget (minor units) must be a non-negative integer.");
      return;
    }
    setBusyBulk(true);
    setError(null);
    setNotice(null);
    try {
      const created = await createBulkReview({
        profile_id: bulkProfileId.trim(),
        matter_id: bulkMatterId.trim(),
        title: bulkTitle.trim(),
        document_ids: docIds,
        total_stages: totalStages,
        stage_budget_minor: stageBudget,
        is_sampled: bulkIsSampled,
        ...(bulkSamplingLabel.trim() ? { sampling_label: bulkSamplingLabel.trim() } : {}),
        ...(bulkWorkOrderId.trim() ? { work_order_id: bulkWorkOrderId.trim() } : {}),
      });
      if (!mountedRef.current) return;
      setBulkSet(created);
      setBulkLookupId(created.id);
      const nextDrafts: Record<string, { status: BulkCoverageStatus; failureReason: string }> = {};
      for (const doc of created.documents ?? []) {
        nextDrafts[doc.document_id] = {
          status: doc.coverage_status,
          failureReason: doc.failure_reason ?? "",
        };
      }
      setDocCoverageDrafts(nextDrafts);
      setShowCreateBulkForm(false);
      setNotice(`Created bulk review set ${created.id} with ${created.total_documents} documents.`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyBulk(false);
    }
  };

  const handleApproveNextBulkStage = async () => {
    if (!bulkSet) return;
    setBusyBulk(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await approveBulkReviewStage(bulkSet.id, 1);
      if (!mountedRef.current) return;
      setBulkSet(updated);
      setNotice(
        `Approved stage ${updated.approved_stages} of ${updated.total_stages} for bulk review set ${updated.id}.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyBulk(false);
    }
  };

  const handleRecordDocCoverage = async (documentId: string) => {
    if (!bulkSet) return;
    const draft = docCoverageDrafts[documentId];
    if (!draft) return;
    setBusyBulk(true);
    setError(null);
    setNotice(null);
    try {
      const result = await recordBulkDocumentCoverage(bulkSet.id, documentId, {
        coverage_status: draft.status,
        ...(draft.failureReason.trim() ? { failure_reason: draft.failureReason.trim() } : {}),
      });
      if (!mountedRef.current) return;
      const updatedDocs = (bulkSet.documents ?? []).map((doc) =>
        doc.document_id === documentId ? result.document_coverage : doc,
      );
      const nextCounts = { unread: 0, read: 0, partial: 0, failed: 0 };
      for (const d of updatedDocs) {
        nextCounts[d.coverage_status] += 1;
      }
      setBulkSet({
        ...result.bulk_review_set,
        documents: updatedDocs,
        coverage_counts: nextCounts,
      });
      setNotice(`Recorded coverage "${draft.status}" for document ${documentId}.`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyBulk(false);
    }
  };

  const handleConcludeBulkReview = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!bulkSet || !bulkConclusionDraft.trim()) return;
    setBusyBulk(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await concludeBulkReview(bulkSet.id, bulkConclusionDraft.trim());
      if (!mountedRef.current) return;
      setBulkSet((prev) => ({
        ...updated,
        documents: prev?.documents,
        coverage_counts: prev?.coverage_counts,
      }));
      setBulkConclusionDraft("");
      setNotice(`Set-level conclusion recorded for bulk review set ${updated.id}.`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyBulk(false);
    }
  };

  // -------------------------------------------------------------------------
  // 3. Web Research handlers
  // -------------------------------------------------------------------------
  const handleRunWebResearch = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!webWorkOrderId.trim() || !webQuery.trim()) {
      setError("Work order ID and research query are required.");
      return;
    }
    const limitNum = Number(webLimit.trim() || "4");
    if (!Number.isSafeInteger(limitNum) || limitNum < 1 || limitNum > 20) {
      setError("Result limit must be an integer between 1 and 20.");
      return;
    }
    const jurisdictions = splitList(webJurisdictionsRaw);
    const privateTerms = splitList(webPrivateTermsRaw);

    setRunningWebResearch(true);
    setError(null);
    setNotice(null);
    try {
      const result = await executeWebResearch({
        work_order_id: webWorkOrderId.trim(),
        query: webQuery.trim(),
        ...(jurisdictions.length > 0 ? { jurisdictions } : {}),
        ...(webTopic.trim() ? { topic: webTopic.trim() } : {}),
        ...(privateTerms.length > 0 ? { private_terms: privateTerms } : {}),
        ...(webSuppliedUrl.trim()
          ? {
              supplied_urls: [
                {
                  url: webSuppliedUrl.trim(),
                  url_source: "firm_member",
                },
              ],
            }
          : {}),
        include_web_grounding: webIncludeGrounding,
        limit: limitNum,
      });
      if (!mountedRef.current) return;
      setLastWebRun(result);
      setFindings((prev) => {
        const byId = new Map(prev.map((f) => [f.id, f]));
        for (const f of result.findings) byId.set(f.id, f);
        return Array.from(byId.values());
      });
      setNotice(
        `Governed open-web research returned ${result.findings.length} untrusted finding${result.findings.length === 1 ? "" : "s"}. Professional verification is required.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setRunningWebResearch(false);
    }
  };

  const handleVerifyFinding = async (findingId: string, event: React.FormEvent) => {
    event.preventDefault();
    const notes = (verifyDrafts[findingId] ?? "").trim();
    if (!notes) {
      setError("Verification notes are required to record professional verification.");
      return;
    }
    setVerifyingFindingId(findingId);
    setError(null);
    setNotice(null);
    try {
      const updated = await verifyWebResearchFinding(findingId, notes);
      if (!mountedRef.current) return;
      setFindings((prev) => prev.map((f) => (f.id === updated.id ? updated : f)));
      setVerifyDrafts((prev) => ({ ...prev, [findingId]: "" }));
      setNotice(
        `Recorded professional verification for finding ${updated.id}. Underlying web source remains non-official.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setVerifyingFindingId(null);
    }
  };

  // -------------------------------------------------------------------------
  // 4. Negotiation handlers
  // -------------------------------------------------------------------------
  const handleCreateAuthority = async (event: React.FormEvent) => {
    event.preventDefault();
    const objectives = splitList(authObjectivesRaw);
    if (
      !authProfileId.trim() ||
      !authMatterId.trim() ||
      !authEngagementRef.trim() ||
      !authCounterparty.trim() ||
      objectives.length === 0
    ) {
      setError(
        "Profile ID, matter ID, engagement reference, counterparty, and at least one objective are required.",
      );
      return;
    }
    const expDate = new Date(authExpiresAt);
    if (Number.isNaN(expDate.getTime())) {
      setError("Authority expiration must be a valid date and time.");
      return;
    }
    setBusyNeg(true);
    setError(null);
    setNotice(null);
    try {
      const created = await createNegotiationAuthority({
        profile_id: authProfileId.trim(),
        matter_id: authMatterId.trim(),
        engagement_reference: authEngagementRef.trim(),
        counterparty_name: authCounterparty.trim(),
        ...(authChannel.trim() ? { approved_channel: authChannel.trim() } : {}),
        objectives,
        allowed_concessions: splitList(authConcessionsRaw),
        excluded_terms: splitList(authExcludedRaw),
        expires_at: expDate.toISOString(),
      });
      if (!mountedRef.current) return;
      setAuthority(created);
      setAuthorityLookupId(created.id);
      setShowCreateAuthorityForm(false);
      setNotice(`Created negotiation authority ${created.id} (awaiting client approval).`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyNeg(false);
    }
  };

  const handleClientApproveAuthority = async () => {
    if (!authority) return;
    setBusyNeg(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await clientApproveNegotiationAuthority(
        authority.id,
        authority.authority_hash,
      );
      if (!mountedRef.current) return;
      setAuthority(updated);
      setNotice(`Client approved negotiation authority ${updated.id} under exact authority hash.`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyNeg(false);
    }
  };

  const handleRevokeAuthority = async () => {
    if (!authority) return;
    setBusyNeg(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await revokeNegotiationAuthority(authority.id);
      if (!mountedRef.current) return;
      setAuthority(updated);
      setNotice(`Revoked negotiation authority ${updated.id}.`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyNeg(false);
    }
  };

  const handleDraftPosition = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!authority) {
      setError("Load or create a negotiation authority before drafting a position.");
      return;
    }
    if (!posSummary.trim()) {
      setError("Position summary is required.");
      return;
    }
    const effectiveActionMode: NegotiationActionMode = posBinding
      ? "human_required"
      : posActionMode;
    setBusyNeg(true);
    setError(null);
    setNotice(null);
    try {
      const created = await draftNegotiationPosition(authority.id, {
        position_kind: posKind,
        summary: posSummary.trim(),
        terms_body: posTermsText.trim() ? { proposal_text: posTermsText.trim() } : {},
        is_binding_or_settlement: posBinding,
        action_mode: effectiveActionMode,
        ...(posChannel.trim() ? { channel: posChannel.trim() } : {}),
        ...(posWorkOrderId.trim() ? { work_order_id: posWorkOrderId.trim() } : {}),
        drafted_by_agent_type: "legal",
      });
      if (!mountedRef.current) return;
      setPosition(created);
      setPositionLookupId(created.id);
      setPosSummary("");
      setPosTermsText("");
      setShowDraftPositionForm(false);
      setNotice(
        `Drafted negotiation position ${created.id}. Legal agents cannot dispatch to counterparties.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyNeg(false);
    }
  };

  const handleClientApprovePosition = async () => {
    if (!position) return;
    setBusyNeg(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await clientApproveNegotiationPosition(position.id, position.terms_hash);
      if (!mountedRef.current) return;
      setPosition(updated);
      setNotice(`Recorded client exact-terms approval for position ${updated.id}.`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyNeg(false);
    }
  };

  const handleProfessionalApprovePosition = async () => {
    if (!position) return;
    setBusyNeg(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await professionalApproveNegotiationPosition(position.id, {
        expected_terms_hash: position.terms_hash,
        ...(profApproveChannel.trim() ? { approved_channel: profApproveChannel.trim() } : {}),
      });
      if (!mountedRef.current) return;
      setPosition(updated);
      setNotice(`Recorded professional exact-terms approval for position ${updated.id}.`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyNeg(false);
    }
  };

  const handleDispatchPosition = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!position) return;
    setBusyNeg(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await dispatchNegotiationPosition(position.id, {
        actor_type: dispatchActorType,
        ...(dispatchChannel.trim() ? { channel: dispatchChannel.trim() } : {}),
        ...(dispatchReceiptRef.trim()
          ? { outbox_receipt_reference: dispatchReceiptRef.trim() }
          : {}),
      });
      if (!mountedRef.current) return;
      setPosition(updated);
      setNotice(
        `Dispatched position ${updated.id} via ${updated.channel ?? "approved channel"} as ${updated.dispatched_by_actor_type ?? dispatchActorType}.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyNeg(false);
    }
  };

  // -------------------------------------------------------------------------
  // 5. Filing handlers
  // -------------------------------------------------------------------------
  const handleCreateFilingPackage = async (event: React.FormEvent) => {
    event.preventDefault();
    if (
      !filingProfileId.trim() ||
      !filingMatterId.trim() ||
      !filingEngagementRef.trim() ||
      !filingForum.trim() ||
      !filingJurisdiction.trim() ||
      !filingTitle.trim()
    ) {
      setError(
        "Profile ID, matter ID, engagement reference, forum, jurisdiction, and title are required.",
      );
      return;
    }
    const feeMinor = Number(filingFeeMinor.trim() || "0");
    if (!Number.isSafeInteger(feeMinor) || feeMinor < 0) {
      setError("Filing fee (minor units) must be a non-negative integer.");
      return;
    }
    let computedDeadlineIso: string | undefined;
    if (filingDeadlineInput.trim()) {
      const dt = new Date(filingDeadlineInput);
      if (Number.isNaN(dt.getTime())) {
        setError("Computed deadline must be a valid date and time.");
        return;
      }
      computedDeadlineIso = dt.toISOString();
    }
    setBusyFiling(true);
    setError(null);
    setNotice(null);
    try {
      const created = await createFilingPackage({
        profile_id: filingProfileId.trim(),
        matter_id: filingMatterId.trim(),
        engagement_reference: filingEngagementRef.trim(),
        forum: filingForum.trim(),
        jurisdiction: filingJurisdiction.trim(),
        title: filingTitle.trim(),
        ...(computedDeadlineIso ? { computed_deadline_at: computedDeadlineIso } : {}),
        filing_fee_minor: feeMinor,
        filing_fee_currency: (filingFeeCurrency.trim() || "USD").toUpperCase(),
        ...(filingFeeAuthRef.trim() ? { fee_authority_reference: filingFeeAuthRef.trim() } : {}),
        ...(filingWorkOrderId.trim() ? { work_order_id: filingWorkOrderId.trim() } : {}),
      });
      if (!mountedRef.current) return;
      setFilingPkg({ ...created, submissions: created.submissions ?? [] });
      setFilingLookupId(created.id);
      setProfConfirmForumDeadlineFees(created.professional_confirmed_forum_deadline_fees);
      setShowCreateFilingForm(false);
      setNotice(
        `Created filing package ${created.id}. Deadline starts as "Unconfirmed candidate deadline" until professionally confirmed.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyFiling(false);
    }
  };

  const handleClientAuthorizeFiling = async () => {
    if (!filingPkg) return;
    setBusyFiling(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await clientAuthorizeFilingPackage(filingPkg.id, {
        expected_package_hash: filingPkg.package_hash,
        ...(profFeeAuthRef.trim() ? { fee_authority_reference: profFeeAuthRef.trim() } : {}),
      });
      if (!mountedRef.current) return;
      setFilingPkg((prev) => ({ ...updated, submissions: prev?.submissions ?? [] }));
      setNotice(`Client authorized exact filing package ${updated.id}.`);
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyFiling(false);
    }
  };

  const handleProfessionalApproveFiling = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!filingPkg) return;
    setBusyFiling(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await professionalApproveFilingPackage(filingPkg.id, {
        expected_package_hash: filingPkg.package_hash,
        confirm_forum_deadline_fees: profConfirmForumDeadlineFees,
        ...(profFeeAuthRef.trim() ? { fee_authority_reference: profFeeAuthRef.trim() } : {}),
      });
      if (!mountedRef.current) return;
      setFilingPkg((prev) => ({ ...updated, submissions: prev?.submissions ?? [] }));
      setNotice(
        updated.professional_confirmed_forum_deadline_fees
          ? `Professional approved package ${updated.id} and confirmed forum, deadline, and fees.`
          : `Professional approved package ${updated.id}. Deadline remains unconfirmed until forum, deadline, and fees are explicitly confirmed.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyFiling(false);
    }
  };

  const handleSubmitFiling = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!filingPkg) return;
    if (!submitActionIdentity.trim()) {
      setError("An idempotent action_identity is required to submit or record a filing.");
      return;
    }
    setBusyFiling(true);
    setError(null);
    setNotice(null);
    try {
      const sub: FilingSubmission = await submitFilingPackage(filingPkg.id, {
        action_identity: submitActionIdentity.trim(),
        submission_channel: submitChannel,
        action_mode: "human_required",
        ...(submitReceiptRef.trim() ? { receipt_reference: submitReceiptRef.trim() } : {}),
        initial_status: submitInitialStatus,
        caller_is_legal_agent: false,
      });
      if (!mountedRef.current) return;
      const refreshed = await getFilingPackage(filingPkg.id);
      if (!mountedRef.current) return;
      setFilingPkg(refreshed);
      setNotice(
        sub.replayed
          ? `Replayed existing idempotent filing submission ${sub.id} (action_identity: ${sub.action_identity}).`
          : `Recorded human-required filing submission ${sub.id} (${sub.status}) under action_identity ${sub.action_identity}.`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyFiling(false);
    }
  };

  const handleReconcileSubmission = async (submissionId: string, event: React.FormEvent) => {
    event.preventDefault();
    if (!filingPkg) return;
    const draft = reconcileDrafts[submissionId] ?? {
      status: "confirmed" as const,
      receipt: "",
      notes: "",
    };
    setBusyFiling(true);
    setError(null);
    setNotice(null);
    try {
      const updatedSub = await reconcileFilingSubmission(submissionId, {
        reconciled_status: draft.status,
        ...(draft.receipt.trim() ? { receipt_reference: draft.receipt.trim() } : {}),
        ...(draft.notes.trim() ? { reconciliation_notes: draft.notes.trim() } : {}),
      });
      if (!mountedRef.current) return;
      const refreshed = await getFilingPackage(filingPkg.id);
      if (!mountedRef.current) return;
      setFilingPkg(refreshed);
      setNotice(
        `Reconciled filing submission ${updatedSub.id} to "${updatedSub.status}".`,
      );
      onChanged?.();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setBusyFiling(false);
    }
  };

  const bulkConclusionGate = useMemo(
    () => (bulkSet ? evaluateBulkReviewConclusionGate(bulkSet) : null),
    [bulkSet],
  );

  const negotiationApproval = useMemo(
    () => (position ? getNegotiationDualApprovalStatus(position) : null),
    [position],
  );

  const filingDeadlineInfo = useMemo(
    () => (filingPkg ? getFilingDeadlineInfo(filingPkg) : null),
    [filingPkg],
  );

  const filingSubmissionGate = useMemo(
    () => (filingPkg ? getFilingSubmissionGate(filingPkg) : null),
    [filingPkg],
  );

  return (
    <div
      className="ux-legal-panel"
      data-testid="legal-agents-phases-panel"
      data-firm-id={firmId ?? ""}
    >
      <div className="ux-legal-subtabs" role="tablist" aria-label="Legal agent workflows">
        {SUB_TABS.map((tab) => (
          <button
            key={tab.id}
            id={`phases-tab-${tab.id}`}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.id}
            aria-pressed={activeTab === tab.id}
            tabIndex={activeTab === tab.id ? 0 : -1}
            className="ux-legal-subtab"
            onKeyDown={(event) => {
              const index = SUB_TABS.findIndex((t) => t.id === tab.id);
              const last = SUB_TABS.length - 1;
              const next =
                event.key === "ArrowRight" ? (index === last ? 0 : index + 1)
                : event.key === "ArrowLeft" ? (index === 0 ? last : index - 1)
                : event.key === "Home" ? 0
                : event.key === "End" ? last
                : -1;
              if (next < 0) return;
              event.preventDefault();
              const target = SUB_TABS[next];
              setActiveTab(target.id);
              setError(null);
              document.getElementById(`phases-tab-${target.id}`)?.focus();
            }}
            onClick={() => {
              setActiveTab(tab.id);
              setError(null);
            }}
          >
            {tab.label}
          </button>
        ))}
      </div>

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
          SUB-TAB 1 — Work Plans & Internal Cost Estimates
          =================================================================== */}
      {activeTab === "work_plans" && (
        <section
          className="console-step ux-legal-section"
          aria-labelledby="phases-work-plans-heading"
          data-testid="phases-section-work-plans"
        >
          <div className="console-step-head">
            <h2 id="phases-work-plans-heading">Work plans</h2>
            <div className="ux-legal-head-actions">
              <button
                type="button"
                className="ux-legal-quiet-btn"
                onClick={() => void loadWorkPlans()}
                disabled={loadingPlans}
              >
                <RefreshCw size={14} aria-hidden="true" />
                {loadingPlans ? "Refreshing…" : "Refresh"}
              </button>
              <button
                type="button"
                className="primary"
                onClick={() => setShowCreatePlanForm((open) => !open)}
                aria-expanded={showCreatePlanForm}
              >
                <Plus size={16} aria-hidden="true" />
                {showCreatePlanForm ? "Close plan form" : "New work plan"}
              </button>
            </div>
          </div>
          <p className="muted">
            A work plan runs several legal agent steps in order, each waiting for the steps it
            depends on. Steps can wait for payment before they start.
          </p>

          <div
            className="ux-legal-banner ux-legal-banner--warning"
            role="note"
            data-testid="work-plan-internal-cost-banner"
          >
            <div>
              <span className="ux-legal-banner-title">
                <Lock size={16} aria-hidden="true" />
                Internal cost estimates only — never a client price
              </span>
              <p className="ux-legal-banner-detail">
                Estimates help your firm plan. They grant no authority on their own, and legal
                agents can&apos;t read them.
              </p>
            </div>
          </div>

          {showCreatePlanForm && (
            <form
              className="ux-legal-form"
              onSubmit={handleCreateWorkPlan}
              data-testid="create-work-plan-form"
            >
              <h3 className="ux-legal-form-title">New work plan</h3>
              <div className="ux-legal-form-grid">
                <label className="ux-legal-field">
                  <span>Profile ID</span>
                  <input
                    type="text"
                    value={planProfileId}
                    onChange={(e) => setPlanProfileId(e.target.value)}
                    placeholder="profile-id"
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Matter ID</span>
                  <input
                    type="text"
                    value={planMatterId}
                    onChange={(e) => setPlanMatterId(e.target.value)}
                    placeholder="matter-id"
                    required
                  />
                </label>
                <label className="ux-legal-field ux-legal-field--full">
                  <span>Plan title</span>
                  <input
                    type="text"
                    value={planTitle}
                    onChange={(e) => setPlanTitle(e.target.value)}
                    placeholder="e.g. Tenancy deposit research & pre-action preparation"
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Jurisdiction</span>
                  <input
                    type="text"
                    value={planJurisdiction}
                    onChange={(e) => setPlanJurisdiction(e.target.value)}
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Represented party</span>
                  <input
                    type="text"
                    value={planParty}
                    onChange={(e) => setPlanParty(e.target.value)}
                    placeholder="e.g. Tenant (Client)"
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Currency (e.g. GBP)</span>
                  <input
                    type="text"
                    value={planCurrency}
                    maxLength={3}
                    onChange={(e) => setPlanCurrency(e.target.value.toUpperCase())}
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Quoted step count (optional)</span>
                  <input
                    type="number"
                    min="1"
                    step="1"
                    value={planQuotedSteps}
                    onChange={(e) => setPlanQuotedSteps(e.target.value)}
                    placeholder="Leave blank if unquoted"
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Linked quote ID (optional)</span>
                  <input
                    type="text"
                    value={planQuoteId}
                    onChange={(e) => setPlanQuoteId(e.target.value)}
                    placeholder="q-..."
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Linked invoice ID (optional)</span>
                  <input
                    type="text"
                    value={planInvoiceId}
                    onChange={(e) => setPlanInvoiceId(e.target.value)}
                    placeholder="inv-..."
                  />
                </label>
                <label className="ux-legal-check ux-legal-field--full">
                  <input
                    type="checkbox"
                    checked={planRequirePayment}
                    onChange={(e) => setPlanRequirePayment(e.target.checked)}
                  />
                  <span>Require confirmed payment before starting steps</span>
                </label>
              </div>

              <div className="ux-legal-orders-list">
                {planStepsDraft.map((row, idx) => (
                  <div key={idx} className="ux-legal-order-card">
                    <div className="ux-legal-order-head ux-legal-order-head--split">
                      <h4 className="ux-legal-form-title">Step {idx + 1}</h4>
                      {planStepsDraft.length > 1 && (
                        <button
                          type="button"
                          className="secondary ux-legal-btn-sm"
                          onClick={() =>
                            setPlanStepsDraft((prev) => prev.filter((_, i) => i !== idx))
                          }
                        >
                          Remove step
                        </button>
                      )}
                    </div>
                    <div className="ux-legal-form-grid">
                      <label className="ux-legal-field">
                        <span>Task type</span>
                        <select
                          value={row.task_type}
                          onChange={(e) =>
                            setPlanStepsDraft((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, task_type: e.target.value } : item,
                              ),
                            )
                          }
                        >
                          {WORK_PLAN_TASK_TYPE_OPTIONS.map((t) => (
                            <option key={t} value={t}>
                              {getTaskTypeLabel(t)}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="ux-legal-field">
                        <span>Desired output</span>
                        <input
                          type="text"
                          value={row.desired_output}
                          onChange={(e) =>
                            setPlanStepsDraft((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, desired_output: e.target.value } : item,
                              ),
                            )
                          }
                          required
                        />
                      </label>
                      <label className="ux-legal-field">
                        <span>Source scope</span>
                        <input
                          type="text"
                          value={row.source_scope}
                          onChange={(e) =>
                            setPlanStepsDraft((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, source_scope: e.target.value } : item,
                              ),
                            )
                          }
                        />
                      </label>
                      <label className="ux-legal-field">
                        <span>Depends on steps (comma-separated numbers)</span>
                        <input
                          type="text"
                          value={row.depends_on_csv}
                          onChange={(e) =>
                            setPlanStepsDraft((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, depends_on_csv: e.target.value } : item,
                              ),
                            )
                          }
                          placeholder={idx === 0 ? "None for step 1" : `e.g. ${idx}`}
                        />
                      </label>
                      <label className="ux-legal-field ux-legal-field--full">
                        <span>Step instruction</span>
                        <textarea
                          rows={2}
                          value={row.instruction}
                          onChange={(e) =>
                            setPlanStepsDraft((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, instruction: e.target.value } : item,
                              ),
                            )
                          }
                          required
                        />
                      </label>
                    </div>
                  </div>
                ))}
              </div>

              <div className="ux-legal-form-actions">
                <button
                  type="button"
                  className="secondary"
                  onClick={() =>
                    setPlanStepsDraft((prev) => [
                      ...prev,
                      {
                        task_type: "legal_drafting",
                        instruction: "",
                        desired_output: "draft_memo",
                        source_scope: "official",
                        depends_on_csv: String(prev.length),
                      },
                    ])
                  }
                >
                  <Plus size={14} aria-hidden="true" />
                  Add step
                </button>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setShowCreatePlanForm(false)}
                >
                  Cancel
                </button>
                <button type="submit" className="primary" disabled={busyPlanId === "new"}>
                  {busyPlanId === "new" ? "Creating…" : "Create work plan"}
                </button>
              </div>
            </form>
          )}

          {loadingPlans && workPlans.length === 0 ? (
            <Skeleton label="Loading work plans" variant="cards" count={2} />
          ) : workPlans.length === 0 ? (
            <EmptyState icon={<ListChecks size={22} />} title="No work plans yet">
              Use &ldquo;New work plan&rdquo; to organise multi-step legal work with a
              firm-internal cost estimate.
            </EmptyState>
          ) : (
            <div className="ux-legal-orders-list" data-testid="work-plans-list">
              {workPlans.map((plan) => {
                const estimate = estimatesByPlanId[plan.id];
                const isTerminal = plan.status === "cancelled" || plan.status === "completed";
                const busy = busyPlanId === plan.id;
                return (
                  <article
                    key={plan.id}
                    className="ux-legal-order-card"
                    data-testid={`work-plan-card-${plan.id}`}
                  >
                    <div className="ux-legal-order-head">
                      <h3 className="ux-legal-order-title">{plan.title}</h3>
                      <span
                        className={pillClass(
                          plan.status === "active" ? "info" : statusTone(plan.status),
                        )}
                      >
                        {plan.status === "active" ? "In progress" : statusLabel(plan.status)}
                      </span>
                    </div>

                    <dl className="ux-legal-order-stats">
                      <div className="ux-legal-stat">
                        <dt className="ux-legal-stat-label">Internal estimate</dt>
                        <dd className="ux-legal-stat-value num">
                          {minorAmount(plan.estimated_cost_minor, plan.currency)} (not a client
                          price)
                        </dd>
                      </div>
                      <div className="ux-legal-stat">
                        <dt className="ux-legal-stat-label">Estimated time</dt>
                        <dd className="ux-legal-stat-value num">
                          {formatDurationSeconds(plan.estimated_duration_seconds)}
                        </dd>
                      </div>
                      <div className="ux-legal-stat">
                        <dt className="ux-legal-stat-label">Matter</dt>
                        <dd className="ux-legal-stat-value">
                          {plan.matter_id} · {plan.jurisdiction}
                        </dd>
                      </div>
                      <div className="ux-legal-stat">
                        <dt className="ux-legal-stat-label">Acting for</dt>
                        <dd className="ux-legal-stat-value">{plan.represented_party}</dd>
                      </div>
                      <div className="ux-legal-stat">
                        <dt className="ux-legal-stat-label">Payment</dt>
                        <dd className="ux-legal-stat-value">
                          {plan.requires_payment_before_start
                            ? "Required before steps start"
                            : "Not required up front"}
                          {plan.quoted_step_count
                            ? ` · ${plan.quoted_step_count} steps quoted`
                            : ""}
                        </dd>
                      </div>
                    </dl>

                    <p className="ux-legal-private-note">
                      <Lock size={12} aria-hidden="true" />
                      {plan.is_client_price ? "Client price" : "Not a client price"} ·{" "}
                      {plan.grants_authority ? "Grants authority" : "Grants no authority"} ·{" "}
                      {plan.readable_by_legal_agents
                        ? "Readable by legal agents"
                        : "Hidden from legal agents"}
                    </p>

                    {estimate && (
                      <div
                        className="ux-legal-product-block"
                        data-testid={`work-plan-estimate-${plan.id}`}
                      >
                        <h4>Internal cost breakdown — never a client price</h4>
                        <p className="ux-legal-agent-explanation num">
                          Total{" "}
                          <strong>
                            {minorAmount(estimate.estimated_cost_minor, estimate.currency)}
                          </strong>{" "}
                          · about {formatDurationSeconds(estimate.estimated_duration_seconds)} ·{" "}
                          {estimate.creates_or_sends_quote
                            ? "Creates quote"
                            : "Does not create or send a client quote"}
                        </p>
                        <ul className="ux-legal-list num">
                          {estimate.step_estimates.map((se) => (
                            <li key={se.step_id}>
                              Step {se.step_order}, {getTaskTypeLabel(se.task_type)}:{" "}
                              {minorAmount(se.estimated_cost_minor, estimate.currency)} · about{" "}
                              {formatDurationSeconds(se.estimated_duration_seconds)}
                            </li>
                          ))}
                        </ul>
                        <details className="tech-details">
                          <summary>Technical details</summary>
                          <dl>
                            <dt>Cost label</dt>
                            <dd>{estimate.cost_label}</dd>
                            <dt>Plan revision</dt>
                            <dd>{estimate.work_plan_revision}</dd>
                            <dt>Full total</dt>
                            <dd>
                              {formatFirmInternalCost(
                                estimate.estimated_cost_minor,
                                estimate.currency,
                                estimate.cost_label,
                              )}
                            </dd>
                          </dl>
                        </details>
                      </div>
                    )}

                    <div className="ux-legal-row-list" aria-label="Plan steps">
                      {plan.steps.map((step) => {
                        const stepStartable =
                          !isTerminal &&
                          plan.status !== "paused" &&
                          !step.work_order_id &&
                          step.status !== "completed" &&
                          step.status !== "cancelled";
                        return (
                          <div
                            key={step.id}
                            className="ux-legal-row"
                            data-testid={`work-plan-step-${step.id}`}
                          >
                            <div className="ux-legal-order-head">
                              <span className="ux-legal-row-title">
                                Step {step.step_order} · {getTaskTypeLabel(step.task_type)}
                              </span>
                              <span className={pillClass(statusTone(step.status))}>
                                {statusLabel(step.status)}
                              </span>
                              <span className="ux-legal-row-aside num">
                                {minorAmount(step.estimated_cost_minor, plan.currency)}
                              </span>
                              {stepStartable && (
                                <button
                                  type="button"
                                  className="secondary ux-legal-btn-sm"
                                  onClick={() => void handleStartStep(plan.id, step.id)}
                                  disabled={busyStepId === step.id}
                                >
                                  <Play size={14} aria-hidden="true" />
                                  {busyStepId === step.id ? "Starting…" : "Start step"}
                                </button>
                              )}
                            </div>
                            <p className="ux-legal-order-instruction">{step.instruction}</p>
                            <p className="ux-legal-meta-line">
                              Output: {humanize(step.desired_output)} · From{" "}
                              {step.source_scope === "official"
                                ? "official sources"
                                : humanize(step.source_scope).toLowerCase()}{" "}
                              · about{" "}
                              {formatDurationSeconds(step.estimated_duration_seconds)}
                              {step.depends_on_step_ids.length > 0
                                ? ` · Depends on ${step.depends_on_step_ids.length} earlier ${
                                    step.depends_on_step_ids.length === 1 ? "step" : "steps"
                                  }`
                                : ""}
                              {step.blocked_reason ? ` · ${humanize(step.blocked_reason)}` : ""}
                            </p>
                            {step.work_order_id && (
                              <details className="tech-details">
                                <summary>Technical details</summary>
                                <dl>
                                  <dt>Work order</dt>
                                  <dd>{step.work_order_id}</dd>
                                  <dt>Step</dt>
                                  <dd>{step.id}</dd>
                                </dl>
                              </details>
                            )}
                          </div>
                        );
                      })}
                    </div>

                    <details className="tech-details">
                      <summary>Technical details</summary>
                      <dl>
                        <dt>Plan</dt>
                        <dd>{plan.id}</dd>
                        <dt>Revision</dt>
                        <dd>{plan.revision}</dd>
                        <dt>Cost label</dt>
                        <dd>{plan.cost_label}</dd>
                        <dt>Status</dt>
                        <dd>{plan.status}</dd>
                      </dl>
                    </details>

                    <div className="ux-legal-order-actions">
                      <button
                        type="button"
                        className="secondary ux-legal-btn-sm"
                        onClick={() => void handleLoadBillingEstimate(plan.id)}
                        disabled={busy}
                      >
                        <ClipboardCheck size={14} aria-hidden="true" />
                        Inspect internal cost estimate
                      </button>
                      <div className="ux-legal-product-actions">
                        {!isTerminal && plan.status !== "paused" && (
                          <button
                            type="button"
                            className="secondary ux-legal-btn-sm"
                            onClick={() => void handlePlanStateAction(plan.id, "pause")}
                            disabled={busy}
                          >
                            <Pause size={14} aria-hidden="true" />
                            Pause plan
                          </button>
                        )}
                        {!isTerminal && (
                          <button
                            type="button"
                            className="secondary danger ux-legal-btn-sm"
                            onClick={() => void handlePlanStateAction(plan.id, "cancel")}
                            disabled={busy}
                          >
                            <XCircle size={14} aria-hidden="true" />
                            Cancel plan
                          </button>
                        )}
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* ===================================================================
          SUB-TAB 2 — M9 Bulk Review
          =================================================================== */}
      {activeTab === "bulk_review" && (
        <section
          className="console-step ux-legal-section"
          aria-labelledby="phases-bulk-review-heading"
          data-testid="phases-section-bulk-review"
        >
          <div className="console-step-head">
            <h2 id="phases-bulk-review-heading">Bulk review</h2>
            <div className="ux-legal-head-actions">
              <button
                type="button"
                className="primary"
                onClick={() => setShowCreateBulkForm((open) => !open)}
                aria-expanded={showCreateBulkForm}
              >
                <Plus size={16} aria-hidden="true" />
                {showCreateBulkForm ? "Close bulk review form" : "New bulk review set"}
              </button>
            </div>
          </div>
          <p className="muted">
            Review a set of documents and track whether each one was read. A conclusion for the
            whole set is only allowed once every document is read.
          </p>

          <form
            className="ux-legal-product-lookup"
            onSubmit={(e) => {
              e.preventDefault();
              void loadBulkReviewById(bulkLookupId);
            }}
          >
            <label className="ux-legal-field">
              <span>Bulk review set ID</span>
              <input
                type="text"
                value={bulkLookupId}
                onChange={(e) => setBulkLookupId(e.target.value)}
                placeholder="Enter bulk review set ID"
              />
            </label>
            <button
              type="submit"
              className="secondary"
              disabled={loadingBulk || !bulkLookupId.trim()}
            >
              <FolderSearch size={14} aria-hidden="true" />
              {loadingBulk ? "Loading…" : "Load review set"}
            </button>
          </form>

          {showCreateBulkForm && (
            <form
              className="ux-legal-form"
              onSubmit={handleCreateBulkReview}
              data-testid="create-bulk-review-form"
            >
              <h3 className="ux-legal-form-title">New bulk review set</h3>
              <div className="ux-legal-form-grid">
                <label className="ux-legal-field">
                  <span>Profile ID</span>
                  <input
                    type="text"
                    value={bulkProfileId}
                    onChange={(e) => setBulkProfileId(e.target.value)}
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Matter ID</span>
                  <input
                    type="text"
                    value={bulkMatterId}
                    onChange={(e) => setBulkMatterId(e.target.value)}
                    required
                  />
                </label>
                <label className="ux-legal-field ux-legal-field--full">
                  <span>Review set title</span>
                  <input
                    type="text"
                    value={bulkTitle}
                    onChange={(e) => setBulkTitle(e.target.value)}
                    placeholder="e.g. Tenancy correspondence & annex bundle"
                    required
                  />
                </label>
                <label className="ux-legal-field ux-legal-field--full">
                  <span>Document IDs (comma or newline separated)</span>
                  <textarea
                    rows={2}
                    value={bulkDocIdsRaw}
                    onChange={(e) => setBulkDocIdsRaw(e.target.value)}
                    placeholder="doc-1, doc-2, doc-3"
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Number of stages</span>
                  <input
                    type="number"
                    min="1"
                    step="1"
                    value={bulkTotalStages}
                    onChange={(e) => setBulkTotalStages(e.target.value)}
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Budget per stage (in cents)</span>
                  <input
                    type="number"
                    min="0"
                    step="1"
                    value={bulkStageBudgetMinor}
                    onChange={(e) => setBulkStageBudgetMinor(e.target.value)}
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Work order ID (optional)</span>
                  <input
                    type="text"
                    value={bulkWorkOrderId}
                    onChange={(e) => setBulkWorkOrderId(e.target.value)}
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Sampling label (if sampled)</span>
                  <input
                    type="text"
                    value={bulkSamplingLabel}
                    onChange={(e) => setBulkSamplingLabel(e.target.value)}
                    placeholder="e.g. 20% random sample"
                  />
                </label>
                <label className="ux-legal-check ux-legal-field--full">
                  <input
                    type="checkbox"
                    checked={bulkIsSampled}
                    onChange={(e) => setBulkIsSampled(e.target.checked)}
                  />
                  <span>Sampled review set (a conclusion for the whole set stays blocked)</span>
                </label>
              </div>
              <div className="ux-legal-form-actions">
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setShowCreateBulkForm(false)}
                >
                  Cancel
                </button>
                <button type="submit" className="primary" disabled={busyBulk}>
                  {busyBulk ? "Creating…" : "Create bulk review set"}
                </button>
              </div>
            </form>
          )}

          {!bulkSet ? (
            <EmptyState icon={<FolderSearch size={22} />} title="No review set open">
              Load a bulk review set by ID, or create a new one to track coverage for each
              document.
            </EmptyState>
          ) : (
            <div className="ux-legal-product-body" data-testid="bulk-review-detail">
              <div className="ux-legal-order-head">
                <h3 className="ux-legal-order-title">{bulkSet.title}</h3>
                <span className={pillClass(statusTone(bulkSet.status))}>
                  {statusLabel(bulkSet.status)}
                </span>
                {bulkSet.is_sampled && (
                  <span className={pillClass("warning")}>
                    Sampled{bulkSet.sampling_label ? `: ${bulkSet.sampling_label}` : ""}
                  </span>
                )}
                <span className="ux-legal-row-aside num">Version {bulkSet.set_version}</span>
              </div>

              <dl className="ux-legal-order-stats">
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Internal cost</dt>
                  <dd className="ux-legal-stat-value num">
                    {minorAmount(bulkSet.estimated_cost_minor, "USD")} (not a client price)
                  </dd>
                </div>
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Stages approved</dt>
                  <dd className="ux-legal-stat-value num">
                    {bulkSet.approved_stages} of {bulkSet.total_stages} ·{" "}
                    {formatMinorAmount(bulkSet.stage_budget_minor, "USD")} per stage
                  </dd>
                </div>
              </dl>

              <details className="tech-details">
                <summary>Technical details</summary>
                <dl>
                  <dt>Set</dt>
                  <dd>{bulkSet.id}</dd>
                  <dt>Set hash</dt>
                  <dd>{bulkSet.set_hash}</dd>
                  <dt>Cost label</dt>
                  <dd>{bulkSet.cost_label}</dd>
                  <dt>Screening</dt>
                  <dd>{bulkSet.screening_id}</dd>
                  <dt>Consent</dt>
                  <dd>{bulkSet.substantive_consent_id}</dd>
                </dl>
              </details>

              {bulkConclusionGate && (
                <>
                  <dl
                    className="ux-legal-counts"
                    data-testid="bulk-coverage-counts"
                    aria-label="Per-document coverage counts"
                  >
                    <div className="ux-legal-stat">
                      <dt className="ux-legal-stat-label">Read</dt>
                      <dd className="ux-legal-stat-value num">{bulkConclusionGate.counts.read}</dd>
                    </div>
                    <div className="ux-legal-stat">
                      <dt className="ux-legal-stat-label">Partial</dt>
                      <dd className="ux-legal-stat-value num">{bulkConclusionGate.counts.partial}</dd>
                    </div>
                    <div className="ux-legal-stat">
                      <dt className="ux-legal-stat-label">Failed</dt>
                      <dd className="ux-legal-stat-value num">{bulkConclusionGate.counts.failed}</dd>
                    </div>
                    <div className="ux-legal-stat">
                      <dt className="ux-legal-stat-label">Unread</dt>
                      <dd className="ux-legal-stat-value num">{bulkConclusionGate.counts.unread}</dd>
                    </div>
                  </dl>

                  <div
                    className={
                      bulkConclusionGate.allowed
                        ? "ux-legal-banner ux-legal-banner--success"
                        : "ux-legal-banner ux-legal-banner--warning"
                    }
                    role={bulkConclusionGate.allowed ? "status" : "alert"}
                    data-testid="bulk-conclusion-gate"
                  >
                    <div>
                      <span className="ux-legal-banner-title">
                        {bulkConclusionGate.allowed ? (
                          <CheckCircle2 size={15} aria-hidden="true" />
                        ) : (
                          <AlertTriangle size={15} aria-hidden="true" />
                        )}
                        {bulkConclusionGate.badgeLabel}
                      </span>
                      <p className="ux-legal-banner-detail">{bulkConclusionGate.reason}</p>
                    </div>
                    {bulkSet.approved_stages < bulkSet.total_stages && (
                      <button
                        type="button"
                        className="secondary ux-legal-btn-sm"
                        onClick={() => void handleApproveNextBulkStage()}
                        disabled={busyBulk}
                      >
                        Approve stage {bulkSet.approved_stages + 1} of {bulkSet.total_stages}
                      </button>
                    )}
                  </div>
                </>
              )}

              <div className="ux-legal-product-block">
                <h3>
                  Document coverage{" "}
                  <span className="num">({(bulkSet.documents ?? []).length})</span>
                </h3>
                {(bulkSet.documents ?? []).length === 0 ? (
                  <p className="muted small">No document coverage rows returned.</p>
                ) : (
                  <div className="ux-legal-row-list">
                    {(bulkSet.documents ?? []).map((doc) => {
                      const draft = docCoverageDrafts[doc.document_id] ?? {
                        status: doc.coverage_status,
                        failureReason: doc.failure_reason ?? "",
                      };
                      return (
                        <div
                          key={doc.id}
                          className="ux-legal-row"
                          data-testid={`bulk-doc-row-${doc.document_id}`}
                        >
                          <div className="ux-legal-order-head">
                            <span className="ux-legal-row-title ux-legal-mono">{doc.document_id}</span>
                            <span className={pillClass(statusTone(doc.coverage_status))}>
                              {statusLabel(doc.coverage_status)}
                            </span>
                            <span className="ux-legal-row-aside num">Stage {doc.stage_number}</span>
                          </div>
                          {doc.failure_reason && (
                            <p className="ux-legal-meta-line">Gap: {doc.failure_reason}</p>
                          )}
                          <div className="ux-legal-product-lookup">
                            <label className="ux-legal-field">
                              <span>Coverage status</span>
                              <select
                                value={draft.status}
                                onChange={(e) =>
                                  setDocCoverageDrafts((prev) => ({
                                    ...prev,
                                    [doc.document_id]: {
                                      ...draft,
                                      status: e.target.value as BulkCoverageStatus,
                                    },
                                  }))
                                }
                              >
                                <option value="unread">Unread</option>
                                <option value="read">Read</option>
                                <option value="partial">Partial</option>
                                <option value="failed">Failed</option>
                              </select>
                            </label>
                            {(draft.status === "partial" || draft.status === "failed") && (
                              <label className="ux-legal-field">
                                <span>Failure / partial reason</span>
                                <input
                                  type="text"
                                  value={draft.failureReason}
                                  onChange={(e) =>
                                    setDocCoverageDrafts((prev) => ({
                                      ...prev,
                                      [doc.document_id]: {
                                        ...draft,
                                        failureReason: e.target.value,
                                      },
                                    }))
                                  }
                                  placeholder="e.g. OCR failed on pages 4-6"
                                />
                              </label>
                            )}
                            <button
                              type="button"
                              className="secondary"
                              onClick={() => void handleRecordDocCoverage(doc.document_id)}
                              disabled={busyBulk}
                            >
                              Update coverage
                            </button>
                          </div>
                          <details className="tech-details">
                            <summary>Technical details</summary>
                            <dl>
                              <dt>Version</dt>
                              <dd>{doc.document_version_id}</dd>
                              <dt>SHA-256</dt>
                              <dd>{shortHash(doc.document_sha256)}</dd>
                            </dl>
                          </details>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <form
                className="ux-legal-form"
                onSubmit={handleConcludeBulkReview}
                data-testid="bulk-conclusion-form"
              >
                <h3 className="ux-legal-form-title">Conclusion for the whole set</h3>
                {bulkSet.set_conclusion && (
                  <p className="plain-message">
                    <strong>Recorded conclusion:</strong> {bulkSet.set_conclusion}
                  </p>
                )}
                <label className="ux-legal-field">
                  <span>Conclusion (available once every document is read, on unsampled sets)</span>
                  <textarea
                    rows={3}
                    value={bulkConclusionDraft}
                    onChange={(e) => setBulkConclusionDraft(e.target.value)}
                    disabled={!bulkConclusionGate?.allowed || busyBulk}
                    placeholder={
                      bulkConclusionGate?.allowed
                        ? "Enter the verified set-level conclusion…"
                        : "Blocked until 100% of documents are marked read."
                    }
                  />
                </label>
                <div className="ux-legal-form-actions">
                  <button
                    type="submit"
                    className="primary"
                    disabled={
                      !bulkConclusionGate?.allowed || !bulkConclusionDraft.trim() || busyBulk
                    }
                  >
                    Record conclusion
                  </button>
                </div>
              </form>
            </div>
          )}
        </section>
      )}

      {/* ===================================================================
          SUB-TAB 3 — M9 Governed Open-Web Research
          =================================================================== */}
      {activeTab === "web_research" && (
        <section
          className="console-step ux-legal-section"
          aria-labelledby="phases-web-research-heading"
          data-testid="phases-section-web-research"
        >
          <div className="console-step-head">
            <h2 id="phases-web-research-heading">Web research</h2>
            <div className="ux-legal-head-actions">
              <button
                type="button"
                className="ux-legal-quiet-btn"
                onClick={() => void loadFindings(findingsWorkOrderFilter)}
                disabled={loadingFindings}
              >
                <RefreshCw size={14} aria-hidden="true" />
                {loadingFindings ? "Refreshing…" : "Refresh"}
              </button>
            </div>
          </div>
          <p className="muted">
            Search the open web with private details removed from the query. A lawyer must check
            every result before anyone relies on it.
          </p>

          <div
            className="ux-legal-banner ux-legal-banner--warning"
            role="note"
            data-testid="web-research-untrusted-banner"
          >
            <div>
              <span className="ux-legal-banner-title">
                <Globe size={16} aria-hidden="true" />
                {UNTRUSTED_WEB_FINDING_WARNING}
              </span>
              <p className="ux-legal-banner-detail">
                Web results are always stored as untrusted, never as official legal sources, and
                each one needs a lawyer to check the exact text.
              </p>
            </div>
          </div>

          <form
            className="ux-legal-form"
            onSubmit={handleRunWebResearch}
            data-testid="execute-web-research-form"
          >
            <h3 className="ux-legal-form-title">Run a web search</h3>
            <div className="ux-legal-form-grid">
              <label className="ux-legal-field">
                <span>Work order ID</span>
                <input
                  type="text"
                  value={webWorkOrderId}
                  onChange={(e) => setWebWorkOrderId(e.target.value)}
                  placeholder="wo-..."
                  required
                />
              </label>
              <label className="ux-legal-field">
                <span>Jurisdictions (comma-separated)</span>
                <input
                  type="text"
                  value={webJurisdictionsRaw}
                  onChange={(e) => setWebJurisdictionsRaw(e.target.value)}
                  placeholder="UK, EU, US-NY"
                />
              </label>
              <label className="ux-legal-field ux-legal-field--full">
                <span>Research query (client details are removed before searching)</span>
                <input
                  type="text"
                  value={webQuery}
                  onChange={(e) => setWebQuery(e.target.value)}
                  placeholder="e.g. Housing Act 2004 section 213 tenancy deposit protection deadline"
                  required
                />
              </label>
              <label className="ux-legal-field">
                <span>Topic (optional)</span>
                <input
                  type="text"
                  value={webTopic}
                  onChange={(e) => setWebTopic(e.target.value)}
                  placeholder="housing"
                />
              </label>
              <label className="ux-legal-field">
                <span>Private terms to redact (comma-separated)</span>
                <input
                  type="text"
                  value={webPrivateTermsRaw}
                  onChange={(e) => setWebPrivateTermsRaw(e.target.value)}
                  placeholder="Client Name, Street Address"
                />
              </label>
              <label className="ux-legal-field">
                <span>Firm-supplied URL (optional, firm members only)</span>
                <input
                  type="url"
                  value={webSuppliedUrl}
                  onChange={(e) => setWebSuppliedUrl(e.target.value)}
                  placeholder="https://www.legislation.gov.uk/..."
                />
              </label>
              <label className="ux-legal-field">
                <span>Number of results (1–20)</span>
                <input
                  type="number"
                  min="1"
                  max="20"
                  step="1"
                  value={webLimit}
                  onChange={(e) => setWebLimit(e.target.value)}
                />
              </label>
              <label className="ux-legal-check ux-legal-field--full">
                <input
                  type="checkbox"
                  checked={webIncludeGrounding}
                  onChange={(e) => setWebIncludeGrounding(e.target.checked)}
                />
                <span>Also use search grounding (results are still stored as untrusted)</span>
              </label>
            </div>
            <div className="ux-legal-form-actions">
              <button type="submit" className="primary" disabled={runningWebResearch}>
                {runningWebResearch ? "Searching…" : "Run web research"}
              </button>
            </div>
          </form>

          {lastWebRun && (
            <div className="ux-legal-banner ux-legal-banner--info" role="status">
              <div>
                <span className="ux-legal-banner-title">Query sent, with private terms removed</span>
                <p className="ux-legal-banner-detail">
                  <span className="ux-legal-mono">{lastWebRun.minimized_query}</span>
                  {lastWebRun.redactions.length > 0
                    ? ` · Redactions: ${lastWebRun.redactions.join(", ")}`
                    : " · No redactions triggered"}
                </p>
              </div>
            </div>
          )}

          <form
            className="ux-legal-product-lookup"
            onSubmit={(e) => {
              e.preventDefault();
              void loadFindings(findingsWorkOrderFilter);
            }}
          >
            <label className="ux-legal-field">
              <span>Filter findings by work order ID (optional)</span>
              <input
                type="text"
                value={findingsWorkOrderFilter}
                onChange={(e) => setFindingsWorkOrderFilter(e.target.value)}
                placeholder="All work orders"
              />
            </label>
            <button type="submit" className="secondary" disabled={loadingFindings}>
              Apply filter
            </button>
          </form>

          {loadingFindings && findings.length === 0 ? (
            <Skeleton label="Loading web research findings" variant="lines" count={3} />
          ) : findings.length === 0 ? (
            <EmptyState icon={<Globe size={22} />} title="No web findings yet">
              Run a search above. Results appear here for a lawyer to check.
            </EmptyState>
          ) : (
            <div className="ux-legal-orders-list" data-testid="web-findings-list">
              {findings.map((finding) => {
                const safety = getWebFindingSafetyInfo(finding);
                const safeLink = isSafeHttpUrl(finding.url);
                return (
                  <article
                    key={finding.id}
                    className="ux-legal-order-card"
                    data-testid={`web-finding-card-${finding.id}`}
                  >
                    <div className="ux-legal-order-head">
                      <h3 className="ux-legal-order-title">{finding.title}</h3>
                      <span className={pillClass(safety.tone)}>{safety.badgeLabel}</span>
                    </div>

                    <div
                      className="ux-legal-banner ux-legal-banner--warning"
                      role="note"
                      data-testid="web-finding-untrusted-warning"
                    >
                      <div>
                        <span className="ux-legal-banner-title">
                          <AlertTriangle size={16} aria-hidden="true" />
                          {safety.warning}
                        </span>
                        <p className="ux-legal-banner-detail">{safety.detail}</p>
                      </div>
                    </div>

                    <p className="ux-legal-order-instruction">{finding.snippet}</p>

                    <dl className="ux-legal-order-stats">
                      <div className="ux-legal-stat">
                        <dt className="ux-legal-stat-label">Jurisdiction</dt>
                        <dd className="ux-legal-stat-value">{finding.jurisdiction}</dd>
                      </div>
                      <div className="ux-legal-stat">
                        <dt className="ux-legal-stat-label">Retrieved</dt>
                        <dd className="ux-legal-stat-value num">
                          {formatDateTime(finding.retrieved_at)}
                        </dd>
                      </div>
                      <div className="ux-legal-stat">
                        <dt className="ux-legal-stat-label">Official source</dt>
                        <dd className="ux-legal-stat-value">
                          {finding.is_official_authority ? "Yes" : "No"}
                        </dd>
                      </div>
                      <div className="ux-legal-stat ux-legal-stat--wide">
                        <dt className="ux-legal-stat-label">Source</dt>
                        <dd className="ux-legal-stat-value">
                          {safeLink ? (
                            <a href={finding.url} target="_blank" rel="noopener noreferrer">
                              {finding.url}
                            </a>
                          ) : (
                            <span>{finding.url}</span>
                          )}
                        </dd>
                      </div>
                    </dl>

                    <details className="tech-details">
                      <summary>Technical details</summary>
                      <dl>
                        <dt>Finding</dt>
                        <dd>{finding.id}</dd>
                        <dt>Provenance</dt>
                        <dd>{finding.provenance_class}</dd>
                        <dt>Human review</dt>
                        <dd>{finding.requires_exact_human_review ? "required" : "optional"}</dd>
                        <dt>Source</dt>
                        <dd>
                          {finding.url_source} ({finding.source_api})
                        </dd>
                        <dt>Query sent</dt>
                        <dd>{finding.minimized_query}</dd>
                        <dt>Rights</dt>
                        <dd>{finding.rights_note}</dd>
                        <dt>SHA-256</dt>
                        <dd>{shortHash(finding.content_sha256)}</dd>
                      </dl>
                    </details>

                    {finding.verified_at && (
                      <div className="ux-legal-banner ux-legal-banner--info" role="status">
                        <div>
                          <span className="ux-legal-banner-title">
                            <CheckCircle2 size={16} aria-hidden="true" />
                            Verified by {finding.verified_by_professional_id} on{" "}
                            {formatDateTime(finding.verified_at)}
                          </span>
                          {finding.verification_notes && (
                            <p className="ux-legal-banner-detail">{finding.verification_notes}</p>
                          )}
                        </div>
                      </div>
                    )}

                    <form
                      className="ux-legal-product-lookup"
                      onSubmit={(e) => void handleVerifyFinding(finding.id, e)}
                      data-testid={`verify-web-finding-form-${finding.id}`}
                    >
                      <label className="ux-legal-field">
                        <span>Professional verification notes</span>
                        <input
                          type="text"
                          value={verifyDrafts[finding.id] ?? ""}
                          onChange={(e) =>
                            setVerifyDrafts((prev) => ({
                              ...prev,
                              [finding.id]: e.target.value,
                            }))
                          }
                          placeholder="Confirm statutory text against official source before citing…"
                          required
                        />
                      </label>
                      <button
                        type="submit"
                        className="secondary"
                        disabled={
                          verifyingFindingId === finding.id ||
                          !(verifyDrafts[finding.id] ?? "").trim()
                        }
                      >
                        {verifyingFindingId === finding.id ? "Verifying…" : "Verify finding"}
                      </button>
                    </form>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* ===================================================================
          SUB-TAB 4 — M10 Negotiation Support
          =================================================================== */}
      {activeTab === "negotiation" && (
        <section
          className="console-step ux-legal-section"
          aria-labelledby="phases-negotiation-heading"
          data-testid="phases-section-negotiation"
        >
          <div className="console-step-head">
            <h2 id="phases-negotiation-heading">Negotiation</h2>
            <div className="ux-legal-head-actions">
              <button
                type="button"
                className="primary"
                onClick={() => setShowCreateAuthorityForm((open) => !open)}
                aria-expanded={showCreateAuthorityForm}
              >
                <Plus size={16} aria-hidden="true" />
                {showCreateAuthorityForm ? "Close authority form" : "New negotiation authority"}
              </button>
            </div>
          </div>
          <p className="muted">
            The client sets what can be negotiated for one matter. Agents draft positions, and a
            lawyer sends them once the right people have approved the exact terms.
          </p>

          <div
            className="ux-legal-banner ux-legal-banner--info"
            role="note"
            data-testid="negotiation-no-direct-contact-banner"
          >
            <div>
              <span className="ux-legal-banner-title">
                <ShieldAlert size={16} aria-hidden="true" />
                {NEGOTIATION_NO_DIRECT_CONTACT_NOTICE}
              </span>
              <p className="ux-legal-banner-detail">
                Agents only draft positions for internal review. A lawyer or the firm&apos;s
                professional agent sends them through an approved channel. Binding or settlement
                positions need the client and a lawyer to approve the exact terms.
              </p>
            </div>
          </div>

          <div className="ux-legal-form-grid">
            <form
              className="ux-legal-product-lookup"
              onSubmit={(e) => {
                e.preventDefault();
                void loadAuthorityById(authorityLookupId);
              }}
            >
              <label className="ux-legal-field">
                <span>Negotiation authority ID</span>
                <input
                  type="text"
                  value={authorityLookupId}
                  onChange={(e) => setAuthorityLookupId(e.target.value)}
                  placeholder="Enter authority ID"
                />
              </label>
              <button
                type="submit"
                className="secondary"
                disabled={loadingNeg || !authorityLookupId.trim()}
              >
                Load authority
              </button>
            </form>

            <form
              className="ux-legal-product-lookup"
              onSubmit={(e) => {
                e.preventDefault();
                void loadPositionById(positionLookupId);
              }}
            >
              <label className="ux-legal-field">
                <span>Negotiation position ID</span>
                <input
                  type="text"
                  value={positionLookupId}
                  onChange={(e) => setPositionLookupId(e.target.value)}
                  placeholder="Enter position ID"
                />
              </label>
              <button
                type="submit"
                className="secondary"
                disabled={loadingNeg || !positionLookupId.trim()}
              >
                Load position
              </button>
            </form>
          </div>

          {showCreateAuthorityForm && (
            <form
              className="ux-legal-form"
              onSubmit={handleCreateAuthority}
              data-testid="create-negotiation-authority-form"
            >
              <h3 className="ux-legal-form-title">New negotiation authority</h3>
              <div className="ux-legal-form-grid">
                <label className="ux-legal-field">
                  <span>Profile ID</span>
                  <input
                    type="text"
                    value={authProfileId}
                    onChange={(e) => setAuthProfileId(e.target.value)}
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Matter ID</span>
                  <input
                    type="text"
                    value={authMatterId}
                    onChange={(e) => setAuthMatterId(e.target.value)}
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Engagement reference</span>
                  <input
                    type="text"
                    value={authEngagementRef}
                    onChange={(e) => setAuthEngagementRef(e.target.value)}
                    placeholder="ENG-2026-001"
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Counterparty name</span>
                  <input
                    type="text"
                    value={authCounterparty}
                    onChange={(e) => setAuthCounterparty(e.target.value)}
                    placeholder="e.g. Marlowe Lettings Ltd"
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Approved outbound channel</span>
                  <input
                    type="text"
                    value={authChannel}
                    onChange={(e) => setAuthChannel(e.target.value)}
                    placeholder="firm_email_gateway"
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Authority expires at</span>
                  <input
                    type="datetime-local"
                    value={authExpiresAt}
                    onChange={(e) => setAuthExpiresAt(e.target.value)}
                    required
                  />
                </label>
                <label className="ux-legal-field ux-legal-field--full">
                  <span>Objectives (one per line or comma-separated)</span>
                  <textarea
                    rows={2}
                    value={authObjectivesRaw}
                    onChange={(e) => setAuthObjectivesRaw(e.target.value)}
                    placeholder="Full return of £1,450 deposit, statutory penalty settlement"
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Allowed concessions (optional)</span>
                  <input
                    type="text"
                    value={authConcessionsRaw}
                    onChange={(e) => setAuthConcessionsRaw(e.target.value)}
                    placeholder="14-day payment schedule"
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Excluded terms (optional)</span>
                  <input
                    type="text"
                    value={authExcludedRaw}
                    onChange={(e) => setAuthExcludedRaw(e.target.value)}
                    placeholder="Broad NDA, waiver of statutory rights"
                  />
                </label>
              </div>
              <div className="ux-legal-form-actions">
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setShowCreateAuthorityForm(false)}
                >
                  Cancel
                </button>
                <button type="submit" className="primary" disabled={busyNeg}>
                  {busyNeg ? "Creating…" : "Create negotiation authority"}
                </button>
              </div>
            </form>
          )}

          {authority && (
            <article className="ux-legal-order-card" data-testid="negotiation-authority-card">
              <div className="ux-legal-order-head">
                <h3 className="ux-legal-order-title">
                  Authority to negotiate with {authority.counterparty_name}
                </h3>
                <span className={pillClass(statusTone(authority.status))}>
                  {statusLabel(authority.status)}
                </span>
              </div>

              <dl className="ux-legal-order-stats">
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Engagement</dt>
                  <dd className="ux-legal-stat-value">
                    {authority.engagement_reference} · {authority.matter_id}
                  </dd>
                </div>
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Approved channel</dt>
                  <dd className="ux-legal-stat-value">
                    {authority.approved_channel ? humanize(authority.approved_channel) : "Not yet set"}
                  </dd>
                </div>
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Expires</dt>
                  <dd className="ux-legal-stat-value num">
                    {formatDateTime(authority.expires_at)}
                  </dd>
                </div>
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Client approval</dt>
                  <dd className="ux-legal-stat-value">
                    {authority.client_approved_at
                      ? `Approved ${formatDateTime(authority.client_approved_at)}`
                      : "Waiting for the client to approve"}
                  </dd>
                </div>
              </dl>

              <details className="tech-details">
                <summary>Technical details</summary>
                <dl>
                  <dt>Authority</dt>
                  <dd>{authority.id}</dd>
                  <dt>Authority hash</dt>
                  <dd>{authority.authority_hash}</dd>
                  <dt>Channel</dt>
                  <dd>{authority.approved_channel ?? "—"}</dd>
                </dl>
              </details>

              <div className="ux-legal-product-block">
                <h4>Scope</h4>
                <p className="ux-legal-meta-line">
                  <strong>Objectives:</strong> {authority.objectives.join("; ") || "—"}
                </p>
                {authority.allowed_concessions.length > 0 && (
                  <p className="ux-legal-meta-line">
                    <strong>Allowed concessions:</strong> {authority.allowed_concessions.join("; ")}
                  </p>
                )}
                {authority.excluded_terms.length > 0 && (
                  <p className="ux-legal-meta-line">
                    <strong>Excluded terms:</strong> {authority.excluded_terms.join("; ")}
                  </p>
                )}
              </div>

              <div className="ux-legal-order-actions">
                <div className="ux-legal-product-actions">
                  {authority.status === "draft" && (
                    <button
                      type="button"
                      className="secondary ux-legal-btn-sm"
                      onClick={() => void handleClientApproveAuthority()}
                      disabled={busyNeg}
                    >
                      Client approve exact authority
                    </button>
                  )}
                  {authority.status === "active" && (
                    <button
                      type="button"
                      className="secondary ux-legal-btn-sm"
                      onClick={() => setShowDraftPositionForm((open) => !open)}
                    >
                      <Plus size={14} aria-hidden="true" />
                      {showDraftPositionForm ? "Close position form" : "Draft position"}
                    </button>
                  )}
                </div>
                {authority.status !== "revoked" && (
                  <button
                    type="button"
                    className="secondary danger ux-legal-btn-sm"
                    onClick={() => void handleRevokeAuthority()}
                    disabled={busyNeg}
                  >
                    Revoke authority
                  </button>
                )}
              </div>
            </article>
          )}

          {showDraftPositionForm && authority && (
            <form
              className="ux-legal-form"
              onSubmit={handleDraftPosition}
              data-testid="draft-negotiation-position-form"
            >
              <h3 className="ux-legal-form-title">
                Draft a position for {authority.counterparty_name}
              </h3>
              <div className="ux-legal-form-grid">
                <label className="ux-legal-field">
                  <span>Position kind</span>
                  <select
                    value={posKind}
                    onChange={(e) => {
                      const next = e.target.value;
                      setPosKind(next);
                      const matched = POSITION_KINDS.find((k) => k.value === next);
                      if (matched?.bindingDefault) {
                        setPosBinding(true);
                        setPosActionMode("human_required");
                      }
                    }}
                  >
                    {POSITION_KINDS.map((k) => (
                      <option key={k.value} value={k.value}>
                        {k.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="ux-legal-field">
                  <span>Action mode</span>
                  <select
                    value={posBinding ? "human_required" : posActionMode}
                    disabled={posBinding}
                    onChange={(e) => setPosActionMode(e.target.value as NegotiationActionMode)}
                  >
                    <option value="human_required">A person must send it</option>
                    <option value="automatic">Automatic (non-binding only)</option>
                  </select>
                </label>
                <label className="ux-legal-field ux-legal-field--full">
                  <span>Position summary</span>
                  <input
                    type="text"
                    value={posSummary}
                    onChange={(e) => setPosSummary(e.target.value)}
                    placeholder="e.g. Proposed settlement of £2,900 payable within 14 days"
                    required
                  />
                </label>
                <label className="ux-legal-field ux-legal-field--full">
                  <span>Exact terms body</span>
                  <textarea
                    rows={3}
                    value={posTermsText}
                    onChange={(e) => setPosTermsText(e.target.value)}
                    placeholder="Full terms. Approvals apply to this exact text."
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Proposed channel</span>
                  <input
                    type="text"
                    value={posChannel}
                    onChange={(e) => setPosChannel(e.target.value)}
                    placeholder="firm_email_gateway"
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Work order ID (optional)</span>
                  <input
                    type="text"
                    value={posWorkOrderId}
                    onChange={(e) => setPosWorkOrderId(e.target.value)}
                  />
                </label>
                <label className="ux-legal-check ux-legal-field--full">
                  <input
                    type="checkbox"
                    checked={posBinding}
                    onChange={(e) => {
                      setPosBinding(e.target.checked);
                      if (e.target.checked) setPosActionMode("human_required");
                    }}
                  />
                  <span>
                    Binding or settlement position (the client and a lawyer must both approve the
                    exact terms)
                  </span>
                </label>
              </div>
              <div className="ux-legal-form-actions">
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setShowDraftPositionForm(false)}
                >
                  Cancel
                </button>
                <button type="submit" className="primary" disabled={busyNeg}>
                  {busyNeg ? "Drafting…" : "Save draft position"}
                </button>
              </div>
            </form>
          )}

          {position && negotiationApproval && (
            <article className="ux-legal-order-card" data-testid="negotiation-position-card">
              <div className="ux-legal-order-head">
                <h3 className="ux-legal-order-title">{position.summary}</h3>
                <span className={pillClass(statusTone(position.status))}>
                  {statusLabel(position.status)}
                </span>
                {position.is_binding_or_settlement && (
                  <span className={pillClass("warning")}>Binding or settlement</span>
                )}
              </div>

              <div
                className={
                  negotiationApproval.canDispatch || position.status === "dispatched"
                    ? "ux-legal-banner ux-legal-banner--success"
                    : "ux-legal-banner ux-legal-banner--warning"
                }
                role="status"
                data-testid="negotiation-dual-approval-status"
              >
                <div>
                  <span className="ux-legal-banner-title">
                    {negotiationApproval.requiresDualApproval
                      ? "Dual client + professional exact-terms approval"
                      : "Professional exact-terms approval"}
                  </span>
                  <p className="ux-legal-banner-detail">{negotiationApproval.summary}</p>
                </div>
                <span className={pillClass(negotiationApproval.tone)}>
                  {negotiationApproval.badgeLabel}
                </span>
              </div>

              <dl className="ux-legal-order-stats">
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Client approval</dt>
                  <dd className="ux-legal-stat-value">
                    {negotiationApproval.clientApprovedExact
                      ? `Approved ${formatDateTime(position.client_approved_at)}`
                      : "Waiting for the client"}
                  </dd>
                </div>
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Lawyer approval</dt>
                  <dd className="ux-legal-stat-value">
                    {negotiationApproval.professionalApprovedExact
                      ? `Approved ${formatDateTime(position.professional_approved_at)}`
                      : "Waiting for a lawyer"}
                  </dd>
                </div>
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Channel</dt>
                  <dd className="ux-legal-stat-value">
                    {position.channel ? humanize(position.channel) : "Not set"} (
                    {position.channel_approved ? "approved" : "not approved"})
                  </dd>
                </div>
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Agent contact</dt>
                  <dd className="ux-legal-stat-value">
                    {negotiationApproval.legalAgentContactBlocked
                      ? "Blocked — draft only"
                      : "Restricted"}
                  </dd>
                </div>
              </dl>

              <details className="tech-details">
                <summary>Technical details</summary>
                <dl>
                  <dt>Position</dt>
                  <dd>{position.id}</dd>
                  <dt>Terms hash</dt>
                  <dd>{position.terms_hash}</dd>
                  <dt>Status</dt>
                  <dd>{position.status}</dd>
                </dl>
              </details>

              {position.status !== "dispatched" && (
                <>
                  <div className="ux-legal-approvals">
                    <h4 className="ux-legal-form-title">Approve the exact terms</h4>
                    <div className="ux-legal-approval-row">
                      <button
                        type="button"
                        className="secondary ux-legal-btn-sm"
                        onClick={() => void handleClientApprovePosition()}
                        disabled={busyNeg || negotiationApproval.clientApprovedExact}
                      >
                        {negotiationApproval.clientApprovedExact
                          ? "Client exact terms approved"
                          : "Client approve exact terms"}
                      </button>
                    </div>
                    <div className="ux-legal-approval-row ux-legal-product-lookup">
                    <label className="ux-legal-field">
                      <span>Lawyer: approved channel (optional)</span>
                      <input
                        type="text"
                        value={profApproveChannel}
                        onChange={(e) => setProfApproveChannel(e.target.value)}
                        placeholder="firm_email_gateway"
                      />
                    </label>
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => void handleProfessionalApprovePosition()}
                      disabled={busyNeg || negotiationApproval.professionalApprovedExact}
                    >
                      {negotiationApproval.professionalApprovedExact
                        ? "Professional exact terms approved"
                        : "Professional approve exact terms"}
                    </button>
                    </div>
                  </div>

                  <form
                    className="ux-legal-form"
                    onSubmit={handleDispatchPosition}
                    data-testid="dispatch-negotiation-form"
                  >
                    <h4 className="ux-legal-form-title">Send through an approved channel</h4>
                    <p className="ux-legal-agent-explanation">
                      {NEGOTIATION_NO_DIRECT_CONTACT_NOTICE}. A lawyer or the firm&apos;s
                      professional agent sends the position.
                    </p>
                    <div className="ux-legal-form-grid">
                      <label className="ux-legal-field">
                        <span>Dispatching actor</span>
                        <select
                          value={dispatchActorType}
                          onChange={(e) =>
                            setDispatchActorType(
                              e.target.value as "professional_human" | "professional_agent",
                            )
                          }
                        >
                          <option value="professional_human">Professional human</option>
                          <option value="professional_agent">Firm professional agent</option>
                        </select>
                      </label>
                      <label className="ux-legal-field">
                        <span>Channel</span>
                        <input
                          type="text"
                          value={dispatchChannel}
                          onChange={(e) => setDispatchChannel(e.target.value)}
                          placeholder={position.channel ?? "firm_email_gateway"}
                        />
                      </label>
                      <label className="ux-legal-field ux-legal-field--full">
                        <span>Outbox receipt reference (optional)</span>
                        <input
                          type="text"
                          value={dispatchReceiptRef}
                          onChange={(e) => setDispatchReceiptRef(e.target.value)}
                          placeholder="MSG-OUTBOX-2026-..."
                        />
                      </label>
                    </div>
                    <div className="ux-legal-form-actions">
                      <button
                        type="submit"
                        className="primary"
                        disabled={busyNeg || !negotiationApproval.canDispatch}
                      >
                        <Send size={14} aria-hidden="true" />
                        Dispatch position
                      </button>
                    </div>
                  </form>
                </>
              )}

              {position.status === "dispatched" && (
                <div className="ux-legal-banner ux-legal-banner--success" role="status">
                  <div>
                    <span className="ux-legal-banner-title">
                      <CheckCircle2 size={16} aria-hidden="true" />
                      Sent by {humanize(position.dispatched_by_actor_type).toLowerCase()} on{" "}
                      {formatDateTime(position.dispatched_at)}
                    </span>
                    {position.outbox_receipt_reference && (
                      <p className="ux-legal-banner-detail">
                        Outbox receipt: {position.outbox_receipt_reference}
                      </p>
                    )}
                  </div>
                </div>
              )}
            </article>
          )}
        </section>
      )}

      {/* ===================================================================
          SUB-TAB 5 — M10 Filing Preparation & Submission
          =================================================================== */}
      {activeTab === "filing" && (
        <section
          className="console-step ux-legal-section"
          aria-labelledby="phases-filing-heading"
          data-testid="phases-section-filing"
        >
          <div className="console-step-head">
            <h2 id="phases-filing-heading">Filing</h2>
            <div className="ux-legal-head-actions">
              <button
                type="button"
                className="primary"
                onClick={() => setShowCreateFilingForm((open) => !open)}
                aria-expanded={showCreateFilingForm}
              >
                <Plus size={16} aria-hidden="true" />
                {showCreateFilingForm ? "Close filing form" : "New filing package"}
              </button>
            </div>
          </div>
          <p className="muted">
            Prepare a court filing. The client authorizes the exact package, a lawyer confirms the
            forum, deadline and fee, and a person submits it.
          </p>

          <div
            className="ux-legal-banner ux-legal-banner--info"
            role="note"
            data-testid="filing-human-required-banner"
          >
            <div>
              <span className="ux-legal-banner-title">
                <Scale size={16} aria-hidden="true" />
                {FILING_HUMAN_REQUIRED_NOTICE}
              </span>
              <p className="ux-legal-banner-detail">
                A person always submits a filing, and each submission reference is recorded once.
                Deadlines worked out by an agent stay unconfirmed until a lawyer confirms them.
              </p>
            </div>
          </div>

          <form
            className="ux-legal-product-lookup"
            onSubmit={(e) => {
              e.preventDefault();
              void loadFilingById(filingLookupId);
            }}
          >
            <label className="ux-legal-field">
              <span>Filing package ID</span>
              <input
                type="text"
                value={filingLookupId}
                onChange={(e) => setFilingLookupId(e.target.value)}
                placeholder="Enter filing package ID"
              />
            </label>
            <button
              type="submit"
              className="secondary"
              disabled={loadingFiling || !filingLookupId.trim()}
            >
              <FileCheck2 size={14} aria-hidden="true" />
              {loadingFiling ? "Loading…" : "Load filing package"}
            </button>
          </form>

          {showCreateFilingForm && (
            <form
              className="ux-legal-form"
              onSubmit={handleCreateFilingPackage}
              data-testid="create-filing-package-form"
            >
              <h3 className="ux-legal-form-title">New filing package</h3>
              <div className="ux-legal-form-grid">
                <label className="ux-legal-field">
                  <span>Profile ID</span>
                  <input
                    type="text"
                    value={filingProfileId}
                    onChange={(e) => setFilingProfileId(e.target.value)}
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Matter ID</span>
                  <input
                    type="text"
                    value={filingMatterId}
                    onChange={(e) => setFilingMatterId(e.target.value)}
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Engagement reference</span>
                  <input
                    type="text"
                    value={filingEngagementRef}
                    onChange={(e) => setFilingEngagementRef(e.target.value)}
                    placeholder="ENG-2026-001"
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Forum</span>
                  <input
                    type="text"
                    value={filingForum}
                    onChange={(e) => setFilingForum(e.target.value)}
                    placeholder="County Court Money Claims Centre"
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Jurisdiction</span>
                  <input
                    type="text"
                    value={filingJurisdiction}
                    onChange={(e) => setFilingJurisdiction(e.target.value)}
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Package title</span>
                  <input
                    type="text"
                    value={filingTitle}
                    onChange={(e) => setFilingTitle(e.target.value)}
                    placeholder="Part 8 Claim Form (Form N208) — Deposit Penalty"
                    required
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Candidate deadline worked out by an agent (optional)</span>
                  <input
                    type="datetime-local"
                    value={filingDeadlineInput}
                    onChange={(e) => setFilingDeadlineInput(e.target.value)}
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Filing fee (in pence or cents)</span>
                  <input
                    type="number"
                    min="0"
                    step="1"
                    value={filingFeeMinor}
                    onChange={(e) => setFilingFeeMinor(e.target.value)}
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Fee currency (e.g. GBP)</span>
                  <input
                    type="text"
                    maxLength={3}
                    value={filingFeeCurrency}
                    onChange={(e) => setFilingFeeCurrency(e.target.value.toUpperCase())}
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Fee authority reference (optional)</span>
                  <input
                    type="text"
                    value={filingFeeAuthRef}
                    onChange={(e) => setFilingFeeAuthRef(e.target.value)}
                    placeholder="FEE-AUTH-2026-01"
                  />
                </label>
                <label className="ux-legal-field ux-legal-field--full">
                  <span>Work order ID (optional)</span>
                  <input
                    type="text"
                    value={filingWorkOrderId}
                    onChange={(e) => setFilingWorkOrderId(e.target.value)}
                  />
                </label>
              </div>
              <div className="ux-legal-form-actions">
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setShowCreateFilingForm(false)}
                >
                  Cancel
                </button>
                <button type="submit" className="primary" disabled={busyFiling}>
                  {busyFiling ? "Creating…" : "Create filing package"}
                </button>
              </div>
            </form>
          )}

          {!filingPkg || !filingDeadlineInfo || !filingSubmissionGate ? (
            <EmptyState icon={<FileCheck2 size={22} />} title="No filing package open">
              Load a filing package by ID, or create a new one to manage approvals, the deadline
              and submission.
            </EmptyState>
          ) : (
            <div className="ux-legal-product-body" data-testid="filing-package-card">
              <div className="ux-legal-order-head">
                <h3 className="ux-legal-order-title">{filingPkg.title}</h3>
                <span className={pillClass(statusTone(filingPkg.status))}>
                  {statusLabel(filingPkg.status)}
                </span>
                <span
                  className={`${pillClass(filingDeadlineInfo.tone)} pill--plain`}
                  data-testid="filing-deadline-badge"
                >
                  <Clock size={12} aria-hidden="true" />
                  {filingDeadlineInfo.badgeLabel}
                </span>
              </div>

              <div
                className={
                  filingDeadlineInfo.isConfirmed
                    ? "ux-legal-banner ux-legal-banner--success"
                    : "ux-legal-banner ux-legal-banner--warning"
                }
                role="note"
              >
                <div>
                  <span className="ux-legal-banner-title">
                    <Clock size={16} aria-hidden="true" />
                    {filingDeadlineInfo.badgeLabel}: {formatDateTime(filingPkg.computed_deadline_at)}
                  </span>
                  <p className="ux-legal-banner-detail">{filingDeadlineInfo.explanation}</p>
                </div>
              </div>

              <dl className="ux-legal-order-stats">
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Forum</dt>
                  <dd className="ux-legal-stat-value">
                    {filingPkg.forum.includes(filingPkg.jurisdiction)
                      ? filingPkg.forum
                      : `${filingPkg.forum} (${filingPkg.jurisdiction})`}
                  </dd>
                </div>
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Filing fee</dt>
                  <dd className="ux-legal-stat-value num">
                    {formatMinorAmount(filingPkg.filing_fee_minor, filingPkg.filing_fee_currency)}{" "}
                    {filingPkg.filing_fee_currency}
                    {filingPkg.fee_authority_reference
                      ? ` · Ref ${filingPkg.fee_authority_reference}`
                      : ""}
                  </dd>
                </div>
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Client authorization</dt>
                  <dd className="ux-legal-stat-value">
                    {filingSubmissionGate.clientAuthorizedExact
                      ? `Authorized ${formatDateTime(filingPkg.client_authorized_at)}`
                      : "Waiting for the client"}
                  </dd>
                </div>
                <div className="ux-legal-stat">
                  <dt className="ux-legal-stat-label">Lawyer approval</dt>
                  <dd className="ux-legal-stat-value">
                    {filingSubmissionGate.professionalApprovedExact &&
                    filingSubmissionGate.forumDeadlineFeesConfirmed
                      ? `Approved and confirmed ${formatDateTime(filingPkg.professional_approved_at)}`
                      : "Waiting for a lawyer to confirm forum, deadline and fee"}
                  </dd>
                </div>
              </dl>

              <details className="tech-details">
                <summary>Technical details</summary>
                <dl>
                  <dt>Package</dt>
                  <dd>{filingPkg.id}</dd>
                  <dt>Package hash</dt>
                  <dd>{filingPkg.package_hash}</dd>
                  <dt>Status</dt>
                  <dd>{filingPkg.status}</dd>
                </dl>
              </details>

              <div className="ux-legal-form-grid">
                <div className="ux-legal-form">
                  <h4 className="ux-legal-form-title">
                    <span className="ux-legal-step-label">Step 1 of 3</span>
                    Client authorization
                  </h4>
                  <p className="ux-legal-agent-explanation">
                    The client authorizes this exact package. Any change to it needs a new
                    authorization.
                  </p>
                  <div className="ux-legal-form-actions">
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => void handleClientAuthorizeFiling()}
                      disabled={busyFiling || filingSubmissionGate.clientAuthorizedExact}
                    >
                      {filingSubmissionGate.clientAuthorizedExact
                        ? "Client authorized"
                        : "Authorize exact package"}
                    </button>
                  </div>
                </div>

                <form
                  className="ux-legal-form"
                  onSubmit={handleProfessionalApproveFiling}
                  data-testid="filing-professional-approve-form"
                >
                  <h4 className="ux-legal-form-title">
                    <span className="ux-legal-step-label">Step 2 of 3</span>
                    Lawyer approval and deadline
                  </h4>
                  <label className="ux-legal-field">
                    <span>Fee authority reference (optional)</span>
                    <input
                      type="text"
                      value={profFeeAuthRef}
                      onChange={(e) => setProfFeeAuthRef(e.target.value)}
                      placeholder="FEE-AUTH-..."
                    />
                  </label>
                  <label className="ux-legal-check">
                    <input
                      type="checkbox"
                      checked={profConfirmForumDeadlineFees}
                      onChange={(e) => setProfConfirmForumDeadlineFees(e.target.checked)}
                    />
                    <span>I confirm the forum, the candidate deadline and the filing fee</span>
                  </label>
                  <div className="ux-legal-form-actions">
                    <button
                      type="submit"
                      className="secondary"
                      disabled={busyFiling}
                    >
                      Approve and confirm
                    </button>
                  </div>
                </form>
              </div>

              <form
                className="ux-legal-form"
                onSubmit={handleSubmitFiling}
                data-testid="filing-submit-form"
              >
                <div className="ux-legal-order-head ux-legal-order-head--split">
                  <h4 className="ux-legal-form-title">
                    <span className="ux-legal-step-label">Step 3 of 3</span>
                    Submit the filing or record a receipt
                  </h4>
                  <span className={pillClass("neutral")}>A person must submit</span>
                </div>
                <p className="ux-legal-agent-explanation">
                  {FILING_HUMAN_REQUIRED_NOTICE}.{" "}
                  {filingSubmissionGate.readyToSubmit
                    ? "The client and the lawyer have both approved."
                    : `Still needed: ${filingSubmissionGate.missingReasons.join(", ")}.`}
                </p>
                <div className="ux-legal-form-grid">
                  <label className="ux-legal-field">
                    <span>Submission reference (stops duplicate filings)</span>
                    <input
                      type="text"
                      value={submitActionIdentity}
                      onChange={(e) => setSubmitActionIdentity(e.target.value)}
                      required
                    />
                  </label>
                  <label className="ux-legal-field">
                    <span>Submission channel</span>
                    <select
                      value={submitChannel}
                      onChange={(e) => setSubmitChannel(e.target.value as FilingSubmissionChannel)}
                    >
                      <option value="manual_with_receipt">Manual filing with receipt</option>
                      <option value="verified_forum_adapter">Verified forum adapter</option>
                    </select>
                  </label>
                  <label className="ux-legal-field">
                    <span>Receipt reference (optional)</span>
                    <input
                      type="text"
                      value={submitReceiptRef}
                      onChange={(e) => setSubmitReceiptRef(e.target.value)}
                      placeholder="COURT-RCPT-2026-..."
                    />
                  </label>
                  <label className="ux-legal-field">
                    <span>Initial submission outcome</span>
                    <select
                      value={submitInitialStatus}
                      onChange={(e) =>
                        setSubmitInitialStatus(
                          e.target.value as "submitted" | "confirmed" | "uncertain",
                        )
                      }
                    >
                      <option value="submitted">Submitted</option>
                      <option value="confirmed">Confirmed (receipt verified)</option>
                      <option value="uncertain">Uncertain (needs reconciling)</option>
                    </select>
                  </label>
                </div>
                <div className="ux-legal-form-actions">
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setSubmitActionIdentity(makeClientKey("filing-sub"))}
                  >
                    New reference
                  </button>
                  <button
                    type="submit"
                    className="primary"
                    disabled={busyFiling || !filingSubmissionGate.readyToSubmit}
                  >
                    {busyFiling ? "Submitting…" : "Record human-required filing"}
                  </button>
                </div>
              </form>

              <div className="ux-legal-product-block">
                <h4>
                  Submissions <span className="num">({(filingPkg.submissions ?? []).length})</span>
                </h4>
                {(filingPkg.submissions ?? []).length === 0 ? (
                  <p className="muted small">No submissions recorded for this package yet.</p>
                ) : (
                  <div className="ux-legal-row-list">
                    {(filingPkg.submissions ?? []).map((sub) => {
                      const recDraft = reconcileDrafts[sub.id] ?? {
                        status: "confirmed" as const,
                        receipt: sub.receipt_reference ?? "",
                        notes: "",
                      };
                      return (
                        <div
                          key={sub.id}
                          className="ux-legal-row"
                          data-testid={`filing-submission-row-${sub.id}`}
                        >
                          <div className="ux-legal-order-head">
                            <span className="ux-legal-row-title">
                              {humanize(sub.submission_channel)}
                            </span>
                            <span className={pillClass(statusTone(sub.status))}>
                              {statusLabel(sub.status)}
                            </span>
                            {sub.replayed && (
                              <span className={pillClass("info")}>Repeat of earlier submission</span>
                            )}
                          </div>
                          <p className="ux-legal-meta-line num">
                            Receipt {sub.receipt_reference ?? "not yet recorded"} · Submitted{" "}
                            {formatDateTime(sub.submitted_at)}
                            {sub.reconciled_at
                              ? ` · Reconciled ${formatDateTime(sub.reconciled_at)}`
                              : ""}
                          </p>
                          {sub.reconciliation_notes && (
                            <p className="ux-legal-meta-line">
                              Reconciliation notes: {sub.reconciliation_notes}
                            </p>
                          )}
                          <details className="tech-details">
                            <summary>Technical details</summary>
                            <dl>
                              <dt>Submission</dt>
                              <dd>{sub.id}</dd>
                              <dt>Reference</dt>
                              <dd>{sub.action_identity}</dd>
                              <dt>Action mode</dt>
                              <dd>{sub.action_mode}</dd>
                            </dl>
                          </details>
                          {sub.status === "uncertain" && (
                            <form
                              className="ux-legal-form"
                              onSubmit={(e) => void handleReconcileSubmission(sub.id, e)}
                              data-testid={`reconcile-form-${sub.id}`}
                            >
                              <h5 className="ux-legal-form-title">
                                Reconcile this submission
                              </h5>
                              <div className="ux-legal-form-grid">
                                <label className="ux-legal-field">
                                  <span>Reconciled status</span>
                                  <select
                                    value={recDraft.status}
                                    onChange={(e) =>
                                      setReconcileDrafts((prev) => ({
                                        ...prev,
                                        [sub.id]: {
                                          ...recDraft,
                                          status: e.target.value as "confirmed" | "failed",
                                        },
                                      }))
                                    }
                                  >
                                    <option value="confirmed">Confirmed</option>
                                    <option value="failed">Failed</option>
                                  </select>
                                </label>
                                <label className="ux-legal-field">
                                  <span>Receipt reference</span>
                                  <input
                                    type="text"
                                    value={recDraft.receipt}
                                    onChange={(e) =>
                                      setReconcileDrafts((prev) => ({
                                        ...prev,
                                        [sub.id]: { ...recDraft, receipt: e.target.value },
                                      }))
                                    }
                                    placeholder="COURT-CONFIRMED-..."
                                  />
                                </label>
                                <label className="ux-legal-field ux-legal-field--full">
                                  <span>Reconciliation notes</span>
                                  <input
                                    type="text"
                                    value={recDraft.notes}
                                    onChange={(e) =>
                                      setReconcileDrafts((prev) => ({
                                        ...prev,
                                        [sub.id]: { ...recDraft, notes: e.target.value },
                                      }))
                                    }
                                    placeholder="Verified court portal docket receipt number."
                                  />
                                </label>
                              </div>
                              <div className="ux-legal-form-actions">
                                <button type="submit" className="primary" disabled={busyFiling}>
                                  Reconcile submission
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
            </div>
          )}
        </section>
      )}
    </div>
  );
}
