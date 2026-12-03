// Contacting a lawyer, as one stepper: Choose Who → Choose What to Share →
// Your Question → Review and Send. A summary of the request stays beside the
// steps (below them on narrow screens), so the person always sees who they are
// contacting, what goes and what stays private. Nothing is granted or sent
// until the last step's confirmation. The chat header's "Contact a lawyer" opens
// it at the first step; the Lawyers tab opens it with a lawyer already chosen.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Check, UserSearch } from "lucide-react";
import type { LawyerMatch, MandatePreview } from "../lib/api";
import { factLabel } from "../lib/factLabels";
import { titleCase } from "../lib/titleCase";
import { Avatar } from "./Avatar";
import { EmptyState } from "./EmptyState";
import { AgentDomains } from "./HandleField";
import {
  budgetsAvailable,
  QuestionFields,
  RecipientDetails,
  ShareFacts,
  WhatHappens,
  type PrivateCandidateFact,
} from "./DisclosurePreview";

export const CONTACT_STEPS = ["Choose Who", "Choose What to Share", "Your Question", "Review and Send"] as const;
export type ContactStep = 0 | 1 | 2 | 3;

export interface ContactStepperProps {
  matches: LawyerMatch[];
  selected: Set<string>;
  onToggleRecipient: (agentId: string) => void;
  // Builds the exact package for the chosen recipients (step 1 → 2).
  onChooseRecipients: () => void;
  // Back to choosing who: the built package is dropped.
  onChangeRecipients: () => void;
  preview: MandatePreview | null;
  sharedKeys: Set<string>;
  onToggleFact: (key: string) => void;
  candidateFacts?: PrivateCandidateFact[];
  goal: string;
  question: string;
  onGoalChange: (value: string) => void;
  onQuestionChange: (value: string) => void;
  onConfirm: () => void;
  onCancel: () => void;
  // Opens Find a lawyer, to search for someone by name or @handle.
  onFindLawyer?: () => void;
  busy: boolean;
  // Building the package (between steps 1 and 2).
  preparing?: boolean;
  // Where to land once the package exists; tests open a later step directly.
  initialStep?: ContactStep;
}

// The one-line decision shown beside the send button and in the summary.
export function requestLine(preview: MandatePreview, sharedKeys: Set<string>): string {
  const count = preview.shared_facts.filter((f) => sharedKeys.has(f.key)).length;
  const to = preview.recipients.length === 1
    ? `To ${preview.recipients[0].display_name}: `
    : `To ${preview.recipients.length} professionals: `;
  return to + "your question" + (count === 0
    ? " and the jurisdiction only."
    : `, the jurisdiction and ${count} ${count === 1 ? "fact" : "facts"}.`);
}

