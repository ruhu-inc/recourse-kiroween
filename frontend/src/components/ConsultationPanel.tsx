import { friendlyError } from "../lib/errors";
import { useEffect, useRef, useState } from "react";
import { CalendarCheck } from "lucide-react";
import {
  api,
  ApiError,
  type ConsultationApproveResponse,
  type ConsultationPackageCreateRequest,
  type ConsultationPackagePreviewRequest,
  type ConsultationPackagePreviewResponse,
  type ConsultationPackageSummary,
  type FactView,
  type SubstantiveConsentCreateRequest,
  type SubstantiveConsentPreviewRequest,
  type SubstantiveConsentPreviewResponse,
  type SubstantiveConsentRecord,
} from "../lib/api";
import { factLabel } from "../lib/factLabels";
import { useToast } from "./Toast";
import { EmptyState } from "./EmptyState";
import "../styles/ux-consultation.css";

export interface ConsultationPanelApi {
  previewConsultationPackage: (
    matterId: string, body: ConsultationPackagePreviewRequest,
  ) => Promise<ConsultationPackagePreviewResponse>;
  createConsultationPackage: (
    matterId: string, body: ConsultationPackageCreateRequest,
  ) => Promise<ConsultationPackageSummary>;
  approveConsultationPackage: (
    packageId: string, body: { expected_package_hash: string; operation_id: string },
  ) => Promise<ConsultationApproveResponse>;
  withdrawConsultationPackage: (
    packageId: string, body: { operation_id: string; reason_code?: string },
  ) => Promise<{ id: string; state: string; revision: number }>;
  listMatterConsultations: (matterId: string) => Promise<{ consultations: ConsultationPackageSummary[] }>;
  previewSubstantiveConsent: (matterId: string, body: SubstantiveConsentPreviewRequest) => Promise<SubstantiveConsentPreviewResponse>;
  createSubstantiveConsent: (matterId: string, body: SubstantiveConsentCreateRequest) => Promise<SubstantiveConsentRecord>;
}

export interface ConsultationPanelProps {
  matterId: string;
  recipient: { agent_id: string; display_name: string };
  confirmedFacts: FactView[];
  // The purpose the firm cleared; the request must use the same one.
  purpose?: string | null;
  client?: ConsultationPanelApi;
}

// Package states in the client's words. Accepting is never a booking.
export const CONSULTATION_STATE_LABELS: Record<string, string> = {
  draft: "Ready for your approval",
  approved: "Approved, sending",
  delivered: "Delivered",
  accepted_request: "They can offer a consultation",
  declined_request: "They declined",
  info_requested: "They asked for more information",
  withdrawn: "Withdrawn",
  invalidated: "No longer valid: your facts changed",
  expired: "Expired",
};

export const CONSULTATION_REASON_LABELS: Record<string, string> = {
  available_for_consultation: "Available for a consultation",
  outside_practice_area: "Outside their area of practice",
  capacity_unavailable: "No capacity at the moment",
  need_additional_facts: "They need more facts",
  need_document_clarification: "They need a document clarified",
  cannot_assist: "They cannot help with this",
  client_declined: "You declined",
  client_withdrawn: "You withdrew it",
  facts_changed: "Your facts changed",
};

const GATE_REASON_LABELS: Record<string, string> = {
  screening_missing: "No conflict check has been done with this lawyer yet.",
  screening_not_cleared: "The conflict check has not cleared yet.",
  screening_expired: "The conflict check has expired.",
  screening_consent_revoked: "You withdrew your permission to share with this lawyer.",
  screening_package_invalid: "The conflict check no longer matches this matter.",
  screening_package_stale: "The conflict check was made before your facts changed.",
  clearance_purpose_mismatch: "The conflict check cleared a different purpose.",
  clearance_field_class_exceeded: "This shares more than the conflict check cleared.",
  clearance_files_disallowed: "The conflict check does not allow files.",
  substantive_consent_missing_or_narrower: "You haven't allowed these facts to go to them yet.",
};
const CONSENT_ONLY = "substantive_consent_missing_or_narrower";

