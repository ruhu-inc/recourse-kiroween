# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. That covers the screening state machine, the package, the client's screening consent, the screener's decisions, the inbox, expiry and withdrawal, and the gate `substantive_access` with its three callers. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
The work falls in four parts: close the gaps in the built gate (groups 1 and 2), put screening in front of people (groups 3 and 4), build the consultation workflow and export (groups 5 to 10), and write the acceptance journey (group 11). The consultation tasks (group 5) need a shape decision first (Open question 7). Until it is answered, they describe the work in terms that hold under every option.
## Tasks
- [ ] 1. Tighten the substantive gate
  - [ ] 1.1 Bind a Clearance to the matter's current package
    - In `screening._screening_ok`, rebuild the package hash from the stored parties and the matter's current topic, and treat a cleared Screening whose hash differs as not current. Alternatively, mark cleared Screenings for the matter `withdrawn` with reason `superseded_by_change` in `inquiry_service._invalidate_dependents` when the topic changes. Pick the first: it needs no write on the matter path and it closes the gate on the next read.
    - Add a test: clear, change the topic, `substantive_access` is not allowed; restore it, and decide whether the old Clearance stays valid (it must not: a new decision is required).
    - _Requirements: 9.2, 12.4_
    - _Old task: 8.10_
  - [ ] 1.2 Re-check the Screener's authority when the gate runs
    - In `_screening_ok`, require that `decided_by_user_id` still holds `conflict_screen` for the Recipient (`authority.can_act_for_agent`). Treat a lost permission as not cleared.
    - Add a test: remove the membership permission after clearing and the gate closes. A restored permission reopens the gate, because the check reads live state.
    - _Requirements: 9.4, 12.4_
    - _Old task: 8.10_
  - [ ] 1.3 Run the screening sweep from the worker
    - Call `screening.expire_due` from the worker sweep that runs `task_service.expire_due_tasks` (`app/workers/service.py:253`), with its own session and commit, and log only counts.
    - Add a test that a lapsed `requested` Screening becomes `expired` after the sweep and that the sweep never writes any other state.
    - _Requirements: 8.2_
    - _Old task: 8.10_
  - [ ] 1.4 Check the consent half against the mandate's full scope (blocked: open question 1)
    - Depends on the answer. Under (a), make `_consent_ok` also require a non-empty bound question and an unexpired mandate with messages left, and fix the date-string compare. Under (b), add a substantive-consent record bound to the cleared Screening revision and the exact package, a preview-and-approve flow, and read it in `_consent_ok`. Under (c), read the final package approval for the consultation brief.
    - Needs a migration under (b).
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.7_
    - _Old task: 8.10_
  - [ ] 1.5 Test the gate with generated cases and label B09 to B12
    - Add Hypothesis tests for properties 1 to 8 in `design.md`: states, actors, clocks and operation ids.
    - Name or mark the existing tests with B09, B10, B11 (once built) and B12, and add a test per invalidation in 1.1 and 1.2. Replace the weak `test_pre_screening_uploads_stay_owner_scoped` with one that attempts a document read from a Recipient.
    - _Requirements: 1.5, 1.6, 4.2, 4.3, 5.1, 5.9, 5.6, 8.1, 8.7, 9.2, 9.4, 12.2, 12.3_
    - _Old task: 8.10_
- [ ] 2. Tell the client the truth about a held request
  - [ ] 2.1 Add a held-for-screening outcome (blocked: open question 5)
    - In `processor._record_outcome_turn` and the job outcome map, write a distinct event kind when the decision carries `screening_required`, with text that says the request is waiting for conflict screening and consent and what to do next. Add the kind to the client's `turnContent` and to the neutral-update fallback.
    - Keep `declined` for a real decline.
    - _Requirements: 13.3, 13.4_
    - _Old task: 8.10_
  - [ ] 2.2 Release or resend a held request when the gate opens (blocked: open question 5)
    - Under (a), re-queue held jobs for the matter and Recipient when a decision, consent or mandate change opens the gate, under the job's original identity. Under (b), show a resend control. Under (c), keep the held message as the brief.
    - _Requirements: 13.5_
    - _Old task: 8.10_
  - [ ] 2.3 Keep the facts block from the firm side until the gate opens (blocked: open question 14)
    - Under (b), have `inbox.stage_message` store the facts block with the sender and copy it to the Recipient's message only when `substantive_access` is allowed. Update `professional_agent` to read the facts from the stored location and re-check at commit.
    - _Requirements: 10.1, 10.2, 13.6_
    - _Old task: 8.10_
