# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
## Tasks
- [ ] 1. Make the dispatch state one vocabulary
  - [ ] 1.1 Map the answer to a chat message
    - In `ask_agent` (`app/api/inquiries.py:377`), map the outcome of `dispatch_job` the way `network._DISPATCH_STATE` does: `dispatched`, `duplicate` and `already_dispatched` to `dispatched`; `failed` to `pending_retry`; `not_configured` and `not_needed` as they are. Share the mapping instead of copying it.
    - Update `test_ask_agent_is_durable_and_reply_is_owner_scoped` if it depends on a raw word, and add a test for `failed`.
    - _Requirements: 5.2_
    - _Old task: 3.3_
  - [ ] 1.2 Choose the words for later reads (blocked: open question 7)
    - Apply the answer to the default in `_conversation_view` (`dispatched`, `pending_retry`, `not_dispatched`).
    - _Requirements: 5.3_
    - _Old task: 3.3_
  - [ ] 1.3 Tell the client when processing is delayed
    - Add `dispatch_state` use to `useConversationWork` and `App.tsx`. When the answer to a send is `pending_retry` or `not_configured`, say the message is saved and processing is delayed. Do not say the agent is preparing a response.
    - _Requirements: 5.2, 19.3, 19.10_
    - _Old task: 3.3_
- [ ] 2. Show the client what happened to a response
  - [ ] 2.1 Show the failure reason in plain words (blocked: open question 3)
    - This spec owns the one map from reason code to plain words (roadmap conflict C11). On the server, make the personal request view return a reason code and its fixed sentence instead of the stored `job.error`, extending the map that `worker_failure.client_reason` starts; other specs write codes and take their wording from it.
    - Per the answer, show that sentence in the app (for example the context change: "Your facts changed while the agent was working. Send your message again") with a generic line for any other code. Keep the saved-message sentence.
    - _Requirements: 19.6, 9.7_
    - _Old task: 3.3_
  - [ ] 2.2 Say that a cancelled response will not be answered (blocked: open question 3)
    - Show a line for a `cancelled` latest request. If the answer asks for a timeline event, write it with the cancel commit through `durable-runtime`, and add the kind to the list in `design.md`.
    - _Requirements: 19.7, 14.3_
    - _Old task: 3.3_
- [ ] 3. Stop promising a research check the app cannot start
  - [ ] 3.1 Stop promising what the app cannot do
    - The control that starts a check is `legal-research` task 1.2 (its Open question 1). Until it exists, change `GUARDED_TEXT` in `app/research/legal_guard.py` so it does not say the agent can run a check, and update `test_guard_replaces_unsourced_legal_statements` (it asserts "sourced research check").
    - _Requirements: 11.5_
    - _Old task: 5.9_
- [ ] 4. Show coverage honestly in the app
  - [ ] 4.1 Show the unavailable and blocked states
    - Add `status`, `code`, `counts` and `jurisdiction_document_counts` to the `Coverage` type in `frontend/src/lib/api.ts`. Replace `.catch(() => undefined)` in `App.tsx:197` with a stored error. In the coverage block, say "Coverage is unavailable right now" on failure and "Legal answers are unavailable" with the reason on `blocked`.
    - _Requirements: 16.2, 16.3_
    - _Old task: 2.4_
  - [ ] 4.2 Tell the client when the matter's jurisdiction is not covered (blocked: open question 8)
    - Per the answer, compare the confirmed jurisdiction with the coverage list and show a notice on the matter that offers preparation and lawyer discovery.
    - _Requirements: 16.4_
    - _Old task: 2.4_
  - [ ] 4.3 Align `languages` across the coverage states
    - Return the same `languages` shape whether the flag is on or off (`["en"]` for P0, or an explicit empty list for both). Update `test_open_alvary_coverage.py` and `test_coverage_is_honest_when_unactivated`.
    - _Requirements: 15.8_
    - _Old task: 2.4_
- [ ] 5. Guidance for a visitor who is not signed in (blocked: open question 1)
  - [ ] 5.1 Build the signed-out page
    - Per the answer, add the public page in `AuthGate.tsx`. If it shows coverage, call `GET /v1/coverage` before sign-in, which the endpoint allows. Show no matter data and no registry data that needs a sign-in.
    - _Requirements: 16.5_
    - _Old task: 2.4_
  - [ ] 5.2 Add the entry to professional onboarding (blocked: open question 1)
    - The entry's destination is `identity-and-organisations` onboarding. This task only links to it.
    - _Requirements: 16.5_
    - _Old task: 2.4_
