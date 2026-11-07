import { useState } from "react";
import type { FactView } from "../lib/api";

export function JurisdictionConfirmation({ candidates, onConfirm, onReject }: {
  candidates: FactView[];
  onConfirm: (fact: FactView) => Promise<void>;
  onReject: (fact: FactView) => Promise<void>;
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

  if (!candidates.length) return null;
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