- [ ] 3. Put screening in front of people
  - [ ] 3.1 Add the screening types and calls to the client library
    - In `frontend/src/lib/api.ts`, add types and functions for preview, request, list, get, withdraw, inbox and decision. Do not log or store party names outside component state.
    - _Requirements: 7.5_
    - _Old task: 8.10_
  - [ ] 3.2 Build the client's screening step
    - In the contact flow, after the client picks a Recipient: enter parties and roles, preview what is shared and what is excluded, approve with a fresh `client_request_id`, show the status per Recipient with a neutral `unavailable`, and a withdraw control. Say plainly that screening is not engagement.
    - Show the held-request message from 2.1 when it exists.
    - _Requirements: 2.1, 2.5, 3.3, 7.1, 7.2, 7.5, 7.6, 8.3, 13.4_
    - _Old task: 8.10_
  - [ ] 3.3 Build the screener's inbox and decision screen
    - In the professional console, for users with `conflict_screen`: list the inbox with counts only, open a package, show the expiry and revision, and decide with `expected_revision`, an `operation_id`, a reason code and validity days. Show refusals as text.
    - _Requirements: 5.1, 5.3, 5.4, 5.5, 6.1, 6.2, 6.3, 6.7_
    - _Old task: 8.4, 8.10_
  - [ ] 3.4 Replace the stale gating text
    - Change the text at `frontend/src/lib/api.ts:318` to `:326` and `frontend/src/preview/fixtures.ts:150` so they say the gate exists and name the two steps, not "until … built (task 8.10)". Check `capabilities.substantive_responses().detail` (`reply_scope.SUBSTANTIVE_BLOCKED`) for the same text.
    - This is the same stale text as `professional-agent-runtime` Open question 16. Do it once.
    - _Requirements: 12.10_
    - _Old task: 8.10_
  - [ ] 3.5 Add frontend tests
    - The client step (preview, approve, neutral conflict, withdraw) and the screener screen (inbox shows no names, decision sends the revision and operation id). A test that no party name is written to the console or a URL.
    - _Requirements: 6.2, 7.2, 7.5, 7.7_
    - _Old task: 8.10_
- [ ] 4. Settle the screening policy questions
  - [ ] 4.1 Record the scope of a Clearance (blocked: open question 2)
    - Under (b), add intake scope fields to the decision and the Screening (allowed fact classes, file permission, role), enforce them in `substantive_access` and in `inbox.stage_message`, and add B11. Needs a migration.
    - _Requirements: 12.4_
    - _Old task: 8.10_
  - [ ] 4.2 Refuse a decision by the requesting client (blocked: open question 3)
    - In `screening.decide`, refuse when the decider owns the matter, if the answer is (a) or (c). Add a test with a user who owns both the matter and the Recipient agent.
    - _Requirements: 5.1_
    - _Old task: 8.10_
  - [ ] 4.3 Limit repeated requests after a conflict (blocked: open question 4)
    - In `request_screening`, refuse or delay a new request for the same package hash after `conflict` or a lapse, as the answer says. Return a neutral result.
    - _Requirements: 7.3, 3.7_
    - _Old task: 8.10_
  - [ ] 4.4 Audit Screener reads and set retention (blocked: open question 12)
    - Add a `screening_reads` table written by `screener_view`, with ids only. Hand the retention class to `operations`.
    - _Requirements: 6.5_
    - _Old task: 8.10_
  - [ ] 4.5 Notify the Screener side and the client (blocked: open question 6)
    - Send a safe notice when a Screening is requested and when it is decided. The notice carries no name and no matter detail. Use the outbox and the SES adapter from `operations`/`durable-runtime` once it exists.
    - _Requirements: 6.6_
    - _Old task: 8.10_
