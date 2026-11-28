# Requirements Document
## Introduction
This feature covers Recourse as native apps on iOS and Android, installed from the App Store and Google Play. The apps are clients of the same API, the same accounts and the same rules as the web app. They add no authority, no consent path and no data store of their own: every gate the web app passes through, the apps pass through unchanged.

The spec is drafted from the owner's direction of 2026-11-28 (D52). The owner chose:
- native apps on iOS and Android, not a web wrapper or an installable web page;
- React Native with Expo, one TypeScript codebase for both platforms;
- the app in this repository, in `mobile/`, sharing code with the web app through `packages/core` and `packages/tokens`.

The work is in phases, each a group of tasks:
1. **Shared groundwork.** Shared code and tokens, the web app's addresses, and API acceptance of native sessions.
2. **Chat.** Sign-in, home, a conversation that waits for replies, fact checks, where it is happening, answers with sources, notifications in the app and memory.
3. **Documents.** Choosing, scanning and sharing a document into a matter, and opening a cited passage.
4. **Lawyers and consent.** The directory, profiles, contacting a lawyer with the exact disclosure preview, screening and consent, direct chat and consultations.
5. **Push and links.** Content-free push notifications and links that open the app.
6. **Store release.** Privacy on the device, accessibility, account deletion and the store listings.

As of 2026-11-28, the work of phases 1 and 2 of the plan (groups 1 to 3 here) exists on unmerged branches and has run in no store build; nothing is released. No P0 task depends on this spec, and no milestone M0 to M7 feeds on it. When the apps ship is the owner's decision (Open question 1).

The users are:
- The **client**, who uses their personal agent from a phone.
- The **professional**, who may later act on their review inbox from a phone (Open question 5).
- The **operator**, who has no app feature and no default access to content.

This feature hands off to other specs. It references them and does not specify them:
- `identity-and-organisations`: accounts, sign-in and the verified session.
- `personal-agent`: the conversation, the words shown to the client, the fact checks and guest chat.
- `matters-and-memory`: matters, facts, corrections and what the agent remembers.
- `private-documents`: uploads, scanning, quarantine, readings and anchors.
- `consent-and-agent-network`: mandates, the disclosure preview and the client's timeline events.
- `screening-and-consultation`: conflict screening, substantive consent and consultations.
- `professional-presence`: the directory, profiles and data requests.
- `operations`: in-app notifications (its Requirement 35), retention, the capability report and the evidence format.
- `billing`: quotes and invoices, when that spec is built.
- `roadmap`: when this is built and released (question RM8).
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Recourse_App**: The native iOS and Android apps built from `mobile/`.
- **Shared core**: `packages/core`, the TypeScript both the web app and the Recourse_App compile: the API client, its types, and the wording and logic both must show identically.
- **Design tokens**: `packages/tokens`, generated from `frontend/src/design/tokens.css`.
- **Native session**: A Clerk session created by Clerk's native SDK. Its token carries no `azp` claim.
- **Route**: An app address such as `/m/<id>`, shared by the web app and the Recourse_App through `packages/core/src/routes.ts`.
- **Push notification**: A message the operating system shows outside the app, sent through Apple Push Notification service or Firebase Cloud Messaging.
- **Device token**: The identifier a push service issues for one installation of the Recourse_App.
- **Development build**: A build of the Recourse_App with developer tools, installed on a simulator or a tester's device; never a store build.
- **Store build**: A signed build submitted to the App Store or Google Play, including their internal testing tracks.
## Requirements
### Requirement 1: Native apps from one codebase
**User Story:** As a client, I want Recourse as an app on my phone, so that I can follow my matter where I am.
#### Acceptance Criteria
1. THE Recourse_App SHALL run natively on iOS and Android from one React Native and Expo codebase in `mobile/`, in TypeScript.
2. THE Recourse_App SHALL take the API client, its types, and any wording or rule the web app also shows from the Shared core, and SHALL NOT keep a second copy of them.
3. THE Recourse_App SHALL take colours, sizes and type from the Design tokens, in light and dark.
4. THE Recourse_App SHALL use the same API, the same Clerk instance and the same deployment as the web app, and SHALL NOT call any endpoint the web app could not call.
5. WHEN a part of Recourse is not in the Recourse_App yet, THE Recourse_App SHALL say so and offer the way home, and SHALL NOT show a broken or empty screen.

