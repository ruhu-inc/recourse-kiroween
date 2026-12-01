# Implementation Plan
## Overview
Every requirement has a task. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions". A task whose work exists on an unmerged branch says so; it stays open until the work is merged and its check is recorded.

The groups follow the plan's phases: shared groundwork (group 1), the app shell and chat (groups 2 and 3), documents (group 4), lawyers and consent (group 5), push and links (group 6), privacy, accessibility and account deletion (group 7), store release (group 8). Group 9 holds the tests.

When the apps ship is the owner's decision (Open question 1). No P0 task depends on this spec.
## Tasks
- [ ] 1. Shared groundwork
  - [ ] 1.1 Accept Native sessions behind a deployment setting
    - Add `CLERK_ALLOW_NATIVE_SESSIONS`, off by default. With it on, accept a Clerk token with no `azp`; keep refusing a present `azp` outside `CLERK_AUTHORIZED_PARTIES`. Report `native_sessions_allowed` in the capability report. Test the refusal by default, the acceptance when allowed, and a present bad or empty `azp`.
    - Work exists on branch `mobile-phase-0`.
    - _Requirements: 2.2, 2.3_
    - _Old task: none_
  - [ ] 1.2 Move shared code to `packages/core` and generate `packages/tokens`
    - Move the API client, its types and the shared wording and rules from `frontend/src/lib` to `packages/core`, re-exported unchanged for the web app. Give the client a base URL and a token provider. Generate the tokens from `tokens.css` and fail a web test when they are stale.
    - Work exists on branches `mobile-phase-0` and `mobile-phase-1`.
    - _Requirements: 1.2, 1.3, 3.2, 3.3, 3.4_
    - _Old task: none_
  - [ ] 1.3 Give the web app its Routes
    - Add `routes.ts` to the shared core and make the web app's address bar, reload, back and forward follow it. Paths carry opaque ids only.
    - Work exists on branch `mobile-phase-0`.
    - _Requirements: 4.1, 4.2, 4.3_
    - _Old task: none_
- [ ] 2. App shell and sign-in
  - [ ] 2.1 Create the Expo app and its CI job
    - Depends on 1.2.
    - Add `mobile/` with expo-router, the tokens, the fonts, light and dark, a "Not in the App Yet" screen for missing Routes, and a configuration check that refuses to run without the API address and the Clerk key. Add a CI job that type-checks the app with the shared packages and runs its tests. Keep native folders generated.
    - Work exists on branch `mobile-phase-1`.
    - _Requirements: 1.1, 1.3, 1.4, 1.5, 2.5, 13.1, 15.1, 15.2_
    - _Old task: none_
  - [ ] 2.2 Sign in with an email code
    - Depends on 1.1 and 2.1.
    - Sign in, or create the account when the email is new, with an email code through `@clerk/expo`; keep the session token in the Keychain or Keystore; clear all server data from memory on sign-out. Record a sign-in on a device against a deployment with Native sessions allowed.
    - Work exists on branch `mobile-phase-1`; not yet run against a deployment.
    - _Requirements: 2.1, 2.6, 12.1_
    - _Old task: none_
  - [ ] 2.3 Add Sign in with Apple and other sign-in methods (blocked: open questions 7 and 11)
    - Depends on 2.2.
    - Add the methods the owner chooses. If Google is offered, add Sign in with Apple on iOS through Clerk.
    - _Requirements: 2.4_
    - _Old task: none_
