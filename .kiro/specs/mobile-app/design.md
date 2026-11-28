# Design Document
## Overview
The Recourse_App is a second client of the Recourse_Platform. It is built with React Native and Expo in `mobile/`, compiles the same TypeScript the web app uses for its API client and its shared wording, and reaches the same API with the same accounts. It adds screens, not rules: every decision that matters is made on the server, behind the same routes and checks the web app uses.

Three things make that hold:
1. **One shared core.** `packages/core` holds the API client, its types and every rule or sentence both apps must show the same way: the timeline's wording, fact-check questions, memory labels, notification projection, the safe-link rule, sources and routes. The web app re-exports it from `frontend/src/lib`; the app imports it directly.
2. **One set of tokens.** `packages/tokens` is generated from `frontend/src/design/tokens.css` by `packages/tokens/scripts/build-tokens.mjs`, and a web test fails when it is stale.
3. **One set of addresses.** `packages/core/src/routes.ts` defines the Routes. The web app shows them in the address bar; the app uses them for screens, links and notifications.
## Architecture
### Repository layout
```
recourse/
  packages/core/     shared TypeScript: API client, types, wording and rules
  packages/tokens/   design tokens generated from tokens.css (light and dark)
  frontend/          web app; frontend/src/lib re-exports packages/core
  mobile/            Expo app (expo-router); imports packages/core and packages/tokens
  backend/           API; accepts Native sessions behind CLERK_ALLOW_NATIVE_SESSIONS
```
There are no npm workspaces. Vite, Metro, TypeScript and Jest each resolve `../packages` through their own path settings, and the shared packages have no dependencies of their own, so neither app can end up with two copies of React.
### Sign-in
The app uses `@clerk/expo` with a custom email-code flow that signs in, or creates the account when the email is new. Clerk keeps its session token through `expo-secure-store` (Keychain or Keystore). The shared API client asks the app's token provider for a fresh token on each request.

A Native session token carries no `azp` claim. The API accepts one only while `CLERK_ALLOW_NATIVE_SESSIONS` is on; a token that carries an `azp` is still checked against `CLERK_AUTHORIZED_PARTIES`. The capability report shows `native_sessions_allowed`.
### Server data on the device
Server data goes through TanStack Query with no persistence. The query cache lives in memory, refetches when the app returns to the foreground, and is cleared when the person signs out. The conversation's request polling is the web app's `useConversationWork`, with app-state changes in place of the browser's visibility events.
### Navigation
expo-router screens follow the Routes: `/` home, `/m/<id>` a conversation, `/m/<id>/facts` its facts, `/notifications`, `/memory` and `/account`. Signed-out people are sent to `/sign-in`. A Route the app does not have yet opens a "Not in the App Yet" screen.
### Push (planned)
```
event writes in-app notification (operations Req 35)
  └─ outbox: push intent {person, notification id}
       └─ sender: content-free payload {kind, id} to each Device token
            └─ tap → app opens Route for id after sign-in → screen loads data through the API
```
The push payload never carries content. The app fetches what it shows after sign-in, through the same authorised routes.
## Components and Interfaces
### Proposed routes (new on the API)
| Route | Purpose | Phase |
|---|---|---|
| `POST /v1/devices` | Register a Device token for the signed-in person (platform, token, app version); idempotent | Push |
| `DELETE /v1/devices/{id}` | Forget a Device token (sign-out) | Push |
| `GET/PATCH /v1/notification-preferences` | Push on or off, quiet hours (Open question 3) | Push |
| `POST /v1/account/deletion` | Start deleting the account (Open question 9) | Store release |

