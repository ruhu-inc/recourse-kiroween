// One navigation for everyone. Every account has a personal legal agent and its
// chats; lawyers and firms use the same account, and also have a practice with
// the agents that act for them. On phones this is a drawer opened from the top
// bar, and behaves as a modal dialog while open.
import { useEffect, useRef, type KeyboardEvent, type ReactNode } from "react";
import { Bell, Bot, Brain, Briefcase, Gauge, Handshake, Inbox, MessageSquare, MessagesSquare, Receipt, Scale, Send, Shield, SquarePen, UserSearch, Users, X } from "lucide-react";
import type { AccountRole } from "../lib/accountRole";
import { BrandMark } from "./BrandMark";
import { ThemeToggle } from "./ThemeToggle";
import type { MatterItem } from "../lib/api";
import { matterTitle } from "../lib/matters";
import { useT, type MessageKey } from "../i18n/i18n";
import { LanguagePicker } from "../i18n/LanguagePicker";
import type { LanguageCode } from "../i18n/languages";

export type AppView = "chat" | "practice" | "directory" | "notifications" | "memory" | "budgets" | "operator";
const PRACTICE_NAV: Array<{ id: string; label: MessageKey; icon: typeof Inbox }> = [
  { id: "inbox", label: "nav.inbox", icon: Inbox },
  { id: "agent", label: "nav.agents", icon: Bot },
  { id: "legal_agents", label: "nav.legalAgents", icon: Scale },
  { id: "conversations", label: "nav.conversations", icon: MessagesSquare },
  { id: "connections", label: "nav.connections", icon: Handshake },
  { id: "referrals", label: "nav.referrals", icon: Send },
  { id: "billing", label: "nav.billing", icon: Receipt },
  { id: "team", label: "nav.team", icon: Users },
];

