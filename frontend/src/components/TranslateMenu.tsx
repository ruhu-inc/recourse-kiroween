// The Translate icon in a message's action row, beside Copy, and its
// "Translate to" list (.kiro/drafts/multilingual, Requirement 11.1–11.2).
// The person's language comes first; the language the text is shown in is
// left out. On narrow screens the list is a sheet from the bottom. Arrow keys
// move through it, Enter chooses and Esc closes it.
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { Languages } from "lucide-react";
import { getLanguage, useT } from "../i18n/i18n";
import { isKnownLanguage, languageInfo } from "../i18n/languages";
import { languageName, translationTargets } from "../lib/translation";

const NARROW = "(max-width: 700px)";

function ownName(code: string): { name: string; english: string } {
  if (isKnownLanguage(code)) {
    const info = languageInfo(code);
    return { name: info.name, english: languageName(code) };
  }
  return { name: languageName(code, code), english: languageName(code) };
}

export function TranslateMenu({ languages, shownIn, active, from, onPick, onOriginal }: {
  /** Chat-ready languages. */
  languages: string[];
  /** The language the text is shown in now, when known. */
  shownIn: string | null;
  /** True while a translation is shown (the icon stays highlighted). */
  active: boolean;
  /** The original's language, when known ("From French" on the sheet). */
  from: string | null;
  onPick: (code: string) => void;
  onOriginal: () => void;
}) {
  const t = useT();
  const own = getLanguage();
  const [open, setOpen] = useState(false);
  const [narrow, setNarrow] = useState(false);
  // Opens upwards when the chat's scroll area has no room below the icon.
  const [up, setUp] = useState(false);
  const button = useRef<HTMLButtonElement | null>(null);
  const list = useRef<HTMLDivElement | null>(null);
  const menuId = useId();
  const titleId = useId();
  // The original's language is reached through "Show original", not translated into.
  const targets = translationTargets(languages, own, shownIn).filter((code) => !active || code !== from);

  useEffect(() => {
    if (!open || typeof document === "undefined") return;
    setNarrow(typeof window !== "undefined" && Boolean(window.matchMedia?.(NARROW).matches));
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (!list.current?.contains(target) && !button.current?.contains(target)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  useEffect(() => {
    if (!open) { setUp(false); return; }
    const menu = list.current;
    if (menu && !narrow && typeof window !== "undefined") {
      const frame = (button.current?.closest(".timeline") ?? document.documentElement).getBoundingClientRect();
      const below = Math.min(frame.bottom, window.innerHeight);
      const anchor = button.current?.getBoundingClientRect();
      if (anchor && anchor.bottom + menu.offsetHeight + 8 > below && anchor.top - menu.offsetHeight - 8 > frame.top) {
        setUp(true);
      }
    }
    menu?.querySelector<HTMLElement>("[role=menuitem]")?.focus({ preventScroll: true });
  }, [open, narrow]);

  if (targets.length === 0 && !active) return null;

  function close(returnFocus = true) {
    setOpen(false);
    if (returnFocus) button.current?.focus();
  }

  function onKeyDown(e: KeyboardEvent) {
    const items = Array.from(list.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? []);
    const index = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === "Escape") { e.preventDefault(); close(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); items[(index + 1) % items.length]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); items[(index - 1 + items.length) % items.length]?.focus(); }
    else if (e.key === "Home") { e.preventDefault(); items[0]?.focus(); }
    else if (e.key === "End") { e.preventDefault(); items[items.length - 1]?.focus(); }
    else if (e.key === "Tab") close(false);
  }

  const choose = (code: string) => { close(); onPick(code); };
  const menu = (
    <div ref={list} id={menuId} role="menu" aria-labelledby={titleId} onKeyDown={onKeyDown}
      className={narrow ? "translate-sheet" : up ? "translate-menu translate-menu-up" : "translate-menu"}>
      {narrow && <span className="translate-grab" aria-hidden="true" />}
      <p id={titleId} className="translate-title">{t("translate.menuTitle")}</p>
      {narrow && from && <p className="translate-from">{t("translate.fromLanguage", { language: languageName(from) })}</p>}
      {targets.map((code, i) => {
        const { name, english } = ownName(code);
        const mine = code === own;
        return <div key={code}>
          {i === 1 && targets[0] === own && <div className="translate-sep" role="separator" />}
          <button type="button" role="menuitem" tabIndex={-1} lang={code} className="translate-item"
            onClick={() => choose(code)}>
            <span dir="auto">{name}</span>
            <small>{mine ? t("translate.yourLanguage") : english !== name ? english : ""}</small>
          </button>
        </div>;
      })}
      {active && <>
        <div className="translate-sep" role="separator" />
        <button type="button" role="menuitem" tabIndex={-1} className="translate-item"
          onClick={() => { close(); onOriginal(); }}>
          <span>{t("translate.showOriginal")}</span>
          {from && <small>{languageName(from)}</small>}
        </button>
      </>}
    </div>
  );

  return <span className="translate-anchor">
    <button ref={button} type="button" className={active ? "answer-icon-btn is-active" : "answer-icon-btn"}
      aria-label={t("translate.action")} title={t("translate.action")} aria-haspopup="menu"
      aria-expanded={open} aria-controls={open ? menuId : undefined} onClick={() => setOpen((v) => !v)}>
      <Languages size={15} aria-hidden="true" />
    </button>
    {open && (narrow
      ? <><div className="translate-backdrop" aria-hidden="true" onClick={() => close()} />{menu}</>
      : menu)}
  </span>;
}
