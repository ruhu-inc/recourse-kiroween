import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  FileCheck2,
  FolderSearch,
  Globe,
  Handshake,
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
  COST_LABEL_FIRM_INTERNAL,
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
  WORK_PLAN_INTERNAL_COST_NOTICE,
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
  { id: "work_plans", label: "Work Plans" },
  { id: "bulk_review", label: "Bulk Review" },
  { id: "web_research", label: "Web Research" },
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

function badgeClass(tone: StatusBadgeTone): string {
  return `ux-legal-badge ux-legal-badge--${tone}`;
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
      <div
        className="ux-legal-filter-bar"
        role="tablist"
        aria-label="Legal agent workflows (Work Plans, M9, and M10)"
      >
        {SUB_TABS.map((tab) => (
          <button
            key={tab.id}
            id={`phases-tab-${tab.id}`}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.id}
            aria-pressed={activeTab === tab.id}
            className="ux-legal-filter-btn"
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
          className="ux-legal-section"
          aria-labelledby="phases-work-plans-heading"
          data-testid="phases-section-work-plans"
        >
          <div className="ux-legal-section-head">
            <div>
              <h3 id="phases-work-plans-heading">Coordinated Work Plans &amp; Internal Cost Estimates</h3>
              <p className="ux-legal-section-desc">
                Multi-step firm work plans with explicit step dependencies, live freshness sync,
                and payment-before-start gating.
              </p>
            </div>
            <div className="ux-legal-header-actions">
              <button
                type="button"
                className="secondary"
                onClick={() => void loadWorkPlans()}
                disabled={loadingPlans}
              >
                <RefreshCw size={14} aria-hidden="true" />
                {loadingPlans ? "Refreshing…" : "Refresh plans"}
              </button>
              <button
                type="button"
                className="primary"
                onClick={() => setShowCreatePlanForm((open) => !open)}
                aria-expanded={showCreatePlanForm}
              >
                <Plus size={14} aria-hidden="true" />
                {showCreatePlanForm ? "Close plan form" : "New work plan"}
              </button>
            </div>
          </div>

          <div
            className="ux-legal-banner ux-legal-banner--private"
            role="note"
            data-testid="work-plan-internal-cost-banner"
          >
            <div>
              <span className="ux-legal-banner-title">
                <Lock size={15} aria-hidden="true" />
                {WORK_PLAN_INTERNAL_COST_NOTICE}
              </span>
              <p className="ux-legal-banner-detail">
                Every estimate below carries the strict label <strong>{COST_LABEL_FIRM_INTERNAL}</strong>{" "}
                (never a client price), grants no authority on its own, and stays unreadable to
                legal agents.
              </p>
            </div>
          </div>

          {showCreatePlanForm && (
            <form
              className="ux-legal-form"
              onSubmit={handleCreateWorkPlan}
              data-testid="create-work-plan-form"
            >
              <h4 className="ux-legal-form-title">Create coordinated work plan</h4>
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
                  <span>Currency (ISO-4217)</span>
                  <input
                    type="text"
                    value={planCurrency}
                    maxLength={3}
                    onChange={(e) => setPlanCurrency(e.target.value.toUpperCase())}
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Quoted step count (optional integer)</span>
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
                <label className="ux-legal-field ux-legal-field--full">
                  <span>
                    <input
                      type="checkbox"
                      checked={planRequirePayment}
                      onChange={(e) => setPlanRequirePayment(e.target.checked)}
                    />{" "}
                    Require confirmed payment before starting steps
                  </span>
                </label>
              </div>

              <div className="ux-legal-orders-list">
                {planStepsDraft.map((row, idx) => (
                  <div key={idx} className="ux-legal-order-card">
                    <div className="ux-legal-order-head">
                      <strong>Step {idx + 1}</strong>
                      {planStepsDraft.length > 1 && (
                        <button
                          type="button"
                          className="secondary"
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
                        <span>Depends on earlier step orders (CSV)</span>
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
            <p className="ux-legal-empty">Loading coordinated work plans…</p>
          ) : workPlans.length === 0 ? (
            <p className="ux-legal-empty">
              No coordinated work plans yet. Create a work plan to organize multi-step legal work
              with firm-internal cost estimates.
            </p>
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
                      <div className="ux-legal-order-title-group">
                        <h4 className="ux-legal-order-title">{plan.title}</h4>
                        <span className={badgeClass(getPhaseStatusTone(plan.status))}>
                          {plan.status}
                        </span>
                        <span className={badgeClass("neutral")}>
                          {COST_LABEL_FIRM_INTERNAL}
                        </span>
                      </div>
                      <span className="ux-legal-mono muted">
                        Plan {plan.id} · rev {plan.revision}
                      </span>
                    </div>

                    <div className="ux-legal-order-stats">
                      <div className="ux-legal-stat">
                        <span className="ux-legal-stat-label">
                          Internal Estimate ({plan.cost_label})
                        </span>
                        <span className="ux-legal-stat-value">
                          {formatFirmInternalCost(
                            plan.estimated_cost_minor,
                            plan.currency,
                            plan.cost_label,
                          )}
                        </span>
                      </div>
                      <div className="ux-legal-stat">
                        <span className="ux-legal-stat-label">Estimated Duration</span>
                        <span className="ux-legal-stat-value">
                          {formatDurationSeconds(plan.estimated_duration_seconds)}
                        </span>
                      </div>
                      <div className="ux-legal-stat">
                        <span className="ux-legal-stat-label">Matter &amp; Party</span>
                        <span className="ux-legal-stat-value">
                          {plan.matter_id} · {plan.jurisdiction} · {plan.represented_party}
                        </span>
                      </div>
                      <div className="ux-legal-stat">
                        <span className="ux-legal-stat-label">Billing &amp; Scope Gate</span>
                        <span className="ux-legal-stat-value">
                          {plan.requires_payment_before_start
                            ? "Payment required before start"
                            : "No upfront payment hold"}
                          {plan.quoted_step_count
                            ? ` · Quoted steps: ${plan.quoted_step_count}`
                            : ""}
                        </span>
                      </div>
                    </div>

                    <ul className="ux-legal-meta-list" aria-label="Work plan safety invariants">
                      <li className="ux-legal-meta-chip">
                        <Lock size={11} aria-hidden="true" />
                        {plan.is_client_price ? "Client price" : "Not a client price"}
                      </li>
                      <li className="ux-legal-meta-chip">
                        {plan.grants_authority ? "Grants authority" : "Grants no authority"}
                      </li>
                      <li className="ux-legal-meta-chip">
                        {plan.readable_by_legal_agents
                          ? "Readable by legal agents"
                          : "Hidden from legal agents"}
                      </li>
                    </ul>

                    {estimate && (
                      <div
                        className="ux-legal-product-block"
                        data-testid={`work-plan-estimate-${plan.id}`}
                      >
                        <h4>
                          Internal Cost Breakdown ({estimate.cost_label} · Never a client price)
                        </h4>
                        <p className="ux-legal-agent-explanation">
                          Total:{" "}
                          <strong>
                            {formatFirmInternalCost(
                              estimate.estimated_cost_minor,
                              estimate.currency,
                              estimate.cost_label,
                            )}
                          </strong>{" "}
                          · Duration: {formatDurationSeconds(estimate.estimated_duration_seconds)} ·{" "}
                          {estimate.creates_or_sends_quote
                            ? "Creates quote"
                            : "Does not create or send a client quote"}
                        </p>
                        <ul className="ux-legal-list">
                          {estimate.step_estimates.map((se) => (
                            <li key={se.step_id}>
                              Step {se.step_order} ({getTaskTypeLabel(se.task_type)}):{" "}
                              {formatFirmInternalCost(
                                se.estimated_cost_minor,
                                estimate.currency,
                                se.cost_label,
                              )}{" "}
                              · {formatDurationSeconds(se.estimated_duration_seconds)}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    <div className="ux-legal-orders-list">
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
                            className="ux-legal-evidence-card"
                            data-testid={`work-plan-step-${step.id}`}
                          >
                            <div className="ux-legal-order-head">
                              <div className="ux-legal-order-title-group">
                                <strong>
                                  Step {step.step_order}: {getTaskTypeLabel(step.task_type)}
                                </strong>
                                <span className={badgeClass(getPhaseStatusTone(step.status))}>
                                  {step.status.replace(/_/g, " ")}
                                </span>
                                <span className={badgeClass("neutral")}>
                                  {formatFirmInternalCost(
                                    step.estimated_cost_minor,
                                    plan.currency,
                                    step.cost_label,
                                  )}
                                </span>
                              </div>
                              {stepStartable && (
                                <button
                                  type="button"
                                  className="secondary"
                                  onClick={() => void handleStartStep(plan.id, step.id)}
                                  disabled={busyStepId === step.id}
                                >
                                  <Play size={13} aria-hidden="true" />
                                  {busyStepId === step.id ? "Starting…" : "Start step"}
                                </button>
                              )}
                            </div>
                            <span>{step.instruction}</span>
                            <span className="muted small">
                              Output: {step.desired_output} · Scope: {step.source_scope} · Est.{" "}
                              {formatDurationSeconds(step.estimated_duration_seconds)}
                              {step.depends_on_step_ids.length > 0
                                ? ` · Depends on ${step.depends_on_step_ids.length} earlier step(s)`
                                : ""}
                              {step.work_order_id ? ` · Work order: ${step.work_order_id}` : ""}
                              {step.blocked_reason
                                ? ` · Blocked: ${step.blocked_reason.replace(/_/g, " ")}`
                                : ""}
                            </span>
                          </div>
                        );
                      })}
                    </div>

                    <div className="ux-legal-order-actions">
                      <button
                        type="button"
                        className="secondary"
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
                            className="secondary"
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
                            className="secondary danger"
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
          className="ux-legal-section"
          aria-labelledby="phases-bulk-review-heading"
          data-testid="phases-section-bulk-review"
        >
          <div className="ux-legal-section-head">
            <div>
              <h3 id="phases-bulk-review-heading">M9 Bulk Review — Versioned Sets &amp; Coverage Ledger</h3>
              <p className="ux-legal-section-desc">
                Multi-document review sets track per-document coverage (read, partial, failed,
                unread) and block set-level conclusions until 100% of documents are read.
              </p>
            </div>
            <button
              type="button"
              className="primary"
              onClick={() => setShowCreateBulkForm((open) => !open)}
              aria-expanded={showCreateBulkForm}
            >
              <Plus size={14} aria-hidden="true" />
              {showCreateBulkForm ? "Close bulk review form" : "New bulk review set"}
            </button>
          </div>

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
              <h4 className="ux-legal-form-title">Create versioned bulk review set</h4>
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
                  <span>Total stages (integer &ge; 1)</span>
                  <input
                    type="number"
                    min="1"
                    step="1"
                    value={bulkTotalStages}
                    onChange={(e) => setBulkTotalStages(e.target.value)}
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Stage budget in minor units (integer &ge; 0)</span>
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
                <label className="ux-legal-field ux-legal-field--full">
                  <span>
                    <input
                      type="checkbox"
                      checked={bulkIsSampled}
                      onChange={(e) => setBulkIsSampled(e.target.checked)}
                    />{" "}
                    Sampled review set (set-level conclusion will remain permanently blocked)
                  </span>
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
            <p className="ux-legal-empty">
              Load an existing bulk review set by ID or create a new versioned set to track
              per-document coverage and staged budget approvals.
            </p>
          ) : (
            <div className="ux-legal-product-body" data-testid="bulk-review-detail">
              <div className="ux-legal-order-head">
                <div className="ux-legal-order-title-group">
                  <h4 className="ux-legal-order-title">{bulkSet.title}</h4>
                  <span className={badgeClass(getPhaseStatusTone(bulkSet.status))}>
                    {bulkSet.status.replace(/_/g, " ")}
                  </span>
                  <span className={badgeClass("info")}>v{bulkSet.set_version}</span>
                  {bulkSet.is_sampled && (
                    <span className={badgeClass("danger")}>
                      Sampled{bulkSet.sampling_label ? `: ${bulkSet.sampling_label}` : ""}
                    </span>
                  )}
                </div>
                <span className="ux-legal-mono muted">
                  Set {bulkSet.id} · hash {shortHash(bulkSet.set_hash)}
                </span>
              </div>

              <div className="ux-legal-order-stats">
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Internal Cost ({bulkSet.cost_label})</span>
                  <span className="ux-legal-stat-value">
                    {formatFirmInternalCost(bulkSet.estimated_cost_minor, "USD", bulkSet.cost_label)}
                  </span>
                </div>
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Staged Budget Approval</span>
                  <span className="ux-legal-stat-value">
                    Approved {bulkSet.approved_stages} / {bulkSet.total_stages} stages · Budget{" "}
                    {formatMinorAmount(bulkSet.stage_budget_minor, "USD")}
                  </span>
                </div>
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Screening &amp; Consent</span>
                  <span className="ux-legal-stat-value ux-legal-mono">
                    {bulkSet.screening_id} · {bulkSet.substantive_consent_id}
                  </span>
                </div>
              </div>

              {bulkConclusionGate && (
                <>
                  <div
                    className="ux-legal-order-stats"
                    data-testid="bulk-coverage-counts"
                    aria-label="Per-document coverage counts"
                  >
                    <div className="ux-legal-stat">
                      <span className="ux-legal-stat-label">Read</span>
                      <span className="ux-legal-stat-value">{bulkConclusionGate.counts.read}</span>
                    </div>
                    <div className="ux-legal-stat">
                      <span className="ux-legal-stat-label">Partial</span>
                      <span className="ux-legal-stat-value">{bulkConclusionGate.counts.partial}</span>
                    </div>
                    <div className="ux-legal-stat">
                      <span className="ux-legal-stat-label">Failed</span>
                      <span className="ux-legal-stat-value">{bulkConclusionGate.counts.failed}</span>
                    </div>
                    <div className="ux-legal-stat">
                      <span className="ux-legal-stat-label">Unread</span>
                      <span className="ux-legal-stat-value">{bulkConclusionGate.counts.unread}</span>
                    </div>
                  </div>

                  <div
                    className={
                      bulkConclusionGate.allowed
                        ? "ux-legal-banner ux-legal-banner--success"
                        : "ux-legal-banner ux-legal-banner--private"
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
                        className="secondary"
                        onClick={() => void handleApproveNextBulkStage()}
                        disabled={busyBulk}
                      >
                        Approve next stage ({bulkSet.approved_stages + 1}/{bulkSet.total_stages})
                      </button>
                    )}
                  </div>
                </>
              )}

              <div className="ux-legal-product-block">
                <h4>Per-Document Coverage Ledger ({(bulkSet.documents ?? []).length})</h4>
                {(bulkSet.documents ?? []).length === 0 ? (
                  <p className="muted small">No document coverage rows returned.</p>
                ) : (
                  <div className="ux-legal-orders-list">
                    {(bulkSet.documents ?? []).map((doc) => {
                      const draft = docCoverageDrafts[doc.document_id] ?? {
                        status: doc.coverage_status,
                        failureReason: doc.failure_reason ?? "",
                      };
                      return (
                        <div
                          key={doc.id}
                          className="ux-legal-evidence-card"
                          data-testid={`bulk-doc-row-${doc.document_id}`}
                        >
                          <div className="ux-legal-order-head">
                            <div className="ux-legal-order-title-group">
                              <strong className="ux-legal-mono">{doc.document_id}</strong>
                              <span className={badgeClass(getPhaseStatusTone(doc.coverage_status))}>
                                {doc.coverage_status}
                              </span>
                              <span className={badgeClass("neutral")}>
                                Stage {doc.stage_number}
                              </span>
                            </div>
                            <span className="ux-legal-mono muted">
                              ver {doc.document_version_id} · sha {shortHash(doc.document_sha256)}
                            </span>
                          </div>
                          {doc.failure_reason && (
                            <span className="muted small">
                              Failure / gap note: {doc.failure_reason}
                            </span>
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
                                <option value="unread">unread</option>
                                <option value="read">read</option>
                                <option value="partial">partial</option>
                                <option value="failed">failed</option>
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
                <h4 className="ux-legal-form-title">Set-level conclusion</h4>
                {bulkSet.set_conclusion && (
                  <p className="plain-message">
                    <strong>Recorded conclusion:</strong> {bulkSet.set_conclusion}
                  </p>
                )}
                <label className="ux-legal-field">
                  <span>Conclusion (unlocked only at 100% read coverage on unsampled sets)</span>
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
                    Record set-level conclusion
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
          className="ux-legal-section"
          aria-labelledby="phases-web-research-heading"
          data-testid="phases-section-web-research"
        >
          <div className="ux-legal-section-head">
            <div>
              <h3 id="phases-web-research-heading">M9 Governed Open-Web Research</h3>
              <p className="ux-legal-section-desc">
                Query-minimized open-web lookups with private-term redaction and mandatory
                professional verification before reliance.
              </p>
            </div>
            <button
              type="button"
              className="secondary"
              onClick={() => void loadFindings(findingsWorkOrderFilter)}
              disabled={loadingFindings}
            >
              <RefreshCw size={14} aria-hidden="true" />
              {loadingFindings ? "Refreshing…" : "Refresh findings"}
            </button>
          </div>

          <div
            className="ux-legal-banner ux-legal-banner--private"
            role="note"
            data-testid="web-research-untrusted-banner"
          >
            <div>
              <span className="ux-legal-banner-title">
                <Globe size={15} aria-hidden="true" />
                {UNTRUSTED_WEB_FINDING_WARNING}
              </span>
              <p className="ux-legal-banner-detail">
                Every open-web result is stored with provenance{" "}
                <strong>untrusted_web_finding</strong>, never carries an official corpus
                identifier, and always requires exact human review.
              </p>
            </div>
          </div>

          <form
            className="ux-legal-form"
            onSubmit={handleRunWebResearch}
            data-testid="execute-web-research-form"
          >
            <h4 className="ux-legal-form-title">Execute governed open-web research</h4>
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
                <span>Research query (client identifiers will be minimized/redacted)</span>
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
                <span>Firm-supplied URL (optional, firm_member only)</span>
                <input
                  type="url"
                  value={webSuppliedUrl}
                  onChange={(e) => setWebSuppliedUrl(e.target.value)}
                  placeholder="https://www.legislation.gov.uk/..."
                />
              </label>
              <label className="ux-legal-field">
                <span>Result limit (integer 1–20)</span>
                <input
                  type="number"
                  min="1"
                  max="20"
                  step="1"
                  value={webLimit}
                  onChange={(e) => setWebLimit(e.target.value)}
                />
              </label>
              <label className="ux-legal-field ux-legal-field--full">
                <span>
                  <input
                    type="checkbox"
                    checked={webIncludeGrounding}
                    onChange={(e) => setWebIncludeGrounding(e.target.checked)}
                  />{" "}
                  Include web search grounding adapter (still stored as untrusted_web_finding)
                </span>
              </label>
            </div>
            <div className="ux-legal-form-actions">
              <button type="submit" className="primary" disabled={runningWebResearch}>
                {runningWebResearch ? "Searching…" : "Run governed web research"}
              </button>
            </div>
          </form>

          {lastWebRun && (
            <div className="ux-legal-banner ux-legal-banner--info" role="status">
              <div>
                <span className="ux-legal-banner-title">Last minimized query</span>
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
            <p className="ux-legal-empty">Loading web research findings…</p>
          ) : findings.length === 0 ? (
            <p className="ux-legal-empty">
              No web research findings recorded yet. Run a governed query above to inspect results.
            </p>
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
                    <div
                      className="ux-legal-banner ux-legal-banner--private"
                      role="note"
                      data-testid="web-finding-untrusted-warning"
                    >
                      <div>
                        <span className="ux-legal-banner-title">
                          <AlertTriangle size={14} aria-hidden="true" />
                          {safety.warning}
                        </span>
                        <p className="ux-legal-banner-detail">{safety.detail}</p>
                      </div>
                      <span className={badgeClass(safety.tone)}>{safety.badgeLabel}</span>
                    </div>

                    <div className="ux-legal-order-head">
                      <h4 className="ux-legal-order-title">{finding.title}</h4>
                      <span className="ux-legal-mono muted">{finding.id}</span>
                    </div>

                    <p className="ux-legal-order-instruction">{finding.snippet}</p>

                    <ul className="ux-legal-meta-list" aria-label="Web finding provenance">
                      <li className="ux-legal-meta-chip">
                        Provenance: {finding.provenance_class}
                      </li>
                      <li className="ux-legal-meta-chip">
                        Official authority: {finding.is_official_authority ? "Yes" : "No"}
                      </li>
                      <li className="ux-legal-meta-chip">
                        Exact human review:{" "}
                        {finding.requires_exact_human_review ? "Required" : "Optional"}
                      </li>
                      <li className="ux-legal-meta-chip">
                        Source: {finding.url_source} ({finding.source_api})
                      </li>
                      <li className="ux-legal-meta-chip">
                        Jurisdiction: {finding.jurisdiction}
                      </li>
                      <li className="ux-legal-meta-chip">Rights: {finding.rights_note}</li>
                      <li className="ux-legal-meta-chip ux-legal-mono">
                        SHA-256: {shortHash(finding.content_sha256)}
                      </li>
                    </ul>

                    <div className="ux-legal-order-stats">
                      <div className="ux-legal-stat">
                        <span className="ux-legal-stat-label">Minimized Query</span>
                        <span className="ux-legal-stat-value ux-legal-mono">
                          {finding.minimized_query}
                        </span>
                      </div>
                      <div className="ux-legal-stat">
                        <span className="ux-legal-stat-label">Source URL</span>
                        <span className="ux-legal-stat-value">
                          {safeLink ? (
                            <a
                              href={finding.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="ux-legal-mono"
                            >
                              {finding.url}
                            </a>
                          ) : (
                            <span className="ux-legal-mono">{finding.url}</span>
                          )}
                        </span>
                      </div>
                      <div className="ux-legal-stat">
                        <span className="ux-legal-stat-label">Retrieved</span>
                        <span className="ux-legal-stat-value">
                          {formatDateTime(finding.retrieved_at)}
                        </span>
                      </div>
                    </div>

                    {finding.verified_at && (
                      <div className="ux-legal-banner ux-legal-banner--info" role="status">
                        <div>
                          <span className="ux-legal-banner-title">
                            <CheckCircle2 size={14} aria-hidden="true" />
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
          className="ux-legal-section"
          aria-labelledby="phases-negotiation-heading"
          data-testid="phases-section-negotiation"
        >
          <div className="ux-legal-section-head">
            <div>
              <h3 id="phases-negotiation-heading">M10 Negotiation Support &amp; Dual Approvals</h3>
              <p className="ux-legal-section-desc">
                Matter-bound client negotiation authorities, drafted positions, exact-terms dual
                approvals, and approved-channel professional dispatch.
              </p>
            </div>
            <button
              type="button"
              className="primary"
              onClick={() => setShowCreateAuthorityForm((open) => !open)}
              aria-expanded={showCreateAuthorityForm}
            >
              <Plus size={14} aria-hidden="true" />
              {showCreateAuthorityForm ? "Close authority form" : "New negotiation authority"}
            </button>
          </div>

          <div
            className="ux-legal-banner ux-legal-banner--danger"
            role="note"
            data-testid="negotiation-no-direct-contact-banner"
          >
            <div>
              <span className="ux-legal-banner-title">
                <ShieldAlert size={15} aria-hidden="true" />
                {NEGOTIATION_NO_DIRECT_CONTACT_NOTICE}
              </span>
              <p className="ux-legal-banner-detail">
                Legal agents may draft internal negotiation positions only
                (external_contact_blocked = true). Outbound dispatch requires an approved channel
                through a professional human or professional agent, and binding/settlement
                positions require both client and professional exact-terms approval.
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
              <h4 className="ux-legal-form-title">Create matter-bound negotiation authority</h4>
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
                <div className="ux-legal-order-title-group">
                  <Handshake size={16} aria-hidden="true" />
                  <h4 className="ux-legal-order-title">
                    Authority: {authority.counterparty_name}
                  </h4>
                  <span className={badgeClass(getPhaseStatusTone(authority.status))}>
                    {authority.status}
                  </span>
                </div>
                <span className="ux-legal-mono muted">
                  {authority.id} · hash {shortHash(authority.authority_hash)}
                </span>
              </div>

              <div className="ux-legal-order-stats">
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Engagement &amp; Matter</span>
                  <span className="ux-legal-stat-value">
                    {authority.engagement_reference} · {authority.matter_id}
                  </span>
                </div>
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Approved Channel</span>
                  <span className="ux-legal-stat-value">
                    {authority.approved_channel ?? "Not yet set"}
                  </span>
                </div>
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Expires</span>
                  <span className="ux-legal-stat-value">
                    {formatDateTime(authority.expires_at)}
                  </span>
                </div>
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Client Approval</span>
                  <span className="ux-legal-stat-value">
                    {authority.client_approved_at
                      ? `Approved (${formatDateTime(authority.client_approved_at)})`
                      : "Pending client exact-hash approval"}
                  </span>
                </div>
              </div>

              <div className="ux-legal-product-block">
                <h4>Scope &amp; Boundaries</h4>
                <p className="muted small">
                  <strong>Objectives:</strong> {authority.objectives.join("; ") || "—"}
                </p>
                {authority.allowed_concessions.length > 0 && (
                  <p className="muted small">
                    <strong>Allowed concessions:</strong> {authority.allowed_concessions.join("; ")}
                  </p>
                )}
                {authority.excluded_terms.length > 0 && (
                  <p className="muted small">
                    <strong>Excluded terms:</strong> {authority.excluded_terms.join("; ")}
                  </p>
                )}
              </div>

              <div className="ux-legal-order-actions">
                <div className="ux-legal-product-actions">
                  {authority.status === "draft" && (
                    <button
                      type="button"
                      className="primary"
                      onClick={() => void handleClientApproveAuthority()}
                      disabled={busyNeg}
                    >
                      Client approve exact authority
                    </button>
                  )}
                  {authority.status === "active" && (
                    <button
                      type="button"
                      className="primary"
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
                    className="secondary danger"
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
              <h4 className="ux-legal-form-title">
                Draft negotiation position under {authority.id}
              </h4>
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
                    <option value="human_required">human_required</option>
                    <option value="automatic">automatic (non-binding only)</option>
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
                    placeholder="Full terms bound by cryptographic terms_hash…"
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
                <label className="ux-legal-field ux-legal-field--full">
                  <span>
                    <input
                      type="checkbox"
                      checked={posBinding}
                      onChange={(e) => {
                        setPosBinding(e.target.checked);
                        if (e.target.checked) setPosActionMode("human_required");
                      }}
                    />{" "}
                    Binding or settlement position (requires BOTH client &amp; professional exact
                    terms approval)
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
                <div className="ux-legal-order-title-group">
                  <h4 className="ux-legal-order-title">{position.summary}</h4>
                  <span className={badgeClass(getPhaseStatusTone(position.status))}>
                    {position.status.replace(/_/g, " ")}
                  </span>
                  {position.is_binding_or_settlement && (
                    <span className={badgeClass("warning")}>Binding / Settlement</span>
                  )}
                  <span className={badgeClass(negotiationApproval.tone)}>
                    {negotiationApproval.badgeLabel}
                  </span>
                </div>
                <span className="ux-legal-mono muted">
                  {position.id} · terms {shortHash(position.terms_hash)}
                </span>
              </div>

              <div
                className={
                  negotiationApproval.canDispatch || position.status === "dispatched"
                    ? "ux-legal-banner ux-legal-banner--success"
                    : "ux-legal-banner ux-legal-banner--private"
                }
                role="status"
                data-testid="negotiation-dual-approval-status"
              >
                <div>
                  <span className="ux-legal-banner-title">
                    {negotiationApproval.requiresDualApproval
                      ? "Dual Client + Professional Exact-Terms Approval"
                      : "Professional Exact-Terms Approval"}
                  </span>
                  <p className="ux-legal-banner-detail">{negotiationApproval.summary}</p>
                </div>
              </div>

              <div className="ux-legal-order-stats">
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Client Exact-Terms Approval</span>
                  <span className="ux-legal-stat-value">
                    {negotiationApproval.clientApprovedExact
                      ? `Approved (${formatDateTime(position.client_approved_at)})`
                      : "Pending client exact approval"}
                  </span>
                </div>
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Professional Exact-Terms Approval</span>
                  <span className="ux-legal-stat-value">
                    {negotiationApproval.professionalApprovedExact
                      ? `Approved (${formatDateTime(position.professional_approved_at)})`
                      : "Pending professional exact approval"}
                  </span>
                </div>
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Outbound Channel</span>
                  <span className="ux-legal-stat-value">
                    {position.channel ?? "Unset"} (
                    {position.channel_approved ? "Approved" : "Not approved"})
                  </span>
                </div>
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Legal Agent Contact</span>
                  <span className="ux-legal-stat-value">
                    {negotiationApproval.legalAgentContactBlocked
                      ? "Blocked — draft only"
                      : "Restricted"}
                  </span>
                </div>
              </div>

              {position.status !== "dispatched" && (
                <>
                  <div className="ux-legal-product-lookup">
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => void handleClientApprovePosition()}
                      disabled={busyNeg || negotiationApproval.clientApprovedExact}
                    >
                      {negotiationApproval.clientApprovedExact
                        ? "Client exact terms approved"
                        : "Client approve exact terms"}
                    </button>
                    <label className="ux-legal-field">
                      <span>Approved channel (optional)</span>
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

                  <form
                    className="ux-legal-form"
                    onSubmit={handleDispatchPosition}
                    data-testid="dispatch-negotiation-form"
                  >
                    <h4 className="ux-legal-form-title">
                      Dispatch via approved professional channel
                    </h4>
                    <p className="ux-legal-agent-explanation">
                      {NEGOTIATION_NO_DIRECT_CONTACT_NOTICE}. Dispatch actor must be a professional
                      human or firm professional agent.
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
                      <CheckCircle2 size={14} aria-hidden="true" />
                      Dispatched by {position.dispatched_by_actor_type} on{" "}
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
          className="ux-legal-section"
          aria-labelledby="phases-filing-heading"
          data-testid="phases-section-filing"
        >
          <div className="ux-legal-section-head">
            <div>
              <h3 id="phases-filing-heading">M10 Filing Preparation, Confirmation &amp; Submission</h3>
              <p className="ux-legal-section-desc">
                Matter-bound filing packages with exact client authorization, professional
                forum/deadline/fee confirmation, idempotent human submission, and reconciliation.
              </p>
            </div>
            <button
              type="button"
              className="primary"
              onClick={() => setShowCreateFilingForm((open) => !open)}
              aria-expanded={showCreateFilingForm}
            >
              <Plus size={14} aria-hidden="true" />
              {showCreateFilingForm ? "Close filing form" : "New filing package"}
            </button>
          </div>

          <div
            className="ux-legal-banner ux-legal-banner--danger"
            role="note"
            data-testid="filing-human-required-banner"
          >
            <div>
              <span className="ux-legal-banner-title">
                <Scale size={15} aria-hidden="true" />
                {FILING_HUMAN_REQUIRED_NOTICE}
              </span>
              <p className="ux-legal-banner-detail">
                Filing submissions always enforce <strong>action_mode = human_required</strong>{" "}
                under an idempotent <strong>action_identity</strong>. Agent-computed deadlines
                always remain unconfirmed candidates until explicitly confirmed by a professional.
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
              <h4 className="ux-legal-form-title">Create filing package</h4>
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
                  <span>Agent-computed candidate deadline (optional)</span>
                  <input
                    type="datetime-local"
                    value={filingDeadlineInput}
                    onChange={(e) => setFilingDeadlineInput(e.target.value)}
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Filing fee in minor units (integer &ge; 0)</span>
                  <input
                    type="number"
                    min="0"
                    step="1"
                    value={filingFeeMinor}
                    onChange={(e) => setFilingFeeMinor(e.target.value)}
                  />
                </label>
                <label className="ux-legal-field">
                  <span>Filing fee currency (ISO-4217)</span>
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
            <p className="ux-legal-empty">
              Load an existing filing package by ID or create a new package to manage exact
              approvals, deadline confirmation, and human-required submissions.
            </p>
          ) : (
            <div className="ux-legal-product-body" data-testid="filing-package-card">
              <div className="ux-legal-order-head">
                <div className="ux-legal-order-title-group">
                  <h4 className="ux-legal-order-title">{filingPkg.title}</h4>
                  <span className={badgeClass(getPhaseStatusTone(filingPkg.status))}>
                    {filingPkg.status.replace(/_/g, " ")}
                  </span>
                  <span
                    className={badgeClass(filingDeadlineInfo.tone)}
                    data-testid="filing-deadline-badge"
                  >
                    <Clock size={11} aria-hidden="true" />
                    {filingDeadlineInfo.badgeLabel}
                  </span>
                </div>
                <span className="ux-legal-mono muted">
                  {filingPkg.id} · hash {shortHash(filingPkg.package_hash)}
                </span>
              </div>

              <div
                className={
                  filingDeadlineInfo.isConfirmed
                    ? "ux-legal-banner ux-legal-banner--success"
                    : "ux-legal-banner ux-legal-banner--private"
                }
                role="note"
              >
                <div>
                  <span className="ux-legal-banner-title">
                    {filingDeadlineInfo.badgeLabel}: {formatDateTime(filingPkg.computed_deadline_at)}
                  </span>
                  <p className="ux-legal-banner-detail">{filingDeadlineInfo.explanation}</p>
                </div>
              </div>

              <div className="ux-legal-order-stats">
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Forum &amp; Jurisdiction</span>
                  <span className="ux-legal-stat-value">
                    {filingPkg.forum} ({filingPkg.jurisdiction})
                  </span>
                </div>
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Filing Fee</span>
                  <span className="ux-legal-stat-value">
                    {formatMinorAmount(filingPkg.filing_fee_minor, filingPkg.filing_fee_currency)}{" "}
                    {filingPkg.filing_fee_currency}
                    {filingPkg.fee_authority_reference
                      ? ` · Ref: ${filingPkg.fee_authority_reference}`
                      : ""}
                  </span>
                </div>
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Client Authorization</span>
                  <span className="ux-legal-stat-value">
                    {filingSubmissionGate.clientAuthorizedExact
                      ? `Authorized (${formatDateTime(filingPkg.client_authorized_at)})`
                      : "Pending exact client authorization"}
                  </span>
                </div>
                <div className="ux-legal-stat">
                  <span className="ux-legal-stat-label">Professional Approval &amp; Confirmation</span>
                  <span className="ux-legal-stat-value">
                    {filingSubmissionGate.professionalApprovedExact &&
                    filingSubmissionGate.forumDeadlineFeesConfirmed
                      ? `Approved & confirmed (${formatDateTime(filingPkg.professional_approved_at)})`
                      : "Pending approval + forum/deadline/fee confirmation"}
                  </span>
                </div>
              </div>

              <div className="ux-legal-form-grid">
                <div className="ux-legal-form">
                  <h4 className="ux-legal-form-title">1. Client exact package authorization</h4>
                  <p className="ux-legal-agent-explanation">
                    Binds client authorization to exact package hash{" "}
                    <span className="ux-legal-mono">{shortHash(filingPkg.package_hash)}</span>.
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
                    2. Professional approval &amp; deadline confirmation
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
                  <label className="ux-legal-field">
                    <span>
                      <input
                        type="checkbox"
                        checked={profConfirmForumDeadlineFees}
                        onChange={(e) => setProfConfirmForumDeadlineFees(e.target.checked)}
                      />{" "}
                      Explicitly confirm forum, candidate deadline, and filing fees
                    </span>
                  </label>
                  <div className="ux-legal-form-actions">
                    <button
                      type="submit"
                      className="secondary"
                      disabled={busyFiling}
                    >
                      Approve &amp; save confirmation
                    </button>
                  </div>
                </form>
              </div>

              <form
                className="ux-legal-form"
                onSubmit={handleSubmitFiling}
                data-testid="filing-submit-form"
              >
                <div className="ux-legal-order-head">
                  <h4 className="ux-legal-form-title">
                    3. Submit filing / record manual receipt (idempotent)
                  </h4>
                  <span className={badgeClass("danger")}>action_mode: human_required</span>
                </div>
                <p className="ux-legal-agent-explanation">
                  {FILING_HUMAN_REQUIRED_NOTICE}.{" "}
                  {filingSubmissionGate.readyToSubmit
                    ? "All client and professional gates are satisfied."
                    : `Blocked — missing: ${filingSubmissionGate.missingReasons.join(", ")}.`}
                </p>
                <div className="ux-legal-form-grid">
                  <label className="ux-legal-field">
                    <span>Idempotent action_identity</span>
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
                      <option value="submitted">submitted</option>
                      <option value="confirmed">confirmed (receipt verified)</option>
                      <option value="uncertain">uncertain (requires reconciliation)</option>
                    </select>
                  </label>
                </div>
                <div className="ux-legal-form-actions">
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setSubmitActionIdentity(makeClientKey("filing-sub"))}
                  >
                    New action_identity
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
                <h4>Filing Submissions ({(filingPkg.submissions ?? []).length})</h4>
                {(filingPkg.submissions ?? []).length === 0 ? (
                  <p className="muted small">No submissions recorded for this package yet.</p>
                ) : (
                  <div className="ux-legal-orders-list">
                    {(filingPkg.submissions ?? []).map((sub) => {
                      const recDraft = reconcileDrafts[sub.id] ?? {
                        status: "confirmed" as const,
                        receipt: sub.receipt_reference ?? "",
                        notes: "",
                      };
                      return (
                        <div
                          key={sub.id}
                          className="ux-legal-evidence-card"
                          data-testid={`filing-submission-row-${sub.id}`}
                        >
                          <div className="ux-legal-order-head">
                            <div className="ux-legal-order-title-group">
                              <strong className="ux-legal-mono">{sub.id}</strong>
                              <span className={badgeClass(getPhaseStatusTone(sub.status))}>
                                {sub.status}
                              </span>
                              <span className={badgeClass("neutral")}>{sub.action_mode}</span>
                              {sub.replayed && (
                                <span className={badgeClass("info")}>Idempotent replay</span>
                              )}
                            </div>
                            <span className="ux-legal-mono muted">
                              action_identity: {sub.action_identity}
                            </span>
                          </div>
                          <span className="muted small">
                            Channel: {sub.submission_channel} · Receipt:{" "}
                            {sub.receipt_reference ?? "None yet"} · Submitted:{" "}
                            {formatDateTime(sub.submitted_at)}
                            {sub.reconciled_at
                              ? ` · Reconciled: ${formatDateTime(sub.reconciled_at)}`
                              : ""}
                          </span>
                          {sub.reconciliation_notes && (
                            <span className="muted small">
                              Reconciliation notes: {sub.reconciliation_notes}
                            </span>
                          )}
                          {sub.status === "uncertain" && (
                            <form
                              className="ux-legal-form"
                              onSubmit={(e) => void handleReconcileSubmission(sub.id, e)}
                              data-testid={`reconcile-form-${sub.id}`}
                            >
                              <h4 className="ux-legal-form-title">
                                Reconcile uncertain filing submission
                              </h4>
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
                                    <option value="confirmed">confirmed</option>
                                    <option value="failed">failed</option>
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