- [ ] 5. Build the consultation workflow
  - [ ] 5.1 Add the consultation tables and states (blocked: open question 7)
    - Add the package, request and decision records and the lifecycle in `design.md`, with a migration. Keep the state machine in one module with a transition table, a revision on each move and append-only events, as `screening.py` does.
    - Make the Recipient, fields, purpose and revision part of the package hash.
    - _Requirements: 15.2, 15.6, 18.1_
    - _Old task: 8.1, 8.3_
  - [ ] 5.2 Prepare the brief privately
    - Add a service the Personal_Agent calls to build the brief from current confirmed facts and open questions, stored on the client side only. It must exclude candidate and superseded facts and must not appear in any Recipient view.
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.7_
    - _Old task: 8.7_
  - [ ] 5.3 Preview and approve the final package
    - Add the preview, approve, decline and withdraw routes. Approval takes only the hash and the client's id from the request, rebuilds the package under the matter lock, checks the gate, and commits the approval with the outbox intent in one transaction. Invalidate an open approval on a fact correction or a Recipient change (extend `inquiry_service._invalidate_dependents`).
    - _Requirements: 14.6, 15.1, 15.2, 15.3, 15.4, 15.5, 15.7, 15.8_
    - _Old task: 8.1, 8.2_
  - [ ] 5.4 Deliver the approved package through the outbox (blocked: open question 9)
    - Add the outbox event type, a stable action identity from the package hash and Recipient, and the fenced dispatch step that revalidates approval, gate, Recipient status, cancellation and hash, writes the package into the Recipient's inbox and records a receipt. Reconcile uncertain delivery under the original identity.
    - Needs the dispatcher from `durable-runtime` Open question 4.
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.5, 16.6, 16.7_
    - _Old task: 8.3_
  - [ ] 5.5 Build the professional's inbox and decision (blocked: open question 8)
    - Add the inbox and the decision route: accept, decline or request information, bound to the package hash and revision and the deciding permission. Refuse when the package, the gate or the decider's authority changed. Require a person to accept. Write the decision and the client event in one transaction.
    - _Requirements: 17.1, 17.2, 17.3, 17.4, 17.5, 17.6, 17.7, 17.8, 17.9, 17.10_
    - _Old task: 8.4, 8.7_
  - [ ] 5.6 Write the status and the timeline events
    - Add the terminal statuses and their client text. Show who stands behind each, what is outstanding and what the client can do next. Add the event kinds to the matter timeline and to the client's neutral-update fallback.
    - _Requirements: 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 18.7, 18.8, 18.9_
    - _Old task: 8.3, 8.7_
  - [ ] 5.7 Implement the exception branches
    - Reviewer silence and backup routing, fact correction, expiry, revoked reviewer, policy change, cancellation, restart and uncertain delivery, each with its specified status. Silence never approves.
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 19.5, 19.6, 19.7, 19.8_
    - _Old task: 8.8, 8.5_
  - [ ] 5.8 Report the consultation capability
    - Add a capability entry that is `blocked` until the dispatcher and the Recipient inbox are configured, and names what is missing. It must not report `ok` from a setting alone.
    - _Requirements: 16.3, 24.3_
    - _Old task: 8.7_
  - [ ] 5.9 Test the consultation workflow
    - Properties 10, 11 and 12: exact approval, single delivery under retries and competing workers, truthful status. Tests for duplicate confirmation, timeout, changed Recipient, restart mid-dispatch, revocation before and after dispatch, and no engagement or booking record from any status.
    - _Requirements: 15.2, 15.4, 16.2, 16.4, 16.6, 18.2, 18.3, 18.4, 19.6_
    - _Old task: 8.5, 8.8_
- [ ] 6. Build the consultation screens
  - [ ] 6.1 Build the client's package approval and status
    - Show the Recipient, exact fields, purpose and revision; approve, decline or withdraw; show the terminal status with the Recipient's name, handle and "AI agent for <owner>". Never use "booked", "engaged" or "delivered" before the status says so.
    - _Requirements: 15.1, 15.5, 15.8, 18.5, 18.6, 18.9_
    - _Old task: 8.1, 8.7_
  - [ ] 6.2 Build the professional's consultation inbox and decision screen
    - List requests with the approved package only; accept, decline or request information, with the reason code and the package revision shown. Show a refusal as text.
    - _Requirements: 17.2, 17.3, 17.6, 17.7_
    - _Old task: 8.4_
- [ ] 7. Build the P0 manual export
  - [ ] 7.1 Add the export record and route (blocked: open question 11)
    - Export an approved package only: check the client approval for the Recipient, the gate and each source's rights; include artifact revisions, hashes, source identities and versions and the manifest; write an export record with the exporter and time; mark earlier exports superseded when the package is.
    - _Requirements: 20.1, 20.2, 20.3, 20.4, 20.5, 20.6, 20.7_
    - _Old task: 8.6_
  - [ ] 7.2 Build the export screen (blocked: open question 11)
    - Show what will be exported, to whom, and that the platform cannot see what happens next. Label the status `exported`.
    - _Requirements: 20.1, 20.5_
    - _Old task: 8.6_
  - [ ] 7.3 Test the export
    - Refuses an unapproved, superseded, withdrawn or gate-closed package; contains only the approved package; exact revisions; no `delivered` value.
    - _Requirements: 20.1, 20.2, 20.3, 20.5, 20.6_
    - _Old task: 8.6_
