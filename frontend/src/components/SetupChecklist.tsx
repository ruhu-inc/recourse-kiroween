// A short "getting started" card on the home screen. Each step ticks itself
// off from what the person has actually done (never from a click alone), and
// each opens the place to do it. Hidden once everything is done, or when the
// person closes it (remembered in this browser only).
import { useState } from "react";
import { Check, ChevronRight, X } from "lucide-react";

export interface SetupStep {
  id: string;
  label: string;
  done: boolean;
  // Absent when the step can't be started yet (it explains why instead).
  onStart?: () => void;
  waiting?: string;
}

const STORAGE_KEY = "recourse.setupChecklist.dismissed";

function readDismissed(): boolean {
  try {
    return typeof localStorage !== "undefined" && localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function SetupChecklist({ title, steps }: { title: string; steps: SetupStep[] }) {
  const [dismissed, setDismissed] = useState(readDismissed);
  const doneCount = steps.filter((s) => s.done).length;
  if (dismissed || doneCount === steps.length) return null;

  function dismiss() {
    setDismissed(true);
    try { localStorage.setItem(STORAGE_KEY, "1"); } catch { /* private window: forget on reload */ }
  }

  return (
    <section className="setup-checklist" aria-labelledby="setup-checklist-title">
      <header className="setup-checklist-head">
        <div>
          <h2 id="setup-checklist-title">{title}</h2>
          <p>{doneCount} of {steps.length} done</p>
        </div>
        <button type="button" className="icon-btn" aria-label="Hide getting started" title="Hide"
          onClick={dismiss}>
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      <ol className="setup-checklist-steps">
        {steps.map((step) => {
          const body = <>
            <span className={step.done ? "setup-check setup-check-done" : "setup-check"} aria-hidden="true">
              {step.done && <Check size={12} strokeWidth={3} />}
            </span>
            <span className="setup-step-text">
              <span className="setup-step-label">{step.label}</span>
              {!step.done && !step.onStart && step.waiting && (
                <span className="setup-step-waiting">{step.waiting}</span>
              )}
            </span>
            <span className="sr-only">{step.done ? " (done)" : " (to do)"}</span>
            {!step.done && step.onStart && <ChevronRight size={16} aria-hidden="true" className="setup-step-go" />}
          </>;
          return (
            <li key={step.id} className={step.done ? "setup-item setup-item-done" : "setup-item"}>
              {!step.done && step.onStart
                ? <button type="button" className="setup-item-btn" onClick={step.onStart}>{body}</button>
                : <div className="setup-item-btn">{body}</div>}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
