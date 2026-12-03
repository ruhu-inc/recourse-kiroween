// The account row at the bottom of the menu, and the menu it opens: who is
// signed in, Settings, Language, usage, memory, the practice, help and
// coverage, and signing out. Language and Help open as a second panel inside
// the same menu, which also works in the phone drawer. Signed-out visitors get
// a Language row that opens the language panel on its own.
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import {
  Brain, Briefcase, Check, ChevronLeft, ChevronRight, ChevronsUpDown, Gauge, Globe, LifeBuoy, LogOut,
  Settings, Shield,
} from "lucide-react";
import { isolate, selectableLanguages, setLanguage, useLanguage, useT } from "../i18n/i18n";
import { languageInfo, type LanguageCode } from "../i18n/languages";
import { initials, useIdentity } from "../lib/identity";
import { languageName } from "../lib/translation";
import type { AccountRole } from "../lib/accountRole";
import { chosenAgentName } from "../lib/agentName";
import { HelpFaq } from "./HelpFaq";

type Panel = "main" | "language" | "help" | "practice";

export interface AccountMenuProps {
  /** "account": the signed-in row; "language": a signed-out visitor's Language row. */
  mode?: "account" | "language";
  role?: AccountRole;
  hasPracticeAgents?: boolean;
  isOperator?: boolean;
  agentName?: string;
  coverage?: { jurisdictions: string[]; note: string } | null;
  onOpenSettings?: () => void;
  onOpenBudgets?: () => void;
  onOpenMemory?: () => void;
  onOpenOperator?: () => void;
  onSwitchRole?: (role: AccountRole) => void;
  onLanguageChosen?: (code: LanguageCode) => void;
}

