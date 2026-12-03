import { useState } from "react";
import { useT } from "../i18n/i18n";
import type { FactView } from "../lib/api";
import { stateSuggestion } from "../lib/factCheck";

export function JurisdictionConfirmation({
  candidates, onConfirm, onReject, onCorrect, agentName, covered = [], onSuggest,
}: {
  candidates: FactView[];
  onConfirm: (fact: FactView) => Promise<void>;
  onReject: (fact: FactView) => Promise<void>;
  /** Saves a more exact place ("Lagos State, Nigeria") in place of the suggestion. */
  onCorrect?: (fact: FactView, value: string) => Promise<void>;
  /** Shown when nothing has been proposed yet, so the person is never stuck. */
  agentName?: string;
  covered?: string[];
  onSuggest?: (text: string) => void;
}) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const agent = agentName ?? t("chat.yourAgent").toLowerCase();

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
    return <section className="jurisdiction-confirmation" aria-label={t("matters.whereAria")}>
      <p><strong>{t("matters.whereTitle")}</strong> {t("matters.whereBody", { agent })}</p>
      {onSuggest && covered.length > 0 && <div className="fact-actions">
        {covered.map((place) => <button key={place} type="button" className="secondary"
          onClick={() => onSuggest(t("matters.whereExample", { place }))}>
          {place}
        </button>)}
      </div>}
    </section>;
  }
  return <section className="jurisdiction-confirmation" aria-label={t("matters.jurisdictionAria")}>
    <p>{t("matters.jurisdictionPrompt")}</p>
    {candidates.map((fact) => {
      // Where the law differs by state, offer the state the person named.
      const state = onCorrect ? stateSuggestion(fact) : null;
      return <div key={fact.id}>
      <p><strong dir="auto">{fact.value}</strong></p>
      {fact.source_quote && <p className="muted" dir="auto">{t("matters.youWrote", { quote: fact.source_quote })}</p>}
      <div className="fact-actions">
        {state && onCorrect && <button className="primary" disabled={busy}
          onClick={() => void decide(fact, (f) => onCorrect(f, state))}>
          {state}
        </button>}
        <button className="primary" disabled={busy}
          onClick={() => void decide(fact, onConfirm)}>
          {t("matters.confirmJurisdiction")}
        </button>
        <button className="secondary" disabled={busy}
          onClick={() => void decide(fact, onReject)}>
          {t("matters.notJurisdiction")}
        </button>
      </div>
    </div>;
    })}
    <p className="muted">{t("matters.correctLater")}</p>
  </section>;
}