- [ ] 3. Chat
  - [ ] 3.1 Home and the conversation
    - Depends on 2.2.
    - Home with the composer, starters and chats. The conversation with the shared timeline wording, sending under a client request id reused on retry, polling while a request is queued or running and only in the foreground, and pause, resume and cancel.
    - Work exists on branch `mobile-phase-1`.
    - _Requirements: 3.3, 5.1, 5.2, 5.3, 5.4_
    - _Old task: none_
  - [ ] 3.2 Fact checks, the jurisdiction prompt and Matter Facts
    - Depends on 3.1.
    - Ask about each noted detail with the shared questions, jurisdiction first; offer the covered jurisdictions as suggestions; confirm, reject and correct with the version read, showing the latest value after a 412.
    - Work exists on branch `mobile-phase-1`.
    - _Requirements: 5.5, 6.1, 6.2, 6.3_
    - _Old task: none_
  - [ ] 3.3 Answers and sources
    - Depends on 3.1.
    - Render Markdown with tables, without HTML or images; open only safe links; list sources and add numbered markers to cited links. Show answers in the reading face.
    - Work exists on branch `mobile-phase-1`.
    - _Requirements: 7.1, 7.2, 7.3, 7.4_
    - _Old task: none_
  - [ ] 3.4 Notifications in the app
    - Depends on 2.2.
    - Show the safe projection, refresh only in the foreground, mark as read, and open a notice's matter by id.
    - Work exists on branch `mobile-phase-1`.
    - _Requirements: 8.1, 8.2, 8.3_
    - _Old task: none_
  - [ ] 3.5 What your agent remembers
    - Depends on 2.2.
    - Show memories with the shared labels and grouping; correct, dispute, keep and forget with a confirmation; turn cross-chat memory on or off.
    - Work exists on branch `mobile-phase-1`.
    - _Requirements: 6.4, 6.5_
    - _Old task: none_
  - [ ] 3.6 Guest chat and its hand-off (blocked: open question 6)
    - Depends on 3.1.
    - If the owner chooses guest chat in the app, port the web app's guest session and its hand-off to an account.
    - _Requirements: 16.3_
    - _Old task: none_
- [ ] 4. Documents
  - [ ] 4.1 Add a document from files, the camera, a scan or the share sheet
    - Depends on 3.1.
    - Offer the files picker, the camera, a multi-page document scan into one PDF, and import from the share sheet. Convert HEIC to JPEG on the device. Delete temporary files once the upload is accepted or abandoned.
    - _Requirements: 9.1, 9.2, 9.4_
    - _Old task: none_
  - [ ] 4.2 Upload with progress, retry and the scan wait
    - Depends on 4.1.
    - Upload with progress; retry under the same idempotency key after a dropped connection; show the scan and quarantine wait as the web app does.
    - Needs `private-documents` task 6.1.
    - _Requirements: 9.3_
    - _Old task: none_
  - [ ] 4.3 Open a cited passage at its anchor
    - Depends on 3.3 and 4.2.
    - Show a document's text and open a cited passage at its anchor.
    - _Requirements: 9.5_
    - _Old task: none_
- [ ] 5. Lawyers and consent
  - [ ] 5.1 The directory and profiles
    - Depends on 3.1.
    - Show the directory and profiles from the same API, in the same order and with the same labels.
    - _Requirements: 10.1_
    - _Old task: none_
  - [ ] 5.2 Contact a lawyer with the exact disclosure preview
    - Depends on 5.1.
    - Port the contact steps; show the exact disclosure preview and send the approval for that preview only.
    - Needs `consent-and-agent-network` task 5.5.
    - _Requirements: 3.1, 3.2, 10.2, 10.4_
    - _Old task: none_
  - [ ] 5.3 Screening, substantive consent, direct chat and consultations
    - Depends on 5.2.
    - Take screening and substantive consent on the same exact packages; show direct chat and consultations.
    - _Requirements: 10.3_
    - _Old task: none_
  - [ ] 5.4 Professional quick actions (blocked: open question 5)
    - Depends on 5.3.
    - If the owner chooses professional features in the app, add the review inbox's approve, edit and hold, taking over a conversation, and screening decisions, each on the web app's exact routes.
    - _Requirements: 3.1, 16.3_
    - _Old task: none_
- [ ] 6. Push and links
  - [ ] 6.1 Register devices
    - Depends on 2.2.
    - Add `POST /v1/devices` and `DELETE /v1/devices/{id}`. Register a Device token for the signed-in person only; forget it on sign-out, on rotation and on account deletion; keep it out of logs.
    - _Requirements: 11.1_
    - _Old task: none_
  - [ ] 6.2 Send content-free push notifications (blocked: open question 3)
    - Depends on 6.1.
    - For each event that writes an in-app notification, send a push with a fixed wording and an opaque id through the outbox. Push is never a second notification store.
    - Needs `operations` tasks 17.1 to 17.3.
    - _Requirements: 4.2, 11.2, 11.3_
    - _Old task: none_
  - [ ] 6.3 Push preferences and quiet hours (blocked: open question 3)
    - Depends on 6.2.
    - Let the person turn push off and set quiet hours.
    - _Requirements: 11.4_
    - _Old task: none_
  - [ ] 6.4 Universal links and Android app links (blocked: open question 7)
    - Depends on 2.1.
    - Publish the association files for the chosen app identity and open Recourse `https` links in the app.
    - _Requirements: 4.4_
    - _Old task: none_
  - [ ] 6.5 Open the right screen from a notification
    - Depends on 6.2.
    - On a tap, open the Route for the notification's id after sign-in, showing nothing before.
    - _Requirements: 10.4, 11.5_
    - _Old task: none_
