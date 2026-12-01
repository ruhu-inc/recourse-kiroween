import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { loadSource } from "./load-source.mjs";

// Multilingual interface (.kiro/drafts/multilingual).
const i18n = loadSource("../src/i18n/i18n.ts");
const { LANGUAGES } = loadSource("../src/i18n/languages.ts");
const { en } = loadSource("../src/i18n/messages/en.ts");
const catalogues = {
  fr: loadSource("../src/i18n/messages/fr.ts").fr,
  pt: loadSource("../src/i18n/messages/pt.ts").pt,
  ar: loadSource("../src/i18n/messages/ar.ts").ar,
  sw: loadSource("../src/i18n/messages/sw.ts").sw,
};

function leaves(node, prefix = "", out = new Map()) {
  for (const [key, value] of Object.entries(node)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "string") out.set(path, [value]);
    else if ("other" in value) out.set(path, Object.values(value));
    else leaves(value, path, out);
  }
  return out;
}
const params = (text) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(",");

test("every catalogue has English's keys and the same parameters", () => {
  const reference = leaves(en);
  for (const [code, catalogue] of Object.entries(catalogues)) {
    const mine = leaves(catalogue);
    assert.deepEqual([...mine.keys()].sort(), [...reference.keys()].sort(), code);
    for (const [key, values] of mine) {
      const expected = new Set(reference.get(key).map(params));
      for (const value of values) {
        // A plural form may drop {count} where the language spells the number out.
        const got = params(value);
        assert.ok(expected.has(got) || (got === "" && [...expected].every((p) => p === "count")),
          `${code} ${key}: {${got}} differs from English {${[...expected]}}`);
      }
    }
  }
});

test("each catalogue covers its language's plural categories", () => {
  for (const [code, catalogue] of Object.entries(catalogues)) {
    const needed = new Intl.PluralRules(code).resolvedOptions().pluralCategories;
    const forms = catalogue.chat.freeRepliesLeft;
    for (const category of needed) assert.ok(category in forms || category === "other", `${code} lacks ${category}`);
    assert.ok("other" in forms);
  }
});

test("there is a catalogue for every language in the list, and English is offered", () => {
  assert.deepEqual(LANGUAGES.map((l) => l.code).sort(), ["ar", "en", "fr", "pt", "sw"]);
  assert.equal(LANGUAGES.find((l) => l.code === "en").offered, true);
  assert.equal(LANGUAGES.find((l) => l.code === "ar").dir, "rtl");
});

test("t fills parameters, picks plurals and falls back to the key only for nothing", async () => {
  assert.equal(i18n.t("composer.placeholderChat", { agent: "Ada" }), "Message Ada…");
  assert.equal(i18n.t("chat.freeRepliesLeft", { count: 1 }), "1 free reply left.");
  assert.equal(i18n.t("chat.freeRepliesLeft", { count: 3 }), "3 free replies left.");
  await i18n.setLanguage("ar");
  assert.equal(i18n.getLanguage(), "ar");
  assert.equal(i18n.t("chat.freeRepliesLeft", { count: 2 }), "تبقّى ردّان مجانيان.");
  assert.equal(i18n.t("chat.freeRepliesLeft", { count: 5 }), `تبقّت ${i18n.formatNumber(5)} ردود مجانية.`);
  await i18n.setLanguage("fr");
  assert.equal(i18n.t("home.title"), "Que se passe-t-il ?");
  await i18n.setLanguage("en");
});

test("the first visit uses a link, then the saved choice, then the browser, and never a language in review", () => {
  const choose = (search, saved, browser) => i18n.chooseInitialLanguage({ search, saved, browser });
  assert.equal(choose("", null, ["de-DE", "en-GB"]).code, "en");
  // French isn't offered yet, so a French browser still opens in English.
  assert.equal(choose("", null, ["fr-SN"]).code, "en");
  assert.equal(choose("?lang=fr", null, []).code, "en");
  // Preview opens a language in review, and says so.
  assert.deepEqual(choose("?lang=fr&preview=1", null, []), { code: "fr", preview: true, fromLink: true });
  assert.equal(choose("", "xx", []).code, "en");
});

