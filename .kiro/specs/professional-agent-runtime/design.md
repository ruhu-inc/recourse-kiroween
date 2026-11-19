# Design Document
## Overview
This design covers what a published professional agent does with a request and the human control around it. Requirements define the target contract, while "Current state and gaps" records incomplete release, scope and held-assessment behavior against current application symbols and typed contracts. Documents 09 and 11 are superseded background under D50. `legal-research` owns category admission and evidence; this runtime owns calling those services, requiring the Professional owner's current approved narrowing policy for every substantive release by either an individual or firm agent, enforcing the exact request/output boundary, and binding a permitted result to delivery. Only a configuration conclusively limited to non-substantive service information may use the policy-free path. `screening-and-consultation` owns screening and exact disclosure consent. Symbol names and contract names are authoritative; inherited line pointers are non-normative historical aids.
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
    participant G as release_gate / boundary validator
    participant LR as legal-research admission
    participant M as Model (TaskModelProvider)
    participant C as professional_work.commit_result
    participant DB as Cloud SQL
    W->>DB: validate_task(permissions) for the request's task
    W->>P: prepare_request(job.jurisdiction, job.category)
    P->>DB: published config, verification, thread binding
    P->>DB: thread control (human? return a hold, no model)
    alt substantive-capable configuration
        P->>D: require current Professional-owner policy; effective_config(create=true)
        D-->>P: clone: stricter mode, category-bounded intersected scope and tools
    else service-information-only configuration without policy
        P->>G: allow policy-free evaluation only through conclusive request/exact-output boundary
    end
    P->>G: resolve_mode(effective, message_type)
    alt prohibited
        P-->>W: decline (no model)
    else exact screening/consent hold
        P-->>W: held; no model and no client-facing decline
    else
        P->>M: scoped prompt (services, FAQs, authorised question/facts)
        M-->>P: draft
        P->>G: evaluate mode, jurisdiction/general scope, escalation and backstops
        G->>G: classify exact request/output boundary
        alt any substantive legal content, including cited-law explanation or document observation
            G->>G: require job category and practice-area scope
            G->>LR: validate ACTIVE matching category and exact AdviceAdmissionDecision
        else conclusive non-substantive service information
            G->>G: validate approved service/FAQ boundary; category may be empty
        else unknown or failed boundary
            G-->>P: route_to_review
        end
        P-->>W: PreparedReply with scope and admission/boundary bindings
    end
    W->>C: commit_result(prepared)
    C->>DB: rollback prepare reads
    C->>DB: commit_step: authorize() then apply()
    Note over C,DB: authorize: lock task chain, job, thread, profile, config, verifications, recipient; recheck hashes and the gate; check model receipts; build the authority proof
    Note over C,DB: apply: stage reply or review, write the timeline event, complete the job
    C->>DB: recover_job (projection)
```
### The release gate
```mermaid
flowchart TD
    A[resolve_mode] --> B{prohibited?}
    B -- yes --> D[decline]
    B -- no --> C{prepare_only?}
    C -- yes --> E[prepare_private]
    C -- no --> F{human_required?}
    F -- yes --> R[route_to_review]
    F -- no --> G{kill switch on?}
    G -- no --> R
    G -- yes --> S{jurisdiction/general scope and escalation pass?}
    S -- no --> R
    S -- yes --> K{exact request/output boundary classification}
    K -- unknown or fail --> R
    K -- non-substantive service information --> SI{approved service/FAQ boundary passes?}
    SI -- no --> R
    SI -- yes --> X[release_automatic with service_information scope; category may be empty]
    K -- any substantive content --> PS{job category present and practice-area scope passes?}
    PS -- no --> R
    PS -- yes --> LR{ACTIVE matching category + exact AdviceAdmissionDecision + legal-assessment-2 + Professional-owner policy no broader than category + matching hashes?}
    LR -- no --> R
    LR -- yes --> Y[release_automatic with admitted substantive scope]
