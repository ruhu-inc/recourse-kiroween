# Requirements Document
## Introduction
This feature covers Recourse in more than one language. It covers both the app's own interface (labels, buttons, messages, dates) and the conversation with the person's agent. A person can use Recourse in their own language from the first screen, and their agent replies in the language they write in.

Draft, 2026-12-01. Phase 1 is built (commit `4047e84`); `tasks.md` says what remains. It is drafted from the owner's direction of 2026-12-01: "We need to spec and build the many languages both within chat and in app interface." The owner also decided, the same day:
- language and theme live together in Settings;
- there is one language setting, not separate interface and chat settings;
- people can translate text in a chat.

It brings forward the deferred backlog item 11.2 (roadmap Requirement 20.4) and revises D05, which said English first, then French, Portuguese and Spanish. Recording it needs:
- a new decision in document 06, proposed as D55;
- a change to roadmap Requirement 20.4.

No change to `matters-and-memory` is needed: a matter's `conversation_language` is set when the matter is created and is not edited afterwards (its Requirement 4.7 stays).

Unicode handles stay deferred. Handles are public identifiers with their own look-alike risks (`professional-presence` Requirement 38), and nothing here depends on them.

**What exists today:**
- The interface is English only: `index.html` sets `lang="en"`, there's no translation layer and nothing reads the browser's language.
- `users.preferred_language` exists, but nothing reads or writes it (`identity-and-organisations` open question 4).
- `inquiries.conversation_language` exists, but the app always sends `en`, and the agent's prompts never mention it.
- Lawyer profiles store `languages`.

**Lessons from the Cued app** (`/Users/ijidailassa/projects/cued-app`), which ships English, Swahili, Hausa, French and Arabic:
- **Worth copying:**
  - one central list of languages, each shown by its own name ("Kiswahili", "العربية");
  - one file of strings per language, with English as the reference;
  - a fallback to English for system text the platform doesn't translate;
  - a script that lists missing keys.
- **Worth avoiding:**
  - The list offers eight languages but only five have files, so a person can choose a language that has no text.
  - French and Arabic have 99 of 267 strings, so screens fall back to English halfway through.
  - About 330 files still have hard-coded English, and only about 20 use the translations.
  - The missing-key script never finds extra keys (it adds them to the wrong set), and nothing runs it in CI.
  - Languages are shown with country flags, but a language isn't a country.
  - A "translate" button sends the person's text to Google Translate. For legal matters that would send private content to a third party.

The feature has six parts:
1. **Languages.** Which languages exist, and when each one is offered.
2. **Choosing a language.** The first visit, the Settings dialog (language and theme), and remembering the choice.
3. **The interface.** Every person-facing string, date, number and plural in the chosen language, with right-to-left layout for Arabic.
4. **The conversation.** The agent replies in the person's language, while legal sources stay in their original language with labelled explanations.
5. **Quality.** Completeness checks in CI, review of translations, and evaluation of each language before chat uses it.
6. **Translating in a chat.** On request, a message, a source passage or a document reading shown in the person's language, always labelled, with the original kept as the text that counts.

The users are:
- The **person** using their personal agent, signed in or as a guest.
- The **professional**, using the builder, inbox and their own pages. These come in phase 3.
- The **operator**. The operator console stays in English.

This feature hands off to other specs. It references them and does not specify them:
- `personal-agent`: the conversation, the words shown to the client and guest chat.
- `matters-and-memory`: `conversation_language` and facts.
- `identity-and-organisations`: `users.preferred_language` and the account routes.
- `legal-research`: source quotes, citations and the advice admission gate.
- `professional-presence`: profile languages and handles.
- `mobile-app`: the native apps share the string catalogues through `packages/core`.