const TERMINAL = new Set(["accepted_request", "declined_request", "info_requested", "withdrawn", "invalidated", "expired"]);
const MAX_QUESTIONS = 20;

export const consultationStateLabel = (state: string) =>
  CONSULTATION_STATE_LABELS[state] ?? state.replaceAll("_", " ");
export const consultationReasonLabel = (code: string) =>
  CONSULTATION_REASON_LABELS[code] ?? code.replaceAll("_", " ");
const gateReasonLabel = (code: string) => GATE_REASON_LABELS[code] ?? code.replaceAll("_", " ");

// Turns a refused consultation call into a plain sentence. The server's
// messages are fixed per code (backend/app/api/consultations.py).
export function consultationErrorText(e: unknown): string {
  if (e instanceof ApiError || (typeof e === "object" && e !== null && "status" in e)) {
    const { status, message } = e as { status: number; message: string };
    if (status === 409 && /Confirmed facts changed|expired/i.test(message)) {
      return "Nothing was sent. Your confirmed facts changed or the request expired. Preview it again.";
    }
    if (status === 409 && /screening or consent/i.test(message)) {
      return "Nothing was sent. This lawyer needs a cleared conflict check and your permission to share first.";
    }
    if (status === 409) {
      return "Nothing was sent. The request changed since you opened it. Reload and try again.";
    }
    if (status === 422) return "Nothing was sent. The request is not valid; check what you chose.";
    if (status === 404) return "Nothing was sent. This matter or request is no longer available.";
  }
  return `Nothing was sent. ${friendlyError(e)}`;
}

// Pill tone by meaning for the person who asked: done, needs them, in flight, or closed.
function statePillClass(state: string): string {
  if (state === "accepted_request") return "pill pill--success";
  if (state === "declined_request" || state === "invalidated") return "pill pill--danger";
  if (state === "draft" || state === "info_requested") return "pill pill--warning";
  if (state === "approved" || state === "delivered") return "pill pill--info";
  return "pill";
}

const isTerminal = (c: ConsultationPackageSummary) => c.is_terminal ?? TERMINAL.has(c.state);