```
The global flag is only a kill switch. It grants no category, scope, policy or output authority. Every substantive automatic release, including a cited-law explanation or client-document observation without a recommendation, is a handoff to `legal-research`: that spec owns category activation and admission, while this runtime verifies that the returned decision binds the exact request hash, output hash, category/version hash, validator hash and producing-pipeline version. The runtime additionally requires the current Delegation policy approved by the Professional owner, whether the owner is an individual lawyer or a firm, and computes an effective scope no broader than the platform category. Missing, invalid, expired or broader policy means no substantive release. A missing category blocks or holds every substantive and unknown-boundary path.

Policy-free evaluation is a narrow exception, not a default for configurations with no policy. It applies only when the published configuration permits no substantive advisory category or substantive reply capability and the versioned boundary validator conclusively proves both the request and exact output are approved non-substantive service information. Once that proof passes, a missing category does not itself block the path. An empty category or missing policy never creates that proof, and unknown or mixed classification always routes to exact review.

The screening hold runs before every protected read/model call and is rechecked before delivery. It consumes the exact attempted-action/data-scope decision from `screening-and-consultation`; a two-identifier matter/recipient summary is not authority. Current `screening_hold` and `reply_scope.require_for` use the coarse summary and therefore only partially implement this boundary.

Current `release_gate.evaluate` implements only mode order, the global flag, jurisdiction/category scope, escalation and output backstops. It has no service-information boundary validator, category activation/admission call or exact admission-hash check. Current deployment validation also rejects `autonomous_release_enabled` in every staging or production deployment. That fail-closed state is useful now, but it is not the target category-scoped activation model.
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
All endpoints need a signed-in user. Custom refusals raised through `app/core/problem.py` have the flat body `{code, message, retryable, correlation_id}` and use the HTTP status as the response status. Only FastAPI/Pydantic request-schema failures that happen before application handling use `{"detail": [...]}` with 422. Domain validation remains custom even when it uses 422: for example, `reply_scope` is optional in the request schema so the application can return 422 Problem code `reply_scope_required`; an over-long field rejected by Pydantic uses the framework shape. Private narrative, draft text and other firms' existence do not appear in either shape.
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `GET /v1/reviews/inbox` | none | `ReviewInboxResponse`: ordinary reviews plus private drafts; a held-assessment item also carries assessment revision/hash, exact client-bound text/hash, held findings, citations, coverage/currentness and selected reading/cited-unit bindings | none; an empty list when the user can act for no agent |
| `POST /v1/reviews/{review_id}/approve` | `ApproveReviewRequest`: `approved_content`, `reply_scope?` (max 32) | `ReviewDecisionResponse`: `review_id, state, sent_message_id` | 404 `not_found`; 409 `review_state`; 409 `screening_required`; 422 `reply_scope_required`; 409 `task_limit`; 409 `task_state` |
| `POST /v1/reviews/{review_id}/reject` | none | `ReviewDecisionResponse` with `sent_message_id` null | 404 `not_found`; 409 `review_state`; 409 `task_limit`; 409 `task_state` |
| `GET /v1/human-conversations` | none | `{conversations: [{review_id, thread_id, revision, agent_display_name, agent_handle, updated_at}]}` (up to 100) | none |
| `GET /v1/professional-conversations` | none | `{conversations: [{thread_id, agent_display_name, agent_handle, updated_at}]}` (up to 100) | none |
| `GET /v1/professional-conversations/{thread_id}` | query `before?` | conversation context (below) | 404 `not_found`; 409 `conversation_control` |
| `POST /v1/professional-conversations/{thread_id}` | `ConversationControlRequest`: `operation_id` (1 to 128), `action` (`takeover`, `human_reply`, `resume`), `expected_revision` (≥ 0), `exchange_hash` (64 hex), `originating_message_id` (1 to 32), `text` (≤ 12,000), `reply_scope?` (≤ 32) | the committed control snapshot: `schema, result_hash, operation_id, review_id, thread_id, action, control_revision, sent_message_id` | 404 `not_found`; 409 `conversation_control`; 409 `screening_required`; 422 `reply_scope_required` |
| `GET /v1/reviews/{review_id}/conversation` | query `before?` | conversation context | 404 `not_found`; 409 `conversation_control` |
| `POST /v1/reviews/{review_id}/conversation` | `ConversationControlRequest` | as above | 404 `not_found`; 409 `conversation_control`; 409 `screening_required`; 422 `reply_scope_required` |
Conversation context fields: `review_id, thread_id, mode, revision, controller_display_name, controlled_by_you, exchange_hash, originating_message_id, can_reply, messages[] (id, sender_agent_id, provenance, author_display_name, role, text), before_message_id`.

Target review-inbox items and conversation contexts also return `permitted_reply_scopes`, a server-computed subset of the six-value enum, plus an opaque exact-Gate decision reference/revision used only for stale-view detection. When the exact Gate permits the attempted substantive reply, the subset may include its allowed substantive values; otherwise it contains only the three non-substantive values. The approve and human-reply commands re-evaluate the Gate and scope binding rather than trusting the returned list.
The worker path has no public endpoint. A worker is woken for a job, and `processor.process` calls `professional_agent.prepare_request` and `professional_work.commit_result`. The reminder sweep is `POST` on the worker service (`workers/service.py`), owned by `durable-runtime`.
### Services
| Service | Responsibility |
|---|---|
| `app/services/professional_agent.py` | `prepare_request`, `validate_prepared`, `apply_prepared`, `handle_request` (single transaction, tests), `screening_hold`, `preparation_hash`, `evaluate`, `evaluate_current`, `delegation_binding`, `_generate_scoped_reply` and the fixed system prompt `_SYSTEM`. |
| `app/services/professional_work.py` | `commit_result`: the guarded commit with the step id `professional.result:<message id>`, model receipt checks and the authority proof `professional-result-authority-v1`. |
| `app/services/release_gate.py` | Current pure mode/scope/trigger/output backstop. Target orchestrates or consumes a separately versioned request/exact-output boundary result; it cannot infer authority from a planner label. |
| `app/services/reply_scope.py` | Current label allowlists and coarse matter/recipient substantive check. Target validates server-proposed scope against request type, exact output and the exact screening/consent or admission record. |
| `app/research/admission.py`, `app/models/advisory.py` | Existing `AdviceAdmissionDecision` for the legal-research pipeline. The professional runtime adapter that validates its exact request/output/category/validator/pipeline bindings is not built. |
| `app/core/capabilities.py` | `professional.substantive_responses` capability entry. It remains `gated`; capability metadata is not release authority. |
| `app/services/delegation_runtime.py` | `snapshot`, `validate_components`, `decision`, `request_context`, `effective_config`, `budget_check`, `require_reviewer`, `require_thread_reviewer`, `admission_check`, `workflow_step`, `authorize_outbound`, `advance`, `check_capacity`, `reviewer_choice`. The authoring-time use of `validate_components` and `snapshot` is in `professional-agent-builder`. |
| `app/services/delegation_followup.py` | `schedule`, `schedule_review`, `enqueue_due`, `conditions`, `authorize_message`, `process`, `quiet_until`, the fixed template. |
| `app/services/review_service.py` | Lock-free inbox reads and locked ordinary review decisions. It also owns the target held-assessment review adapter, exact assessment/evidence bindings, release-time citation recheck and invalidation; those RDA21 pieces are not built. |
| `app/services/review_receipts.py` | Strict receipt validation for ordinary review steps; target receipt schema includes held-assessment revision and recheck bindings when applicable. |
| `app/services/thread_control.py` | `state`, `require_agent`, `preparation_context`, `handoff`, `exchange_hash`, `context`, `context_for_thread`, `decide`, `_admit`, `_authorize`, `_apply`, `authorise_outbound`, `receipt_valid` for a control step. |
| `app/api/reviews.py` | The routes above and `_private_drafts`. |
| `app/workers/processor.py` | `process` (the professional branch), `_record_outcome_turn`, and the handling of `HumanControlActive` and permission failures. |
| `app/services/worker_failure.py` | `record`: the negative completion. Owned by `durable-runtime`. |
| `frontend/src/components/ProfessionalConsole.tsx`, `HumanConversation.tsx`, `frontend/src/lib/api.ts` | The practice screens and client. |
### Gate order and reason codes
The first four rows and the current backstops describe current code. Target rows 5 to 10 are required before any automatic release can be enabled in a deployment. Current `_in_scope` and `delegation_runtime.decision` perform category/topic checks before complete request/output classification; when the configuration or policy lists practice areas/topics, an empty category therefore blocks even conclusively non-substantive service information. That is a fail-closed implementation gap, not the target rule.
| Step | Condition | Decision | Reason code or failed check |
|---|---|---|---|
| 1 | mode `prohibited` | `decline` | `prohibited` |
| 2 | mode `prepare_only` | `prepare_private` | `mode:prepare_only` |
| 3 | mode `human_required` | `route_to_review` | `mode:human_required` |
| 4 | mode `automatic`, flag off | `route_to_review` | `autonomous_release_disabled`; failed check `activation_flag` |
| 5 target | jurisdiction and other category-independent scope | `route_to_review` if any | `scope_jurisdiction`, `scope_jurisdiction_unknown` and other applicable general-scope failures |
| 6 | triggers | `route_to_review` if any | `escalation:always`, `escalation:keyword:<v>`, `escalation:keyword_any:<v>` |
| 7 | output backstops | `route_to_review` if any | `output_empty`, `output_forbidden_promise`, `output_unresolved_citation` |
| 8 target | exact request/output boundary is unknown or fails | `route_to_review` | `request_boundary`, `output_boundary` |
| 9 target service information | the exact request and output conclusively contain only approved non-substantive service/FAQ information | continue without category admission; an empty category is not a failed check | versioned request/output boundary receipt |
| 9 target substantive | any substantive content, including cited-law explanation or document observation | require a non-empty job category, matching practice-area scope and the current Professional-owner policy for an individual or firm agent | `scope_practice_area`, `scope_practice_area_unknown`, `owner_policy_missing`, `owner_policy_invalid`, `owner_policy_broader_than_category` |
| 10 target service information | service-information-only configuration, all category-independent checks and the conclusive boundary proof pass | `release_automatic`; policy and category may be absent | validated scope `service_information` and boundary receipt |
| 10 target substantive | ACTIVE matching category, `legal-assessment-2`, Professional-owner policy no broader than category and every exact admission binding pass | `release_automatic`; otherwise `route_to_review` | admitted substantive scope, `AdviceAdmissionDecision.id`, or `category_active`, `category_admission`, `category_hash`, `validator_hash`, `pipeline_version` |
When current checks 5 to 7 fail, the decision carries names in `failed_checks`. The target adds stable names from Requirement 5.8 and stores their version/hash bindings in the authority proof.

Human control is a hold, not an automatic path. A screening or consent failure is also a hold/blocked operation, not a client-facing decline; only a committed internal `declined` outcome is mapped to a decline.
### Delegation decision table
| Order | Condition | Mode | Reason |
|---|---|---|---|
| 1 | outside `effective_at` to the earlier of `expires_at` and `review_at` | `prohibited` | `policy_inactive_or_due_for_review` |
| 2 | no rule for the type | `prohibited` | `deny_default` |
| 3 | rule mode `prohibited` | `prohibited` | `explicit_prohibition` |
| 4 | jurisdiction outside policy, or a non-empty category outside policy topics | `prohibited` | `delegation_scope`; category absence does not match this row |
| 4a | category absent and exact boundary is `substantive`, `mixed` or `unknown` | `route_to_review` | Requirements 5.9 and 16.13; no `delegation_scope` prohibition |
| 4b | category absent and both request and exact output are conclusively `non_substantive_service_information` | continue under every other policy and gate check | Requirements 5.10 and 16.14; no category-specific failure |
| 5 | recipient scope `named_agents` and sender not named | `prohibited` | `recipient_not_named` |
| 6 | extra fact keys without the `client_fact` data class | `prohibited` | `private_fields_outside_delegation` |
| 7 | a required fact key missing | `prepare_only` | `required_facts_missing` |
| 8 | extra or excluded keys | `prohibited` | `private_fields_outside_delegation` |
| 9 | otherwise | the rule's mode | `rule_matched` |
`effective_config` runs the decision on the original and the current snapshot, takes the stricter mode, and builds an in-memory clone of the configuration. The clone has the stricter mode for this one message type, jurisdictions and practice areas taken from the intersection of the two policies, and no intake questions unless both rules allow `prepare_intake`. If reason 6 or 8 came up, the call raises instead of returning the clone. Requirement 16.4 prohibits a jurisdiction outside policy or a **non-empty** category outside policy topics; it does not classify absence as policy scope exclusion. When the job category is absent, the versioned request/output boundary owns the next decision: `substantive`, `mixed` or `unknown` routes the exact output to review under Requirements 5.9 and 16.13, while a conclusive `non_substantive_service_information` result adds no category-specific failure under Requirements 5.10 and 16.14. Every other policy, scope, escalation, output, screening, consent and activation check still applies. Current `delegation_runtime.decision` performs the broader absent-or-outside topic check before boundary classification, so it is fail-closed but not compliant.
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
| Automatic, service-information path | `result`, purpose derived from validated request type | `automated_under_policy` | `service_information` from server boundary result | `reply_<request id>` |
| Automatic, substantive category-admitted path | `result`, purpose derived from admitted request | `automated_under_policy` | admitted `legal_advice`, `legal_opinion` or `document_review` scope | `reply_<request id>` |
| Approved review | `result`, purpose `lawyer-reviewed response` | `human_reviewed` | chosen at approval | `reviewed_<review id>` |
| Human reply | `result`, purpose `human-authored response` | `human_authored` | chosen at reply | `human_<operation id>` |
| Reminder | `task_update`, purpose `approved enquiry follow-up` | `automated_under_policy` | none | `followup_<id>` |

Current `apply_prepared` implements neither automatic row above: it always uses purpose `service information`, leaves `reply_scope` null and stores no admission/boundary receipt. This must remain unreachable in deployed environments until the corrected gate and activation handoff are implemented.

### P0 scope selection and display
Open question 16 is decided for P0. The server returns the scope choices for the exact loaded review or conversation state; the browser does not decide whether substantive scope is available.

- When the exact Gate authorises the attempted reply and data scope and the current Professional-owner policy covers the substantive category, the console offers the permitted subset of `legal_advice`, `legal_opinion` and `document_review` together with `service_information`, `scheduling` and `intake_question`.
- When the Gate is closed, stale or revoked, the console offers only the three non-substantive values. A stale submit is rechecked server-side and returns the existing typed denial; a previously offered substantive value never survives a changed Gate.
- The server still binds the selected value to the request type, exact output and admission or review record. Displaying a choice grants nothing.
- The professional console and client matter timeline both have labels for all six values. The timeline displays only the server-supplied scope and never infers one from text.

Current `frontend/src/lib/api.ts` exports only the three non-substantive choices and stale `SUBSTANTIVE_UNAVAILABLE` text. `ProfessionalConsole` and `HumanConversation` consume that static list. `MatterTimeline.SCOPE_LABELS` also contains only those three labels. The specification correction is complete: runtime task 15.1 is unblocked and implements the target work for Requirements 14.10, 14.11 and 35.10; runtime task 8.1 supplies server binding; consent task 9.6 owns the client all-six-label timeline regression. The application and frontend tests remain unimplemented.
## Data Models
### HumanReview (`human_reviews`)
Current ordinary-review fields are `task_id`, `thread_id`, `originating_message_id` (unique), `originating_payload_hash`, `configuration_id`, `configuration_hash`, `input_hash`, `scope_jurisdiction`, `scope_category`, `reviewer_agent_id`, `content_hash`, `draft_content`, `recipient_agent_id`, `state`, `decided_by_user_id`, `sent_message_id`.

The target RDA21 review adds a typed basis that references `LegalAssessmentRevision.id` and content hash, selected reading ids/hashes, cited unit ids/versions, coverage/currentness result, exact client-bound text/hash and the category/designated-judgment reviewer-scope requirement. It does not copy evidence into a second authority contract. Current `HumanReview` has no assessment fields and no relation to `LegalAssessmentRevision`.
### ProfessionalThreadControl (`professional_thread_controls`)
One row per thread: `thread_id` (key), `review_id`, `controller_user_id`, `mode` (`human` or `agent`), `revision`, `handoff_summary`, `summary_hash`, `handoff_exchange_hash`.
### ThreadControlOperation (`thread_control_operations`)
Unique on (thread, client operation id), on the task and on the step commit. Fields: `review_id`, `actor_user_id`, `task_id`, `originating_message_id`, `client_operation_id`, `action`, `expected_revision`, `exchange_hash`, `input_text`, `reply_scope`, `intent_hash`, `result_message_id`, `step_commit_id`.
### DelegationExecution, DelegationFollowup, DelegationGuard
- `delegation_executions`: unique on (thread, root task). Fields: `agent_id`, `config_id`, `policy_id`, `snapshot_hash`, `state` (`active`, `completed`, `stopped`), `cursor` (`at:<step>` or `after:<step>`), `deadline`.
- `delegation_followups`: unique on (execution, origin message, ordinal). Fields: `kind` (`reminder` or `review_timeout`), `due_at`, `state` (`scheduled`, `queued`, `dispatching`, `sent`, `stopped`, `expired`), `result_message_id`, `stop_reason`.
- `delegation_guards`: key (agent, UTC day). A row to lock.
### Prepared reply (in memory)
Target `PreparedReply` carries `configuration_id`, `configuration_hash`, `input_hash`, exact `draft`, `model`, `GateDecision`, jurisdiction, nullable category, human-control revision, server-validated reply scope, boundary-validator version/hash/result, and, for substantive release only, the Professional-owner policy id/revision/hash and effective-scope hash plus `AdviceAdmissionDecision.id`, exact request/output/category/validator/pipeline hashes and assessment revision id. A null or blank category makes substantive release ineligible but does not invalidate a conclusively proven non-substantive service-information reply from a service-information-only configuration. A missing policy makes every substantive release ineligible for both individual and firm agents. Commit recomputes all bindings under lock.

Current `PreparedReply` ends at human-control revision and therefore cannot prove either corrected automatic path. `commit_result` hashes the current object under `professional-result-v1`, but its authority proof stores no reply scope, category-admission receipt or boundary-validator binding.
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
| 1 | A prohibited mode is decided before anything else and no timeout, model output, category record or boundary label changes it. | `release_gate.evaluate`; target category adapter can only restrict. |
| 2 | A missing, unknown or malformed mode, trigger, substantive-category predicate or boundary result fails closed to review or prohibition. A missing category is not itself a failed check after the independent validator conclusively proves both the request and output are non-substantive service information. | Current mode/trigger behavior is built; corrected category/boundary behavior is not built. |
| 3 | The gate decision and every category, scope, screening and exact-output binding are recomputed under lock at commit; a mismatch refuses the commit. | Current `validate_prepared`/`evaluate_current` recheck only current gate and coarse screening state. |
| 4 | The draft that commits is the one a settled, bound model receipt produced. | `professional_work.commit_result` (`authorize`) |
| 5 | The text a reviewer approves equals the stored draft by SHA-256, and every binding of the review still holds. | `review_service._approval_gap` |
| 6 | Exact-response review, policy publication, professional sign-off, category activation and client disclosure consent remain separate grants. | Current review/consent separation is partial; sign-off/category integration is not built. |
| 7 | A running task's mode is the stricter of its original and current policy. | `delegation_runtime.effective_config` (`MODE_RANK`) |
| 8 | Silence and a missed deadline never approve. | `delegation_runtime.reviewer_choice`, `delegation_followup.process` (`expire_review`) |
| 9 | While a human holds a thread, no automated reply is prepared or sent. | `thread_control.require_agent`, `authorise_outbound`, `professional_agent.validate_prepared` |
| 10 | One logical reply per request: the client message id is fixed by the route. | `professional_agent.apply_prepared`, `review_service._stage_reply`, `thread_control._apply`; `inbox.stage_message` dedupe |
| 11 | The outcome, the timeline event and the job completion commit together or not at all. | `professional_work.commit_result` (`apply`) |
| 12 | A request has at most one review. | `HumanReview` constraint `uq_review_originating_message` |
| 13 | A control action never enlarges its source task's authority. | `thread_control._authorize` (zero-budget task checks) |
| 14 | Delegation limit checks for one agent and day are serialised. | `delegation_runtime.lock_guard`, called in `request_context` |
| 15 | A protected substantive read, model call or release needs the exact current screening/access decision and consent scope for the attempted action; a two-id summary never authorises it. | Target `screening-and-consultation` handoff. Current `screening_hold` and `reply_scope.require_for` call coarse `substantive_access(matter_id, recipient_agent_id)`. |
| 16 | Automatic release follows exactly one of two proofs. A service-information-only configuration may use a conclusive versioned request/output boundary without a policy or category. Every substantive output, including cited-law explanations and document observations, requires ACTIVE matching-category `legal-assessment-2` admission with exact hashes and the Professional owner's current approved policy no broader than the category. A missing category blocks substantive and unknown-boundary paths. Missing policy blocks every substantive path. The global flag is only a kill switch. | Not built in professional runtime; current `release_gate` can release from flag, scope, triggers and output backstops alone, while its early category scope check also blocks the target missing-category service exception. |
| 17 | Review, private-draft and conversation reads are lock-free and mutation-free; decision paths recheck under locks. | `review_service.inbox_view`, `_private_drafts`, `thread_control.context`, `context_for_thread`; `test_review_reads_lock_free.py`. |
| 18 | A policy private draft is visible only to its selected reviewer while the originating task and mandate still permit access. | `_private_drafts` calls `validate_task(..., lock=False, permissions=True)` and `_reviewer(..., lock=False)`. |
| 19 | A held legal assessment can leave `lawyer_review` only through one exact, scope-qualified review with release-time citation recheck; approval cannot repair evidence. | Required RDA21 adapter; not built. |
| 20 | An expired policy, a missing rule or an unknown request type is prohibited. | `delegation_runtime.decision` |
| 21 | The exact Gate filters substantive scope choices at read time and is rechecked on submit; the console and client timeline can display all six server-defined scope labels. | target scope-options response, `ProfessionalConsole`, `HumanConversation`, `MatterTimeline` | not built; current static lists contain three values |
| 22 | Individual and firm agents use the same Professional-owner policy rule; ownership type cannot remove or broaden the policy requirement for substantive release. | target owner-principal resolver and policy/admission binding | not built |
## Correctness Properties
*A property is a characteristic or behavior that should hold across all valid executions of a system, a formal statement about what the system should do. Properties connect human-readable requirements to machine-verifiable guarantees.*

Hypothesis is the selected Python property-testing library.
### Property 1: Prohibition wins
For any configuration, request and draft where the resolved mode is `prohibited`, the gate decides `decline` whatever the flag, the triggers, the draft or the reason codes.
**Validates: Requirements 4.3, 4.4, 4.7, 11.1**
### Property 2: Automatic release has exactly one complete proof
For any `release_automatic` decision, the mode is `automatic`, the kill switch is on, all category-independent scope, escalation and output-backstop checks pass, and exactly one release proof holds. Either a service-information-only configuration has a conclusive versioned request/output boundary proving approved non-substantive service information, in which case policy and category may be absent, or a current ACTIVE matching-category `AdviceAdmissionDecision` binds the `legal-assessment-2` result and exact request, output, category, validator and producing-pipeline hashes under the Professional owner's current approved policy whose effective scope is no broader than the category. Every substantive output, from an individual or firm agent and including a cited-law explanation or document observation, uses only the second proof; missing policy or category can never satisfy it.
**Validates: Requirements 4.6, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 5.10, 5.11, 5.12, 7.7, 8.1, 8.4, 8.5, 8.7, 8.8, 16.4, 16.13, 16.14**
### Property 3: Malformed or unknown input cannot grant permission
For any malformed action modes or escalation triggers, unknown boundary result or mismatched proof binding, the gate never decides `release_automatic`. An unknown mode becomes `human_required`; a malformed trigger item becomes `always`; and unknown release evidence routes to review. For any non-empty category outside the policy topics, the delegation decision is `prohibited` with `delegation_scope`. For any absent category, policy scope does not itself prohibit: a substantive, mixed or unknown exact boundary routes to review, while a conclusively validated non-substantive service-information request and exact output adds no category-specific failure and still must pass every other check.
**Validates: Requirements 4.1, 4.2, 5.7, 5.9, 5.10, 6.2, 8.7, 16.4, 16.13, 16.14**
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
### Property 11: Separate grants and exact scope
For any reply, professional publication, professional sign-off, category activation, screening, client consent and exact-response review remain distinct records. A substantive read, model call or delivery occurs only when the live screening and consent cover the exact attempted action, recipient, purpose, fact/document package, scope and output; no other grant widens it.
**Validates: Requirements 14.1, 14.5, 14.6, 14.8, 14.9, 18.7**
### Property 12: Atomic outcome
For any committed outcome, the reply or review, the timeline event and the job completion are all stored or none is.
**Validates: Requirements 2.3, 2.5, 9.6, 24.13, 28.9**
### Property 13: Isolation
For any user without `review` on an agent, no review, draft, thread or control state of that agent is returned. A takeover by one firm leaves another firm's thread untouched.
**Validates: Requirements 23.2, 31.9, 33.1, 33.2, 33.3, 33.4, 33.5**
### Property 14: Review reads never mutate or lock for write
For any review inbox, private-draft or conversation read, the operation writes no row and takes no write lock; any later decision rechecks the same authority and freshness conditions under its prescribed locks.
**Validates: Requirements 23.7, 23.8**
### Property 15: Private drafts remain assigned and authorised
For any policy-bearing private draft, only the currently selected reviewer can read it, and losing task or mandate permission removes it from the inbox without approving, rejecting or sending it.
**Validates: Requirements 22.5, 22.6, 23.1, 23.2**
### Property 16: Held legal assessment releases only exact reviewed text
For any legal assessment with outcome `lawyer_review`, no client-bound assessment text is released unless the selected scope-qualified reviewer approves the exact bound text and every assessment, reading, cited-unit, currentness, request, configuration, screening and consent binding still passes at release; approval changes none of the evidence predicates.
**Validates: Requirements 37.1, 37.2, 37.3, 37.4, 37.5, 37.6, 37.7, 37.8, 37.9, 37.10**
### Property 17: Professional-owner policy is mandatory only for substantive release
For any individual-lawyer or firm Professional_Agent, a substantive reply can release only when its current owner-approved Delegation policy exists, is valid and has effective scope no broader than the ACTIVE platform category. For any policy-free configuration, automatic release is possible only when the configuration is service-information-only and both request and exact output conclusively pass the non-substantive boundary validator; adding any substantive capability removes that exception.
**Validates: Requirements 5.5, 5.6, 5.11, 5.12, 14.4, 14.5**
### Property 18: Gate-filtered scope choices and six-label display
For any review or conversation state, when the exact Gate authorises the attempted substantive reply and data scope, the console offers the Gate-permitted subset of `legal_advice`, `legal_opinion` and `document_review` together with `service_information`, `scheduling` and `intake_question`; otherwise it offers only the three non-substantive values. For any accepted server-supplied scope among all six, the professional console and client timeline render the matching label, and a Gate change before submit causes server-side refusal rather than stale permission.
**Validates: Requirements 14.3, 14.4, 14.5, 14.6, 14.8, 14.10, 14.11**
## Evaluation scenarios
A01 to A16 (docs/09 section 9) belong to `roadmap` as evaluation gates. This table lists the ones this feature exercises (A07 to A15), the requirements involved and how they are covered today.
| ID | Scenario | Requirements | Covered today by |
|---|---|---|---|
| A07 | Eligible sourced explanation completes without review and is labelled automated | 4.6, 5.1, 5.5, 5.6, 7.7, 8.3, 8.4, 8.5, 8.7, 8.8, 9.1, 9.9 | Legal-research admission tests prove category predicates for that pipeline, while professional-runtime tests only prove the old flag/scope/backstop path. No end-to-end professional reply binds an `AdviceAdmissionDecision` or a service-information boundary receipt, and deployment rejects the flag. A07 is not satisfied. |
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
| Substantive reply has no current valid Professional-owner policy or its effective scope is broader than category | route exact output to review or refuse approval with typed denial; no release | target release gate and reply-scope binding |
| Policy-free configuration is not exactly Service-information-only, or its boundary result is not conclusive | route to exact review; no release | target versioned boundary validator |
| Reply scope unknown, boundary unknown, or substantive exact screening/consent/admission binding absent | 409 Problem `screening_required` or review routing on worker path | current `ScreeningRequired`; target boundary/admission adapters |
| Reply scope omitted from a syntactically valid body | 422 Problem `reply_scope_required` | application `ReplyScopeRequired` |
| Request field fails Pydantic shape/length/type validation before handler | 422 framework `{"detail": [...]}` | FastAPI/Pydantic; not a Problem |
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
Use example-based unit tests for route-specific outcomes and error shapes; integration/concurrency tests for guarded commits, review decisions, provider receipts and cross-spec handoffs; evaluation scenarios for A07-A15 and RDA21; and one Hypothesis test per correctness property. Each property test runs at least 100 generated examples and carries the comment `Feature: professional-agent-runtime, Property N: <property title>`.

### Existing tests mapped to requirements
`pytest --collect-only` was run on the files named below. I read test names and the helpers they call. I did not run them.
| Requirement | Tests |
|---|---|
| 1 Entry | `test_professional_agent.py::test_expired_verification_stops_execution`; `test_processor.py::test_unpublished_recipient_fails_job_cleanly` |
| 2, 3 Prepare, validate | `test_professional_step_ledger.py` (all, including `test_authority_or_input_change_during_generation_prevents_output[configuration|verification|matter|message|recipient|message_type|expiry]`, `test_failure_after_outputs_rolls_back_every_application_row`, `test_failed_task_guard_cannot_stage_review_or_timeline`) |
| 4 Modes and order | `test_release_gate.py::test_prepare_only_is_a_private_outcome_not_a_review`; `test_professional_agent.py::test_prohibited_mode_never_sends`, `::test_unknown_mode_fails_closed_to_review`, `::test_flag_off_routes_everything_to_review`; `test_professional_step_ledger.py::test_prohibited_result_records_decline_without_inference` |
| 5, 7, 8 Automatic release | Existing professional tests cover only flag, scope, trigger and output-backstop behavior. The current empty-category scope check blocks all automatic paths before classification. `test_advisory_admission.py` covers legal-research admission in isolation. No professional worker/reply test consumes an exact admission receipt or versioned service-information boundary result, and none proves the missing-category exception for conclusively non-substantive service information. |
| 6 Triggers | `test_release_gate.py` malformed and normalised trigger cases; `test_professional_agent.py::test_escalation_trigger_hit_routes_to_review` |
| 9 Outcomes | `test_prepare_private.py::test_prepare_only_is_private_end_to_end`; `test_professional_step_ledger.py::test_review_commits_with_task_job_authority_and_recoverable_progress`; `test_api_network_e2e.py` |
| 14 Scopes and screening | Existing `test_reply_scope.py` and `test_conflict_screening.py` cover fixed labels and coarse matter/recipient access. They do not cover exact attempted-action/data-scope consent or request/output-boundary classification. |
| 15, 16, 19 Delegation | `test_delegation.py::test_current_scope_and_reviewer_authority_cannot_be_widened`, `::test_snapshots_bind_the_owner_and_config_without_activating_a_policy`; `test_advanced_delegation.py::test_actual_worker_respects_the_policy_and_records_a_closed_workflow`, `::test_explicit_prohibition_does_not_need_an_executable_graph_step`, `::test_inspection_reports_enforcement_only_for_the_bound_published_policy`. No test distinguishes a non-empty out-of-policy category under 16.4 from the missing-category review/service split under 16.13 and 16.14. |
| 17 Limits | `test_advanced_delegation.py::test_every_operational_budget_dimension_denies_overruns` (5 cases), `::test_runtime_budgets_cannot_be_bypassed_by_delivery` (3 cases); `test_runtime_budget_stops.py` (usage-budgets) |
| 18 Delegated delivery | `test_advanced_delegation.py::test_advanced_raw_send_cannot_bypass_exact_review`, `::test_exact_assigned_reviewer_can_approve_without_expanding_the_workflow` |
| 20 Reminders | `test_advanced_delegation.py::test_fixed_reminder_is_fenced_budgeted_and_sent_only_once`, `::test_reminders_stop_when_client_authority_or_interest_changes` (3 cases), `::test_quiet_hours_cover_overnight_and_dst_fold` |
| 21 Reviewer routing | `test_advanced_delegation.py::test_assigned_review_approval_and_timeout_never_imply_silent_approval`, `::test_thread_level_control_needs_an_assigned_reviewer_not_just_the_permission` |
| 22, 23 Reviews, inbox | Existing review/API tests plus `test_review_reads_lock_free.py` cover ordinary reviews, lock-free reads and selected-reviewer private drafts. The inbox schema has no held-assessment view. |
| 24, 25 Approve, reject | Existing review, task-control and correction tests cover ordinary exact-text review. They do not recheck legal cited units or assessment bindings. |
| 26 Receipts | `test_review_step_ledger.py::test_exact_approval_records_actor_bindings_and_one_reply_even_after_retry`; `test_step_authority_migration.py`; `test_review_step_migration.py`; `test_thread_control_migration.py`; `test_unreviewed_control_migration.py` |
| 27 to 30 Control | `test_thread_control.py` (19 cases), `test_thread_control_api.py`, `test_thread_control_without_review.py` (5) |
| 31 Lists and context | `test_thread_control_api.py::test_control_api_hides_other_firms_and_attributes_actual_human_reply`; `test_thread_control.py::test_new_permission_does_not_reveal_history_from_a_revoked_request`; `test_thread_control_without_review.py::test_professional_can_discover_and_control_an_unreviewed_conversation` |
| 32 Effect of status changes | `test_processor.py::test_unpublished_recipient_fails_job_cleanly`; `test_professional_agent.py::test_expired_verification_stops_execution`; `test_task_controls.py` (pause, cancel, resume); `test_api_reviews.py` (inbox with revoked, expired, paused, reconsent, configuration changes) |
| 33 Isolation | `test_thread_control.py::test_takeover_does_not_block_a_second_firm_under_the_same_client_task`; `test_conflict_screening.py::test_professional_connections_never_confer_client_access`; `test_api_reviews.py::test_other_pro_cannot_see_inbox` |
| 35 Console | `frontend/tests/review-inbox.test.mjs`, `frontend/tests/human-conversation.test.mjs`; substantive-scope text remains stale. |
| 36 Errors | Current route tests cover several Problem codes; schema-validation tests separately observe FastAPI's detail body. Add an explicit contract test that distinguishes application 422 `reply_scope_required` from Pydantic 422. |
| 37 Held assessment | No test or implementation connects `LegalAssessmentRevision.outcome == "lawyer_review"` to `HumanReview`; RDA21 remains blocked. |
### Coverage gaps to close
- Current `_in_scope` and `delegation_runtime.decision` check an empty category before complete request/output classification. Add a decision-table/property test across Requirements 16.4, 16.13 and 16.14: a non-empty category outside policy topics is `prohibited` with `delegation_scope`; an absent category with a substantive, mixed or unknown exact boundary routes to review; and an absent category with conclusive service/FAQ-only request and exact output gets no category-specific failure while every other policy/gate check still applies. Repeat the three branches through preparation, model admission and guarded commit so the rule cannot drift between layers (Requirements 5.3, 5.6, 5.9 and 5.10).
- No professional worker test proves that a cited-law explanation or client-document observation is substantive and has an ACTIVE matching category plus an exact `AdviceAdmissionDecision`; no such finding may use the service-information path.
- No professional worker test proves a substantive automatic reply from either an individual or firm agent has an active category, `legal-assessment-2`, the Professional owner's current approved policy no broader than the category and an exact `AdviceAdmissionDecision` matching request, output, category, validator and pipeline hashes. Add missing, invalid, expired and broader-policy cases, plus the service-information-only policy-free exception.
- No versioned service-information boundary validator or generated-input test proves that only approved service/FAQ text without legal application, recommendation, review, opinion, strategy or consultation acceptance takes the non-substantive automatic path.
- No activation test proves the global flag acts only as a kill switch while category/version activation receipts control eligibility. Current deployment checks reject the flag everywhere outside development.
- No exact-scope test passes attempted action, purpose, fact keys, file/excerpt ids, package hash/revision and expiry through protected reads, model admission, review approval, human reply and commit; current tests exercise only matter/recipient access.
- No frontend test loads Gate-permitted substantive scope options, removes them after Gate revocation, or renders all six scope labels on both professional and client surfaces. Runtime task 15.1 now covers the decided six-scope conditional UI contract in Requirements 14.10, 14.11 and 35.10. Consent task 9.6 owns the client timeline regression. Neither task has implementation evidence.
- No end-to-end RDA21 test creates a held-assessment review, displays exact findings/citations/coverage/currentness, rechecks cited units, invalidates changed evidence and releases only exact reviewed text with assessment attribution.
- `test_review_reads_lock_free.py` covers the decided lock-free and selected-private-draft behavior; keep it as regression evidence rather than listing those decisions as open.
- No test sends hostile request text through the professional worker path and checks that mode, scope and reviewer do not change.
- No concurrency test for the delegation guard lock (A13) or for two reviewers deciding the same review.
- No test that publishing a broader policy mid-task leaves the task's authority unchanged (A14), only that scope and reviewer authority cannot be widened.
- No test that a rejected, invalidated or timed-out review leaves a client-visible state (the client sees none: Open question 4).
- No frontend test of the Inbox tab counts, the Conversations tab lists or the "Under your control" section.
- No test that a reply scope is tied to its request type (there is no such rule yet).
- No property-based tests for the gate (Properties 1 to 4).
### Correctness properties
The properties are in the top-level "Correctness Properties" section above. Task 12 covers them.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Evidence names current symbols and contracts; corrected requirements and tasks define completion, while current fail-closed shortcuts do not count as implementation.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1 to 1.5, 1.7 | Built | `professional_agent.py:123` `prepare_request`; `professional_service.py` `published_config_for_agent`, `is_verified`, `verification_current`; `processor.py:447` | none |
| 1.6 | Built | `processor.py:394` | none |
| 2.1 to 2.7 | Built | `professional_agent.py:123`, `:262`, `:331`; `professional_work.py:30` to `:143` | none |
| 2.8 | Built | `professional_agent.py:384` `handle_request` | tests only |
| 3.1 to 3.7 | Built | `professional_agent.py:262` to `:328`; `processor.py:415` to `:443` | none |
| 4.1 to 4.8 | Built | `release_gate.py:130` `resolve_mode`, `:274` `evaluate` | none |
| 5.1 | Partial | Current `release_gate.evaluate` requires flag, scope, triggers and output backstops. | It does not require request/output boundary or exact category admission. |
| 5.2, 5.4 | Built | `_in_scope`; job supplies jurisdiction/category | none |
| 5.3 | Partial | `_in_scope` fails a missing or out-of-list category whenever the configuration lists practice areas. | Correct for the substantive category path, but it runs before boundary classification and wrongly blocks the independently validated non-substantive service-information exception. Task 16.1. |
| 5.5, 5.11 | Not built | `AdviceAdmissionDecision` exists in `app.research.admission` for research runs only; no runtime policy/category adapter exists. | No professional runtime check requires the Professional owner's current approved policy for both individual and firm agents, proves its effective scope is no broader than category, or binds it to exact admission. Runtime task 7.2 and legal-research tasks 7.1/7.2 now specify the owner-neutral contract and missing/invalid/expired/overbroad-policy tests; implementation remains outstanding. |
| 5.6, 5.12 | Not built | Prompt instructions and forbidden-pattern checks are not a boundary validator; policy omission is not classified by configuration capability. | Implement a versioned conclusive service-information request/output validator and permit policy-free evaluation only for service-information-only configurations. Task 14.3 plus builder publication enforcement. |
| 5.7 | Partial | Existing gate routes failed current checks to review. | Missing category/boundary checks cannot yet contribute stable failures. |
| 5.8 | Not built | Current failed-check names stop at activation, scope, escalation and output backstops. | Add `request_boundary`, `output_boundary`, `category_active`, `category_admission`, `category_hash`, `validator_hash`, `pipeline_version`. |
| 5.9, 5.10 | Partial | An empty category routes the current legacy automatic mode to review before exact boundary classification; delegation may prohibit it. | This safely blocks substantive release but also blocks the target service-information exception. Reorder or split checks so substantive and unknown-boundary output routes to exact review, while a conclusively validated non-substantive service-information request/output remains eligible without a category. Task 16.1. |
| 6.1 to 6.5 | Built | `release_gate._parse_triggers`, `_escalation_hits` | none |
| 7.1 to 7.6 | Built | `release_gate.output_failures`; ordinary review and human reply call it | none |
| 7.7 | Not built | No versioned boundary validator is invoked on automatic paths. | Requirement 5.6 handoff; prompt-only behavior is insufficient. |
| 8.1, 8.2 | Built | Default flag is off; current gate routes automatic mode to review when off. | none |
| 8.3 | Not built | Deployment validation rejects the release flag in all staging/production configurations and consumes no operational category-transition receipt. | Replace blanket prerelease prohibition with receipt-gated category/version eligibility while retaining the kill switch. Task 7.1. |
| 8.4, 8.5, 8.7, 8.8 | Not built | Professional release has no category activation/admission or service-boundary adapter and stores no exact admission decision. | Implement before any deployed automatic release. |
| 8.6 | Built | No production/recording path turns the flag on. | Release procedure evidence remains `roadmap`/`operations`. |
| 9.1 | Partial | Current automatic path sends exact draft with provenance and stable client id. | It leaves scope null and hardcodes purpose `service information`. |
| 9.2 to 9.8 | Built | Current ordinary review/private/decline/control outcomes and timeline rows | Client-facing reason mapping is owned by `personal-agent`. |
| 9.9 | Not built | Automatic replies have no server-validated scope or admission/boundary binding. | Store `service_information` or admitted substantive scope with exact provenance. |
| 10.1, 10.2, 10.5, 10.6 | Built | `apply_prepared`; `review_service.py:231`; `thread_control.py:503`; `api/network.py:700` `job_status` | none |
| 10.3 | Built | `_SYSTEM` | none |
| 10.4 | Partial | No check that a reply identifies itself | Blocked: Open question 10. |
| 11.1 to 11.5 | Built | `release_gate.py:286`; `delegation_runtime.py:212`; `:437` | The decline has no draft. |
| 11.6 | Not built | Prompt instructions and backstop patterns do not enforce the approved-services boundary. | Implement through Requirements 5.6 and 7.7; Open question 18 is already decided. |
| 11.7 | Partial | `declined` event has no reason | Task 14.1 (Open question 9 is decided). |
| 12.1 to 12.4 | Built | No engagement model exists in the professional code; `delegation_runtime.py:50` `FORBIDDEN`, `:143` to `:153`; `delegation_followup.py:25` | none |
| 13.1 to 13.6 | Built | `professional_agent.py:97` `_request_body`, `:214` `_request_text`, `:409`; `thread_control.py:77` | No test (see gaps). Task 6. |
| 14.1 | Not built | `screening_hold` only checks whether facts exist and then calls a coarse matter/recipient summary gate. | Pass exact attempted action, recipient, purpose, permitted fields, fact keys, file/excerpt ids, package hash/revision and expiry before read/model/commit. Task 19.1. |
| 14.2 | Built | Requests without client facts are not automatically held solely for screening. | The exact output boundary may still require review. |
| 14.3 | Built | `reply_scope` knows all six labels and distinguishes missing from unknown. | none |
| 14.4 | Not built | Current non-substantive labels pass without validating request or exact output content. | Use Requirement 5.6 boundary validator. |
| 14.5 | Not built | `reply_scope.require_for` calls `screening.substantive_access(matter_id, recipient_agent_id)`. | Two identifiers are explicitly non-authoritative; consume the exact decision. |
| 14.6 | Partial | Coarse scope checks run before ordinary decision/commit paths. | Exact data-scope check is absent from protected reads, model admission and every commit. |
| 14.7 | Built | Capability reports `professional.substantive_responses` as gated. | Capability metadata grants nothing. |
| 14.8 | Not built | Reply scope is sender-selected and unrelated to request type or exact output. | Server must bind scope to request/output and admission/review record. Task 8.1. |
| 14.9 | Partial | Screening owns current decisions, but runtime stores no exact receipt reference. | Add exact decision reference to prepared reply, review and authority proof. |
| 14.10, 14.11 | Not built | `REPLY_SCOPES` and `SUBSTANTIVE_UNAVAILABLE` are static and contain only three non-substantive values; no exact-Gate-filtered scope-options response exists. | Open question 16 is decided. Task 15.1 now specifies the exact Gate, conditional substantive choices and all-six-label UI; task 8.1 binds scope server-side. Neither is implemented. |
| 15.1 to 15.13 | Built | `delegation_runtime.py:68` `snapshot`, `:257` `request_context`, `:366` `effective_config` | No mid-task broader-policy test. Task 12. |
| 15.14 | Built (builder) | `delegation_runtime.py:118` to `:121` | Authoring side in `professional-agent-builder`. |
| 16.1 to 16.3, 16.5 to 16.10 | Built | `delegation_runtime.py:212` to `:239`; `model_budget.py:75` | none |
| 16.4 | Partial | `delegation_runtime.decision` prohibits when `topic` is absent or outside `policy.topics`. | The non-empty out-of-policy branch is correct, but absence must bypass this policy-scope prohibition and be decided by Requirements 16.13/16.14. Runtime task 16.1. |
| 16.13 | Partial | The legacy gate usually routes an empty-category automatic request to review, but `delegation_runtime.decision` may prohibit it first and no versioned exact-boundary result controls the outcome. | Implement exact `substantive`, `mixed` and `unknown` routing to review without converting category absence to `delegation_scope`. Runtime tasks 14.3 and 16.1. |
| 16.14 | Not built | No versioned request/exact-output boundary validator can conclusively establish `non_substantive_service_information`; the current policy check blocks an absent topic. | Add no category-specific failure only after the conclusive boundary result, while preserving every other policy and gate check. Runtime tasks 14.3 and 16.1. |
| 16.11 | Built | Professional authority proof stores original/current policy hashes, execution, cursor, deadline and typed gate decision/reasons; it intentionally omits matched rule id and delegation-internal reasons. | This matches the clarified contract; no missing rule-id field is implied. |
| 17.1 to 17.9 | Built | `delegation_runtime.py:442` `budget_check`, `:711` `check_capacity`, `:242` `lock_guard` | No concurrency test. |
| 18.1 to 18.7 | Built | `delegation_runtime.py:629` `authorize_outbound`; `inbox.py:358` to `:372` | none |
| 18.8 | Built | `delegation_runtime.py:639` | none |
| 19.1 to 19.5 | Built | `delegation_runtime.py:615` `workflow_step`, `:688` `advance`; `inbox.py:402` | none |
| 20.1 to 20.8 | Built | `delegation_followup.py:46` to `:315`; `workers/service.py:250` | none |
| 21.1 to 21.9, 21.11, 21.12 | Built | `delegation_runtime.py:542`, `:578`, `:739`; `delegation_followup.py:88`, `:201` to `:236`, `:438` to `:450` | The backup reviewer is not used after a deadline (Open question 8). |
| 21.10 | Not built | `expire_review` writes no timeline event | Blocked: Open question 8. |
| 22.1 to 22.6 | Built for ordinary reviews | `professional_agent.apply_prepared`; `_private_drafts` validates task permission and selected reviewer without locks. | Held-assessment bindings are Requirement 37 and remain unbuilt. |
| 23.1 to 23.8, 23.10 | Built | `api.reviews.review_inbox`, `review_service.inbox_view`; lock-free regression test | none |
| 23.9 | Partial | `ReviewItem` has no request text, recipient name or scope | The reviewer must open the conversation; held-assessment evidence view is also absent. |
| 24.1 to 24.13 | Built | `review_service.py:249` `_decide`, `:369` `approve`; `api/reviews.py:226` | none |
| 24.14 | Blocked | Text cannot be edited | Open question 3. |
| 25.1 to 25.4, 25.6, 25.9, 25.10 | Built | `review_service.py:392` `reject`; `task_service.py:449` to `:457`; `inquiry_service.py:358`; `thread_control.py:490` | none |
| 25.5 | Built (matters) | `inquiry_service.py:340` to `:358` | Executed in `matters-and-memory`. |
| 25.7 | Partial | A stale review stays `pending`, hidden | Blocked: Open question 5. |
| 25.8 | Not built | No event or status for the client | Blocked: Open question 4. |
| 26.1 to 26.9 | Built for current ordinary preparation, review and control operations | `review_receipts`, `thread_control`, `durable_step`; decision values are only `allow`/`deny`, typed gate decisions stay in snapshots, and operation types have distinct records/bindings. | Held-assessment receipt extensions remain part of Requirement 37. |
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
| 35.10 | Requirement corrected / implementation Partial | `api.ts` exports three static values and stale `SUBSTANTIVE_UNAVAILABLE`; Requirement 35.10 now matches Requirements 14.10 and 14.11 by requiring all six labels with substantive choices conditioned on the exact Gate. | Runtime task 15.1 is unblocked and cites the conditional six-scope contract; consent task 9.6 owns the client timeline regression. Application code and tests remain incomplete. |
| 36.1 to 36.5 | Built | `core/problem.py`; `main.py:52`; `api/reviews.py` | none |
| 37.1 to 37.10 | Not built | `legal-research` `reply.py` stores the `lawyer_review` outcome and a `release_decision` hash; nothing in `review_service.py` or `api/reviews.py` reads `LegalAssessmentRevision`. | The review shape is decided in Requirement 37 and Open question 19; implement the RDA21 bridge (`legal-research` task 7.4) and task 18. |

### Specification and plan alignment
- Runtime task 7.2 and legal-research tasks 7.1/7.2 now use "Professional-owner policy" and cover individual and firm agents, missing/invalid/expired/overbroad policy, exact bindings and the service-information-only exception boundary.
- Runtime task 15.1 is unblocked and covers Requirements 14.10, 14.11 and corrected Requirement 35.10. It requests exact-Gate-filtered choices and displays all six labels; consent task 9.6 owns the client timeline regression.
- Runtime tasks 14.3 and 16.1 feed M3. Task 16.1 owns one decision-table and property-test set for Requirements 16.4, 16.13 and 16.14 across delegation decision, preparation, model admission and guarded commit: present-out-of-policy category prohibits; absent category plus substantive/mixed/unknown routes to review; absent category plus conclusive service information adds no category-specific failure. Runtime groups 8 and 19 and task 15.1 feed M4. The roadmap task and machine plan consume the matching builder and consent evidence.

These completed specification and dependency corrections do not change the implementation statuses above. The owner-policy, boundary-validator, exact-Gate, scope-binding and six-scope UI paths remain **Not built** or **Partial** until code and tests provide evidence.
### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.
1. `_generate_scoped_reply` always uses the primary model role. There is no per-agent model choice.
2. A `result` message for a current automatic reply always has purpose `service information`, no reply scope and no boundary/admission receipt, whatever the request type. Because deployment rejects the release flag, this should remain unreachable outside tests/development until corrected.
3. `reply_scope.require_for` treats any of three non-substantive labels as sufficient without checking the request or exact output, and checks substantive access only by matter and recipient. Its module comment describing that as guaranteed behavior is stale relative to Requirements 5 and 14.
4. `ProfessionalReply` has no field for the gate's reason codes, exact validated scope or admission receipt. The job outcome and timeline event cannot carry those bindings.
5. The control operation creates a durable task owned by the client (`source.owner_user_id`) and the personal agent, with every limit at zero. It is a bookkeeping task, not client work.
6. `resume` and `human_reply` check the mode against the published configuration, not the effective one, so a policy's stricter mode does not apply to a human reply except through the reviewer rules.
7. `HumanReview.message_id` is never set. `HumanReview.state` documents `expired`, which nothing writes.
8. A policy-bearing agent whose job has no row in `processing_jobs` for the message resolves jurisdiction and topic from the matter; the worker always has a job, so only unit tests take that branch.
9. `ConversationControlRequest` does not catch `ReviewStateError` on the thread route. No path in `thread_control` raises it.
10. `GET /v1/professional-conversations` lists a thread once the initiator has sent one message, even if the request was never processed or its task has ended.
11. The reminder text is a module constant. It is not read from the policy.
## Differences from the old spec
1. **Vocabulary.** The old spec says "agent card", "AuthorityDecision with allow, prepare, wait, deny" and "human_reviewed_exact". The code has a published configuration, an authority proof with `allow` or `deny`, and the provenance `human_reviewed`. This spec uses the code's words.
2. **Automatic release.** The corrected contract has two paths. Substantive output needs active-category `legal-assessment-2` admission and exact hashes; non-substantive service information needs conclusive request/output boundary validation. The global flag is only a kill switch. Current code has only a global flag, scope, triggers and output backstops, while deployment refuses the flag outside development. That fail-closed state is not evidence that the target gate is implemented.
3. **AI-and-owner identification.** The old R05.3 says the system identifies the AI and its owner "when an agent starts". The code has a prompt instruction and a label the client app renders from server records. Requirement 10 states that and marks the missing code check as Open question 10.
4. **Declining beyond scope.** The old R05.4 says decline or escalate. Corrected Requirement 11 distinguishes a committed prohibition/decline from a screening hold, review wait, blocked operation or internal failure; only the former gets client decline wording.
5. **Reviewer deadline.** Docs/09 and the audit say a backup reviewer is used after a missed deadline. The code refuses every decision after the deadline, and the backup serves only when the primary loses `review`. Requirement 21.3 states the code.
6. **Review content and held assessments.** Ordinary reviews bind exact content, configuration, recipient and preparation hash. Requirement 37 adds the RDA21 handoff for `legal-assessment-2`: assessment revision, readings, cited units, coverage/currentness and exact client-bound text, followed by release-time citation recheck. Current review models implement only the ordinary form; a review approval cannot manufacture or repair evidence.
7. **Hand-back.** The old R14.4 says control returns "and revalidate pending work". The code revalidates the hand-back itself. It does not re-run held work (Open question 6).
8. **Scenario IDs.** Docs/09 lists A07 to A15 as evaluation scenarios. This spec maps them to tests and requirements and leaves the gates to `roadmap`.
9. **Old R18.** The old R18 mixes the consultation workflow with exception handling and measures. This spec keeps R18.3 and R18.4, sends R18.1, R18.2 to `screening-and-consultation`, and R18.5, R18.6 to `roadmap`.
10. **Error shape.** Custom application refusals use `{code, message, retryable, correlation_id}`. Only framework request-schema validation uses `{detail: [...]}`. A missing reply scope is intentionally application validation and therefore a 422 Problem; a Pydantic type/length failure is a framework 422. The two bodies are not interchangeable.
11. **Task status.** The old `tasks.md` leaves tasks 6.3, 6.4, 6.7, 7.3, 7.5, 8.4, 8.7 and 8.8 unchecked even where the code does the work. This spec's `tasks.md` lists only what remains.
12. **Out of scope here.** Agent pause, suspension and revocation as states go to `professional-presence`. The consultation workflow goes to `screening-and-consultation`. Legal agents (R29 to R38) are post-P0.
