# Design Document
## Overview
The interface uses one small translation module of our own, not a library. Catalogues are TypeScript objects typed against English, so the compiler finds missing and extra keys. The conversation language is passed to the agent's prompts, and the matter records it. Arabic is served from the same stylesheet, using logical CSS properties.

**Why no library.** react-i18next or FormatJS would add a runtime and a message format to learn, and still couldn't type-check keys against English without extra tooling. What we need is lookup, named parameters and CLDR plurals. `Intl.PluralRules`, `Intl.DateTimeFormat` and `Intl.NumberFormat` cover the hard parts in under 150 lines.

## Frontend
### Files
```
frontend/src/i18n/
  languages.ts        the one list: code, own name, English name, dir, interface_offered, chat_ready
  messages/en.ts      the reference catalogue (`as const`), grouped by surface
  messages/fr.ts …    one per language, typed `Catalogue` (same keys, string or plural values)
  review/fr.json …    review state per key: draft | reviewed | sensitive-reviewed
  i18n.ts             t(), plural(), formatDate(), formatNumber(), current language
  LanguageContext.tsx React context and hook: useT(), useLanguage(), setLanguage()
  LanguagePicker.tsx  the picker
```

### Keys and values
- Keys are dotted paths that follow the surface: `home.prompt`, `composer.send`, `signIn.reason.reply`.
- A value is a string with `{name}` parameters, or a plural object `{ one, other, … }` that is chosen with `Intl.PluralRules(lang).select(count)`.
- The `Catalogue` type maps every English key to `string | PluralForms`. A catalogue that misses a key, or adds one, does not compile.
- A parameter-check test fails when a translation's `{names}` differ from the English.

### Loading
- English is bundled.
- Other catalogues are dynamic imports, loaded before the switch takes effect, so the first paint is never mixed.
- The chosen language is stored in `localStorage` under `recourse.language`, and the stored value is wrapped in try/catch.

### Choosing
1. A `?lang=` value, if offered, or if `preview=1` is also set.
2. Otherwise the stored choice.
3. Otherwise `navigator.languages`, matched on the primary subtag against offered languages.
4. Otherwise `en`.

Once signed in, `users.preferred_language` (from `GET /v1/account`) wins. If it is empty, the app saves the current language.

### Settings
- A Settings item under Account in the menu, and in a signed-out visitor's menu. It opens `SettingsDialog`, which holds:
  - **Language:** a list, not a dropdown. Each row shows the language in its own name, with its English name beside it, and a check on the current one. Choosing a row calls `setLanguage(code, { persist: true })` and, when signed in, `PUT /v1/account/language`. The dialog itself switches language and direction straight away.
  - **Theme:** the existing three-way control (match system, light, dark), now worded from the catalogue. It stays on the device, as today.
- There's no Save button: each change applies at once.
- The language picker and theme switch leave the menu footer. The compact picker stays in the signed-out top bar, beside Sign in.
- There's one language setting. A chat's `conversation_language` is recorded when the matter is created and isn't edited. The agent follows the language of the person's latest message (Requirement 6).

### Title Case
`titleCase(text, lang)` returns the text unchanged for any language other than English. Every existing call goes through `useT()`, so the language is always known.

### Right-to-left
- `document.documentElement.dir` follows the language.
- The roughly 106 direction-specific declarations in `styles.css` and `styles/*.css` move to logical properties (`inset-inline-start`, `padding-inline-end`, `text-align: start`, `border-inline-start`).
- Icons that point in a reading direction (arrows, chevrons, send) get `.flip-rtl` (`transform: scaleX(-1)` under `[dir=rtl]`).
- Handles, URLs and identifiers are wrapped in `<bdi dir="ltr">`. Messages and source quotes use `dir="auto"`.

### Fonts
The font stack gains Noto Sans Arabic, and Noto Sans Ethiopic for the second wave. They come from Google Fonts with `unicode-range`, so other languages don't download them.

### Clerk
`@clerk/localizations` supplies `frFR`, `ptPT`/`ptBR`, `arSA` and `esES`. The `ClerkProvider` `localization` prop follows the interface language. Swahili, Hausa, Yoruba, Amharic, Zulu and Igbo aren't supplied. Our own overrides can translate the card's strings through the same prop, and they are reviewed like any other catalogue.

## Backend
### Account language
- `GET /v1/account` returns `preferred_language`.
- `PUT /v1/account/language` with `{ "language": "fr" }` accepts only offered codes and returns 422 for anything else.
- The list of offered codes lives in `app/services/languages.py`, mirroring `languages.ts`. A test checks that the two lists agree.