export function AppSidebar({
  matters, selectedId, view, role, practiceTab, practice, unreadNotifications = 0, isOperator = false, agent, coverage, open, onClose, onNewChat, onOpenMatter,
  onOpenPractice, onOpenDirectory, onOpenNotifications, onOpenMemory, onOpenBudgets, onOpenOperator, onSwitchRole,
  guestCard, onLanguageChosen,
}: {
  matters: MatterItem[] | null;
  selectedId: string | null;
  view: AppView;
  role: AccountRole;
  practiceTab: string;
  practice: { agents: number; awaitingReview: number } | null;
  unreadNotifications?: number;
  isOperator?: boolean;
  agent: ReactNode;
  coverage: ReactNode;
  open: boolean;
  onClose: () => void;
  onNewChat: () => void;
  onOpenMatter: (id: string) => void;
  onOpenPractice: (tab?: string) => void;
  onOpenDirectory: () => void;
  onOpenNotifications?: () => void;
  onOpenMemory?: () => void;
  onOpenBudgets?: () => void;
  onOpenOperator?: () => void;
  // Personal accounts can set up a practice; a professional without an agent yet
  // can go back to personal use.
  onSwitchRole: (role: AccountRole) => void;
  // Signed-out visitors: a card asking them to sign in to keep their chats,
  // shown in place of the account section.
  guestCard?: ReactNode;
  // A signed-in account saves the language the person picks.
  onLanguageChosen?: (code: LanguageCode) => void;
}) {
  const t = useT();
  const panel = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (!open || typeof document === "undefined") return;
    const opener = document.activeElement as HTMLElement | null;
    panel.current?.querySelector<HTMLElement>(".sidebar-close")?.focus();
    return () => opener?.focus?.();
  }, [open]);

  function onKeyDown(e: KeyboardEvent) {
    if (!open) return;
    if (e.key === "Escape") { e.preventDefault(); onClose(); return; }
    if (e.key !== "Tab" || !panel.current) return;
    const focusable = Array.from(panel.current.querySelectorAll<HTMLElement>(
      "button:not([disabled]), a[href], select, input, [tabindex='0']"))
      .filter((el) => el.offsetParent !== null);
    if (focusable.length === 0) return;
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  return <>
    {open && <div className="sidebar-backdrop" aria-hidden="true" onClick={onClose} />}
    <aside ref={panel} id="app-sidebar" className={open ? "sidebar open" : "sidebar"}
      aria-label={t("nav.navigation")} onKeyDown={onKeyDown}
      {...(open ? { role: "dialog", "aria-modal": true } : {})}>
      <div className="sidebar-head">
        <BrandMark />
        {open && <button className="icon-btn sidebar-close" aria-label={t("nav.closeMenu")} onClick={onClose}>
          <X size={18} aria-hidden="true" />
        </button>}
      </div>
      <button className="secondary new-chat" onClick={onNewChat}>
        <SquarePen size={16} aria-hidden="true" /> {t("nav.newChat")}
      </button>

      {role === "professional" && <>
      <nav className="sidebar-section" aria-label={t("nav.yourPractice")}>
        <h2 className="sidebar-heading">{t("nav.yourPracticeHeading")}</h2>
        <ul className="nav-list">
          {PRACTICE_NAV.map(({ id, label, icon: Icon }) => (
            <li key={id}>
              <button className="nav-item" aria-current={view === "practice" && practiceTab === id ? "page" : undefined}
                onClick={() => onOpenPractice(id)}>
                <Icon size={15} aria-hidden="true" />
                <span className="nav-label">{t(label)}</span>
                {id === "inbox" && practice && practice.awaitingReview > 0 && (
                  <span className="tab-count" aria-label={t("nav.awaitingReview", { count: practice.awaitingReview })}>
                    {practice.awaitingReview}
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
      </nav>
      </>}
      <nav className="sidebar-section" aria-label={t("nav.yourChats")}>
        <h2 className="sidebar-heading">{role === "professional" ? t("nav.myOwnChats") : t("nav.chats")}</h2>
        {matters === null && <div className="nav-skeleton" role="status">
          <span className="sr-only">{t("nav.loadingChats")}</span>
          <span aria-hidden="true" /><span aria-hidden="true" /><span aria-hidden="true" />
        </div>}
        {matters && matters.length === 0 && <p className="sidebar-empty">{t("nav.noChats")}</p>}
        {matters && matters.length > 0 && <ul className="nav-list">
          {matters.map((m) => (
            <li key={m.id}>
              <button className="nav-item" aria-current={view === "chat" && m.id === selectedId ? "page" : undefined}
                onClick={() => onOpenMatter(m.id)} title={matterTitle(m)}>
                <MessageSquare size={15} aria-hidden="true" />
                <span className="nav-label">{matterTitle(m)}</span>
              </button>
            </li>
          ))}
        </ul>}
        <button className="nav-item" aria-current={view === "directory" ? "page" : undefined} onClick={onOpenDirectory}>
          <UserSearch size={15} aria-hidden="true" />
          <span className="nav-label">{t("nav.findLawyer")}</span>
        </button>
      </nav>
      {guestCard ?? <nav className="sidebar-section" aria-label={t("nav.account")}>
        <h2 className="sidebar-heading">{t("nav.accountHeading")}</h2>
        {onOpenNotifications && (
          <button
            className="nav-item"
            aria-current={view === "notifications" ? "page" : undefined}
            onClick={onOpenNotifications}
          >
            <Bell size={15} aria-hidden="true" />
            <span className="nav-label">{t("nav.notifications")}</span>
            {unreadNotifications > 0 && (
              <span className="tab-count" aria-label={t("nav.unread", { count: unreadNotifications })}>
                {unreadNotifications}
              </span>
            )}
          </button>
        )}
        {onOpenMemory && (
          <button className="nav-item" aria-current={view === "memory" ? "page" : undefined} onClick={onOpenMemory}>
            <Brain size={15} aria-hidden="true" />
            <span className="nav-label">{t("nav.memory")}</span>
          </button>
        )}
        <button
          className="nav-item"
          aria-current={view === "budgets" ? "page" : undefined}
          onClick={() => onOpenBudgets?.()}
        >
          <Gauge size={15} aria-hidden="true" />
          <span className="nav-label">{t("nav.budgets")}</span>
        </button>
        {isOperator === true && (
          <button
            className="nav-item"
            aria-current={view === "operator" ? "page" : undefined}
            onClick={() => onOpenOperator?.()}
          >
            <Shield size={15} aria-hidden="true" />
            <span className="nav-label">{t("nav.operator")}</span>
          </button>
        )}
      </nav>}
      <div className="sidebar-footer">
        {role === "personal" && <button className="nav-item nav-item-practice" onClick={() => onSwitchRole("professional")}>
          <Briefcase size={15} aria-hidden="true" />
          <span className="nav-label">{t("nav.lawyerQuestion")}
            <span className="nav-sub">{t("nav.setUpPractice")}</span></span>
        </button>}
        {role === "professional" && (!practice || practice.agents === 0) && (
          <button className="link-btn sidebar-switch" onClick={() => onSwitchRole("personal")}>
            {t("nav.ownMattersOnly")}
          </button>
        )}
        {agent}
        {coverage}
        <div className="sidebar-prefs">
          <LanguagePicker onChosen={onLanguageChosen} />
          <ThemeToggle />
        </div>
      </div>
    </aside>
  </>;
}
