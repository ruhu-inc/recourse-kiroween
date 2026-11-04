// The disclosure preview: before any mandate is granted or message sent, the
// user sees EXACTLY what will be shared and confirms it. Facts are opt-in
// (nothing pre-ticked); candidate/unconfirmed facts never reach this screen
// because the server only ever puts confirmed facts in the package.
import type { MandatePreview } from "../lib/api";

export function DisclosurePreview({
  preview,
  sharedKeys,
  onToggleFact,
  onConfirm,
  onCancel,
  busy,
}: {
  preview: MandatePreview;
  sharedKeys: Set<string>;
  onToggleFact: (key: string) => void;
  onConfirm: () => void;
  onCancel: () => void;
  busy: boolean;
}) {
  return (
    <div className="disclosure">
      <div className="disclosure-head">
        <h2>Review what you'll share</h2>
        <p className="muted">
          Nothing is sent until you confirm. You choose which confirmed facts to
          include — none are shared by default.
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
        <div>{preview.goal}</div>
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
        <button className="primary" onClick={onConfirm} disabled={busy}>
          {busy ? "Sending…" : "Confirm and send"}
        </button>
      </div>
    </div>
  );
}
