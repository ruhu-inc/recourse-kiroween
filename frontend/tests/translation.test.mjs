import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

// Translating text in a chat (.kiro/drafts/multilingual, Requirement 11).
const require = createRequire(import.meta.url);

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}

function loadTranslation(api) {
  return loadSource("../src/lib/translation.ts", (id) => {
    if (id === "./api") return { api };
    return require(id);
  });
}

test("the person's language comes first, and the language the text is in is left out", () => {
  const { translationTargets } = loadTranslation({});
  assert.deepEqual(translationTargets(["en", "fr", "sw"], "sw", null), ["sw", "en", "fr"]);
  assert.deepEqual(translationTargets(["en", "fr", "sw"], "en", "fr"), ["en", "sw"]);
  assert.deepEqual(translationTargets(["en"], "en", "en"), []);
});

test("the language a message is clearly in is recognised, so it isn't offered as a target", () => {
  const { guessLanguage, translationTargets } = loadTranslation({});
  const english = "Yes, we handle deposit disputes in Lagos. A first consultation is with one of our lawyers.";
  assert.equal(guessLanguage(english), "en");
  assert.equal(guessLanguage("Oui, nous traitons les litiges de caution à Lagos. La première consultation est avec un avocat."), "fr");
  assert.equal(guessLanguage("Sim, tratamos de disputas de caução. A primeira consulta é com um advogado da nossa equipa."), "pt");
  assert.equal(guessLanguage("Ndiyo, tunashughulikia migogoro ya amana na tafadhali tuma jina lako kwa sisi."), "sw");
  assert.equal(guessLanguage("نعم، نتعامل مع نزاعات الودائع في لاغوس."), "ar");
  assert.equal(guessLanguage("OK thanks"), null);
  // With only English switched on, an English message offers nothing to translate into.
  assert.deepEqual(translationTargets(["en"], "en", guessLanguage(english)), []);
});

test("a translation is asked for once, polled until done, and then served from the cache", async () => {
  const calls = [];
  const api = {
    translate: async (body) => { calls.push(["post", body]); return { id: "t1", state: "queued" }; },
    translation: async (id) => {
      calls.push(["get", id]);
      return { id, state: "done", text: "Hello", source_language: "fr", same_language: false, target_language: "en" };
    },
  };
  const { translateText } = loadTranslation(api);
  const realTimeout = globalThis.setTimeout;
  globalThis.setTimeout = (fn) => realTimeout(fn, 0);
  try {
    const [first, second] = await Promise.all([
      translateText("m1", "Bonjour", "en"), translateText("m1", "Bonjour", "en"),
    ]);
    assert.equal(first.text, "Hello");
    assert.equal(second.text, "Hello");
    const again = await translateText("m1", "Bonjour", "en");
    assert.equal(again.source_language, "fr");
  } finally {
    globalThis.setTimeout = realTimeout;
  }
  assert.equal(calls.filter(([kind]) => kind === "post").length, 1, "one request for the same text and language");
  assert.equal(calls[0][1].target_language, "en");
  assert.equal(calls[0][1].matter_id, "m1");
});

test("a failed translation reports its code", async () => {
  const api = {
    translate: async () => ({ id: "t2", state: "failed", error_code: "translation_check_failed", text: null }),
  };
  const { translateText } = loadTranslation(api);
  await assert.rejects(translateText("m1", "Texte", "en"), (error) => error.code === "translation_check_failed");
});

function loadMenu() {
  return loadSource("../src/components/TranslateMenu.tsx", (id) => {
    if (id === "../lib/translation") return loadTranslation({});
    return require(id);
  }).TranslateMenu;
}

