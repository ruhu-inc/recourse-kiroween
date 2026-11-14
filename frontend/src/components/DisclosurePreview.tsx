// The disclosure preview: before any mandate is granted or message sent, the
// user sees EXACTLY what will be shared and confirms it. The user also types
// the exact question to ask and (optionally) edits the purpose; both become
// part of the previewed, hashed package so they consent to exactly what is
// sent. Facts are opt-in (nothing pre-ticked); candidate/unconfirmed facts
// never reach this screen because the server only ever puts confirmed facts in
// the package.
import type { MandatePreview } from "../lib/api";
import { factLabel } from "../lib/factLabels";
import { Avatar } from "./Avatar";
import { AgentDomains } from "./HandleField";

export function DisclosurePreview({
  preview,
  goal,
  question,
  onGoalChange,
  onQuestionChange,
  sharedKeys,
  onToggleFact,
  onConfirm,
  onCancel,
  busy,
}: {
  preview: MandatePreview;
  goal: string;
  question: string;
  onGoalChange: (value: string) => void;
  onQuestionChange: (value: string) => void;
  sharedKeys: Set<string>;
  onToggleFact: (key: string) => void;
  onConfirm: () => void;
  onCancel: () => void;
  busy: boolean;
}) {
  const budgetsAvailable = Number.isSafeInteger(preview.max_tokens) && preview.max_tokens >= 0
    && Number.isSafeInteger(preview.max_model_calls) && preview.max_model_calls >= 0
    && Number.isSafeInteger(preview.max_cost_usd_nanos) && preview.max_cost_usd_nanos >= 0;
  const canConfirm = question.trim().length > 0 && budgetsAvailable && !busy;
  return (
    <div className="disclosure">
      <div className="disclosure-head">
        <h2>Review what you'll share</h2>
        <p className="muted">
          Nothing is sent until you confirm. You choose which confirmed facts to
          include — none are shared by default. The question below is exactly
          what will be asked.
        </p>
      </div>
      <section className="disclosure-block">
        <div className="disclosure-label">Recipients</div>
        {preview.recipients.map((r) => (
          <div key={r.agent_id} className="disclosure-recipient">
            <Avatar kind="agent" name={r.display_name} seed={r.agent_id} size="md" />
            <div className="disclosure-recipient-text">
            <div className="disclosure-recipient-name">
              {r.display_name}{" "}
              <span className={r.verified ? "badge verified" : "badge"}>
                {r.verified ? "verified" : "unverified"}
              </span>
            </div>
            {r.handle && <div className="disclosure-recipient-handle">@{r.handle} <AgentDomains firmHandle={r.firm_handle} domains={r.domains} /></div>}
            <div className="muted">AI agent for {r.owner_display_name}</div>
            <div className="muted">
              {r.jurisdictions.join(", ") || "no listed jurisdiction"} ·{" "}
              {r.practice_areas.join(", ") || "no listed practice area"}
            </div>
            </div>
          </div>
        ))}
      </section>
      <section className="disclosure-block">
        <div className="disclosure-label">Purpose</div>
        <input
          className="disclosure-input"
          value={goal}
          onChange={(e) => onGoalChange(e.target.value)}
          placeholder="Why you're contacting them"
        />
      </section>
      <section className="disclosure-block">
        <div className="disclosure-label">Your question</div>
        <textarea
          className="disclosure-input disclosure-question"
          value={question}
          onChange={(e) => onQuestionChange(e.target.value)}
          placeholder="Type the exact question to ask the professional"
          rows={3}
        />
        {question.trim().length === 0 && (
          <p className="muted">A question is required before you can send.</p>
        )}
      </section>
      <section className="disclosure-block">
        <div className="disclosure-label">Request</div>
        <div>
          Message type: {preview.message_types.join(", ")} · up to{" "}
          {preview.max_messages} message(s)
        </div>
        <div className="muted">
          Jurisdiction (from your matter): {preview.jurisdiction}
        </div>
        {budgetsAvailable ? <div className="muted">
          Model budget: up to {preview.max_model_calls.toLocaleString()} model call(s),{" "}
          {preview.max_tokens.toLocaleString()} tokens and{" "}
          {(preview.max_cost_usd_nanos / 1_000_000_000).toLocaleString(undefined, {
            style: "currency", currency: "USD", maximumFractionDigits: 9,
          })}{" "}
          of model usage at the approved rate ceiling. This is a usage limit,
          not a payment or a quote for legal services.
          {" "}Call limits count attempts, including requests without a recovered reply.
        </div> : <p role="alert">
          Model limits couldn’t be loaded. Reload and review them before sending.
        </p>}
      </section>
      <section className="disclosure-block">
        <div className="disclosure-label">Confirmed facts to share</div>
        {preview.shared_facts.length === 0 ? (
          <p className="muted">
            No confirmed facts available to share. The professional will only see
            your purpose and jurisdiction.
          </p>
        ) : (
          preview.shared_facts.map((f) => (
            <label key={f.key} className="disclosure-fact">
              <input
                type="checkbox"
                checked={sharedKeys.has(f.key)}
                onChange={() => onToggleFact(f.key)}
              />
              <span className="fact-key">{factLabel(f.key)}</span>
              <span className="fact-value">{f.value}</span>
            </label>
          ))
        )}
      </section>
      <div className="disclosure-actions">
        <button className="secondary" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
        <button className="primary" onClick={onConfirm} disabled={!canConfirm}>
          {busy ? "Sending…" : "Confirm and send"}
        </button>
      </div>
    </div>
  );
}
