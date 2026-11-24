// Above the message box: the details your agent noted from what you wrote,
// asked one at a time ("Is this right?") instead of waiting in the Inspector.
// Each answer uses the same confirm/reject actions as Matter facts; "Not sure
// yet" leaves the detail pending there. Number keys pick an option and
// Ctrl/⌘+Enter continues. Nothing is used or shared until you confirm.
//
// After the last detail of a run of two or more, the card ends on a summary:
// every answer from the run, grouped (People, Dates, Place, Money), with Edit
// on each group (it opens Facts in the Inspector, where a confirmed detail can
// be corrected) and one "Looks Right" button that closes the card. Answers are
// saved as they are given, so the summary confirms nothing by itself.
import { titleCase } from "../lib/titleCase";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Check, X } from "lucide-react";
import type { FactView } from "../lib/api";
import { factLabel } from "../lib/factLabels";
import { FACT_GROUP_LABELS, groupFacts } from "../lib/factGroups";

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

type Answer = { fact: FactView; choice: Choice };

const ANSWER_TEXT: Record<Choice, string> = {
  confirm: "Confirmed",
  reject: "Marked wrong, not used",
  skip: "Left for later",
};

export function FactCheckCard({ facts, agentName, onConfirm, onReject, onReview }: {
  facts: FactView[];
  agentName: string;
  onConfirm: (fact: FactView) => Promise<void>;
  onReject: (fact: FactView) => Promise<void>;
  // Opens Facts in the Inspector, where answers can be changed.
  onReview?: () => void;
}) {
  const [skipped, setSkipped] = useState<Set<string>>(() => new Set());
  // Every detail asked in this run, so progress counts the answered ones
  // after they leave the list (a detail leaves only once its answer is saved).
  const [seen, setSeen] = useState<Set<string>>(() => new Set(facts.map((f) => f.id)));
  // What was answered in this run, in order, for the summary at the end.
  const [answers, setAnswers] = useState<Answer[]>([]);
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
  const total = Math.max(seen.size, queue.length);
  const position = Math.max(1, total - queue.length + 1);

  // New details from a later message join this run, or start a new one once
  // the last run has been answered (its summary, if any, gives way).
  useEffect(() => {
    const fresh = facts.filter((f) => !seen.has(f.id) && !skipped.has(f.id));
    if (fresh.length === 0) return;
    const runOver = !facts.some((f) => seen.has(f.id) && !skipped.has(f.id));
    if (runOver) {
      setSeen(new Set(fresh.map((f) => f.id)));
      setAnswers([]);
      setHidden(false);
    } else {
      setSeen((prev) => new Set([...prev, ...fresh.map((f) => f.id)]));
    }
  }, [facts, seen, skipped]);
  useEffect(() => { setChoice(null); }, [fact?.id]);
  // Options are disabled while an answer saves, so focus once they are back.
  useEffect(() => {
    if (!refocus.current || busy) return;
    refocus.current = false;
    group.current?.querySelector<HTMLElement>("[role=radio]")?.focus();
  }, [fact?.id, busy]);

  if (hidden) return null;
  if (!fact) {
    return answers.length >= 2
      ? <FactSummary answers={answers} agentName={agentName} onReview={onReview} onDone={() => setHidden(true)}
        focusOnOpen={refocus.current} />
      : null;
  }
  const options = optionsFor(fact, agentName);

  async function next() {
    if (!fact || !choice || busy) return;
    refocus.current = true;
    const answered = { fact, choice };
    if (choice === "skip") {
      setAnswers((prev) => [...prev, answered]);
      setSkipped((prev) => new Set(prev).add(fact.id));
      return;
    }
    setBusy(true);
    try {
      // On success the matter refreshes without this detail and the next one
      // shows; on failure it stays here and the error is shown.
      await (choice === "confirm" ? onConfirm(fact) : onReject(fact));
      setAnswers((prev) => [...prev, answered]);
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

// The end of a run: everything answered, grouped, read at a glance.
function FactSummary({ answers, agentName, onReview, onDone, focusOnOpen }: {
  answers: Answer[];
  agentName: string;
  onReview?: () => void;
  onDone: () => void;
  // True when the last answer was just given here: the question that had
  // focus is gone, so keep the keyboard in the card.
  focusOnOpen: boolean;
}) {
  const done = useRef<HTMLButtonElement | null>(null);
  const focusFirst = useRef(focusOnOpen);
  useEffect(() => { if (focusFirst.current) done.current?.focus(); }, []);
  const groups = groupFacts(answers, (a) => a.fact.key);
  const confirmed = answers.filter((a) => a.choice === "confirm").length;
  return (
    <section className="fact-check fact-summary" aria-labelledby="fact-summary-title">
      <header className="fact-check-head">
        <h2 id="fact-summary-title" className="fact-check-title">Does everything look right?</h2>
        <span className="fact-check-progress">{confirmed} of {answers.length} confirmed</span>
      </header>
      <div className="fact-summary-groups">
        {groups.map(({ group, items }) => {
          const label = FACT_GROUP_LABELS[group];
          return (
            <section key={group} className="fact-summary-group" aria-label={label}>
              <div className="fact-summary-group-head">
                <h3>{titleCase(label)}</h3>
                {onReview && <button type="button" className="link-btn" aria-label={`Edit ${label} in Facts`}
                  onClick={onReview}>Edit</button>}
              </div>
              <dl className="fact-summary-list">
                {items.map(({ fact, choice }) => (
                  <div key={fact.id} className={`fact-summary-row is-${choice}`}>
                    <dt>{titleCase(factLabel(fact.key))}</dt>
                    <dd>
                      <span className="fact-summary-value">{fact.value}</span>
                      <span className="fact-summary-answer">
                        {choice === "confirm" && <Check size={13} aria-hidden="true" />}
                        {ANSWER_TEXT[choice]}
                      </span>
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          );
        })}
      </div>
      <footer className="fact-check-foot">
        <p className="fact-check-note">
          Your answers are saved. {agentName} uses only what you confirmed; anything left for later stays in Facts.
        </p>
        <button ref={done} type="button" className="primary" onClick={onDone}>Looks Right</button>
      </footer>
    </section>
  );
}
