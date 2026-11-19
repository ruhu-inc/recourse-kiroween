# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
Most of the subsystem is built. The remaining work is the two off-by-default flags the owner decided on, the decision record, a cut in the work done under the hot `platform` row, and a few tests and comments.
## Tasks
- [ ] 1. Put the operator repair routes and the owner budget writes behind flags
  - [ ] 1.1 Add the operator accounting repair flag
    - Add a setting `operator_accounting_repair_enabled` (env `OPERATOR_ACCOUNTING_REPAIR_ENABLED`, default `False`) in `app/core/config.py`.
    - Split `app/api/model_usage.py` into two routers. The always-on router keeps `GET /v1/operator/model-usage`, `GET …/{call_id}`, `POST …/{call_id}/resolve` and `GET …/{call_id}/observations`. The gated router holds `…/allocation` (GET and POST), `…/repair-preview`, `…/repair`, `…/repairs`, `…/dispute` (GET and POST) and `…/dispute-history`.
    - Mount the gated router in `app/main.py` only when the setting is true. Keep every table, model and service module.
    - _Requirements: 21.14, 21.15, 21.17_
    - _Old task: 3.6_
  - [ ] 1.2 Add the owner budget write flag (blocked: open question 3)
    - Add a setting (proposed name `OWNER_BUDGET_WRITE_ENABLED`, default `False`). Add a dependency used by the four `PUT` routes in `app/api/model_budget.py` and `app/api/message_budget.py`. While the setting is off, answer with a `Problem` (proposed 403, code `feature_disabled`, `retryable` false) and a message that says owner budget changes are not available yet.
    - Keep every `GET` route and `effective_limits` unchanged.
    - _Requirements: 14.1, 14.2, 14.3, 16.8_
    - _Old task: 3.6_
  - [ ] 1.3 Report both flags in the capability report
    - In `app/core/capabilities.py` add entries for the operator accounting repair routes and the owner budget writes. Each reports `blocked` with a detail while its flag is off, and `configured` when on.
    - _Requirements: 14.4, 21.16, 23.6_
    - _Old task: 3.6_
  - [ ] 1.4 Test both flags
    - With the flags off: the gated operator routes are not served and the four owner `PUT` routes refuse with the chosen code; list, inspect, resolve, observations and all owner `GET` routes still work. With the flags on: current behaviour, covered by the existing tests. Existing tests that call the gated routes set the flag in their fixture.
    - Assert the capability entries in both states.
    - _Requirements: 14.1, 14.3, 14.4, 21.14, 21.17, 23.6_
    - _Old task: 3.6_
- [ ] 2. Shorten the work done under the shared allowance rows
  - [ ] 2.1 Move read-only checks before `lock_current`
    - In `model_budget._reserve` and `_cached_result`, run `effective_limits`, `legacy_gap` and the delegation budget check before `allowances.lock_current`. After the lock, re-check only the locked row values (`preflight_error`, `check_daily`, `narrow_output`).
    - Drop the second full lock in `_cached_result` if a read-only preflight is enough. Keep the existing race tests green (`test_model_allowance.py`, `test_model_call_limits.py`, `test_owner_model_budget.py`).
    - _Requirements: 11.5, 10.12_
    - _Old task: 3.6, 6.7_
  - [ ] 2.2 Move the message gap checks before `lock_rows`
    - In `message_budget.allocate`, call `unallocated_gap` and `unadmitted_today` before `lock_rows`. Both read rows that sit outside the allowance lock.
    - _Requirements: 11.5, 12.6, 12.7_
    - _Old task: 3.6_
  - [ ] 2.3 Remove the N+1 reads in `legacy_gap`
    - Resolve each open call's root chain and owner scopes in one query or one batch instead of `_root_id` and `_call_scope_keys` per call.
    - _Requirements: 11.5, 12.1_
    - _Old task: 3.6_
  - [ ] 2.4 Measure contention in the load test (task 3.7 of the retired spec) and decide on counters or reserve-then-commit for messages
    - Run concurrent sends and model reservations and record the wait on the `platform` rows. If it is not acceptable, design the reserve-then-commit path for messages (a leased admission row released by the main transaction or by the reconcile sweep).
    - _Requirements: 11.6_
    - _Old task: 3.6_
- [ ] 3. Call caps and released attempts
  - [ ] 3.1 Pin today's counting rule with a test
    - Add a test that a receipt moved to `no_execution` still counts in `task_count` and in the day's `daily_counts`, and that `MAX_ATTEMPTS` bounds the retries.
    - _Requirements: 8.8, 9.2, 9.3_
    - _Old task: 3.6_
  - [ ] 3.2 Exclude released attempts from the caps (blocked: open question 2)
    - If the answer is to exclude them: filter `state = 'no_execution'` out of `task_count` and `daily_counts`, update the module docstring and the `model_call_basis` text in `budget_policy.inspect`, and change the test from 3.1.
    - _Requirements: 9.2, 9.3, 9.11_
    - _Old task: 3.6_