_Traces to old spec: none (new requirements; D52)_
### Requirement 2: Accounts and sign-in
**User Story:** As a client, I want to sign in on my phone with the account I already have, so that my chats are there.
#### Acceptance Criteria
1. THE Recourse_App SHALL sign people in through the same Clerk instance as the web app, with an email code that also creates an account, and SHALL keep the session token in the iOS Keychain or the Android Keystore.
2. THE Recourse_Platform SHALL accept a Native session token only while the deployment setting `CLERK_ALLOW_NATIVE_SESSIONS` is on, and SHALL still refuse a token whose `azp` is present and not an authorised party.
3. THE Recourse_Platform SHALL report whether Native sessions are allowed in the capability report.
4. WHEN the Recourse_App offers sign-in with a third-party account such as Google, THE Recourse_App SHALL also offer Sign in with Apple on iOS.
5. WHEN a build has no API address or no Clerk publishable key, THE Recourse_App SHALL say what is missing and send no request, and SHALL have no development or fake-token fallback.
6. WHEN the person signs out, THE Recourse_App SHALL clear every piece of server data it holds in memory before showing the sign-in screen.

_Traces to old spec: none (new requirements; D52)_
### Requirement 3: The same rules as the web app
**User Story:** As the owner, I want the apps to obey every rule the web app obeys, so that a phone is never a way around a gate.
#### Acceptance Criteria
1. THE Recourse_App SHALL hold no authority: every consent, approval, disclosure and payment decision SHALL be made by the Recourse_Platform on the same route and under the same checks as on the web.
2. THE Recourse_App SHALL show every consent, disclosure preview and approval with the same wording and the same exact content as the web app, taken from the Shared core or the API.
3. THE Recourse_App SHALL show a professional's reply as from an AI agent or a named lawyer and whose, as the web app does, and SHALL show an event it does not know in neutral words.
4. THE Recourse_App SHALL turn failures into the Shared core's plain sentences and SHALL NOT show a raw error to the person.

_Traces to old spec: none (new requirements; D52)_
### Requirement 4: Addresses and links
**User Story:** As a client, I want a link to my chat to open the same chat on the web or in the app, so that one link works everywhere.
#### Acceptance Criteria
1. THE Recourse_Platform and THE Recourse_App SHALL use one set of Routes from the Shared core: home, a matter, lawyers, notifications, memory, usage, operator, the practice tabs and an invitation.
2. A Route, link, deep link or notification payload SHALL carry only opaque ids, and SHALL NOT carry a name, fact, document detail or message text.
3. WHEN a Route names something the person may not see, THE Recourse_Platform SHALL refuse it as it would on the web, and THE Recourse_App SHALL say so without revealing whether it exists.
4. THE Recourse_App SHALL open `https` links to Recourse addresses as universal links and Android app links once the app's identity is chosen (Open question 7).

_Traces to old spec: none (new requirements; D52)_
### Requirement 5: The conversation
**User Story:** As a client, I want to tell my agent what happened and get its reply on my phone, so that I can start or continue a matter anywhere.
#### Acceptance Criteria
1. THE Recourse_App SHALL let the person start a chat from home in their own words and SHALL list their chats newest first.
2. THE Recourse_App SHALL send each message once under a client request id, and SHALL reuse that id when the same message is retried on the same matter.
3. WHILE a saved request is queued or running, THE Recourse_App SHALL check it at the web app's interval and SHALL stop checking when none is, when the screen closes or when the app leaves the foreground; leaving SHALL NOT stop the work on the server.
4. THE Recourse_App SHALL let the person pause, resume or cancel a pending response and SHALL say in plain words whether a response is waiting, being prepared, paused or failed.
5. WHILE a matter has no confirmed jurisdiction and none is proposed, THE Recourse_App SHALL say that the law depends on where it is happening and SHALL offer the covered jurisdictions as suggestions the person sends themselves.

_Traces to old spec: none (new requirements; D52)_
### Requirement 6: Facts and memory
**User Story:** As a client, I want to confirm or correct what my agent noted and what it remembers, so that nothing wrong is used or shared.
#### Acceptance Criteria
1. THE Recourse_App SHALL ask about each detail the agent noted one at a time, with the Shared core's questions and answers, jurisdiction first, and SHALL say that nothing is used or shared until it is confirmed.
2. THE Recourse_App SHALL let the person confirm or reject a proposed fact and correct a confirmed one, and SHALL send a correction with the version it was read at.
3. WHEN a fact or memory changed elsewhere since it was read, THE Recourse_App SHALL show the latest value and say so, and SHALL NOT overwrite it.
4. THE Recourse_App SHALL show what the agent remembers with the Shared core's labels and grouping, and SHALL let the person correct, dispute, keep or forget an item and turn cross-chat memory on or off.
5. THE Recourse_App SHALL ask the person to confirm before forgetting an item and SHALL say that it cannot be undone.

