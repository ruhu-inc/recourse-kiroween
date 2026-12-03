// The parts of the disclosure preview, shown one step at a time by
// ContactStepper. Before any mandate is granted or message sent, the user sees
// EXACTLY what will be shared and confirms it. The user also types the exact
// question to ask and (optionally) edits the purpose; both become part of the
// previewed, hashed package so they consent to exactly what is sent. Facts are
// strictly opt-in (nothing pre-ticked); candidate/unconfirmed facts are kept
// private and cannot be shared until confirmed.
import { titleCase } from "../lib/titleCase";
import { formatNumber, useT } from "../i18n/i18n";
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

// Zero is a real limit; a missing one blocks consent rather than defaulting.
export function budgetsAvailable(preview: MandatePreview): boolean {
  return Number.isSafeInteger(preview.max_tokens) && preview.max_tokens >= 0
    && Number.isSafeInteger(preview.max_model_calls) && preview.max_model_calls >= 0
    && Number.isSafeInteger(preview.max_cost_usd_nanos) && preview.max_cost_usd_nanos >= 0;
}

function costCap(nanos: number, digits: number) {
  return formatNumber(nanos / 1_000_000_000, {
    style: "currency", currency: "USD", maximumFractionDigits: digits,
  });
}

export function RecipientDetails({ preview }: { preview: MandatePreview }) {
  const t = useT();
  return (
    <section className="disclosure-block">
      <div className="disclosure-label">{t("consent.recipients")}</div>
      {preview.recipients.map((r) => (
        <div key={r.agent_id} className="disclosure-recipient">
          <Avatar kind="agent" name={r.display_name} seed={r.agent_id} size="md" />
          <div className="disclosure-recipient-text">
            <div className="disclosure-recipient-name">
              {r.display_name}{" "}
              <span className={r.verified ? "badge verified" : "badge"}>
                {r.verified ? t("consent.verified") : t("consent.unverified")}
              </span>
            </div>
            {r.handle && (
              <div className="disclosure-recipient-handle">
                <bdi dir="ltr">@{r.handle}</bdi>{" "}
                <AgentDomains firmHandle={r.firm_handle} domains={r.domains} />
              </div>
            )}
            <div className="muted">{t("directory.aiAgentFor", { owner: r.owner_display_name })}</div>
            <div className="muted">
              {r.jurisdictions.join(", ") || t("consent.noJurisdiction")} ·{" "}
              {r.practice_areas.join(", ") || t("consent.noPracticeArea")}
            </div>
          </div>
        </div>
      ))}
    </section>
  );
}

export function ShareFacts({ preview, sharedKeys, onToggleFact, candidateFacts = [] }: {
  preview: MandatePreview;
  sharedKeys: Set<string>;
  onToggleFact: (key: string) => void;
  candidateFacts?: PrivateCandidateFact[];
}) {
  const t = useT();
  // The place is always shared with the question, so it isn't offered as a fact
  // to tick; a fact asked about several times is listed once.
  const ALWAYS_SHARED = new Set(["jurisdiction"]);
  const tickable = preview.shared_facts.filter((f) => !ALWAYS_SHARED.has(f.key));
  const shownKeys = new Set(tickable.map((f) => f.key));
  candidateFacts = candidateFacts.filter((f) => {
    if (ALWAYS_SHARED.has(f.key) || shownKeys.has(f.key)) return false;
    shownKeys.add(f.key);
    return true;
  });
  const selectedCount = tickable.filter((f) => sharedKeys.has(f.key)).length;
  const unselectedFacts = tickable.filter((f) => !sharedKeys.has(f.key));
  return (
    <section className="disclosure-block" aria-label={t("consent.disclosureAria")}>
      <div className="disclosure-label">{t("consent.confirmedFactsToShare")}</div>
      <p className="muted">
        {t("consent.factsIntro", { jurisdiction: preview.jurisdiction })}
      </p>
      <div className="disclosure-diff-grid">
        <div className="disclosure-diff-col disclosure-diff-col-shared" data-column="shared">
          <div className="disclosure-diff-head">
            <span className="disclosure-diff-title">{t("consent.sharedWithFirm")}</span>
            <span className="ux-badge ux-badge-shared">{t("consent.selectedCount", { count: selectedCount })}</span>
          </div>
          {tickable.length === 0 ? (
            <p className="muted">
              {t("consent.noConfirmedFacts")}
            </p>
          ) : (
            tickable.map((f) => (
              <label key={f.key} className="disclosure-fact">
                <input type="checkbox" checked={sharedKeys.has(f.key)} onChange={() => onToggleFact(f.key)} />
                <span className="fact-key">{titleCase(factLabel(f.key))}</span>
                <span className="fact-value" dir="auto">{f.value}</span>
              </label>
            ))
          )}
        </div>

        <div className="disclosure-diff-col disclosure-diff-col-private" data-column="private">
          <div className="disclosure-diff-head">
            <span className="disclosure-diff-title">{t("consent.keptPrivate")}</span>
            <span className="ux-badge">{t("consent.redacted")}</span>
          </div>
          {unselectedFacts.length === 0 && candidateFacts.length === 0 ? (
            <p className="muted">
              {t("consent.allSelected")}
            </p>
          ) : (
            <div
              className="disclosure-private-list"
              // Reserve room for every row, so ticking a fact never shrinks the
              // panel and moves what is under the pointer.
              style={{ "--rows": tickable.length + candidateFacts.length } as React.CSSProperties}
            >
              {unselectedFacts.map((f) => (
                <div key={`priv-${f.key}`} className="disclosure-private-row">
                  <div className="disclosure-private-row-meta">
                    <span className="fact-key">{titleCase(factLabel(f.key))}</span>
                    <span className="disclosure-private-row-value">{t("consent.notSelectedPrivate")}</span>
                  </div>
                  <span className="ux-badge">{t("consent.excluded")}</span>
                </div>
              ))}
              {candidateFacts.map((f) => (
                <div key={`cand-${f.key}`} className="disclosure-private-row">
                  <div className="disclosure-private-row-meta">
                    <span className="fact-key">{titleCase(factLabel(f.key))}</span>
                    <span className="disclosure-private-row-value">{t("consent.unconfirmedPrivate")}</span>
                  </div>
                  <span className="ux-badge ux-badge-candidate">{t("consent.unconfirmed")}</span>
                </div>
              ))}
            </div>
          )}
          <div className="disclosure-privacy-notice" role="note">
            {t("consent.privacyBoundary")}
          </div>
        </div>
      </div>
    </section>
  );
}

