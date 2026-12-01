// The language picker (.kiro/drafts/multilingual, Requirement 3). A native
// select: accessible, and a proper list on phones. Each language is shown in
// its own name. Switching keeps whatever the person has typed, because only
// the text around it changes.
import { Languages } from "lucide-react";
import { useId } from "react";
import { languageInfo, type LanguageCode } from "./languages";
import { isolate, selectableLanguages, setLanguage, useLanguage, useT } from "./i18n";

export function LanguagePicker({ onChosen, compact = false }: {
  // Called after a change the person made, so a signed-in account can save it.
  onChosen?: (code: LanguageCode) => void;
  compact?: boolean;
}) {
  const t = useT();
  const { language } = useLanguage();
  const id = useId();
  const options = selectableLanguages();
  if (options.length < 2) return null;
  return (
    <label className={compact ? "language-picker language-picker-compact" : "language-picker"} htmlFor={id}>
      <Languages size={15} aria-hidden="true" />
      <span className={compact ? "sr-only" : "language-picker-label"}>{t("language.label")}</span>
      <select id={id} value={language} onChange={(e) => {
        const code = e.target.value as LanguageCode;
        void setLanguage(code, { persist: true }).then(() => onChosen?.(code));
      }}>
        {options.map((l) => (
          <option key={l.code} value={l.code} lang={l.code} dir={l.dir}>
            {l.offered ? l.name : t("language.inReview", { name: isolate(l.name) })}
          </option>
        ))}
      </select>
    </label>
  );
}

// Shown across the top while a language that isn't offered yet is open in
// preview (Requirement 10).
export function PreviewBanner() {
  const t = useT();
  const { language, preview } = useLanguage();
  if (!preview || languageInfo(language).offered) return null;
  return <div className="language-preview" role="status">
    {t("language.previewBanner", { name: languageInfo(language).name })}
  </div>;
}
