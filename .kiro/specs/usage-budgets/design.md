# Design Document
## Overview
This design covers how every model call and every agent message is admitted, reserved and accounted. It states the target contract from `requirements.md` and records implementation evidence observed at repository HEAD `8baa52e`; symbol names are authoritative and source lines are snapshot aids.
The design has five parts:
1. **Model calls.** `TaskModelProvider.complete` (`app/llm/task_provider.py`) wraps every task-bound call. It asks `model_budget.cached_result` whether a saved answer exists, counts the input with the provider, calls `model_budget.reserve`, runs the provider, and then calls `settle`, `release_unexecuted` or `uncertain`. All of this runs in an accounting session that is separate from the session that commits application output.
2. **Limits.** A reservation must fit the task chain (`max_tokens`, `max_cost_usd_nanos`, `max_model_calls`), a daily call count, and the daily allowance rows for each scope (`platform`, `user:<id>`, `organisation:<id>`). An owner policy can lower the user and organisation scopes. The effective limit is always the lowest.
3. **Messages.** `inbox.stage_message` calls `message_budget.begin` and `allocate`, then `record`. The message, its receipt, its admission evidence and its scope rows commit together. A refusal rolls everything back, then `latch_failure` commits only restrictive bookkeeping and, for a personal agent, a budget wait.
4. **Operator accounting.** `model_reconciliation`, `model_usage_dispute`, `model_allocation` and `model_accounting_repair` fix what the automatic path cannot prove. Each decision is append-only and bound to outside evidence. None refunds, guesses a scope, releases an answer or restarts work.
5. **Reporting.** Owner endpoints show a limit and today's use. Operator endpoints show receipt metadata. `app/core/capabilities.py` shows rate state and configured daily limits.
This subsystem has no dedicated owner-approved decision record in docs/06. D39 decides provider regions and rate ceilings only; D50 decides package ownership and leaves the accounting policy questions open. Open question 1 remains unresolved and this design does not turn current code into owner approval.

This design owns platform and owner resource accounting only. `consent-and-agent-network` and `durable-runtime` set task/mandate limits and task states; `professional-agent-runtime` sets delegation-policy limits; `operations` owns deployed rate refresh, the common evidence format and operator action records; the roadmap owns release gates; the drafted, unscheduled `legal-agents` spec owns the post-P0 R33 and R37.4 legal-agent budgets (D51). A budget admission never grants task authority, disclosure, legal release or payment authority.
## Architecture
### Receipt states
```mermaid
stateDiagram-v2
    [*] --> reserved: reserve (counted input + output cap at rate ceilings)
    reserved --> settled: settle (valid usage within reservation)
    reserved --> exceeded: settle (usage above reservation) / expire task tree
    reserved --> uncertain: unknown outcome, bad usage, failed settle, bad counters
    reserved --> no_execution: definitive pre-inference rejection (release)
    uncertain --> reconciled: operator resolve
    uncertain --> settled: late valid answer
    reconciled --> usage_disputed: late usage disagrees
    usage_disputed --> reconciled: operator dispute decision
    no_execution --> [*]
    settled --> [*]
    exceeded --> [*]
```
`no_execution` is a code state (`NO_EXECUTION` in `model_budget.py`). The column comment on `ModelCall.state` in `app/models/durable.py` does not list it.
### Sequence: one model call
```mermaid
sequenceDiagram
    autonumber
    participant W as Worker (job, lease)
    participant TP as TaskModelProvider
    participant MB as model_budget (accounting session)
    participant DB as Cloud SQL
    participant L as LiteLLM provider adapter
    participant V as Vertex AI global / Bedrock EU profile
    W->>TP: complete(messages)
    TP->>MB: cached_result(job, lease, call_key, input_hash)
    MB->>DB: lock chain, job; check lease and binding
    alt settled receipt with same input
        MB-->>TP: saved answer (admission and hash checked)
    else new call
        MB->>DB: preflight (task caps, rates), lock scopes, owner limits, gap, daily calls; commit
        TP->>L: exact provider token count through configured LiteLLM route (no lock held)
        TP->>MB: reserve(plan)
        MB->>DB: lock chain, job, scope rows; narrow output cap
        MB->>DB: conditional guard UPDATE; insert receipt, links, owner-policy snapshots, admission; commit
        TP->>L: complete(max_output = narrowed cap) (no lock held)
        L->>V: provider-routed request
        alt answer
            TP->>MB: settle (shielded)
            MB->>DB: lock chain, receipt, original rows; release hold; add usage; commit
        else definitive rejection
            TP->>MB: release_unexecuted (shielded)
            MB->>DB: subtract hold; state = no_execution; commit
        else unknown
            TP->>MB: uncertain (shielded)
            MB->>DB: state = uncertain; hold stays; commit
        end
    end
```

### Model-call boundary
Business services receive a `TaskModelProvider`, never a provider SDK or an unrestricted `ModelProvider`. `TaskModelProvider` owns call identity, cache eligibility, accounting session, reservation and settlement. Its only production delegate is `LiteLLMProvider`; that module is the only application module that imports LiteLLM and it routes by configured model strings. Vertex calls use `vertex_ai/gemini-3.8-flash` at `global`. Bulk and fallback calls use `bedrock/eu.anthropic.claude-haiku-5-5` and `bedrock/eu.anthropic.claude-sonnet-5-5` through AWS `eu-north-1`. There is no direct business-logic path to Vertex, Bedrock or their SDKs.

