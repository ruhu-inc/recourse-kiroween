// Above the message box: the details your agent noted from what you wrote,
// asked one at a time ("Is this right?") instead of waiting in the Inspector.
// Each answer uses the same confirm/reject actions as Matter facts; "Not sure
// yet" leaves the detail pending there, and it isn't asked again on this
// device. "No, that's wrong" takes the right detail in the card. Number keys
// pick an option and Ctrl/⌘+Enter continues. Nothing is used or shared until
// you confirm.
//
// The card starts as one line ("Ada noted 3 details to check") so it never
// covers your agent's reply; it opens when you choose to check them.
//
// After the last detail of a run of two or more, the card ends on a summary:
// every answer from the run, grouped (People, Dates, Place, Money), with Edit
// on each group (it opens Facts in the Inspector, where a confirmed detail can
// be corrected) and one "Looks Right" button that closes the card. Answers are
// saved as they are given, so the summary confirms nothing by itself.
import { titleCase } from "../lib/titleCase";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Check, ChevronDown, X } from "lucide-react";
import type { FactView } from "../lib/api";
import { factLabel, factValue } from "../lib/factLabels";
import { FACT_GROUP_LABELS, groupFacts, mergeRepeats } from "../lib/factGroups";
import {
  ANSWER_TEXT,
  factCheckOptions as optionsFor,
  stateSuggestion,
  type Answer,
  type Choice,
} from "../lib/factCheck";

const SHORTCUT = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform ?? "")
  ? "⌘↵" : "Ctrl ↵";

// "Not sure yet" is remembered per chat on this device, so a detail set aside
// stays in Facts instead of being asked again after a reload.
const ASIDE_KEY = (matterId: string) => `recourse.factsSetAside.${matterId}`;
function savedAside(matterId?: string): Set<string> {
  if (!matterId) return new Set();
  try {
    const raw = globalThis.localStorage?.getItem(ASIDE_KEY(matterId));
    const ids: unknown = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(ids) ? ids.filter((x): x is string => typeof x === "string") : []);
  } catch {
    return new Set();
  }
}
function saveAside(matterId: string | undefined, ids: Set<string>) {
  if (!matterId) return;
  try { globalThis.localStorage?.setItem(ASIDE_KEY(matterId), JSON.stringify(Array.from(ids).slice(-200))); }
  catch { /* storage unavailable: set aside for this visit only */ }
}

// The web card's choices: the shared three, plus the state where the law
// differs by state ("Lagos State, Nigeria") when the person named one.
type CardChoice = Choice | "state";