export function AccountMenu({
  mode = "account", role = "personal", hasPracticeAgents = false, isOperator = false, agentName,
  coverage = null, onOpenSettings, onOpenBudgets, onOpenMemory, onOpenOperator, onSwitchRole, onLanguageChosen,
}: AccountMenuProps) {
  const t = useT();
  const { language } = useLanguage();
  const identity = useIdentity();
  const [open, setOpen] = useState(false);
  const [panel, setPanel] = useState<Panel>(mode === "language" ? "language" : "main");
  const root = useRef<HTMLDivElement | null>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  const menuId = useId();
  // Language appears once there's more than one to choose (only English is
  // offered until a translation is reviewed).
  const multilingual = selectableLanguages().length > 1;

  useEffect(() => {
    if (!open || typeof document === "undefined") return;
    const onDown = (e: MouseEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  useEffect(() => {
    if (open) root.current?.querySelector<HTMLElement>(".account-menu [role=menuitem], .account-menu [role=menuitemradio]")
      ?.focus({ preventScroll: true });
  }, [open, panel]);

  function toggle() {
    setPanel(mode === "language" ? "language" : "main");
    setOpen((v) => !v);
  }

  function close() {
    setOpen(false);
    trigger.current?.focus();
  }

  function run(action?: () => void) {
    return () => { setOpen(false); action?.(); };
  }

  function onKeyDown(e: KeyboardEvent) {
    const items = Array.from(root.current?.querySelectorAll<HTMLElement>(
      ".account-menu [role=menuitem], .account-menu [role=menuitemradio]") ?? []);
    const index = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === "Escape") { e.preventDefault(); close(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); items[(index + 1) % items.length]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); items[(index - 1 + items.length) % items.length]?.focus(); }
    else if (e.key === "ArrowLeft" && panel !== "main" && mode === "account") { e.preventDefault(); setPanel("main"); }
  }

  const item = (icon: ReactNode, label: string, onClick: () => void, end?: ReactNode) => (
    <button type="button" role="menuitem" className="account-menu-item" onClick={onClick}>
      <span className="account-menu-icon" aria-hidden="true">{icon}</span>
      <span className="account-menu-label">{label}</span>
      {end && <span className="account-menu-end">{end}</span>}
    </button>
  );
  const back = mode === "account" && (
    <button type="button" role="menuitem" className="account-menu-item account-menu-back" onClick={() => setPanel("main")}>
      <span className="account-menu-icon" aria-hidden="true"><ChevronLeft size={16} className="flip-rtl" /></span>
      <span className="account-menu-label">{t("account.back")}</span>
    </button>
  );

  const main = <>
    {identity.email && <p className="account-menu-email">{identity.email}</p>}
    {item(<Settings size={16} />, t("account.settings"), run(onOpenSettings))}
    {multilingual && item(<Globe size={16} />, t("account.language"), () => setPanel("language"),
      <>{languageInfo(language).name}<ChevronRight size={15} aria-hidden="true" className="flip-rtl" /></>)}
    {onOpenBudgets && item(<Gauge size={16} />, t("account.usage"), run(onOpenBudgets))}
    {onOpenMemory && item(<Brain size={16} />,
      // An unnamed agent's default name reads like a placeholder ("What Personal agent Remembers").
      chosenAgentName(agentName) ? t("account.remembers", { agent: chosenAgentName(agentName)! }) : t("account.yourAgentRemembers"),
      run(onOpenMemory))}
    {isOperator && onOpenOperator && item(<Shield size={16} />, t("account.operator"), run(onOpenOperator))}
    <div className="account-menu-sep" role="separator" />
    {role === "personal" && onSwitchRole
      && item(<Briefcase size={16} />, t("account.setUpPractice"), () => setPanel("practice"))}
    {role === "professional" && !hasPracticeAgents && onSwitchRole
      && item(<Briefcase size={16} />, t("account.ownMattersOnly"), run(() => onSwitchRole("personal")))}
    {item(<LifeBuoy size={16} />, t("account.help"), () => setPanel("help"),
      <ChevronRight size={15} aria-hidden="true" className="flip-rtl" />)}
    {identity.signOut && <>
      <div className="account-menu-sep" role="separator" />
      {item(<LogOut size={16} className="flip-rtl" />, t("account.signOut"), run(identity.signOut))}
    </>}
  </>;

  const languages = <>
    {back}
    <p className="account-menu-heading">{t("account.language")}</p>
    {selectableLanguages().map((l) => (
      <button key={l.code} type="button" role="menuitemradio" aria-checked={l.code === language}
        className="account-menu-item" lang={l.code} onClick={() => {
          setOpen(false);
          if (l.code !== language) void setLanguage(l.code, { persist: true }).then(() => onLanguageChosen?.(l.code));
        }}>
        <span className="account-menu-label">{l.offered ? <bdi>{l.name}</bdi> : t("language.inReview", { name: isolate(l.name) })}</span>
        <span className="account-menu-end">
          {l.code === language ? <Check size={15} aria-hidden="true" /> : l.code !== "en" && languageName(l.code)}
        </span>
      </button>
    ))}
  </>;

  const help = <>
    {back}
    <div className="account-menu-text"><HelpFaq /></div>
    <div className="account-menu-sep" role="separator" />
    <p className="account-menu-heading">{t("account.coverage")}</p>
    <p className="account-menu-text">
      {coverage?.jurisdictions.length ? coverage.jurisdictions.join(", ") : t("nav.noCoverage")}
    </p>
    {coverage?.note && <p className="account-menu-text muted">{coverage.note}</p>}
    <div className="account-menu-sep" role="separator" />
    <a role="menuitem" className="account-menu-item" href="/privacy-policy/">
      <span className="account-menu-label">{t("home.privacy")}</span></a>
    <a role="menuitem" className="account-menu-item" href="/terms-of-service/">
      <span className="account-menu-label">{t("home.terms")}</span></a>
  </>;

  // Setting up a practice changes the sidebar, so it is asked first (manual test B4).
  const practice = <>
    {back}
    <p className="account-menu-heading">{t("account.practiceConfirmTitle")}</p>
    <p className="account-menu-text">{t("account.practiceConfirmBody")}</p>
    <div className="account-menu-sep" role="separator" />
    {item(<Briefcase size={16} />, t("account.practiceConfirmYes"), run(() => onSwitchRole?.("professional")))}
    {item(<ChevronLeft size={16} className="flip-rtl" />, t("account.practiceConfirmNo"), () => setPanel("main"))}
  </>;

  const name = identity.name || identity.email || t("account.you");
  if (mode === "language" && !multilingual) return null;
  return (
    <div className="account" ref={root} onKeyDown={open ? onKeyDown : undefined}>
      {open && <div id={menuId} className="account-menu" role="menu"
        aria-label={mode === "language" ? t("account.language") : t("account.open")}>
        {panel === "main" ? main : panel === "language" ? languages : panel === "practice" ? practice : help}
      </div>}
      {mode === "account" ? (
        <button ref={trigger} type="button" className="account-row" aria-haspopup="menu" aria-expanded={open}
          aria-controls={open ? menuId : undefined} title={t("account.open")} onClick={toggle}>
          {identity.imageUrl
            ? <img className="account-avatar" src={identity.imageUrl} alt="" />
            : <span className="account-avatar" aria-hidden="true">{initials(identity.name, identity.email)}</span>}
          <span className="account-row-text">
            <span className="account-row-name">{name}</span>
            <span className="account-row-sub">{role === "professional" ? t("account.professional") : t("account.personal")}</span>
          </span>
          <ChevronsUpDown size={15} aria-hidden="true" className="account-row-chevron" />
        </button>
      ) : (
        <button ref={trigger} type="button" className="account-menu-item account-language-row" aria-haspopup="menu"
          aria-expanded={open} aria-controls={open ? menuId : undefined} onClick={toggle}>
          <span className="account-menu-icon" aria-hidden="true"><Globe size={16} /></span>
          <span className="account-menu-label">{t("account.language")}</span>
          <span className="account-menu-end">{languageInfo(language).name}
            <ChevronRight size={15} aria-hidden="true" className="flip-rtl" /></span>
        </button>
      )}
    </div>
  );
}