_Traces to old spec: none (new requirements; D52)_
### Requirement 7: Answers and sources
**User Story:** As a client, I want an answer to read clearly and show where it came from, so that I can check it.
#### Acceptance Criteria
1. THE Recourse_App SHALL render answer text as Markdown with tables, and SHALL NOT render HTML or images.
2. THE Recourse_App SHALL open only `http` and `https` links without credentials, by the Shared core's rule, and SHALL show any other link as plain text.
3. THE Recourse_App SHALL list an answer's sources in the order they appear and SHALL follow each cited link with a numbered marker that opens that source.
4. THE Recourse_App SHALL show answers in the reading face and the person's own messages in a quiet pill, as the web app does.

_Traces to old spec: none (new requirements; D52)_
### Requirement 8: Notifications in the app
**User Story:** As a client, I want to see what changed in my matters, so that I know when to look.
#### Acceptance Criteria
1. THE Recourse_App SHALL show in-app notifications only through the Shared core's safe projection: a type and a status, never content.
2. THE Recourse_App SHALL refresh notifications only while it is in the foreground, and SHALL say that a notification is never consent, authority, approval, delivery, engagement or a completed action.
3. THE Recourse_App SHALL open a notification's matter by its id, and SHALL NOT treat opening as reading it.

_Traces to old spec: none (new requirements; D52)_
### Requirement 9: Documents
**User Story:** As a client, I want to add a document from my files or my camera, so that my agent can read it.
#### Acceptance Criteria
1. THE Recourse_App SHALL let the person add a document from the files picker, the camera or a document scan, and from another app's share sheet.
2. THE Recourse_App SHALL send only the types the API accepts (PDF, DOCX, PNG and JPEG), SHALL convert HEIC photos to JPEG on the device first, and SHALL combine a multi-page scan into one PDF.
3. THE Recourse_App SHALL upload with progress, SHALL retry under the same idempotency key after a dropped connection, and SHALL show the scan and quarantine wait as the web app does.
4. THE Recourse_App SHALL delete temporary camera and scan files once the upload is accepted or abandoned.
5. THE Recourse_App SHALL open a cited passage of a document at its anchor.

_Traces to old spec: none (new requirements; D52)_
### Requirement 10: Lawyers and consent
**User Story:** As a client, I want to find a lawyer and share my matter with them from my phone, knowing exactly what is shared.
#### Acceptance Criteria
1. THE Recourse_App SHALL show the directory and profiles from the same API, with the same order and labels as the web app.
2. THE Recourse_App SHALL show the exact disclosure preview before any sharing and SHALL send the approval for that exact preview only.
3. THE Recourse_App SHALL take screening and substantive consent on the same exact packages as the web app.
4. A notification, a push notification or a tap on one SHALL NOT be consent, and SHALL NOT approve anything.

_Traces to old spec: none (new requirements; D52)_
### Requirement 11: Push notifications
**User Story:** As a client, I want my phone to tell me when a lawyer replies, without showing anyone what it is about.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL register a Device token only for the signed-in person, SHALL forget it on sign-out and on account deletion, and SHALL keep it out of logs.
2. A Push notification SHALL carry no content: no name, fact, matter title, message text or document name, only a fixed wording and an opaque id.
3. THE Recourse_Platform SHALL send a Push notification only for an event that already writes an in-app notification under `operations` Requirement 35, and SHALL NOT make push a second notification store.
4. THE Recourse_App SHALL let the person turn push off and set quiet hours, once the owner decides push preferences (Open question 3).
5. WHEN a Push notification is tapped, THE Recourse_App SHALL open the Route for its id after sign-in, and SHALL show nothing from it before.

_Traces to old spec: none (new requirements; D52)_
### Requirement 12: Privacy on the device
**User Story:** As a client, I want my matter to leave nothing behind on my phone, so that someone who picks it up learns nothing.
#### Acceptance Criteria
1. THE Recourse_App SHALL hold server data in memory only, SHALL NOT persist a query cache, a narrative, a fact, an answer or document text, and SHALL keep on the device only what the web app keeps in the browser (document file names).
2. THE Recourse_App SHALL turn off Android backups of its data and SHALL keep tokens out of any backup.
3. THE Recourse_App SHALL hide its content in the app-switcher snapshot.
4. THE Recourse_App SHALL offer a Face ID, Touch ID or Android biometric lock, on or off by default as the owner decides (Open question 8).
5. THE Recourse_App SHALL write no content to logs, crash reports or analytics.

_Traces to old spec: none (new requirements; D52)_
### Requirement 13: Design and accessibility
**User Story:** As a client, I want the app to look and work like Recourse and to work with my phone's accessibility settings.
#### Acceptance Criteria
1. THE Recourse_App SHALL follow the design system: greys and black, colour only for state, Title Case labels and headings, and no uppercase overlines.
2. THE Recourse_App SHALL give every control a touch target of at least 44 by 44 points and an accessible name and role.
3. THE Recourse_App SHALL work with VoiceOver and TalkBack, larger text sizes, and reduced motion.

