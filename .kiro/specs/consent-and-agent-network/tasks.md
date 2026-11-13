# Implementation Plan

## Overview

This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".

## Tasks

- [ ] 1. Lawyer search returns no match when nothing matches
  - [x] 1.1 Return an empty list instead of everyone
    - In `lawyer_matches` (`app/api/network.py:239` to `:246`), delete the re-rank that lists every registry entry when nothing ranks. Return `matches: []`.
    - Decide the fate of the `fallback` field. If Open question 4 picks option (b), replace it with an explicit browse request that is labelled as not a recommendation. Until then, remove it from the response model and from `LawyerMatches` in `frontend/src/lib/api.ts`.
    - Keep the browse behaviour for a request with no matter words, no jurisdiction and no query (Requirement 2.8).
    - Make an unknown `@handle` return an empty list (Requirement 4.4).
    - _Requirements: 3.1, 3.2, 4.4_
    - _Old task: 6.1_
  - [x] 1.2 Show a no-match state in the app
    - In `LawyerDirectory.tsx`, change `summaryLine` and the empty state: say that nothing matched this matter or search, and do not list anyone. Keep "No lawyers or firms listed yet" for an empty registry only.
    - Check the picker in `App.tsx` for the same case.
    - _Requirements: 3.3, 3.4_
    - _Old task: 6.1_
  - [ ] 1.3 Use the conversation language in matching (blocked: open question 9)
    - Depends on the answer: filter, rank, or drop. If kept, read the languages `professional-presence` stores on the profile, expose them in the registry entry and add a reason or a filter.
    - _Requirements: 2.1, 2.4_
    - _Old task: 6.1_

- [ ] 2. Make consent binding complete
  - [ ] 2.1 Commit the grant and the `mandate_granted` event together
    - Today `grant_from_preview` commits, then the route calls `add_turn` with its own commit (`app/api/network.py:316` to `:338`). Change the service to stage the event with `commit=False` before its single commit, or pass the event data in.
    - Add a test that a failure writing the event leaves no mandate and the preview still open.
    - _Requirements: 8.11, 8.12_
    - _Old task: 8.2_
  - [ ] 2.2 Bind the send's purpose to the mandate's goal
    - In `inbox._authorise_personal_request`, refuse with `MandateViolationError` when `msg.purpose.strip()` differs from `mandate.goal.strip()`.
    - Check the UI path: `sendConfirmed` already sends `progress.confirmed.goal`. Update any test helper that sends another purpose (for example in `test_inbox.py`, `test_api_network_e2e.py`).
    - Add tests: a different purpose gets 403 `mandate_violation`; the confirmed goal is accepted.
    - _Requirements: 15.9_
    - _Old task: 7.1, 7.6_
  - [ ] 2.3 Check message types at preview
    - In `mandate_service.build_package`, refuse a message type that is not in `inbox.PERSONAL_REQUEST_TYPES` with `PreviewError`, so no mandate names a type no send can use. This does not decide which types the app offers (Open question 5).
    - _Requirements: 6.16, 13.3_
    - _Old task: 7.1_

- [ ] 3. Give mandates a lifetime (blocked: open question 1)
  - [ ] 3.1 Add the lifetime to the preview and the grant
    - Add an expiry input to `PreviewMandateRequest` and `MandatePreview`, include it in `_canonical_hash`, copy it to `AgentMandate.expires_at` in `grant_from_preview`, and keep `coordination_task` deriving its deadline from it. Needs a migration for the preview column.
    - Align `task_default_lifetime_seconds` with the answer (docs/06 says 2 days; the setting is 7).
    - _Requirements: 9.6, 9.7_
    - _Old task: 7.1, 8.2_
  - [ ] 3.2 Show the lifetime to the client
    - Show the end time on `DisclosurePreview.tsx` and compare it in `previewDiffers`. Add it to the `MandatePreview` and `Mandate` types.
    - If the answer says an ended mandate is visible, write a timeline event when it ends.
    - _Requirements: 9.6, 21.4_
    - _Old task: 8.1_
  - [ ] 3.3 Test the lifetime through the API
    - Grant with an expiry, advance time, and assert 403 `mandate_violation` on send and refusal of a task wake. The existing test sets the column by hand.
    - _Requirements: 9.7, 9.8_
    - _Old task: 8.5_

