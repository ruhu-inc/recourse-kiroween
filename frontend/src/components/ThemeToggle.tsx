import { useState } from "react";
import { applyTheme, readTheme, type ThemePreference } from "../lib/theme";
import { useT, type MessageKey } from "../i18n/i18n";

const OPTIONS: Array<{ value: ThemePreference; label: MessageKey; icon: JSX.Element }> = [
  {
    value: "system", label: "settings.themeSystem",
    icon: <path d="M3 5.5A1.5 1.5 0 0 1 4.5 4h11A1.5 1.5 0 0 1 17 5.5v7a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 12.5v-7ZM7 16.5h6M10 14v2.5" />,
  },
  {
    value: "light", label: "settings.themeLight",
    icon: <><circle cx="10" cy="10" r="3.25" /><path d="M10 2.5v1.75M10 15.75v1.75M2.5 10h1.75M15.75 10h1.75M4.7 4.7l1.24 1.24M14.06 14.06l1.24 1.24M4.7 15.3l1.24-1.24M14.06 5.94l1.24-1.24" /></>,
  },
  {
    value: "dark", label: "settings.themeDark",
    icon: <path d="M16.5 12.2A6.75 6.75 0 0 1 7.8 3.5a6.75 6.75 0 1 0 8.7 8.7Z" />,
  },
];

// Segmented control for the colour theme: follow the system, or pin light/dark.
// With `labelled`, each option shows its name beside the icon (in Settings).
export function ThemeToggle({ labelled = false }: { labelled?: boolean }) {
  const t = useT();
  const [theme, setTheme] = useState<ThemePreference>(readTheme);
  return (
    <div className={labelled ? "theme-toggle theme-toggle-labelled" : "theme-toggle"} role="radiogroup"
      aria-label={t("settings.themeGroup")}>
      {OPTIONS.map((o) => (
        <button
          key={o.value}
          type="button"
          className="theme-option"
          role="radio"
          aria-checked={theme === o.value}
          aria-label={t(o.label)}
          title={t(o.label)}
          onClick={() => { applyTheme(o.value); setTheme(o.value); }}
        >
          <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor"
            strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            {o.icon}
          </svg>
          {labelled && <span>{t(o.label)}</span>}
        </button>
      ))}
    </div>
  );
}
