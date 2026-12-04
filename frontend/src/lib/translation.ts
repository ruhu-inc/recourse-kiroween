// Translating text in a chat (.kiro/drafts/multilingual, Requirement 11).
// A translation is asked for, never automatic (except where the person turned
// it on for lawyers' messages), and the original stays the text that counts.
// Results are cached for the page, so switching back and forth doesn't
// translate again.
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, type TranslationView } from "./api";
import { getLanguage } from "../i18n/i18n";

export interface TranslationScope {
  /** The matter the text is shown in; translation is asked for within it. */
  matterId: string | null;
  /** Chat-ready languages, from the account. */
  languages: string[];
  /** False for guests and anywhere text is shared, quoted or approved. */
  enabled: boolean;
  /** The language the person's own agent replies in, when known. */
  agentLanguage: string | null;
  /** Translate lawyers' messages into the person's language as they show. */
  autoPeers: boolean;
}

export const TranslationContext = createContext<TranslationScope>({
  matterId: null, languages: [], enabled: false, agentLanguage: null, autoPeers: false,
});
export const useTranslationScope = () => useContext(TranslationContext);

/** The person's language first, then the other chat-ready languages, leaving
 *  out the one the text is already in (Requirement 11.2). */
export function translationTargets(languages: string[], own: string, shownIn: string | null): string[] {
  const usable = languages.filter((code) => code !== shownIn);
  return [...usable.filter((code) => code === own), ...usable.filter((code) => code !== own)];
}

// Common short words of each language Recourse knows, to tell which one a
// message is written in when nothing records it (a firm's reply). Used only to
// avoid offering a translation into the language the text is already in.
const COMMON_WORDS: Record<string, ReadonlySet<string>> = {
  en: new Set("the and of to in is you that it for we are with this our your be on have please will can".split(" ")),
  fr: new Set("le la les des et est une un du nous vous pour que qui dans pas sur avec votre notre il elle".split(" ")),
  pt: new Set("o os as um uma do da dos das é que não para com você nós seu sua em por no na".split(" ")),
  sw: new Set("na ya wa kwa ni za katika kuwa hii sisi wewe tafadhali una yako ili hapa kama lakini".split(" ")),
};

/** The language a text is clearly written in, or null when it can't tell. */
export function guessLanguage(text: string): string | null {
  const letters = text.match(/\p{L}/gu) ?? [];
  if (letters.length === 0) return null;
  const arabic = letters.filter((ch) => /[\u0600-\u06FF]/.test(ch)).length;
  if (arabic / letters.length > 0.3) return "ar";
  const words = text.toLocaleLowerCase().match(/\p{L}+/gu) ?? [];
  if (words.length < 4) return null;
  const scores = Object.entries(COMMON_WORDS)
    .map(([code, set]) => [code, words.filter((w) => set.has(w)).length] as const)
    .sort((a, b) => b[1] - a[1]);
  const [best, second] = scores;
  return best[1] >= 2 && best[1] >= 2 * second[1] ? best[0] : null;
}

/** A language's name in the interface language ("French", "Français"). */
export function languageName(code: string, inLanguage: string = getLanguage()): string {
  try {
    const name = new Intl.DisplayNames([inLanguage], { type: "language" }).of(code);
    return name ? name.charAt(0).toLocaleUpperCase(inLanguage) + name.slice(1) : code;
  } catch {
    return code;
  }
}

type Done = Pick<TranslationView, "text" | "source_language" | "same_language" | "target_language">;
const cache = new Map<string, Done>();
const inflight = new Map<string, Promise<Done>>();
const POLL_MS = 1200;
const GIVE_UP_MS = 90_000;

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export class TranslationFailed extends Error {
  constructor(public code: string) { super(code); }
}

async function run(matterId: string, text: string, target: string): Promise<Done> {
  let view = await api.translate({
    matter_id: matterId, text, target_language: target, client_request_id: crypto.randomUUID(),
  });
  const started = Date.now();
  while (view.state === "queued" || view.state === "running") {
    if (Date.now() - started > GIVE_UP_MS) throw new TranslationFailed("timeout");
    await wait(POLL_MS);
    view = await api.translation(view.id);
  }
  if (view.state !== "done" || view.text == null) throw new TranslationFailed(view.error_code ?? "failed");
  return view;
}

/** Translates once per text and target, sharing a request already under way. */
export function translateText(matterId: string, text: string, target: string): Promise<Done> {
  const key = `${target}\u0000${text}`;
  const hit = cache.get(key);
  if (hit) return Promise.resolve(hit);
  let pending = inflight.get(key);
  if (!pending) {
    pending = run(matterId, text, target)
      .then((done) => { cache.set(key, done); return done; })
      .finally(() => inflight.delete(key));
    inflight.set(key, pending);
  }
  return pending;
}

export type MessageTranslation =
  | { state: "original" }
  | { state: "translating"; target: string }
  | { state: "translated"; target: string; text: string; from: string | null; same: boolean }
  | { state: "failed"; target: string };

/** The translation state of one message. `auto` translates it into the
 *  person's language as soon as it shows (lawyers' messages, when switched on). */
export function useMessageTranslation(text: string, auto = false) {
  const scope = useTranslationScope();
  const [state, setState] = useState<MessageTranslation>({ state: "original" });
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => { live.current = false; };
  }, []);

  const translate = useCallback((target: string) => {
    if (!scope.matterId) return;
    setState({ state: "translating", target });
    translateText(scope.matterId, text, target).then(
      (done) => {
        if (live.current) setState({ state: "translated", target, text: done.text ?? text,
          from: done.source_language, same: done.same_language });
      },
      () => { if (live.current) setState({ state: "failed", target }); },
    );
  }, [scope.matterId, text]);

  const own = getLanguage();
  const autoApplied = useRef(false);
  useEffect(() => {
    if (auto && scope.enabled && scope.languages.includes(own)) {
      autoApplied.current = true;
      translate(own);
    } else if (!auto && autoApplied.current) {
      // The switch was turned off: back to the originals.
      autoApplied.current = false;
      setState({ state: "original" });
    }
  }, [auto, scope.enabled, own, translate, scope.languages]);

  return { state, translate, showOriginal: () => setState({ state: "original" }) };
}
