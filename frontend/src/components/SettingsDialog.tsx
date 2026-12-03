// Settings (.kiro/drafts/multilingual, Requirement 3): Language, Theme, Your
// Agent and Your Handle. Every change applies at once, with no Save button,
// except the agent's name, which is typed. The language is saved to the
// account; the theme stays on this device.
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Check, X } from "lucide-react";
import { isolate, selectableLanguages, setLanguage, useLanguage, useT } from "../i18n/i18n";
import type { LanguageCode } from "../i18n/languages";
import { languageName } from "../lib/translation";
import type { AgentAppearance } from "../lib/agentAppearance";
import { AGENT_NAME_MAX, agentInSentence, chosenAgentName } from "../lib/agentName";
import { friendlyError } from "../lib/errors";
import { Avatar } from "./Avatar";
import { ThemeToggle } from "./ThemeToggle";
import { HelpFaq } from "./HelpFaq";

export function SettingsDialog({ agentName, look, onChangeLook, onRenameAgent, handle, onOpenHandle,
  onLanguageChosen, onClose }: {
  // The agent's name as the API has it; the default name reads as "your agent".
  agentName: string | null;
  look?: AgentAppearance;
  onChangeLook?: () => void;
  // Saves the agent's new name (empty goes back to the default).
  onRenameAgent?: (name: string) => Promise<void>;
  // The person's own private handle, and the page where it can be changed.
  handle?: string | null;
  onOpenHandle?: () => void;
  onLanguageChosen?: (code: LanguageCode) => void;
  onClose: () => void;
}) {
  const t = useT();
  const { language } = useLanguage();
  const panel = useRef<HTMLDivElement | null>(null);
  const languages = selectableLanguages();
  const chosen = chosenAgentName(agentName);
  const shownName = chosen ?? t("chat.yourAgent");
  const [nameInput, setNameInput] = useState(chosen ?? "");
  const [nameBusy, setNameBusy] = useState(false);
  const [nameStatus, setNameStatus] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  async function saveName(e: FormEvent) {
    e.preventDefault();
    if (!onRenameAgent || nameBusy) return;
    setNameBusy(true); setNameStatus(null);
    try {
      await onRenameAgent(nameInput.trim());
      setNameStatus({ tone: "ok", text: t("settings.agentNameSaved") });
    } catch (err) {
      setNameStatus({ tone: "error", text: friendlyError(err) });
    } finally {
      setNameBusy(false);
    }
  }

  useEffect(() => {
    const opener = typeof document !== "undefined" ? document.activeElement as HTMLElement | null : null;
    panel.current?.querySelector<HTMLElement>(".dialog-close")?.focus();
    return () => opener?.focus?.();
  }, []);

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === "Escape") { e.preventDefault(); onClose(); return; }
    if (e.key !== "Tab" || !panel.current) return;
    const focusable = Array.from(panel.current.querySelectorAll<HTMLElement>(
      "button:not([disabled]), input:not([disabled]), summary, a[href]"));
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  return <>
    <div className="look-backdrop" aria-hidden="true" onClick={onClose} />
    <div className="look-dialog settings-dialog" role="dialog" aria-modal="true" aria-labelledby="settings-title"
      ref={panel} onKeyDown={onKeyDown}>
      <header className="look-head">
        <h2 id="settings-title">{t("settings.title")}</h2>
        <button type="button" className="icon-btn dialog-close" aria-label={t("common.close")} onClick={onClose}>
          <X size={18} aria-hidden="true" />
        </button>
      </header>

      {languages.length > 1 && <section className="settings-section" aria-labelledby="settings-language">
        <h3 id="settings-language">{t("account.language")}</h3>
        <p className="settings-note">{t("settings.languageNote")}</p>
        <div className="settings-languages" role="radiogroup" aria-labelledby="settings-language">
          {languages.map((l) => (
            <button key={l.code} type="button" role="radio" aria-checked={l.code === language} lang={l.code}
              className="settings-language" onClick={() => {
                if (l.code !== language) void setLanguage(l.code, { persist: true }).then(() => onLanguageChosen?.(l.code));
              }}>
              <span>{l.offered ? <bdi>{l.name}</bdi> : t("language.inReview", { name: isolate(l.name) })}</span>
              <small>{l.code === language ? <Check size={15} aria-hidden="true" /> : languageName(l.code)}</small>
            </button>
          ))}
        </div>
      </section>}

      <section className="settings-section" aria-labelledby="settings-theme">
        <h3 id="settings-theme">{t("settings.theme")}</h3>
        <ThemeToggle labelled />
      </section>

      {agentName && <section className="settings-section" aria-labelledby="settings-agent">
        <h3 id="settings-agent">{t("settings.agent")}</h3>
        <div className="settings-agent">
          <Avatar kind="own-agent" name={shownName} size="md" appearance={look} />
          <div>
            <p className="settings-agent-name">{shownName}</p>
            <p className="settings-note">{t("settings.agentNote", { agent: agentInSentence(agentName, t("chat.yourAgent")) })}</p>
          </div>
          {onChangeLook && <button type="button" className="secondary" onClick={onChangeLook}>
            {t("settings.changeLook")}</button>}
        </div>
        {onRenameAgent && <form className="settings-agent-rename" onSubmit={(e) => void saveName(e)}>
          <label className="field-label" htmlFor="settings-agent-name">{t("settings.agentNameLabel")}</label>
          <div className="settings-agent-rename-row">
            <input id="settings-agent-name" value={nameInput} maxLength={AGENT_NAME_MAX} autoComplete="off"
              placeholder={t("chat.yourAgent")} aria-describedby="settings-agent-name-note"
              onChange={(e) => { setNameInput(e.target.value); setNameStatus(null); }} />
            <button type="submit" className="secondary"
              disabled={nameBusy || nameInput.trim() === (chosen ?? "")}>{t("settings.saveName")}</button>
          </div>
          <p id="settings-agent-name-note" className="settings-note"
            role={nameStatus ? (nameStatus.tone === "error" ? "alert" : "status") : undefined}>
            {nameStatus?.text ?? t("settings.agentNameNote")}
          </p>
        </form>}
      </section>}

      {handle && onOpenHandle && <section className="settings-section" aria-labelledby="settings-handle">
        <h3 id="settings-handle">{t("settings.handle")}</h3>
        <p className="settings-note">{t("settings.handleNote", { handle: `@${handle}` })}</p>
        <button type="button" className="secondary" onClick={onOpenHandle}>{t("settings.changeHandle")}</button>
      </section>}

      <section className="settings-section" aria-labelledby="settings-help">
        <h3 id="settings-help">{t("help.title")}</h3>
        <HelpFaq />
      </section>
    </div>
  </>;
}