Every other screen uses routes the web app already uses.
### Planned modules
- `mobile/src/lib/session.tsx`: the token provider for the shared client and the in-memory query cache.
- `mobile/src/lib/useConversationWork.ts`: request polling.
- `mobile/src/components/Markdown.tsx`: the answer renderer (Markdown through `marked`'s lexer, no HTML, no images, safe links, citation markers).
- `mobile/src/components/FactCheckCard.tsx`, `Timeline.tsx`, `Composer.tsx`, `ui.tsx`.
- Later: a document picker and scanner module, an upload queue, a push registration module and an app-switcher cover.
### What is reused, not rebuilt
- Every API route, the request and job model, idempotency and the Problem body.
- The safe notification projection and navigation targets (`packages/core/src/notifications.ts`).
- The timeline wording (`packages/core/src/timeline.ts`), fact checks (`factCheck.ts`), memory labels (`memory.ts`), sources and the safe-link rule (`sources.ts`), errors (`errors.ts`).
- Screening, consent, disclosure and review: the same server gates.
## Data Models
The app stores nothing new on the server until push:
- **Device**: id, person, platform (`ios` or `android`), push token (secret-classed, never logged), app version, created and last-seen times. Deleted on sign-out, on token rotation and on account deletion.
- **Notification preference**: person, push on or off, quiet-hours window and time zone.

On the device, Clerk's session token is the only stored secret. No server data is stored.
## Key invariants
1. The app holds no authority: every consent, approval and disclosure is decided by the server.
2. Nothing the app shows is cached to storage; signing out clears memory.
3. No Route, link, push payload, log line or crash report carries content.
4. Wording both apps show comes from one place, the shared core.
5. A Native session is accepted only when the deployment allows it, and never in place of an `azp` check that applies.
## Correctness Properties
### Property 1: Same gates
For any action available in the app, the server route and checks are the ones the web app uses; there is no app-only route that changes a matter, a consent or a disclosure.
### Property 2: Content-free outside the app
For any push payload, Route, deep link or log line the app or the API produces for the app, no name, fact, message text, matter title or document name appears.
### Property 3: Nothing left behind
After sign-out, the app's memory holds no server data and its storage holds nothing but what the web app keeps (document file names).
### Property 4: One wording
For any sentence both apps show about a timeline event, a fact check, a memory, a notification or an error, both take it from the shared core.
### Property 5: Native sessions only when allowed
With `CLERK_ALLOW_NATIVE_SESSIONS` off, a token without `azp` is refused; with it on, it is accepted; a token with a present `azp` outside the authorised parties is refused either way.
### Property 6: A notification is not consent
No push, in-app notification or tap on one approves, grants or sends anything.
## Error Handling
- Network failures show the shared core's plain sentences and a way to try again; nothing is retried that could send a message twice, because sends reuse their client request id.
- A 412 on a fact or memory correction shows the latest value and asks the person to correct it again.
- A 404 on marking a notification read removes it from the list and refreshes.
- A Route the person may not open shows the same refusal as the web app.
- A build without its API address or Clerk key shows what is missing and sends nothing.
## Testing Strategy
- Shared core: the web app's `node --test` suites run against `packages/core` directly.
- App: Jest with `jest-expo` and React Native Testing Library for components (the answer renderer's link and HTML rules, sign-in error wording, fact checks).
- Journeys: Maestro flows for Journeys A and B on a simulator or device against staging, with a labelled sample matter. Real integrations only; no mock adapter on a production path (D34).
- Store builds: the privacy-label declarations are checked against the app's actual network calls before submission.
- CI: the `mobile` job type-checks the app with the shared packages and runs its tests.
## Current state and gaps
As of 2026-11-28:
- **Groundwork** exists on branch `mobile-phase-0`: `CLERK_ALLOW_NATIVE_SESSIONS` and its tests, `packages/core` and `packages/tokens`, the web app's Routes and a stale e2e heading fixed. Not merged.
- **Chat** exists on branch `mobile-phase-1`: the Expo app with email-code sign-in, home, conversations with polling, fact checks, the jurisdiction prompt, Matter Facts, answers with sources, notifications and memory. It type-checks, its tests pass and it bundles for iOS and Android. It has not signed anyone in on a device, because the Clerk instance's Native API and the API setting are not yet turned on.
- **Not started:** Sign in with Apple, documents, lawyers and consent, push, universal links, account deletion, app-switcher privacy, the accessibility pass and store builds.
### What must exist first
- Clerk's Native API turned on for the instance, and `CLERK_ALLOW_NATIVE_SESSIONS=true` on the deployment the app uses.
- For documents: upload idempotency (`private-documents` task 6.1).
- For consent: the disclosure screen copy (`consent-and-agent-network` task 5.5).
- For push: the in-app notification record and routes (`operations` tasks 17.1 to 17.3).
- For account deletion: data requests (`professional-presence` task 7.2) and the retention classes (`operations` task 13.1).
## Differences from the old spec
The old spec had no mobile app. Document 04 replaced an earlier Expo default with a mobile-first web app; D52 brings native apps back as a second client, beside the web app, which stays the primary P0 surface.
