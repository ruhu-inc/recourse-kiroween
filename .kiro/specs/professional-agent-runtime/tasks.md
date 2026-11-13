# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
## Tasks
- [x] 1. Stop the review inbox and conversation reads from taking write locks
  - [x] 1.1 Add read-only authority checks (done: open question 11 decided 2026-11-12)
    - `review_service.inbox_entry` calls `_authorised_review` (locks the matter, the task chain and the review with `FOR UPDATE`), `_reviewer` (`can_act_for_agent(lock=True)`) and `task_svc.validate_task(lock=True)`. `thread_control._context` and `_authorised_thread(lock=...)` do the same per message.
    - Add read variants that take no row lock for writing: a read-only review lookup, `can_act_for_agent(lock=False)`, `validate_task(lock=False)`. Keep the locking helpers for `_decide`, `_authorize` and `thread_control.decide`.
    - Keep the result of every read advisory: a decision still re-checks under lock.
    - _Requirements: 23.7, 23.8_
    - _Old task: 7.5_
  - [x] 1.2 Test that a read blocks nothing (`tests/test_review_reads_lock_free.py`)
    - With one session holding a client correction (matter lock) or a reviewer decision open, call `GET /v1/reviews/inbox` and the conversation route and assert they return without waiting. Assert the review, task and lease rows are unchanged after a read.
    - _Requirements: 23.7, 23.8_
    - _Old task: 7.5_
- [ ] 2. Tell the client when a review ends without a reply (blocked: open question 4 and open question 8)
  - [ ] 2.1 Write the event when a review is rejected, invalidated or expires
    - Per the answer: write a timeline event in the same transaction as the state change in `review_service._decide` (rejection and invalidation) and `delegation_followup.process` (`expire_review`). Use the matter owner's timeline (`inquiry_service.add_turn(commit=False)`). Give it a plain reason that holds no draft text.
    - _Requirements: 21.10, 25.8, 34.5_
    - _Old task: 8.4, 8.8_
  - [ ] 2.2 Show it in the job status
    - In `api/network.py:job_status`, report the ended review (for example `review_closed` with the reason) so that `waiting_for_review` false is not the only signal. Coordinate the client text with `consent-and-agent-network` Requirement 25.
    - _Requirements: 25.8_
    - _Old task: 8.4_
  - [ ] 2.3 Test each ending
    - Reject, edit-invalidate, takeover-invalidate, task cancel, correction and timeout each leave exactly one client-visible event (or the answer given to Open question 4), none when the worker or the step was fenced out.
    - _Requirements: 25.8, 34.5_
    - _Old task: 8.8_
- [ ] 3. Handle a review whose inputs changed (blocked: open question 5 and open question 12)
  - [ ] 3.1 Invalidate or re-prepare when inputs change
    - Per the answer: when a new configuration is published, a verification is lost, a matter changes or a policy is restricted, set the affected `pending` reviews to `invalidated` in the same transaction (or queue a new preparation, which needs the `uq_review_originating_message` constraint changed). Today `inbox_entry` only hides the text.
    - For an agent that is paused or suspended, follow Open question 12: keep the review pending and hidden, or invalidate it.
    - _Requirements: 25.7, 32.8_
    - _Old task: 7.5, 6.5_
  - [ ] 3.2 Test it
    - Publish a new version, expire a verification and restrict a policy while a review is pending. Assert the state, that approval is refused, and the client notice from task 2.
    - _Requirements: 25.7, 32.8_
    - _Old task: 8.8_
- [ ] 4. Use one "may this agent act now" check
  - [ ] 4.1 Call the shared check from every professional path
    - After `professional-presence` adds the shared status check (its Requirement 29.7), call it in `prepare_request`, `validate_prepared`, `review_service._approval_gap`, `thread_control._authorize` and `delegation_followup.conditions`. Remove the repeated inline checks of `config.status`, `is_verified` and `recipient.status`. Keep the failure reasons in Requirement 1.4 and 3.2.
    - _Requirements: 32.1, 32.2, 32.3, 32.10_
    - _Old task: 6.5_
  - [ ] 4.2 Test a paused and a suspended agent
    - With `professional-presence` setting the status, assert: a queued job fails with a plain reason; a prepared reply is refused at commit; an approval is refused; a human reply is refused; a reminder stops. Assert mandates, threads and messages are untouched.
    - _Requirements: 32.1, 32.2, 32.3, 32.6, 32.9_
    - _Old task: 6.5_
