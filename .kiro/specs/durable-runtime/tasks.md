# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions". Two tasks need a deployed worker and are marked "(needs a deployed worker)".
## Tasks
- [ ] 1. Make the reconcile sweep and legacy rows safe
  - [x] 1.1 Isolate the follow-up and expiry passes (decided: open question 13, isolate)
    - In `service.reconcile` (`app/workers/service.py:243`), wrap `delegation_followup.enqueue_due` and `task_service.expire_due_tasks` the way `research_reconcile` is wrapped: roll back, call `record_failure`, report the error name in the response and run the later passes. Add the error names to the response body.
    - If the answer is to keep today's behaviour, change nothing and close this task.
    - _Requirements: 20.4, 20.10_
    - _Old task: 3.4, 3.5_
  - [x] 1.2 Handle tasks with no deadline (decided: open question 6, fail with a clear reason)
    - Pick the fix from the answer: an Alembic migration that gives each live root without `expires_at` the default lifetime from its creation; or set it in `processor._take_lease`; or close the job through `worker_failure.record` with a clear reason.
    - Add a test that such a job no longer loops: it either runs or fails, and the sweep does not wake it again forever.
    - _Requirements: 17.4, 5.1_
    - _Old task: 3.5_
  - [x] 1.3 Test the sweep order and its failure behaviour
    - In `test_worker_service.py`: assert the passes run in the order of Requirement 20.2 (use a recording stub for each), that a research failure and a purge failure still reach dispatch, and that an `enqueue_due` failure today returns 500 and runs no later pass (change the assertion if task 1.1 changes the rule).
    - Assert the 503 `dispatch_not_configured` response comes after the earlier passes ran.
    - _Requirements: 20.2, 20.4, 20.5, 20.10_
    - _Old task: 3.7_
- [ ] 2. Timer wakes (blocked: open question 1)
  - [ ] 2.1 Implement the chosen timer design (blocked: open question 1)
    - Option (a): update old task 3.4 and the docs to say the sweep is the timer, and set the scheduler cadence as a requirement in `operations`. Close this task.
    - Option (b): pass `schedule_time` to `dispatch_job` when a follow-up is scheduled (`delegation_followup.schedule`) and when a research plan enters a timed wait, keep the sweep as the backstop, and make the job claim tolerate an early wake.
    - Option (c): add `wake_at` and `wake_reason` to `DurableTask` with a migration, and set them in the step that waits.
    - _Requirements: 23.2, 23.3, 23.6_
    - _Old task: 3.4_
  - [ ] 2.2 Test that a schedule time reaches Cloud Tasks
    - In `test_worker_service.py`: `dispatch_job(..., schedule_time=T)` builds a task whose `schedule_time` is T, and `LocalHttpDispatcher` refuses a future time. `build_task` has a test without a time only.
    - _Requirements: 21.10_
    - _Old task: 3.4_
- [ ] 3. Build the outbox dispatcher (blocked: open question 4)
  - [ ] 3.1 Claim an outbox row (blocked: open question 4)
    - Add a dispatch service that selects one `pending` row with `FOR UPDATE SKIP LOCKED`, rechecks permissions, policy, cancellation, takeover, screening, artifact, review and input versions and budget, and moves it to `dispatching` in one conditional update that stores a claim lease, the exact action hash and a dispatch identity. Needs a migration for the new columns.
    - Wire it into the reconcile sweep and, after a step commit, into a wake for the row, using the same `processing_jobs`-style source-of-truth rule.
    - _Requirements: 13.6, 13.7_
    - _Old task: 3.8_
  - [ ] 3.2 Reconcile uncertain delivery (blocked: open question 4)
    - After a send, write the receipt only with the claim lease and revision. On an uncertain result, keep `dispatching` or move to `reconciliation_required`, look up the destination's idempotency or receipt, and resend under the same identity only if the first attempt did not land. If the destination has neither, stop for an operator.
    - Report `delivered` only after acknowledgment.
    - _Requirements: 13.8, 13.9, 13.10, 13.11, 13.12_
    - _Old task: 3.8_
  - [ ] 3.3 Fault tests for B03 and B04
    - Add fault injection tests at the four boundaries of `docs/11` section 1: before task commit, after commit before projection (exists), after dispatch claim, after provider acceptance before receipt. Test fault injection stays in tests.
    - Add a revocation race: a row claimed before a revoke is reported and reconciled, and a row not yet claimed is blocked.
    - _Requirements: 13.6, 13.8, 13.10, 32.3, 32.4_
    - _Old task: 3.8, 10.13_
