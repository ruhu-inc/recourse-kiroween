import { useEffect, useRef, useState } from "react";
import { CalendarCheck } from "lucide-react";
import {
  api,
  type ConsultationDecisionRequest,
  type ConsultationDecisionResponse,
  type ConsultationInboxItemView,
} from "../lib/api";
import { factLabel } from "../lib/factLabels";
import { useToast } from "./Toast";
import { EmptyState } from "./EmptyState";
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

const when = (iso: string | null | undefined) => iso
  ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
  : null;

// Consultation requests clients sent to the agents you review for. Deciding
// tells the client whether you could offer a consultation; it books nothing.
export function ConsultationInbox({ version = 0, client = api, onDecided }: ConsultationInboxProps) {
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
    load().catch((e) => live.current && setError(String(e).replace(/^Error: /, "")));
    return () => { live.current = false; };
  }, [version]);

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
        setError(String(e).replace(/^Error: /, ""));
      }
    } finally { if (live.current) setBusy(false); }
  }

  return (
    <section className="cx-panel cx-inbox" aria-label="Consultation requests">
      <div className="cx-head">
        <h2><CalendarCheck size={18} aria-hidden="true" /> Consultation requests</h2>
        <button type="button" className="link-btn" disabled={busy} onClick={() => void load().catch((e) => setError(String(e)))}>
          Refresh</button>
      </div>
      <p className="muted small">Accepting is not a booking or engagement; arrange that with the client directly.</p>
      {error && <p className="error" role="alert">{error}</p>}
      {items === null && !error && <p className="muted small" role="status">Loading consultation requests…</p>}
      {items && items.length === 0 && <EmptyState icon={<CalendarCheck size={22} />} title="No consultation requests">
        When a client asks one of your agents about a consultation, it appears here.
      </EmptyState>}
      {items && items.length > 0 && <ul className="cx-list">
        {items.map((item) => {
          const payload = payloadView(item.approved_payload ?? {});
          const expanded = open === item.id;
          return (
            <li key={item.id} className="cx-item">
              <div className="cx-item-head">
                <span className="cx-item-title">{item.client_display_label} → {item.recipient_display_name}</span>
                <span className="badge neutral">{item.state === "delivered" ? "Awaiting your decision" : consultationStateLabel(item.state)}</span>
              </div>
              <p className="muted small">
                {when(item.delivered_at) ? `Received ${when(item.delivered_at)}` : "Not delivered yet"}
                {item.decided_at && ` · decided ${when(item.decided_at)}`}
                {item.decision_reason_code && ` · ${consultationReasonLabel(item.decision_reason_code)}`}
              </p>
              <button type="button" className="link-btn" aria-expanded={expanded}
                onClick={() => { setOpen(expanded ? null : item.id); choose("accept"); }}>
                {expanded ? "Hide" : "Review"}</button>
              {expanded && <div className="cx-preview">
                {payload.facts.length > 0 && <dl className="cx-payload">
                  {payload.facts.map((f) => <div key={f.key}><dt>{factLabel(f.key)}</dt><dd>{String(f.value)}</dd></div>)}
                </dl>}
                {payload.questions.length > 0 && <>
                  <p className="small"><b>Their questions</b></p>
                  <ul className="cx-questions">{payload.questions.map((q, i) => <li key={i}>{q}</li>)}</ul>
                </>}
                {payload.summary && <p className="small"><b>Summary:</b> {payload.summary}</p>}
                {(payload.files > 0 || payload.excerpts > 0) && <p className="muted small">
                  Shared with it: {payload.files} files, {payload.excerpts} excerpts.</p>}
                {item.state === "delivered" && <form className="cx-decide"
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
                  <button className="primary" disabled={busy}>{busy ? "Saving…" : `${DECISION_LABELS[decision]} request`}</button>
                </form>}
              </div>}
            </li>
          );
        })}
      </ul>}
    </section>
  );
}