_Traces to old spec: none (new requirements; D52)_
### Requirement 14: Deleting an account in the app
**User Story:** As a client, I want to delete my account from the app, as the App Store and Google Play require.
#### Acceptance Criteria
1. THE Recourse_App SHALL let a signed-in person start deleting their account from inside the app.
2. THE Recourse_Platform SHALL delete or retain each record of the account under the retention classes of `operations` Requirement 29 and the data requests of `professional-presence`, and SHALL say which records it keeps and why.
3. THE Recourse_Platform SHALL treat a professional's published agents and firm, billing records and packages already shared with lawyers as the owner decides (Open question 9).

_Traces to old spec: none (new requirements; D52)_
### Requirement 15: Builds and release
**User Story:** As the owner, I want every app build checked and every store release reviewed, so that a phone build is never less safe than the web.
#### Acceptance Criteria
1. THE Recourse_Platform's CI SHALL type-check and test the Recourse_App and the shared packages it compiles on every change.
2. THE Recourse_App SHALL keep native folders generated from its configuration, and SHALL NOT keep hand-edited native code.
3. A Store build SHALL be made only after the owner decides how builds are made (Open question 2) and the app's identity (Open question 7).
4. THE store listings SHALL declare the data the Recourse_App collects as it actually does, in Apple's privacy labels and Google Play's data safety form.
5. A Store build SHALL point at a deployment whose capability report shows Native sessions allowed, and SHALL NOT be released before its review is recorded in the `operations` Requirement 24 evidence format.

_Traces to old spec: none (new requirements; D52)_
### Requirement 16: What the apps are not
**User Story:** As the owner, I want the apps' limits stated, so that nobody describes them as more than they are.
#### Acceptance Criteria
1. THE Recourse_App SHALL NOT work offline on matter content: without a connection it SHALL say so and show nothing it fetched earlier.
2. THE Recourse_App SHALL NOT take or make a payment.
3. THE Recourse_App SHALL NOT offer guest chat until the owner decides it (Open question 6), and SHALL NOT offer professional features until the owner decides them (Open question 5).
4. THE Recourse_App SHALL NOT be described as available before a Store build is approved by both stores.

_Traces to old spec: none (new requirements; D52)_
## Open questions
Each question lists the options and what exists today. Tasks that wait on an answer are marked in `tasks.md`.
1. **When the apps ship.** D52 records the owner's direction to build native apps; work started on 2026-11-28. Options: (a) release after the P0 submission; (b) release alongside P0 work. No P0 task depends on this spec. Today: nothing is released. This is roadmap question RM8.
2. **How builds are made.** Options: (a) Expo Application Services (EAS), a new SaaS under D19; (b) local builds and CI runners with Xcode and the Android SDK. Today: development builds are made locally.
3. **Push channel and preferences.** `operations` Requirement 35 makes in-app the only P0 notification channel. Options: (a) Apple Push Notification service through Firebase Cloud Messaging in the existing GCP project; (b) each platform's service directly. Push preferences and quiet hours are not specified anywhere. Today: no push exists.
4. **Crash reporting.** Options: (a) none; (b) a provider configured to send no content. A provider is a new subprocessor. Today: none.
5. **Professional features in the first release.** Options: (a) client features only; (b) the review inbox quick actions (approve, edit or hold a reply, take over a conversation, screening decisions). Today: client features only.
6. **Guest chat in the app.** Options: (a) sign-in only; (b) guest chat as on the web, with the hand-off to an account. Today: sign-in only.
7. **App identity and developer accounts.** The app's name, the bundle ids (a placeholder `tech.getrecourse.app` is used today), and whether the Apple and Google developer accounts belong to an organisation or a person.
8. **Biometric lock by default.** Options: (a) on by default; (b) offered and off by default. Today: not built.
9. **What account deletion does.** Options to decide for: a professional's published agents and firm; billing records the law requires keeping; packages already shared with lawyers. Clerk's user can be deleted from the app through Clerk's API. Today: no account deletion endpoint exists.
10. **Screenshots inside the app.** Options: (a) allow them, and hide content only in the app-switcher (Requirement 12.3); (b) block screenshots and screen recording on Android and hide content while recording on iOS. Today: neither.
11. **Sign-in methods.** Options: (a) email code only; (b) email code, Google and Sign in with Apple. Offering Google requires Sign in with Apple on iOS (Requirement 2.4). Today: email code only.