Current code satisfies the shape but not the selected Vertex default: `Settings.vertex_location` is still `europe-west1`, while D39 and operations Requirement 3 require `global`. Rate admission must reject a record whose location does not equal the configured provider location, and deployment must reject the wrong configured location for the primary model.
### Sequence: one message
```mermaid
sequenceDiagram
    autonumber
    participant S as stage_message
    participant MB as message_budget
    participant DB as Cloud SQL
    S->>MB: begin(sender, personal task)
    MB->>DB: lock task chain; read sender, organisation (shared); guard row; conditional guard UPDATE
    S->>S: task and mandate charges, outbound authorisation
    S->>MB: allocate(context)
    MB->>DB: epoch; scope advisory lock (shared); allowance rows FOR UPDATE; gap checks; counts; policies
    MB->>DB: final guard UPDATE (sender, revision, day, deadline)
    S->>DB: insert message, inbox receipt
    S->>MB: record(message, allocation)
    MB->>DB: insert admission and one scope row per scope
    S->>DB: commit (or roll back everything)
    Note over S,MB: On refusal: rollback, then latch_failure commits allowance row, epoch and, for a personal agent, a budget wait
```
### Lock order
Model reservation, in this order:
1. The task chain, root first (`task_service.validate_task(lock=True)`).
2. The job row (`ProcessingJob`, `FOR UPDATE`).
3. The recipient agent and organisation rows (`FOR SHARE`, inside `_scope_limits`).
4. Owner-policy advisory locks, shared (`budget_policy.lock_scopes`).
5. Allowance rows, `FOR UPDATE`, in sorted scope-key order (`model_allowance.lock_current`). `platform` sorts first among the scopes.
Settlement and release: the task chain, then the receipt, then the original allowance rows (`lock_original`).
Owner policy write: the policy advisory lock in exclusive mode, so it waits for admitted reservations.
Message admission: the personal task chain, the sender row (`FOR SHARE`), the owner organisation (`FOR SHARE`), the sender guard row, the message advisory lock (shared), the message allowance rows in sorted order.
No lock crosses a provider call. The accounting session commits before `plan_completion` and before `provider.complete`.
Caveats, not fully verified:
- `_cached_result` takes lock 5, then runs the gap scan, the owner policy read and the daily count while it holds it, then commits. `_reserve` takes lock 5 again and repeats the gap scan and the policy read. So the `platform` row is taken twice per call and held while those reads run.
- A message holds the `platform` message row until the whole send transaction commits. That transaction includes delegation authorisation, receipt writes and the timeline turn.
## Components and Interfaces
### Endpoints
Errors use the problem shape from `app/core/problem.py`. `Problem` is an `HTTPException` whose `detail` is `{code, message, retryable, correlation_id}`. The handler in `app/main.py` returns that `detail` as the body, so the JSON is flat: `{"code", "message", "retryable", "correlation_id"}`. The HTTP status is the response status, and the body has no `status` or `detail` field. Request-validation failures (HTTP 422) use FastAPI's default body and not this shape.
Owner endpoints (signed-in user; the organisation form needs `manage_budget`):
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `GET /v1/model-budget` | none | `{scope_key, revision, policy, platform_ceiling, today{…}, cost_basis, model_call_basis, grants_execution}` | 404 `not_found`; 409 `model_budget_policy` |
| `PUT /v1/model-budget` | `client_operation_id`, `expected_revision`, `max_tokens`, `max_cost_usd_nanos`, `max_model_calls?` (strict ints; no extra fields) | `{saved_policy, current}` | 404; 409 `model_budget_policy` (stale revision, over the platform ceiling, changed replay); 422 |
| `GET /v1/model-budget/versions` | query `after_revision`, `limit` (1 to 100) | `{versions[], next_after_revision}` | 404; 409 |
| `GET/PUT /v1/organisations/{id}/model-budget`, `GET …/versions` | same as above | same | 404 when not an active member with `manage_budget` |
| `GET /v1/message-budget` | none | `{scope_key, revision, policy, platform_ceiling, today{max_messages, messages_admitted, messages_available}, enforcement_started_at, accounting_state, coverage, grants_execution}` | 404; 409 `message_budget_policy` |
| `PUT /v1/message-budget` | `client_operation_id`, `expected_revision`, `max_messages` | `{saved_policy, current}` | 404; 409 `message_budget_policy`; 422 |
| `GET /v1/message-budget/versions` and the organisation forms | as for the model budget | same | same |
| `POST /v1/agent-tasks/{id}/resume` | none | `TaskResponse` | 404; 409 `task_state`, `task_limit`; 429 `message_budget` (`retryable` true) |
| `POST /v1/agent-network/messages` | see `consent-and-agent-network` | 202 | 429 `message_budget` (`retryable` true) |
Operator endpoints (`/v1/operator/model-usage`, `Principal.is_operator`; any other caller gets 404 `not_found`):
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `GET /v1/operator/model-usage` | query `limit` (1 to 100), `after_id` | `{receipts[], next_after_id}` for receipts that are `reserved`, `uncertain`, `usage_disputed` or not `bound` | 404 |
| `GET …/{call_id}` | none | receipt metadata, `snapshot` hash, worker state, resolution | 404 |
| `POST …/{call_id}/resolve` | `expected_snapshot`, `outcome` (`reported_usage`, `no_execution`, `retain_ceiling`), `evidence_reference`, `evidence_sha256`, `input_tokens?`, `output_tokens?` | resolution metadata | 404; 409 `usage_state` |
| `GET …/{call_id}/observations` | `limit`, `after_id` | `{observations[], next_after_id}` | 404 |
| `GET/POST …/{call_id}/allocation` | POST: `expected_snapshot`, `evidence_reference`, `evidence_sha256`, `historical_professional_scope?` | inspection / reconstruction record | 404; 409 `usage_allocation_state` |
| `POST …/{call_id}/repair-preview` | `original_scopes` (2 or 3 distinct scope keys) | preview with snapshot hash | 404; 409 `accounting_repair_state` |
| `POST …/{call_id}/repair` | preview fields plus `client_operation_id`, `expected_snapshot`, `evidence_reference`, `evidence_sha256` | repair record | 404; 409 `accounting_repair_state` |
| `GET …/{call_id}/repairs` | `limit`, `after_id` | `{repairs[], next_after_id}` | 404 |
| `GET/POST …/{call_id}/dispute` | POST: `client_operation_id`, `expected_snapshot`, `evidence_reference`, `evidence_sha256`, `outcome` (`reported_usage`, `retain_ceiling`), tokens when reported | `{decision, current_state, allocation_state}` | 404; 409 `usage_dispute_state` |
| `GET …/{call_id}/dispute-history` | `limit`, `after_revision` | `{decisions[], next_after_revision}` | 404 |
All these routes are mounted unconditionally today (`app/main.py` includes `model_usage.router`, `model_budget.router` and `message_budget.router`). Requirement 14 and Requirement 21.14 need flags; see "Current state and gaps".
### Services
| Service | Responsibility |
|---|---|
| `app/llm/task_provider.py` (`TaskModelProvider.complete`) | Sole task-bound model-call entry for business logic. Builds call identity and input hash, reserves first, delegates only to the configured `LiteLLMProvider`, and settles/releases/holds usage. |
| `app/llm/litellm_provider.py` (`plan_completion`, `complete`) | Sole production LiteLLM adapter. Performs exact provider counting through the configured LiteLLM provider integration and routes Vertex `global` or EU Bedrock `eu-north-1`; never grants task or legal authority. |
| `app/llm/failure.py` (`no_execution_code`, `transient`) | Classifies a provider error as definitive pre-execution, transient (token counting only) or unknown. |
| `app/services/model_budget.py` | `cached_result`, `reserve`, `settle`, `release_unexecuted`, `uncertain`. The authority check `_authority`. |
| `app/services/model_admission.py` | `guard` (the conditional UPDATE), `record` (immutable admission evidence), `validate`, `clean`. |
| `app/services/model_allowance.py` | `lock_current`, `lock_original`, `legacy_gap`, `preflight_error`, `narrow_output`, `scope_hash`. |
| `app/services/model_call_limits.py` | `task_cap`, `task_count`, `check_tasks`, `daily_counts`, `check_daily`. |
| `app/services/budget_policy.py` | Owner model policy: `owner_authority`, `save`, `inspect`, `history`, `effective_limits`, `bind_call`, `lock_scopes`, `platform_limit`. |
| `app/services/message_budget.py` | Message policy (`save`, `inspect`, `history`) and admission (`begin`, `guard`, `allocate`, `record`, `latch_failure`, `unallocated_gap`, `unadmitted_today`, `verify_receipt`). |
| `app/services/task_budget_wait.py` | `stage_wait`, `stop_guard`, `validate_wait`, `resume_capacity`, `record_resume`. |
| `app/services/model_reconciliation.py` | `pending`, `inspect`, `resolve`, `record_late_usage`, `observations`. |
| `app/services/model_usage_dispute.py` | `inspect`, `review`, `history`, `baseline`. |
| `app/services/model_allocation.py` | `inspect`, `reconstruct`. |
| `app/services/model_accounting_repair.py` | `preview`, `repair`, `history`, `assert_balances`. |
| `app/api/model_budget.py`, `app/api/message_budget.py`, `app/api/model_usage.py` | HTTP mapping for the endpoints above. |
| `app/core/capabilities.py` | Rate state under `models.task_budget`; daily limits under `limits.model_daily` and `limits.message_daily`. |
| `app/core/deployment.py` | Refuses a staging or production start without current regional rates for the three model roles. |
Rate records live in `backend/config/model-budget-rates.eu.json` (and a local Gemini variant). They are set through the `MODEL_BUDGET_RATES` environment value in the Cloud Run service files.
## Data Models
### ModelCall (`model_calls`)
The receipt. Unique on (`job_id`, `lease_token`, `call_key`). Fields: `task_id`, `job_id`, `lease_token`, `call_key`, `input_hash`, `model`, `location`, `count_source`, `counted_input_tokens`, `max_output_tokens`, both rate ceilings, `rate_source`, `rate_expires_at`, `reserved_tokens`, `reserved_cost_usd_nanos`, `state`, `actual_input_tokens`, `actual_output_tokens`, `accounted_tokens`, `accounted_cost_usd_nanos`, `usage_source`, `finish_reason`, `result_text`, `result_hash`, `error_code`, `allowance_status`, `allowance_scope_hash`. Two partial indexes cover receipts whose `allowance_status` is not `bound`.
### ModelAdmission (`model_admissions`)
One row per receipt: a JSON snapshot (schema `model-admission-v1`, decision `allow`, permitted effects, `grants_legal_release` false) and its hash.
### ModelAllowance (`model_allowances`) and ModelCallAllowance (`model_call_allowances`)
One allowance row per (`scope_key`, `period_start`): `max_tokens`, `max_cost_usd_nanos`, `max_model_calls`, and the counters `tokens_used`, `tokens_reserved`, `cost_accounted_usd_nanos`, `cost_reserved_usd_nanos`. A call link is a (`call_id`, `allowance_id`) pair. The daily call count is the number of links on a row.
### Owner policy
`model_budget_policies` (one row per scope: `scope_key`, owner, `revision`), `model_budget_policy_versions` (one row per revision: limits, actor, `client_operation_id`, `request_hash`, authority and policy snapshots and hashes) and `model_call_budget_policies` (the effective limit bound to each call at admission, with a snapshot and hash).
### Operator records
`model_usage_resolutions` (one per receipt), `model_usage_observations` (unique per call and observation hash), `model_usage_dispute_decisions` (numbered per call), `model_allocation_reconstructions` (one per call) and `model_accounting_repairs` (unique per call and `client_operation_id`). Each holds an `evidence_reference`, `evidence_sha256`, request hash and, where applicable, before/after snapshots with hashes. These pointers attest the accounting decision only. `operations` owns the external evidence-file format and operator action record; the roadmap owns release-gate evidence. Neither can turn an accounting repair into authority or legal release.
### Task counters used here
`DurableTask` carries `max_tokens`, `max_cost_usd_nanos`, `max_model_calls`, `tokens_used`, `tokens_reserved`, `cost_accounted_usd_nanos`, `cost_reserved_usd_nanos`, `budget_wait_id`. Their meaning is defined by `durable-runtime`. This feature changes the counters only through the reservation, settlement, release and operator paths.
### Message budget (`app/models/message_budget.py`)
`message_allowances` (scope and day, `max_messages`), `message_admissions` (one per message, with a snapshot and hash), `message_admission_scopes` (one per scope charged), `message_budget_policies` and `message_budget_versions` (as for the model policy), `message_sender_guards` (one per sending agent), `message_budget_epochs` (the enforcement start) and `message_budget_legacy_messages` (messages that existed before enforcement). `task_budget_waits` and `task_budget_resumes` hold the stop and resume evidence.
### Config (`app/core/config.py`)
- Task defaults: `task_default_max_tokens` (200000), `task_default_max_model_calls` (100), `task_default_max_cost_usd_nanos` (1000000000), `task_max_output_tokens` (1536), `builder_max_output_tokens` (4096).
- Model daily ceilings: platform (10,000,000 tokens, 10,000 calls, 50,000,000,000 nanos), user (2,000,000; 2,000; 10,000,000,000) and organisation (5,000,000; 5,000; 25,000,000,000).
- Message daily ceilings: platform 10,000, user 200, organisation 1,000.
- Model routes: primary `vertex_ai/gemini-3.8-flash` at selected location `global`; bulk/fallback `bedrock/eu.anthropic.*` through `eu-north-1`. Current code has the correct model strings and AWS default but an incorrect `vertex_location="europe-west1"` default.
- `model_budget_rates`: a map from exact model ID to a rate record; an absent, expired or wrong-location record blocks execution.
## Key invariants
Each invariant points to the code that holds it.
1. **No call without an unexpired rate.** `plan_completion` (`litellm_provider.py:71`) refuses a missing, expired or wrong-region rate. `_reserve` (`model_budget.py:218`) refuses an expired `rate_expires_at`. `model_admission.guard` re-checks the rate at the database clock.
2. **Reserve before the provider.** `TaskModelProvider.complete` calls `reserve` and returns only after it commits, and only then calls `provider.complete`.
3. **A reservation is the worst case.** `CompletionPlan.reserved_tokens` and `reserved_cost_usd_nanos` (`app/llm/base.py`) are counted input plus the output cap, and their cost at the ceilings. `narrow_output` and `_reserve` shrink the cap to the remaining balances.
4. **Accounting survives rollback.** `reserve`, `settle`, `release_unexecuted` and `uncertain` run in the provider's own session and commit themselves. `model_admission.clean` refuses a session with unrelated edits.
5. **Admission is one conditional write.** `model_admission.guard` (`:41`) is a single `UPDATE … RETURNING` that checks lease, fence, revision, deadline, rate and UTC day. `record` (`:203`) writes the evidence in the same transaction as the receipt.
6. **One receipt per job, lease and key.** Unique constraint `uq_model_call`; `_reserve` raises "already reserved"; `_cached_result` refuses a changed input hash.
7. **Unknown stays held.** `uncertain` (`model_budget.py:338`) changes only a `reserved` receipt and never touches balances. `TaskModelProvider.complete` sends every non-definitive failure and every failed settlement there.
8. **A release is proven.** `release_unexecuted` (`:358`) needs a `reserved` receipt, provable original rows and counters at least equal to the hold. It otherwise turns the receipt `uncertain`.
9. **A late answer cannot free holds twice.** `settle` (`:398`) raises for `no_execution` and any other closed state.
10. **Settlement uses the original rows and day.** `lock_original` (`model_allowance.py:301`) returns only rows linked to the receipt, checks their hash, and refuses a missing or changed link.
11. **Limits only narrow.** `lock_current` takes `min(row, configured)`; `effective_limits` takes the owner policy's `min`; `budget_policy.save` refuses a value above `platform_limit`.
12. **Counts come from receipts.** `task_count` counts all `ModelCall` rows in the task subtree. `daily_counts` counts `ModelCallAllowance` rows. Neither deletes or refunds.
13. **A gap blocks only its own chain.** `legacy_gap` (`model_allowance.py:210`) returns `blocked_task_id` only for the caller's root. `unallocated_gap` (`message_budget.py:630`) filters by the sender's owner.
14. **Message admission is atomic.** `record` writes the admission and scope rows after the message and receipt, inside the caller's transaction. A refusal calls `latch_failure` after a rollback.
15. **Cancel is exempt and minimal.** `message_budget.record` refuses a missing allocation unless the message is a bare cancel.
16. **A budget wait is fenced.** `stage_wait` uses `stop_guard`, a fenced `UPDATE … RETURNING`. `record_resume` re-checks owner, agent, revision, day and deadline at the database clock.
17. **No operator action refunds.** `resolve`, `record_late_usage`, `review`, `reconstruct` and `repair` only add usage or minimum balances. `repair` writes `setattr` values taken from a preview built by `_floor`, which never lowers a balance.
18. **No operator action releases an answer.** `resolve`, `review`, `reconstruct` and `repair` clear or never set `result_text`, and fail the job with a "no answer released" reason.
19. **No direct provider path.** Business services use `TaskModelProvider`; only `LiteLLMProvider` imports and calls LiteLLM. Provider/model/location values come from settings and rates must match them.
20. **Evidence does not cross ownership boundaries.** Accounting records bind outside evidence by reference and hash; `operations` owns its file format and action audit, while the roadmap owns release gates. None grants execution or legal release.
21. **P0 accounting is distinct from backlog budgets.** This feature enforces task, aggregate and owner allowances in P0. R33 work-order and R37.4 staged bulk-review budgets are owned by the drafted, unscheduled `legal-agents` spec (its Requirements 5 and 9.4) and add no current grant.
## Correctness Properties
### Property 1: Reservation covers the worst case
For every admitted call, the task chain and every allowance row hold at least `counted input + output cap` tokens and the matching cost until the call ends. No call runs without a committed receipt.
**Validates: Requirements 2.4, 2.7, 2.8, 2.9, 10.12**
### Property 2: Rate gate
For any call, admission succeeds only when an exact-model rate record exists, matches the configured provider location and remains unexpired at the database clock.
**Validates: Requirements 1.1, 1.3, 1.4, 1.5, 1.6**
### Property 3: Accounting is durable
For any committed receipt, an application rollback, caller cancellation or lease loss preserves it, and no hold is lowered except by settlement, a proven release or an append-only operator decision.
**Validates: Requirements 3.1, 3.9, 7.1, 7.3, 7.6**
### Property 4: Unique call identity
For any (job, lease, key) there is at most one receipt. A saved answer is returned without a new reservation or a new daily count. A changed input under the same key is refused.
**Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.9**
### Property 5: Unknown is not free
For any call that may have run, the whole reservation remains held and the key is never repeated automatically; only a proven pre-inference rejection returns capacity.
**Validates: Requirements 4.7, 7.1, 7.2, 7.5, 8.1, 8.3, 8.4**
### Property 6: Settlement uses the original scope
For any settled usage, the system charges it once to the allowance rows and UTC day bound at admission, regardless of later owner, day or policy changes, and no counter becomes negative.
**Validates: Requirements 6.3, 6.4, 6.7, 6.8, 10.11**
### Property 7: Limits only narrow
For any task, allowance and owner-policy combination, the effective limit is no higher than each applicable ceiling, and a later policy expansion never enlarges a task or frozen ceiling.
**Validates: Requirements 9.9, 10.5, 13.3, 13.8, 13.12, 24.1, 24.6**
### Property 8: Counts are never refunded
For any task tree and UTC allowance day, per-task and per-day call counts equal the applicable receipt and link counts, and releasing or resolving a call never lowers them.
**Validates: Requirements 9.1, 9.2, 9.3, 9.4, 9.5**
### Property 9: Aggregate races have one winner
For any two concurrent admissions competing for the final slot, token or cost unit of a task or scope, at most one succeeds. The rule holds for models and messages.
**Validates: Requirements 10.12, 15.4, 15.5**
### Property 10: A gap is local
For any unresolved or disputed call, only its own root task chain is stopped; for any unadmitted message, only its own owner is stopped.
**Validates: Requirements 12.2, 12.3, 12.4, 12.6, 12.7**
### Property 11: Message admission is all or nothing
For any staged message, the message exists if and only if its admission evidence and scope rows exist; a refused message leaves none of them, and a replay creates no additional charge.
**Validates: Requirements 15.5, 15.6, 15.7, 17.3**
### Property 12: Budget waits end only by the owner
For any task stopped by a message budget, it remains stopped until its owner resumes it through the owner-scoped route with current capacity, and the resume adds no grant.
**Validates: Requirements 18.1, 18.8, 18.9, 18.10, 18.11**
### Property 13: Operator decisions are append-only and never release
For any operator accounting command, one immutable record is saved for an exact request and cannot be replaced; no such command refunds usage, changes a task limit, clears a dispute without a decision, releases an answer or restarts a job.
**Validates: Requirements 19.10, 19.12, 20.8, 20.9, 21.7, 21.11**
### Property 14: Policy is not authority
For any owner policy, admission, resume or repair record, the record grants no execution, task authority, payment or disclosure, and its saved snapshot states `grants_execution` false.
**Validates: Requirements 3.8, 13.10, 15.14, 18.10, 24.5**
### Property 15: Every model call is task-bound and routed through LiteLLM
For any research, professional, builder or private-conversation model call, provider execution occurs only after a live task, job, lease and reservation are proven through `TaskModelProvider`, and the production provider boundary is LiteLLM with the configured model and location.
**Validates: Requirements 22.1, 22.2, 22.3, 22.4, 22.5, 22.6, 22.7**
## Error Handling
| Situation | Result |
|---|---|
| No rate record, expired rate, or rate/configured-location mismatch | `ModelBudgetUnavailable`; no provider call. Deployment must also reject Vertex anywhere except `global` for the selected primary model and Bedrock anywhere except `eu-north-1`. |
| Token counter throttled or unreachable | `ModelBudgetBusy(retryable=True)`; the worker returns the job to the queue without using an attempt. |
| Outstanding reservations hold the rest | `ModelBudgetBusy`; not retryable by itself unless `retryable` is set (UTC day change sets it). |
| Task token or cost limit cannot hold the smallest call | `TaskLimitError`; the worker rolls back and calls `task_svc.stop_for_limit` (`durable-runtime`). |
| Task call cap reached | `TaskLimitError` with dimension `model_calls`. |
| Daily allowance spent | `ModelBudgetUnavailable` with a UTC reset time. |
| Lease, fence or admission guard lost | `ModelLeaseError` (from `AdmissionGuardError`); the worker treats it as a stale lease and does not retry in place. |
| Provider definitive rejection | Receipt `no_execution`; the error propagates and the job retries up to `MAX_ATTEMPTS`. |
| Provider unknown outcome | Receipt `uncertain`; the error propagates; the job fails and waits for an operator. |
| Usage missing or invalid | Receipt `uncertain` (`usage_unavailable`); `ModelBudgetUnavailable`. |
| Usage above reservation | Receipt `exceeded`; the task tree expires; `TaskStateError`. |
| Counters or links inconsistent | Receipt `uncertain`; nothing released; operator repair needed. |
| Finish reason not `stop` | Usage kept; `ModelBudgetUnavailable("model did not finish normally; usage and draft retained")`. |
| Message quota reached (send or resume) | 429 `message_budget`, `retryable` true; for a personal agent with a chain, a budget wait. |
| Message quota reached (review approval, human reply) | `MessageBudgetUnavailable` is a `TaskStateError`, so the API answers 409 `task_state` or `conversation_control`. |
| Owner policy: stale revision, over ceiling, changed replay | 409 `model_budget_policy` or `message_budget_policy`. |
| Owner policy: no access | 404 `not_found`. |
| Operator route, caller not an operator | 404 `not_found`. |
| Operator decision on a changed record | 409 `usage_state`, `usage_allocation_state`, `accounting_repair_state` or `usage_dispute_state`. |
| Validation error on a body | 422 with FastAPI's default body (not a Problem). |
## Testing Strategy
### Existing tests mapped to requirements
All files are in `backend/tests/`.
| File | Covers |
|---|---|
| `test_model_budget.py` | Reservation survives rollback; shared parent reservations; settled result reuse; token and cost limits; unknown outcome; missing usage; overrun; capped output; structured retries; cancellation; output narrowing; revoked permission; late settle after release. Req 2, 3, 4, 5, 6, 7, 8.6. |
| `test_model_admission.py` | Exact admission; rate offset round trip; conditional guard for each fence; time boundaries after a wait; write failure rolls back; no unrelated edits; bad admission withholds output; missing admission; tampered owner snapshot. Req 1.5, 3, 4.4. |
| `test_model_allowance.py` | Race for the platform allowance; shared allowance across matters and recipients; organisation share; daily exhaustion waits; uncertain holds shared cost; settlement keeps original day; allocation independent of current owner; lowered limits not raised by a stale worker; broken allocation; idempotent settlement; one account two roles; cache replay. Req 10, 12.4. |
| `test_model_call_limits.py` | Preview hash and call limits; child cannot enlarge; zero call limit; exhausted calls still reuse results; siblings share count; concurrent distinct tasks; owner call policy; organisation call limit; stale worker cannot raise ceiling; zero ceilings; no-execution resolution does not refund; v1 policy replay. Req 5, 9, 24. |
| `test_call_limit_migration.py` | Migration does not invent counts. Req 9.4. |
| `test_owner_model_budget.py` | Read-only default; versioned replay; real reservation uses owner limits; cost cap; raise within platform; zero tokens; exhaustion waits; shared across matters; frozen ceiling; limit changed during counting; lowering keeps paid usage; concurrent changes; revision races; serialisation behind admission; organisation permission; revoked membership; corrupt policy blocks; write failure; bounded input; private API. Req 13. |
| `test_owner_budget_migration.py`, `test_model_admission_migration.py`, `test_model_allowance_migration.py`, `test_model_allocation_migration.py`, `test_accounting_repair_migration.py`, `test_usage_dispute_migration.py`, `test_message_budget_migration.py`, `test_task_budget_wait_migration.py` | Schema and legacy-row migrations for the tables above. |
| `test_budget_scoping.py` | A disputed call blocks only its own task; an unlinked call blocks its own chain and counts against its owner; a message without admission blocks only its owner; an unadmitted message counts against the platform cap. Req 12. |
| `test_message_budget.py` | Read-only views; atomic message and scope receipts; free replay; daily limit rolls back task and mandate charges; owner raise; last platform slot across tasks; same sender across matters; professional reply race; minimal cancel; failed record rolls back; guard change after reads; restrictive platform limit survives rollback; ungated message blocks only its owner; pre-enforcement history; damaged receipts; organisation permission revocation; shared organisation limit; parallel reviews; concurrent policy commands; worker stops without delivery; API denial and cancel; human reply and review approval respect quota; private versioned policy API; no forged authority. Req 15, 16, 17. |
| `test_task_budget_wait.py` | Durable fenced wait with explicit resume; fences jobs and holds late replies; revoked permission cannot resume; changed wait, receipt, grant or fence; failure does not stop newer work; stop failure rolls back; failed guard creates no evidence; HTTP wait and resume; cascade with independent pause; final resume guard; model finishing after a wait keeps usage. Req 18. |
| `test_model_reconciliation.py` | Evidence bounds; operator-only API; a live worker blocks; immutable and idempotent; changed receipt; confirmed no-execution releases only this call; conservative resolution after cancel; late overrun; disagreement with a no-execution attestation; legacy owners not guessed; recorded usage not replaced by zero; overrun expires the task; invalid late usage; damaged counters not repaired by guessing; released neighbours. Req 19, 20.1 to 20.5. |
| `test_model_usage_dispute.py` | Audited review; repeat neither reopens nor double-charges; reviewed overrun; lower report does not refund; conservative review; concurrent reviews; changed inspection; live worker blocks; commit failure; owner controls preserved; corrupt review keeps paid usage; foreign rehashed source; no reuse of an old retry permission; strict commands; operator API excludes answers. Req 20. |
| `test_model_allocation.py` | Strict command; preserves usage and fences work; exact replay; current owner is not evidence; explicit historical organisation; private allocation has no professional charge; original day and narrower caps; damaged allocations not relabelled; settled usage; changed inspection; live worker; rollback; unrelated edits; separate attestation never restarts; operator-only API; already bound; settlement race; cancellation preserved; historical overrun. Req 21.1 to 21.5, 21.13. |
| `test_model_accounting_repair.py` | Read-only preview; restores bindings and minimum balances; uncertain stays blocked; higher balances not refunded; multiple receipts counted once; idempotent; changed preview; unproven bindings; live worker; rollback; cancel and pause kept; changed audit snapshots; strict body; operator API; resolution cannot release another call's hold; overrun held; new damage needs new operation; rehashed claim never a receipt. Req 21.6 to 21.12. |
| `test_provider_failures.py` | Definitive rejections classified and released; unknown outcomes stay uncertain and are not double charged; throttling is transient; a throttled count is a wait with nothing reserved; worker keeps attempts. Req 2.3, 7, 8. |
| `test_runtime_budget_stops.py` | Professional waits for reserved capacity; UTC boundary retry; unsafe runtime stops without counting; impossible task tokens fence the branch; zero cost; hop exhaustion; narrowed message permission rechecked before reserving capacity. Req 5, 10.8. |
| `test_llm_provider.py` | Mock refused in production (Req 22.8); an expired rate refuses planning with "rates are not configured" (Req 1.3). |
| `test_deployment.py` | Deployment refuses a missing or expired `MODEL_BUDGET_RATES` entry (Req 1.7). |
### Required correction tests
- Add a static boundary test that business modules cannot import provider SDKs or instantiate `LiteLLMProvider`; all four model-call families must pass through `TaskModelProvider` and create a reservation first.
- Add rate/location tests for Vertex `global` and EU Bedrock `eu-north-1`, including a deployment refusal for the current wrong Vertex default.
- Keep accounting evidence tests separate from `operations` evidence-file tests and roadmap gate tests; verify no evidence pointer grants execution or release.
- Keep R33 and R37.4 out of P0 tests. When scheduled after P0, they must extend reservation/ancestry with work-order and stage approval rather than bypass it.