- [ ] 4. Tighten the model route
  - [ ] 4.1 Pin hidden retries on the structured path (blocked: open question 12)
    - If the answer is to pin: pass `num_retries=0` in `LiteLLMProvider.complete_structured`, as `complete` does, and extend `test_inference_disables_hidden_retries_and_preserves_unknown_usage` to the structured call.
    - _Requirements: 30.2, 30.7_
    - _Old task: 1.4_
  - [ ] 4.2 Test the structured retry bound and message
    - In `test_llm_provider.py`: a schema that never validates makes exactly 3 attempts on both `LiteLLMProvider` and `TaskModelProvider`, the retry message holds field paths and messages and no input values, the last error is raised, and the task-bound path reserves each attempt.
    - _Requirements: 30.2, 30.3, 30.4, 30.6_
    - _Old task: 1.4_
  - [ ] 4.3 Decide the fallback role (blocked: open question 11)
    - If routed: choose the trigger (two validation failures on the primary), add the call in `TaskModelProvider.complete_structured` as a separate reservation at the fallback's own rate, and test it. If removed: delete `fallback_model` from settings, `deployment_errors`, rates and docs.
    - _Requirements: 26.5_
    - _Old task: 1.4_
  - [ ] 4.4 Check the Bedrock EU profile at deployment (decided: open question 3)
    - Open question 3 was decided on 2026-11-12 (D37, D39 and D50): AWS uses `eu-north-1` with EU inference profiles. In `deployment_errors`, require a deployed Bedrock model string to start with `bedrock/eu.` and add the cases to `test_deployment.py`.
    - _Requirements: 26.8, 26.9, 26.10_
    - _Old task: 1.4_
  - [ ] 4.5 Test that only the worker calls a model (Property 17)
    - Add a test that imports the API app and asserts that `get_provider`, `ModelProvider`, `TaskModelProvider` and `LiteLLMProvider` are not reachable from any API router or from the dependencies the routers inject.
    - Add a source check that no module under `app/` other than `llm/litellm_provider.py` imports or calls a Vertex or Bedrock SDK. A direct provider call in an external reference repository is a non-normative pattern and authorises none here.
    - _Requirements: 26.4, 26.13, 26.14_
    - _Old task: 1.4_
  - [ ] 4.6 Test the `global` Vertex route
    - After `operations` task 18.1 makes `global` the code default and the only location the deployment check accepts for `vertex_ai/gemini-3.8-flash`, assert in `test_llm_provider.py` that `_routing_kwargs` routes that model to the configured project at `global`, and that no non-model GCP setting leaves `europe-west1`.
    - _Requirements: 26.7_
    - _Old task: 1.4_
- [ ] 5. Record the LangGraph decision
  - [ ] 5.1 Record the owner's LangGraph decision in one reviewed change (blocked: open question 2)
    - Until the owner chooses, change nothing: the application ledger stays the authority, and neither a completed stack-wide migration nor a retired stack rule is claimed. The roadmap index records the bounded conformance gap (one ephemeral two-node preparation graph with no checkpointer; hand-written professional and delegation runtimes).
    - When the owner chooses a migration or a documented exception, record the choice in `docs/06-research-and-decisions.md` and update the stack steering, Requirement 31, the affected designs and the affected tasks in one reviewed package change, before any runtime architecture changes. The steering edit is the owner's (roadmap handoff S5). Whether `langgraph-checkpoint-postgres` stays in `pyproject.toml` follows the choice.
    - Under either choice, keep every guarded-ledger invariant of Requirements 8 to 15 (Property 18).
    - _Requirements: 31.4, 31.5, 31.6, 31.7_
    - _Old task: 3.1, 3.3_
