import { ApiError, req } from "./api";

export { ApiError };

/* ============================================================================
   Provenance & Outcome Classification Helpers
   ============================================================================ */

export const OFFICIAL_CORPUS_PROVENANCE = "open_alvary_official" as const;
export const OFFICIAL_CORPUS_LABEL = "Official law";

export type SourcedOutcomeTone = "ok" | "warn" | "error" | "info" | "neutral";

export interface OutcomeDisplayInfo {
  code: string;
  label: string;
  tone: SourcedOutcomeTone;
  released: boolean;
  description: string;
}

/**
 * Classifies every LegalAssessmentRevision / ResearchPlan outcome honestly.
 * Never promotes held, gap, waiting, or blocked outcomes as verified answers.
 */
export function classifyAssessmentOutcome(
  outcome: string | null | undefined,
): OutcomeDisplayInfo {
  const norm = (outcome ?? "").trim().toLowerCase();
  switch (norm) {
    case "answer":
    case "ready":
      return {
        code: norm,
        label: norm === "ready" ? "Ready — from official law" : "Answered from official law",
        tone: "ok",
        released: true,
        description:
          "Each point quotes official law, as it stood on the date shown.",
      };
    case "answer_partial":
      return {
        code: norm,
        label: "Partially supported",
        tone: "warn",
        released: true,
        description:
          "Part of the question is answered from official law; the rest is still open.",
      };
    case "lawyer_review":
      return {
        code: norm,
        label: "Held for lawyer review",
        tone: "warn",
        released: false,
        description:
          "Supported sources were found, but fact-specific advice or recommendations are held for lawyer review.",
      };
    case "evidence_gap":
    case "coverage_gap":
      return {
        code: norm,
        label: norm === "coverage_gap" ? "Not covered yet" : "Not enough law found",
        tone: "warn",
        released: false,
        description:
          "Not enough official law was found to answer. That doesn't mean no law applies.",
      };
    case "ask_user":
      return {
        code: norm,
        label: "Needs input before search",
        tone: "info",
        released: false,
        description:
          "The place, the date or which documents to use still needs confirming, so nothing was checked yet.",
      };
    case "wait_dependency":
      return {
        code: norm,
        label: "Waiting for the law service",
        tone: "info",
        released: false,
        description:
          "Progress is saved while the official law service can't be reached.",
      };
    case "blocked":
      return {
        code: norm,
        label: "Not available right now",
        tone: "error",
        released: false,
        description:
          "Checking official law isn't available for this account right now.",
      };
    default:
      return {
        code: norm || "unknown",
        label: outcome ? outcome.replace(/_/g, " ") : "Pending",
        tone: "neutral",
        released: false,
        description: "Research status is pending server-side validation.",
      };
  }
}

export function isPlanActive(plan: ResearchPlanView | null | undefined): boolean {
  if (!plan) return false;
  if (plan.state === "queued" || plan.state === "running" || plan.state === "waiting") {
    return true;
  }
  const jobState = plan.run?.job_state;
  return jobState === "queued" || jobState === "running";
}

export function canRecheckPlan(plan: ResearchPlanView | null | undefined): boolean {
  if (!plan || isPlanActive(plan)) return false;
  if (plan.state === "ask_user" || plan.state === "stale" || plan.state === "blocked") {
    return true;
  }
  return (
    plan.state === "completed" &&
    Boolean(plan.gap_recheck) &&
    (plan.outcome === "evidence_gap" || plan.outcome === "coverage_gap")
  );
}

export function isValidIsoDateInput(value: string): boolean {
  const trimmed = value.trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return false;
  const [y, m, d] = trimmed.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return (
    dt.getUTCFullYear() === y &&
    dt.getUTCMonth() === m - 1 &&
    dt.getUTCDate() === d
  );
}

/* ============================================================================
   Backend Contract Types (backend/app/api/research.py + research/service.py)
   ============================================================================ */

export interface StartSourcedResearchRequest {
  client_request_id: string;
  question: string;
  as_of?: string | null;
  as_of_omitted?: boolean;
  current_law?: boolean;
  review_scope_id?: string | null;
  explanation_language?: string | null;
}

export interface ResearchPlanIssueView {
  id: string;
  state: string;
  completion_reason: string | null;
  queries_used: number;
  reformulations_used: number;
  rejected_phrasings: number;
}

export interface ResearchPlanRunView {
  request_id: string | null;
  task_id: string | null;
  job_id: string;
  job_state: string;
}

export interface SourcedLegalCitation {
  anchor_id: string;
  source_id: string;
  version_id: string;
  quote: string;
  byte_start: number;
  byte_end: number;
  currentness: string;
  binds: string;
  checked_at: string | null;
}

export interface SourcedDocumentCitation {
  anchor_id: string;
  locator: string;
  quote: string;
}

export interface SourcedFindingView {
  id: string;
  issue_id: string;
  claim_kind: string;
  statement: string;
  conditions: string[];
  assumptions: string[];
  legal_citations: SourcedLegalCitation[];
  document_citations: SourcedDocumentCitation[];
}

export interface SourcedUnansweredIssue {
  issue_id: string;
  outcome: string;
  reasons: string[];
}

export interface SourcedQuestionItem {
  id: string;
  text: string;
  why_it_matters: string;
  issue_ids: string[];
}

