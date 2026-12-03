// First visit after sign-up: how will you use Recourse? The answer decides what
// the app shows first. It can be changed later, and lawyers keep their own
// chats as well as their practice.
import { useState } from "react";
import { Briefcase, Check, MessageSquare } from "lucide-react";
import { BrandMark } from "./BrandMark";
import type { AccountRole } from "../lib/accountRole";
import { useT, type MessageKey } from "../i18n/i18n";

const OPTIONS: Array<{ role: AccountRole; title: MessageKey; icon: typeof Briefcase; points: MessageKey[] }> = [
  {
    role: "personal",
    title: "onboarding.personal.title",
    icon: MessageSquare,
    points: ["onboarding.personal.point1", "onboarding.personal.point2", "onboarding.personal.point3"],
  },
  {
    role: "professional",
    title: "onboarding.professional.title",
    icon: Briefcase,
    points: ["onboarding.professional.point1", "onboarding.professional.point2", "onboarding.professional.point3"],
  },
];

export function Onboarding({ onChoose }: { onChoose: (role: AccountRole) => void }) {
  const t = useT();
  const [role, setRole] = useState<AccountRole | null>(null);
  return (
    <main className="onboarding">
      <BrandMark />
      <h1>{t("onboarding.title")}</h1>
      <p className="onboarding-lede">{t("onboarding.lede")}</p>
      <div className="role-options" role="radiogroup" aria-label={t("onboarding.groupLabel")}>
        {OPTIONS.map(({ role: value, title, icon: Icon, points }) => (
          <button key={value} type="button" role="radio" aria-checked={role === value}
            className="role-option" onClick={() => setRole(value)}>
            {/* The chosen card is filled and ticked, not just outlined (manual test F1). */}
            <span className="role-check" aria-hidden="true">{role === value && <Check size={14} />}</span>
            <span className="role-icon" aria-hidden="true"><Icon size={22} /></span>
            <span className="role-title">{t(title)}</span>
            <ul>{points.map((p) => <li key={p}>{t(p)}</li>)}</ul>
          </button>
        ))}
      </div>
      <button className="primary onboarding-continue" disabled={!role} onClick={() => role && onChoose(role)}>
        {t("common.continue")}
      </button>
    </main>
  );
}
