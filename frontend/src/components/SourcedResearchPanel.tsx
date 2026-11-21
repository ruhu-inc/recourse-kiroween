import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  BookOpenCheck,
  Clock,
  RefreshCw,
  Scale,
  ShieldCheck,
} from "lucide-react";
import "../styles/ux-research.css";
import {
  OFFICIAL_CORPUS_LABEL,
  canRecheckPlan,
  classifyAssessmentOutcome,
  getMatterAssessment,
  getResearchPlan,
  isPlanActive,
  isValidIsoDateInput,
  listMatterAssessments,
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

function FindingCard({ finding }: { finding: SourcedFindingView }) {
  return (
    <li className="gr-hit-card">
      <div className="gr-badge-row">
        <span className="gr-pill gr-pill-official">{OFFICIAL_CORPUS_LABEL}</span>
        <span className="gr-pill gr-pill-neutral">{finding.claim_kind}</span>
        <span className="gr-pill gr-pill-neutral">Issue {finding.issue_id}</span>
      </div>

      <p className="gr-hit-title">{finding.statement}</p>

      {finding.conditions.length > 0 && (
        <p className="gr-hit-snippet">
          <strong>Conditions:</strong> {finding.conditions.join("; ")}
        </p>
      )}
      {finding.assumptions.length > 0 && (
        <p className="gr-hit-snippet">
          <strong>Assumptions:</strong> {finding.assumptions.join("; ")}
        </p>
      )}

      {finding.legal_citations.length > 0 && (
        <ul className="gr-hit-list" aria-label="Verified official-corpus citations">
          {finding.legal_citations.map((cit) => (
            <li key={`${finding.id}-${cit.anchor_id}`} className="gr-card gr-card-sunken">
              <div className="gr-badge-row">
                <span className="gr-pill gr-pill-official">Verified corpus citation</span>
                <span className="gr-pill gr-pill-neutral">currentness: {cit.currentness}</span>
                <span className="gr-pill gr-pill-neutral">binds: {cit.binds}</span>
              </div>
              <div className="gr-hit-citation">
                source {cit.source_id} · version {cit.version_id} · anchor {cit.anchor_id} (bytes{" "}
                {cit.byte_start}–{cit.byte_end})
              </div>
              <p className="gr-hit-snippet">“{cit.quote}”</p>
              {cit.checked_at && (
                <div className="gr-hit-footer">
                  <span>Checked: {formatIso(cit.checked_at)}</span>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}

      {finding.document_citations.length > 0 && (
        <ul className="gr-hit-list" aria-label="Matter document citations">
          {finding.document_citations.map((doc) => (
            <li key={`${finding.id}-${doc.anchor_id}`} className="gr-card gr-card-sunken">
              <div className="gr-hit-citation">
                Matter document · {doc.locator} · anchor {doc.anchor_id}
              </div>
              <p className="gr-hit-snippet">“{doc.quote}”</p>
            </li>
          ))}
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
          err instanceof Error ? err.message : "Could not load legal assessments.",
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
          err instanceof Error ? err.message : "Could not load legal assessment revision.",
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
          err instanceof Error ? err.message : "Could not refresh research plan status.",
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
      setStartError("Enter a legal question to research against the official corpus.");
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
        err instanceof Error ? err.message : "Could not start sourced legal research.",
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
        err instanceof Error ? err.message : "Could not trigger research plan recheck.",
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
        err instanceof Error ? err.message : "Could not recheck assessment currentness.",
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
    <section className="gr-panel" aria-label="Official Sourced Legal Research and Assessments">
      <div className="gr-header">
        <div className="gr-title-wrap">
          <h3 className="gr-title">
            <Scale size={16} aria-hidden="true" />
            <span>Official Sourced Legal Research & Assessments</span>
          </h3>
          <p className="gr-subtitle">
            Validated legal assessment pipeline backed strictly by the official corpus, separate
            from non-binding public-API and web-grounded pointers.
          </p>
        </div>
        <span className="gr-pill gr-pill-official">
          <ShieldCheck size={12} aria-hidden="true" />
          <span>{OFFICIAL_CORPUS_LABEL}</span>
        </span>
      </div>

      {/* Clear distinction from public-API / web-grounded pointers */}
      <div className="gr-card gr-card-sunken" role="note">
        <div className="gr-section-head">
          <strong className="gr-section-title">
            <BookOpenCheck size={13} aria-hidden="true" /> Official corpus vs. non-binding pointers
          </strong>
          <span className="gr-pill gr-pill-neutral">Server-validated outcomes</span>
        </div>
        <p className="gr-subtitle">
          Unlike non-binding public-API or web-grounded pointer searches, sourced research runs as
          a durable plan against verified official-corpus snapshots and binds every released
          finding to exact byte-range citations and currentness checks. Unsupported or
          fact-specific advice questions return an explicit gap or lawyer-review hold rather than
          answering from memory.
        </p>
        {(defaultJurisdiction || defaultTopic) && (
          <div className="gr-badge-row">
            {defaultJurisdiction && (
              <span className="gr-pill gr-pill-available">
                Matter jurisdiction: {defaultJurisdiction}
              </span>
            )}
            {defaultTopic && (
              <span className="gr-pill gr-pill-neutral">Matter topic: {defaultTopic}</span>
            )}
          </div>
        )}
      </div>

      {/* Launch sourced research form */}
      <form className="gr-form" onSubmit={handleStartResearch}>
        <div className="gr-field">
          <label className="gr-field-label" htmlFor={questionInputId}>
            <span>Legal question for official-corpus research</span>
            <span className="gr-field-hint">Owner-scoped · never placed in URLs</span>
          </label>
          <textarea
            id={questionInputId}
            rows={3}
            placeholder="Describe the legal issue to evaluate against verified official-corpus law…"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={starting}
          />
        </div>

        <div className="gr-field">
          <label className="gr-field-label" htmlFor={modeSelectId}>
            <span>Temporal law scope</span>
          </label>
          <select
            id={modeSelectId}
            value={temporalMode}
            onChange={(e) => setTemporalMode(e.target.value as TemporalMode)}
            disabled={starting}
          >
            <option value="current_law">Current law as of today</option>
            <option value="as_of">Specific historical / as-of date (YYYY-MM-DD)</option>
            <option value="as_of_omitted">Omit date (let server resolve or ask)</option>
          </select>
        </div>

        {temporalMode === "as_of" && (
          <div className="gr-field">
            <label className="gr-field-label" htmlFor={asOfInputId}>
              <span>Assessment date (YYYY-MM-DD)</span>
            </label>
            <input
              id={asOfInputId}
              type="text"
              placeholder="2026-01-15"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              disabled={starting}
            />
          </div>
        )}

        <div className="gr-field">
          <label className="gr-field-label" htmlFor={langInputId}>
            <span>Explanation language</span>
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
            <span>Review scope ID (optional)</span>
            <span className="gr-field-hint">Binds confirmed document readings</span>
          </label>
          <input
            id={scopeInputId}
            type="text"
            placeholder="Optional document review scope ID"
            value={reviewScopeId}
            onChange={(e) => setReviewScopeId(e.target.value)}
            disabled={starting}
          />
        </div>

        {startError && (
          <div className="error" role="alert">
            {startError}
          </div>
        )}

        <div className="gr-form-actions">
          <span className="gr-field-hint">
            Runs durably in worker · idempotent client_request_id
          </span>
          <button type="submit" className="primary" disabled={starting}>
            {starting ? "Starting research…" : "Start sourced research"}
          </button>
        </div>
      </form>

      {/* Active Research Plan Progress */}
      {plan && (
        <article className="gr-card" aria-label="Research plan progress">
          <div className="gr-section-head">
            <h4 className="gr-section-title">
              <Clock size={13} aria-hidden="true" /> Research Plan {plan.id}
            </h4>
            <div className="gr-badge-row">
              <span className="gr-pill gr-pill-available">state: {plan.state}</span>
              {plan.stage && <span className="gr-pill gr-pill-neutral">stage: {plan.stage}</span>}
              <span className="gr-pill gr-pill-neutral">run #{plan.run_number}</span>
              {planOutcomeInfo && (
                <span className={`gr-pill ${pillToneClass(planOutcomeInfo.tone)}`}>
                  {planOutcomeInfo.label}
                </span>
              )}
            </div>
          </div>

          {plan.reply?.message && <p className="gr-hit-snippet">{plan.reply.message}</p>}

          <div className="gr-badge-row">
            <span className="gr-pill gr-pill-neutral">
              jurisdiction: {plan.jurisdiction ?? "unresolved"}
            </span>
            <span className="gr-pill gr-pill-neutral">
              as_of: {plan.as_of ?? (plan.as_of_omitted ? "omitted" : "unspecified")}
            </span>
            {plan.dispatch_state && (
              <span className="gr-pill gr-pill-neutral">dispatch: {plan.dispatch_state}</span>
            )}
            {plan.wait_until && (
              <span className="gr-pill gr-pill-warn">
                waiting until {formatIso(plan.wait_until)} ({plan.wait_code ?? "dependency"})
              </span>
            )}
          </div>

          {plan.pending_inputs.length > 0 && (
            <div className="gr-notice" role="status">
              <div className="gr-notice-head">
                <span className="gr-notice-title">
                  <AlertTriangle size={14} aria-hidden="true" /> Input needed before corpus search
                </span>
              </div>
              <p>Missing inputs: {plan.pending_inputs.join(", ")}</p>
            </div>
          )}

          {plan.issues.length > 0 && (
            <ul className="gr-hit-list" aria-label="Research plan issues">
              {plan.issues.map((iss) => (
                <li key={iss.id} className="gr-card gr-card-sunken">
                  <div className="gr-section-head">
                    <span className="gr-hit-citation">Issue {iss.id}</span>
                    <span className="gr-pill gr-pill-neutral">{iss.state}</span>
                  </div>
                  <div className="gr-hit-footer">
                    <span>
                      Queries: {iss.queries_used} · Reformulations: {iss.reformulations_used}
                    </span>
                    {iss.completion_reason && <span>Reason: {iss.completion_reason}</span>}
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
      <div className="gr-card" aria-label="Matter legal assessments">
        <div className="gr-section-head">
          <h4 className="gr-section-title">
            Legal Assessment Revisions ({assessments.length})
          </h4>
          <button
            type="button"
            className="secondary"
            disabled={assessmentsLoading}
            onClick={() => void loadAssessments()}
          >
            <RefreshCw size={13} aria-hidden="true" />
            <span>Refresh assessments</span>
          </button>
        </div>

        {assessmentsError && (
          <div className="error" role="alert">
            {assessmentsError}
          </div>
        )}

        {assessmentsLoading ? (
          <p className="gr-subtitle" role="status">
            Loading legal assessment revisions…
          </p>
        ) : assessments.length === 0 ? (
          <p className="gr-empty">
            No official-corpus legal assessment revisions recorded for this matter yet.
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
                    className="gr-hit-card"
                    style={{ width: "100%", textAlign: "left", cursor: "pointer" }}
                    aria-current={isSelected ? "true" : undefined}
                    onClick={() => void loadAssessmentDetail(item.id)}
                  >
                    <div className="gr-section-head">
                      <span className="gr-hit-citation">
                        Rev {item.revision} · run #{item.run_number} · {shortHash(item.content_hash)}
                      </span>
                      <div className="gr-badge-row">
                        <span className={`gr-pill ${pillToneClass(info.tone)}`}>
                          {info.label}
                        </span>
                        {item.stale && <span className="gr-pill gr-pill-warn">Stale</span>}
                      </div>
                    </div>
                    {item.reply?.message && (
                      <p className="gr-hit-snippet">{item.reply.message}</p>
                    )}
                    <div className="gr-hit-footer">
                      <span>State: {item.state}</span>
                      <span>
                        Checked: {formatIso(item.last_checked_at ?? item.released_at)}
                      </span>
                    </div>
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
          Loading legal assessment detail…
        </p>
      )}

      {!detailLoading && selectedAssessment && selectedOutcomeInfo && (
        <article className="gr-card" aria-label="Legal assessment revision detail">
          <div className="gr-section-head">
            <h4 className="gr-section-title">
              Assessment Revision {selectedAssessment.revision} ({selectedAssessment.id})
            </h4>
            <div className="gr-badge-row">
              <span className={`gr-pill ${pillToneClass(selectedOutcomeInfo.tone)}`}>
                {selectedOutcomeInfo.label}
              </span>
              {selectedAssessment.reply?.is_legal_authority ? (
                <span className="gr-pill gr-pill-official">Released official-corpus findings</span>
              ) : (
                <span className="gr-pill gr-pill-warn">Findings not released</span>
              )}
            </div>
          </div>

          <p className="gr-subtitle">{selectedOutcomeInfo.description}</p>

          {selectedAssessment.reply?.message && (
            <p className="gr-hit-snippet">{selectedAssessment.reply.message}</p>
          )}

          {selectedAssessment.reply?.summary?.text && (
            <div className="gr-card gr-card-sunken">
              <strong className="gr-section-title">Assessment Summary</strong>
              <p className="gr-hit-snippet">{selectedAssessment.reply.summary.text}</p>
            </div>
          )}

          <div className="gr-badge-row">
            <span className="gr-pill gr-pill-neutral">
              hash {shortHash(selectedAssessment.content_hash)}
            </span>
            {selectedAssessment.reply?.attribution && (
              <span className="gr-pill gr-pill-neutral">
                attribution: {selectedAssessment.reply.attribution}
              </span>
            )}
            {selectedAssessment.last_checked_at && (
              <span className="gr-pill gr-pill-neutral">
                checked: {formatIso(selectedAssessment.last_checked_at)}
              </span>
            )}
          </div>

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
                Substantive conclusions are held and are not released to the client until every
                verification and review gate passes.
              </p>
            </div>
          )}

          {/* Verified findings & corpus citations */}
          {selectedOutcomeInfo.released && releasedFindings.length > 0 && (
            <div className="gr-results">
              <h5 className="gr-section-title">
                Verified Findings & Official-Corpus Citations ({releasedFindings.length})
              </h5>
              <ul className="gr-hit-list">
                {releasedFindings.map((finding) => (
                  <FindingCard key={finding.id} finding={finding} />
                ))}
              </ul>
            </div>
          )}

          {/* Unanswered issues */}
          {unansweredIssues.length > 0 && (
            <div className="gr-card gr-card-sunken">
              <h5 className="gr-section-title">
                Unanswered Issues ({unansweredIssues.length})
              </h5>
              <ul className="gr-hit-list">
                {unansweredIssues.map((u) => (
                  <li key={u.issue_id} className="gr-hit-snippet">
                    <strong>{u.issue_id}</strong> ({u.outcome}): {u.reasons.join("; ")}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Clarifying questions */}
          {openQuestions.length > 0 && (
            <div className="gr-card gr-card-sunken">
              <h5 className="gr-section-title">Open Questions ({openQuestions.length})</h5>
              <ul className="gr-hit-list">
                {openQuestions.map((q) => (
                  <li key={q.id} className="gr-hit-snippet">
                    <strong>{q.text}</strong> — {q.why_it_matters}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Stated limits */}
          {assessmentLimits.length > 0 && (
            <div className="gr-card gr-card-sunken">
              <h5 className="gr-section-title">Stated Limits ({assessmentLimits.length})</h5>
              <ul className="gr-hit-list">
                {assessmentLimits.map((lim, idx) => (
                  <li key={`${idx}-${lim}`} className="gr-hit-snippet">
                    • {lim}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Validation violation codes */}
          {violationCodes.length > 0 && (
            <div className="gr-badge-row" aria-label="Validation violation codes">
              {violationCodes.map((code) => (
                <span key={code} className="gr-pill gr-pill-warn">
                  validation: {code}
                </span>
              ))}
            </div>
          )}

          {recheckNotice && (
            <div className="fact-notice" role="status">
              {recheckNotice}
            </div>
          )}

          <div className="gr-form-actions">
            <span className="gr-field-hint">
              Pre-release currentness recheck only keeps or reduces support; never drafts new text.
            </span>
            <button
              type="button"
              className="secondary"
              disabled={recheckingAssessment}
              onClick={() => void handleRecheckAssessment()}
            >
              <RefreshCw size={13} aria-hidden="true" />
              <span>
                {recheckingAssessment ? "Rechecking currentness…" : "Recheck assessment"}
              </span>
            </button>
          </div>
        </article>
      )}
    </section>
  );
}
