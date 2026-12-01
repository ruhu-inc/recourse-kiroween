# Implementation Plan

Draft, 2026-12-01. Tasks marked [x] are built in the working tree (not yet committed). Each task names the requirements it serves.

## Phase 1: Foundation and the person's first path
- [x] 1.1 Add the language list (`i18n/languages.ts`, `app/services/languages.py`) and a test that the two agree. _R1.1, R1.3_
- [x] 1.2 Add `t()`, plurals and `Intl` formatting, with the `Catalogue` type checked against English. _R4.1–4.3, R8.1_
- [x] 1.3 Add the language context: the first-visit choice, `?lang=`, the stored choice and preview mode. Set `<html lang dir>`. _R2, R3.2, R4.5, R10_
- [x] 1.4 Add the picker to the signed-out header, the account menu and the phone menu. _R3.1_
  - Built as a picker in the menu footer; task 1.12 moves it into Settings.
- [x] 1.5 Return `preferred_language` from `GET /v1/account`, add `PUT /v1/account/language`, and sync the language on sign-in. _R3.3–3.5_
- [x] 1.6 Apply `titleCase()` to English only. _R4.4_
- [x] 1.7 Create matters in the interface language. Add the chat language rule to the personal agent and extraction prompts, with `CHAT_READY_LANGUAGES` (English only until evaluation). _R6.1–6.3, 6.5–6.6_
- [x] 1.7a Messages the agent starts on its own use the language of the person's latest chat-ready message. _R6.4_
- [x] 1.8 Write catalogues for the signed-out home, composer, sidebar and menu, sign-in prompt, onboarding and the conversation labels, in English, French, Portuguese, Arabic and Swahili, marked `draft`. _R4.1, R8.2_
- [x] 1.9 Add the catalogue test (parameters, plurals, draft state) and the literal-text scan for the phase 1 components. _R8.4_
  - `App.tsx` is only partly converted (home, chat status, guest card, header), so it isn't in the scan yet. Review state per key (`draft`, `reviewed`) is still a comment per file.
- [x] 1.10 Move direction-specific CSS on phase 1 surfaces to logical properties, flip direction icons and add the Arabic font. _R5_
  - All stylesheets now use logical properties, drawn chevrons turn in right-to-left, and the message box uses `dir="auto"`. Arabic uses system fonts (Noto Sans Arabic, Geeza Pro, Tahoma); a bundled web font is still to do.
- [x] 1.11 Localise the Clerk card for languages Clerk supports. _R4.6_
- [x] 1.12 Add Settings to the menu (signed in and signed out) with Language and Theme. Word the theme control from the catalogue, remove both from the menu footer, and keep the compact picker in the signed-out top bar. _R3.1, R3.6–3.8_
  - Built as an account row at the bottom of the menu, as in modern chat apps. It opens a menu with Settings, Language, Usage and Budgets, What {agent} Remembers, the practice, Help and Coverage (with the policies), the Operator Console for operators, and Sign Out. Settings holds Language, Theme and Your Agent (its look). Signed-out visitors get Save Your Chats, Language, Settings and For Lawyers and Firms. Language is hidden while only English is offered.

## Phase 2: The rest of the person's app
- [x] 2.1 Catalogues for matters, facts and memory, documents, the directory and profiles, consent and sharing, notifications, settings and errors. _R4.1_
- [x] 2.2 Replace API sentences a person sees with codes and parameters. _R4.8_
- [x] 2.3 Finish right-to-left across these surfaces. _R5_
- [x] 2.4 Label translated source passages as explanations, and keep originals. _R7_
- [x] 2.6 Return `chat_languages` from `GET /v1/account`, so the app knows which languages it can list. _R11.6_
- [x] 2.7 `POST /v1/translations` and `GET /v1/translations/{id}`, run as a durable `translation` job. Matter owner only, chat-ready languages only, a validator for numbers, URLs and handles, the cache deleted with the matter, and usage accounting. _R11.3, R11.5–11.9_
- [x] 2.8 The Translate icon beside Copy, the "Translate to" menu (a sheet on phones), the translating state, "Show original", and the "Show this conversation in {language}" switch in chats with lawyers. No icon where text is shared, quoted or approved. _R11.1–11.4, R11.10_
  - Built in the matter chat: your agent's replies and lawyers' messages. Quoted law and document readings still need the icon (task 2.4). The conversation switch is remembered on the device, not yet on the account.
- [ ] 2.9 Fluent review of each language. Mark `sensitive` strings and review them individually. Offer a language in the picker once it's complete. _R1.4, R8.2–8.3_

## Phase 3: Professional surfaces (owner's choice)
- [ ] 3.1 Builder, inbox, consultations, billing and public profile pages. _R4.1_

## Phase 4: Chat readiness
- [ ] 4.1 Frozen evaluation set of 30 or more cases per language, written and checked by fluent reviewers. _R9.1_
- [ ] 4.2 Gates per language, rerun on model, prompt or extraction changes. Set `chat_ready` only when they pass. _R9.2–9.4_
- [ ] 4.3 Translation fidelity cases for each pair of chat-ready languages: zero changed names, dates, amounts, section numbers or negations. _R9.2, R11.6_