- [ ] 6. Close the small runtime questions
  - [ ] 6.1 Reserve or remove `waiting_for_agent` and `scheduled` (blocked: open question 5)
    - If kept for legal agents: add a comment on `TASK_STATES` and a test that no non-legal-agent code path writes them. If removed: drop them from `TASK_STATES`, check no row holds them, and migrate if needed.
    - _Requirements: 1.2_
    - _Old task: 3.3_
  - [ ] 6.2 Decide the direct task-creation surface (blocked: open question 8)
    - Follow the answer: keep and document, restrict `POST /v1/agent-tasks` to children, or remove create, list and get. Update `frontend/src/lib/api.ts` if any is removed.
    - _Requirements: 3.1, 4.6_
    - _Old task: 3.6_
  - [ ] 6.3 Use one date rule for mandate expiry (blocked: open question 10)
    - Make `validate_permissions`, `_resume` and `coordination_task` use UTC database time, and add a test around midnight with a non-UTC server clock. Revisit when `consent-and-agent-network` sets `AgentMandate.expires_at`.
    - _Requirements: 5.4, 6.9, 25.2_
    - _Old task: 3.6_
  - [ ] 6.4 Decide the task state after a failed inbound job (blocked: open question 9)
    - Follow the answer in `worker_failure._record_bound` and `authorize`, and update the tests in `test_worker_failure_ledger.py`.
    - _Requirements: 15.4_
    - _Old task: 3.8_
  - [ ] 6.5 Decide lease renewal (blocked: open question 7)
    - If renewal is wanted: add a fenced renewal (`UPDATE ... WHERE token = :t AND lease_expires_at > clock_timestamp()`) callable between continuation steps, capped by the earliest deadline, and test that a stale holder cannot renew.
    - _Requirements: 8.5, 19.3_
    - _Old task: 3.5_
- [ ] 7. Add the property and route tests
  - [ ] 7.1 Properties 1 to 3 (guard, replay, lease)
    - Backend, with Hypothesis: stale guard writes nothing (property 1), replay is exact or an error (2), one winner per lease (3). The statements are in `design.md`, "Correctness Properties".
    - _Requirements: 8.1, 8.2, 8.4, 8.8, 9.2, 9.3, 9.4, 9.7, 11.2, 11.3, 11.4, 11.5, 11.8, 17.1, 32.1_
    - _Old task: 3.5, 3.8_
  - [ ] 7.2 Properties 4 to 8 (controls, limits, expiry)
    - Stopped work cannot commit (4), controls reach the whole tree (5), limits never widen down the tree (6), recipient cycles stop (7), expiry is final (8). Generate trees up to depth 5 and random control sequences.
    - _Requirements: 2.5, 3.1, 3.6, 4.2, 4.3, 4.4, 5.3, 5.6, 5.7, 5.8, 5.10, 6.1, 6.2, 6.4, 6.11, 8.7, 16.9, 24.5_
    - _Old task: 3.6_
  - [ ] 7.3 Properties 9 to 13 (projection, duplicates, failure, wake names)
    - Projection never leads or regresses (9), rebuild needs no new work (10), duplicate wakes yield one output (11), a failure records only a failure (12), wake name stability (13).
    - Property 18, the rebuild side: discarding any graph state and rebuilding from the last committed step gives the same projection, and a fabricated or stale checkpoint changes no committed result, authority decision, wait, lease, budget or dispatch decision. The graph-forgery test is in `personal-agent`.
    - _Requirements: 14.2, 14.3, 14.4, 14.7, 14.9, 15.2, 15.6, 15.7, 17.1, 17.10, 20.7, 21.3, 21.4, 21.6, 24.4, 24.6, 31.1, 31.2, 31.3, 32.2_
    - _Old task: 3.7, 3.8_
  - [ ] 7.4 Properties 14 to 16 (privacy, reservation fate, structured bound)
    - Privacy guard first (14), reservation fate follows evidence (15), structured retry is bounded (16). Use fake SDK modules and generated exception types.
    - _Requirements: 27.7, 27.8, 27.9, 28.1, 28.2, 28.5, 28.6, 29.1, 29.3, 29.4, 30.1, 30.2, 30.4, 30.5_
    - _Old task: 1.4, 3.8_
  - [ ] 7.5 HTTP tests for the task routes
    - Over HTTP: a naive `expires_at` is a 422; `GET /v1/agent-tasks` pages with `after_id`, `limit` and `mandate_id`; another user's task is 404 on all five routes; a `TaskResponse` carries the stop reason after a limit stop.
    - _Requirements: 3.8, 5.2, 6.13, 7.9_
    - _Old task: 3.6_
  - [ ] 7.6 Test the states the code writes
    - Add a test that lists every `next_state` and `task.state =` assignment under `app/` and fails when a state outside `TASK_STATES` appears, and records which states are never written (today `waiting_for_agent` and `scheduled`).
    - _Requirements: 1.2, 1.3_
    - _Old task: 3.3_