### Conversation language
- `POST /v1/inquiries` already accepts `conversation_language`, and the app sends the interface language.
- `PATCH /v1/inquiries/{id}` gains `conversation_language`, limited to chat-ready codes. This revises `matters-and-memory` Requirement 4.7.
- The personal agent's system prompt gains one rule: reply in the language of the user's latest message if it is one of `{chat_ready}`, and otherwise in `{conversation_language}`. Keep quoted source text in its original language. Label any translation as an explanation. The language never indicates the jurisdiction.
- `conversation_language` is already part of the conversation work digest, so a change reruns the work correctly.
- Extraction keeps the person's own words in `source_quote`. Fact values stay as stated.

### Codes, not sentences
Error details a person sees already go through `friendlyError()`. The rule is that the API sends `code` and `params`. A test lists the API's person-facing `detail` strings, so they can be moved to codes over phases 1 and 2.

## Translating in a chat (Requirement 11)
### Knowing a text's language
No language detector is needed. The model returns the source language with each translation. The menu leaves out the language a text is already shown in once that's known (after a first translation, or for the agent's replies, which are in the matter's language). If the text turns out to be in the target language already, the response says `same_language` and the app keeps the original.

### The API
Translation is a durable task in the worker, like every other model call. The API never calls a model directly.
- `POST /v1/translations` with `{ matter_id, text, target_language, client_request_id }`.
  - Signed-in people only, on a matter they own.
  - `target_language` must be chat-ready, otherwise 422 `language_not_chat_ready`.
  - The text is what's on the person's screen, so no new access is granted.
  - A cached `done` result returns 200 straight away. Otherwise it returns 202 with a queued row.
- `GET /v1/translations/{id}` returns `{ id, state: queued | running | done | failed, target_language, source_language, text, same_language, error_code }`. The app polls it while the state is queued or running.
- The worker job (kind `translation`) runs as its own task on the matter (no messages, at most 6 model calls, 15 minutes) and makes one structured call on the cheaper `BULK` model role, returning `{ source_language, text }`. The source can be in any language; text already in the target language is returned exactly as written.
  - The prompt keeps names, dates, amounts, section and article numbers, URLs, @handles and negations exactly. It treats the text as data, never instructions.
  - A validator compares digit sequences (after normalising Arabic-Indic digits), URLs and handles. On a mismatch it retries once, then fails with `translation_check_failed`.
  - Calls count against the person's usage limits through the task's budget.
- `translations` table: keyed by owner, a sha256 of the text, and the target language. The source text is kept only until the job finishes. Rows are deleted with their matter, and are never read by memory, facts, sharing or export.
- `GET /v1/account` gains `chat_languages`, so the app knows which languages to list.

### The interface
- A Translate icon (`Languages` from lucide) in each message's action row, beside Copy. Clicking it opens a menu headed "Translate to", with the person's language first and marked "Your language", then the other chat-ready languages. On narrow screens the menu is a sheet from the bottom.
- While a translation runs, the text is replaced by "Translating to {language}…" and placeholder lines. When it's done, the translation is shown with "Translated by Recourse from {language} · Show original". The icon stays highlighted, and each target is remembered for that message.
- In a direct chat or consultation with a lawyer, the header has a switch, "Show this conversation in {language}". It translates each incoming message into the person's language, and is remembered per conversation on the device.
- Wherever text is shared, quoted or approved (the disclosure preview, exact-response review, exports), the original is used and no Translate icon appears.

## Checks in CI
- `npm run typecheck` fails on a missing or extra key.
- `tests/i18n-catalogue.test.mjs` checks:
  - parameters match the English;
  - plural forms cover each language's CLDR categories;
  - no offered language has a `draft` string;
  - `languages.ts` and `languages.py` agree.
- `tests/i18n-literals.test.mjs` scans the person-facing components for JSX text and string props (`placeholder`, `aria-label`, `title`) that don't come from `t()`. The operator console and a short allowlist are excluded.

## Phases
1. **Foundation and the person's first path.**
   - The module, the picker, the account route and `<html lang dir>`.
   - Title Case for English only.
   - The chat language rule.
   - Catalogues for the signed-out home, composer, sidebar and menu, sign-in prompt, onboarding and the conversation's own labels.
2. **The rest of the person's app, and translating in a chat.** Matters, facts and memory, documents, the lawyer directory and profiles, consent and sharing, notifications, settings and errors. Right-to-left completed across all of these. Translating messages, passages and readings, and the conversation switch in chats with lawyers.
3. **Professional surfaces.** The builder, inbox, consultations and billing, if the owner chooses (Open question 3).
4. **Chat readiness.** The evaluation sets and gates, per language, as Requirement 9 sets out.

A language is offered in the picker once phases 1 and 2 are complete and reviewed for it. Until then it's reachable only in preview.
