import { friendlyError } from "../lib/errors";
import {
  Fragment,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  AlertTriangle,
  BookOpenCheck,
  Clock,
  RefreshCw,
  Scale,
  ShieldCheck,
} from "lucide-react";
import "../styles/ux-research.css";
import { AnchorViewer } from "./AnchorViewer";
import { useOpenDocument } from "./DocumentPane";
import { TranslatablePassage } from "./TranslatablePassage";
import { api, type ReviewScope } from "../lib/api";
import {
  OFFICIAL_CORPUS_LABEL,
  canRecheckPlan,
  classifyAssessmentOutcome,
  getMatterAssessment,
  getResearchPlan,
  isPlanActive,
  isValidIsoDateInput,
  listMatterAssessments,
  listResearchPlans,
  recheckMatterAssessment,
  recheckResearchPlan,
  startSourcedResearch,
  type LegalAssessmentDetail,
  type LegalAssessmentSummary,
  type ResearchPlanView,
  type SourcedFindingView,
  type StartSourcedResearchRequest,
} from "../lib/sourcedResearchApi";

export interface SourcedResearchPanelProps {
  matterId: string;
  defaultJurisdiction?: string | null;
  defaultTopic?: string | null;
  pollIntervalMs?: number;
}

type TemporalMode = "current_law" | "as_of" | "as_of_omitted";