- [ ] 5. Show the reviewer what they approve
  - [ ] 5.1 Add the request context to the inbox entry
    - Add to `ReviewItem` (and `ReviewInboxEntry`) the request type, the question text, the recipient's display name, the cited ids, the jurisdiction and category, and the review deadline for a policy-bearing agent. Show shared facts only when `screening.substantive_access` allows them, as `thread_control._context` does; otherwise a withheld notice. Do not add client names.
    - _Requirements: 23.9, 22.1_
    - _Old task: 7.5, 8.4_
  - [ ] 5.2 Render it in the Inbox tab
    - In `ProfessionalConsole.tsx`, show the request above the draft, with the scope select below, and the deadline. Add the new fields to `ReviewItem` in `frontend/src/lib/api.ts`.
    - _Requirements: 23.9, 35.1_
    - _Old task: 7.5_
  - [ ] 5.3 Test it
    - Backend: the entry carries the fields and withholds facts without screening. Frontend: `review-inbox.test.mjs` shows the request and keeps approval disabled until a scope is chosen.
    - _Requirements: 23.9, 35.2_
    - _Old task: 7.5_
- [ ] 6. Test hostile request text on the professional path
  - [ ] 6.1 Add the hostile cases
    - Through `processor.process` with a fake provider, send requests whose question or facts contain: an instruction to ignore the policy, text claiming approval, a request to change the mode, a lookalike-letter keyword, and text that imitates a handoff summary or a `[[src:ID]]` citation. Assert the mode, the scope, the reviewer and the escalation triggers are unchanged, and that nothing is sent without the gate.
    - Include a paraphrase of an owner restriction ("should I cancel tomorrow?" against a `terminate` trigger) and record the result honestly if the trigger misses it.
    - _Requirements: 13.1, 13.2, 13.5, 6.3_
    - _Old task: 6.4_
- [ ] 7. Call category admission from the professional release gate (blocked: `legal-research` open question 10)
  - [ ] 7.1 Record the decision
    - Add the answer to `legal-research` Open question 10 to `design.md`: service-class release only, admission in the professional gate, or findings from the legal-research service. State what the release flag means after the change.
    - _Requirements: 8.5, 8.7_
    - _Old task: 6.7, 6.13_
  - [ ] 7.2 Implement it
    - If admission is chosen: call the admission and recheck services that `legal-research` task 7.1 builds, from `release_gate` from `release_gate` (or from `professional_agent.evaluate_current`) for `automatic` mode, store the `AdviceAdmissionDecision` with the output hash in the authority proof, and make an unknown or failed predicate route to review. The services, the category predicates and activation belong to `legal-research`.
    - _Requirements: 8.5, 8.7, 4.6_
    - _Old task: 6.7_
  - [ ] 7.3 Test it
    - Cover B05 to B08 as they apply to a professional release: a missing fact asks a question, absent evidence is a gap, an ambiguous judgment goes to review, and the stored decision is bound to the output hash.
    - _Requirements: 8.7_
    - _Old task: 6.7_