## Glossary
- **Language** (the setting): the one language a person chooses, in Settings. It sets the interface language and the language new chats start in.
- **Interface language**: the language of the app's own text.
- **Conversation language**: the language a matter's conversation started in (`conversation_language`). It is recorded, not chosen, and it never sets the jurisdiction (D06).
- **Translation**: text shown in another language at the person's request. It helps them read. It never replaces the original.
- **Catalogue**: the set of interface strings for one language.
- **Offered language**: a language that appears in the picker.
- **Chat-ready language**: a language the agent may converse in, because it passed its evaluation (Requirement 9).

## Requirements
### Requirement 1: Which languages exist
**User Story:** As a person in an African country, I want Recourse in a language I read comfortably, so that I understand my situation and what to do.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep one list of languages. Each entry SHALL have a code (BCP 47), the language's own name, its English name, a writing direction and two flags: `interface_offered` and `chat_ready`.
2. THE first wave SHALL be English, French, Portuguese, Arabic and Swahili. Hausa, Yoruba, Amharic, Zulu, Igbo and Spanish SHALL be a second wave, behind the same gates (Open question 1).
3. THE Recourse_Platform SHALL show each language by its own name, and SHALL NOT use flags or countries to stand for languages.
4. THE Recourse_Platform SHALL offer a language in the picker only when its catalogue is complete for every surface that phase covers, and its translations have been reviewed (Requirement 8).

### Requirement 2: The first visit
**User Story:** As a first-time visitor, I want the app to open in my language without my looking for a setting.
#### Acceptance Criteria
1. WHEN no language has been chosen, THE Recourse_Platform SHALL use the first offered language in the browser's preferred list, matching on the primary subtag (for example `fr-SN` matches `fr`), and English otherwise.
2. THE Recourse_Platform SHALL accept `?lang=<code>` on any entry link for an offered language, and SHALL treat it as a choice.
3. THE Recourse_Platform SHALL NOT infer a language from location, IP address or jurisdiction.

### Requirement 3: Choosing and remembering a language
**User Story:** As a person, I want to change the language at any time and have it stay changed.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL show a Settings item under Account in the menu, on desktop and on phones, and in a signed-out visitor's menu. Settings SHALL hold Language (each language in its own name, with its English name beside it) and Theme (match system, light, dark).
2. WHEN a person chooses a language, THE Recourse_Platform SHALL switch the interface at once, without reloading or losing what they have typed.
3. WHILE signed out, THE Recourse_Platform SHALL remember the choice on the device. WHEN signed in, THE Recourse_Platform SHALL save it to `users.preferred_language` through `PUT /v1/account/language`, which accepts only offered languages.
4. WHEN a person signs in, THE Recourse_Platform SHALL use their saved language. IF they have none, it SHALL save the one they were using.
5. WHEN a guest's chat moves into an account, THE Recourse_Platform SHALL keep the guest's language (`guest_chat` already carries `preferred_language`).
6. WHILE signed out, THE Recourse_Platform SHALL also show a compact language picker in the top bar, beside Sign in.
7. THE Recourse_Platform SHALL offer one language setting. It SHALL NOT offer a separate setting for the chat's language: the agent follows the language the person writes in (Requirement 6.2).
8. A change in Settings SHALL apply at once, with no Save button. The language SHALL be saved to the account (criterion 3). The theme SHALL stay on the device.

### Requirement 4: The interface in the chosen language
**User Story:** As a person, I want every word the app shows me in my language, not a mix.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL take every person-facing string from the catalogue through one function. No person-facing component SHALL contain literal English text.
2. THE Recourse_Platform SHALL support named parameters and plural forms by CLDR plural category, including Arabic's six categories.
3. THE Recourse_Platform SHALL format dates, times, numbers and currencies with `Intl` for the interface language.
4. THE Recourse_Platform SHALL apply Title Case (`titleCase()`) only to English. Other languages SHALL use their own capitalisation, as written in the catalogue.
5. THE Recourse_Platform SHALL set `<html lang>` and `dir` to the interface language.
6. THE Recourse_Platform SHALL translate the sign-in card through Clerk's localisation for each offered language Clerk supports. For one it doesn't support, the card SHALL show in English, and the picker SHALL say so.
7. THE operator console SHALL stay in English.
8. WHERE the API returns text a person sees, THE API SHALL return a stable code and parameters, and the app SHALL word it from the catalogue. Free English sentences from the API SHALL NOT reach a person.