export function ContactStepper(props: ContactStepperProps) {
  const { matches, selected, preview, sharedKeys, question, busy } = props;
  const [step, setStep] = useState<ContactStep>(preview ? (props.initialStep ?? 1) : 0);
  const heading = useRef<HTMLHeadingElement>(null);
  const hadPreview = useRef(Boolean(preview));

  // A new package moves on to sharing; dropping it goes back to choosing who.
  useEffect(() => {
    if (preview && !hadPreview.current) setStep(1);
    if (!preview) setStep(0);
    hadPreview.current = Boolean(preview);
  }, [preview]);

  // Keyboard and screen-reader users land on the new step's heading.
  const firstRender = useRef(true);
  useEffect(() => {
    if (firstRender.current) { firstRender.current = false; return; }
    heading.current?.focus();
  }, [step]);

  function goTo(next: ContactStep) {
    if (next === 0) props.onChangeRecipients();
    else setStep(next);
  }

  const chosen = preview
    ? preview.recipients.map((r) => ({ agent_id: r.agent_id, display_name: r.display_name }))
    : matches.filter((m) => selected.has(m.agent_id));
  const canSend = Boolean(preview) && question.trim().length > 0 && budgetsAvailable(preview!) && !busy;

  let body: ReactNode;
  let next: ReactNode;
  if (step === 0 || !preview) {
    body = <>
      <p className="muted">
        Suggested from this matter, best fit first. You'll choose exactly what is shared
        before anything is sent.
      </p>
      {matches.length === 0 && (
        <EmptyState icon={<UserSearch size={22} />} title="No listed lawyer matches yet">
          Nobody listed fits this matter yet, or none are published. You can search
          by name or @handle on the Find a lawyer page.
          {props.onFindLawyer && <div><button type="button" className="secondary" onClick={props.onFindLawyer}>
            Find a Lawyer</button></div>}
        </EmptyState>
      )}
      {matches.map((r) => (
        <label key={r.agent_id} className="recipient-option">
          <input type="checkbox" checked={selected.has(r.agent_id)} onChange={() => props.onToggleRecipient(r.agent_id)} />
          <Avatar kind="agent" name={r.display_name} seed={r.agent_id} size="md" />
          <span className="recipient-text">
            <span className="recipient-name">
              {r.display_name}
              {r.handle && <span className="agent-handle">@{r.handle}</span>}
              <span className={r.verified ? "badge verified" : "badge"}>{r.verified ? "verified" : "unverified"}</span>
            </span>
            <span className="muted">
              AI agent for {r.owner_display_name} · {r.jurisdictions.join(", ") || "—"}
              <AgentDomains firmHandle={r.firm_handle} domains={r.domains} />
            </span>
            {r.reasons.length > 0 && <span className="match-reasons-inline">{r.reasons.join(" · ")}</span>}
          </span>
        </label>
      ))}
    </>;
    next = <button className="primary" onClick={props.onChooseRecipients} disabled={selected.size === 0 || props.preparing}>
      {props.preparing ? "Preparing…" : "Next: What to Share"}
    </button>;
  } else if (step === 1) {
    body = <ShareFacts preview={preview} sharedKeys={sharedKeys} onToggleFact={props.onToggleFact}
      candidateFacts={props.candidateFacts} />;
    next = <button className="primary" onClick={() => goTo(2)}>Next: Your Question</button>;
  } else if (step === 2) {
    body = <QuestionFields goal={props.goal} question={question}
      onGoalChange={props.onGoalChange} onQuestionChange={props.onQuestionChange} />;
    next = <button className="primary" onClick={() => goTo(3)} disabled={question.trim().length === 0}>
      Next: Review
    </button>;
  } else {
    body = <>
      <RecipientDetails preview={preview} />
      <section className="disclosure-block">
        <div className="disclosure-label">Your Question</div>
        <p className="contact-question-quote">{question}</p>
      </section>
      <WhatHappens preview={preview} />
    </>;
    next = <button className="primary" onClick={props.onConfirm} disabled={!canSend}>
      {busy ? "Sending…" : "Confirm and send"}
    </button>;
  }

  const shown = Math.min(step, preview ? 3 : 0) as ContactStep;
  return (
    <div className="disclosure contact-stepper">
      <ol className="contact-steps" aria-label="Steps">
        {CONTACT_STEPS.map((label, i) => {
          const done = i < shown;
          const current = i === shown;
          return (
            <li key={label} className={current ? "current" : done ? "done" : undefined}
              aria-current={current ? "step" : undefined}>
              {done ? (
                <button type="button" className="contact-step-btn" onClick={() => goTo(i as ContactStep)} disabled={busy}>
                  <span className="contact-step-mark" aria-hidden="true"><Check size={12} /></span>
                  {label}<span className="sr-only"> (done, go back)</span>
                </button>
              ) : (
                <span className="contact-step-btn">
                  <span className="contact-step-mark" aria-hidden="true">{i + 1}</span>{label}
                </span>
              )}
            </li>
          );
        })}
      </ol>
      <div className="contact-layout">
        <div className="contact-main">
          <h2 ref={heading} tabIndex={-1} className="contact-step-title">
            {shown === 0 ? "Choose who to contact" : shown === 3 ? "Review what you'll share" : CONTACT_STEPS[shown]}
          </h2>
          {body}
        </div>
        <ContactSummary chosen={chosen} preview={preview} sharedKeys={sharedKeys}
          question={question} privateCandidates={props.candidateFacts?.length ?? 0} />
      </div>
      <div className="disclosure-actions">
        {preview && <p className="disclosure-summary" aria-live="polite">{requestLine(preview, sharedKeys)}</p>}
        <button className="secondary" onClick={props.onCancel} disabled={busy}>Cancel</button>
        {shown > 0 && <button className="secondary" onClick={() => goTo((shown - 1) as ContactStep)} disabled={busy}>Back</button>}
        {next}
      </div>
    </div>
  );
}

function ContactSummary({ chosen, preview, sharedKeys, question, privateCandidates }: {
  chosen: { agent_id: string; display_name: string }[];
  preview: MandatePreview | null;
  sharedKeys: Set<string>;
  question: string;
  privateCandidates: number;
}) {
  const shared = preview ? preview.shared_facts.filter((f) => sharedKeys.has(f.key)) : [];
  const kept = (preview ? preview.shared_facts.length - shared.length : 0) + privateCandidates;
  return (
    <aside className="contact-summary" aria-label="Your request">
      <h3>Your Request</h3>
      <dl>
        <div>
          <dt>To</dt>
          <dd>{chosen.length === 0 ? <span className="muted">No one chosen yet</span>
            : chosen.map((c) => c.display_name).join(", ")}</dd>
        </div>
        <div>
          <dt>Shared</dt>
          <dd>
            {preview ? <>Your question and the jurisdiction ({preview.jurisdiction})
              {shared.length > 0 && <>, plus {shared.map((f) => titleCase(factLabel(f.key))).join(", ")}</>}</>
              : <span className="muted">Chosen in the next step</span>}
          </dd>
        </div>
        <div>
          <dt>Kept Private</dt>
          <dd>{preview ? (kept === 0 ? "Nothing else on this matter"
            : `${kept} ${kept === 1 ? "fact stays" : "facts stay"} in your vault`)
            : "Everything, until you choose"}</dd>
        </div>
        <div>
          <dt>Question</dt>
          <dd>{question.trim() ? <span className="contact-summary-question">{question}</span>
            : <span className="muted">Not written yet</span>}</dd>
        </div>
      </dl>
      <p className="contact-summary-next">
        Their agent replies in this chat. Sharing files, a direct chat or a consultation
        come later, from Lawyers, after a conflict check.
      </p>
    </aside>
  );
}