- [ ] 4. Failure posture
  - [ ] 4.1 Decide what happens after a post-send provider error (blocked: open question 4)
    - Options are in the question. Whichever is chosen, add a test through `TaskModelProvider` and the worker that proves the held reservation is never released without proof.
    - _Requirements: 7.5, 7.6, 8.8_
    - _Old task: 3.6_
  - [ ] 4.2 Align the status code for a quota refusal on review approval and human reply (blocked: open question 11)
    - If the answer is 429: catch `MessageBudgetUnavailable` before `TaskStateError` in `app/api/reviews.py` for approve, human reply and takeover, answer 429 `message_budget` with `retryable` true, and keep the review pending. Add a test per route.
    - _Requirements: 17.2_
    - _Old task: 3.6_
  - [ ] 4.3 Show a model-budget stop to the client (blocked: open question 6)
    - If the answer is a client-visible event: write a timeline event with a reason code, and take its plain wording from `personal-agent` task 2.1 (the one mapping from reason code to words). Write it when a job fails for a daily allowance, a task limit or a missing rate. The event must not include internal scope keys or other users' use.
    - _Requirements: 10.6, 23.5_
    - _Old task: 3.6_
  - [ ] 4.4 Decide whether `settle` accepts the `test_fixture` usage source in production (blocked: open question 8)
    - If the answer is to restrict it: accept `test_fixture` only when the selected provider is the mock, and test that production settings refuse it.
    - _Requirements: 22.8_
    - _Old task: 3.6_
- [ ] 5. Tests and comments for gaps found in review
  - [ ] 5.1 Test the rate gate edges
    - A rate with the wrong location is refused at planning. The capability report's `task_budget` is `not_configured` with the roles named when a rate is missing or expired.
    - _Requirements: 1.4, 23.1, 23.2_
    - _Old task: 3.6_
  - [ ] 5.2 Test output-cap narrowing for tokens and for a builder job
    - Add a case where the remaining task tokens narrow the output, and one where `builder_max_output_tokens` is the cap.
    - _Requirements: 2.5_
    - _Old task: 3.6_
  - [ ] 5.3 Add a randomised interleaving test for admission
    - Many concurrent model admissions and many concurrent message admissions against one scope; assert the counters never exceed the limit and the number admitted equals the number of receipts or scope rows.
    - _Requirements: 10.12, 15.4_
    - _Old task: 3.6, 6.7_
  - [ ] 5.4 Assert the hidden available count while accounting is incomplete
    - In the existing ungated-message test, assert `messages_available` is `None` and `accounting_state` is `incomplete` in `GET /v1/message-budget`.
    - _Requirements: 16.5, 16.6_
    - _Old task: 3.6_
  - [ ] 5.5 Write the lock order into the code
    - Add a short comment block to `model_budget.py`, `model_allowance.py` and `message_budget.py` that states the lock order in the design. Add `no_execution` to the `ModelCall.state` comment in `app/models/durable.py`.
    - _Requirements: 11.1, 11.7_
    - _Old task: 3.6_
- [ ] 6. Decision record and owner access
  - [ ] 6.1 Write the decision record (blocked: open question 1)
    - Add a decision to `docs/06-research-and-decisions.md` after D49 that records the P0 accounting scope: the request path, the per-call resolve endpoint, the flags from task 1, the call-count rule from task 3, and the owner budget screen choice. Cite D39 for rates.
    - _Requirements: 14.5_
    - _Old task: 3.6_
  - [ ] 6.2 Owner budget screen (blocked: open question 3 and 7)
    - If the answer is to build one: add a minimal screen in the professional console and a client "my limits" view that call the `GET` and `PUT` routes, show today's limit, use and reset time, and handle 409 `model_budget_policy` and `message_budget_policy`. Turn on the flag from 1.2 once the screen ships.
    - _Requirements: 13.15, 16.5_
    - _Old task: 3.6_
  - [ ] 6.3 Rate refresh routine (blocked: open question 10)
    - Hand the refresh procedure and the expiry warning to `operations`. Here, only test that a call is refused the moment a rate expires.
    - _Requirements: 1.3, 1.5_
    - _Old task: 3.6_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec.
- Legal-work budgets (R33) and bulk-review staged budgets (R37.4) are post-P0 and sit in the drafted, unscheduled `legal-agents` spec (its tasks 5.1 to 5.3 and 10.1; roadmap Requirement 20.3). They are not tasks here.
- The task limit stop, the `waiting_for_user` transition and legacy tasks without a deadline belong to `durable-runtime`.
- The hot-row trimming in task 2 changes lock timing only. It must keep every race test in `test_model_allowance.py`, `test_message_budget.py` and `test_model_call_limits.py` passing.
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
        "2.3",
        "3.1",
        "4.1",
        "4.2",
        "4.3",
        "4.4",
        "5.1",
        "5.2",
        "5.3",
        "5.4",
        "5.5",
        "6.1",
        "6.3"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.3",
        "2.4",
        "3.2",
        "6.2"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "1.4"
      ]
    }
  ]
}
```
