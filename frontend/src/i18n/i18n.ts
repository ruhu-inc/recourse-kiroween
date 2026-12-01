// Interface translation (.kiro/drafts/multilingual). One small module instead
// of a library: lookup, `{name}` parameters, CLDR plurals through
// Intl.PluralRules, and Intl date and number formatting. Catalogues are typed
// against English, so a missing or extra key is a compile error.
import { useSyncExternalStore } from "react";
import { en } from "./messages/en";
import {
  isKnownLanguage, LANGUAGES, languageInfo, matchBrowserLanguage, type Language, type LanguageCode,
} from "./languages";

export type PluralForms = {
  zero?: string; one?: string; two?: string; few?: string; many?: string; other: string;
};
type Widen<T> = T extends string ? string
  : T extends { other: string } ? PluralForms
  : { [K in keyof T]: Widen<T[K]> };
/** The shape every catalogue must have: English's keys, any wording. */
export type Catalogue = Widen<typeof en>;
type Leaves<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string | { other: string } ? `${P}${K}` : Leaves<T[K], `${P}${K}.`>
}[keyof T & string];
export type MessageKey = Leaves<typeof en>;
export type Params = Record<string, string | number>;

const STORAGE_KEY = "recourse.language";
const ENGLISH = en as Catalogue;

const loaders: Record<Exclude<LanguageCode, "en">, () => Promise<Catalogue>> = {
  fr: () => import("./messages/fr").then((m) => m.fr),
  pt: () => import("./messages/pt").then((m) => m.pt),
  ar: () => import("./messages/ar").then((m) => m.ar),
  sw: () => import("./messages/sw").then((m) => m.sw),
};

let language: LanguageCode = "en";
let catalogue: Catalogue = ENGLISH;
let preview = false;
let version = 0;
const listeners = new Set<() => void>();

function walk(source: unknown, key: string): string | PluralForms | undefined {
  let node: unknown = source;
  for (const part of key.split(".")) {
    if (node == null || typeof node !== "object") return undefined;
    node = (node as Record<string, unknown>)[part];
  }
  return typeof node === "string" || (node && typeof node === "object" && "other" in node)
    ? node as string | PluralForms : undefined;
}

export function formatNumber(value: number, options?: Intl.NumberFormatOptions): string {
  return new Intl.NumberFormat(language, options).format(value);
}

export function formatDate(value: Date | string | number, options?: Intl.DateTimeFormatOptions): string {
  return new Intl.DateTimeFormat(language, options).format(new Date(value));
}

function interpolate(text: string, params?: Params): string {
  if (!params) return text;
  return text.replace(/\{(\w+)\}/g, (whole, name: string) => {
    const value = params[name];
    if (value === undefined) return whole;
    return typeof value === "number" ? formatNumber(value) : value;
  });
}

/** Wraps text in Unicode isolates, so a name in another script (an Arabic
 *  language name in French text) keeps its own direction inside a sentence. */
export function isolate(text: string): string {
  return `\u2068${text}\u2069`;
}

/** The interface text for a key, in the current language. */
export function t(key: MessageKey, params?: Params): string {
  const value = walk(catalogue, key) ?? walk(ENGLISH, key) ?? key;
  if (typeof value === "string") return interpolate(value, params);
  const count = Number(params?.count ?? 0);
  const category = new Intl.PluralRules(language).select(count) as keyof PluralForms;
  return interpolate(value[category] ?? value.other, params);
}

export function getLanguage(): LanguageCode {
  return language;
}

export function isPreview(): boolean {
  return preview;
}

/** Languages the picker shows: offered ones, plus those in review in preview. */
export function selectableLanguages(): Language[] {
  return LANGUAGES.filter((l) => l.offered || preview || l.code === language);
}

function applyDocument() {
  if (typeof document === "undefined") return;
  document.documentElement.lang = language;
  document.documentElement.dir = languageInfo(language).dir;
}

function remember(code: LanguageCode) {
  try { localStorage.setItem(STORAGE_KEY, code); } catch { /* storage unavailable */ }
}

function stored(): string | null {
  try { return localStorage.getItem(STORAGE_KEY); } catch { return null; }
}

/** Switches the interface language. The catalogue loads before the switch, so
 *  a screen is never half in one language. */
export async function setLanguage(code: LanguageCode, options: { persist?: boolean } = {}): Promise<void> {
  const next = code === "en" ? ENGLISH : await loaders[code]();
  language = code;
  catalogue = next;
  applyDocument();
  if (options.persist && !preview) remember(code);
  version += 1;
  listeners.forEach((listener) => listener());
}

/** Which language to open in (Requirement 2): a `?lang=` link, then the saved
 *  choice, then the browser's languages, then English. Preview opens languages
 *  still in review. */
export function chooseInitialLanguage({ search, saved, browser }: {
  search: string; saved: string | null; browser: readonly string[];
}): { code: LanguageCode; preview: boolean; fromLink: boolean } {
  const params = new URLSearchParams(search);
  const asked = params.get("lang")?.toLowerCase().split("-")[0] ?? "";
  const wantsPreview = params.get("preview") === "1";
  if (isKnownLanguage(asked) && (languageInfo(asked).offered || wantsPreview)) {
    return { code: asked, preview: wantsPreview && !languageInfo(asked).offered, fromLink: true };
  }
  const usable = (code: LanguageCode) => languageInfo(code).offered;
  if (saved && isKnownLanguage(saved) && usable(saved)) return { code: saved, preview: false, fromLink: false };
  return { code: matchBrowserLanguage(browser, usable) ?? "en", preview: false, fromLink: false };
}

/** Called once before the first render. */
export async function initLanguage(): Promise<void> {
  if (typeof window === "undefined") return;
  const choice = chooseInitialLanguage({
    search: window.location.search, saved: stored(), browser: navigator.languages ?? [navigator.language],
  });
  preview = choice.preview;
  try {
    await setLanguage(choice.code, { persist: choice.fromLink });
  } catch {
    await setLanguage("en");
  }
}

/** After sign-in: the account's language wins once it was chosen; an account
 *  still on the default takes the language in use (Requirement 3.4). Returns the
 *  language to save to the account, if any. */
export function reconcileAccountLanguage(accountLanguage: string | undefined): LanguageCode | null {
  if (preview) return null;
  if (accountLanguage && accountLanguage !== "en" && isKnownLanguage(accountLanguage)
      && languageInfo(accountLanguage).offered) {
    if (accountLanguage !== language) void setLanguage(accountLanguage, { persist: true });
    return null;
  }
  return language !== "en" && accountLanguage !== language ? language : null;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

const snapshot = () => version;

/** Re-renders the component when the language changes, and returns `t`. */
export function useT(): typeof t {
  useSyncExternalStore(subscribe, snapshot, snapshot);
  return t;
}

export function useLanguage(): { language: LanguageCode; preview: boolean } {
  useSyncExternalStore(subscribe, snapshot, snapshot);
  return { language, preview };
}
