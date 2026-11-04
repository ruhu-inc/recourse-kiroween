// The disclosure preview: before any mandate is granted or message sent, the
// user sees EXACTLY what will be shared and confirms it. The user also types
// the exact question to ask and (optionally) edits the purpose; both become
// part of the previewed, hashed package so they consent to exactly what is
// sent. Facts are opt-in (nothing pre-ticked); candidate/unconfirmed facts
// never reach this screen because the server only ever puts confirmed facts in
// the package.
import type { MandatePreview } from "../lib/api";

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
  const canConfirm = question.trim().length > 0 && !busy;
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
            <div className="disclosure-recipient-name">
              {r.display_name}{" "}
              <span className={r.verified ? "badge verified" : "badge"}>
                {r.verified ? "verified" : "unverified"}
              </span>
            </div>
            <div className="muted">AI agent for {r.owner_display_name}</div>
            <div className="muted">
              {r.jurisdictions.join(", ") || "no listed jurisdiction"} ·{" "}
              {r.practice_areas.join(", ") || "no listed practice area"}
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
              <span className="fact-key">{f.key}</span>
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