- [ ] 7. Privacy, accessibility and account deletion
  - [ ] 7.1 Hide content in the app-switcher, and the biometric lock (blocked: open questions 8 and 10)
    - Depends on 2.1.
    - Cover the app's content in the app-switcher snapshot. Add the biometric lock with the default the owner chooses, and the screenshot rule the owner chooses. Keep content out of logs and crash reports.
    - _Requirements: 12.2, 12.3, 12.4, 12.5_
    - _Old task: none_
  - [ ] 7.2 Accessibility pass
    - Depends on 3.5.
    - Check every screen with VoiceOver and TalkBack, larger text and reduced motion; give every control a 44-point target and an accessible name and role.
    - _Requirements: 13.2, 13.3_
    - _Old task: none_
  - [ ] 7.3 Delete an account from the app (blocked: open question 9)
    - Depends on 2.2.
    - Add `POST /v1/account/deletion` and the in-app flow. Delete or retain each record under the retention classes and data requests, and say which records are kept and why.
    - Needs `professional-presence` task 7.2 and `operations` task 13.1.
    - _Requirements: 14.1, 14.2, 14.3_
    - _Old task: none_
- [ ] 8. Store release
  - [ ] 8.1 Privacy labels and the data safety form
    - Depends on 7.1.
    - Declare the data the app actually collects, checked against its network calls.
    - _Requirements: 15.4_
    - _Old task: none_
  - [ ] 8.2 Store builds and internal testing tracks (blocked: open questions 2 and 7)
    - Depends on 2.2.
    - Make signed builds the way the owner chooses and publish them to TestFlight and the Play internal track, pointing at a deployment that allows Native sessions.
    - _Requirements: 15.3, 15.5_
    - _Old task: none_
  - [ ] 8.3 Submit for review (blocked: open question 1)
    - Depends on 7.2, 7.3, 8.1, 8.2 and 9.2.
    - Add review notes and a test account, record the review in the evidence format, and submit to both stores. Describe the apps as available only once both approve.
    - _Requirements: 15.5, 16.4_
    - _Old task: none_
- [ ] 9. Tests
  - [ ] 9.1 Component tests
    - Depends on 2.1.
    - Test the answer renderer's link, HTML and image rules, the citation markers, sign-in error wording and the fact-check card. Assert that nothing is written to storage and that sign-out clears the cache.
    - Work exists on branch `mobile-phase-1` (renderer and sign-in errors).
    - _Requirements: 7.1, 7.2, 12.1, 16.1, 16.2_
    - _Old task: none_
  - [ ] 9.2 Journeys on a device against staging
    - Depends on 3.2, 3.3 and 5.3.
    - Script Journeys A and B in Maestro against staging with a labelled sample matter, on iOS and Android; record the runs in the evidence format.
    - _Requirements: 3.1, 5.3, 10.2_
    - _Old task: none_
## Task Dependency Graph
Tasks in a wave can start once every task in earlier waves they depend on is complete. Blocked tasks stay in the graph and still wait on their open question.
```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "1.2",
        "1.3"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "2.1"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "2.2",
        "6.4",
        "7.1",
        "9.1"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "2.3",
        "3.1",
        "3.4",
        "3.5",
        "6.1",
        "7.3",
        "8.1",
        "8.2"
      ]
    },
    {
      "id": 4,
      "tasks": [
        "3.2",
        "3.3",
        "3.6",
        "4.1",
        "5.1",
        "6.2",
        "7.2"
      ]
    },
    {
      "id": 5,
      "tasks": [
        "4.2",
        "5.2",
        "6.3",
        "6.5"
      ]
    },
    {
      "id": 6,
      "tasks": [
        "4.3",
        "5.3"
      ]
    },
    {
      "id": 7,
      "tasks": [
        "5.4",
        "9.2"
      ]
    },
    {
      "id": 8,
      "tasks": [
        "8.3"
      ]
    }
  ]
}
```