export function FactCheckCard({ facts, agentName, onConfirm, onReject, onCorrect, onReview, matterId, startOpen = false }: {
  facts: FactView[];
  agentName: string;
  onConfirm: (fact: FactView) => Promise<void>;
  onReject: (fact: FactView) => Promise<void>;
  // Saves the right value the person typed (or the state they named) in
  // place of the suggestion. Without it, "No, that's wrong" only removes it.
  onCorrect?: (fact: FactView, value: string) => Promise<void>;
  // Opens Facts in the Inspector, where answers can be changed.
  onReview?: () => void;
  // Where "Not sure yet" is remembered.
  matterId?: string;
  // Open at once instead of as one line.
  startOpen?: boolean;
}) {
  const [skipped, setSkipped] = useState<Set<string>>(() => savedAside(matterId));
  // Every detail asked in this run, so progress counts the answered ones
  // after they leave the list (a detail leaves only once its answer is saved).
  // (One id per distinct detail: repeats are answered with it.)
  const [seen, setSeen] = useState<Set<string>>(() => new Set(mergeRepeats(facts).map(({ fact: f }) => f.id)));
  // What was answered in this run, in order, for the summary at the end.
  const [answers, setAnswers] = useState<Answer[]>([]);
  const [choice, setChoice] = useState<CardChoice | null>(null);
  const [correction, setCorrection] = useState("");
  const [busy, setBusy] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [open, setOpen] = useState(startOpen);
  const group = useRef<HTMLDivElement | null>(null);
  // After an answer, keep the keyboard in the card on the next question.
  const refocus = useRef(false);

  // Where this is happening comes first: everything else depends on it. A
  // detail noted more than once is asked once, and the answer covers each copy.
  const merged = mergeRepeats(facts.filter((f) => !skipped.has(f.id)));
  const repeatsOf = new Map(merged.map(({ fact: f, repeats }) => [f.id, repeats]));
  const queue = merged.map(({ fact: f }) => f)
    .sort((a, b) => Number(b.key === "jurisdiction") - Number(a.key === "jurisdiction"));
  const fact = queue[0];
  const total = Math.max(seen.size, queue.length);
  const position = Math.max(1, total - queue.length + 1);

  // New details from a later message join this run, or start a new one once
  // the last run has been answered (its summary, if any, gives way).
  useEffect(() => {
    const fresh = mergeRepeats(facts).map(({ fact: f }) => f)
      .filter((f) => !seen.has(f.id) && !skipped.has(f.id));
    if (fresh.length === 0) return;
    const runOver = !facts.some((f) => seen.has(f.id) && !skipped.has(f.id));
    if (runOver) {
      setSeen(new Set(fresh.map((f) => f.id)));
      setAnswers([]);
      setHidden(false);
      setOpen(startOpen);
    } else {
      setSeen((prev) => new Set([...prev, ...fresh.map((f) => f.id)]));
    }
  }, [facts, seen, skipped, startOpen]);
  useEffect(() => { setChoice(null); setCorrection(""); }, [fact?.id]);
  // Options are disabled while an answer saves, so focus once they are back.
  useEffect(() => {
    if (!refocus.current || busy || !open) return;
    refocus.current = false;
    group.current?.querySelector<HTMLElement>("[role=radio]")?.focus();
  }, [fact?.id, busy, open]);

  if (hidden) return null;
  if (!fact) {
    return answers.length >= 2
      ? <FactSummary answers={answers} agentName={agentName} onReview={onReview} onDone={() => setHidden(true)}
        focusOnOpen={refocus.current} />
      : null;
  }
  if (!open) {
    const count = queue.length;
    return (
      <section className="fact-check fact-check-collapsed" aria-label="Details to check">
        <p className="fact-check-teaser">
          {agentName} noted {count === 1 ? "a detail" : `${count} details`} from what you wrote.
          {" "}Check {count === 1 ? "it" : "them"} so only what's right is used.
        </p>
        <button type="button" className="secondary small fact-check-open"
          onClick={() => { refocus.current = true; setOpen(true); }}>
          {titleCase(count === 1 ? "Check it" : "Check them")}
          <ChevronDown size={14} aria-hidden="true" />
        </button>
      </section>
    );
  }
  const suggestion = onCorrect ? stateSuggestion(fact) : null;
  const options: { id: CardChoice; label: string; detail: string }[] =
    optionsFor(fact, agentName, undefined, { correctInCard: Boolean(onCorrect) });
  if (suggestion) {
    options.splice(1, 0, { id: "state", label: `Yes, ${suggestion}`,
      detail: `The law there can differ by state, so ${agentName} will use ${suggestion}.` });
  }

  async function next() {
    if (!fact || !choice || busy) return;
    refocus.current = true;
    const repeats = repeatsOf.get(fact.id) ?? [];
    if (choice === "skip") {
      setAnswers((prev) => [...prev, { fact, choice: "skip" }]);
      setSkipped((prev) => {
        const ids = new Set(prev);
        for (const f of [fact, ...repeats]) ids.add(f.id);
        saveAside(matterId, ids);
        return ids;
      });
      return;
    }
    const typed = correction.trim();
    const corrected = choice === "state" ? suggestion : choice === "reject" && typed ? typed : null;
    setBusy(true);
    try {
      // On success the matter refreshes without this detail and the next one
      // shows; on failure it stays here and the error is shown.
      if (corrected && onCorrect) {
        await onCorrect(fact, corrected);
        for (const f of repeats) await onReject(f);
        setAnswers((prev) => [...prev, { fact: { ...fact, value: corrected }, choice: "confirm" }]);
      } else {
        for (const f of [fact, ...repeats]) await (choice === "confirm" ? onConfirm(f) : onReject(f));
        setAnswers((prev) => [...prev, { fact, choice: choice === "confirm" ? "confirm" : "reject" }]);
      }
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
    // Typing the right detail uses the keyboard for text, not for choosing.
    if ((e.target as HTMLElement).tagName === "INPUT") return;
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
  const place = fact.key === "jurisdiction";
  return (
    <section className="fact-check" aria-labelledby={titleId} onKeyDown={onKeyDown}>
      <header className="fact-check-head">
        <h2 id={titleId} className="fact-check-title">
          {place ? "Is this where it's happening?" : "Is this right?"}
        </h2>
        <span className="fact-check-progress" aria-label={`Question ${position} of ${total}`}>
          {position}/{total}
        </span>
        <button type="button" className="icon-btn fact-check-close" aria-label="Check these later"
          title="Check these later" onClick={() => setOpen(false)}>
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      <div className="fact-check-fact">
        <span className="fact-key">{titleCase(factLabel(fact.key))}</span>
        <span className="fact-check-value">{factValue(fact.value)}</span>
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
      {choice === "reject" && onCorrect && (
        <label className="fact-check-correct">
          <span>{place ? "Where is it happening?" : `The right ${factLabel(fact.key).toLowerCase()}`}</span>
          <input type="text" value={correction} disabled={busy} autoFocus maxLength={500}
            placeholder={place ? "For example, Lagos State, Nigeria" : "Type the right detail"}
            onChange={(e) => setCorrection(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void next(); } }} />
        </label>
      )}
      <footer className="fact-check-foot">
        <p className="fact-check-note">Nothing is used or shared until you confirm it.</p>
        <button type="button" className="primary" disabled={!choice || busy} onClick={() => void next()}>
          {busy ? "Saving…" : choice === "reject" && correction.trim() ? "Save" : "Continue"}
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
                      <span className="fact-summary-value">{factValue(fact.value)}</span>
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
