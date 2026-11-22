// Above the message box: the details your agent noted from what you wrote,
// asked one at a time ("Is this right?") instead of waiting in the Inspector.
// Each answer uses the same confirm/reject actions as Matter facts; "Not sure
// yet" leaves the detail pending there. Number keys pick an option and
// Ctrl/⌘+Enter continues. Nothing is used or shared until you confirm.
import { titleCase } from "../lib/titleCase";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { X } from "lucide-react";
import type { FactView } from "../lib/api";
import { factLabel } from "../lib/factLabels";

type Choice = "confirm" | "reject" | "skip";

const SHORTCUT = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform ?? "")
  ? "⌘↵" : "Ctrl ↵";

function optionsFor(fact: FactView, agentName: string): { id: Choice; label: string; detail: string }[] {
  const place = fact.key === "jurisdiction";
  return [
    { id: "confirm", label: "Yes, that's right",
      detail: place ? `${agentName} will use this law for the matter.` : `${agentName} can use it for this matter.` },
    { id: "reject", label: place ? "No, that's not where this is happening" : "No, that's wrong",
      detail: `It won't be used or shared. Tell ${agentName} the right detail in your message.` },
    { id: "skip", label: "Not sure yet",
      detail: "Leave it for now. It stays in the Inspector under Facts." },
  ];
}

export function FactCheckCard({ facts, agentName, onConfirm, onReject }: {
  facts: FactView[];
  agentName: string;
  onConfirm: (fact: FactView) => Promise<void>;
  onReject: (fact: FactView) => Promise<void>;
}) {
  const [skipped, setSkipped] = useState<Set<string>>(() => new Set());
  // Every detail this card has shown, so progress counts the answered ones
  // after they leave the list (a detail leaves only once its answer is saved).
  const [seen, setSeen] = useState<Set<string>>(() => new Set(facts.map((f) => f.id)));
  const [choice, setChoice] = useState<Choice | null>(null);
  const [busy, setBusy] = useState(false);
  const [hidden, setHidden] = useState(false);
  const group = useRef<HTMLDivElement | null>(null);
  // After an answer, keep the keyboard in the card on the next question.
  const refocus = useRef(false);

  // Where this is happening comes first: everything else depends on it.
  const queue = facts
    .filter((f) => !skipped.has(f.id))
    .sort((a, b) => Number(b.key === "jurisdiction") - Number(a.key === "jurisdiction"));
  const fact = queue[0];
  const present = new Set(facts.map((f) => f.id));
  const total = facts.length + Array.from(seen).filter((id) => !present.has(id)).length;
  const position = total - queue.length + 1;

  useEffect(() => {
    if (facts.some((f) => !seen.has(f.id))) setSeen((prev) => new Set([...prev, ...facts.map((f) => f.id)]));
  }, [facts, seen]);
  useEffect(() => { setChoice(null); }, [fact?.id]);
  // Options are disabled while an answer saves, so focus once they are back.
  useEffect(() => {
    if (!refocus.current || busy) return;
    refocus.current = false;
    group.current?.querySelector<HTMLElement>("[role=radio]")?.focus();
  }, [fact?.id, busy]);

  if (hidden || !fact) return null;
  const options = optionsFor(fact, agentName);

  async function next() {
    if (!fact || !choice || busy) return;
    refocus.current = true;
    if (choice === "skip") {
      setSkipped((prev) => new Set(prev).add(fact.id));
      return;
    }
    setBusy(true);
    try {
      // On success the matter refreshes without this detail and the next one
      // shows; on failure it stays here and the error is shown.
      await (choice === "confirm" ? onConfirm(fact) : onReject(fact));
    } finally {
      setBusy(false);
    }
  }

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      void next();
      return;
    }
    const n = Number(e.key);
    if (Number.isInteger(n) && n >= 1 && n <= options.length && !e.metaKey && !e.ctrlKey && !e.altKey) {
      e.preventDefault();
      setChoice(options[n - 1].id);
      group.current?.querySelectorAll<HTMLElement>("[role=radio]")[n - 1]?.focus();
      return;
    }
    const step = e.key === "ArrowDown" || e.key === "ArrowRight" ? 1 : e.key === "ArrowUp" || e.key === "ArrowLeft" ? -1 : 0;
    if (step && (e.target as HTMLElement).getAttribute?.("role") === "radio") {
      e.preventDefault();
      const at = Math.max(0, options.findIndex((o) => o.id === choice));
      const to = (at + step + options.length) % options.length;
      setChoice(options[to].id);
      group.current?.querySelectorAll<HTMLElement>("[role=radio]")[to]?.focus();
    }
  }

  const titleId = `fact-check-${fact.id}`;
  return (
    <section className="fact-check" aria-labelledby={titleId} onKeyDown={onKeyDown}>
      <header className="fact-check-head">
        <h2 id={titleId} className="fact-check-title">
          {fact.key === "jurisdiction" ? "Is this where it's happening?" : "Is this right?"}
        </h2>
        <span className="fact-check-progress" aria-label={`Question ${position} of ${total}`}>
          {position}/{total}
        </span>
        <button type="button" className="icon-btn fact-check-close" aria-label="Check these later"
          title="Check these later" onClick={() => setHidden(true)}>
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      <div className="fact-check-fact">
        <span className="fact-key">{titleCase(factLabel(fact.key))}</span>
        <span className="fact-check-value">{fact.value}</span>
        {fact.source_quote && <span className="fact-quote">You wrote: &ldquo;{fact.source_quote}&rdquo;</span>}
      </div>
      <div className="fact-check-options" role="radiogroup" aria-labelledby={titleId} ref={group}>
        {options.map((option, index) => {
          const selected = choice === option.id;
          const tabbable = selected || (choice === null && index === 0);
          return (
            <button key={option.id} type="button" role="radio" aria-checked={selected}
              tabIndex={tabbable ? 0 : -1} className="fact-check-option" disabled={busy}
              onClick={() => setChoice(option.id)}>
              <kbd className="fact-check-key" aria-hidden="true">{index + 1}</kbd>
              <span className="fact-check-option-text">
                <span>{option.label}</span>
                {selected && <span className="fact-check-option-detail">{option.detail}</span>}
              </span>
            </button>
          );
        })}
      </div>
      <footer className="fact-check-foot">
        <p className="fact-check-note">Nothing is used or shared until you confirm it.</p>
        <button type="button" className="primary" disabled={!choice || busy} onClick={() => void next()}>
          {busy ? "Saving…" : "Continue"}
          <kbd className="fact-check-shortcut" aria-hidden="true">{SHORTCUT}</kbd>
        </button>
      </footer>
    </section>
  );
}
