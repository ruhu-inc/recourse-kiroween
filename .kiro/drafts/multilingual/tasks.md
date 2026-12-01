# Implementation Plan

Draft, 2026-12-01. Tasks marked [x] are built in the working tree (not yet committed). Each task names the requirements it serves.

## Phase 1: Foundation and the person's first path
- [x] 1.1 Add the language list (`i18n/languages.ts`, `app/services/languages.py`) and a test that the two agree. _R1.1, R1.3_
- [x] 1.2 Add `t()`, plurals and `Intl` formatting, with the `Catalogue` type checked against English. _R4.1–4.3, R8.1_
- [x] 1.3 Add the language context: the first-visit choice, `?lang=`, the stored choice and preview mode. Set `<html lang dir>`. _R2, R3.2, R4.5, R10_
- [x] 1.4 Add the picker to the signed-out header, the account menu and the phone menu. _R3.1_
- [x] 1.5 Return `preferred_language` from `GET /v1/account`, add `PUT /v1/account/language`, and sync the language on sign-in. _R3.3–3.5_
- [x] 1.6 Apply `titleCase()` to English only. _R4.4_
- [ ] 1.7 Create matters in the interface language. Add the chat language rule to the personal agent and extraction prompts. Let the person change `conversation_language` with `PATCH`. _R6_
  - Done: matters start in the interface language; the agent's reply rule and extraction's language rule; `CHAT_READY_LANGUAGES` setting (English only until evaluation).
  - Not done: `PATCH` of `conversation_language` (needs `matters-and-memory` Requirement 4.7 revised first).
- [x] 1.8 Write catalogues for the signed-out home, composer, sidebar and menu, sign-in prompt, onboarding and the conversation labels, in English, French, Portuguese, Arabic and Swahili, marked `draft`. _R4.1, R8.2_
- [x] 1.9 Add the catalogue test (parameters, plurals, draft state) and the literal-text scan for the phase 1 components. _R8.4_
  - `App.tsx` is only partly converted (home, chat status, guest card, header), so it isn't in the scan yet. Review state per key (`draft`, `reviewed`) is still a comment per file.
- [x] 1.10 Move direction-specific CSS on phase 1 surfaces to logical properties, flip direction icons and add the Arabic font. _R5_
  - All stylesheets now use logical properties, drawn chevrons turn in right-to-left, and the message box uses `dir="auto"`. Arabic uses system fonts (Noto Sans Arabic, Geeza Pro, Tahoma); a bundled web font is still to do.
- [ ] 1.11 Localise the Clerk card for languages Clerk supports. _R4.6_

## Phase 2: The rest of the person's app
- [ ] 2.1 Catalogues for matters, facts and memory, documents, the directory and profiles, consent and sharing, notifications, settings and errors. _R4.1_
- [ ] 2.2 Replace API sentences a person sees with codes and parameters. _R4.8_
- [ ] 2.3 Finish right-to-left across these surfaces. _R5_
- [ ] 2.4 Label translated source passages as explanations, and keep originals. _R7_
- [ ] 2.5 Fluent review of each language. Mark `sensitive` strings and review them individually. Offer a language in the picker once it's complete. _R1.4, R8.2–8.3_

## Phase 3: Professional surfaces (owner's choice)
- [ ] 3.1 Builder, inbox, consultations, billing and public profile pages. _R4.1_

## Phase 4: Chat readiness
- [ ] 4.1 Frozen evaluation set of 30 or more cases per language, written and checked by fluent reviewers. _R9.1_
- [ ] 4.2 Gates per language, rerun on model, prompt or extraction changes. Set `chat_ready` only when they pass. _R9.2–9.4_
