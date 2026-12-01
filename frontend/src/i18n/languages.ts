// The languages Recourse knows (.kiro/drafts/multilingual, Requirement 1).
// `backend/app/services/languages.py` mirrors this list; a backend test checks
// that the two agree, so keep each entry on one line in this exact form.
//
// `offered` puts a language in the picker. A language is offered only once its
// catalogue is complete and a fluent reviewer has approved it (Requirement 1.4).
// Until then it can be opened in preview with `?lang=<code>&preview=1`.
// Languages are shown by their own names, never by flags (Requirement 1.3).

export type LanguageCode = "en" | "fr" | "pt" | "ar" | "sw";

export interface Language {
  code: LanguageCode;
  name: string; // in the language itself
  english: string;
  dir: "ltr" | "rtl";
  offered: boolean;
}

export const LANGUAGES: readonly Language[] = [
  { code: "en", name: "English", english: "English", dir: "ltr", offered: true },
  { code: "fr", name: "Français", english: "French", dir: "ltr", offered: false },
  { code: "pt", name: "Português", english: "Portuguese", dir: "ltr", offered: false },
  { code: "ar", name: "العربية", english: "Arabic", dir: "rtl", offered: false },
  { code: "sw", name: "Kiswahili", english: "Swahili", dir: "ltr", offered: false },
];

export function isKnownLanguage(code: string): code is LanguageCode {
  return LANGUAGES.some((l) => l.code === code);
}

export function languageInfo(code: LanguageCode): Language {
  return LANGUAGES.find((l) => l.code === code) ?? LANGUAGES[0];
}

// The first language in the browser's list that can be used, matching on the
// primary subtag ("fr-SN" matches "fr"). Never from location (Requirement 2.3).
export function matchBrowserLanguage(
  preferred: readonly string[], usable: (code: LanguageCode) => boolean,
): LanguageCode | null {
  for (const tag of preferred) {
    const primary = tag.toLowerCase().split("-")[0];
    if (isKnownLanguage(primary) && usable(primary)) return primary;
  }
  return null;
}
