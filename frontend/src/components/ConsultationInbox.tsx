import { friendlyError } from "../lib/errors";
import { useEffect, useRef, useState } from "react";
import { CalendarCheck, RefreshCw } from "lucide-react";
import {
  api,
  type ConsultationDecisionRequest,
  type ConsultationDecisionResponse,
  type ConsultationInboxItemView,
} from "../lib/api";
import { factLabel } from "../lib/factLabels";
import { useToast } from "./Toast";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
import { consultationReasonLabel, consultationStateLabel } from "./ConsultationPanel";
import "../styles/ux-consultation.css";

export interface ConsultationInboxApi {
  consultationInbox: (limit?: number) => Promise<{ consultations: ConsultationInboxItemView[] }>;
  decideConsultation: (inboxId: string, body: ConsultationDecisionRequest) => Promise<ConsultationDecisionResponse>;
}

export interface ConsultationInboxProps {
  version?: number;
  client?: ConsultationInboxApi;
  onDecided?: (response: ConsultationDecisionResponse) => void;
  /** Reports how many requests wait on your decision, once the list has loaded. */
  onCount?: (count: number) => void;
  /** Shown inside the inbox, which has its own heading, count and refresh. */
  embedded?: boolean;
}

type Decision = ConsultationDecisionRequest["decision"];

export const DECISION_REASONS: Record<Decision, string[]> = {
  accept: ["available_for_consultation"],
  decline: ["outside_practice_area", "capacity_unavailable", "cannot_assist"],
  request_information: ["need_additional_facts", "need_document_clarification"],
};
const DECISION_LABELS: Record<Decision, string> = {
  accept: "Accept",
  decline: "Decline",
  request_information: "Ask for more information",
};

// The professional's own words for the client's package. `approved_payload`
// is whatever the client approved; it is read defensively.
function payloadView(raw: Record<string, unknown>) {
  const list = (v: unknown) => (Array.isArray(v) ? v : []);
  const facts = list(raw.facts).filter((f): f is { key: string; value: string } =>
    typeof f === "object" && f !== null && "key" in f);
  return {
    facts,
    questions: list(raw.open_questions).map(String),
    summary: typeof raw.summary === "string" ? raw.summary : "",
    files: list(raw.file_ids).length,
    excerpts: list(raw.excerpt_ids).length,
  };
}

// Pill tone by what the state means for the lawyer, not for the client.
function stateTone(state: string): "warning" | "success" | "info" | "danger" | "neutral" {
  if (state === "delivered") return "warning";
  if (state === "accepted_request") return "success";
  if (state === "info_requested" || state === "approved") return "info";
  if (state === "invalidated") return "danger";
  return "neutral";
}

const pillClass = (state: string) => {
  const tone = stateTone(state);
  return tone === "neutral" ? "pill" : `pill pill--${tone}`;
};
const SUBMIT_LABELS: Record<Decision, string> = {
  accept: "Accept request",
  decline: "Decline request",
  request_information: "Ask for more information",
};

const when = (iso: string | null | undefined) => iso
  ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
  : null;