export interface ResearchReplyView {
  type: "legal_assessment_reply" | string;
  schema: string;
  outcome: string;
  plan_id: string;
  assessment_id: string | null;
  message: string;
  searched?: {
    jurisdiction: string | null;
    as_of: string | null;
    as_of_omitted: boolean;
    issues: number;
    queries: number;
    reformulations: number;
  };
  issues?: Array<{
    id: string;
    state: string;
    completion_reason: string | null;
    rejected_phrasings: number;
  }>;
  reasons?: string[];
  findings?: SourcedFindingView[];
  unanswered?: SourcedUnansweredIssue[];
  questions?: SourcedQuestionItem[];
  limits?: string[];
  is_legal_authority?: boolean;
  wait_until?: string | null;
  release_decision?: Record<string, unknown>;
  summary?: {
    text: string;
    finding_ids?: string[];
    status?: string;
  };
  attribution?: string;
  assessed_on?: string;
  evidence_checked_at?: string | null;
}

export interface ResearchPlanView {
  id: string;
  matter_id: string;
  state: string;
  stage: string | null;
  outcome: string | null;
  outcome_reason: string | null;
  pending_inputs: string[];
  jurisdiction: string | null;
  as_of: string | null;
  as_of_omitted: boolean;
  run_number: number;
  wait_until: string | null;
  wait_code: string | null;
  budget: Record<string, number> | null;
  usage: Record<string, number> | null;
  deadline_at: string | null;
  gap_recheck: boolean;
  issues: ResearchPlanIssueView[];
  run: ResearchPlanRunView | null;
  assessment_id: string | null;
  reply: ResearchReplyView | null;
  created?: boolean;
  dispatch_state?: string;
}

export interface LegalAssessmentSummary {
  id: string;
  plan_id: string;
  matter_id: string;
  assessment_id: string | null;
  revision: number;
  run_number: number;
  outcome: string;
  state: string;
  content_hash: string;
  released_at: string | null;
  last_checked_at: string | null;
  stale: Record<string, unknown> | null;
  reply: ResearchReplyView | null;
}

export interface LegalAssessmentDetail extends LegalAssessmentSummary {
  assessment: Record<string, unknown>;
  bindings: Record<string, unknown> | null;
  validation: {
    removed_finding_ids?: string[];
    release_decision?: Record<string, unknown>;
    violation_codes?: string[];
    [key: string]: unknown;
  };
}

export interface AssessmentRecheckResult {
  outcome: string;
  changed: boolean;
  wait_until?: string | null;
  wait_code?: string;
  blocked?: string;
  assessment: LegalAssessmentDetail;
}

/* ============================================================================
   Typed API Client
   ============================================================================ */

export function startSourcedResearch(
  matterId: string,
  body: StartSourcedResearchRequest,
): Promise<ResearchPlanView> {
  return req<ResearchPlanView>(
    "POST",
    `/v1/matters/${encodeURIComponent(matterId)}/research`,
    body,
  );
}

export function getResearchPlan(
  matterId: string,
  planId: string,
  signal?: AbortSignal,
): Promise<ResearchPlanView> {
  return req<ResearchPlanView>(
    "GET",
    `/v1/matters/${encodeURIComponent(matterId)}/research/${encodeURIComponent(planId)}`,
    undefined,
    undefined,
    signal,
  );
}

export function recheckResearchPlan(
  matterId: string,
  planId: string,
): Promise<ResearchPlanView> {
  return req<ResearchPlanView>(
    "POST",
    `/v1/matters/${encodeURIComponent(matterId)}/research/${encodeURIComponent(planId)}/recheck`,
  );
}

export function listMatterAssessments(
  matterId: string,
  signal?: AbortSignal,
): Promise<{ items: LegalAssessmentSummary[] }> {
  return req<{ items: LegalAssessmentSummary[] }>(
    "GET",
    `/v1/matters/${encodeURIComponent(matterId)}/assessments`,
    undefined,
    undefined,
    signal,
  );
}

export function getMatterAssessment(
  matterId: string,
  assessmentId: string,
  signal?: AbortSignal,
): Promise<LegalAssessmentDetail> {
  return req<LegalAssessmentDetail>(
    "GET",
    `/v1/matters/${encodeURIComponent(matterId)}/assessments/${encodeURIComponent(assessmentId)}`,
    undefined,
    undefined,
    signal,
  );
}

export function recheckMatterAssessment(
  matterId: string,
  assessmentId: string,
): Promise<AssessmentRecheckResult> {
  return req<AssessmentRecheckResult>(
    "POST",
    `/v1/matters/${encodeURIComponent(matterId)}/assessments/${encodeURIComponent(
      assessmentId,
    )}/recheck`,
  );
}

// The matter's latest research runs, newest first, whatever their outcome, so a
// blocked or stopped run stays visible with its reason after it ends.
export function listResearchPlans(
  matterId: string,
  signal?: AbortSignal,
): Promise<{ plans: ResearchPlanView[] }> {
  return req<{ plans: ResearchPlanView[] }>(
    "GET",
    `/v1/matters/${encodeURIComponent(matterId)}/research`,
    undefined,
    undefined,
    signal,
  );
}

export const sourcedResearchApi = {
  startSourcedResearch,
  getResearchPlan,
  listResearchPlans,
  recheckResearchPlan,
  listMatterAssessments,
  getMatterAssessment,
  recheckMatterAssessment,
};