### Coverage gaps to close
- The capability report's `task_budget` state (Requirements 23.1 and 23.2) has no test.
- Requirement 1.4: a region mismatch has no direct test.
- Requirement 2.5: the output cap narrowing is tested for cost (`test_output_cap_is_narrowed_to_the_remaining_cost_allowance`) but not for the builder cap or for tokens.
- Requirement 9.2: `no_execution` receipts counting toward the cap has no test. The only related test is for the operator resolution.
- Requirement 11.5 and 11.6: no test of lock hold time. Task 3.7 load tests would cover this.
- Requirement 14 and Requirement 21.14: no flag exists, so no test.
- Requirement 16.5 and 16.6: `accounting_state` `incomplete` has a test through the ungated message case; the hidden available count is not asserted.
- Requirement 17.2 and Open question 11: the status code for review approval and human reply is not asserted.
- Requirement 23.6: the capability report has no budget flag entries.
- Frontend: no code calls the budget routes, so there is no frontend test.
### Correctness properties
Properties 1 to 14 should become `hypothesis` or race tests where they are not already. Property 8 and Property 10 have only example tests. Property 9 for messages has a test for the last platform slot only; add a randomised interleaving test for model admission.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Implementation evidence was inspected at HEAD `8baa52e`; symbol names are stable references and line numbers below are snapshot aids only.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1 to 1.3, 1.5, 1.6 | Built | `litellm_provider.plan_completion`; `model_budget._reserve`; `ModelBudgetRate`; `test_expired_rates_at_admission_do_not_leave_budget_mutations` | none |
| 1.4 | Partial | `plan_completion` rejects a rate whose location differs from configured routing | Model strings and AWS `eu-north-1` match D39, but `Settings.vertex_location` still defaults to `europe-west1` instead of selected `global`; there is no direct test. |
| 1.7 | Built | `deployment.py:84`; `test_deployment.py` | Applies to staging and production only. A Cloud Run revision without `ENVIRONMENT` skips it (review 2026-11-08 item 10; `operations`). |
| 1.8 | Built | `capabilities.py` `cost_accounting`; `budget_policy.inspect` `cost_basis` | none |
| 2.1 to 2.3 | Built | `litellm_provider.py:71`; `task_provider.py` (`transient`); `test_a_throttled_count_is_a_wait_with_nothing_reserved` | none |
| 2.4 to 2.9 | Built | `base.py` `CompletionPlan`; `model_budget.py:218`; `model_allowance.narrow_output` | none |
| 3.1 to 3.6 | Built | `model_admission.py:41` `guard`; `:203` `record`; `clean`; `test_model_admission.py` | none |
| 3.7 | Built | `validate`; `test_paid_usage_survives_bad_admission_but_cached_output_is_withheld` | none |
| 3.8, 3.9 | Built | `record` snapshot (`grants_legal_release` false); `settle`; `test_cancellation_does_not_erase_usage_from_a_call_already_in_flight` | none |
| 4.1 to 4.10 | Built | `uq_model_call`; `_cached_result` (`model_budget.py:107`); `TaskModelProvider.complete` (`call_key`) | none |
| 5.1 to 5.7, 5.9 | Built | `preflight_tasks` (`:186`), `_reserve`, `model_call_limits.py`; `test_model_call_limits.py` | none |
| 5.8 | Built | Enforced in `task_service.py:277` to `:279`; `test_child_cannot_enlarge_explicit_parent_call_allowance` | Lives in `durable-runtime`. |
| 5.10 | Built | `task_svc.stop_for_limit`; `test_zero_task_call_limit_stops_before_counting_and_without_manual_cancel` | Owned by `durable-runtime`. |
| 6.1 to 6.4, 6.9 to 6.11 | Built | `settle` (`model_budget.py:398`); `test_model_budget.py` | none |
| 6.5, 6.7, 6.8 | Built | `settle` branches; `test_damaged_reservation_counters_are_not_released_or_repaired_by_guessing`; `test_broken_allocation_keeps_reservations_and_blocks_new_generation` | none |
| 6.6 | Built | `settle` `exceeded`; `test_usage_overrun_is_recorded_and_stops_the_tree_without_double_settlement` | none |
| 7.1 to 7.4, 7.6, 7.7 | Built | `TaskModelProvider.complete`; `uncertain`; `test_possibly_executed_calls_stay_uncertain_and_are_not_double_charged` | none |
| 7.5 | Partial | `_cached_result` raises "prior model attempt has an unresolved or unavailable outcome" | A 5xx or timeout after the request was sent fails the job and needs an operator. There is no operator console (Open question 4). |
| 8.1 to 8.5, 8.7, 8.8 | Built | `release_unexecuted` (`:358`); `failure.py`; `test_definitive_rejection_releases_quota_and_a_retry_needs_no_operator` | none |
| 8.6 | Built | `settle`; `test_late_settle_after_release_cannot_free_other_calls_holds` | none |
| 9.1, 9.3, 9.4, 9.5, 9.7, 9.8 | Built | `model_call_limits.py:29` `task_count`, `:55` `daily_counts`, `:71` `check_daily`; `test_model_call_limits.py`; `test_call_limit_migration.py` | none |
| 9.2 | Built | `task_count` and `daily_counts` count every receipt and link | No test for `no_execution` receipts. The 2026-11-08 review wants them excluded (Open question 2). |
| 9.6, 9.9, 9.10, 9.11 | Built | `check_daily`; `budget_policy.inspect` `model_call_basis`; `test_owner_can_raise_call_ceiling_without_enlarging_the_task_grant` | none |
| 10.1 to 10.4, 10.6 to 10.10 | Built | `model_allowance.py:46` `_scope_limits`, `:111` `lock_current`; `test_model_allowance.py` | none |
| 10.5 | Built | `lock_current` `min(...)`; `test_lowered_daily_limits_cannot_be_raised_by_a_stale_worker` | none |
| 10.11 | Built | `lock_original`; `test_account_allocation_does_not_change_with_an_agents_current_owner` | none |
| 10.12 | Built | Row locks in `lock_current`; `test_separate_tasks_cannot_race_for_the_same_platform_allowance` | none |
| 11.1 to 11.4, 11.7 | Built | See "Lock order"; `test_owner_update_serialises_after_an_already_admitted_reservation` | Order is documented here only; no code comment states it. |
| 11.5, 11.6 | Partial | `_cached_result` (`model_budget.py:107` to `:182`) and `_reserve` (`:218` to `:335`) run `legacy_gap`, `effective_limits` and `check_daily` after `lock_current`; `message_budget.allocate` (`:500`) runs `unallocated_gap` and `unadmitted_today` after `lock_rows` | Known issue (review 2026-11-06 item 6, 2026-11-08 item 6): the `platform` row is held while those reads run, and for messages until the send commits. Not changed since. No counters or sharding. |
| 12.1, 12.2 | Built | `model_allowance.py:210` `legacy_gap` (`blocked_task_id` only for the caller's root); `_gap_error`; `test_disputed_call_blocks_only_its_own_task` | Fixed after the 2026-11-08 review, in commit `4c7547d`. |
| 12.3 to 12.5 | Built | `legacy_gap` `extra`; `_call_scope_keys`; `test_unlinked_call_blocks_only_its_own_chain_and_counts_against_owner` | `legacy_gap` loads every open non-bound call and loops in Python; N+1 reads under the lock (review 2026-11-08). |
| 12.6, 12.7 | Built | `message_budget.py:630` `unallocated_gap`, `:664` `unadmitted_today`; `test_message_without_admission_blocks_only_its_own_owner`, `test_unadmitted_message_still_counts_against_the_platform_cap` | none |
| 13.1 to 13.13, 13.15, 13.16 | Built | `budget_policy.py` `save`, `owner_authority`, `effective_limits`, `bind_call`; `api/model_budget.py`; `test_owner_model_budget.py` | No frontend uses these routes. |
| 13.14 | Built | `budget_policy.save` session check; `test_policy_write_failure_and_unrelated_edits_cannot_commit` | none |
| 14.1 to 14.5 | Not built | `app/api/model_budget.py` and `app/api/message_budget.py` mount every `PUT` unconditionally; `grep` finds no setting for owner budget writes in `app/core/config.py` | Add the flag, return a clear refusal while it is off, and report the capability as `blocked`. Name is Open question 3. |
| 15.1 to 15.12, 15.14 | Built | `message_budget.py:399` `begin`, `:500` `allocate`, `:540` `record`; `inbox.py:320` and `:374`; `test_message_budget.py` | none |
| 15.13 | Built | `review_service.py:384`, `thread_control.py:363`, `test_human_reply_respects_quota_without_losing_takeover_or_rejection` | none |
| 16.1 to 16.7 | Built | `message_budget.py:166` `save`, `:268` `inspect`; `api/message_budget.py`; `test_message_budget.py` | No frontend uses these routes. |
| 16.8 | Not built | See 14.1 | Depends on the flag. |
| 17.1 | Built | `api/network.py:459`, `:661`; `test_api_denied_send_is_not_accepted_but_minimal_cancel_still_succeeds` | none |
| 17.2 | Partial | `api/reviews.py` maps `MessageBudgetUnavailable` (a `TaskStateError`) to 409 | Not retryable and not `message_budget` (Open question 11). |
| 17.3 to 17.8 | Built | `message_budget.latch_failure` (`:606`); `processor.py:415` to `:422`; `test_restrictive_platform_limit_survives_rollback_and_stale_process`; `test_automatic_worker_stops_without_delivery_or_manual_cancel` | none |
| 18.1 to 18.6 | Built | `task_budget_wait.py:176` `stage_wait`, `:125` `stop_guard`; `test_task_budget_wait.py` | none |
| 18.7 | Built | `matching_chain` returns no chain for a non-personal sender | Behaviour is stated, not decided (Open question 9). |
| 18.8 to 18.14 | Built | `task_service._resume` (`:593`); `validate_wait`, `resume_capacity`, `record_resume`; `api/network.py:444`; `test_http_wait_and_resume_are_private_owner_scoped_and_capacity_checked` | none |
| 19.1 to 19.15 | Built | `api/model_usage.py`; `model_reconciliation.py:177` `resolve`; `test_model_reconciliation.py` | No operator console. The routes work only through the API. |
| 20.1 to 20.13 | Built | `record_late_usage` (`:270`); `model_usage_dispute.py:331` `review`; `test_model_usage_dispute.py` | none |
| 21.1 to 21.13 | Built | `model_allocation.py:282` `reconstruct`; `model_accounting_repair.py:340` `repair`; their tests | none |
| 21.14 to 21.17 | Not built | `app/main.py:66` includes `model_usage.router` unconditionally; no setting named `OPERATOR_ACCOUNTING_REPAIR_ENABLED` exists in `app/` or `config/`. The 2026-11-08 review says the routes are flag-gated and the capability `blocked`; the code at HEAD does not. | Split the router: keep list, inspect, resolve and observations always mounted; mount the rest only with the flag. Add the setting (default off) and the capability entry. |
| 22.1 to 22.7 | Built | `TaskModelProvider`; `model_budget._authority`; `delegation_runtime.budget_check`; business services receive the task provider; only `llm/litellm_provider.py` imports LiteLLM | The route is correct, but add a static boundary test and correct the Vertex location default. |
| 22.8 | Built | `llm/factory.py` refuses mock in production | `settle` still accepts `test_fixture` as a usage source (Open question 8). |
| 23.1 to 23.5, 23.7 | Built | `capabilities.py` `models.task_budget`, `limits.model_daily`, `limits.message_daily` | none |
| 23.6 | Not built | No entry for the repair or owner write capability | Follows 14 and 21.14. |
| 24.1 to 24.6 | Built | `delegation_runtime.budget_check` is called from `_reserve`; limits read from `DurableTask` | none |
### Observed behaviours not stated as requirements
- `ModelCall.state` has the value `no_execution`, but the column comment lists six states. Update the comment.
- A model-budget refusal is not visible to the client except as a failed job (Open question 6).
- Owner budget endpoints exist with no frontend, so a user can set a limit only by calling the API.
- Rate records in `config/model-budget-rates.eu.json` expire on 2026-11-13 (Open question 10).
- `_cached_result` takes and commits the allowance lock even when it is only preflighting, so each new call locks the `platform` row twice.
## Differences from the old spec
1. **Almost no old coverage.** The old spec has R16.6 and R12.5, plus the budget lines in R10.5 and R33. The accounting described here is written from code. Requirements 1 to 24 are new text.
2. **No owner-approved accounting decision record.** D39 covers rates and regions; D50 covers package ownership. Neither approves the broader accounting policy. Open question 1 remains real, including the fate of repair/dispute/reconstruction and the owner write surface.
3. **Atomic reservation (R16.6, tasks 3.6 and 6.7).** The old text says "reserve task and aggregate message/cost capacity atomically". The code does this for models and messages. It does not say "prevent a concurrent task from spending the same allowance" with a test for models beyond the platform-allowance race. Property 9 adds the randomised test.
4. **R12.5 splits in two.** The old criterion covers "message count, cost or hop depth". Here: model tokens, cost and calls (Requirement 5) and message quota (Requirement 18). Mandate message count and hop depth go to `consent-and-agent-network` and `durable-runtime`. The old text says "terminal or waiting-for-user state"; the code uses `waiting_for_user` with a budget wait for messages and the task limit stop for models.
5. **Released attempts count.** The review recommends excluding `no_execution` receipts from call caps. The code and its docstring count them. Requirement 9.2 states the code. Open question 2.
6. **The legacy gap is already scoped.** The 2026-11-08 review reported that one disputed call freezes a firm. HEAD fixes that: a disputed call blocks only its own root chain (Requirement 12, `test_budget_scoping.py`).
7. **The two flags are not implemented.** The owner decided that owner budget writes and the repair, dispute and reconstruction routes are off by default. Neither flag exists at HEAD. Requirements 14 and 21.14 state the rule. The gaps table and `tasks.md` carry the work.
8. **Hot-row trimming is not done.** The review suggested moving reads before the allowance lock. HEAD still reads after the lock.
9. **Error shape.** The template spec describes the problem shape as `{status, code, detail, retryable}`. The code produces `{code, message, retryable, correlation_id}` as a flat body, and the status is the HTTP status. This spec uses the code's shape. The consent spec has since been corrected (roadmap conflict C17, resolved).
10. **P0 versus backlog budgets.** Current P0 owns task, aggregate and owner model/message accounting. R33 work-order reservation and attribution and R37.4 staged bulk-review approval are post-P0 and owned by the drafted, unscheduled `legal-agents` spec (D51). They later extend this ledger; they are not implemented or enabled here.
11. **Provider boundary.** Every production model call remains task-bound and routes through LiteLLM. D39 selects Vertex `global` and EU Bedrock profiles through `eu-north-1`. The current Vertex default is a code gap; it does not authorise a direct provider fallback.
12. **Old task handoffs.** Old task 3.6 also covers hop limits, pause/resume, cancellation and late-message handling, which belong to `durable-runtime` and `consent-and-agent-network`. Old task 6.7 also covers policy authority and release, which belong to `professional-agent-runtime`. `operations` owns common evidence files and deployed rate refresh; the roadmap owns release gates.
