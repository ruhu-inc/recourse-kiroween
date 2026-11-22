// The disclosure preview: before any mandate is granted or message sent, the
// user sees EXACTLY what will be shared and confirms it. The user also types
// the exact question to ask and (optionally) edits the purpose; both become
// part of the previewed, hashed package so they consent to exactly what is
// sent. Facts are strictly opt-in (nothing pre-ticked); candidate/unconfirmed
// facts are kept private and cannot be shared until confirmed.
import { titleCase } from "../lib/titleCase";
import type { MandatePreview } from "../lib/api";
import { factLabel } from "../lib/factLabels";
import { Avatar } from "./Avatar";
import { AgentDomains } from "./HandleField";

if (typeof document !== "undefined") {
  void import("../styles/ux-cards.css").catch(() => {});
}

export interface PrivateCandidateFact {
  key: string;
  value: string;
}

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
  candidateFacts = [],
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
  candidateFacts?: PrivateCandidateFact[];
}) {
  const budgetsAvailable =
    Number.isSafeInteger(preview.max_tokens) &&
    preview.max_tokens >= 0 &&
    Number.isSafeInteger(preview.max_model_calls) &&
    preview.max_model_calls >= 0 &&
    Number.isSafeInteger(preview.max_cost_usd_nanos) &&
    preview.max_cost_usd_nanos >= 0;
  const canConfirm = question.trim().length > 0 && budgetsAvailable && !busy;

  const selectedCount = preview.shared_facts.filter((f) => sharedKeys.has(f.key)).length;
  const unselectedFacts = preview.shared_facts.filter((f) => !sharedKeys.has(f.key));

  return (
    <div className="disclosure">
      <div className="disclosure-head">
        <h2>Review what you&apos;ll share</h2>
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
              {r.handle && (
                <div className="disclosure-recipient-handle">
                  @{r.handle}{" "}
                  <AgentDomains firmHandle={r.firm_handle} domains={r.domains} />
                </div>
              )}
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
          aria-label="Purpose"
          value={goal}
          onChange={(e) => onGoalChange(e.target.value)}
          placeholder="Why you're contacting them"
        />
      </section>
      <section className="disclosure-block">
        <div className="disclosure-label">Your Question</div>
        <textarea
          className="disclosure-input disclosure-question"
          aria-label="Your question"
          value={question}
          onChange={(e) => onQuestionChange(e.target.value)}
          placeholder="Type the exact question to ask the professional"
          rows={3}
        />
        {question.trim().length === 0 && (
          <p className="muted">A question is required before you can send.</p>
        )}
      </section>
      <section className="disclosure-block" aria-label="Disclosure boundary diff">
        <div className="disclosure-label">Confirmed Facts to Share</div>
        <div className="disclosure-diff-grid">
          <div
            className="disclosure-diff-col disclosure-diff-col-shared"
            data-column="shared"
          >
            <div className="disclosure-diff-head">
              <span className="disclosure-diff-title">Shared with firm</span>
              <span className="ux-badge ux-badge-shared">
                {selectedCount} selected
              </span>
            </div>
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
                  <span className="fact-key">{titleCase(factLabel(f.key))}</span>
                  <span className="fact-value">{f.value}</span>
                </label>
              ))
            )}
          </div>

          <div
            className="disclosure-diff-col disclosure-diff-col-private"
            data-column="private"
          >
            <div className="disclosure-diff-head">
              <span className="disclosure-diff-title">Kept private in vault</span>
              <span className="ux-badge ux-badge-redacted">Redacted</span>
            </div>

            {unselectedFacts.length === 0 && candidateFacts.length === 0 ? (
              <p className="muted">
                All listed confirmed facts are currently selected for sharing.
                Uncheck any fact on the left to keep it private.
              </p>
            ) : (
              <div
                className="disclosure-private-list"
                // Reserve room for every row, so ticking a fact never shrinks the
                // panel and moves what is under the pointer.
                style={{ "--rows": preview.shared_facts.length + candidateFacts.length } as React.CSSProperties}
              >
                {unselectedFacts.map((f) => (
                  <div key={`priv-${f.key}`} className="disclosure-private-row">
                    <div className="disclosure-private-row-meta">
                      <span className="fact-key">{titleCase(factLabel(f.key))}</span>
                      <span className="disclosure-private-row-value">
                        Not selected · stays in your vault
                      </span>
                    </div>
                    <span className="ux-badge">Excluded</span>
                  </div>
                ))}
                {candidateFacts.map((f) => (
                  <div key={`cand-${f.key}`} className="disclosure-private-row">
                    <div className="disclosure-private-row-meta">
                      <span className="fact-key">{titleCase(factLabel(f.key))}</span>
                      <span className="disclosure-private-row-value">
                        Unconfirmed · private and unshareable
                      </span>
                    </div>
                    <span className="ux-badge ux-badge-candidate">Unconfirmed</span>
                  </div>
                ))}
              </div>
            )}

            <div className="disclosure-privacy-notice" role="note">
              Privacy boundary: excluded and unconfirmed facts stay in your private
              vault and are refused by the server.
            </div>
          </div>
        </div>
      </section>

      <section className="disclosure-block">
        <div className="disclosure-label">What Happens When You Confirm</div>
        <ul className="disclosure-plain">
          <li>
            Your agent asks your question to{" "}
            {preview.recipients.length === 1
              ? preview.recipients[0].display_name
              : `${preview.recipients.length} professionals`}
            , in at most {preview.max_messages}{" "}
            {preview.max_messages === 1 ? "message" : "messages"}.
          </li>
          <li>They see the jurisdiction ({preview.jurisdiction}) and only the facts you tick.</li>
          {budgetsAvailable && (
            <li>
              The AI work for this request is capped at{" "}
              {(preview.max_cost_usd_nanos / 1_000_000_000).toLocaleString(undefined, {
                style: "currency",
                currency: "USD",
                maximumFractionDigits: 2,
              })}
              . This is a usage limit, not a payment or a quote for legal services.
            </li>
          )}
        </ul>
        {!budgetsAvailable && (
          <p role="alert">
            Model limits couldn’t be loaded. Reload and review them before sending.
          </p>
        )}
        <details className="tech-details">
          <summary>Technical details</summary>
          <dl>
            <dt>Message type</dt>
            <dd>{preview.message_types.join(", ")}</dd>
            {preview.preview_hash && (<>
              <dt>Package hash</dt>
              <dd>{preview.preview_hash}</dd>
            </>)}
            {budgetsAvailable && (<>
              <dt>Model budget:</dt>
              <dd>
                up to {preview.max_model_calls.toLocaleString()} model call(s),{" "}
                {preview.max_tokens.toLocaleString()} tokens,{" "}
                {(preview.max_cost_usd_nanos / 1_000_000_000).toLocaleString(undefined, {
                  style: "currency",
                  currency: "USD",
                  maximumFractionDigits: 9,
                })}{" "}
                at the approved rate ceiling. Call limits count attempts, including
                requests without a recovered reply.
              </dd>
            </>)}
          </dl>
        </details>
      </section>

      <div className="disclosure-actions">
        {/* The decision in one line, beside the button that makes it. */}
        <p className="disclosure-summary" aria-live="polite">
          {preview.recipients.length === 1
            ? `To ${preview.recipients[0].display_name}: `
            : `To ${preview.recipients.length} professionals: `}
          your question
          {selectedCount === 0
            ? " and the jurisdiction only."
            : `, the jurisdiction and ${selectedCount} ${selectedCount === 1 ? "fact" : "facts"}.`}
        </p>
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