- [ ] 4. Show mandates and let the client revoke them
  - [ ] 4.1 Return the full mandate
    - Add `question`, `messages_used`, `needs_reconsent`, `expires_at` and `goal` to `MandateResponse` and the `Mandate` type in `frontend/src/lib/api.ts`.
    - _Requirements: 22.1_
    - _Old task: 7.7_
  - [ ] 4.2 List mandates for a matter
    - Add `GET /v1/mandates?matter_id=` that returns only the caller's own mandates, in the full view from 4.1.
    - _Requirements: 22.2_
    - _Old task: 7.7_
  - [ ] 4.3 Record revocation on the timeline and lock the matter (blocked: open question 2)
    - In `revoke_mandate`, take the matter lock first (lock order), set the state, and add a `mandate_revoked` event in the same transaction. Add the kind to `turnContent`.
    - _Requirements: 10.8_
    - _Old task: 8.2_
  - [ ] 4.4 Decide what revoke does to pending work (blocked: open question 2)
    - Apply the rule chosen in `professional-presence` Open question 4 (it covers a revoked mandate and a stopped agent alike): keep failing at next wake, or cancel the coordination task and its queued jobs with `task_service.cancel` in the revoke transaction.
    - _Requirements: 10.5_
    - _Old task: 8.2_
  - [ ] 4.5 Add the mandate view and revoke control to the app (blocked: open question 2)
    - Show each mandate (recipients, question, facts shared, messages used of limit, state) for the open matter. Add a revoke button with a plain-words confirmation. Update the state without a reload.
    - _Requirements: 22.3, 22.4, 22.5_
    - _Old task: 7.7_
  - [ ] 4.6 Tell the client when a mandate needs renewed consent (blocked: open question 10)
    - Show the state from 4.1. Offer "Review again" that opens a preview with the same recipients and question. If the answer adds an endpoint, build it here.
    - _Requirements: 11.7, 22.6_
    - _Old task: 8.2_

- [ ] 5. Make failures and delays visible to the client
  - [x] 5.1 Write a timeline event when a job fails
    - In `worker_failure.apply`, add a `failed` event through `inquiry_service.add_turn(..., commit=False)` for an inbound-request job whose thread has a matter, in the failure commit. Include the recipient id and the reason code and text. The plain wording shown to the client is the one mapping owned by `personal-agent` task 2.1.
    - _Requirements: 24.6_
    - _Old task: 8.3_
  - [ ] 5.2 Render the failure and the job result in the app
    - Partly done: the `failed` case is in `turnContent` (now `frontend/src/lib/turnContent.ts`); `confirmAndSend` still ignores settled job states.
    - Add a `failed` case to `turnContent`. In `confirmAndSend`, use the settled job states: for a failed job, say it could not be processed and give the reason in the words of `personal-agent` task 2.1.
    - _Requirements: 25.9_
    - _Old task: 8.3_
  - [ ] 5.3 Show delayed processing
    - Add `dispatch_state` to `SendAccepted` in `api.ts`. When it is `pending_retry` or `not_configured`, say the request is stored and processing is delayed. Reword "Request sent to X." so it does not read as delivered.
    - _Requirements: 25.10, 25.11, 18.11_
    - _Old task: 8.3_
  - [x] 5.4 Show unknown event kinds as neutral updates
    - Replace the default branch of `turnContent` ("<name>: <kind>.") with a neutral line that does not put the text in an agent's voice.
    - _Requirements: 24.9_
    - _Old task: 7.7_
  - [ ] 5.5 Fix the disclosure screen copy
    - Empty-facts text must say the professional sees the purpose, the question and the jurisdiction. Add "This approval gives no payment authority." to the screen.
    - _Requirements: 21.8, 21.10_
    - _Old task: 8.1_

- [ ] 6. Keep the recipient count within the message limit (blocked: open question 11)
  - Apply the answer in `buildPreview` (`App.tsx:465`) and in `sendConfirmed`: cap the selection, or send a `max_messages` that covers the recipients. Show why in the picker. Add a test with more recipients than the default limit.
  - _Requirements: 20.13_
  - _Old task: 8.5_