function makeClientRequestId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `sr-${crypto.randomUUID()}`;
  }
  return `sr-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

function shortHash(value: string | null | undefined): string {
  if (!value) return "—";
  return value.length > 14 ? `${value.slice(0, 14)}…` : value;
}

function formatIso(iso: string | null | undefined): string {
  if (!iso) return "—";
  return iso.replace("T", " ").replace("+00:00", " UTC").replace("Z", " UTC");
}

function pillToneClass(tone: "ok" | "warn" | "error" | "info" | "neutral"): string {
  if (tone === "ok") return "gr-pill-ok";
  if (tone === "warn") return "gr-pill-warn";
  if (tone === "error") return "gr-pill-error";
  if (tone === "info") return "gr-pill-available";
  return "gr-pill-neutral";
}

// "21 Nov 2026, 09:00 UTC"; falls back to the raw ISO form.
function formatReadable(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return formatIso(iso);
  try {
    return `${new Intl.DateTimeFormat("en-GB", {
      timeZone: "UTC",
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(date)} UTC`;
  } catch {
    return formatIso(iso);
  }
}

// "evidence_gap" -> "Evidence gap". The raw code stays in technical details.
function humanize(value: string | null | undefined): string {
  if (!value) return "—";
  const text = value.replace(/[_-]+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

// A saved review scope, named by what it covers: its objective when there is
// one, then how many documents and readings, then when it was made.
function reviewScopeLabel(scope: ReviewScope): string {
  const docs = scope.document_version_ids.length;
  const parts = [scope.objective?.trim() || "Documents you chose",
    `${docs} ${docs === 1 ? "document" : "documents"}`];
  if (scope.reading_version_ids.length > 0) {
    const n = scope.reading_version_ids.length;
    parts.push(`${n} ${n === 1 ? "reading" : "readings"}`);
  }
  if (scope.contract_set_version_id) parts.push("with a contract set");
  if (scope.created_at) {
    const d = new Date(scope.created_at);
    if (!Number.isNaN(d.getTime())) parts.push(d.toLocaleDateString(undefined, { day: "numeric", month: "short" }));
  }
  return parts.join(" · ");
}

function isCurrent(currentness: string): boolean {
  return currentness === "current" || currentness === "verified_current";
}

// A finding's citations are numbered in one sequence, law first and then the
// client's own documents, and the numbers follow the statement they support.
// A marker jumps to its citation; a document citation opens its quote.
function FindingCard({ finding, matterId }: { finding: SourcedFindingView; matterId: string }) {
  const baseId = useId();
  const [openAnchor, setOpenAnchor] = useState<string | null>(null);
  const openDocument = useOpenDocument();
  const legalCount = finding.legal_citations.length;
  const total = legalCount + finding.document_citations.length;
  const citeId = (n: number) => `${baseId}-cite-${n}`;
  const goTo = (n: number) => {
    const el = typeof document !== "undefined" ? document.getElementById(citeId(n)) : null;
    el?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
    el?.focus({ preventScroll: true });
    const doc = finding.document_citations[n - 1 - legalCount];
    if (doc) setOpenAnchor(doc.anchor_id);
  };
  return (
    <li className="gr-hit-card">
      <div className="gr-badge-row">
        <span className="gr-pill gr-pill-official">{OFFICIAL_CORPUS_LABEL}</span>
        <span className="gr-pill gr-pill-neutral">{humanize(finding.claim_kind)}</span>
      </div>

      <p className="gr-hit-title">
        {finding.statement}
        {Array.from({ length: total }, (_, i) => (
          <button key={i} type="button" className="cite-marker" aria-label={`Source ${i + 1}`}
            title={`Source ${i + 1}`} onClick={() => goTo(i + 1)}>{i + 1}</button>
        ))}
      </p>

      {finding.conditions.length > 0 && (
        <p className="gr-hit-snippet">
          <strong>Applies when:</strong> {finding.conditions.join("; ")}
        </p>
      )}
      {finding.assumptions.length > 0 && (
        <p className="gr-hit-snippet">
          <strong>Assumes:</strong> {finding.assumptions.join("; ")}
        </p>
      )}

      {finding.legal_citations.length > 0 && (
        <ul className="gr-cite-list" aria-label="Quoted law">
          {finding.legal_citations.map((cit, index) => (
            <li key={`${finding.id}-${cit.anchor_id}`} className="gr-cite" id={citeId(index + 1)} tabIndex={-1}>
              <TranslatablePassage text={cit.quote} kind="law" className="gr-quote" quoted />
              <div className="gr-cite-source">
                <span className="source-num" aria-label={`Source ${index + 1}:`}>{index + 1}</span>
                <span className="gr-cite-id"><bdi dir="ltr">{cit.source_id}</bdi></span>
                <span>Version <bdi dir="ltr">{cit.version_id}</bdi></span>
              </div>
              <div className="gr-badge-row">
                <span className="gr-pill gr-pill-official">Quoted from official law</span>
                <span className={`gr-pill ${isCurrent(cit.currentness) ? "gr-pill-ok" : "gr-pill-warn"}`}>
                  {isCurrent(cit.currentness) ? "Current law" : humanize(cit.currentness)}
                </span>
                <span className="gr-pill gr-pill-neutral">{humanize(cit.binds)}</span>
              </div>
              <details className="tech-details">
                <summary>Technical details</summary>
                <dl>
                  <dt>Issue</dt>
                  <dd>{finding.issue_id}</dd>
                  <dt>Anchor</dt>
                  <dd>{cit.anchor_id}</dd>
                  <dt>Bytes</dt>
                  <dd>
                    {cit.byte_start}–{cit.byte_end}
                  </dd>
                  <dt>Checked</dt>
                  <dd>{formatIso(cit.checked_at)}</dd>
                </dl>
              </details>
            </li>
          ))}
        </ul>
      )}

      {finding.document_citations.length > 0 && (
        <ul className="gr-cite-list" aria-label="Matter document citations">
          {finding.document_citations.map((doc, index) => {
            const n = legalCount + index + 1;
            const open = openAnchor === doc.anchor_id;
            return (
              <li key={`${finding.id}-${doc.anchor_id}`} className="gr-cite gr-cite--doc" id={citeId(n)} tabIndex={-1}>
                <TranslatablePassage text={doc.quote} kind="document" className="gr-quote" quoted />
                <div className="gr-cite-source">
                  <span className="source-num" aria-label={`Source ${n}:`}>{n}</span>
                  <span className="gr-cite-locator">Your document · {doc.locator}</span>
                  {openDocument ? (
                    <button type="button" className="link-btn" onClick={() => openDocument({ anchorId: doc.anchor_id })}>
                      View in Document
                    </button>
                  ) : (
                    <button type="button" className="link-btn" aria-expanded={open}
                      onClick={() => setOpenAnchor(open ? null : doc.anchor_id)}>
                      {open ? "Hide" : "View in Document"}
                    </button>
                  )}
                </div>
                {open && (
                  <AnchorViewer matterId={matterId} anchorId={doc.anchor_id} onClose={() => setOpenAnchor(null)} />
                )}
              </li>
            );
          })}
        </ul>
      )}
    </li>
  );
}

export function SourcedResearchPanel({
  matterId,
  defaultJurisdiction,
  defaultTopic,
  pollIntervalMs = 3000,
}: SourcedResearchPanelProps) {
  const questionInputId = useId();
  const modeSelectId = useId();
  const asOfInputId = useId();
  const langInputId = useId();
  const scopeInputId = useId();

  // Launch form state
  const [question, setQuestion] = useState("");
  const [temporalMode, setTemporalMode] = useState<TemporalMode>("current_law");
  const [asOfDate, setAsOfDate] = useState("");
  const [explanationLanguage, setExplanationLanguage] = useState("en");
  const [reviewScopeId, setReviewScopeId] = useState("");
  // The matter's saved review scopes, offered by what they cover instead of
  // asking for an ID. Null until loaded; empty when there are none.
  const [scopes, setScopes] = useState<ReviewScope[] | null>(null);
  useEffect(() => {
    let active = true;
    api.listReviewScopes(matterId)
      .then((res) => { if (active) setScopes(res.review_scopes ?? []); })
      .catch(() => { if (active) setScopes([]); });
    return () => { active = false; };
  }, [matterId]);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);

  // Active plan state
  const [plan, setPlan] = useState<ResearchPlanView | null>(null);
  const [planPollingError, setPlanPollingError] = useState<string | null>(null);
  const [recheckingPlan, setRecheckingPlan] = useState(false);

  // Assessments list & selected detail
  const [assessments, setAssessments] = useState<LegalAssessmentSummary[]>([]);
  const [assessmentsLoading, setAssessmentsLoading] = useState(true);
  const [assessmentsError, setAssessmentsError] = useState<string | null>(null);
  const [selectedAssessmentId, setSelectedAssessmentId] = useState<string | null>(null);
  const [selectedAssessment, setSelectedAssessment] = useState<LegalAssessmentDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [recheckingAssessment, setRecheckingAssessment] = useState(false);
  const [recheckNotice, setRecheckNotice] = useState<string | null>(null);

  const mountedRef = useRef(true);

  const loadAssessments = useCallback(
    async (signal?: AbortSignal) => {
      setAssessmentsLoading(true);
      setAssessmentsError(null);
      try {
        const res = await listMatterAssessments(matterId, signal);
        if (!mountedRef.current || signal?.aborted) return;
        setAssessments(res.items);
      } catch (err) {
        if (!mountedRef.current || signal?.aborted) return;
        setAssessmentsError(
          err instanceof Error ? friendlyError(err) : "Could not load legal assessments.",
        );
      } finally {
        if (mountedRef.current && !signal?.aborted) setAssessmentsLoading(false);
      }
    },
    [matterId],
  );

  const loadAssessmentDetail = useCallback(
    async (assessmentId: string) => {
      setSelectedAssessmentId(assessmentId);
      setDetailLoading(true);
      setAssessmentsError(null);
      setRecheckNotice(null);
      try {
        const detail = await getMatterAssessment(matterId, assessmentId);
        if (!mountedRef.current) return;
        setSelectedAssessment(detail);
      } catch (err) {
        if (!mountedRef.current) return;
        setAssessmentsError(
          err instanceof Error ? friendlyError(err) : "Could not load legal assessment revision.",
        );
      } finally {
        if (mountedRef.current) setDetailLoading(false);
      }
    },
    [matterId],
  );

  useEffect(() => {
    mountedRef.current = true;
    setPlan(null);
    setSelectedAssessmentId(null);
    setSelectedAssessment(null);
    setRecheckNotice(null);
    const controller = new AbortController();
    void loadAssessments(controller.signal);
    // Bring back the latest run when it ended without an assessment (blocked,
    // waiting, stopped) or is still going, so its reason stays on the page.
    void listResearchPlans(matterId, controller.signal)
      .then((res) => {
        const latest = res.plans?.[0];
        if (!mountedRef.current || controller.signal.aborted || !latest) return;
        if (!latest.assessment_id || isPlanActive(latest)) setPlan((cur) => cur ?? latest);
      })
      .catch(() => undefined);
    return () => {
      mountedRef.current = false;
      controller.abort();
    };
  }, [loadAssessments]);

  const refreshPlan = useCallback(
    async (planId: string, signal?: AbortSignal) => {
      try {
        const updated = await getResearchPlan(matterId, planId, signal);
        if (!mountedRef.current || signal?.aborted) return;
        setPlan(updated);
        setPlanPollingError(null);
        if (updated.assessment_id && !isPlanActive(updated)) {
          await loadAssessments();
          await loadAssessmentDetail(updated.assessment_id);
        }
      } catch (err) {
        if (!mountedRef.current || signal?.aborted) return;
        setPlanPollingError(
          err instanceof Error ? friendlyError(err) : "Could not refresh research plan status.",
        );
      }
    },
    [loadAssessmentDetail, loadAssessments, matterId],
  );

  const planId = plan?.id ?? null;
  const activePolling = isPlanActive(plan);

  useEffect(() => {
    if (!planId || !activePolling || pollIntervalMs <= 0) return;
    const controller = new AbortController();
    const timer = setInterval(() => {
      void refreshPlan(planId, controller.signal);
    }, pollIntervalMs);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [activePolling, planId, pollIntervalMs, refreshPlan]);

  async function handleStartResearch(event: FormEvent) {
    event.preventDefault();
    setStartError(null);
    setPlanPollingError(null);

    const trimmedQuestion = question.trim();
    if (!trimmedQuestion) {
      setStartError("Type your question first.");
      return;
    }
    if (temporalMode === "as_of" && !isValidIsoDateInput(asOfDate)) {
      setStartError("Enter a valid assessment date in YYYY-MM-DD format.");
      return;
    }

    const body: StartSourcedResearchRequest = {
      client_request_id: makeClientRequestId(),
      question: trimmedQuestion,
      current_law: temporalMode === "current_law",
      as_of_omitted: temporalMode === "as_of_omitted",
      ...(temporalMode === "as_of" ? { as_of: asOfDate.trim() } : {}),
      ...(explanationLanguage.trim()
        ? { explanation_language: explanationLanguage.trim() }
        : {}),
      ...(reviewScopeId.trim() ? { review_scope_id: reviewScopeId.trim() } : {}),
    };

    setStarting(true);
    try {
      const started = await startSourcedResearch(matterId, body);
      if (!mountedRef.current) return;
      setPlan(started);
      if (started.assessment_id) {
        await loadAssessments();
        await loadAssessmentDetail(started.assessment_id);
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setStartError(
        err instanceof Error ? friendlyError(err) : "Could not start sourced legal research.",
      );
    } finally {
      if (mountedRef.current) setStarting(false);
    }
  }

  async function handleRecheckPlan() {
    if (!plan || recheckingPlan) return;
    setRecheckingPlan(true);
    setPlanPollingError(null);
    try {
      const updated = await recheckResearchPlan(matterId, plan.id);
      if (!mountedRef.current) return;
      setPlan(updated);
      if (updated.assessment_id && !isPlanActive(updated)) {
        await loadAssessments();
        await loadAssessmentDetail(updated.assessment_id);
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setPlanPollingError(
        err instanceof Error ? friendlyError(err) : "Could not trigger research plan recheck.",
      );
    } finally {
      if (mountedRef.current) setRecheckingPlan(false);
    }
  }

  async function handleRecheckAssessment() {
    if (!selectedAssessment || recheckingAssessment) return;
    setRecheckingAssessment(true);
    setAssessmentsError(null);
    setRecheckNotice(null);
    try {
      const res = await recheckMatterAssessment(matterId, selectedAssessment.id);
      if (!mountedRef.current) return;
      setSelectedAssessment(res.assessment);
      if (res.wait_until) {
        setRecheckNotice(
          `Recheck deferred (${res.wait_code ?? "wait"}) until ${formatIso(
            res.wait_until,
          )}. Stored assessment was not re-released as current.`,
        );
      } else if (res.blocked) {
        setRecheckNotice(`Currentness recheck blocked (${res.blocked}).`);
      } else if (res.changed) {
        setRecheckNotice(
          `Currentness recheck updated the outcome to "${res.outcome}".`,
        );
      } else {
        setRecheckNotice(`Currentness verified — outcome remains "${res.outcome}".`);
      }
      await loadAssessments();
    } catch (err) {
      if (!mountedRef.current) return;
      setAssessmentsError(
        err instanceof Error ? friendlyError(err) : "Could not recheck assessment currentness.",
      );
    } finally {
      if (mountedRef.current) setRecheckingAssessment(false);
    }
  }

  const planOutcomeInfo = plan?.outcome ? classifyAssessmentOutcome(plan.outcome) : null;
  const selectedOutcomeInfo = selectedAssessment
    ? classifyAssessmentOutcome(selectedAssessment.outcome)
    : null;
  const releasedFindings = selectedAssessment?.reply?.findings ?? [];
  const assessmentLimits =
    selectedAssessment?.reply?.limits ??
    (Array.isArray(selectedAssessment?.assessment?.limits)
      ? (selectedAssessment.assessment.limits as string[])
      : []);
  const unansweredIssues = selectedAssessment?.reply?.unanswered ?? [];
  const openQuestions = selectedAssessment?.reply?.questions ?? [];
  const violationCodes = selectedAssessment?.validation?.violation_codes ?? [];

  return (
    <section className="gr-panel" aria-label="Answers from official law">
      <div className="gr-header">
        <div className="gr-title-wrap">
          <h3 className="gr-title">
            <Scale size={16} aria-hidden="true" />
            <span>Check the law</span>
          </h3>
          <p className="gr-subtitle">
            Your agent answers only from official law: each point quotes the exact passage it
            relies on, checked to be in force. If the law doesn’t settle it, your agent says so or
            keeps it for a lawyer instead of guessing.
          </p>
        </div>
        <div className="gr-badge-row">
          <span className="gr-pill gr-pill-official">
            <ShieldCheck size={12} aria-hidden="true" />
            <span>{OFFICIAL_CORPUS_LABEL}</span>
          </span>
          {defaultJurisdiction && (
            <span className="gr-pill gr-pill-neutral">
              Place: {defaultJurisdiction}
            </span>
          )}
          {defaultTopic && (
            <span className="gr-pill gr-pill-neutral">Topic: {defaultTopic}</span>
          )}
        </div>
      </div>

      {/* Launch sourced research form */}
      <form className="gr-form" onSubmit={handleStartResearch}>
        <div className="gr-field">
          <label className="gr-field-label" htmlFor={questionInputId}>
            <span>Your legal question</span>
            <span className="gr-field-hint">Private to this matter</span>
          </label>
          <textarea
            id={questionInputId}
            rows={3}
            placeholder="For example: what notice period applies if the contract doesn’t say?"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={starting}
          />
        </div>

        <div className="gr-field">
          <label className="gr-field-label" htmlFor={modeSelectId}>
            <span>Which law</span>
          </label>
          <select
            id={modeSelectId}
            value={temporalMode}
            onChange={(e) => setTemporalMode(e.target.value as TemporalMode)}
            disabled={starting}
          >
            <option value="current_law">The law as it is today</option>
            <option value="as_of">The law on a specific date</option>
            <option value="as_of_omitted">Not sure: ask me if it matters</option>
          </select>
        </div>

        {temporalMode === "as_of" && (
          <div className="gr-field">
            <label className="gr-field-label" htmlFor={asOfInputId}>
              <span>Date</span>
              <span className="gr-field-hint">YYYY-MM-DD</span>
            </label>
            <input
              id={asOfInputId}
              type="text"
              inputMode="numeric"
              placeholder="2026-01-15"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              disabled={starting}
            />
          </div>
        )}

        <details className="gr-more">
          <summary>More options</summary>
          <div className="gr-field">
            <label className="gr-field-label" htmlFor={langInputId}>
              <span>Explanation language</span>
              <span className="gr-field-hint">Language code, such as en</span>
            </label>
            <input
              id={langInputId}
              type="text"
              placeholder="en"
              value={explanationLanguage}
              onChange={(e) => setExplanationLanguage(e.target.value)}
              disabled={starting}
            />
          </div>

          <div className="gr-field">
            <label className="gr-field-label" htmlFor={scopeInputId}>
              <span>Your documents (optional)</span>
            </label>
            <select
              id={scopeInputId}
              value={reviewScopeId}
              onChange={(e) => setReviewScopeId(e.target.value)}
              disabled={starting || scopes === null || scopes.length === 0}
            >
              <option value="">{scopes === null ? "Loading your document choices…" : "Don't use my documents"}</option>
              {(scopes ?? []).map((scope) => (
                <option key={scope.id} value={scope.id}>{reviewScopeLabel(scope)}</option>
              ))}
            </select>
            <span className="gr-field-hint">
              {scopes !== null && scopes.length === 0
                ? "To use your documents, choose them under Documents → Review Scope first."
                : "Uses only the documents and readings you confirmed in that choice."}
            </span>
          </div>
        </details>

        {startError && (
          <div className="error" role="alert">
            {startError}
          </div>
        )}

        <div className="gr-form-actions">
          <button type="submit" className="primary" disabled={starting}>
            {starting ? "Starting…" : "Ask"}
          </button>
        </div>
      </form>

      {/* Active Research Plan Progress */}
      {plan && (
        <article className="gr-card" aria-label="Research plan progress">
          <div className="gr-section-head">
            <h4 className="gr-section-title">
              <Clock size={14} aria-hidden="true" /> Research plan
            </h4>
            <div className="gr-badge-row">
              {planOutcomeInfo ? (
                <span className={`gr-pill ${pillToneClass(planOutcomeInfo.tone)}`}>
                  {planOutcomeInfo.label}
                </span>
              ) : (
                <span className="gr-pill gr-pill-available">{humanize(plan.state)}</span>
              )}
            </div>
          </div>

          {plan.reply?.message && <p className="gr-hit-snippet">{plan.reply.message}</p>}

          <dl className="gr-facts">
            <div>
              <dt>Jurisdiction</dt>
              <dd>{plan.jurisdiction ?? "Not resolved yet"}</dd>
            </div>
            <div>
              <dt>Law as of</dt>
              <dd>{plan.as_of ?? (plan.as_of_omitted ? "To be confirmed" : "Not set")}</dd>
            </div>
          </dl>

          {plan.wait_until && (
            <p className="gr-inline-note gr-inline-note--warn" role="status">
              Waiting until {formatReadable(plan.wait_until)}.
            </p>
          )}

          {plan.pending_inputs.length > 0 && (
            <div className="gr-notice" role="status">
              <div className="gr-notice-head">
                <span className="gr-notice-title">
                  <AlertTriangle size={14} aria-hidden="true" /> Input needed before searching
                </span>
              </div>
              <p>Still needed: {plan.pending_inputs.map(humanize).join(", ")}</p>
            </div>
          )}

          {plan.issues.length > 0 && (
            <ul className="gr-issue-list" aria-label="Research plan issues">
              {plan.issues.map((iss, idx) => (
                <li key={iss.id} className="gr-issue">
                  <div className="gr-section-head">
                    <span className="gr-issue-title">Issue {idx + 1}</span>
                    <span className="gr-pill gr-pill-neutral">{humanize(iss.state)}</span>
                  </div>
                  <div className="gr-hit-footer">
                    <span className="num">
                      {iss.queries_used} search{iss.queries_used === 1 ? "" : "es"} ·{" "}
                      {iss.reformulations_used} rephrased
                    </span>
                    {iss.completion_reason && <span>{humanize(iss.completion_reason)}</span>}
                  </div>
                </li>
              ))}
            </ul>
          )}

          {planPollingError && (
            <div className="error" role="alert">
              {planPollingError}
            </div>
          )}

          <details className="tech-details">
            <summary>Technical details</summary>
            <dl>
              <dt>Plan</dt>
              <dd>{plan.id}</dd>
              <dt>State</dt>
              <dd>{plan.state}</dd>
              {plan.stage && (
                <>
                  <dt>Stage</dt>
                  <dd>{plan.stage}</dd>
                </>
              )}
              <dt>Run</dt>
              <dd>{plan.run_number}</dd>
              {plan.dispatch_state && (
                <>
                  <dt>Dispatch</dt>
                  <dd>{plan.dispatch_state}</dd>
                </>
              )}
              {plan.wait_code && (
                <>
                  <dt>Wait code</dt>
                  <dd>{plan.wait_code}</dd>
                </>
              )}
              {plan.issues.map((iss, idx) => (
                <Fragment key={iss.id}>
                  <dt>Issue {idx + 1}</dt>
                  <dd>{iss.id}</dd>
                </Fragment>
              ))}
            </dl>
          </details>

          <div className="gr-form-actions">
            <button
              type="button"
              className="secondary"
              onClick={() => void refreshPlan(plan.id)}
            >
              <RefreshCw size={13} aria-hidden="true" />
              <span>Refresh plan</span>
            </button>

            {canRecheckPlan(plan) && (
              <button
                type="button"
                className="secondary"
                disabled={recheckingPlan}
                onClick={() => void handleRecheckPlan()}
              >
                {recheckingPlan ? "Rechecking plan…" : "Recheck plan"}
              </button>
            )}
          </div>
        </article>
      )}

      {/* Matter Legal Assessments List */}
      <div className="gr-card" aria-label="Answers">
        <div className="gr-section-head">
          <h4 className="gr-section-title">
            <BookOpenCheck size={14} aria-hidden="true" /> Answers{" "}
            <span className="gr-count num">{assessments.length}</span>
          </h4>
          <button
            type="button"
            className="link-btn"
            disabled={assessmentsLoading}
            onClick={() => void loadAssessments()}
          >
            <RefreshCw size={13} aria-hidden="true" />
            <span>Refresh</span>
          </button>
        </div>

        {assessmentsError && (
          <div className="error" role="alert">
            {assessmentsError}
          </div>
        )}

        {assessmentsLoading ? (
          <p className="gr-subtitle" role="status">
            Loading answers…
          </p>
        ) : assessments.length === 0 ? (
          <p className="gr-empty">
            No answers yet. Ask a question above.
          </p>
        ) : (
          <ul className="gr-hit-list">
            {assessments.map((item) => {
              const info = classifyAssessmentOutcome(item.outcome);
              const isSelected = selectedAssessmentId === item.id;
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    className="gr-hit-card gr-select-card"
                    aria-current={isSelected ? "true" : undefined}
                    onClick={() => void loadAssessmentDetail(item.id)}
                  >
                    <div className="gr-badge-row">
                      <span className={`gr-pill ${pillToneClass(info.tone)}`}>{info.label}</span>
                      {item.stale && <span className="gr-pill gr-pill-warn">Out of date</span>}
                    </div>
                    {item.reply?.message && (
                      <span className="gr-hit-snippet">{item.reply.message}</span>
                    )}
                    <span className="gr-hit-footer">
                      <span>Version {item.revision}</span>
                      <span>Checked {formatReadable(item.last_checked_at ?? item.released_at)}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {/* Selected LegalAssessmentRevision Inspector */}
      {detailLoading && (
        <p className="gr-subtitle" role="status">
          Loading assessment…
        </p>
      )}

      {!detailLoading && selectedAssessment && selectedOutcomeInfo && (
        <article className="gr-card gr-card--detail" aria-label="Answer">
          <div className="gr-section-head">
            <h4 className="gr-detail-title">Assessment, version {selectedAssessment.revision}</h4>
          </div>
          <div className="gr-badge-row">
            <span className={`gr-pill ${pillToneClass(selectedOutcomeInfo.tone)}`}>
              {selectedOutcomeInfo.label}
            </span>
            {selectedAssessment.reply?.is_legal_authority ? (
              <span className="gr-pill gr-pill-official">Checked answer</span>
            ) : (
              <span className="gr-pill gr-pill-warn">No checked answer</span>
            )}
          </div>

          <p className="gr-subtitle">{selectedOutcomeInfo.description}</p>

          {selectedAssessment.reply?.message && (
            <p className="gr-hit-snippet">{selectedAssessment.reply.message}</p>
          )}

          {selectedAssessment.reply?.summary?.text && (
            <div className="gr-summary">
              <strong className="gr-block-title">Summary</strong>
              <p>{selectedAssessment.reply.summary.text}</p>
            </div>
          )}

          {/* Held / unreleased notice */}
          {!selectedOutcomeInfo.released && (
            <div className="gr-notice" role="status">
              <div className="gr-notice-head">
                <span className="gr-notice-title">
                  <AlertTriangle size={14} aria-hidden="true" />{" "}
                  {`Conclusions withheld (${selectedAssessment.outcome})`}
                </span>
              </div>
              <p>
                Conclusions are held back and not shared until every check and review has passed.
              </p>
            </div>
          )}

          {/* Verified findings & corpus citations */}
          {selectedOutcomeInfo.released && releasedFindings.length > 0 && (
            <div className="gr-results">
              <h5 className="gr-block-title">
                Findings and sources <span className="gr-count num">{releasedFindings.length}</span>
              </h5>
              <ul className="gr-hit-list">
                {releasedFindings.map((finding) => (
                  <FindingCard key={finding.id} finding={finding} matterId={matterId} />
                ))}
              </ul>
            </div>
          )}

          {/* Unanswered issues */}
          {unansweredIssues.length > 0 && (
            <div className="gr-block">
              <h5 className="gr-block-title">
                Not answered <span className="gr-count num">{unansweredIssues.length}</span>
              </h5>
              <ul className="gr-bullets">
                {unansweredIssues.map((u) => (
                  <li key={u.issue_id}>
                    <strong>{humanize(u.outcome)}:</strong> {u.reasons.join("; ")}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Clarifying questions */}
          {openQuestions.length > 0 && (
            <div className="gr-block">
              <h5 className="gr-block-title">
                Questions for you <span className="gr-count num">{openQuestions.length}</span>
              </h5>
              <ul className="gr-bullets">
                {openQuestions.map((q) => (
                  <li key={q.id}>
                    <strong>{q.text}</strong> {q.why_it_matters}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Stated limits */}
          {assessmentLimits.length > 0 && (
            <div className="gr-block">
              <h5 className="gr-block-title">
                Limits <span className="gr-count num">{assessmentLimits.length}</span>
              </h5>
              <ul className="gr-bullets">
                {assessmentLimits.map((lim, idx) => (
                  <li key={`${idx}-${lim}`}>{lim}</li>
                ))}
              </ul>
            </div>
          )}

          {recheckNotice && (
            <div className="fact-notice" role="status">
              {recheckNotice}
            </div>
          )}

          <details className="tech-details">
            <summary>Technical details</summary>
            <dl>
              <dt>Assessment</dt>
              <dd>{selectedAssessment.id}</dd>
              <dt>Outcome</dt>
              <dd>{selectedAssessment.outcome}</dd>
              <dt>Content hash</dt>
              <dd>{shortHash(selectedAssessment.content_hash)}</dd>
              <dt>Run</dt>
              <dd>{selectedAssessment.run_number}</dd>
              {selectedAssessment.reply?.attribution && (
                <>
                  <dt>Attribution</dt>
                  <dd>{selectedAssessment.reply.attribution}</dd>
                </>
              )}
              <dt>Checked</dt>
              <dd>{formatIso(selectedAssessment.last_checked_at)}</dd>
              {violationCodes.length > 0 && (
                <>
                  <dt>Validation</dt>
                  <dd aria-label="Validation violation codes">{violationCodes.join(", ")}</dd>
                </>
              )}
            </dl>
          </details>

          <div className="gr-form-actions gr-form-actions--stack">
            <button
              type="button"
              className="secondary"
              disabled={recheckingAssessment}
              onClick={() => void handleRecheckAssessment()}
            >
              <RefreshCw size={13} aria-hidden="true" />
              <span>
                {recheckingAssessment ? "Checking the law is still current…" : "Check the law is still current"}
              </span>
            </button>
            <span className="gr-field-hint">
              A recheck can only keep or reduce support. It never writes new text.
            </span>
          </div>
        </article>
      )}
    </section>
  );
}
