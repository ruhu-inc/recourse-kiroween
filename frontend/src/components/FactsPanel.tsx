// Matter facts: confirmed facts (correctable) and candidate facts the agent
// proposed from the conversation (confirm / reject). A candidate shows the exact
// quote it was drawn from so the user can judge it, and is never shared until
// confirmed. A correction sends the fact version it was based on (If-Match); a
// conflict is reported by the parent, which refetches the latest facts.
import { useState } from "react";
import type { FactView } from "../lib/api";

export function FactsPanel({
  confirmed,
  candidates,
  notice,
  onConfirm,
  onReject,
  onCorrect,
}: {
  confirmed: FactView[];
  candidates: FactView[];
  notice: string | null;
  onConfirm: (fact: FactView) => Promise<void>;
  onReject: (fact: FactView) => Promise<void>;
  onCorrect: (fact: FactView, newValue: string) => Promise<void>;
}) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  async function run(id: string, action: () => Promise<void>) {
    setBusyId(id);
    try {
      await action();
    } catch {
      // The parent already surfaced the error or conflict notice.
    } finally {
      setBusyId(null);
    }
  }

  return (
    <aside className="facts-panel">
      <div className="panel-title">Matter facts</div>
      {notice && <p className="fact-notice">{notice}</p>}
      {confirmed.length === 0 && <p className="muted">No confirmed facts yet.</p>}
      {confirmed.map((f) => (
        <div key={f.id} className="fact">
          <span className="fact-key">{f.key}</span>
          {editingId === f.id ? (
            <>
              <input
                className="disclosure-input"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                aria-label={`New value for ${f.key}`}
              />
              <div className="fact-actions">
                <button
                  className="primary"
                  disabled={busyId === f.id || !draft.trim() || draft.trim() === f.value}
                  onClick={() =>
                    run(f.id, async () => {
                      await onCorrect(f, draft.trim());
                      setEditingId(null);
                    }).finally(() => setEditingId(null))
                  }
                >
                  Save correction
                </button>
                <button className="secondary" onClick={() => setEditingId(null)}>
                  Cancel
                </button>
              </div>
            </>
          ) : (
            <>
              <span className="fact-value">{f.value}</span>
              <div className="fact-actions">
                <button
                  className="link-btn"
                  onClick={() => {
                    setEditingId(f.id);
                    setDraft(f.value);
                  }}
                >
                  Correct
                </button>
              </div>
            </>
          )}
        </div>
      ))}
      {candidates.length > 0 && (
        <>
          <div className="panel-subtitle">Awaiting your confirmation</div>
          <p className="muted">
            Proposed from what you wrote. Not used or shared until you confirm.
          </p>
          {candidates.map((f) => (
            <div key={f.id} className="fact candidate">
              <span className="fact-key">
                {f.key}
                {!f.controlled_key && (
                  <span className="badge" title="Not a standard field name">
                    custom
                  </span>
                )}
              </span>
              <span className="fact-value">{f.value}</span>
              {f.source_quote && (
                <span className="fact-quote">&ldquo;{f.source_quote}&rdquo;</span>
              )}
              <div className="fact-actions">
                <button
                  className="primary"
                  disabled={busyId === f.id}
                  onClick={() => run(f.id, () => onConfirm(f))}
                >
                  Confirm
                </button>
                <button
                  className="secondary"
                  disabled={busyId === f.id}
                  onClick={() => run(f.id, () => onReject(f))}
                >
                  Reject
                </button>
              </div>
            </div>
          ))}
        </>
      )}
    </aside>
  );
}