- [ ] 6. Label the personal agent's replies (blocked: open question 4)
  - [ ] 6.1 Label each agent turn
    - Per the answer, pass `data.is_legal_authority` and `data.guarded` through `turnContent` into the `agent` item type, and show the label in `MatterTimeline.tsx`. A guarded reply keeps its redirect text and gets the same label.
    - _Requirements: 20.5, 20.4_
    - _Old task: 5.9_
  - [ ] 6.2 Say the personal agent is an AI
    - Add the statement where the answer puts it (the presence block, the home screen or the composer hint).
    - _Requirements: 21.3_
    - _Old task: 7.7_
- [ ] 7. Fix the composer limit
  - Pass `maxLength={10000}` to the `Composer` in `App.tsx` (both instances) and show a hint when the limit is near. Pasted text longer than the limit is cut or refused with a message, not sent. Add a test.
  - _Requirements: 18.8, 1.2_
  - _Old task: 2.4_
- [ ] 8. Give the client a view of the agent and its work (blocked: open question 5)
  - [ ] 8.1 Add the My agent page
    - Per the answer, add a view with the agent's name and status and the active work from `GET /v1/agent-tasks`, with pause, resume and cancel. Add the view to `AppView` and the sidebar. Reuse `useConversationWork.control` semantics and the endpoints in `durable-runtime`.
    - _Requirements: 23.1, 23.2_
    - _Old task: 7.7_
  - [ ] 8.2 Link the other views (blocked: open question 5)
    - Memory is the facts panel and Network activity and Approvals are on the matter. Add links or labels in the new view only if the answer asks for named pages. The pages themselves belong to `matters-and-memory` and `consent-and-agent-network`.
    - _Requirements: 23.3, 23.4, 23.5_
    - _Old task: 7.7_
  - [ ] 8.3 Show the client's notices
    - Build the authenticated Client surface required by Requirement 24: an unread count in the sidebar and a newest-first list from `GET /v1/notifications`, with only the notification type, safe state or action text and creation time. Collapse duplicate rows with the same stable deduplication key.
    - Mark a notice read through `POST /v1/notifications/{id}/read`, then update the list and unread count from the authorised server response. Open a notice through authenticated application state to the owning Matter or task by opaque identifier; put no notification content or private value in a URL, query string, browser title or client log.
    - Treat a notice only as a state or action update, never as consent, authority, approval, delivery, engagement or completion. If the server omits a notice after authority changes, remove it without revealing that the protected object exists. Poll only while the window is visible; store and write no notification content in this feature.
    - Add client tests for owner-scoped listing, newest-first display, unread count, duplicate suppression, safe fields only, mark-read count updates, opaque authenticated Matter/task navigation, removal after an omitted unauthorised notice, and absence of private values from URLs, titles and logs.
    - Needs: `operations` 17.1, 17.2 and 17.3 (the Requirement 35 notification record, exactly-once writer, authorised list and read routes).
    - _Requirements: 24.1, 24.2, 24.3, 24.4, 24.5, 24.6, 24.7, 24.8, 24.9, 24.10, 24.11_
  - [ ] 8.4 Host the direct thread and its entry confirmation
    - `consent-and-agent-network` task 8.2 builds direct chat with a professional agent and `screening-and-consultation` task 10.1 composes the Gate. This spec adds no second authority path (Open question 10, decided 2026-11-12): the private task of a conversation request carries no recipient and no mandate, so a chat message never becomes a send.
    - In the app shell, host the direct thread view and the entry confirmation, and render its events through the timeline mechanism. Add any new turn kind to the list in `design.md` and to `turnContent`, including the held-for-screening kind of `screening-and-consultation` task 2.1, so a held request is not shown as a decline.
    - Needs `consent-and-agent-network` task 8.2.
    - _Requirements: 13.1, 14.3, 23.4_
- [ ] 9. Timeline order and kinds
  - [ ] 9.1 Decide and apply the order and size (blocked: open question 6)
    - Per the answer, change `inquiry_service.timeline` to order by `seq`, or keep `(created_at, seq)`, and add paging if chosen (a `before_seq` and `limit` on the endpoint, and a "load earlier" control).
    - _Requirements: 13.4, 13.10_
    - _Old task: 7.7_
  - [ ] 9.2 Make the kind list enforceable (blocked: open question 9)
    - If the answer is a closed list, add the constant list beside `ConversationTurn`, make `add_turn` reject an unlisted kind, and add a test that every kind in the table in `design.md` is in the list.
    - _Requirements: 14.1, 14.2, 14.3_
    - _Old task: 7.7_