// Consultation requests clients sent to the agents you review for. Deciding
// tells the client whether you could offer a consultation; it books nothing.
export function ConsultationInbox({ version = 0, client = api, onDecided, onCount, embedded = false }: ConsultationInboxProps) {
  const notify = useToast();
  const [items, setItems] = useState<ConsultationInboxItemView[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [decision, setDecision] = useState<Decision>("accept");
  const [reason, setReason] = useState(DECISION_REASONS.accept[0]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const live = useRef(true);

  async function load() {
    const { consultations } = await client.consultationInbox();
    if (live.current) setItems(consultations);
  }
  useEffect(() => {
    live.current = true;
    load().catch((e) => live.current && setError(friendlyError(e)));
    return () => { live.current = false; };
  }, [version]);

  useEffect(() => {
    if (items) onCount?.(items.filter((item) => item.state === "delivered").length);
  }, [items, onCount]);

  function choose(next: Decision) {
    setDecision(next);
    setReason(DECISION_REASONS[next][0]);
  }

  async function decide(item: ConsultationInboxItemView) {
    if (busy) return;
    setBusy(true); setError("");
    try {
      const res = await client.decideConsultation(item.id, {
        decision, operation_id: crypto.randomUUID(),
        expected_hash: item.package_hash, expected_revision: item.package_revision, reason_code: reason,
      });
      if (!live.current) return;
      notify({ tone: "success", message: `Decision recorded: ${consultationStateLabel(res.state).toLowerCase()}.` });
      setOpen(null);
      onDecided?.(res);
      await load();
    } catch (e) {
      if (!live.current) return;
      const status = typeof e === "object" && e && "status" in e ? (e as { status: number }).status : 0;
      if (status === 409 || status === 404) {
        setError("This request changed or was withdrawn since you opened it. The latest is shown; nothing was recorded.");
        await load().catch(() => undefined);
      } else {
        setError(friendlyError(e));
      }
    } finally { if (live.current) setBusy(false); }
  }

  return (
    <section className="console-step ux-inbox-section cx-inbox" aria-label="Consultation requests">
      <div className="console-step-head">
        <h2>
          Consultation Requests
          {!embedded && items && items.length > 0 && <span className="num"> ({items.length})</span>}
        </h2>
        {!embedded && <button type="button" className="link-btn ux-refresh" aria-label="Refresh consultation requests"
          disabled={busy} onClick={() => void load().catch((e) => setError(friendlyError(e)))}>
          <RefreshCw size={14} aria-hidden="true" /> Refresh
        </button>}
      </div>
      <p className="muted ux-section-lede">
        Accepting tells them you could offer a consultation. It is not a booking or engagement; arrange that with them directly.
      </p>
      {error && <p className="error" role="alert">{error}</p>}
      {items === null && !error && <Skeleton label="Loading consultation requests" variant="cards" count={1} />}
      {items && items.length === 0 && <EmptyState icon={<CalendarCheck size={22} />} title="No consultation requests">
        When someone asks one of your agents about a consultation, the request appears here.
      </EmptyState>}
      {items && items.length > 0 && <>
        <ul className="ux-row-list">
          {items.map((item) => {
            const payload = payloadView(item.approved_payload ?? {});
            const expanded = open === item.id;
            const received = when(item.delivered_at);
            const awaiting = item.state === "delivered";
            const formId = `cx-review-${item.id}`;
            return (
              <li key={item.id} className="ux-row" data-open={expanded || undefined}>
                <div className="ux-row-head">
                  <span className="ux-row-title">{item.client_display_label} → {item.recipient_display_name}</span>
                  <span className={pillClass(item.state)}>
                    {awaiting ? "Awaiting your decision" : consultationStateLabel(item.state)}
                  </span>
                </div>
                <div className="ux-row-body">
                  <p className="ux-row-meta">
                    {received ? `Received ${received}` : "Not delivered yet"}
                    {item.decided_at && ` · Decided ${when(item.decided_at)}`}
                    {item.decision_reason_code && ` · ${consultationReasonLabel(item.decision_reason_code)}`}
                  </p>
                  <button type="button" className="secondary" aria-expanded={expanded} aria-controls={formId}
                    onClick={() => { setOpen(expanded ? null : item.id); choose("accept"); }}>
                    {expanded ? "Hide request" : awaiting ? "Review request" : "View request"}</button>
                </div>
                {expanded && <div className="cx-preview" id={formId}>
                  {payload.facts.length > 0 && <>
                    <h3 className="ux-subhead">What they shared</h3>
                    <dl className="cx-payload">
                      {payload.facts.map((f) => <div key={f.key}><dt>{factLabel(f.key)}</dt><dd>{String(f.value)}</dd></div>)}
                    </dl>
                  </>}
                  {payload.questions.length > 0 && <>
                    <h3 className="ux-subhead">Their questions</h3>
                    <ul className="cx-questions">{payload.questions.map((q, i) => <li key={i}>{q}</li>)}</ul>
                  </>}
                  {payload.summary && <>
                    <h3 className="ux-subhead">Their summary</h3>
                    <p>{payload.summary}</p>
                  </>}
                  {(payload.files > 0 || payload.excerpts > 0) && <p className="muted small">
                    Also shared: <span className="num">{payload.files}</span> files, <span className="num">{payload.excerpts}</span> excerpts.</p>}
                  {awaiting && <form className="cx-decide"
                    onSubmit={(e) => { e.preventDefault(); void decide(item); }}>
                    <fieldset disabled={busy} className="cx-decision-choice">
                      <legend>Your answer</legend>
                      {(Object.keys(DECISION_LABELS) as Decision[]).map((d) => (
                        <label key={d} className="team-permission">
                          <input type="radio" name={`decision-${item.id}`} checked={decision === d}
                            onChange={() => choose(d)} />{DECISION_LABELS[d]}
                        </label>
                      ))}
                    </fieldset>
                    <label className="field-label">Reason
                      <select value={reason} disabled={busy} onChange={(e) => setReason(e.target.value)}>
                        {DECISION_REASONS[decision].map((r) => <option key={r} value={r}>{consultationReasonLabel(r)}</option>)}
                      </select>
                    </label>
                    <div className="review-actions">
                      <button className="primary" disabled={busy}>{busy ? "Saving…" : SUBMIT_LABELS[decision]}</button>
                    </div>
                  </form>}
                </div>}
              </li>
            );
          })}
        </ul>
      </>}
    </section>
  );
}
