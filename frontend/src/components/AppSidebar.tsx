// One navigation for everyone. Every account has a personal legal agent and its
// chats; lawyers and firms use the same account, and also have a practice with
// the agents that act for them. On phones this is a drawer opened from the top
// bar, and behaves as a modal dialog while open. On wider screens it can collapse
// to a strip of icons (the button at the top, or ⌘\ / Ctrl+\); the chat list
// is hidden there and every icon keeps its name as a tooltip and for screen readers.
import { useEffect, useRef, type KeyboardEvent, type ReactNode } from "react";
import { AtSign, Bell, Bot, Briefcase, Handshake, Inbox, LogIn, MessageSquare, MessagesSquare, PanelLeftClose, PanelLeftOpen, Receipt, Scale, Send, Settings, SquarePen, UserSearch, Users, X } from "lucide-react";
import type { AccountRole } from "../lib/accountRole";
import { BrandMark } from "./BrandMark";
import { AccountMenu } from "./AccountMenu";
import type { MatterItem } from "../lib/api";
import { matterTitle } from "../lib/matters";
import { useT, type MessageKey } from "../i18n/i18n";
import type { LanguageCode } from "../i18n/languages";

export type AppView = "chat" | "practice" | "directory" | "notifications" | "memory" | "budgets" | "handle" | "operator";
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
  matters, selectedId, view, role, practiceTab, practice, unreadNotifications = 0, isOperator = false, agentName, coverage = null,
  open, onClose, collapsed = false, onToggleCollapsed, onSignIn, onNewChat, onOpenMatter,
  onOpenPractice, onOpenDirectory, onOpenNotifications, onOpenMemory, onOpenBudgets, onOpenHandle, handle, onOpenOperator, onOpenSettings, onSwitchRole,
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
  // Your personal agent's name, for "What Ada Remembers".
  agentName?: string;
  // Where Recourse has reviewed sources, shown under Help and Coverage.
  coverage?: { jurisdictions: string[]; note: string } | null;
  open: boolean;
  onClose: () => void;
  // Wider screens only: the sidebar shows as a strip of icons.
  collapsed?: boolean;
  onToggleCollapsed?: () => void;
  // Signed-out visitors, in the strip of icons, where the sign-in card doesn't fit.
  onSignIn?: () => void;
  onNewChat: () => void;
  onOpenMatter: (id: string) => void;
  onOpenPractice: (tab?: string) => void;
  onOpenDirectory: () => void;
  onOpenNotifications?: () => void;
  onOpenMemory?: () => void;
  onOpenBudgets?: () => void;
  // The person's own private handle (D54), shown under "Your handle".
  onOpenHandle?: () => void;
  handle?: string | null;
  onOpenOperator?: () => void;
  onOpenSettings?: () => void;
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
  // The phone drawer always shows in full.
  const rail = collapsed && !open;
  // In the strip of icons the name shows as a tooltip; the label stays for screen readers.
  const tip = (text: string) => (rail ? text : undefined);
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
    <aside ref={panel} id="app-sidebar" className={open ? "sidebar open" : rail ? "sidebar rail" : "sidebar"}
      aria-label={t("nav.navigation")} onKeyDown={onKeyDown}
      {...(open ? { role: "dialog", "aria-modal": true } : {})}>
      <div className="sidebar-head">
        <BrandMark />
        {!open && onToggleCollapsed && <button type="button" className="icon-btn sidebar-collapse"
          aria-label={rail ? t("nav.expandSidebar") : t("nav.collapseSidebar")}
          title={rail ? t("nav.expandSidebar") : t("nav.collapseSidebar")}
          aria-expanded={!rail} aria-controls="app-sidebar" onClick={onToggleCollapsed}>
          {rail ? <PanelLeftOpen size={18} aria-hidden="true" className="flip-rtl" />
            : <PanelLeftClose size={18} aria-hidden="true" className="flip-rtl" />}
        </button>}
        {open && <button className="icon-btn sidebar-close" aria-label={t("nav.closeMenu")} onClick={onClose}>
          <X size={18} aria-hidden="true" />
        </button>}
      </div>
      <button className="secondary new-chat" onClick={onNewChat} title={tip(t("nav.newChat"))}>
        <SquarePen size={16} aria-hidden="true" /> <span className="nav-label">{t("nav.newChat")}</span>
      </button>

      {role === "professional" && <>
      <nav className="sidebar-section" aria-label={t("nav.yourPractice")}>
        <h2 className="sidebar-heading">{t("nav.yourPracticeHeading")}</h2>
        <ul className="nav-list">
          {/* Until the practice has an agent, only Agents shows: the other pages
              have nothing in them yet (manual test B4). */}
          {PRACTICE_NAV.filter(({ id }) => (practice?.agents ?? 0) > 0 || id === "agent").map(({ id, label, icon: Icon }) => (
            <li key={id}>
              <button className="nav-item" aria-current={view === "practice" && practiceTab === id ? "page" : undefined}
                onClick={() => onOpenPractice(id)} title={tip(t(label))}>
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
        {matters && matters.length > 0 && <ul className="nav-list chat-list">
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
        <button className="nav-item" aria-current={view === "directory" ? "page" : undefined} onClick={onOpenDirectory}
          title={tip(t("nav.findLawyer"))}>
          <UserSearch size={15} aria-hidden="true" />
          <span className="nav-label">{t("nav.findLawyer")}</span>
        </button>
        {onOpenNotifications && (
          <button
            className="nav-item"
            aria-current={view === "notifications" ? "page" : undefined}
            onClick={onOpenNotifications}
            title={tip(t("nav.notifications"))}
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
        {onOpenHandle && (
          <button className="nav-item" aria-current={view === "handle" ? "page" : undefined} onClick={onOpenHandle}
            title={tip(handle ? `Your handle: @${handle}` : "Your handle")}>
            <AtSign size={15} aria-hidden="true" />
            <span className="nav-label">Your handle
              {handle && <span className="nav-sub">@{handle}</span>}</span>
          </button>
        )}
      </nav>
      <div className="sidebar-footer">
        {guestCard ? <>
          {rail && onSignIn ? <button className="nav-item" onClick={onSignIn} title={t("common.signIn")}>
            <LogIn size={15} aria-hidden="true" className="flip-rtl" />
            <span className="nav-label">{t("common.signIn")}</span>
          </button> : guestCard}
          <AccountMenu mode="language" />
          {onOpenSettings && <button className="nav-item" onClick={onOpenSettings} title={tip(t("account.settings"))}>
            <Settings size={15} aria-hidden="true" />
            <span className="nav-label">{t("account.settings")}</span>
          </button>}
          <button className="nav-item" onClick={() => onSwitchRole("professional")} title={tip(t("account.forLawyers"))}>
            <Briefcase size={15} aria-hidden="true" />
            <span className="nav-label">{t("account.forLawyers")}</span>
          </button>
        </> : (
          <AccountMenu role={role} hasPracticeAgents={Boolean(practice && practice.agents > 0)} isOperator={isOperator}
            agentName={agentName} coverage={coverage} onOpenSettings={onOpenSettings} onOpenBudgets={onOpenBudgets}
            onOpenMemory={onOpenMemory} onOpenOperator={onOpenOperator} onSwitchRole={onSwitchRole}
            onLanguageChosen={onLanguageChosen} />
        )}
      </div>
    </aside>
  </>;
}