- [ ] 8. Build the contract-to-opinion review package
  - [ ] 8.1 Bind the package to document versions, readings and the assessment
    - Include the document version ids, the selected reading ids and the assessment version in the package hash. Bind the professional's review approval to them. Recheck the cited sources after the review wait.
    - Needs `private-documents` and `legal-research` services for the ids and the recheck.
    - _Requirements: 21.1, 21.2, 21.3, 21.4, 21.7_
    - _Old task: 8.9_
  - [ ] 8.2 Restart on a corrected document
    - A document correction, a changed reading or a changed assessment invalidates the package approval and the review and starts a new revision that needs new approval. Show a partial review as partial.
    - _Requirements: 21.5, 21.6, 19.8_
    - _Old task: 8.9_
- [ ] 9. Build the sharing of files and excerpts (blocked: open question 13)
  - [ ] 9.1 Add file selection to the package
    - Let the client select versions or excerpts for a named Recipient in the final package; check the gate on every Recipient read; limit reads to the selected versions; stop access on withdrawal, deletion or supersession.
    - Needs the Recipient read route, `private-documents` task 11.1.
    - _Requirements: 22.1, 22.2, 22.3, 22.4, 22.5, 22.6_
    - _Old task: 8.10_
- [ ] 10. Build the direct entry path (blocked: open question 10)
  - [ ] 10.1 Add a direct client chat to a professional agent
    - Run it through the same screening, consent, package and status rules, and hold detailed text and uploads until the gate opens.
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 23.2, 23.3, 23.4, 23.5_
    - _Old task: 8.7_
- [ ] 11. Prepare the acceptance journey
  - [ ] 11.1 Write the services-contract journey script
    - List the steps for the roadmap's A16 and the recording: sample matter, contract upload, selected revisions, independent eligible finding, held strategy request, screening, lawyer-added authority, exact review, restart, invalidation, final package approval, the professional's decision and the terminal status, with two firms. Name the preconditions, the data and the evidence each step leaves.
    - Write it as steps in this spec's notes or in the test's docstring. The roadmap owns when it runs.
    - _Requirements: 24.1, 24.2, 24.3, 24.5, 24.6, 24.7_
    - _Old task: 8.11_
  - [ ] 11.2 Add the journey as an automated local test
    - Drive the real API with test doubles only where the design allows. Assert the steps in 11.1 and the property checks that apply. It is evidence for the build, and the deployed run is the roadmap's.
    - _Requirements: 24.4, 24.6_
    - _Old task: 8.11_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec. Old task 8.10 is built in part; only its gaps appear here. Old tasks 8.1, 8.3 and 8.4 are split: the client-side mandate and message parts are in `consent-and-agent-network`, the review inbox is in `professional-agent-runtime`, and the consultation parts are here. Old task 8.8 is split between `professional-agent-runtime` (review branches) and group 5.7 here.
- Native Alvary handoff (old task 11.6) stays deferred and has no task. P0 export (group 7) does not wait on it.
- Docs/09 section 7 and docs/11 section 3 are absorbed in `design.md`. They can be retired once this spec is accepted. Docs/09 section 7 steps 1 to 8 stay with `professional-agent-runtime`.
- B09 to B12 and A16 are run and recorded by `roadmap`. Group 1.5 and group 11 supply the tests and the script.
- No task here adds a mock or canned path to production code. Test doubles stay in tests.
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
        "1.3",
        "1.4",
        "2.1",
        "2.3",
        "3.1",
        "4.1",
        "4.2",
        "4.3",
        "4.4",
        "4.5",
        "5.1"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.5",
        "2.2",
        "3.2",
        "3.3",
        "3.4",
        "5.2",
        "5.3",
        "5.8"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "3.5",
        "5.4",
        "7.1",
        "8.1",
        "9.1"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "5.5",
        "7.2",
        "7.3"
      ]
    },
    {
      "id": 4,
      "tasks": [
        "5.6",
        "5.7",
        "6.2",
        "10.1"
      ]
    },
    {
      "id": 5,
      "tasks": [
        "5.9",
        "6.1",
        "8.2"
      ]
    },
    {
      "id": 6,
      "tasks": [
        "11.1"
      ]
    },
    {
      "id": 7,
      "tasks": [
        "11.2"
      ]
    }
  ]
}
```
