# Mobile app: review and plan (draft)

Status: draft, 28 November 2026. **Owner direction 2026-11-28: native iOS and
Android apps built with React Native (Expo), in this repository.** Nothing is
built or scheduled. The direction changes the selected stack, so it is recorded
as **D52** (draft entry in section 10) when the `mobile-app` spec joins the
package in one change. Written from a read of the
frontend, backend, specs and steering, and a walk through the web app at
375×812 in the design preview.

## 1. What Recourse is today

- **Product.** A person describes a legal problem to their own persistent
  agent. The agent asks follow-ups, has the person confirm facts and the
  jurisdiction, answers with numbered citations, reads uploaded contracts, and,
  with the person's explicit approval of the exact package, contacts
  independently owned lawyer and firm agents. Lawyers build those agents by
  conversation, review held replies, and take over conversations. Operators
  verify professionals and run capabilities.
- **Web app** (`frontend/`, about 45,000 lines). React 18 + Vite + Clerk. There is
  no router: `App.tsx` switches on one `view` state (chat, practice, directory,
  notifications, memory, budgets, operator), and URL parameters are read once
  and then removed. The UI is already responsive: below 860px the sidebar
  becomes a drawer, the inspector a sheet, and the document pane full screen.
  Playwright covers 375×812 and axe checks. There is no PWA manifest, service
  worker or safe-area handling.
- **API** (`backend/`, about 87,000 lines). FastAPI on Cloud Run with 31
  routers under `/v1`. Authentication is a bearer token only: no cookies, CORS
  or CSRF. Every agent action is asynchronous: a `202` with a request or job id,
  which the client then polls (chat every 1.5 s, notifications every 15 s).
  There is no streaming, no push and no email for notifications.
- **Roadmap.** P0 is "mobile-first web" (steering `product.md`, docs/04:5, which
  explicitly replaced an earlier Expo default). No milestone M0–M7 is met yet.
  The submission period closes on 4 December 2026. A native app is post-P0
  backlog work and must not become a prerequisite of anything in M0–M7.

## 2. Recommendation

**Build a native app for people (the client side) with Expo / React Native,
sharing a TypeScript core with the web app. Leave the lawyer and operator
consoles on the web for now, and add a small set of lawyer actions to the app
later.**

Why native rather than wrapping the web app:

- What makes a phone version worth having is native: lock-screen pushes when a
  lawyer replies or the agent needs a decision, scanning a contract with the
  camera, opening a PDF from Mail or Files through the share sheet, Face ID
  lock and hiding the app-switcher snapshot. A wrapped SPA can reach some of
  these through plugins, but the chat, keyboard and sheet behaviour stays
  web-like, and Apple rejects thin wrappers (guideline 4.2).
- The client flows are a manageable port. They are chat, fact cards,
  citations, documents as extracted text (no PDF rendering anywhere), the
  contact stepper, notifications and memory. The heavy screens are the
  professional and operator consoles (about 15,000 lines), and those stay on
  the web.
- About 40% of `frontend/src/lib` is pure TypeScript and can move to a shared
  package as it is: the API types and calls, errors, sources, turn content,
  fact labels and groups, notifications and their navigation targets, handles,
  title case and contact send. The web app and the mobile app then call the
  backend through one client.

The target is native apps on iOS and Android, installed from the App Store
and Google Play. React Native renders real platform views (UIKit on iOS,
Android Views), not a web page. Expo is its toolchain: it produces a normal
Xcode project and Gradle project (`expo prebuild`), so Swift or Kotlin can be
added wherever a platform feature needs it.

Ways to build both apps:

| Option | Codebases | For | Against |
|---|---|---|---|
| React Native / Expo (recommended) | 1 for both platforms, sharing TS with the web | Native UI on both; push, camera, scanner, share sheet and Face ID through native modules; reuses the API client, types and tested logic; the team already works in TS and React | Client screens and about 9,000 lines of CSS rewritten as native styles; some platform polish needs native modules |
| Fully native: SwiftUI (iOS) + Jetpack Compose (Android) | 2, plus the web | The most platform-exact feel and newest OS features on day one | Every screen and rule built twice, in two languages the repo doesn't use; nothing shared with the web except a generated API client; roughly double the build and test work |
| Kotlin Multiplatform (shared logic) + SwiftUI and Compose screens | 2 UIs, 1 shared core | Native UI with shared business logic | Same two-UI cost; a third language; still no sharing with the web |
| Flutter | 1 | One codebase, good performance | Draws its own widgets rather than platform ones; Dart; nothing shared with the web |

A web app in a native shell (Capacitor) or an installable PWA is not a
native app and is ruled out by the owner's direction. The PWA steps in
Phase 0 (safe areas, URL routes) stay because the web app benefits from them.