test("the Translate icon opens a 'Translate to' menu with the person's language first", () => {
  const TranslateMenu = loadMenu();
  const picked = [];
  let root;
  act(() => {
    root = TestRenderer.create(React.createElement(TranslateMenu, {
      languages: ["en", "fr", "sw"], shownIn: "fr", active: false, from: null,
      onPick: (code) => picked.push(code), onOriginal: () => undefined,
    }), { createNodeMock: () => ({ focus() {}, contains: () => false, querySelector: () => null, querySelectorAll: () => [] }) });
  });
  const icon = root.root.findByProps({ "aria-label": "Translate" });
  assert.equal(icon.props["aria-haspopup"], "menu");
  act(() => icon.props.onClick());
  const items = root.root.findAll((n) => n.props.role === "menuitem");
  assert.match(textOf(root.root.findByProps({ role: "menu" }).children), /^Translate to/);
  assert.deepEqual(items.map((n) => n.props.lang), ["en", "sw"], "own language first, the shown one left out");
  assert.match(textOf(items[0].children), /English.*Your language/);
  assert.match(textOf(items[1].children), /Kiswahili/);
  act(() => items[1].props.onClick());
  assert.deepEqual(picked, ["sw"]);
});

test("once translated, the menu offers the original; with nothing to translate into, there's no icon", () => {
  const TranslateMenu = loadMenu();
  let root;
  act(() => {
    root = TestRenderer.create(React.createElement(TranslateMenu, {
      languages: ["en"], shownIn: "en", active: true, from: "fr",
      onPick: () => undefined, onOriginal: () => undefined,
    }), { createNodeMock: () => ({ focus() {}, contains: () => false, querySelector: () => null, querySelectorAll: () => [] }) });
  });
  const icon = root.root.findByProps({ "aria-label": "Translate" });
  assert.match(icon.props.className, /is-active/);
  act(() => icon.props.onClick());
  assert.match(textOf(root.root.findByProps({ role: "menu" }).children), /Show original/);

  act(() => {
    root.update(React.createElement(TranslateMenu, {
      languages: ["en"], shownIn: "en", active: false, from: null,
      onPick: () => undefined, onOriginal: () => undefined,
    }));
  });
  assert.equal(root.root.findAll((n) => n.props["aria-label"] === "Translate").length, 0);
});

test("TranslatablePassage keeps quoted law original visible and labels translation as explanation", async () => {
  const mockApi = {
    translate: async () => ({
      id: "tr-law-1", state: "done", target_language: "en",
      source_language: "fr", text: "The tenant is entitled to return of the deposit.",
      same_language: false, error_code: null,
    }),
  };
  const tr = loadTranslation(mockApi);
  const TranslateMenu = loadMenu();
  const { TranslatablePassage } = loadSource("../src/components/TranslatablePassage.tsx", (id) => {
    if (id === "../lib/translation") return tr;
    if (id === "./TranslateMenu") return { TranslateMenu };
    if (id === "../i18n/i18n") return loadSource("../src/i18n/i18n.ts");
    return require(id);
  });
  let root;
  const scope = { matterId: "m-law", languages: ["en", "fr"], enabled: true, agentLanguage: null, autoPeers: false };
  act(() => {
    root = TestRenderer.create(
      React.createElement(tr.TranslationContext.Provider, { value: scope },
        React.createElement(TranslatablePassage, {
          text: "Le locataire a droit à la restitution du dépôt.",
          kind: "law",
          quoted: true,
        }),
      ),
      { createNodeMock: () => ({ focus() {}, contains: () => false, querySelector: () => null, querySelectorAll: () => [] }) },
    );
  });
  const icon = root.root.findByProps({ "aria-label": "Translate" });
  act(() => icon.props.onClick());
  const enItem = root.root.findAll((n) => n.props.role === "menuitem").find((n) => n.props.lang === "en");
  await act(async () => {
    enItem.props.onClick();
    await new Promise((r) => setTimeout(r, 10));
  });
  const fullText = textOf(root.root.children);
  assert.match(fullText, /Le locataire a droit/, "original law passage stays visible unchanged");
  assert.match(fullText, /Explanation by Recourse from French \(not the law's text\)/);
  assert.match(fullText, /The tenant is entitled to return of the deposit\./);

  // When disabled (e.g. consent/shared/approved text), no Translate icon appears.
  act(() => {
    root.update(
      React.createElement(tr.TranslationContext.Provider, { value: { ...scope, enabled: false } },
        React.createElement(TranslatablePassage, { text: "Original", kind: "law" }),
      ),
    );
  });
  assert.equal(root.root.findAll((n) => n.props["aria-label"] === "Translate").length, 0);
});