- [ ] 10. Close the test gaps
  - [ ] 10.1 Test the message endpoint over HTTP
    - 409 `conversation_conflict` for a reused id with another message, for an active response (queued, running and paused), and for a research run active on the matter. 422 for an empty, blank and 10,001-character message and for a bad request id. A repeat with the same message returns the same `request_id`. 404 for another user's matter.
    - _Requirements: 1.2, 1.3, 1.4, 2.1, 2.2, 2.4_
    - _Old task: 3.3_
  - [ ] 10.2 Test the request and timeline reads over HTTP
    - `GET …/requests` returns at most 20, newest first, without a reply; `GET …/requests/{id}` returns the reply only when `done`; another user gets 404 on both and on the timeline; a request id from another matter gets 404.
    - _Requirements: 5.5, 5.6, 5.7, 13.2_
    - _Old task: 3.3_
  - [ ] 10.3 Test event enrichment and order
    - For each kind in the table in `design.md` that `_enrich_event` handles, assert the names come from server records and not from the stored row. Add a test with equal `created_at` and different `seq`.
    - _Requirements: 13.4, 13.6, 13.7, 13.8_
    - _Old task: 7.7_
  - [ ] 10.4 Test the guard on more drafts
    - Add paraphrases that should be caught and ordinary preparation text that must pass. Add a test that a research reply is not guarded and that candidate facts from a guarded draft are still committed.
    - _Requirements: 10.1, 10.4, 10.7, 10.8_
    - _Old task: 5.9_
  - [ ] 10.5 Test the coverage endpoint over HTTP and in the app
    - Assert the 503 and 502 bodies through the client, and the app's unavailable and blocked states (after task 4.1).
    - _Requirements: 15.5, 16.2, 16.3_
    - _Old task: 2.4_
  - [ ] 10.6 Test the app shell
    - `node --test` render tests: `turnContent` for `user`, `agent` and `system` turns; the pending block for `queued`, `running`, `paused`, `failed` and `cancelled`; the composer refusing a long message; the presence mapping in `AgentPresence.tsx`; matter switch discarding late answers.
    - _Requirements: 17.7, 19.3, 19.6, 21.2_
    - _Old task: 7.7_
  - [ ] 10.7 Run the browser specs in CI
    - Add the Playwright specs (`accessibility`, `keyboard`, `feedback`) to `.github/workflows/ci.yml`. This file belongs to `operations`; record the request there and keep this task open until it is done. Screenshots (`visual.spec.ts`) need an approved Linux set before they can run in CI.
    - _Requirements: 22.6_
    - _Old task: 10.2_
  - [ ] 10.8 Add the property-based tests
    - Backend with Hypothesis: idempotent acceptance (property 1), conflict stores nothing (2), one active response (3), private task has no peer authority (4), context drift (5), atomic result (6), no repeated extraction (7), guard completeness (8), owner isolation (9), stable timeline order (10), coverage honesty (11).
    - Frontend: stable request id (12), with generated sequences of failed and lost submits.
    - _Requirements: 2.1, 2.2, 2.4, 2.6, 4.2, 6.4, 6.5, 7.5, 8.2, 10.1, 10.3, 13.2, 13.4, 15.2, 15.3, 15.4, 18.4_
    - _Old task: 3.3, 3.8_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec.
- Old criteria assigned elsewhere: R01.3 and R11.2 to `matters-and-memory`; R09.4 to `consent-and-agent-network` (its Open question 6); R03.1, R03.2, R09.2 (sourced research), R21 and R19 to `legal-research`; R12 mechanics and R22 to `durable-runtime`; old task 3.1 to `identity-and-organisations`; old task 10.2 conventions to `roadmap`.
- Task 10.7 needs a change to `.github/workflows/ci.yml`, which `operations` owns.
- Task 8.3 implements Requirement 24's authenticated client display, read and opaque navigation surface. Its storage, event creation, deduplication, authorisation and APIs remain owned by `operations` tasks 17.1 to 17.3.
- The control that starts a sourced check, its calls in `frontend/src/lib/api.ts` and the rendering of `research_question`, `research_run`, `legal_assessment` and `assessment_stale` on the timeline are `legal-research` tasks 1.1, 1.2 and 1.5. That control reuses this spec's pending-response block (Requirement 19) and the timeline mechanism (Requirement 13). Task 3.1 is the cheapest way to make the guard text honest and does not replace `legal-research` task 1.2.
- The design-system conventions in `docs/design-system.md` (tokens, contrast, motion, the screenshot policy) are a handoff to steering through `roadmap`. They are not tasks here.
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
        "2.1",
        "2.2",
        "3.1",
        "4.1",
        "4.2",
        "4.3",
        "5.1",
        "6.1",
        "7",
        "8.1",
        "9.1",
        "9.2",
        "10.1",
        "10.2",
        "10.3",
        "10.4",
        "10.7",
        "8.4"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.3",
        "5.2",
        "6.2",
        "8.2",
        "10.5",
        "10.6",
        "8.3"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "10.8"
      ]
    }
  ]
}
```