// Asking a lawyer's agent whether they can offer a consultation, on one matter.
// The client picks exactly which confirmed facts go, sees the exact package,
// saves it, then approves it before anything is sent.
export function ConsultationPanel({ matterId, recipient, confirmedFacts, purpose = null, client = api }: ConsultationPanelProps) {
  const notify = useToast();
  const [items, setItems] = useState<ConsultationPackageSummary[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [composing, setComposing] = useState(false);
  const [keys, setKeys] = useState<Set<string>>(new Set());
  const [questions, setQuestions] = useState("");
  const [summary, setSummary] = useState("");
  const [preview, setPreview] = useState<ConsultationPackagePreviewResponse | null>(null);
  const live = useRef(true);
  // One id per request the person is preparing, so a retried save never makes two.
  const requestId = useRef<string | null>(null);

  async function load() {
    const { consultations } = await client.listMatterConsultations(matterId);
    if (live.current) setItems(consultations.filter((c) => c.recipient_agent_id === recipient.agent_id));
  }
  useEffect(() => {
    live.current = true;
    load().catch((e) => live.current && setError(consultationErrorText(e).replace(/^Nothing was sent\. /, "")));
    return () => { live.current = false; };
  }, [matterId, recipient.agent_id]);

  const questionList = questions.split("\n").map((q) => q.trim()).filter(Boolean);
  const body = (): ConsultationPackagePreviewRequest => ({
    recipient_agent_id: recipient.agent_id,
    purpose: purpose || "consultation_request",
    fields: ["facts"],
    fact_keys: Array.from(keys),
    open_questions: questionList,
    summary: summary.trim() || null,
  });

  function resetForm() {
    setComposing(false); setKeys(new Set()); setQuestions(""); setSummary(""); setPreview(null);
    requestId.current = null;
  }

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setError("");
    try { await action(); }
    catch (e) { if (live.current) setError(consultationErrorText(e)); }
    finally { if (live.current) setBusy(false); }
  }

  const doPreview = () => run(async () => {
    const pv = await client.previewConsultationPackage(matterId, body());
    if (live.current) setPreview(pv);
  });

  // The person's permission for exactly these facts, given where they chose them.
  const allow = () => run(async () => {
    if (!preview) return;
    const b = body();
    const consent: SubstantiveConsentPreviewRequest = {
      recipient_agent_id: recipient.agent_id, purpose: b.purpose ?? "consultation_request", permitted_fields: b.fields ?? ["facts"],
      fact_keys: preview.included_fact_keys, file_ids: preview.included_file_ids, excerpt_ids: [], valid_days: 30,
    };
    const pv = await client.previewSubstantiveConsent(matterId, consent);
    await client.createSubstantiveConsent(matterId, {
      ...consent, screening_id: pv.screening_id, screening_revision: pv.screening_revision,
      package_hash: pv.package_hash, package_revision: pv.package_revision,
    });
    const again = await client.previewConsultationPackage(matterId, b);
    if (live.current) setPreview(again);
  });

  const save = () => run(async () => {
    if (!preview?.gate_allowed) return;
    requestId.current ??= crypto.randomUUID();
    await client.createConsultationPackage(matterId, { ...body(), client_request_id: requestId.current });
    if (!live.current) return;
    resetForm();
    notify({ tone: "info", message: "Request saved. Approve it to send it." });
    await load();
  });

  const approve = (item: ConsultationPackageSummary) => run(async () => {
    await client.approveConsultationPackage(item.id, {
      expected_package_hash: item.package_hash, operation_id: crypto.randomUUID(),
    });
    notify({ tone: "success", message: `Consultation request sent to ${recipient.display_name}.` });
    await load();
  });

  const withdraw = (item: ConsultationPackageSummary) => run(async () => {
    await client.withdrawConsultationPackage(item.id, { operation_id: crypto.randomUUID(), reason_code: "client_withdrawn" });
    notify({ tone: "info", message: "Consultation request withdrawn." });
    await load();
  });

  function toggleKey(key: string) {
    setPreview(null);
    setKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key); else next.add(key);
      return next;
    });
  }

  const tooManyQuestions = questionList.length > MAX_QUESTIONS;
  const canPreview = keys.size > 0 && !tooManyQuestions && summary.length <= 2000;

  return (
    <section className="cx-panel" aria-label={`Consultation with ${recipient.display_name}`}>
      <div className="cx-head">
        <h3><CalendarCheck size={16} aria-hidden="true" /> Ask about a consultation</h3>
        {!composing && <button type="button" className="secondary" disabled={busy}
          onClick={() => { resetForm(); setComposing(true); }}>New request</button>}
      </div>
      <p className="muted small">
        {recipient.display_name} can say whether they could offer a consultation. Their answer is not a booking
        and does not make them your lawyer; you arrange that with them directly.
      </p>
      {error && <p className="error" role="alert">{error}</p>}

      {items === null && !error && <p className="muted small" role="status">Loading requests…</p>}
      {items && items.length === 0 && !composing && (
        <EmptyState title="No consultation requests yet">
          Prepare one to ask {recipient.display_name} whether they can help.
        </EmptyState>
      )}
      {items && items.length > 0 && <ul className="cx-list">
        {items.map((item) => (
          <li key={item.id} className="cx-item">
            <div className="cx-item-head">
              <span className={statePillClass(item.state)}>{consultationStateLabel(item.state)}</span>
              <span className="muted small">
                {item.included_fact_keys.length} {item.included_fact_keys.length === 1 ? "fact" : "facts"}
                {item.included_file_ids.length > 0 && ` · ${item.included_file_ids.length} files`}
                {item.included_excerpt_ids.length > 0 && ` · ${item.included_excerpt_ids.length} excerpts`}
              </span>
            </div>
            {item.decision_reason_code && <p className="small">{consultationReasonLabel(item.decision_reason_code)}</p>}
            {item.state === "accepted_request" && <p className="muted small">
              This is not a booking or an engagement. Contact {recipient.display_name} to arrange it.</p>}
            {!isTerminal(item) && <div className="builder-actions">
              {item.state === "draft" && <button type="button" className="primary" disabled={busy}
                onClick={() => approve(item)}>Approve and send</button>}
              <button type="button" className="secondary danger" disabled={busy}
                onClick={() => withdraw(item)}>Withdraw</button>
            </div>}
          </li>
        ))}
      </ul>}

      {composing && <form className="cx-form" onSubmit={(e) => { e.preventDefault(); if (canPreview) void doPreview(); }}>
        <fieldset disabled={busy}>
          <legend>Facts to share</legend>
          <p className="muted small">Only the facts you tick are sent. Tick at least one; nothing is ticked for you.</p>
          {confirmedFacts.length === 0 && <p className="muted small">Confirm facts on this matter first.</p>}
          {confirmedFacts.map((f) => (
            <label key={f.key} className="team-permission">
              <input type="checkbox" checked={keys.has(f.key)} onChange={() => toggleKey(f.key)} />
              {factLabel(f.key)}: <span className="muted">{f.value}</span>
            </label>
          ))}
        </fieldset>
        <label className="field-label">Questions for them (one per line, up to {MAX_QUESTIONS})
          <textarea value={questions} rows={3} disabled={busy}
            onChange={(e) => { setQuestions(e.target.value); setPreview(null); }} />
        </label>
        {tooManyQuestions && <p className="error small">Keep it to {MAX_QUESTIONS} questions.</p>}
        <label className="field-label">Short summary (optional)
          <textarea value={summary} rows={3} maxLength={2000} disabled={busy}
            onChange={(e) => { setSummary(e.target.value); setPreview(null); }} />
        </label>
        {!preview && <div className="builder-actions">
          <button className="primary" disabled={busy || !canPreview}>Preview what will be sent</button>
          <button type="button" className="secondary" disabled={busy} onClick={resetForm}>Cancel</button>
        </div>}
      </form>}

      {composing && preview && <div className="cx-preview" role="region" aria-label="Consultation request preview">
        <h4>Exactly what {preview.recipient_display_name || recipient.display_name} would receive</h4>
        <dl className="cx-payload">
          {preview.payload.facts.map((f) => (
            <div key={f.key}><dt>{factLabel(f.key)}</dt><dd>{f.value}</dd></div>
          ))}
        </dl>
        {preview.payload.open_questions.length > 0 && <>
          <p className="small"><b>Your questions</b></p>
          <ul className="cx-questions">{preview.payload.open_questions.map((q, i) => <li key={i}>{q}</li>)}</ul>
        </>}
        {preview.payload.summary && <p className="small"><b>Summary:</b> {preview.payload.summary}</p>}
        {!preview.gate_allowed && (preview.gate_reasons.length === 1 && preview.gate_reasons[0] === CONSENT_ONLY ? (
          <div className="cx-gate" role="region" aria-label="Allow sharing">
            <p>{recipient.display_name} has cleared your conflict check. Allow them to receive the facts above for
              this request? Nothing else is shared, and you can still withdraw.</p>
            <button type="button" className="primary" disabled={busy} onClick={() => void allow()}>
              Allow These Facts</button>
          </div>
        ) : <div className="cx-gate" role="alert">
          <p>This can't be sent yet.</p>
          {preview.gate_reasons.length > 0 && <ul>{preview.gate_reasons.map((r) => <li key={r}>{gateReasonLabel(r)}</li>)}</ul>}
          <p className="muted small">The conflict check is step 1 above.</p>
        </div>)}
        <div className="builder-actions">
          <button type="button" className="primary" disabled={busy || !preview.gate_allowed} onClick={() => void save()}>
            Save request</button>
          <button type="button" className="secondary" disabled={busy} onClick={() => setPreview(null)}>Change it</button>
        </div>
        <p className="muted small">Saving sends nothing. You approve it next.</p>
      </div>}
    </section>
  );
}