## 3. Decisions to record first (proposed D52)

1. **Native client allowed.** It amends the stack lock (`stack.md`: "React + Vite
   + TypeScript … Firebase Hosting") and docs/04:5. Web stays the primary P0
   surface; mobile is a backlog spec in the same way as `legal-agents` and
   `billing`. This also changes Roadmap Req 23.6's "sixteen specs" count.
2. **Build service.** EAS Build/Submit is new SaaS (D19 prefers GCP and AWS
   credits). The alternative is `expo prebuild` with local Xcode/Gradle builds,
   or GitHub Actions macOS runners. Recommendation: local and CI builds, no EAS,
   at least until release volume justifies it.
3. **Push channel.** Firebase Cloud Messaging (it is on GCP, delivers to APNs,
   and is not Firebase Auth, which stays excluded). Operations Req 35 makes
   in-app the only P0 channel, so push is a new channel with its own
   requirements.
4. **Crash reporting.** None at first, or a self-hosted or scrubbed option.
   Trust steering forbids narratives in logs, which rules out default crash SDKs
   that capture screens or breadcrumbs.

## 4. Architecture

```
recourse/
  packages/core/        ← shared TS: api client, types, pure lib/* (moved from frontend/src/lib)
  packages/tokens/      ← design tokens generated from frontend/src/design/tokens.css into TS (light + dark)
  frontend/             ← web app, imports @recourse/core
  mobile/               ← Expo app (expo-router), imports @recourse/core and @recourse/tokens
```

- **Same repository, separate app.** The mobile app lives in `mobile/` in
  this repository as its own Expo project, linked by npm workspaces. It uses
  the same backend, the same Clerk instance (same accounts, with Clerk's native
  API turned on), and the same GCP project (`recourse-513902`) for FCM. It has
  its own bundle ids and store listings. A separate repository would mean
  publishing the shared core as a package, and API changes could no longer
  land in one commit with the app code that needs them.
- **Shared core.** Pull `req`/`reqRaw`/`upload` into `packages/core` behind
  three injected functions: a base URL, a token provider and secure storage.
  Remove the `globalThis.Clerk` fallback in `documentsExtendedApi.ts`
  (`replaceDocument`). Polyfill `crypto.randomUUID` and `URL` on Hermes. Move
  the pure `node --test` tests with the code.
- **Navigation.** Use expo-router with real routes. These double as
  deep-link paths, so the web app should adopt the same ones (Phase 0):
  - `/` home (composer and recent chats)
  - `/m/[matterId]` conversation, with `?panel=facts|documents|lawyers|research|activity` as a native sheet
  - `/m/[matterId]/documents/[documentId]` document text with anchors
  - `/lawyers` directory, `/@[handle]` profile
  - `/notifications`, `/memory`, `/settings`
  - `/invite/[id]`
- **State.** Use TanStack Query for server state, polling and pausing on
  `AppState` (replacing `document.visibilityState`), with no persisted query
  cache (see the privacy rules below). Keep `useConversationWork`'s request
  lifecycle as is.
- **Auth.** Use `@clerk/clerk-expo` with tokens in the Keychain or Keystore
  through SecureStore. Sign-in goes through Clerk's native components or an
  OAuth deep-link redirect in place of `forceRedirectUrl: window.location.href`.
  Port the guest-to-account claim in `AuthGate.tsx` unchanged. If Google or
  another social sign-in is offered, **Sign in with Apple is required** (App
  Store 4.8).
- **Rendering.** Answers use a Markdown renderer with the same rules as
  `MessageContent.tsx`: no HTML, no images, http(s) links only, and inline
  numbered citation markers from `sources.ts`. Answers are Source Serif 17px
  with no bubble, and people's own messages are a quiet pill. Keep the
  monochrome rules, the colour-has-one-job rule and Title Case labels.
- **Uploads.** Use the document picker, camera and VisionKit or ML Kit scanner
  (multi-page to PDF), and import from the share sheet. Convert HEIC to JPEG on
  the device, because the API accepts PDF, DOCX, PNG and JPEG only. Send the
  raw body, which the API already accepts, with a background upload task.

## 5. Backend and hosting changes

Ranked by need. Each is small. Items 1, 2 and 5 are needed before any store
build.

1. **Accept native Clerk tokens.** `core/auth.py:85-87` rejects any token whose
   `azp` is not a listed HTTPS origin. Native SDKs send no Origin, so their
   tokens will fail. `core/deployment.py:113` refuses an allowlist that is not
   all HTTPS origins. Add an explicit setting that admits tokens without `azp`
   (or with a known native value) and keeps the origin check for those that
   have one. Test against a real Clerk native session.
2. **In-app account deletion** (App Store 5.1.1(v)). Matter deletion exists
   (`inquiries.py:549`). Nothing deletes an account, its memory, documents,
   agents and the Clerk user. Retention classes are still provisional
   (`docs/retention-policy.md`).
3. **Devices and push.** Add a `devices` table and `POST/DELETE /v1/devices`
   (platform, FCM token, app version), removed on sign-out. Add a worker-side
   FCM HTTP v1 sender fed from notification creation through the outbox.
   Payloads are **content-free** (type, opaque object id and safe status only,
   under personal-agent Req 24 and operations Req 35). The lock screen says
   things like "Your agent has an update", never a name, fact or document.
4. **Notifications for what people wait on.** A settled agent reply, a direct
   chat message, a task waiting on you, and a finished scan or extraction
   create no notification today (`conversation_work` never calls
   `create_notification`). `task_waiting` and `task_updated` exist but nothing
   produces them. Add per-user preferences and quiet hours, which don't exist.
5. **Universal and app links.** Serve `/.well-known/apple-app-site-association`
   and `assetlinks.json` from Firebase Hosting for the paths in section 4.
   Change invitation email links to `/invite/<id>`.
6. **Uploads over cellular.** Firebase Hosting proxies cap requests at 60 s.
   Either call the Cloud Run URL directly from the app (check
   `TRUSTED_PROXY_HOPS`) or add signed resumable GCS uploads that feed the
   existing scan and quarantine path.
7. **API contract.** Publish a frozen OpenAPI file in CI (it is dev-only today)
   and add a `minimum_app_version` check, because `/v1` has no negotiation and
   old app builds live for months.
8. **Guest chat on phones.** The per-IP cap (5 per day) will trip behind carrier
   NAT. Consider App Attest and Play Integrity. Guest chat is currently off.
9. **Optional.** A long-poll or SSE endpoint for request state, to cut 1.5 s
   polling on battery. Silent push covers most of this.

## 6. Trust and privacy rules for the device

From `trust-and-implementation.md`, personal-agent Req 24 and docs/02 §6:

- Store no narratives, facts, answers or document text on the device. Keep
  the query cache in memory only and clear it on sign-out. Only document file
  names stay on the device, matching `documentNames.ts`.
- Tokens go in the Keychain or Keystore. Nothing sensitive goes into URLs,
  deep links, notification payloads or logs.
- Hide content in the app-switcher snapshot, with an optional Face ID or
  biometric lock. This is new: no rule covers OS screenshots yet, so it needs a
  requirement.
- Uploaded files go through the same scan and quarantine as on the web.
  Temporary camera and scan files are deleted after upload.
- A notification is never consent. Every approval happens on the same exact
  disclosure preview as on the web.

## 7. Phases

Phase sizes are relative. None of this starts before P0 work unless the owner
reprioritises.

| Phase | Scope | Exit criteria |
|---|---|---|
| **0. Shared groundwork** (helps the web too) | Extract `packages/core` and `packages/tokens`; configurable base URL; URL routes in the web app; PWA manifest, `viewport-fit=cover` and safe areas; native `azp` setting; account deletion endpoint; fix the stale e2e heading ("What can I help you with?" vs "What's going on?") | Web tests green on the shared core; native-style token verified on staging |
| **1. Chat MVP** | Expo shell, Clerk sign-in (+ Apple), home, conversation with polling, fact check cards, jurisdiction confirmation, answers with citations and sources sheet, notifications list (polled), memory page, light/dark | Internal TestFlight and Play internal track; Journey A steps 1–5 on a real device against staging |
| **2. Documents** | Picker, camera scan, share-sheet import, HEIC→JPEG, upload progress and scan wait, document text with anchor highlight, review scopes | Upload a contract from Files and from the camera; open a cited clause from an answer |
| **3. Lawyers and consent** | Directory and profiles, contact stepper with disclosure preview, screening and substantive consent, direct chat, consultations, quotes and invoices (open or share receipts) | Journey A steps 7–12 and Journey B on a device; consent copy identical to web |
| **4. Push and links** | Device registration, FCM sender, new notification producers, preferences and quiet hours, universal links, notification taps opening the right screen | A lawyer reply wakes a locked phone with a content-free push that opens the matter |
| **5. Store release** | Privacy labels, in-app account deletion, accessibility pass (VoiceOver, TalkBack, Dynamic Type, 44pt targets), app-switcher privacy, guest chat if enabled, review notes and test account | Approved on both stores; roadmap Req 13 style review recorded for mobile |
| **Later** | Lawyer quick actions (review inbox: approve, edit or hold a reply; take over a conversation; screening decisions); voice (P1, after the core network passes acceptance) | — |

**Phase 0 progress (28 November 2026, branch `mobile-phase-0`, not committed):**

- Done: `CLERK_ALLOW_NATIVE_SESSIONS` (off by default) admits Clerk tokens with
  no `azp`; a present `azp` is still checked. It is reported as
  `native_sessions_allowed` in the capability report.
- Done: `packages/core` holds the API client (with `setApiBaseUrl`, `apiUrl`
  and `sessionToken`), errors, sources, fact labels and groups,
  notifications, matters, handles, document polling, contact send, title case
  and routes. `frontend/src/lib/*` re-exports them, so web imports are
  unchanged. `replaceDocument` no longer reads `globalThis.Clerk`.
- Done: `packages/tokens` is generated from `tokens.css`
  (`node packages/tokens/scripts/build-tokens.mjs`). It has 87 colours in
  light and dark, plus sizes, type and fonts. A frontend test fails when it is
  stale.
- Done: the web app has addresses: `/m/<id>`, `/lawyers`, `/notifications`,
  `/memory`, `/usage`, `/operator`, `/practice[/<tab>]` and `/invite/<id>`.
  Reload, Back, Forward and links work. The design preview is unaffected.
- Done: the e2e home heading now reads "What's going on?".
- Dropped: the web manifest and safe-area CSS. The apps are native, so these
  would only serve an installed web app.
- Waiting on owner decisions: account deletion. It needs answers on what
  happens to a lawyer's published agents and firm, what billing records the
  law requires keeping, and how to treat packages already shared with
  lawyers. Clerk user deletion can run from the app through Clerk's own API.

## 8. Testing

- Shared core: the existing `node --test` suites move with the code.
- App: Jest with React Native Testing Library for components, and Maestro flows
  for Journeys A and B against staging with a labelled sample matter. Use real
  integrations, never mock adapters on production paths (D34).
- Reuse the `src/preview/fixtures.ts` data for a development-only screen
  gallery, kept out of release builds.

## 9. Open questions for the owner

1. ~~Native iOS and Android apps: one React Native / Expo codebase, or separate
   SwiftUI and Jetpack Compose apps?~~ Decided 2026-11-28: React Native with
   Expo, one codebase, in this repository.
2. When does this start relative to M4–M7 and the 4 December submission?
3. EAS or local and CI builds? (D52.2)
4. Do lawyers need the app at launch, or are client flows enough for v1?
5. Is guest chat part of the mobile v1?
6. Which app identity and bundle ids, and which Apple and Google developer
   accounts (organisation or individual)?
7. Should a biometric lock be on by default for a legal app?

## 10. Draft decision entry (for docs/06, section 24)

Goes into `docs/06-research-and-decisions.md` in the same change that adds the
`mobile-app` spec, with the plan, manifest, roadmap trace and open-question
index (roadmap Requirements 23.6 and 24.3).

### D52 Native iOS and Android apps with React Native (Expo), in this repository

**Status:** Owner direction 2026-11-28; nothing built or scheduled · **Owner:** Ijidai · **Date:** 2026-11-28 · **Evidence:** `.kiro/drafts/mobile-app.md`, later `.kiro/specs/mobile-app/`.

1. **Direction.** The owner wants native apps on iOS and Android, installed from the App Store and Google Play. A web wrapper or installable web app does not meet this.
2. **Framework.** React Native with Expo, one codebase for both platforms, in TypeScript. Separate SwiftUI and Jetpack Compose apps, Kotlin Multiplatform and Flutter were considered and not chosen: each builds the screens and the consent and privacy rules again outside the shared TypeScript, and SwiftUI with Compose builds them twice.
3. **Repository.** The app lives in `mobile/` in this repository. Code both apps use moves to `packages/core` (API client, types, pure logic) and `packages/tokens` (design tokens), linked by npm workspaces. It uses the same API, Clerk instance and GCP project as the web app.
4. **Stack change.** This amends `stack.md` (frontend: React + Vite + TypeScript on Firebase Hosting) and docs/04-architecture-and-data.md line 5, which replaced an earlier Expo default with mobile-first web. The web app stays the primary P0 surface; P0 scope, R01–R28 and milestones M0–M7 are unchanged, and no P0 task depends on the mobile spec.
5. **Structure.** The package gains one feature spec, `mobile-app`: 16 feature specs and the roadmap, 17 in total. Steering's spec count is the owner's edit.
6. **Not decided here.** When the work starts relative to M4–M7. EAS or local and CI builds (EAS is new SaaS under D19). FCM as the push channel, push preferences and quiet hours (operations Requirement 35 makes in-app the only P0 channel). Crash reporting. Whether lawyers get app features in v1. Guest chat on mobile. App identity, bundle ids and developer accounts. A biometric lock default.
7. **What this does not do.** It builds no app, sends no push and changes no consent, disclosure or notification-content rule. Every approval in the app uses the same exact disclosure preview as the web.