test("Title Case applies to English only", async () => {
  const { titleCase } = loadSource("../src/lib/titleCase.ts");
  assert.equal(titleCase("confirmed facts to share"), "Confirmed Facts to Share");
});

// Phase 1 and Phase 2 screens take every visible word from the catalogue (Requirement 8.4).
const PHASE_1 = [
  "../src/components/Composer.tsx", "../src/components/SignInPrompt.tsx",
  "../src/components/Onboarding.tsx", "../src/components/AppSidebar.tsx", "../src/i18n/LanguagePicker.tsx",
  "../src/components/TranslateMenu.tsx",
  "../src/components/AccountMenu.tsx", "../src/components/SettingsDialog.tsx", "../src/components/ThemeToggle.tsx",
  "../src/components/RecentMatters.tsx", "../src/components/JurisdictionConfirmation.tsx",
  "../src/components/ChatSettingsDialog.tsx", "../src/components/NotificationsPanel.tsx",
  "../src/components/FactsPanel.tsx", "../src/components/LawyerDirectory.tsx",
  "../src/components/DisclosurePreview.tsx", "../src/components/MatterManage.tsx",
  "../src/components/DocumentPane.tsx", "../src/components/MemoryPage.tsx",
  "../src/components/TranslatablePassage.tsx",
];

test("phase 1 and phase 2 screens have no literal English text or labels", () => {
  for (const path of PHASE_1) {
    const source = readFileSync(new URL(path, import.meta.url), "utf8")
      .replace(/\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "");
    const jsxText = [...source.matchAll(/(?<!=)>\s*([A-Za-z][^<>{};=]*[A-Za-z])\s*</g)].map((m) => m[1].trim());
    const props = [...source.matchAll(/\b(?:aria-label|title|placeholder|label)="([^"]*[A-Za-z][^"]*)"/g)].map((m) => m[1]);
    assert.deepEqual([...jsxText, ...props], [], path);
  }
});

test("Clerk localisation covers supported languages and falls back to English for Swahili", () => {
  const { clerkLocalization, clerkSupportsLanguage } = loadSource("../src/i18n/clerkLocalization.ts");
  assert.equal(clerkSupportsLanguage("en"), true);
  assert.equal(clerkSupportsLanguage("fr"), true);
  assert.equal(clerkSupportsLanguage("pt"), true);
  assert.equal(clerkSupportsLanguage("ar"), true);
  assert.equal(clerkSupportsLanguage("sw"), false);
  assert.equal(clerkLocalization("en"), undefined);
  assert.equal(clerkLocalization("sw"), undefined);
  assert.equal(clerkLocalization("fr")?.locale, "fr-FR");
  assert.equal(clerkLocalization("pt")?.locale, "pt-PT");
  assert.equal(clerkLocalization("ar")?.locale, "ar-SA");
});

test("friendlyError maps stable API error codes and parameters in the active language", async () => {
  const { friendlyError } = loadSource("../src/lib/errors.ts", (id) =>
    id === "../i18n/i18n" ? i18n : undefined);
  await i18n.setLanguage("en");
  assert.equal(
    friendlyError({ status: 422, code: "language_not_chat_ready", params: { language: "Swahili" }, message: "raw" }),
    "Translation into Swahili isn't available yet.",
  );
  assert.equal(
    friendlyError({ status: 409, code: "stale_preview", message: "raw" }),
    "This preview is out of date. Review the updated details before confirming.",
  );
  await i18n.setLanguage("fr");
  assert.equal(
    friendlyError({ status: 422, code: "language_not_chat_ready", params: { language: "swahili" }, message: "raw" }),
    "La traduction en swahili n'est pas encore disponible.",
  );
  await i18n.setLanguage("en");
});