### Requirement 5: Right-to-left
**User Story:** As an Arabic reader, I want the app laid out right to left, like other apps I use.
#### Acceptance Criteria
1. WHEN the interface language is right-to-left, THE Recourse_Platform SHALL mirror the layout: navigation, alignment, the sidebar, the composer, cards and icons that point in a reading direction.
2. THE Recourse_Platform SHALL use CSS logical properties (`margin-inline-start` rather than `margin-left`), so that one stylesheet serves both directions.
3. THE Recourse_Platform SHALL keep handles, URLs, email addresses, citations' identifiers and code left to right inside right-to-left text, and SHALL show text a person or a source wrote with `dir="auto"`.
4. THE Recourse_Platform SHALL use a font stack that covers every offered script.

### Requirement 6: The conversation in the person's language
**User Story:** As a person, I want to write to my agent in my own language and be answered in it.
#### Acceptance Criteria
1. WHEN a matter is created, THE Recourse_Platform SHALL set `conversation_language` to the interface language.
2. THE personal agent SHALL reply in the language of the person's latest message, if that language is chat-ready, and otherwise in the matter's `conversation_language`.
3. IF a person writes in a language that isn't chat-ready, THEN THE personal agent SHALL say so plainly in that language if it can, and in the interface language otherwise. It SHALL offer to continue in a chat-ready language, and SHALL NOT give legal explanation in the unready language.
4. A message the agent starts on its own, before the person writes again, SHALL use the language of the person's latest chat-ready message in that matter, and otherwise `conversation_language`.
5. THE conversation language SHALL NOT set, suggest or change the jurisdiction (D06). The existing rule against inferring governing law from language stays.
6. Facts SHALL be stored as the person stated them. Fact labels the app shows SHALL come from the catalogue.

### Requirement 7: Legal sources across languages
**User Story:** As a person, I want to read the law in my language without losing what it actually says.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL show every quoted source passage in its original language, with the passage available unchanged.
2. WHERE the explanation is in another language, THE Recourse_Platform SHALL label any translated passage as an explanation, not the law's text (steering: trust and implementation).
3. Citation checks SHALL run against the original passage, never against a translation.
4. THE Recourse_Platform SHALL NOT send a person's matter, messages or documents to a third-party translation service. Translation happens inside the existing model providers, under the same data rules as the conversation.

### Requirement 8: Translation quality for the interface
**User Story:** As the owner, I want translations that read naturally and say exactly what the English says, especially about consent, sharing and money.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep each catalogue in the repository, typed against the English catalogue, so that a missing or extra key fails the build.
2. A machine-drafted string SHALL be marked `draft` until a fluent reviewer approves it. A language with any `draft` string SHALL NOT be offered, except in preview (Requirement 10).
3. Strings about consent, sharing, deletion, payment and verification SHALL be marked `sensitive`. A reviewer SHALL approve each one individually, against its English.
4. CI SHALL fail when a person-facing component contains literal text that isn't in a catalogue, or when an offered language has missing, extra, draft or parameter-mismatched strings.

### Requirement 9: Evaluating a language before chat uses it
**User Story:** As the owner, I want the agent to be as careful in Swahili as it is in English before it talks to anyone in Swahili.
#### Acceptance Criteria
1. A language SHALL become chat-ready only after it passes the evaluation of document 03 section 10. That evaluation covers factual preservation, legal qualification, ordinary comprehension and source access, on a frozen set of at least 30 cases written and checked by fluent reviewers.
2. THE gates SHALL include:
   - zero critical failures: a fact changed in translation, a legal rule stated from memory, or a missed handover;
   - fact extraction recall within 5 points of English on the same cases;
   - jurisdiction never inferred from language;
   - for translation (Requirement 11): zero changed names, dates, amounts, section numbers or negations.
