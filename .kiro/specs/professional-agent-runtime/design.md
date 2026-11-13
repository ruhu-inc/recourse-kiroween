# Design Document
## Overview
This design covers what a published professional agent does with a request, and the human control around it. It describes the code as it is at HEAD `d4ea196`, then lists where the code is behind the requirements. It absorbs the runtime parts of docs/09 sections 2 to 4, section 8 of docs/09 (decision and review receipts) and section 2 of docs/11 (admission and release predicates) as it applies to professional release. Those parts can be retired once this spec is accepted. Docs/09 section 7 (the consultation workflow) goes to `screening-and-consultation`.
The design has six parts:
1. **Handling.** `professional_agent` splits a request into prepare, validate and apply. `professional_work.commit_result` runs the three under the task's step ledger. The step ledger itself belongs to `durable-runtime`.
2. **Gate.** `release_gate` is a pure function of the configuration, the request and the draft. It decides one of four paths. `reply_scope` gates the label on a reply.
3. **Delegation.** `delegation_runtime` intersects the original and the current policy, applies limits and routes reviews. `delegation_followup` sends fixed reminders and expires reviews.
4. **Review.** `review_service` stores the pending draft's approval, rejection and invalidation. `review_receipts` validates the receipt. `api/reviews.py` is the HTTP surface.
5. **Control.** `thread_control` takes a thread over, sends a human reply and hands the thread back. It also blocks automated sends.
6. **Console.** `ProfessionalConsole` and `HumanConversation` are the practice screens.
Everything about authoring, testing and publishing a configuration is `professional-agent-builder`. Everything about mandates, threads, dispatch and what the client sees is `consent-and-agent-network`.
## Architecture
### Handling one request
```mermaid
sequenceDiagram
    autonumber
    participant W as Worker (processor.process)
    participant P as professional_agent
    participant D as delegation_runtime
    participant G as release_gate
    participant M as Model (TaskModelProvider)
    participant C as professional_work.commit_result
    participant DB as Cloud SQL
    W->>DB: validate_task(permissions) for the request's task
    W->>P: prepare_request(job.jurisdiction, job.category)
    P->>DB: published config, verification, thread binding
    P->>DB: thread control (human? return a hold, no model)
    alt policy-bearing
        P->>D: effective_config(create=true) in its own transaction
        D-->>P: clone: stricter mode, intersected scope and tools
    end
    P->>G: resolve_mode(effective, message_type)
    alt prohibited
        P-->>W: decline (no model)
    else screening hold
        P-->>W: decline screening_required (no model)
    else
        P->>M: scoped prompt (services, FAQs, question, facts)
        M-->>P: draft
        P->>G: evaluate(effective, context, flag)
        P-->>W: PreparedReply
    end
    W->>C: commit_result(prepared)
    C->>DB: rollback prepare reads
    C->>DB: commit_step: authorize() then apply()
    Note over C,DB: authorize: lock task chain, job, thread, profile, config, verifications, recipient; recheck hashes and the gate; check model receipts; build the authority proof
    Note over C,DB: apply: stage reply or review, write the timeline event, complete the job
    C->>DB: recover_job (projection)
```
### The gate
```mermaid
flowchart TD
    A[resolve_mode] --> B{prohibited?}
    B -- yes --> D[decline]
    B -- no --> C{prepare_only?}
    C -- yes --> E[prepare_private]
    C -- no --> F{human_required?}
    F -- yes --> R[route_to_review]
    F -- no --> G{release flag on?}
    G -- no --> R
    G -- yes --> H{scope, triggers, output all pass?}
    H -- no --> R
    H -- yes --> X[release_automatic]
```
The screening hold sits before the model call, outside the gate, and produces a `decline`.
### Review states
```mermaid
stateDiagram-v2
    [*] --> pending: route_to_review
    [*] --> prepared_private: prepare_only
    pending --> approved: approve (exact text, scope, all re-checks)
    pending --> rejected: reject
    pending --> invalidated: edit, stale binding, takeover, task cancel or expiry, fact correction, review timeout
    approved --> [*]
    rejected --> [*]
    invalidated --> [*]
    prepared_private --> [*]
```
`expired` is a column comment in `HumanReview` that no code writes.
### Thread control
```mermaid
stateDiagram-v2
    [*] --> agent
    agent --> human: takeover (revision + 1, linked review invalidated)
    human --> human: human_reply (message sent, revision + 1)
    human --> agent: resume (summary stored, revision + 1)
```
While the mode is `human`, `prepare_request` returns a hold and `authorise_outbound` refuses every automated send.
### Lock order
`commit_result.authorize` locks the task chain, then the job, thread, profile, configuration, verifications and recipient (`validate_prepared`). `review_service._decide` locks the matter, the task chain and the review, takes a task lease, and `authorize` locks the reviewer's membership. `thread_control` locks the thread and the task chain. The delegation guard row `(agent, UTC day)` is locked inside `request_context`, before the execution row.
Reads (`review_service.inbox_view`, `thread_control.context`, `context_for_thread`, `_private_drafts`) run the same checks as a decision through helpers with `lock=False`: `_authorised_review`, `_reviewer`, `require_reviewer`, `require_thread_reviewer`, `request_context`/`effective_config` (no guard or execution row lock, no create), `validate_task`, `validate_peer_request`, `professional_agent.validate_prepared` and `evaluate_current`. They take no row locks and write nothing. `_decide`, `thread_control.decide` and `_authorize` keep `lock=True` and re-check everything, so a stale read never approves or sends (Requirement 23.8, Open question 11 decided 2026-11-12).
## Components and Interfaces
### Endpoints
All endpoints need a signed-in user. Refusals raised through `app/core/problem.py` have the body `{code, message, retryable, correlation_id}`. The HTTP status is the response status. The body has no `status` or `detail` key; the earlier specs' `{status, code, detail, retryable}` is not what the code produces. A request body that fails schema validation gets FastAPI's own `{"detail": [...]}` with 422, because `main.py` registers a handler for `Problem` only.
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `GET /v1/reviews/inbox` | none | `ReviewInboxResponse`: `reviews[]` (`review_id, reviewer_agent_id, recipient_agent_id, draft_content, content_hash, content_available, hold_reason, state`), `private_drafts[]` (`review_id, reviewer_agent_id, draft_content, content_hash`) | none; an empty list when the user can act for no agent |
| `POST /v1/reviews/{review_id}/approve` | `ApproveReviewRequest`: `approved_content`, `reply_scope?` (max 32) | `ReviewDecisionResponse`: `review_id, state, sent_message_id` | 404 `not_found`; 409 `review_state`; 409 `screening_required`; 422 `reply_scope_required`; 409 `task_limit`; 409 `task_state` |
| `POST /v1/reviews/{review_id}/reject` | none | `ReviewDecisionResponse` with `sent_message_id` null | 404 `not_found`; 409 `review_state`; 409 `task_limit`; 409 `task_state` |
| `GET /v1/human-conversations` | none | `{conversations: [{review_id, thread_id, revision, agent_display_name, agent_handle, updated_at}]}` (up to 100) | none |
| `GET /v1/professional-conversations` | none | `{conversations: [{thread_id, agent_display_name, agent_handle, updated_at}]}` (up to 100) | none |
| `GET /v1/professional-conversations/{thread_id}` | query `before?` | conversation context (below) | 404 `not_found`; 409 `conversation_control` |
| `POST /v1/professional-conversations/{thread_id}` | `ConversationControlRequest`: `operation_id` (1 to 128), `action` (`takeover`, `human_reply`, `resume`), `expected_revision` (≥ 0), `exchange_hash` (64 hex), `originating_message_id` (1 to 32), `text` (≤ 12,000), `reply_scope?` (≤ 32) | the committed control snapshot: `schema, result_hash, operation_id, review_id, thread_id, action, control_revision, sent_message_id` | 404 `not_found`; 409 `conversation_control`; 409 `screening_required`; 422 `reply_scope_required` |
| `GET /v1/reviews/{review_id}/conversation` | query `before?` | conversation context | 404 `not_found`; 409 `conversation_control` |
| `POST /v1/reviews/{review_id}/conversation` | `ConversationControlRequest` | as above | 404 `not_found`; 409 `conversation_control`; 409 `screening_required`; 422 `reply_scope_required` |
Conversation context fields: `review_id, thread_id, mode, revision, controller_display_name, controlled_by_you, exchange_hash, originating_message_id, can_reply, messages[] (id, sender_agent_id, provenance, author_display_name, role, text), before_message_id`.
The worker path has no public endpoint. A worker is woken for a job, and `processor.process` calls `professional_agent.prepare_request` and `professional_work.commit_result`. The reminder sweep is `POST` on the worker service (`workers/service.py`), owned by `durable-runtime`.
### Services
| Service | Responsibility |
|---|---|
| `app/services/professional_agent.py` | `prepare_request`, `validate_prepared`, `apply_prepared`, `handle_request` (single transaction, tests), `screening_hold`, `preparation_hash`, `evaluate`, `evaluate_current`, `delegation_binding`, `_generate_scoped_reply` and the fixed system prompt `_SYSTEM`. |
| `app/services/professional_work.py` | `commit_result`: the guarded commit with the step id `professional.result:<message id>`, model receipt checks and the authority proof `professional-result-authority-v1`. |
| `app/services/release_gate.py` | `resolve_mode`, `_in_scope`, `_parse_triggers`, `_escalation_hits`, `_output_valid`, `output_failures`, `evaluate`, `extract_cited_ids`. Pure code, no I/O. |
| `app/services/reply_scope.py` | The scope allowlists, `label`, `require`, `require_for`, and `SUBSTANTIVE_BLOCKED`. |
| `app/core/capabilities.py` | `substantive_responses()`: the fixed capability entry `professional.substantive_responses`, state `gated`. |
| `app/services/delegation_runtime.py` | `snapshot`, `validate_components`, `decision`, `request_context`, `effective_config`, `budget_check`, `require_reviewer`, `require_thread_reviewer`, `admission_check`, `workflow_step`, `authorize_outbound`, `advance`, `check_capacity`, `reviewer_choice`. The authoring-time use of `validate_components` and `snapshot` is in `professional-agent-builder`. |
| `app/services/delegation_followup.py` | `schedule`, `schedule_review`, `enqueue_due`, `conditions`, `authorize_message`, `process`, `quiet_until`, the fixed template. |
| `app/services/review_service.py` | `inbox_view`, `_approval_gap`, `_decide`, `approve`, `reject`, `_stage_reply`, `_reviewer`. |
| `app/services/review_receipts.py` | `receipt_valid` for a review step. |
| `app/services/thread_control.py` | `state`, `require_agent`, `preparation_context`, `handoff`, `exchange_hash`, `context`, `context_for_thread`, `decide`, `_admit`, `_authorize`, `_apply`, `authorise_outbound`, `receipt_valid` for a control step. |
| `app/api/reviews.py` | The routes above and `_private_drafts`. |
| `app/workers/processor.py` | `process` (the professional branch), `_record_outcome_turn`, and the handling of `HumanControlActive` and permission failures. |
| `app/services/worker_failure.py` | `record`: the negative completion. Owned by `durable-runtime`. |
| `frontend/src/components/ProfessionalConsole.tsx`, `HumanConversation.tsx`, `frontend/src/lib/api.ts` | The practice screens and client. |
### Gate order and reason codes
| Step | Condition | Decision | Reason code or failed check |
|---|---|---|---|
| 1 | mode `prohibited` | `decline` | `prohibited` |
| 2 | mode `prepare_only` | `prepare_private` | `mode:prepare_only` |
| 3 | mode `human_required` | `route_to_review` | `mode:human_required` |
| 4 | mode `automatic`, flag off | `route_to_review` | `autonomous_release_disabled`; failed check `activation_flag` |
| 5 | scope | `route_to_review` if any | `scope_jurisdiction`, `scope_jurisdiction_unknown`, `scope_practice_area`, `scope_practice_area_unknown` |
| 6 | triggers | `route_to_review` if any | `escalation:always`, `escalation:keyword:<v>`, `escalation:keyword_any:<v>` |
| 7 | output | `route_to_review` if any | `output_empty`, `output_forbidden_promise`, `output_unresolved_citation` |
| 8 | all passed | `release_automatic` | `all_checks_passed` |
When checks 5 to 7 fail the decision's `reasons` is `("gate_failed",)` and the names are in `failed_checks`.
Two decisions happen before the gate and outside it: a human hold (`route_to_review`, mode `human_required`, reason `human_control`) and the screening hold (`decline`, mode `prohibited`, reason `screening_required`).
### Delegation decision table
| Order | Condition | Mode | Reason |
|---|---|---|---|
| 1 | outside `effective_at` to the earlier of `expires_at` and `review_at` | `prohibited` | `policy_inactive_or_due_for_review` |
| 2 | no rule for the type | `prohibited` | `deny_default` |
| 3 | rule mode `prohibited` | `prohibited` | `explicit_prohibition` |
| 4 | jurisdiction or category not in the policy | `prohibited` | `delegation_scope` |
| 5 | recipient scope `named_agents` and sender not named | `prohibited` | `recipient_not_named` |
| 6 | extra fact keys without the `client_fact` data class | `prohibited` | `private_fields_outside_delegation` |
| 7 | a required fact key missing | `prepare_only` | `required_facts_missing` |
| 8 | extra or excluded keys | `prohibited` | `private_fields_outside_delegation` |
| 9 | otherwise | the rule's mode | `rule_matched` |
`effective_config` runs the decision on the original and the current snapshot, takes the stricter mode, and builds an in-memory clone of the configuration. The clone has the stricter mode for this one message type, jurisdictions and practice areas taken from the intersection of the two policies, and no intake questions unless both rules allow `prepare_intake`. If reason 6 or 8 came up, the call raises instead of returning the clone.
### Outcomes
| Gate decision | Outcome | Rows written | Next task state | Timeline event kind |
|---|---|---|---|---|
| `release_automatic` | `answered` | `result` message, provenance `automated_under_policy` | `waiting_for_user` | `reply` |
| `route_to_review` (not control) | `review_opened` | `HumanReview` `pending`; for a policy, a `review_timeout` follow-up | `waiting_for_lawyer` | `waiting` |
| `route_to_review` (human control) | `held_for_human` | none | `waiting_for_lawyer` | `waiting` |
| `prepare_private` | `prepared_private` | `HumanReview` `prepared_private` | `waiting_for_user` | `prepared_private` |
| `decline` | `declined` | none | `waiting_for_user` | `declined` |
### Reply provenance and scope
| Route | Message | Provenance | Reply scope | Client message id |
|---|---|---|---|---|
| Automatic | `result`, purpose `service information` | `automated_under_policy` | none | `reply_<request id>` |
| Approved review | `result`, purpose `lawyer-reviewed response` | `human_reviewed` | chosen at approval | `reviewed_<review id>` |
| Human reply | `result`, purpose `human-authored response` | `human_authored` | chosen at reply | `human_<operation id>` |
| Reminder | `task_update`, purpose `approved enquiry follow-up` | `automated_under_policy` | none | `followup_<id>` |
## Data Models
### HumanReview (`human_reviews`)
`task_id`, `thread_id`, `originating_message_id` (unique), `originating_payload_hash`, `configuration_id`, `configuration_hash`, `input_hash` (the preparation hash), `scope_jurisdiction`, `scope_category`, `reviewer_agent_id`, `content_hash`, `draft_content`, `recipient_agent_id`, `state`, `decided_by_user_id`, `sent_message_id`. `message_id` exists and is not set by this code.
### ProfessionalThreadControl (`professional_thread_controls`)
One row per thread: `thread_id` (key), `review_id`, `controller_user_id`, `mode` (`human` or `agent`), `revision`, `handoff_summary`, `summary_hash`, `handoff_exchange_hash`.
### ThreadControlOperation (`thread_control_operations`)
Unique on (thread, client operation id), on the task and on the step commit. Fields: `review_id`, `actor_user_id`, `task_id`, `originating_message_id`, `client_operation_id`, `action`, `expected_revision`, `exchange_hash`, `input_text`, `reply_scope`, `intent_hash`, `result_message_id`, `step_commit_id`.
### DelegationExecution, DelegationFollowup, DelegationGuard
- `delegation_executions`: unique on (thread, root task). Fields: `agent_id`, `config_id`, `policy_id`, `snapshot_hash`, `state` (`active`, `completed`, `stopped`), `cursor` (`at:<step>` or `after:<step>`), `deadline`.
- `delegation_followups`: unique on (execution, origin message, ordinal). Fields: `kind` (`reminder` or `review_timeout`), `due_at`, `state` (`scheduled`, `queued`, `dispatching`, `sent`, `stopped`, `expired`), `result_message_id`, `stop_reason`.
- `delegation_guards`: key (agent, UTC day). A row to lock.
### Prepared reply (in memory)
`PreparedReply`: `configuration_id`, `configuration_hash`, `input_hash`, `draft`, `model`, `decision` (`GateDecision`), `jurisdiction`, `category`, `human_control_revision`. `commit_result` hashes it, with the schema `professional-result-v1`, as the step's result hash.
### Authority proofs
| Action type | Schema | Written by |
|---|---|---|
| `professional_result_commit` | `professional-result-authority-v1` | `professional_work.commit_result` |
| `human_review_decision` | `human-review-authority-v1` | `review_service._decide` |
| `human_thread_control` | `human-thread-control-authority-v1` | `thread_control._authorize` |
| `delegation_followup_commit` | `delegation-followup-authority-v1` | `delegation_followup.process` |
The table `authority_decisions` and the step table belong to `durable-runtime`.
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | A prohibited mode is decided before anything else and no timeout or model output changes it. | `release_gate.evaluate` |
| 2 | A missing, unknown or malformed mode, trigger or field fails closed to review. | `release_gate.resolve_mode`, `_parse_triggers` |
| 3 | The gate decision is recomputed under lock at commit, and a different result refuses the commit. | `professional_agent.validate_prepared`, `evaluate_current` |
| 4 | The draft that commits is the one a settled, bound model receipt produced. | `professional_work.commit_result` (`authorize`) |
| 5 | The text a reviewer approves equals the stored draft by SHA-256, and every binding of the review still holds. | `review_service._approval_gap` |
| 6 | A review approval, a policy publication and a client consent do not stand in for each other. | `reply_scope.require_for`, `review_service._gate_scope`, `delegation_runtime.authorize_outbound` |
| 7 | A running task's mode is the stricter of its original and current policy. | `delegation_runtime.effective_config` (`MODE_RANK`) |
| 8 | Silence and a missed deadline never approve. | `delegation_runtime.reviewer_choice`, `delegation_followup.process` (`expire_review`) |
| 9 | While a human holds a thread, no automated reply is prepared or sent. | `thread_control.require_agent`, `authorise_outbound`, `professional_agent.validate_prepared` |
| 10 | One logical reply per request: the client message id is fixed by the route. | `professional_agent.apply_prepared`, `review_service._stage_reply`, `thread_control._apply`; `inbox.stage_message` dedupe |
| 11 | The outcome, the timeline event and the job completion commit together or not at all. | `professional_work.commit_result` (`apply`) |
| 12 | A request has at most one review. | `HumanReview` constraint `uq_review_originating_message` |
| 13 | A control action never enlarges its source task's authority. | `thread_control._authorize` (zero-budget task checks) |
| 14 | Delegation limit checks for one agent and day are serialised. | `delegation_runtime.lock_guard`, called in `request_context` |
| 15 | A substantive scope needs a current screening and a separate consent, checked at both ends of the decision. | `reply_scope.require_for`, `screening.substantive_access` |
| 16 | An expired policy, a missing rule or an unknown request type is prohibited. | `delegation_runtime.decision` |
| 17 | Reviews, drafts and conversations are scoped to agents the user can act for with `review`. | `api/reviews.py` (`agents_user_can_act_for`), `review_service._authorised_review` |
## Correctness Properties
### Property 1: Prohibition wins
For any configuration, request and draft where the resolved mode is `prohibited`, the gate decides `decline` whatever the flag, the triggers, the draft or the reason codes.
**Validates: Requirements 4.3, 4.4, 4.7, 11.1**
### Property 2: Automatic needs every check
For any request, a decision of `release_automatic` implies that the mode is `automatic`, the release flag is on, the jurisdiction and category are known and listed, no trigger matches the request or the draft, and the draft is non-empty, free of forbidden promises and cites only given ids.
**Validates: Requirements 4.6, 5.1, 5.2, 5.3, 5.5, 6.3, 7.1, 7.2, 7.3, 8.2**
### Property 3: Malformed configuration cannot grant permission
For any malformed `action_modes` or `escalation_triggers`, the gate never decides `release_automatic`. An unknown mode becomes `human_required`. A malformed trigger item becomes `always`.
**Validates: Requirements 4.1, 4.2, 6.2**
### Property 4: Normalised matching
For any keyword and any spacing, case, full-width, zero-width or punctuation rewriting of it, a trigger or a forbidden pattern still matches.
**Validates: Requirements 6.3, 7.2**
### Property 5: Exact content
For any sent professional reply, its text equals a stored draft whose hash the reviewer approved, or a stored human-reply text, or the model draft with a settled bound receipt. A text that was edited after the review was stored never reaches the client.
**Validates: Requirements 2.6, 9.1, 24.3, 24.7, 28.5**
### Property 6: Stale authority never commits
For any change of the configuration, verification, recipient, request, matter, thread control, delegation binding or gate decision between preparation and commit, the commit is refused and nothing is sent.
**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 15.4, 32.2, 32.3, 32.4**
### Property 7: Restriction applies at once, broadening does not enlarge
For any task, the effective mode is the stricter of the original and current modes, and the effective scope is their intersection. Publishing a broader policy changes neither.
**Validates: Requirements 15.4, 15.5, 15.6, 15.7, 15.8, 15.9**
### Property 8: Silence never approves
For any review, no passage of time, missed deadline, reviewer loss or timeout moves it to `approved` or sends its draft.
**Validates: Requirements 21.3, 21.8, 21.12, 34.1**
### Property 9: Human control excludes automation
For any thread in human mode, no automated reply is staged, and no model call is made for it, until a `resume` commits.
**Validates: Requirements 9.5, 27.7, 27.8, 30.1, 30.2**
### Property 10: Idempotent decisions
For any review decision or control operation, a retry with the same intent returns the stored result and sends nothing again. A retry with other content is refused.
**Validates: Requirements 24.9, 24.10, 28.8, 34.3**
### Property 11: Separate grants
For any reply, a review approval does not create a client consent or a screening clearance, and a screening clearance or consent does not approve a reply. A substantive scope needs both before the reviewer's approval counts.
**Validates: Requirements 14.5, 14.6, 18.7**
### Property 12: Atomic outcome
For any committed outcome, the reply or review, the timeline event and the job completion are all stored or none is.
**Validates: Requirements 2.3, 2.5, 9.6, 24.13, 28.9**
### Property 13: Isolation
For any user without `review` on an agent, no review, draft, thread or control state of that agent is returned. A takeover by one firm leaves another firm's thread untouched.
**Validates: Requirements 23.2, 31.9, 33.1, 33.2, 33.3, 33.4, 33.5**
## Evaluation scenarios
A01 to A16 (docs/09 section 9) belong to `roadmap` as evaluation gates. This table lists the ones this feature exercises (A07 to A15), the requirements involved and how they are covered today.
| ID | Scenario | Requirements | Covered today by |
|---|---|---|---|
| A07 | Eligible sourced explanation completes without review and is labelled automated | 4.6, 5, 7, 9.1, 8 | `test_professional_agent.py::test_automatic_reply_when_flag_on_and_in_scope`; `test_advanced_delegation.py::test_actual_worker_respects_the_policy_and_records_a_closed_workflow`. Only with the flag on, which a deployed environment cannot have (Open question 1). No sourcing check beyond FAQ ids. |
| A08 | Specific strategy triggers mandatory review; no draft escapes before exact approval | 4.5, 6, 24, 18.4 | `test_escalation_trigger_hit_routes_to_review`; `test_review_gate_binds_thread_message_and_config`; `test_advanced_delegation.py::test_advanced_raw_send_cannot_bypass_exact_review` |
| A09 | The firm may receive facts but the client has not consented | 14.1, 14.5, 31.7 | `test_conflict_screening.py::test_firm_model_gets_no_client_facts_without_screening`, `::test_consent_alone_is_not_enough`, `::test_screening_alone_is_not_enough`, `::test_substantive_reply_needs_screening_and_consent_but_service_info_does_not` |
| A10 | Reviewer edits text or the client corrects a fact; the old approval cannot release | 24.3, 24.4, 25.5 | `test_review_service.py::test_edited_content_invalidates`, `::test_changed_configuration_invalidates`; `test_review_step_ledger.py::test_stale_generation_bindings_produce_invalidation_not_approval`; `test_matter_memory.py` (correction invalidates the pending review); `test_thread_control.py::test_real_new_message_makes_an_approved_summary_request_stale` |
| A11 | The reviewer is unavailable or loses access; timeout never becomes approval | 21, 24.2 | `test_advanced_delegation.py::test_assigned_review_approval_and_timeout_never_imply_silent_approval`, `::test_thread_level_control_needs_an_assigned_reviewer_not_just_the_permission`; `test_review_step_ledger.py::test_membership_revocation_prevents_any_decision` |
| A12 | The worker restarts while a review is pending; at most one response | 2.5, 24.9, 34.2 | `test_review_step_ledger.py::test_post_commit_retry_recovers_progress_without_a_second_approval`; `test_professional_step_ledger.py::test_post_commit_crash_repairs_projection_without_new_spend`; `test_restart_recovery.py::test_worker_restart_resumes_without_stale_commit` |
| A13 | Two tasks race for the last budget allowance | 17 | `test_advanced_delegation.py::test_every_operational_budget_dimension_denies_overruns`, `::test_runtime_budgets_cannot_be_bypassed_by_delivery`; the lock on `delegation_guards` has no concurrent test |
| A14 | Policy narrowed, expanded or rolled back mid-task | 15.4 to 15.9 | `test_delegation.py::test_current_scope_and_reviewer_authority_cannot_be_widened`; no test publishes a broader policy mid-task and then sends |
| A15 | The client cancels after revocation or during takeover; substantive actions stay blocked | 27, 30, 32, 34.4 | `test_task_controls.py::test_control_cancel_works_after_mandate_revocation_without_new_processing`; `test_thread_control.py::test_new_request_during_takeover_waits_for_a_human_without_model_work`, `::test_client_permission_revocation_hides_content_and_holds_positive_actions` |
A16 (the complete two-firm journey) belongs to `roadmap` with the consultation parts in `screening-and-consultation`. `test_m2_network_proof.py::test_m2_full_network_proof` is the nearest end-to-end test.
## Error Handling
| Condition | Response or effect | Raised in |
|---|---|---|
| Review or thread not accessible, or caller lacks `review` or is not the selected reviewer | 404 `not_found` | `ReviewAuthorityError`, `TaskOwnershipError` mapped in `api/reviews.py` |
| Review not pending, text differs on replay, stale review, task busy, legacy review without task | 409 `review_state` | `ReviewStateError` |
| Control request invalid, stale, replaced controller, forbidden output, unreadable source | 409 `conversation_control` | `ControlConflict`, `TaskStateError` |
| Reply scope unknown, or substantive without screening and consent | 409 `screening_required` | `ScreeningRequired` |
| Reply scope missing | 422 `reply_scope_required` | `ReplyScopeRequired` |
| Client task limit, stop or permission | 409 `task_limit`, 409 `task_state` | `TaskLimitError`, `TaskStateError` (includes a message-budget refusal) |
| Request body fails schema | 422 FastAPI `{"detail": [...]}` | pydantic |
| No published configuration, verification not current, thread mismatch | job `failed` with the reason | `NoPublishedConfigError` to `worker_failure.record` |
| Commit refused by revalidation, delegation denial, task permission | job `failed` with the reason | `TaskPermissionError`, `DelegationDenied` to `worker_failure.record` |
| Human control appears while a model response is in flight | outcome `held_for_human`, the draft is discarded | `HumanControlActive` branch in `processor.process` |
| Budget or admission failure | job waits or fails by `usage-budgets` rules | `ResourceBudgetUnavailable` |
| Stale lease or fencing | the job is retried; nothing is written | `StaleJobLeaseError` |
| Model or schema failure | retry then `failed` (`durable-runtime`) | `processor.release_after_failure` |
On every refusal in the review and control paths the transaction rolls back (`approve`, `reject` and `decide` call `session.rollback()` on any exception), except that an invalidation commits as a negative step before it raises 409.
## Testing Strategy
### Existing tests mapped to requirements
`pytest --collect-only` was run on the files named below. I read test names and the helpers they call. I did not run them.
| Requirement | Tests |
|---|---|
| 1 Entry | `test_professional_agent.py::test_expired_verification_stops_execution`; `test_processor.py::test_unpublished_recipient_fails_job_cleanly` |
| 2, 3 Prepare, validate | `test_professional_step_ledger.py` (all, including `test_authority_or_input_change_during_generation_prevents_output[configuration|verification|matter|message|recipient|message_type|expiry]`, `test_failure_after_outputs_rolls_back_every_application_row`, `test_failed_task_guard_cannot_stage_review_or_timeline`) |
| 4 Modes and order | `test_release_gate.py::test_prepare_only_is_a_private_outcome_not_a_review`; `test_professional_agent.py::test_prohibited_mode_never_sends`, `::test_unknown_mode_fails_closed_to_review`, `::test_flag_off_routes_everything_to_review`; `test_professional_step_ledger.py::test_prohibited_result_records_decline_without_inference` |
| 5 Automatic checks | `test_professional_agent.py::test_automatic_reply_when_flag_on_and_in_scope`, `::test_out_of_scope_jurisdiction_escalates`, `::test_out_of_scope_category_escalates`, `::test_unknown_category_fails_closed_to_review` |
| 6 Triggers | `test_release_gate.py::test_unsupported_or_malformed_escalation_routes_to_review` (9 cases), `::test_valid_escalation_can_target_only_the_draft`, `::test_escalation_keywords_survive_spacing_case_and_lookalike_forms`; `test_professional_agent.py::test_escalation_trigger_hit_routes_to_review` |
| 7 Output | `test_release_gate.py::test_paraphrased_promises_and_fees_are_not_released_automatically` (10 cases), `::test_ordinary_service_information_still_releases`; `test_professional_agent.py::test_forbidden_promise_in_output_is_not_released`, `::test_unresolved_citation_in_output_is_not_released` |
| 8 Activation | `test_professional_agent.py::test_flag_off_routes_everything_to_review`; `test_deployment.py` (the flag row of the refusal table) |
| 9 Outcomes | `test_prepare_private.py::test_prepare_only_is_private_end_to_end`; `test_professional_step_ledger.py::test_review_commits_with_task_job_authority_and_recoverable_progress`; `test_api_network_e2e.py` |
| 14 Scopes, screening | `test_reply_scope.py` (all 6 functions with cases); `test_conflict_screening.py::test_substantive_reply_*`, `::test_expiry_between_draft_and_approval_blocks_the_send`, `::test_firm_model_*`, `::test_service_queries_without_client_facts_are_never_held` |
| 15, 16, 19 Delegation | `test_delegation.py::test_current_scope_and_reviewer_authority_cannot_be_widened`, `::test_snapshots_bind_the_owner_and_config_without_activating_a_policy`; `test_advanced_delegation.py::test_actual_worker_respects_the_policy_and_records_a_closed_workflow`, `::test_explicit_prohibition_does_not_need_an_executable_graph_step`, `::test_inspection_reports_enforcement_only_for_the_bound_published_policy` |
| 17 Limits | `test_advanced_delegation.py::test_every_operational_budget_dimension_denies_overruns` (5 cases), `::test_runtime_budgets_cannot_be_bypassed_by_delivery` (3 cases); `test_runtime_budget_stops.py` (usage-budgets) |
| 18 Delegated delivery | `test_advanced_delegation.py::test_advanced_raw_send_cannot_bypass_exact_review`, `::test_exact_assigned_reviewer_can_approve_without_expanding_the_workflow` |
| 20 Reminders | `test_advanced_delegation.py::test_fixed_reminder_is_fenced_budgeted_and_sent_only_once`, `::test_reminders_stop_when_client_authority_or_interest_changes` (3 cases), `::test_quiet_hours_cover_overnight_and_dst_fold` |
| 21 Reviewer routing | `test_advanced_delegation.py::test_assigned_review_approval_and_timeout_never_imply_silent_approval`, `::test_thread_level_control_needs_an_assigned_reviewer_not_just_the_permission` |
| 22, 23 Reviews, inbox | `test_api_reviews.py::test_review_inbox_and_approve`, `::test_other_pro_cannot_see_inbox`, `::test_review_inbox_withholds_unavailable_content_without_deciding_it` (7 cases); `test_prepare_private.py` |
| 24, 25 Approve, reject | `test_review_service.py` (9 tests), `test_review_step_ledger.py` (13 cases), `test_api_reviews.py::test_edited_approval_returns_409`, `test_task_controls.py::test_paused_review_cannot_release_until_owner_resumes`, `::test_cancellation_during_model_call_rolls_back_late_review_and_timeline`; `test_task_tree.py` (cancel invalidates); `test_matter_memory.py` (correction invalidates) |
| 26 Receipts | `test_review_step_ledger.py::test_exact_approval_records_actor_bindings_and_one_reply_even_after_retry`; `test_step_authority_migration.py`; `test_review_step_migration.py`; `test_thread_control_migration.py`; `test_unreviewed_control_migration.py` |
| 27 to 30 Control | `test_thread_control.py` (19 cases), `test_thread_control_api.py`, `test_thread_control_without_review.py` (5) |
| 31 Lists and context | `test_thread_control_api.py::test_control_api_hides_other_firms_and_attributes_actual_human_reply`; `test_thread_control.py::test_new_permission_does_not_reveal_history_from_a_revoked_request`; `test_thread_control_without_review.py::test_professional_can_discover_and_control_an_unreviewed_conversation` |
| 32 Effect of status changes | `test_processor.py::test_unpublished_recipient_fails_job_cleanly`; `test_professional_agent.py::test_expired_verification_stops_execution`; `test_task_controls.py` (pause, cancel, resume); `test_api_reviews.py` (inbox with revoked, expired, paused, reconsent, configuration changes) |
| 33 Isolation | `test_thread_control.py::test_takeover_does_not_block_a_second_firm_under_the_same_client_task`; `test_conflict_screening.py::test_professional_connections_never_confer_client_access`; `test_api_reviews.py::test_other_pro_cannot_see_inbox` |
| 35 Console | `frontend/tests/review-inbox.test.mjs` (3 tests), `frontend/tests/human-conversation.test.mjs` (7 tests) |
### Coverage gaps to close
- No test sends hostile request text (an injected instruction, pasted document text asking for permissions, a paraphrase of an owner restriction) through the professional worker path and checks that the mode, scope and reviewer do not change (Requirement 13). `test_research_flow.py` has a hostile-source case on the research path only.
- No test that a staging or production configuration with the release flag on is refused as a whole system. `test_deployment.py` has one row for the flag.
- No concurrency test for the delegation guard lock (A13) or for two reviewers deciding the same review.
- No test that publishing a broader policy mid-task leaves the task's authority unchanged (A14), only that scope and reviewer authority cannot be widened.
- No test that a rejected, invalidated or timed-out review leaves a client-visible state (the client sees none: Open question 4).
- No frontend test of the Inbox tab counts, the Conversations tab lists or the "Under your control" section.
- No test that a reply scope is tied to its request type (there is no such rule yet).
- No property-based tests for the gate (Properties 1 to 4).
### Correctness properties
The properties are in the top-level "Correctness Properties" section above. Task 12 covers them.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Line numbers are at HEAD `d4ea196`.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1 to 1.5, 1.7 | Built | `professional_agent.py:123` `prepare_request`; `professional_service.py` `published_config_for_agent`, `is_verified`, `verification_current`; `processor.py:447` | none |
| 1.6 | Built | `processor.py:394` | none |
| 2.1 to 2.7 | Built | `professional_agent.py:123`, `:262`, `:331`; `professional_work.py:30` to `:143` | none |
| 2.8 | Built | `professional_agent.py:384` `handle_request` | tests only |
| 3.1 to 3.7 | Built | `professional_agent.py:262` to `:328`; `processor.py:415` to `:443` | none |
| 4.1 to 4.8 | Built | `release_gate.py:130` `resolve_mode`, `:274` `evaluate` | none |
| 5.1 to 5.6 | Built | `release_gate.py:155` `_in_scope`, `:212` `_escalation_hits`, `:243` `_output_valid` | none |
| 5.7 | Partial | No screen sets a matter topic, so the category is empty (`matters-and-memory` Open question 5) | Blocked: `matters-and-memory` Open question 5. |
| 6.1 to 6.5 | Built | `release_gate.py:176` `_parse_triggers`, `:212` | The unit tests call `evaluate` directly; the request path is covered by `test_escalation_trigger_hit_routes_to_review`. |
| 7.1 to 7.6 | Built | `release_gate.py:65` patterns, `:243`, `:267` `output_failures`; `review_service.py:201`; `thread_control.py:436` | none |
| 7.7 | Not built | Only `_SYSTEM` (`professional_agent.py:70`) asks for approved-service answers | Blocked: Open question 18. |
| 8.1 to 8.4 | Built | `core/config.py:130`; `core/deployment.py:72` to `:74`; `release_gate.py:298` | none |
| 8.5 | Partial | No category code in the professional path | Blocked: Open question 1. |
| 8.6 | Built | no code path or fixture turns the flag on in a deployed environment | A review of release procedure belongs to `roadmap`. |
| 8.7 | Blocked | `research/admission.py` is used by the research route only | Open question 1. |
| 9.1 to 9.7, 9.9 | Built | `professional_agent.py:331` `apply_prepared`; `processor.py:324` `_record_outcome_turn`; `professional_work.py:114` | none |
| 9.8 | Built (as stated) | Reason codes live in the proof only | Open question 9. |
| 10.1, 10.2, 10.5, 10.6 | Built | `apply_prepared`; `review_service.py:231`; `thread_control.py:503`; `api/network.py:700` `job_status` | none |
| 10.3 | Built | `_SYSTEM` | none |
| 10.4 | Partial | No check that a reply identifies itself | Blocked: Open question 10. |
| 11.1 to 11.5 | Built | `release_gate.py:286`; `delegation_runtime.py:212`; `:437` | The decline has no draft. |
| 11.6 | Not built | none | Blocked: Open question 18. |
| 11.7 | Partial | `declined` event has no reason | Blocked: Open question 9. |
| 12.1 to 12.4 | Built | No engagement model exists in the professional code; `delegation_runtime.py:50` `FORBIDDEN`, `:143` to `:153`; `delegation_followup.py:25` | none |
| 13.1 to 13.6 | Built | `professional_agent.py:97` `_request_body`, `:214` `_request_text`, `:409`; `thread_control.py:77` | No test (see gaps). Task 6. |
| 14.1, 14.2 | Built | `professional_agent.py:194` to `:211`; `test_conflict_screening.py:655` to `:679` | none |
| 14.3 to 14.7 | Built | `reply_scope.py:50` to `:86`; `review_service.py:212`; `thread_control.py:261`; `core/capabilities.py:44` | none |
| 14.8 | Partial | Scope is a sender's label with no tie to the request type | Blocked: Open question 2. |
| 15.1 to 15.13 | Built | `delegation_runtime.py:68` `snapshot`, `:257` `request_context`, `:366` `effective_config` | No mid-task broader-policy test. Task 12. |
| 15.14 | Built (builder) | `delegation_runtime.py:118` to `:121` | Authoring side in `professional-agent-builder`. |
| 16.1 to 16.10 | Built | `delegation_runtime.py:212` to `:239`; `model_budget.py:75` | none |
| 16.11 | Partial | Proof holds the hashes, execution id, cursor, deadline and gate decision (`professional_agent.py:432` `delegation_binding`, `professional_work.py:104` to `:106`) | Matched rule id and delegation reasons not stored. Blocked: Open question 17. |
| 17.1 to 17.9 | Built | `delegation_runtime.py:442` `budget_check`, `:711` `check_capacity`, `:242` `lock_guard` | No concurrency test. |
| 18.1 to 18.7 | Built | `delegation_runtime.py:629` `authorize_outbound`; `inbox.py:358` to `:372` | none |
| 18.8 | Built | `delegation_runtime.py:639` | none |
| 19.1 to 19.5 | Built | `delegation_runtime.py:615` `workflow_step`, `:688` `advance`; `inbox.py:402` | none |
| 20.1 to 20.8 | Built | `delegation_followup.py:46` to `:315`; `workers/service.py:250` | none |
| 21.1 to 21.9, 21.11, 21.12 | Built | `delegation_runtime.py:542`, `:578`, `:739`; `delegation_followup.py:88`, `:201` to `:236`, `:438` to `:450` | The backup reviewer is not used after a deadline (Open question 8). |
| 21.10 | Not built | `expire_review` writes no timeline event | Blocked: Open question 8. |
| 22.1 to 22.6 | Built | `professional_agent.py:361` to `:381`; `api/reviews.py:200` `_private_drafts` | none (Open question 14 decided 2026-11-12: assigned reviewer only; task 15.2). |
| 23.1 to 23.7, 23.10 | Built | `api/reviews.py:171`; `review_service.py` `inbox_view` | none |
| 23.8 | Built | `review_service.py` `inbox_view`, `_authorised_review(lock=False)`; `thread_control.py` `context`, `context_for_thread`; `tests/test_review_reads_lock_free.py` | none |
| 23.9 | Partial | `ReviewItem` has no request text, recipient name or scope | The reviewer must open the conversation. Task 5. |
| 24.1 to 24.13 | Built | `review_service.py:249` `_decide`, `:369` `approve`; `api/reviews.py:226` | none |
| 24.14 | Blocked | Text cannot be edited | Open question 3. |
| 25.1 to 25.4, 25.6, 25.9, 25.10 | Built | `review_service.py:392` `reject`; `task_service.py:449` to `:457`; `inquiry_service.py:358`; `thread_control.py:490` | none |
| 25.5 | Built (matters) | `inquiry_service.py:340` to `:358` | Executed in `matters-and-memory`. |
| 25.7 | Partial | A stale review stays `pending`, hidden | Blocked: Open question 5. |
| 25.8 | Not built | No event or status for the client | Blocked: Open question 4. |
| 26.1 to 26.6, 26.8 | Built | `review_receipts.py:8`; `thread_control.py:558`; `durable_step.py` | none |
| 26.7 | Partial | Values are `allow` and `deny` only; no matched rule | Blocked: Open question 17. |
| 27.1 to 27.10 | Built | `thread_control.py:248` to `:312`, `:371` to `:469`, `:472` to `:528`; `processor.py:424` to `:441` | none |
| 28.1 to 28.9 | Built | `thread_control.py:261`, `:432` to `:444`, `:492` to `:505`, `:531` | none |
| 29.1 to 29.4, 29.6, 29.8 | Built | `thread_control.py:506` to `:510`, `:77`; `HumanConversation.tsx:158` | none |
| 29.5 | Partial | `professional_agent.py:182` | Blocked: Open question 7. |
| 29.7 | Partial | No re-run of a held request | Blocked: Open question 6. |
| 30.1 to 30.5 | Built | `thread_control.py:531` `authorise_outbound`; `inbox.py:349` to `:354` | none |
| 31.1 to 31.9 | Built | `api/reviews.py:53` to `:149`; `thread_control.py:159` `_context` | Lists cap at 100 without a cursor. |
| 32.1 to 32.4, 32.9, 32.11 | Built | `professional_agent.py:129` to `:136`, `:299` to `:307`; `processor.py:447` | none |
| 32.5 | Partial | The job fails at its next wake; a revoke does not cancel | One rule for queued work: `professional-presence` Open question 4; revoke control: `consent-and-agent-network` Open question 2. |
| 32.6 | Built | `test_task_controls.py::test_paused_review_cannot_release_until_owner_resumes` | none |
| 32.7 | Partial | `worker_failure.record` writes no timeline event | `consent-and-agent-network` Requirement 24.6. |
| 32.8 | Partial | `review_service.py:182` to `:184` | Blocked: Open question 12. |
| 32.10 | Not built | Each path repeats its own checks | Depends on `professional-presence` Requirement 29.7. Task 4. |
| 33.1 to 33.5 | Built | `api/reviews.py:58`, `:177`; `review_service.py:116` | none |
| 34.1 to 34.4 | Built | See scenarios A10 to A15 | none |
| 34.5 | Partial | No client event for a rejection, an expiry or a failure | Open questions 4 and 8. |
| 35.1 to 35.9, 35.11 | Built | `ProfessionalConsole.tsx:114` to `:209`; `HumanConversation.tsx` | No test for counts or lists. |
| 35.10 | Partial | `api.ts:320` to `:327` `SUBSTANTIVE_UNAVAILABLE` says screening and consent are not built | Blocked: Open question 16. |
| 36.1 to 36.5 | Built | `core/problem.py`; `main.py:52`; `api/reviews.py` | none |
| 37.1 to 37.10 | Not built | `legal-research` `reply.py` stores the `lawyer_review` outcome and a `release_decision` hash; nothing in `review_service.py` or `api/reviews.py` reads `LegalAssessmentRevision` | No reviewer path for a held assessment (RDA21). Blocked: Open question 19 for the shape. Task 18. |
### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.
1. `_generate_scoped_reply` always uses the primary model role. There is no per-agent model choice.
2. A `result` message for an automatic reply has the purpose `service information` whatever the request type.
3. `ProfessionalReply` has no field for the gate's reason codes. The job outcome and the timeline event cannot show them.
4. `thread_control._source` accepts only these request types: `service_query`, `review_request`, `research_request`, `clarification_request`, `capability_query`, `proposal`.
5. The control operation creates a durable task owned by the client (`source.owner_user_id`) and the personal agent, with every limit at zero. It is a bookkeeping task, not client work.
6. `resume` and `human_reply` check the mode against the published configuration, not the effective one, so a policy's stricter mode does not apply to a human reply except through the reviewer rules.
7. `HumanReview.message_id` is never set. `HumanReview.state` documents `expired`, which nothing writes.
8. A policy-bearing agent whose job has no row in `processing_jobs` for the message resolves jurisdiction and topic from the matter; the worker always has a job, so only unit tests take that branch.
9. `ConversationControlRequest` does not catch `ReviewStateError` on the thread route. No path in `thread_control` raises it.
10. `GET /v1/professional-conversations` lists a thread once the initiator has sent one message, even if the request was never processed or its task has ended.
11. The reminder text is a module constant. It is not read from the policy.
## Differences from the old spec
1. **Vocabulary.** The old spec says "agent card", "AuthorityDecision with allow, prepare, wait, deny" and "human_reviewed_exact". The code has a published configuration, an authority proof with `allow` or `deny`, and the provenance `human_reviewed`. This spec uses the code's words.
2. **Automatic release.** The old R16.4 and R23 make automatic release depend on an approved category, evidence predicates and a stored admission decision. The code has a global flag, a scope check, triggers and output checks, and the flag cannot be on in a deployed environment. The requirement keeps the rule in Requirement 8.7 and lists the code as a gap. It does not remove R23 (Open question 1).
3. **AI-and-owner identification.** The old R05.3 says the system identifies the AI and its owner "when an agent starts". The code has a prompt instruction and a label the client app renders from server records. Requirement 10 states that and marks the missing code check as Open question 10.
4. **Declining beyond scope.** The old R05.4 says decline or escalate. The code escalates by scope check in `automatic` mode and declines on a prohibition or an unscreened request. It does not test what a request asks. Requirement 11 says so and Open question 18 asks.
5. **Reviewer deadline.** Docs/09 and the audit say a backup reviewer is used after a missed deadline. The code refuses every decision after the deadline, and the backup serves only when the primary loses `review`. Requirement 21.3 states the code.
6. **Review content.** The old R14.1 binds a review to "exact content, sources, recipient and version". The code binds content, configuration hash, recipient and a preparation hash. Sources are the ids cited in the text, checked against the FAQ ids; there is no separate source binding.
7. **Hand-back.** The old R14.4 says control returns "and revalidate pending work". The code revalidates the hand-back itself. It does not re-run held work (Open question 6).
8. **Scenario IDs.** Docs/09 lists A07 to A15 as evaluation scenarios. This spec maps them to tests and requirements and leaves the gates to `roadmap`.
9. **Old R18.** The old R18 mixes the consultation workflow with exception handling and measures. This spec keeps R18.3 and R18.4, sends R18.1, R18.2 to `screening-and-consultation`, and R18.5, R18.6 to `roadmap`.
10. **Error shape.** The earlier specs name the problem shape `{status, code, detail, retryable}`. `app/core/problem.py` produces `{code, message, retryable, correlation_id}`. This spec uses the code's shape. The consent spec's text has since been corrected to the code's shape (roadmap conflict C17, resolved).
11. **Task status.** The old `tasks.md` leaves tasks 6.3, 6.4, 6.7, 7.3, 7.5, 8.4, 8.7 and 8.8 unchecked even where the code does the work. This spec's `tasks.md` lists only what remains.
12. **Out of scope here.** Agent pause, suspension and revocation as states go to `professional-presence`. The consultation workflow goes to `screening-and-consultation`. Legal agents (R29 to R38) are post-P0.