export function QuestionFields({ goal, question, onGoalChange, onQuestionChange }: {
  goal: string;
  question: string;
  onGoalChange: (value: string) => void;
  onQuestionChange: (value: string) => void;
}) {
  const t = useT();
  return (
    <>
      <section className="disclosure-block">
        <label className="disclosure-label" htmlFor="contact-question">{t("consent.yourQuestion")}</label>
        <textarea
          id="contact-question"
          className="disclosure-input disclosure-question"
          value={question}
          dir="auto"
          onChange={(e) => onQuestionChange(e.target.value)}
          placeholder={t("consent.questionPlaceholder")}
          rows={3}
        />
        <p className="muted">
          {question.trim().length === 0
            ? t("consent.questionRequired")
            : t("consent.questionExact")}
        </p>
      </section>
      <section className="disclosure-block">
        <label className="disclosure-label" htmlFor="contact-purpose">{t("consent.purpose")}</label>
        <input
          id="contact-purpose"
          className="disclosure-input"
          value={goal}
          dir="auto"
          onChange={(e) => onGoalChange(e.target.value)}
          placeholder={t("consent.purposePlaceholder")}
        />
      </section>
    </>
  );
}

export function WhatHappens({ preview }: { preview: MandatePreview }) {
  const t = useT();
  const budgets = budgetsAvailable(preview);
  const messages = t("consent.maxMessages", { count: preview.max_messages });
  return (
    <section className="disclosure-block">
      <div className="disclosure-label">{t("consent.whatHappens")}</div>
      <ul className="disclosure-plain">
        <li>
          {preview.recipients.length === 1
            ? t("consent.agentAsksOne", { recipient: preview.recipients[0].display_name, messages })
            : t("consent.agentAsksMany", { count: preview.recipients.length, messages })}
        </li>
        <li>{t("consent.theySee", { jurisdiction: preview.jurisdiction })}</li>
      </ul>
      {!budgets && (
        <p role="alert">{t("consent.budgetsUnavailable")}</p>
      )}
      <details className="tech-details">
        <summary>{t("consent.technicalDetails")}</summary>
        <dl>
          <dt>{t("consent.messageType")}</dt>
          <dd>{preview.message_types.join(", ")}</dd>
          {preview.preview_hash && (<>
            <dt>{t("consent.packageHash")}</dt>
            <dd><bdi dir="ltr">{preview.preview_hash}</bdi></dd>
          </>)}
          {budgets && (<>
            <dt>{t("consent.modelBudget")}</dt>
            <dd>
              {t("consent.modelBudgetDetail", {
                calls: formatNumber(preview.max_model_calls),
                tokens: formatNumber(preview.max_tokens),
                cap: costCap(preview.max_cost_usd_nanos, 9),
              })}
            </dd>
          </>)}
        </dl>
      </details>
    </section>
  );
}
