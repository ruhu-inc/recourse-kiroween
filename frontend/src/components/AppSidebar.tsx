// One navigation for everyone. Every account has a personal legal agent and its
// chats; lawyers and firms use the same account, and also have a practice with
// the agents that act for them. On phones this is a drawer opened from the top
// bar, and behaves as a modal dialog while open.
import { useEffect, useRef, type KeyboardEvent, type ReactNode } from "react";
import { AtSign, Bell, Bot, Brain, Briefcase, Gauge, Handshake, Inbox, MessageSquare, MessagesSquare, Receipt, Scale, Send, Shield, SquarePen, UserSearch, Users, X } from "lucide-react";
import type { AccountRole } from "../lib/accountRole";
import { BrandMark } from "./BrandMark";
import { ThemeToggle } from "./ThemeToggle";
import type { MatterItem } from "../lib/api";
import { matterTitle } from "../lib/matters";

export type AppView = "chat" | "practice" | "directory" | "notifications" | "memory" | "budgets" | "handle" | "operator";
const PRACTICE_NAV = [
  { id: "inbox", label: "Inbox", icon: Inbox },
  { id: "agent", label: "Agents", icon: Bot },
  { id: "legal_agents", label: "Legal agents", icon: Scale },
  { id: "conversations", label: "Conversations", icon: MessagesSquare },
  { id: "connections", label: "Connections", icon: Handshake },
  { id: "referrals", label: "Referrals", icon: Send },
  { id: "billing", label: "Billing", icon: Receipt },
  { id: "team", label: "Team", icon: Users },
];

export function AppSidebar({
  matters, selectedId, view, role, practiceTab, practice, unreadNotifications = 0, isOperator = false, agent, coverage, open, onClose, onNewChat, onOpenMatter,
  onOpenPractice, onOpenDirectory, onOpenNotifications, onOpenMemory, onOpenBudgets, onOpenHandle, onOpenOperator, onSwitchRole,
  handle,
  guestCard,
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
  // The person's own private handle (D54), shown under "Your handle".
  onOpenHandle?: () => void;
  handle?: string | null;
  onOpenOperator?: () => void;
  // Personal accounts can set up a practice; a professional without an agent yet
  // can go back to personal use.
  onSwitchRole: (role: AccountRole) => void;
  // Signed-out visitors: a card asking them to sign in to keep their chats,
  // shown in place of the account section.
  guestCard?: ReactNode;
}) {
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
      aria-label="Navigation" onKeyDown={onKeyDown}
      {...(open ? { role: "dialog", "aria-modal": true } : {})}>
      <div className="sidebar-head">
        <BrandMark />
        {open && <button className="icon-btn sidebar-close" aria-label="Close menu" onClick={onClose}>
          <X size={18} aria-hidden="true" />
        </button>}
      </div>
      <button className="secondary new-chat" onClick={onNewChat}>
        <SquarePen size={16} aria-hidden="true" /> New chat
      </button>

      {role === "professional" && <>
      <nav className="sidebar-section" aria-label="Your practice">
        <h2 className="sidebar-heading">Your Practice</h2>
        <ul className="nav-list">
          {PRACTICE_NAV.map(({ id, label, icon: Icon }) => (
            <li key={id}>
              <button className="nav-item" aria-current={view === "practice" && practiceTab === id ? "page" : undefined}
                onClick={() => onOpenPractice(id)}>
                <Icon size={15} aria-hidden="true" />
                <span className="nav-label">{label}</span>
                {id === "inbox" && practice && practice.awaitingReview > 0 && (
                  <span className="tab-count" aria-label={`${practice.awaitingReview} awaiting review`}>
                    {practice.awaitingReview}
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
      </nav>
      </>}
      <nav className="sidebar-section" aria-label="Your chats">
        <h2 className="sidebar-heading">{role === "professional" ? "My Own Chats" : "Chats"}</h2>
        {matters === null && <div className="nav-skeleton" role="status">
          <span className="sr-only">Loading your chats</span>
          <span aria-hidden="true" /><span aria-hidden="true" /><span aria-hidden="true" />
        </div>}
        {matters && matters.length === 0 && <p className="sidebar-empty">Your conversations will appear here.</p>}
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
          <span className="nav-label">Find a lawyer</span>
        </button>
      </nav>
      {guestCard ?? <nav className="sidebar-section" aria-label="Account">
        <h2 className="sidebar-heading">Account</h2>
        {onOpenNotifications && (
          <button
            className="nav-item"
            aria-current={view === "notifications" ? "page" : undefined}
            onClick={onOpenNotifications}
          >
            <Bell size={15} aria-hidden="true" />
            <span className="nav-label">Notifications</span>
            {unreadNotifications > 0 && (
              <span className="tab-count" aria-label={`${unreadNotifications} unread notifications`}>
                {unreadNotifications}
              </span>
            )}
          </button>
        )}
        {onOpenMemory && (
          <button className="nav-item" aria-current={view === "memory" ? "page" : undefined} onClick={onOpenMemory}>
            <Brain size={15} aria-hidden="true" />
            <span className="nav-label">What my agent remembers</span>
          </button>
        )}
        {onOpenHandle && (
          <button className="nav-item" aria-current={view === "handle" ? "page" : undefined} onClick={onOpenHandle}>
            <AtSign size={15} aria-hidden="true" />
            <span className="nav-label">Your handle
              {handle && <span className="nav-sub">@{handle}</span>}</span>
          </button>
        )}
        <button
          className="nav-item"
          aria-current={view === "budgets" ? "page" : undefined}
          onClick={() => onOpenBudgets?.()}
        >
          <Gauge size={15} aria-hidden="true" />
          <span className="nav-label">Usage &amp; budgets</span>
        </button>
        {isOperator === true && (
          <button
            className="nav-item"
            aria-current={view === "operator" ? "page" : undefined}
            onClick={() => onOpenOperator?.()}
          >
            <Shield size={15} aria-hidden="true" />
            <span className="nav-label">Operator console</span>
          </button>
        )}
      </nav>}
      <div className="sidebar-footer">
        {role === "personal" && <button className="nav-item nav-item-practice" onClick={() => onSwitchRole("professional")}>
          <Briefcase size={15} aria-hidden="true" />
          <span className="nav-label">Are you a lawyer or firm?
            <span className="nav-sub">Set up your practice</span></span>
        </button>}
        {role === "professional" && (!practice || practice.agents === 0) && (
          <button className="link-btn sidebar-switch" onClick={() => onSwitchRole("personal")}>
            Use Recourse for my own matters only
          </button>
        )}
        {agent}
        {coverage}
        <ThemeToggle />
      </div>
    </aside>
  </>;
}
