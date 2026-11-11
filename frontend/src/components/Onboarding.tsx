// First visit after sign-up: how will you use Recourse? The answer decides what
// the app shows first. It can be changed later, and lawyers keep their own
// chats as well as their practice.
import { useState } from "react";
import { Briefcase, MessageSquare } from "lucide-react";
import { BrandMark } from "./BrandMark";
import type { AccountRole } from "../lib/accountRole";

const OPTIONS: Array<{ role: AccountRole; title: string; icon: typeof Briefcase; points: string[] }> = [
  {
    role: "personal",
    title: "For my own legal matters",
    icon: MessageSquare,
    points: [
      "Ask legal questions in your own words",
      "Have contracts and letters read with you",
      "Find lawyers and firms that fit your matter",
    ],
  },
  {
    role: "professional",
    title: "As a lawyer or law firm",
    icon: Briefcase,
    points: [
      "Create an agent that answers enquiries for you",
      "Review what it prepares before it is sent",
      "Manage your team, and still use Recourse for yourself",
    ],
  },
];

export function Onboarding({ onChoose }: { onChoose: (role: AccountRole) => void }) {
  const [role, setRole] = useState<AccountRole | null>(null);
  return (
    <main className="onboarding">
      <BrandMark />
      <h1>How will you use Recourse?</h1>
      <p className="onboarding-lede">This sets what you see first. You can change it later from the menu.</p>
      <div className="role-options" role="radiogroup" aria-label="How you will use Recourse">
        {OPTIONS.map(({ role: value, title, icon: Icon, points }) => (
          <button key={value} type="button" role="radio" aria-checked={role === value}
            className="role-option" onClick={() => setRole(value)}>
            <span className="role-icon" aria-hidden="true"><Icon size={22} /></span>
            <span className="role-title">{title}</span>
            <ul>{points.map((p) => <li key={p}>{p}</li>)}</ul>
          </button>
        ))}
      </div>
      <button className="primary onboarding-continue" disabled={!role} onClick={() => role && onChoose(role)}>
        Continue
      </button>
    </main>
  );
}