- [ ] 8. Gather the runtime evidence for milestones
  - [ ] 8.1 Prove restart and browser closure on a deployed worker (needs a deployed worker)
    - Run the task 3.7 scenarios against the Cloud Run worker: stop the worker mid-step, close the client, deliver a wake twice, and confirm one output and no duplicate. Record the 240, 300, 300 and 360 second limits against real step times. Write the result as a dated evidence file in the format of `operations` Requirement 24 (its task 12.1) in `backend/evidence/`; `roadmap` task 4.2 reads it for the M4 gate (conflict C18).
    - _Requirements: 19.4, 24.1, 24.2, 24.4_
    - _Old task: 3.7, 10.11_
  - [ ] 8.2 Check the redacted-signature path on the deployed worker (needs a deployed worker)
    - With `worker_trust_cloud_run_iam` on, confirm a real Cloud Tasks wake and a Cloud Scheduler call reach the worker with the forwarded token and pass `verify`, and that a caller without `roles/run.invoker` is stopped at the front end. Record the result in the same evidence format (`operations` task 12.1).
    - _Requirements: 22.4, 22.6, 22.7_
    - _Old task: 1.4, 10.11_
  - [ ] 8.3 Build the B01 to B04 end-to-end check
    - After tasks 3.3 and 7.1, add one acceptance module that runs the four runtime scenarios by name. `roadmap` task 5.4 runs it as the gate for this spec (conflict C16). The other scenarios are listed in `design.md`, "B01 to B28 mapping", and belong to their specs.
    - _Requirements: 32.1, 32.2, 32.3, 32.4, 32.6, 32.7_
    - _Old task: 10.13_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec.
- Task 5.1 records a decision in docs/06; any steering edit it asks for is the roadmap's steering handoff S5 and needs the owner's approval. The region drift in steering is owned by `operations` task 10.1 and Open question 14 (roadmap conflict C15), not repeated here.
- Task 3 is needed before the first external effect (email, referral, calendar). It is not needed for the in-database replies that exist today.
- Old task 3.3 to 3.8 are mostly built. They stay unchecked in the old spec and do not appear here, apart from the gaps above.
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
        "4.2",
        "4.3",
        "4.4",
        "4.5",
        "5.1",
        "6.1",
        "6.2",
        "6.3",
        "6.4",
        "6.5",
        "7.1",
        "7.2",
        "7.3",
        "7.4",
        "7.5",
        "7.6",
        "8.1",
        "8.2",
        "4.6"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.3",
        "3.2",
        "4.1"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "3.3"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "8.3"
      ]
    }
  ]
}
```
