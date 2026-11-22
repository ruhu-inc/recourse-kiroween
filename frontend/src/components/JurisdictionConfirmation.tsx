import { useState } from "react";
import type { FactView } from "../lib/api";

export function JurisdictionConfirmation({
  candidates, onConfirm, onReject, agentName = "your agent", covered = [], onSuggest,
}: {
  candidates: FactView[];
  onConfirm: (fact: FactView) => Promise<void>;
  onReject: (fact: FactView) => Promise<void>;
  /** Shown when nothing has been proposed yet, so the person is never stuck. */
  agentName?: string;
  covered?: string[];
  onSuggest?: (text: string) => void;
}) {
  const [busy, setBusy] = useState(false);

  async function decide(fact: FactView, action: (fact: FactView) => Promise<void>) {
    setBusy(true);
    try {
      await action(fact);
    } finally {
      setBusy(false);
    }
  }

  // Nothing proposed yet (the person has not said where this is happening):
  // say what is needed and offer one-tap answers instead of a dead end.
  if (!candidates.length) {
    return <section className="jurisdiction-confirmation" aria-label="Where this is happening">
      <p><strong>Where is this happening?</strong> The law depends on the country or region.
        Tell {agentName} in your message, for example "This is in England", and you can
        confirm it here before contacting a lawyer.</p>
      {onSuggest && covered.length > 0 && <div className="fact-actions">
        {covered.map((place) => <button key={place} type="button" className="secondary"
          onClick={() => onSuggest(`This is happening in ${place}.`)}>
          {place}
        </button>)}
      </div>}
    </section>;
  }
  return <section className="jurisdiction-confirmation" aria-label="Confirm matter jurisdiction">
    <p>Which jurisdiction should I use for this matter? Please confirm what you told me.</p>
    {candidates.map((fact) => <div key={fact.id}>
      <p><strong>{fact.value}</strong></p>
      {fact.source_quote && <p className="muted">You wrote: “{fact.source_quote}”</p>}
      <div className="fact-actions">
        <button className="primary" disabled={busy}
          onClick={() => void decide(fact, onConfirm)}>
          Confirm jurisdiction
        </button>
        <button className="secondary" disabled={busy}
          onClick={() => void decide(fact, onReject)}>
          That is not the jurisdiction
        </button>
      </div>
    </div>)}
    <p className="muted">You can correct it later in Matter facts.</p>
  </section>;
}
