// Settings (.kiro/drafts/multilingual, Requirement 3): Language, Theme and Your
// Agent. Every change applies at once, with no Save button. The language is
// saved to the account; the theme stays on this device.
import { useEffect, useRef, type KeyboardEvent } from "react";
import { Check, X } from "lucide-react";
import { isolate, selectableLanguages, setLanguage, useLanguage, useT } from "../i18n/i18n";
import { clerkSupportsLanguage } from "../i18n/clerkLocalization";
import type { LanguageCode } from "../i18n/languages";
import { languageName } from "../lib/translation";
import type { AgentAppearance } from "../lib/agentAppearance";
import { Avatar } from "./Avatar";
import { ThemeToggle } from "./ThemeToggle";

export function SettingsDialog({ agentName, look, onChangeLook, onLanguageChosen, onClose }: {
  agentName: string | null;
  look?: AgentAppearance;
  onChangeLook?: () => void;
  onLanguageChosen?: (code: LanguageCode) => void;
  onClose: () => void;
}) {
  const t = useT();
  const { language } = useLanguage();
  const panel = useRef<HTMLDivElement | null>(null);
  const languages = selectableLanguages();

  useEffect(() => {
    const opener = typeof document !== "undefined" ? document.activeElement as HTMLElement | null : null;
    panel.current?.querySelector<HTMLElement>(".dialog-close")?.focus();
    return () => opener?.focus?.();
  }, []);

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === "Escape") { e.preventDefault(); onClose(); return; }
    if (e.key !== "Tab" || !panel.current) return;
    const focusable = Array.from(panel.current.querySelectorAll<HTMLElement>("button:not([disabled])"));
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
        {!clerkSupportsLanguage(language) && (
          <p className="settings-note">{t("settings.signInEnglishNote")}</p>
        )}
      </section>}

      <section className="settings-section" aria-labelledby="settings-theme">
        <h3 id="settings-theme">{t("settings.theme")}</h3>
        <ThemeToggle labelled />
      </section>

      {agentName && <section className="settings-section" aria-labelledby="settings-agent">
        <h3 id="settings-agent">{t("settings.agent")}</h3>
        <div className="settings-agent">
          <Avatar kind="own-agent" name={agentName} size="md" appearance={look} />
          <div>
            <p className="settings-agent-name">{agentName}</p>
            <p className="settings-note">{t("settings.agentNote", { agent: agentName })}</p>
          </div>
          {onChangeLook && <button type="button" className="secondary" onClick={onChangeLook}>
            {t("settings.changeLook")}</button>}
        </div>
      </section>}
    </div>
  </>;
}