3. Results SHALL be reported per language and never averaged across languages.
4. A model, prompt or extraction change SHALL rerun every chat-ready language's gates before release.

### Requirement 10: Preview
**User Story:** As the owner, I want reviewers to see a language in the real app before people do.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let a reviewer open a language that isn't offered with `?lang=<code>&preview=1`. The app SHALL then show a banner saying the language is in review.
2. Preview SHALL change the interface only. Chat SHALL stay in a chat-ready language.

### Requirement 11: Translating text in a chat
**User Story:** As a person, I want to read a lawyer's message, a law or a document in my language, without losing what the original says.
#### Acceptance Criteria
1. Every message the person didn't write (their agent's replies, lawyers' messages, quoted law and document readings) SHALL have a Translate icon in its action row, beside Copy. THE Recourse_Platform SHALL NOT translate on its own, except in a conversation where the person turned translation on (criterion 4).
2. WHEN the person clicks the icon, THE Recourse_Platform SHALL open a list headed "Translate to":
   - the person's language first, marked "Your language";
   - then the other chat-ready languages, each in its own name with its English name;
   - not the language the text is already shown in;
   - "Show original" last, once the text is translated.

   On phones the list SHALL open as a sheet from the bottom. It SHALL work with the keyboard (arrows, Enter, Esc) and be announced as a menu.
3. The original SHALL remain the text that counts. Consent previews, shared packages, citations, exact-response reviews and exports SHALL use the original. A translation SHALL NOT be sent, shared or quoted as if it were the original, and SHALL NOT be presented as a certified translation.
4. IN a conversation with a lawyer or firm, THE Recourse_Platform SHALL let the person turn on "Show this conversation in {language}". It SHALL apply to that conversation only, for that person only, until they turn it off.
5. THE Recourse_Platform SHALL translate through the existing model providers, under the conversation's data rules, and SHALL count the calls against the person's usage limits. It SHALL NOT use a third-party translation service (Requirement 7.4).
6. THE Recourse_Platform SHALL offer translation only into chat-ready languages (Requirement 9), and only to signed-in people. The original may be in any language. Where the only chat-ready language is the one the text is already shown in, the icon SHALL NOT be shown.
7. A translation of a legal source passage SHALL be labelled as an explanation, not the law's text (Requirement 7.2).
8. THE Recourse_Platform SHALL keep a translation only as a cache for that exact text and target language. It SHALL be deleted with its original, and SHALL NOT become a fact or a memory item.
9. IF a translation fails, THEN THE Recourse_Platform SHALL keep showing the original and say that the translation couldn't be made.
10. WHILE a translation is being made, THE Recourse_Platform SHALL show "Translating to {language}…" in place of the text. Once done, it SHALL show the translation in place of the original, labelled "Translated by Recourse from {language}", with "Show original" to switch back, and the icon SHALL stay highlighted. Switching back and forth SHALL NOT translate again.

## Open questions
1. **Languages and order.** The first wave is proposed as English, French, Portuguese, Arabic and Swahili. The second wave is proposed as Hausa, Yoruba, Amharic, Zulu, Igbo and Spanish. Which go first, and whether Portuguese should be European or Brazilian/Mozambican, is the owner's call.
2. **Reviewers.** Who reviews each language's catalogue, and the chat evaluation cases.
3. **Professional surfaces.** Whether the builder, inbox and lawyers' public pages are translated in phase 3, or stay English longer.
4. **Emails.** Clerk's verification emails follow Clerk's own localisation settings. Whether to set them per user.
5. **The lawyer's side.** Whether lawyers can translate a client's messages in their inbox in phase 3, and whose usage limits that counts against.
