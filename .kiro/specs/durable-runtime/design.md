# Design Document
## Overview
This design covers how long-running work survives restarts, waits, cancellation and concurrent workers, and how model calls are routed. It describes the code as it is at HEAD `d4ea196` (Alembic head `c7e2a9d4b501`), then lists where the code is behind the requirements. It absorbs section 1 of `docs/11-build-readiness-and-enforcement.md` ("Fenced task commits and dispatch"), so that section can be retired once this spec is accepted.
The design has five parts:
1. **Tasks.** `task_service` creates tasks, walks task trees, applies lifetimes and runs the owner controls (pause, resume, cancel) and the limit stops. A task is a `durable_tasks` row. The row carries its own limits, deadline, lease and fencing token.
2. **Steps.** `durable_step.commit_step` is the only way a worker advances a task. It runs one guarded `UPDATE ... RETURNING` on the task, then writes the step row, the authority row, the application's own writes and the job completion, in one transaction. Any rejection rolls back all of it. A retry with the same step id and the same request hash returns the recorded result. A changed request raises `StepConflictError`.
3. **Jobs and workers.** A `processing_jobs` row is created in the request's transaction. The private worker service claims it under a fenced lease, runs one bounded step and ends the request. `task_projection` rebuilds the progress view after commit. `worker_failure` closes a job that cannot finish, through the same ledger.
4. **Dispatch and repair.** The API sends a Cloud Tasks wake after the commit. `POST /tasks/reconcile` repairs everything else: due follow-ups, due deadlines, unprojected steps, research waits, document purges and missed wakes. There is no other timer.
5. **Model route.** All model calls go through `LiteLLMProvider`. `TaskModelProvider` wraps it for task-bound calls. `privacy.private_sdk` guards the SDK. `failure` decides whether a failed call did any work.
The runtime makes three choices on purpose. The database ledger, not a graph saver, is the record of progress. A wake is only a hint; the job row decides. And model usage is reserved in its own sessions, so rolling back a step never erases a paid or uncertain call.
What each step decides (release gates, review, extraction, replies) belongs to `professional-agent-runtime`, `personal-agent` and `professional-agent-builder`. This design covers only the mechanics around them.
## Architecture
### Sequence: request, job, wake, step, projection
```mermaid
sequenceDiagram
    autonumber
    participant API as Backend API
    participant DB as Cloud SQL
    participant CT as Cloud Tasks
    participant W as Worker service
    participant S as Owning service (professional / personal / builder / research)
    participant M as TaskModelProvider
    participant SCH as Cloud Scheduler
    API->>DB: one transaction: origin row + processing_jobs row (+ task limits)
    API->>CT: create task job-<id>-<seq> (after commit)
    API->>DB: dispatched_at set only when created
    CT->>W: POST /tasks/process-job {job_id} (OIDC)
    W->>DB: claim job (validate chain, task lease, job lease; attempts + 1)
    W->>S: process(claim) under asyncio.wait_for(240 s)
    S->>M: complete(...)  [reserve, call, settle: separate sessions]
    S->>DB: commit_step: guarded UPDATE RETURNING, step row, authority row, writer, job done
    S->>DB: recover_job: project the step
    W-->>CT: 200 processed (or 409 task_busy / 503 retry)
    SCH->>W: POST /tasks/reconcile (every minute)
    W->>DB: follow-ups, expiry, projection, research, purge, then re-dispatch
```
### Task states and who writes them
```mermaid
stateDiagram-v2
    [*] --> queued: create
    queued --> running: private extraction step
    queued --> waiting_for_user: professional result, failure of inbound job
    queued --> waiting_for_lawyer: result routed to review
    waiting_for_lawyer --> waiting_for_user: review decision
    running --> succeeded: private reply, builder, research, control
    running --> failed: failure ledger (personal, builder)
    queued --> paused: owner pause
    running --> paused: owner pause
    waiting_for_user --> waiting_for_user: budget wait (budget_wait_id set)
    paused --> queued: owner resume
    waiting_for_user --> queued: owner resume of budget wait
    queued --> cancelled: owner cancel
    waiting_for_user --> cancelled: owner cancel
    queued --> expired: deadline or limit stop
    paused --> expired: deadline or limit stop
```
`waiting_for_agent` and `scheduled` are valid values that nothing writes today. A budget wait is `waiting_for_user` with `budget_wait_id` set and the previous state in `paused_from_state`.
### Lock order
Rows are locked in this order. A transaction never takes a lock earlier in the list after a later one.
1. The matter row (`inquiries`), taken by `task_chain(lock=True)` for the root's matter and by `_owned_task`.
2. The tasks of the chain, root first.
3. For descendants: the child rows (`descendants(lock=True)`), then the jobs (`_jobs`), outbox rows and pending reviews.
4. The job row (`commit_step` locks it after the chain).
5. The model reservation rows (`model_budget`, in separate sessions; see `usage-budgets`).
The mandate row is locked by `validate_permissions(lock=True)` after the chain. `consent-and-agent-network` documents the order of the matter, mandate and chain locks for sends.
## Components and Interfaces
### Error shapes
- API routes raise `Problem` (`app/core/problem.py`). The response status is the HTTP status. The body is flat: `{code, message, retryable, correlation_id}`. There is no `status` or `detail` field in the body. `not_found()` gives 404 `not_found` and does not tell a missing task from another user's task.
- The worker service uses the same `Problem` handler for authentication and header errors (401, 403, 503 `auth_unavailable`, 503 `dispatch_not_configured`). Its job answers are not problems. They are `{result, job_id, state, ...}` with HTTP 200, 409 or 503.
- FastAPI's own request validation applies to the request bodies. No custom handler changes its 422 shape.
### Endpoints: owner task controls (`app/api/network.py`, router prefix `/v1`)
All routes need a signed-in user. Another user's task is 404.
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /v1/agent-tasks` | `agent_id`, `matter_id?`, `goal` (1 to 10000), `max_messages` (default 6), `max_hop_depth` (0 to 32, default 0), `parent_task_id?`, `recipient_agent_id?`, `expires_at?` (timezone-aware), `max_tokens?` (0 to 1e9), `max_cost_usd_nanos?` (0 to 1e12), `max_model_calls?` (strict int, 0 to 1e6) | 201 `TaskResponse` | 404 (agent, matter or parent not the caller's); 409 `task_limit` (hop or cycle stop, persisted); 409 `task_state` (invalid budget, child above parent, deadline in the past, tree limit, recipient outside the mandate) |
| `GET /v1/agent-tasks` | query `mandate_id?`, `after_id?`, `limit` (1 to 100, default 25) | `{tasks: TaskResponse[], next_after_id}` ordered by id | none |
| `GET /v1/agent-tasks/{id}` | none | `TaskResponse` | 404 |
| `POST /v1/agent-tasks/{id}/pause` | none | 200 `TaskResponse` (the task view after the commit) | 404; 409 `task_limit`; 409 `task_state` |
| `POST /v1/agent-tasks/{id}/resume` | none | 200 `TaskResponse`, then wakes for queued jobs of the tree | 404; 409 `task_limit` (lifetime over, stop persisted); 409 `task_state` (not paused or waiting, cancel flag, agent not authorised, permission needs renewing); 429 `message_budget` (retryable) |
| `POST /v1/agent-tasks/{id}/cancel` | none | 200 `TaskResponse` | 404 |
`TaskResponse` fields: `id, goal, state, state_revision, messages_used, max_messages, cancel_requested, paused_from_state, budget_wait_id, stop_reason, parent_task_id, recipient_agent_id, max_hop_depth, expires_at, max_tokens, tokens_used, tokens_reserved, max_cost_usd_nanos, max_model_calls, cost_accounted_usd_nanos, cost_reserved_usd_nanos`.
The web app calls only pause, resume and cancel (`frontend/src/lib/api.ts`, one function for the three). Create, list and get have no client in the app.
`cancel` does not map a task error to a problem. A `TaskOwnershipError` after the route's own ownership check would surface as a server error. The service raises it only when a chain crosses owners, which `create` refuses.
### Endpoints: private worker service (`app/workers/service.py`)
Every request needs `Authorization: Bearer <OIDC ID token>` (see "Invoker authentication").
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /tasks/process-job` | `{job_id}` (1 to 64); headers `X-CloudTasks-QueueName`, `X-CloudTasks-TaskName` optional | 200 `{result, job_id, state, ...}`. `result` is one of `unknown_job`, `already_completed`, `paused`, `cancelled`, `attempts_exhausted`, `leased_elsewhere`, `superseded`, `processed`, `waiting` | 401, 403 (`forbidden` for a wrong queue, a wake name not starting `job-<job_id>-`, or an invoker not allowed), 409 `{result: "task_busy", retryable: true}`, 503 `{result: "retry", retryable: true, error}`, 503 `auth_unavailable` |
| `POST /tasks/reconcile` | optional `{limit}` (1 to 500) | 200 `{examined, dispatched, duplicates, failed, exhausted, expired_tasks, projected_steps, scheduled_jobs, research, purged_originals}` | 401, 403, 503 `dispatch_not_configured` (after the earlier passes ran), 500 if the follow-up or expiry pass raises |
Why 409 for `task_busy`: it is ordinary ordering, and 429 and 503 both make Cloud Tasks slow the whole queue (`infra/cloud-run/README.md`). The queue is created with `--max-attempts=10 --min-backoff=10s --max-backoff=300s --max-doublings=4`. A job allows 3 attempts of its own (`MAX_ATTEMPTS`), so the queue's retries do not by themselves use up a job.
### Services
| Service | Responsibility |
|---|---|
| `app/services/task_service.py` | Task creation, chain and tree walks, `validate_task`, `validate_permissions`, `validate_peer_request`, `reserve_message`, `coordination_task`, `pause`, `resume`, `cancel`, `stop_for_limit`, `expire_tree`, `expire_due_tasks`, `_stop_effects`. |
| `app/services/lease.py` | `acquire_lease` (own transaction), `stage_lease` (inside a step's transaction), `_claim`, `request_cancel`. |
| `app/services/durable_step.py` | `StepRequest`, `AuthorityProof`, `StepResult`, `commit_step`, `commit_failure`, `_request_hash`, `step_commit_id`, `failure_receipt_valid`, the error classes. |
| `app/services/private_step.py`, `professional_work.py`, `review_receipts.py`, `thread_control.py` (receipt part) | Per-ledger authority proofs and receipt validators. Mechanics only here. |
| `app/services/task_projection.py` | `project`, `recover_job`, `recover_review`, `recover_control`, `reconcile`. |
| `app/services/worker_failure.py` | `record`, `reconcile_exhausted`, `authorize`, `apply`, `result_hash`. |
| `app/services/task_budget_wait.py` | `stage_wait`, `stop_guard`, `validate_wait`, `resume_capacity`, `record_resume`. The rule that triggers a wait is in `usage-budgets`. |
| `app/workers/processor.py` | `enqueue_for_message`, `claim_next`, `claim_job`, `task_lease_held`, `_take_lease`, `stage_completion`, `release_after_failure`, `process`, `run_once`, `MAX_ATTEMPTS`. |
| `app/workers/service.py` | `process_job_request`, `research_reconcile`, `purge_deleted_originals`, `create_worker_app`. |
| `app/workers/dispatch.py` | `Wake`, `WorkerDispatcher`, `CloudTasksDispatcher`, `LocalHttpDispatcher`, `dispatch_capability`, `dispatch_job`, `reconcile`. |
| `app/workers/auth.py` | `InvokerVerifier`, `mint_dev_invoker_token`, `worker_auth_missing`. |
| `app/workers/run.py` | One-shot development runner. |
| `app/llm/base.py`, `factory.py`, `litellm_provider.py`, `mock_provider.py`, `task_provider.py`, `privacy.py`, `failure.py` | The model route. |
| `app/agents/conversation.py` | The one LangGraph graph. |
### Provider interface (`app/llm/base.py`)
`ModelProvider` is a `Protocol`. Business logic depends on nothing else.
| Method | Behaviour |
|---|---|
| `model_for(role)` | The configured model string for `primary`, `bulk` or `fallback`. |
| `plan_completion(messages, role, max_tokens) -> CompletionPlan` | Counts the exact input with the provider's own counter, binds the model, the output cap, the count source, the per-token rates and their expiry. Raises `ModelBudgetUnavailable` when the rate is missing, expired, for another region, or no exact count exists; raises `ModelBudgetBusy(retryable=True)` when the counter reports a throttle or outage. |
| `complete(messages, role, temperature, max_tokens) -> ModelResult` | One free-text completion. `num_retries=0`. No sampling parameters for Gemini 3. |
| `complete_structured(messages, schema, role, temperature) -> T` | A validated Pydantic instance. Up to 3 attempts against the same model. |
`TaskModelProvider(provider, sessions, task_id, job_id, lease_token, next_call_sequence=0, private_builder=False)` has the same four methods plus `next_call_sequence`. Its `complete` runs in this order:
1. Cap the output at `task_max_output_tokens` (1536), or `builder_max_output_tokens` (4096) for a builder job, or the caller's smaller value.
2. Build the call key (the sequence number) and the input hash.
3. Return a cached result if one exists for the same job, lease token, call key and input hash.
4. Plan the completion. A transient count failure becomes `ModelBudgetBusy(retryable=True)`. Any other count failure becomes `ModelBudgetUnavailable`.
5. Reserve capacity (`model_budget.reserve`, own session).
6. Call the raw provider.
7. On a pre-execution rejection: release the reservation with the error code (`no_execution_code`). On anything else, including cancellation: mark it uncertain. Both run shielded from cancellation.
8. Settle the result in its own session. If settling fails or is cancelled, mark it uncertain.
9. Refuse a result whose finish reason is not `stop`.
`complete_structured` on the wrapper puts the JSON Schema in a system message, sends each attempt through `complete` (each its own reservation) and parses with `schema.model_validate_json`. After a failure it appends the answer and the field paths and messages (no input values). The third failure is raised.
### Invoker authentication (`app/workers/auth.py`)
`InvokerVerifier.verify(authorization)` returns an `Invoker(email, method)` or raises. Order of checks:
1. Audience and allowlist configured, else 401 naming the missing setting.
2. Bearer token with three parts, else 401.
3. By algorithm: HS256 only when `worker_dev_auth_secret` is set and the environment is not production (method `development_secret`); RS256 with the redacted signature only when `worker_trust_cloud_run_iam` is set (method `cloud_run_iam`, audience, expiry, issued-at and Google issuer still checked); RS256 intact through `google-auth` in a thread (method `google_signature`). Anything else is 401 `unsupported token`.
4. A verified email that is in the allowlist, else 401 (no email) or 403.
## Data Models
### DurableTask (`durable_tasks`)
Identity and binding: `owner_user_id`, `agent_id`, `matter_id`, `parent_task_id`, `mandate_id`, `recipient_agent_id`, `goal`. Control: `state`, `state_revision`, `lease_fencing_token`, `lease_expires_at`, `plan_version`, `checkpoint_id`, `cancel_requested`, `paused_from_state`, `paused_by_task_id`, `stop_reason`, `budget_wait_id`, `expires_at`. Limits and counters: `max_messages`, `messages_used`, `max_hop_depth`, `max_tokens`, `max_model_calls`, `tokens_used`, `tokens_reserved`, `max_cost_usd_nanos`, `cost_accounted_usd_nanos`, `cost_reserved_usd_nanos`. Partial unique index `uq_root_task_mandate` on `mandate_id` where `parent_task_id IS NULL AND mandate_id IS NOT NULL`.
There is no wake time, wake reason, pending-message list, completed-action list or memory-snapshot field, though `docs/08` section 6 shows them. Pending messages are the queued jobs and held inbox receipts. Completed actions are step rows. See "Current state and gaps".
### ProcessingJob (`processing_jobs`)
`kind`, one origin id (`message_id`, `conversation_request_id`, `builder_generation_id`, `delegation_followup_id`, `document_version_id`), `state`, `lease_token`, `task_fencing_token`, `task_state_revision`, `lease_expires_at`, `attempts`, `jurisdiction`, `category`, `outcome` (JSON), `error`, `dispatch_seq`, `dispatch_attempts`, `dispatched_at`, `dispatch_error`. Check constraints `ck_job_origin` (exactly the origin that matches the kind) and `ck_job_task_binding` (token and revision together, token above 0). Unique constraints per origin. Partial unique index `uq_job_document_version_active`.
### ApplicationStepCommit (`application_step_commits`)
`id` (the first 32 hex of the SHA-256 of `(task_id, step_id)`), `task_id`, `step_id`, `fencing_token`, `input_hash`, `request_hash`, `result_hash`, `state_after`, `job_id` or `review_id` (never both, `ck_step_origin`), `state_revision` (after the step), `output_snapshot`, `snapshot_hash`, `authority_hash`, `projection_state` (`pending`, `projected`, `obsolete`, `reconciliation_required`). Unique on `(task_id, step_id)`.
### AuthorityDecision (`authority_decisions`)
One per step (`uq_authority_step`). `step_commit_id`, `task_id`, `actor_agent_id`, `owner_user_id`, `action_type`, `decision`, `reason_codes`, `snapshot`, `snapshot_hash`. Its id is derived from the commit id.
### TaskProjection (`task_projections`)
One per task. `step_commit_id`, `state_revision`, `snapshot`, `snapshot_hash`. Schema `application-progress-v1`.
### OutboxEvent (`outbox_events`)
`task_id`, `step_commit_id`, `type`, `payload`, `payload_hash`, `idempotency_key` (unique), `status` (`pending`, `paused`, `dispatching`, `reconciliation_required`, `delivered`, `failed`, `cancelled`), `attempts`. Its id is derived from the key.
### Step ids in use
| Step id | Origin | Next state |
|---|---|---|
| `conversation.extract:<request_id>` | personal conversation, first step | `running` |
| conversation reply step (see `personal-agent`) | personal conversation | `succeeded` |
| `builder.propose:<generation_id>` | builder job | `succeeded` |
| `professional.result:<message_id>` | inbound request | `waiting_for_lawyer` or `waiting_for_user` |
| `delegation.followup:<followup_id>:<due>` | follow-up job | set by the follow-up |
| `human.review:<review_id>` | review decision | `waiting_for_user` |
| `human.control:<operation_id>` | takeover, human reply, resume | `succeeded` |
| `worker.failure:<job_id>` | failure ledger | `failed` or `waiting_for_user` |
| research run step (see `legal-research`) | personal conversation job | `succeeded` |
### Authority action types
`private_extraction_commit`, `private_preparation_commit`, `private_builder_commit`, `delegation_followup_commit`, `professional_result_commit`, `worker_failure_record` (always `deny`), `human_review_decision` (`allow` only for an approval), `human_thread_control`.
### Settings (`app/core/config.py`)
Worker and runtime: `worker_dispatch_mode` (`none`, `cloud_tasks`, `local_http`), `cloud_tasks_project`, `cloud_tasks_location`, `cloud_tasks_queue`, `worker_service_url`, `worker_oidc_audience`, `worker_tasks_service_account`, `worker_invoker_service_accounts`, `worker_trust_cloud_run_iam`, `worker_dev_auth_secret`, `worker_step_budget_seconds` (240), `worker_lease_seconds` (300), `worker_request_timeout_seconds` (300), `cloud_tasks_dispatch_deadline_seconds` (360), `worker_reconcile_batch_limit` (50), `worker_redispatch_after_seconds` (900), `worker_dispatch_timeout_seconds` (10). Tasks: `task_default_lifetime_seconds` (604800), `task_default_max_tokens` (200000), `task_default_max_model_calls` (100), `task_default_max_cost_usd_nanos` (1000000000), `task_max_output_tokens` (1536), `builder_max_output_tokens` (4096). Models: `llm_provider`, `primary_model`, `bulk_model`, `fallback_model`, `vertex_project`, `vertex_location`, `aws_region`, `aws_role_arn`, `aws_web_identity_audience`, `model_budget_rates`.
## Absorbed from `docs/11` section 1: the guarded commit
This section restates `docs/11` section 1 against the code, so the document can be retired.
| docs/11 rule | Where the code does it |
|---|---|
| The step ledger is authoritative; the graph checkpoint is a rebuildable projection. | `ApplicationStepCommit` is written in `_commit`; `task_projection.project` builds `TaskProjection` from it. No graph saver exists (Requirement 31). |
| Every logical step has a stable task-scoped step id, an input hash and a unique commit record. | `StepRequest.step_id`, `input_hash`; unique `(task_id, step_id)`; `step_commit_id`. |
| A retry reads an existing commit before planning or spending again. | `_commit` reads the existing row first and replays it. Jobs that are `done` are not claimed again; model calls are cached by call key (`model_budget.cached_result`). |
| An idempotency collision with different content is an error. | `StepConflictError` on a changed request hash or an existing outbox key. |
| Step 1: compare-and-swap on task id, expected revision, live fencing token, unexpired lease by database time, authority revision, executable state, no cancellation or takeover. | The `UPDATE durable_tasks ... RETURNING` in `_commit`. It tests token, revision, `cancel_requested = false`, executable state, no budget wait, `lease_expires_at > clock_timestamp()`, task and ancestor deadlines. Authority is rechecked by `authorize()` before the update, under the same locks, rather than by an authority revision column. |
| Step 2: exactly one returned row; else a stale-step error and rollback; no outbox, budget, memory, consent or checkpoint change after a failed guard. | `if guarded is None: raise StaleLeaseError`. The rollback happens in `_execute`. The application writer runs only after the guard (`apply()` is called last). |
| Step 3: reserve task and aggregate capacity under locks; verify input and evidence revisions; persist the authority decision, step snapshot, permitted memory writes and action intents. | Message cost on every ancestor, in the transaction. The authority proof carries the input and evidence revisions. Model capacity is reserved earlier, in separate sessions, so a rolled-back step cannot erase a paid call. |
| Step 4: commit, then update the projection; recover from the committed step if the projection fails; never regenerate an action under a new key. | `await session.commit()` at the end of `_commit`; then `recover_job` or the sweep projects. |
| A projection carries the step and revision it represents and cannot overwrite newer state. | `project`: the `ON CONFLICT ... WHERE state_revision < :new` upsert; the `obsolete` branch. |
| Side effects outside the database are done only by dispatch workers, never inside the step. | No step performs an outward call. No dispatch worker for outbox rows exists (gap). |
| Dispatch claims an outbox row with its own fenced lease and a conditional `pending → dispatching` after rechecking permissions, policy, cancellation, screening, versions and budget. | Not built. Only the statuses and the stop/resume handling exist. |
| Persist an exact action hash and a unique dispatch identity; reuse it on retry. | The outbox row stores `payload_hash` and the idempotency key; the dispatch identity and claim lease are not built. |
| Revocation blocks not-started actions and marks in-flight actions for reconciliation; a second worker cannot resend an uncertain in-flight action. | `_stop_effects`: `pending`/`paused` → `paused`/`cancelled`, `dispatching` → `reconciliation_required`. No reconciler consumes that status. |
| Fault tests at every boundary: before task commit, after commit before projection, after dispatch claim, after provider acceptance before receipt. | The first two have tests (B01, B02). The last two need the outbox dispatcher. |
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | A step commits only through one guarded `UPDATE ... RETURNING` on token, revision, cancel flag, state, budget wait, lease, task deadline and ancestors' earliest deadline, all by database time. | `durable_step._commit` |
| 2 | A failed guard, a failed authority check, a limit stop or any error discards all staged writes. | `durable_step._execute` (`rollback()` in every branch) |
| 3 | An application writer never runs before the guard, and a caller cannot stage writes or task bookkeeping before the step. | `durable_step._commit` (`session.new/dirty` checks) |
| 4 | A reused step id with changed inputs, intent or missing intent record raises `StepConflictError`; an exact replay returns the record and rolls back new writes. | `durable_step._request_hash`, `_commit` replay branch |
| 5 | A step's authority proof must match the task, owner, actor, input hash and result hash. | `durable_step._commit` (proof checks) |
| 6 | An outbox idempotency key belongs to one step. | `durable_step._commit` (`ON CONFLICT DO NOTHING`, `StepConflictError`) |
| 7 | A task lease is a conditional update that raises the token, never takes a live lease and is clipped to the earliest deadline. | `lease._claim`; `processor._take_lease` |
| 8 | Pause, cancel, expire, resume and budget stops raise the token and clear the lease. | `task_service.pause`, `cancel`, `expire_tree`, `_resume`; `task_budget_wait.stop_guard` |
| 9 | A job's completion is a conditional update on lease token, state and an unexpired lease, inside the step. | `processor.stage_completion` |
| 10 | A job runs only when its task chain validates, has a deadline and yields the task lease. | `processor._take_lease` |
| 11 | A child never exceeds its parent's limits, keeps the owner, agent and matter, shares the earliest deadline and never repeats a recipient. | `task_service.create`, `reserve_message`, `task_chain` |
| 12 | Every ancestor's message count rises with a message, under lock. | `task_service.reserve_message`; `durable_step._commit` |
| 13 | A task limit is rechecked under lock, after rollback, before a stop is persisted. | `task_service.stop_for_limit` |
| 14 | Owner controls need only ownership, not an active mandate. | `task_service._owned_task`; `network.cancel_task` |
| 15 | A resume rechecks ancestors, deadlines, agent, mandates and budget wait, and grants nothing new. | `task_service._resume`; `task_budget_wait.validate_wait` |
| 16 | A job and its origin are created in one transaction; a wake is sent only after the commit and never fails the request. | `processor.enqueue_for_message`; `dispatch.dispatch_job` |
| 17 | A wake name is `job-<id>-<seq>`; the confirmed flag is set only for the same `dispatch_seq`. | `dispatch.Wake.name`; `_record_dispatch` |
| 18 | A projection is never ahead of the task, never older than the stored one and never built from a corrupt step. | `task_projection.project` |
| 19 | A failure is recorded only through a deny proof with one permitted effect, no model call and no outbox row. | `worker_failure.authorize`, `durable_step.commit_failure`, `failure_receipt_valid` |
| 20 | Exhausted jobs are closed in one transaction with their claim, or not at all. | `worker_failure.reconcile_exhausted` |
| 21 | Every worker request is authenticated; the process-job wake must name its job and queue. | `service.require_invoker`; `service.process_job` |
| 22 | A development secret or dispatcher cannot work in production. | `auth.dev_auth_enabled`; `dispatch.build_dispatcher`; `run.main` |
| 23 | The mock provider is refused in production; deployed services require LiteLLM. | `factory.build_provider`; `deployment.deployment_errors` |
| 24 | A private model call runs only when the SDK has no callbacks, cache or content hooks. | `privacy.private_sdk` |
| 25 | A reservation is released only after a proven pre-execution rejection; otherwise it stays uncertain. | `failure.no_execution_code`; `TaskModelProvider.complete` |
| 26 | The model's structured answer is accepted only after Pydantic validation, with at most 3 attempts. | `litellm_provider.complete_structured`; `TaskModelProvider.complete_structured` |
| 27 | Worker limits satisfy step < request ≤ lease and request < dispatch deadline ≤ 1800 s. | `Settings._check_worker_limits` |
## Correctness Properties
The repo already uses Hypothesis (`backend/.hypothesis`). Each property below is checkable with generated inputs.
### Property 1: Stale guard writes nothing
For any step request whose fencing token, state revision, lease, cancel flag or deadline no longer matches the task, `commit_step` raises and the database holds no new step row, authority row, outbox row, message-cost change or application write from that attempt.
**Validates: Requirements 8.8, 9.2, 9.3, 9.4, 9.7, 32.1**
### Property 2: Replay is exact or an error
For any committed step and any later request with the same task and step id, the result is the recorded result (replayed, nothing new committed) when the request hash is equal, and `StepConflictError` when any hashed field differs.
**Validates: Requirements 11.2, 11.3, 11.4, 11.5, 11.8**
### Property 3: One winner per lease
For any set of concurrent claims on one task, at most one receives a lease at a time, its token exceeds every earlier token, and a live lease is never taken.
**Validates: Requirements 8.1, 8.2, 8.4, 17.1**
### Property 4: Stopped work cannot commit
For any pause, cancel, expiry, budget wait or resume, a worker holding a token from before it cannot commit a step or complete a job.
**Validates: Requirements 6.1, 6.4, 8.7, 16.9, 24.5**
### Property 5: Controls reach the whole tree
For any task tree, cancel leaves every descendant terminal, pause leaves every descendant that was running or queued paused, and resume restores exactly the descendants that this pause stopped, not those paused independently.
**Validates: Requirements 3.6, 6.1, 6.2, 6.4, 6.11**
### Property 6: Limits never widen down the tree
For any child created under a parent, its message, token, cost, model-call and hop limits do not exceed the parent's, its deadline is no later than the parent's, and its owner, agent and matter are equal.
**Validates: Requirements 2.5, 3.1, 4.2, 5.3**
### Property 7: Recipient cycles stop
For any chain, a child or message naming a recipient already in the chain's recipients is refused with a cycle stop and does not change an ancestor's counters.
**Validates: Requirements 4.3, 4.4**
### Property 8: Expiry is final
For any task past its deadline, validate, lease, claim and commit all fail, a sweep expires the task and its descendants, and resume does not revive them.
**Validates: Requirements 5.6, 5.7, 5.8, 5.10**
### Property 9: Projection never leads or regresses
For any sequence of committed steps and projection runs in any order, the stored projection's revision never exceeds the task's revision, never decreases and always matches a committed step's snapshot hash.
**Validates: Requirements 14.2, 14.3, 14.4**
### Property 10: Rebuild needs no new work
For any crash between commit and projection, running the sweep produces the same projection as an uninterrupted run, with no new model call, reservation or outbox row.
**Validates: Requirements 14.7, 14.9, 24.6, 32.2**
### Property 11: Duplicate wakes yield one output
For any number of deliveries of the same wake, the job produces one output, one receipt and at most one attempt per claim.
**Validates: Requirements 17.1, 17.10, 24.4**
### Property 12: A failure records only a failure
For any job that fails, the only committed effects are the failure step, the denial proof, the task state change and the job's `failed` state; no model call, message cost, memory write or outbox row is added.
**Validates: Requirements 15.2, 15.6, 15.7**
### Property 13: Wake name stability
For any job, a retried dispatch with an unchanged `dispatch_seq` uses the same wake name; a superseded wake gets a new sequence.
**Validates: Requirements 20.7, 21.3, 21.4, 21.6**
### Property 14: Privacy guard first
For any private model call, no payload reaches the SDK when a callback, cache or content hook is installed.
**Validates: Requirements 28.1, 28.2, 28.5, 28.6**
### Property 15: Reservation fate follows evidence
For any provider failure, the reservation is released only when `no_execution_code` returns a code. Every other failure, including cancellation and settle errors, leaves it uncertain.
**Validates: Requirements 27.7, 27.8, 27.9, 29.1, 29.3, 29.4**
### Property 16: Structured retry is bounded
For any schema and any sequence of model answers, a structured call makes at most 3 attempts, returns only a validated instance and raises the last validation error otherwise.
**Validates: Requirements 30.1, 30.2, 30.4, 30.5**
## Error Handling
| Condition | Response | Raised in |
|---|---|---|
| Task, agent, matter or parent not the caller's | 404 `not_found` | `task_service.TaskOwnershipError` mapped in `network` |
| Create: invalid budget, bad deadline, child above parent, recipient outside the mandate, tree limit | 409 `task_state` | `task_service.TaskStateError` |
| Create: hop or cycle limit | rollback, `stop_for_limit`, 409 `task_limit` | `task_service.TaskLimitError` |
| Pause or resume: limit | rollback, `stop_for_limit`, 409 `task_limit` | `network.pause_task`, `resume_task` |
| Resume: not paused, cancel flag, agent not authorised, permission needs renewal | 409 `task_state` | `task_service._resume` |
| Resume: message capacity unavailable | 429 `message_budget`, `retryable` true, failure latched | `message_budget.MessageBudgetUnavailable` |
| Worker: no, malformed or unsupported token | 401 | `auth.InvokerVerifier` |
| Worker: invoker not in allowlist; wrong queue; wake not for this job | 403 `forbidden` | `auth`; `service.process_job` |
| Worker: Google certificates unreachable | 503 `auth_unavailable`, retryable | `auth.InvokerAuthUnavailableError` |
| Worker: unknown job | 200 `unknown_job` | `process_job_request` |
| Worker: job done, failed, paused, cancelled, attempts used, leased elsewhere, superseded | 200 with that `result` | `process_job_request` |
| Worker: sibling job holds the task lease | 409 `task_busy`, retryable | `processor.task_lease_held` |
| Worker: transient step failure or step budget exceeded | job released; 503 `retry`, retryable | `process_job_request` |
| Worker: attempts exhausted by this failure | 200 `attempts_exhausted`, job `failed` | `processor.release_after_failure` |
| Worker: retryable model-capacity busy | job released with its attempt refunded; 503 `retry` | `ModelBudgetBusy(retryable=True)` |
| Step: stale token, revision, lease or state | rollback; `StaleLeaseError`; the job answers `superseded` | `durable_step._commit` |
| Step: authority denied | rollback; `StepAuthorityError`; the worker records a failure | `durable_step._execute` |
| Step: limit | rollback; stop persisted; `BudgetExhaustedError` | `durable_step._execute` |
| Step: reused step id, changed intent, corrupt record | `StepConflictError`; nothing committed | `durable_step._commit` |
| Projection: corrupt or inconsistent step | step marked `reconciliation_required`; error name logged | `task_projection._recover` |
| Reconcile: no dispatcher | 503 `dispatch_not_configured` after earlier passes | `service.reconcile` |
| Reconcile: research or purge pass fails | recorded; later passes run | `research_reconcile`, `purge_deleted_originals` |
| Reconcile: follow-up or expiry pass raises | 500; no later pass in that call | `service.reconcile` |
| Dispatch failure after commit | `dispatch_error` recorded; job stays `queued`; the request is not failed | `dispatch.dispatch_job` |
| Model: privacy guard fails | `ModelPrivacyUnavailable`; the job ends in the failure ledger | `privacy.private_sdk` |
| Model: rate missing, expired, other region; no exact count | `ModelBudgetUnavailable` | `litellm_provider.plan_completion` |
| Model: counter throttled or down | `ModelBudgetBusy(retryable=True)` | `task_provider.complete` |
| Model: rejected before running | reservation released, code stored | `failure.no_execution_code` |
| Model: any other failure | reservation uncertain | `task_provider.complete` |
| Model: finish reason not `stop` | `ModelBudgetUnavailable`; usage kept | `task_provider._complete_result` |
| Mock provider requested in production | `RuntimeError` at build | `factory.build_provider` |
## Testing Strategy
### Existing tests mapped to requirements
| Requirement | Tests |
|---|---|
| 1 Task record | `test_task_tree.py` (12), `test_task_controls.py` (9) cover state and fields indirectly; no test of the state set itself |
| 2 Limits | `test_runtime_budget_stops.py::test_impossible_task_tokens_stop_before_counting…`, `test_zero_task_cost_stops_before_generation…`, `test_narrowed_message_permission_is_rechecked_before_reserving_capacity`; `test_lease_guards.py::test_current_owner_and_mandate_limits_are_rechecked_for_bound_work` |
| 3 Task tree | `test_task_tree.py::test_requests_share_ancestor_budget_and_retries_do_not_spend_again`, `test_child_limits_and_recipient_cycles_cannot_widen_authority`, `test_parent_controls_preserve_independently_paused_children`, `test_concurrent_sibling_messages_cannot_overspend_the_root` |
| 4 Hops and cycles | `test_task_tree.py::test_unbound_branches_cannot_repeat_recipient_or_expand_granted_hops`; `test_runtime_budget_stops.py::test_http_hop_exhaustion_stops_parent_without_creating_a_child`, `test_invalid_child_allowance_does_not_stop_a_parent_with_remaining_depth`, `test_repeated_recipient_creation_stops_only_the_affected_parent`, `test_repeated_recipient_send_stops_leaf_without_consuming_ancestor_capacity` |
| 5 Lifetime | `test_task_tree.py::test_lifetime_sweep_stops_paused_subtrees_without_an_owner_cancel`, `test_reply_after_deadline_is_archived_and_stops_pending_jobs`, `test_expiry_during_generation_never_releases_a_reply_or_review`, `test_expired_work_is_stopped_before_calling_the_model`, `test_review_cannot_release_after_ancestor_deadline`, `test_parent_resume_expires_an_overdue_branch_without_reviving_it`; `test_worker_service.py::test_reconcile_expires_task_before_any_redispatch` |
| 6 Controls | `test_task_controls.py` (all 9); `test_task_budget_wait.py::test_budget_wait_cascades_without_replacing_an_independent_owner_pause`; `test_restart_recovery.py::test_cancellation_blocks_further_dispatch` |
| 7 Limit stops, budget waits | `test_durable_step.py::test_budget_exhaustion_expires_task`, `test_budget_expiry_survives_caller_rollback`; `test_task_budget_wait.py` (17); `test_runtime_budget_stops.py` (15) |
| 8 Leases | `test_lease_guards.py::test_live_task_lease_cannot_be_stolen_and_expired_token_cannot_commit`, `test_concurrent_task_lease_claims_have_one_winner`, `test_lease_acquisition_does_not_commit_pending_application_output`, `test_lease_is_rechecked_after_waiting_for_shared_quota_locks`; `test_durable_step.py::test_property_only_matching_token_commits` |
| 9 Guarded commit | `test_durable_step.py::test_guarded_step_commits_and_advances_revision`, `test_stale_lease_cannot_commit`; `test_lease_guards.py::test_stale_guard_discards_staged_application_writes[False/True]`; `test_private_step_ledger.py::test_failed_task_guard_never_invokes_the_application_writer`, `test_failure_after_staged_outputs_rolls_back_step_and_authority`; `test_professional_step_ledger.py::test_failed_task_guard_cannot_stage_review_or_timeline`, `test_failure_after_outputs_rolls_back_every_application_row` |
| 10 Authority proofs | `test_private_step_ledger.py::test_private_commit_binds_task_job_authority_outputs_and_projection`; `test_professional_step_ledger.py::test_authority_or_input_change_during_generation_prevents_output[...]` (7); `test_review_step_ledger.py::test_stale_generation_bindings_produce_invalidation_not_approval[...]` (5) |
| 11 Replay and conflict | `test_durable_step.py::test_reused_step_id_with_changed_input_rejected`, `test_idempotent_replay_of_same_step_is_noop`, `test_action_identity_cannot_move_to_another_step`; `test_lease_guards.py::test_same_input_hash_cannot_mask_changed_step_or_action_intent[0..3]`, `test_exact_replay_discards_new_staged_output_and_preserves_cancellation`, `test_legacy_step_without_a_full_intent_hash_cannot_be_blindly_replayed`, `test_corrupted_recorded_action_cannot_be_recreated_on_replay`, `test_action_key_cannot_be_taken_by_a_different_task`, `test_local_step_id_can_be_used_by_different_tasks`; `test_private_step_ledger.py::test_exact_replay_uses_recorded_output_without_callbacks` |
| 12 Step ledgers | `test_private_step_ledger.py` (9), `test_professional_step_ledger.py` (12), `test_review_step_ledger.py` (11) |
| 13 Outbox | none for dispatch; `test_lease_guards.py` covers key identity only; `test_task_budget_wait.py::test_wait_fences_jobs_holds_late_replies_and_preserves_uncertain_dispatch` covers the stop status |
| 14 Projection | `test_private_step_ledger.py::test_crash_after_commit_recovers_projection_without_regeneration`, `test_corrupted_projection_input_is_held_without_rerunning_work`, `test_old_projection_never_overwrites_a_newer_task_revision`; `test_professional_step_ledger.py::test_post_commit_crash_repairs_projection_without_new_spend`; `test_worker_failure_ledger.py::test_committed_failure_projection_recovers_without_generation`, `test_denial_projection_rejects_even_consistently_hashed_output_fields` |
| 15 Failure ledger | `test_worker_failure_ledger.py` (12) |
| 16 Jobs | `test_processor.py::test_message_and_job_commit_together`, `test_duplicate_send_processes_once`; `test_network_dispatch.py` (3) |
| 17 Claim and release | `test_processor.py::test_worker_crash_then_takeover_without_duplicate`, `test_live_lease_cannot_be_stolen`, `test_unpublished_recipient_fails_job_cleanly`; `test_worker_service.py::test_live_lease_is_a_noop_and_expired_lease_is_reclaimed`, `test_transient_failure_is_retryable_and_releases_the_lease`, `test_temporary_budget_busy_does_not_use_up_attempts`, `test_exhausted_attempts_fail_terminally_with_2xx`; `test_private_step_ledger.py::test_private_job_without_a_recorded_lifetime_cannot_acquire_a_lease`, `test_live_task_lease_is_not_stolen_or_counted_as_a_job_attempt` |
| 18 process-job | `test_worker_service.py::test_valid_wake_processes_job_end_to_end`, `test_wake_from_wrong_queue_or_for_other_job_is_refused`, `test_duplicate_delivery_yields_one_output`, `test_a_wake_that_loses_the_task_lease_is_retried_not_dropped`, `test_unknown_model_execution_is_not_repeated_by_a_delivery_retry` |
| 19 Limits | `test_worker_service.py::test_worker_limits_are_validated`; `test_deployment.py` |
| 20 Reconcile | `test_worker_service.py::test_dispatch_failure_keeps_request_and_reconcile_redispatches`, `test_reconcile_replaces_expired_lease_wake_with_new_name`, `test_reconcile_expires_task_before_any_redispatch`, `test_dispatch_not_configured_is_explicit`; `test_research_api.py::test_reconcile_sweep_resumes_waits_and_picks_up_published_text`, `test_reconcile_failure_is_isolated`; `test_documents_jobs.py::test_blocked_scanner_waits_and_reconcile_rewakes` |
| 21 Dispatch | `test_worker_service.py::test_send_commits_job_then_dispatches_once`, `test_rolled_back_send_dispatches_nothing`, `test_cloud_tasks_dispatcher_builds_authenticated_named_task`, `test_cloud_tasks_duplicate_name_is_dedupe_and_errors_raise`, `test_local_dispatcher_drives_worker_through_api_send`, `test_dispatch_not_configured_by_default`, `test_production_refuses_development_dispatcher_and_tokens` |
| 22 Auth | `test_worker_service.py::test_worker_rejects_missing_wrong_audience_and_unlisted_invoker`, `test_unconfigured_worker_auth_refuses_everything`, `test_google_signed_token_is_verified_with_google_auth`, `test_cloud_run_redacted_signature_requires_explicit_iam_trust`, `test_production_refuses_development_worker_token` |
| 23 Timers | none for the sweep as a timer; follow-ups and research waits are tested in their own specs |
| 24 Recovery | `test_restart_recovery.py` (2); `test_processor.py::test_worker_crash_then_takeover_without_duplicate`; `test_task_controls.py::test_late_peer_reply_is_archived_and_cannot_restart_cancelled_work`, `test_cancellation_during_model_call_rolls_back_late_review_and_timeline`; `test_lease_guards.py::test_expiry_during_generation_preserves_usage_but_rolls_back_the_review` |
| 25 Wake-time revalidation | `test_task_controls.py::test_resume_rechecks_revoked_disclosure_permission`; `test_lease_guards.py::test_current_owner_and_mandate_limits_are_rechecked_for_bound_work`; `test_worker_failure_ledger.py::test_revoked_peer_mandate_cannot_become_a_positive_authority_receipt` |
| 26 Route and roles | `test_llm_provider.py::test_factory_refuses_mock_in_production`, `test_factory_defaults_to_litellm`, `test_litellm_routes_to_configured_regions`, `test_bedrock_uses_google_identity_federation_when_a_role_is_set`; `test_deployment.py` (53) |
| 27 Wrapper and plan | `test_llm_provider.py::test_budget_count_uses_exact_model_and_deployment_routing`, `test_budget_plan_rejects_fallback_estimates_and_different_models`, `test_task_rate_configuration_is_required_and_must_not_be_expired`, `test_a_throttled_count_is_a_wait_and_a_rejected_one_is_not`; `test_provider_failures.py` (39) |
| 28 Privacy guard | `test_provider_privacy.py` (32) |
| 29 Failure classes | `test_provider_failures.py::test_definitive_rejections_are_classified`, `test_unknown_outcomes_are_not_classified_as_no_execution`, `test_throttling_and_outages_are_transient`, `test_rejections_and_unknown_errors_are_not_transient` |
| 30 Structured retry | `test_provider_privacy.py::test_structured_retry_does_not_send_another_payload_after_a_hook_is_added`; no test of the 3-attempt bound or the retry message |
| 31 LangGraph | `test_conversation_checkpoint.py` (in `personal-agent`): `test_fabricated_graph_projection_cannot_choose_a_node_or_candidate` |
| 32 B01 to B28 | see "B01 to B28 mapping" |
### Coverage gaps to close
- No test of the sweep's order, or that a raise in the follow-up or expiry pass stops the dispatch pass (Requirement 20.2, 20.10).
- No test that a deadline-less legacy task's job stays queued without using an attempt across a sweep (Requirement 17.4). The private-step test covers only the lease.
- No test of an outbox dispatcher, because none exists (Requirement 13.6 to 13.9). B03 and B04 stay unproven for external effects.
- No test that `schedule_time` reaches the Cloud Tasks task through `dispatch_job` (Requirement 21.10).
- No test of the 3-attempt structured retry bound, the retry message content (no input values) or the task-bound schema-in-prompt path (Requirement 30).
- No test that `LiteLLMProvider.complete_structured` disables hidden retries (the test for `complete` does).
- No test that resume uses the same date rule as the permission check (Requirement 6.9, Open question 10).
- No test that `POST /v1/agent-tasks` rejects a non-aware `expires_at` over HTTP.
- No test that the API process never imports or calls a model provider (Requirement 26.13).
- No HTTP test of `GET /v1/agent-tasks` paging (`after_id`, `limit`, `mandate_id`).
- No test of the stop from a retryable `ModelBudgetBusy` through the reconcile path.
### Correctness properties
The properties are in the top-level "Correctness Properties" section above. The task list adds the Hypothesis tests.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Line numbers are at HEAD `d4ea196`.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1, 1.3 to 1.5, 1.7, 1.8 | Built | `models/durable.py:37` `DurableTask`; `task_service.py:223` `create`; `:312` `coordination_task`; `task_projection.py:26` `project` | none |
| 1.6 | Built | `task_service.create` (agent owner and status, matter lock) | none |
| 1.9 | Built | `workers/service.py` ends the request after the commit; no background loop | none |
| 1.2 | Partial | `TASK_STATES` has 11; `EXECUTABLE` includes `waiting_for_agent` and `scheduled` | Nothing writes `waiting_for_agent` or `scheduled` (Open question 5) |
| 2.1 to 2.6 | Built | `task_service.create`, `reserve_message`, `validate_permissions`; `config.py` defaults | none |
| 2.7 | Built | usage-budgets called from `durable_step` and `TaskModelProvider` only | none |
| 3.1 to 3.7 | Built | `task_service.task_chain:83`, `descendants:198`, `create`; `test_task_tree.py` | none |
| 3.8 | Built | `network.py` list/get use `owner_user_id`; `_task_response` | none |
| 4.1 to 4.5 | Built | `task_service.create`, `stop_for_limit`; `test_runtime_budget_stops.py` | none |
| 4.6 | Partial | Task hop depth is checked only in `create` with a parent. No runtime code creates a child; only `POST /v1/agent-tasks` does | The audit's doubt "max_hop_depth may be unenforced" is answered: it is enforced where children are made, and those exist only through the API route (Open question 8) |
| 5.1 to 5.3, 5.5, 5.6, 5.8, 5.10, 5.11 | Built | `task_service.create`, `validate_task`, `expire_tree:550` | none |
| 5.4 | Built | `coordination_task` | `AgentMandate.expires_at` is never set, so the branch never runs (see `consent-and-agent-network` Open question 1) |
| 5.7 | Built | `expire_due_tasks:567`; `service.reconcile` | none |
| 5.9 | Built | `reserve_message` gives a deadline-less root the default; no other extension | none |
| 6.1 to 6.8, 6.11, 6.13, 6.14 | Built | `task_service.pause:459`, `cancel:482`, `_resume:595`, `_stop_effects:424`; `network.py` routes | none |
| 6.9, 6.10 | Built | `_resume` rechecks ancestors, deadlines, agent, mandates, wait | Mandate expiry uses `date.today()` here and database time in `validate_permissions` (Open question 10) |
| 6.12 | Built | `network.resume_task` dispatches `queued` jobs for message and conversation origins | Builder and follow-up jobs are not re-dispatched by the route; the sweep wakes them |
| 7.1 to 7.4 | Built | `task_service.stop_for_limit:510` | none |
| 7.5 to 7.8 | Built | `task_budget_wait.stage_wait:176`, `stop_guard:125`, `validate_wait:263`; `test_task_budget_wait.py` | none |
| 7.9, 7.10 | Built | `TaskResponse.stop_reason`; budget rules in `usage-budgets` | The app's display of the reason is outside this spec |
| 8.1 to 8.4, 8.6 to 8.12 | Built | `lease.py:36` `acquire_lease`, `:77` `_claim`; `processor._take_lease:142`; `test_lease_guards.py` | none |
| 8.5 | Partial | `worker_lease_seconds` = 300; no renewal code | A step longer than 240 s cannot run (Open question 7); the design relies on splitting |
| 9.1 to 9.13 | Built | `durable_step._commit:237` | Model reservations are outside the step by design (stated in 9.1) |
| 10.1 to 10.7 | Built | `durable_step._commit` proof checks; `AuthorityDecision` | none |
| 10.8 | Built | Each ledger owns its proof (`private_step.py`, `professional_work.py`, `review_receipts.py`) | none |
| 11.1 to 11.9 | Built | `durable_step._request_hash:117`, `_commit` replay branch; `test_lease_guards.py` | none |
| 12.1 to 12.8 | Built | `private_step.authorize:12`; `professional_work.commit_result`; `review_receipts.receipt_valid` | none |
| 13.1 to 13.5 | Partial | `OutboxEvent` model; `_commit` insert; `_stop_effects`, `_resume` statuses | No caller sets `outbox_type`; the row path is unused in production |
| 13.6 to 13.12 | Not built | no code moves a row to `dispatching` or `delivered` | Dispatch claim, action hash and dispatch identity, reconciliation, receipt lease check (Open question 4). Needed before the first external effect |
| 14.1 to 14.9 | Built | `task_projection.py`; `test_private_step_ledger.py`, `test_professional_step_ledger.py` | none |
| 14.10 | Built | No graph saver exists | none |
| 15.1 to 15.9 | Built | `worker_failure.py:62` `record`, `:116` `reconcile_exhausted`; `test_worker_failure_ledger.py` | none |
| 16.1 to 16.10 | Built | `models/durable.py` `ProcessingJob` constraints; `processor.enqueue_for_message:65`, `stage_completion:230` | none |
| 17.1 to 17.3, 17.5 to 17.12 | Built | `processor.py` | none |
| 17.4 | Built | `_take_lease` takes a short lease and closes the job through `worker_failure.record` when the chain has no deadline | `test_failure_event_and_sweep.py::test_task_without_deadline_fails_once_and_is_not_woken_again` |
| 18.1 to 18.14 | Built | `workers/service.py:86` `process_job_request`, `:222` `process_job` | none |
| 19.1 to 19.5 | Built | `config.py` `_check_worker_limits`; `infra/cloud-run/worker-service.yaml` (`minScale: 0`, `timeoutSeconds: 300`) | Live validation of the limits is task 3.7 evidence and is not done |
| 20.1 to 20.9 | Built | `service.py:243` `reconcile`; `dispatch.reconcile:314` | none |
| 20.10 | Built | `service.isolated_pass` wraps the follow-up and expiry passes; errors in `sweep_errors` | `test_worker_service.py::test_reconcile_passes_are_isolated_and_ordered` |
| 21.1 to 21.9, 21.11 to 21.13 | Built | `dispatch.py` | none |
| 21.10 | Partial | `Wake.schedule_time`, `CloudTasksDispatcher.build_task` | No caller supplies a schedule time (Open question 1) |
| 22.1 to 22.9, 22.11 | Built | `workers/auth.py:118` `verify` | Live check of the redacted-signature forwarding on this project is still task 10.11 evidence |
| 22.10 | Built | `deployment.deployment_errors` (worker component) | none |
| 23.1, 23.3 to 23.5, 23.7, 23.8 | Built | `delegation_followup.enqueue_due:120`; `research.service.resume_due:333`; `expire_due_tasks` | Timing resolution is the sweep cadence, one minute in the reference setup |
| 23.2, 23.6 | Built (as written) | no general timer | Old task 3.4 is not met as written (Open question 1) |
| 24.1 to 24.10 | Built | `test_restart_recovery.py`, `test_processor.py`, `test_task_controls.py` | Live browser-close and restart proof under real Cloud Run is task 3.7 evidence and is not done |
| 25.1 to 25.6, 25.8 | Built | `task_service.validate_task`, `validate_permissions`, `validate_peer_request`; `processor.process` | none |
| 25.7 | Partial | Source freshness and memory revisions are checked by the owning services at commit (`research.service.require_authority`, `conversation_work.require_personal_authority`) | There is no single runtime hook that makes a step without such a check fail; each owner must supply it |
| 26.1 to 26.6, 26.10 to 26.13 | Built | `litellm_provider.py`, `factory.py:17`, `deployment.py:39` | none |
| 26.7, 26.8, 26.9 | Partial | `_routing_kwargs`; `deployment_errors` requires `eu-north-1` | No code checks that a deployed Bedrock string is an `eu.` profile (Open question 3) |
| 27.1 to 27.11 | Built | `llm/base.py`, `task_provider.py:60` `complete` | none |
| 27.12 | Built | `usage-budgets` | none |
| 28.1 to 28.8 | Built | `privacy.py:34` `private_sdk`; `test_provider_privacy.py` | none |
| 29.1 to 29.7 | Built | `failure.py:66` `no_execution_code`, `:37` `transient` | none |
| 30.1 to 30.5, 30.7 | Built | `litellm_provider.py:208` | No test of the bound; `num_retries` not pinned on this path (Open question 12) |
| 30.6 | Built | `task_provider.py:163` | none |
| 31.1 to 31.6 | Built (as written) | `agents/conversation.py` (`checkpointer=False`) | `stack.md` says LangGraph for all agent state machines with `AsyncPostgresSaver` and `interrupt()`. The code differs (Open question 2) |
| 32.1, 32.2 | Built | B01, B02 tests named above | none |
| 32.3, 32.4 | Not built | no outbox dispatcher | B03 and B04 cannot pass for external effects until Open question 4 is answered |
| 32.5 to 32.7 | Partial | See "B01 to B28 mapping" | The other scenarios are owned elsewhere and have no executed test |
### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.
1. `release_after_failure` for a job with a bound task and attempts used goes through `worker_failure.record`; for other jobs it updates the row directly and sets the outcome `failed` with a fixed reason.
2. `claim_next` ignores the job kind and the task lease rules for jobs with no task. It is for tests and the development runner only.
3. The structured-output retry on the raw provider sends the earlier answer back to the model as an assistant message, which can contain private text. The same happens on the task-bound path. Both stay inside the privacy-guarded route.
4. `acquire_lease` validates mandate permissions only when the root has a mandate. A private task has no mandate and relies on `require_personal_authority` at commit.
5. `LocalHttpDispatcher.dispatch` blocks until the worker finishes. In development the API request waits for the job.
6. `stop_for_limit` for `hops` is exceeded only when the task's `max_hop_depth` is 0, and for `cycle` only when the named recipient is in the chain. An unrelated limit error leaves the task running.
7. `expire_due_tasks` commits once to release its read before it stops each task, so a crash between two stops leaves later tasks for the next sweep.
8. The worker answers `waiting` (200) for a blocked document stage, so Cloud Tasks does not retry it. The sweep is the only retry.
9. `mock_provider` is allowed in staging by the factory. Only the deployment check (`llm_provider == litellm`) refuses it there.
## B01 to B28 mapping
These are acceptance scenarios from `docs/11` section 8, not executed tests. Old task 10.13 runs them. This table says which scenarios this spec carries, which requirements the others lean on, and who owns the rest. It is the roadmap's gate list for the runtime.
| ID | Owner | Durable-runtime requirements it relies on | Executed test today |
|---|---|---|---|
| B01 | durable-runtime | 8, 9, 11 | `test_durable_step.py::test_stale_lease_cannot_commit`; `test_lease_guards.py::test_stale_guard_discards_staged_application_writes` |
| B02 | durable-runtime | 11, 14 | `test_private_step_ledger.py::test_crash_after_commit_recovers_projection_without_regeneration`; `test_professional_step_ledger.py::test_post_commit_crash_repairs_projection_without_new_spend` |
| B03 | durable-runtime | 6, 13 | Stop handling of outbox statuses only; no dispatcher |
| B04 | durable-runtime | 11, 13, 29 | Duplicate id with changed content: `test_lease_guards.py::test_same_input_hash_cannot_mask_changed_step_or_action_intent`. Provider-acceptance race: none |
| B05 | professional-agent-builder / legal-research | 10 (authority proof) | none |
| B06, B07, B08 | legal-research (admission) | 9, 10 | none; B08 releases only independent findings through one guarded commit |
| B09 to B12 | `screening-and-consultation`: B09 its Requirement 10; B10 its Requirements 5, 8, 12; B11 its Requirement 12 and Open question 2; B12 its Requirement 9 | `durable` 6 (invalidate pending disclosures), 25 | `test_conflict_screening.py` exists (38 tests) and carries no B label; `screening-and-consultation` task 1.5 labels them |
| B13 to B16 | private-documents | 25 (selected reading rechecked at commit), 6 (invalidate dependents) | none |
| B17 to B20 | professional-agent-builder | none | none |
| B21 to B24 | legal-research | 25 (source freshness), 14 | none |
| B25 to B28 | roadmap / legal-research (release quality) | 25 | none |
## Differences from the old spec
1. **Task states.** The old R12 and docs/08 list `waiting_for_agent` and `scheduled` as states. The code defines them and never writes them. Timed work lives in follow-up and research tables. This spec records both facts and asks (Open question 5).
2. **Task record.** docs/08 section 6 shows `pending_message_ids`, `completed_action_ids`, `next_wake_at`, `wake_reason` and `memory_snapshot_refs`. The code has none of them. Pending work is the queued jobs and held receipts. Completed actions are step rows. R12.1 is therefore "Built" for goal, plan version, checkpoint, mandate and budgets, and met by derivation for the rest.
3. **Timer wakes.** Old task 3.4 asks for event and timer wakes. The code has event wakes (Cloud Tasks per job) and sweep-driven timers only. Requirement 23 states this (Open question 1).
4. **Outbox.** Old R22.4 and docs/11 require a fenced dispatch claim and reconciliation. The code records outbox intents and nothing consumes them. Requirement 13 states the rule; the gap is Not built.
5. **Graph saver.** The old design and stack.md say `AsyncPostgresSaver` for graph persistence. The code has no saver. Its progress view is `task_projections`, built from the step ledger. Requirement 31 states the code (Open question 2).
6. **Authority revision.** docs/11 step 1 compares an authority revision in the guarded update. The code rechecks authority under lock just before the update, through `authorize()`, and has no authority revision column.
7. **Budget in the step.** docs/11 step 3 reserves capacity in the step's transaction. The code charges message cost in the step and reserves model capacity in separate sessions, so a rolled-back step keeps a paid or uncertain call on record. Requirement 9.1 and 27 state this.
8. **Heartbeat.** The audit mentions a lease heartbeat. There is none. The step budget is shorter than the lease instead (Requirement 8.5).
9. **Region.** Steering and code now agree (D50, 2026-11-12; commit 4a88c95 updated stack.md from `us-east-1`). D37 and D39 say `eu-north-1`, EU inference profiles and Vertex `global`. This spec states the decisions (Open question 3, decided).
10. **Error body.** The sibling spec `consent-and-agent-network` describes the problem body as `{status, code, detail, retryable}`. `app/core/problem.py` produces `{code, message, retryable, correlation_id}`, with the status in the HTTP status line. This spec uses the real shape. The consent spec's text has since been corrected to the code's shape (roadmap conflict C17, resolved).
11. **Old task ticks.** The old `tasks.md` leaves 3.3 to 3.8 unchecked although most of it is built. This spec's `tasks.md` lists only work that remains.
12. **Old R10.5, R12 and R22 split.** R12 and R22 are here. R10.5's "explain the limit" text and the client's view of a stopped task belong to `consent-and-agent-network` and `personal-agent`. The stop and its reason are here.
