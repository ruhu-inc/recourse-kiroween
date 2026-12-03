// Help: a few questions people ask, and a way to reach us (manual test A8).
// Used in Settings; it can sit in the account menu's Help and Coverage panel too.
import { useT, type MessageKey } from "../i18n/i18n";

// The contact address the terms of service already give (public/terms-of-service).
export const CONTACT_EMAIL = "hello@ruhu.ai";

const QUESTIONS: Array<[MessageKey, MessageKey]> = [
  ["help.lawyerQ", "help.lawyerA"],
  ["help.privateQ", "help.privateA"],
  ["help.placesQ", "help.placesA"],
  ["help.deleteQ", "help.deleteA"],
];

export function HelpFaq() {
  const t = useT();
  return (
    <div className="help-faq">
      {QUESTIONS.map(([q, a]) => (
        <details key={q}>
          <summary>{t(q)}</summary>
          <p>{t(a)}</p>
        </details>
      ))}
      <p className="help-contact">
        {t("help.contact")} <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>
      </p>
    </div>
  );
}