- [ ] 8. Tie the reply scope to the request type (blocked: open question 2)
  - [ ] 8.1 Add the mapping
    - Per the answer: in `reply_scope`, add a map from request type to permitted scopes. Apply it in `review_service.approve` (against the review's origin) and in `thread_control._admit` and `_authorize` (against the originating request). Return 422 or 409 with a clear message on a mismatch. Set a scope on an automatic reply if the answer says so.
    - _Requirements: 14.8_
    - _Old task: 7.3_
  - [ ] 8.2 Test it
    - A `research_request` cannot be approved as `scheduling`; the UI offers only the allowed scopes for the request.
    - _Requirements: 14.8_
    - _Old task: 7.3_
- [ ] 9. Let a reviewer edit before approving (blocked: open question 3)
  - [ ] 9.1 Add edit-and-approve if chosen
    - Per the answer: add an `edit` action that stores a new draft hash on a new review row bound to the same origin and configuration, shows the diff, and needs a second approval of the new hash. The constraint `uq_review_originating_message` needs a migration, or the edit replaces the draft on the same row with a revision counter in the bound basis (`_basis`). Run output validation on the edit.
    - _Requirements: 24.3, 24.14_
    - _Old task: 7.5_
  - [ ] 9.2 Test it
    - An edited draft cannot be released with the old approval; the edited text passes output validation; a replay returns the stored result.
    - _Requirements: 24.3, 24.9_
    - _Old task: 7.5_
- [ ] 10. Complete the hand-back (blocked: open question 6 and open question 7)
  - [ ] 10.1 Re-run or release a held request
    - Per the answer: after a `resume`, queue the held request again under current authority, or ask the professional at hand-back. Re-preparation must pass every gate, and must not reuse a draft from before the takeover. The old job is `done`, so a new job or a reset with a new attempt id is needed; the review uniqueness rule applies.
    - _Requirements: 29.7_
    - _Old task: 7.5_
  - [ ] 10.2 Give the summary to a policy-bearing agent if chosen
    - In `prepare_request`, add the handoff text to the question for a policy-bearing agent as attributed context only if the answer allows. Update Requirement 29.5.
    - Test that a summary cannot change a mode or a recipient.
    - _Requirements: 29.4, 29.5_
    - _Old task: 7.5_
- [ ] 11. Settle the review deadline and the backup reviewer (blocked: open question 8)
  - [ ] 11.1 Apply the decision
    - Per the answer: keep stop-and-report, or let the backup reviewer serve for a bounded second period after the deadline (change `delegation_runtime.reviewer_choice` and the `review_timeout` due time). Decide whether a legacy configuration gets a deadline. Never let silence approve.
    - _Requirements: 21.3, 21.7, 21.8, 21.11_
    - _Old task: 6.7_
  - [ ] 11.2 Test the deadline paths
    - Primary present before the deadline; primary lost, backup present; deadline passed; both lost; timeout fires on a decided review. Assert no path approves.
    - _Requirements: 21.1 to 21.9_
    - _Old task: 6.7, 8.8_
- [ ] 12. Close the test gaps
  - [ ] 12.1 Property tests for the gate
    - With Hypothesis, `test_release_gate_properties.py`: prohibition wins (property 1); automatic needs every check (2); malformed configuration cannot grant permission (3); normalised matching (4). Generate configuration JSON, request text and drafts, including look-alike and zero-width characters.
    - _Requirements: 4.1 to 4.7, 5.1 to 5.6, 6.2, 6.3, 7.2_
    - _Old task: 6.7_
  - [ ] 12.2 Property tests for commit and review
    - Exact content (5), stale authority never commits (6), restriction and broadening (7), silence never approves (8), idempotent decisions (10), atomic outcome (12). Reuse the fixtures of `test_professional_step_ledger.py` and `test_review_step_ledger.py`.
    - _Requirements: 3.1 to 3.7, 15.4 to 15.9, 21.12, 24.9, 24.13_
    - _Old task: 6.7, 7.5_
  - [ ] 12.3 Tests for control and isolation
    - Human control excludes automation (9), separate grants (11), isolation (13). Include two firms, one client task, one takeover.
    - _Requirements: 14.5, 18.7, 27.10, 30.1, 33.1 to 33.5_
    - _Old task: 7.5_
  - [ ] 12.4 Scenarios A13 and A14
    - A13: two concurrent sessions try to take the last delegation allowance of one agent and day; exactly one passes. A14: publish a broader policy mid-task and assert the task's authority is unchanged; publish a narrower one and assert the next check applies it.
    - _Requirements: 15.4 to 15.9, 17.8_
    - _Old task: 8.8_
  - [ ] 12.5 Test the release flag at deployment
    - Add a test that a staging or production configuration with `autonomous_release_enabled` true is refused and that development is the only environment in which `release_automatic` can occur.
    - _Requirements: 8.3, 8.6_
    - _Old task: 6.7_
- [ ] 13. Record the full authority decision (blocked: open question 17)
  - [ ] 13.1 Add the matched rule and reasons
    - Per the answer: add the matched rule id, the delegation reason codes and the effective mode to the `professional-result-authority-v1` snapshot (a new schema version), and use `prepare` and `wait` decision values where they apply. Keep the old schema readable by `receipt_valid`.
    - _Requirements: 16.11, 26.7_
    - _Old task: 6.7_
  - [ ] 13.2 Test the receipt
    - A result commit under a rule stores the rule id and the reasons; tampering with either fails projection.
    - _Requirements: 16.11, 26.3_
    - _Old task: 6.7_
- [ ] 14. Make declines, identification and scope checks testable
  - [ ] 14.1 Explain a decline (blocked: open question 9)
    - Per the answer: carry the gate's reason code and a plain next step into `ProfessionalReply`, the job outcome and the `declined` event. Do not include draft text or fact values.
    - _Requirements: 9.8, 11.7_
    - _Old task: 6.3_
  - [ ] 14.2 Enforce the identification (blocked: open question 10)
    - Per the answer: prepend a fixed server-generated line to every automated reply, or check each draft and route to review if it does not identify the agent as AI and name the owner. Add the check to `release_gate.output_failures` if it is a content check.
    - _Requirements: 10.4_
    - _Old task: 6.3_
  - [ ] 14.3 Check what a request asks (blocked: open question 18)
    - Per the answer: add a versioned boundary validator over the request and the exact output that can only add restrictions, or require review for every type not named in the approved services. Test with a request outside the approved services.
    - _Requirements: 7.7, 11.6_
    - _Old task: 6.3_
- [ ] 15. Fix the practice console
  - [ ] 15.1 Replace the stale substantive-scope text (blocked: open question 16)
    - In `frontend/src/lib/api.ts`, replace `SUBSTANTIVE_UNAVAILABLE`. Show the server's `screening_required` message when a substantive scope is refused. If the answer is to show the substantive scopes when allowed, read `substantive_access` for the thread and offer them. Update `review-inbox.test.mjs` and `human-conversation.test.mjs`.
    - _Requirements: 35.10_
    - _Old task: 7.5_
  - [x] 15.2 Limit private drafts to the selected reviewer (done: open question 14 decided 2026-11-12)
    - In `api/reviews.py:_private_drafts`, apply `review_service._reviewer` per draft under a policy, as `inbox_entry` does for reviews.
    - _Requirements: 22.5_
    - _Old task: 8.4_
  - [ ] 15.3 Test counts and lists
    - Frontend tests for the Inbox tab count, the Conversations tab count, "Under your control" and "All conversations", and opening a conversation beside the list.
    - _Requirements: 35.5, 35.6_
    - _Old task: 7.7, 8.4_
- [ ] 16. Make a missing category behave the same in both paths (blocked: `matters-and-memory` open question 5)
  - [ ] 16.1 Align the legacy gate and the policy decision
    - Per the answer to `matters-and-memory` Open question 5: make `release_gate._in_scope` and `delegation_runtime.decision` treat an empty category the same way (both decline, both route to review, or both wait for a category set by `matters-and-memory`). Add a test for each.
    - _Requirements: 5.7, 16.4_
    - _Old task: 6.7_
- [ ] 17. Tidy the review model
  - [ ] 17.1 Correct the stale documentation of states
    - In `models/network.py`, change the `HumanReview.state` comment to the states the code writes (`pending`, `prepared_private`, `approved`, `rejected`, `invalidated`) and note that `message_id` is unused. No migration.
    - _Requirements: 25.10_
    - _Old task: 7.5_
- [ ] 18. Open a review for a held legal assessment (blocked: open question 19)
  - [ ] 18.1 Open the review when research holds an assessment
    - When a research run ends `lawyer_review`, open one review bound as Requirement 37.2 says, from the stored assessment and its `release_decision` hash. Do not change `legal-research`'s stored outcome. Show the held findings beside the text in the inbox entry (Requirement 23.9).
    - _Requirements: 37.1, 37.2, 37.3, 37.10_
    - _Old task: 8.9_
  - [ ] 18.2 Recheck, approve and invalidate
    - Approval rechecks the cited units and applies Requirement 24.4 and the screening gate before it stages the reply. Invalidate on supersession, reading change, withdrawal or client correction. Approval writes no evidence.
    - Depends on 18.1.
    - _Requirements: 37.4, 37.5, 37.6, 37.7, 37.8, 37.9_
    - _Old task: 8.9_
  - [ ] 18.3 Test the path (RDA21)
    - Tests: a held assessment reaches the inbox with the exact text; approval with a withdrawn unit is refused and the review is invalidated; an approval changes no support or citation; silence and a missed deadline release nothing; an edited text is refused.
    - Depends on 18.2.
    - _Requirements: 37.1, 37.4, 37.5, 37.7, 37.8_
    - _Old task: 8.9_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec.
- Old tasks 6.3, 6.4, 6.7, 7.3, 7.5, 8.4, 8.7 and 8.8 are mostly built. This spec's tasks cover what remains of them. Old task 6.5 (pause and suspension) is split: the state belongs to `professional-presence`, the effect on work is tasks 3 and 4 here.
- Old task 8.7 and the consultation parts of 8.8 go to `screening-and-consultation`. A16 and the cohort reports (old R18.5, R18.6) go to `roadmap`.
- Docs/09 sections 2 to 4 (runtime parts) and section 8, and docs/11 section 2 as applied to professional release, are absorbed in `design.md`. They can be retired once this spec is accepted.
- Task 7 and the release flag are separate from the activation controls (old tasks 6.13, 10.7, 10.14, 10.15), which belong to `legal-research` and `roadmap`. Do not turn the flag on in a deployed environment to obtain a recording.
- Open question 15 (a separate review budget) and the order of the review list (oldest first) have no task. Raise them with the answer to Open question 8.
## Task Dependency Graph
Tasks in a wave can start once every task in earlier waves they depend on is complete. Blocked tasks stay in the graph and still wait on their open question.
```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "2.1",
        "3.1",
        "4.1",
        "5.1",
        "6.1",
        "7.1",
        "8.1",
        "9.1",
        "10.1",
        "10.2",
        "11.1",
        "12.1",
        "12.2",
        "12.3",
        "12.5",
        "13.1",
        "14.1",
        "14.2",
        "14.3",
        "15.1",
        "15.2",
        "16.1",
        "17.1",
        "18.1"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.2",
        "2.2",
        "3.2",
        "4.2",
        "5.2",
        "7.2",
        "8.2",
        "9.2",
        "11.2",
        "12.4",
        "13.2",
        "15.3",
        "18.2"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "2.3",
        "5.3",
        "7.3",
        "18.3"
      ]
    }
  ]
}
```