- [ ] 7. Follow-ups inside a mandate (blocked: open question 7)
  - [ ] 7.1 Write the design for follow-ups
    - Decide who answers (the personal agent or the client), how a question is judged in scope, how it counts against the message limit, and how the durable wait works without model calls. Add it to `design.md`.
    - _Requirements: 19.1, 19.2, 19.3, 19.4_
    - _Old task: 7.4_
  - [ ] 7.2 Implement and test it
    - Include tests for an in-scope answer, a request for a fact outside the mandate (stops and asks), and a request after the mandate ended.
    - _Requirements: 19.1, 19.2, 19.3, 19.4_
    - _Old task: 7.4_

- [ ] 8. Professional-to-professional messages and direct client chat
  - [ ] 8.1 Referral with client authority (blocked: open question 3)
    - If the owner wants referrals in P0, design the referral message, its sharing package and the client approval. Otherwise move R07.4 out of P0 in the spec.
    - _Requirements: 17.4_
    - _Old task: 7.2_
  - [ ] 8.2 Direct client chat with a professional agent (blocked: open question 6)
    - Decide between a direct path with its own consent, or amending R09.4.
    - _Requirements: 17.3_
    - _Old task: 7.2_

- [ ] 9. Close the test gaps
  - [ ] 9.1 Assert the problem codes over HTTP
    - `stale_preview` (code, not only 409), `jurisdiction_required` on a send to a thread whose matter has no jurisdiction, and `duplicate_conflict`.
    - _Requirements: 8.4, 16.3, 14.3_
    - _Old task: 8.5_
  - [ ] 9.2 Test revocation and the task deadline from the client path
    - A queued job under a revoked mandate ends `failed` with a reason and makes no model call. A send after the coordination task's deadline gets 409 `task_limit`.
    - _Requirements: 10.5, 9.8_
    - _Old task: 7.6_
  - [ ] 9.3 Test thread privacy and payload omission
    - A thread view lists no payload; a user who owns neither participant gets 404.
    - _Requirements: 12.6, 12.7_
    - _Old task: 3.2_
  - [ ] 9.4 Add the property-based tests
    - Backend, with Hypothesis: stale preview (property 1), hash sensitivity (2), disclosure bound (3), leak refusal (4), idempotent budget (5), refusal leaves no trace (6), send and correction (7), registry only (8). The names and statements are in `design.md`, "Correctness properties".
    - _Requirements: 1.1, 1.2, 2.7, 2.9, 3.1, 7.1, 7.2, 7.6, 7.7, 8.4, 8.5, 8.6, 9.3, 9.4, 11.6, 14.2, 14.4, 15.2, 15.3, 15.4, 15.10, 15.12, 15.13, 18.9_
    - _Old task: 8.5_
  - [ ] 9.5 Test outcome events and their atomicity
    - For each outcome, exactly one event kind is written with the job completion, and none when the worker is fenced out (property 10).
    - _Requirements: 24.2, 24.3_
    - _Old task: 8.3_
  - [ ] 9.6 Add frontend tests
    - The picker and Find a lawyer page (selection, disabled button, preselected agent, new-matter path), `turnContent` for each event kind (including 24.9 and 25.1 to 25.8), matter switch discarding the contact flow, and a randomised failure-injection test of `sendConfirmed` (property 9).
    - _Requirements: 5.3, 5.5, 5.6, 5.7, 20.1, 20.2, 20.4, 20.5, 20.7, 20.8, 20.12, 25.1, 25.2, 25.3, 25.4, 25.5, 25.6, 25.7, 25.8_
    - _Old task: 8.5_

## Notes

- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec.

## Task Dependency Graph

Tasks in a wave can start once every task in earlier waves they depend on is complete. Blocked tasks stay in the graph and still wait on their open question.

```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "1.3",
        "2.1",
        "2.2",
        "2.3",
        "3.1",
        "4.1",
        "4.3",
        "4.4",
        "4.6",
        "5.1",
        "5.3",
        "5.4",
        "5.5",
        "6",
        "7.1",
        "8.1",
        "8.2",
        "9.1",
        "9.2",
        "9.3",
        "9.4",
        "9.5",
        "9.6"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.2",
        "3.2",
        "3.3",
        "4.2",
        "4.5",
        "5.2",
        "7.2"
      ]
    }
  ]
}
```
