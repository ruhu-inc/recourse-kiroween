# Requirements Document
## Introduction
This feature covers how the platform admits, reserves and accounts every model call and every agent message against limits. It is the resource side of the platform. It decides whether a call or message may start, how much it holds while it runs, and what it costs when it ends.
The old spec had two lines on this area (R16.6 and R12.5). The code is much larger: about 5,400 lines in `app/services/model_*.py`, `budget_policy.py`, `message_budget.py` and `task_budget_wait.py`. This spec is written from the code.
The feature has five parts:
1. **Model calls.** Each task-bound model call is admitted, reserved at an approved rate ceiling, executed, and then settled, released or held as `uncertain`.
2. **Limits.** A call must fit its task chain, a per-task and per-day call cap, and shared daily allowances for the platform, the user and the organisation. Owners can lower these limits for themselves.
3. **Messages.** Each agent message is admitted against sender-owned daily quotas. A refused message stops its task into a budget wait that only an explicit owner resume can end.
4. **Operator accounting.** Operators resolve uncertain usage, record late usage, review disputes, rebuild missing allocations and repair ledger balances. All of it is append-only and never refunds.
5. **Reporting.** Owners read their limits and today's use. Operators read call receipts. The capability report shows the configured limits and rate state.
The users are:
- The **owner** of a personal or professional agent: a person, or an organisation member with the `manage_budget` permission.
- The **operator**, a platform operator listed in `OPERATOR_SUBJECTS`.
- The **worker**, which runs model calls for a job under a lease.
The feature starts when a worker asks its task model provider for a completion, or when a sender asks to stage a message. It ends when the call is settled, released or held, or when the message is admitted or refused.
This feature hands off to other specs. It references them and does not specify them:
- `durable-runtime`: task states, leases, fencing, pause, resume, cancel and expiry. Also the task limit stop (`stop_for_limit`), the reconcile sweep and legacy tasks without a deadline. This feature reports that a limit was hit and keeps the budget wait evidence. The task transitions are theirs.
- `consent-and-agent-network`: the mandate and the limits the client confirmed (`max_messages`, `max_tokens`, `max_cost_usd_nanos`, `max_model_calls`, hop depth). This feature only reads them from the task. The mandate message count (`inbox._reserve_budget`) stays there.
- `professional-agent-builder` and `professional-agent-runtime`: the published delegation policy limits (`per_task`, per day) and `delegation_runtime.budget_check`. They set and check policy limits. This feature runs the platform-level accounting beside them.
- `identity-and-organisations`: the `manage_budget` permission, memberships and agent ownership. This feature checks the permission and does not define it.
- `personal-agent`: private conversation requests copy the task limits. This feature accounts their model calls.
- `legal-research`: research planning and assessment use the task model provider. This feature accounts those calls.
- `operations`: rate refresh, deployment checks and the operator console. This feature defines what a rate record must contain and what refuses a call.
- `legal-agents`: legal-work budgets (R33) and bulk-review staged budgets (R37.4) are post-P0 and owned by the drafted, unscheduled `legal-agents` spec (its Requirements 5 and 9.4; roadmap Requirement 20.3; D51). They extend this feature's reservation and ancestry and do not appear here.
Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust and product rules, the requirement states the rule and the gap is listed there.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Task chain**: A durable task and all its ancestors up to the root. A model call charges every task in its chain.
- **Task model provider**: `TaskModelProvider` in `app/llm/task_provider.py`. Every task-bound model call goes through it.
- **Rate record**: An entry in `MODEL_BUDGET_RATES` (`ModelBudgetRate`): location, input and output USD nanos per token, a source, and `valid_until`.
- **Rate ceiling**: The per-token upper rate from a rate record. It is an approved upper bound, not an invoice.
- **Plan**: A `CompletionPlan`. It holds the model, location, counted input tokens, max output tokens, rate ceilings, source and rate expiry.
- **Receipt**: A `model_calls` row (`ModelCall`). It is the durable record of one reservation and its outcome.
- **Call key**: The position of a call within a job. It is the sequence number of the call (`"0"`, `"1"`, …).
- **Reservation**: Counted input tokens plus max output tokens, and their cost at the rate ceilings, held on the task chain and the allowance rows until the call ends.
- **Receipt state**: One of `reserved`, `settled`, `uncertain`, `exceeded`, `reconciled`, `usage_disputed` or `no_execution`.
- **Allowance**: A `model_allowances` row for one scope and one UTC day. Scopes are `platform`, `user:<id>` and `organisation:<id>`.
- **Scope key**: The text key of a scope, for example `user:<id>`.
- **Admission day**: The UTC date on which a call was admitted. A call settles against the allowance rows of that day.
- **Call link**: A `model_call_allowances` row. It ties a receipt to the allowance rows it was admitted against.
- **Allocation status**: `bound` (linked and hash-checked), `disputed`, or `unassigned` (no proven link).
- **Admission evidence**: The immutable `model_admissions` row saved with the reservation.
- **Accounting session**: A database session separate from the session that commits application output.
- **Owner budget policy**: A versioned owner limit for tokens, cost and optionally model calls. It is stored in `model_budget_policies` and `model_budget_policy_versions`.
- **Effective limit**: The lower of the platform limit, the allowance row and the owner policy.
- **Message allowance**: A `message_allowances` row for one scope and one UTC day.
- **Message admission**: A `message_admissions` row, with one `message_admission_scopes` row per scope charged.
- **Sender guard**: A `message_sender_guards` row. A conditional update on it fences message admission.
- **Budget wait**: A `task_budget_waits` row. It records why a task stopped for a message limit.
- **Budget resume**: A `task_budget_resumes` row. It records the owner's explicit resume of a budget wait.
- **Operator**: A principal whose auth subject is in `OPERATOR_SUBJECTS`.
- **Evidence reference**: An operator-supplied pointer (`evidence_reference`) and SHA-256 (`evidence_sha256`) to proof held outside the application.
- **Problem response**: The JSON error body from `app/core/problem.py`: `code`, `message`, `retryable` and `correlation_id`.
## Requirements
### Requirement 1: Approved rate records
**User Story:** As the platform owner, I want every model call priced at a reviewed upper rate that expires, so that cost limits are never set from a guess.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL price a reservation only from a rate record in `MODEL_BUDGET_RATES` for the exact model ID in use.
2. THE Recourse_Platform SHALL require each rate record to carry a location, an input rate, an output rate, a source text and an expiry time.
3. IF the model has no rate record, or the record has expired, THEN THE Recourse_Platform SHALL refuse the call before counting tokens with `ModelBudgetUnavailable`.
4. IF the record's location differs from the configured Vertex location or AWS region for that model, THEN THE Recourse_Platform SHALL refuse the call.
5. WHEN a plan's rate expires before admission completes, THE Recourse_Platform SHALL refuse the reservation and leave no mutation behind.
6. THE Recourse_Platform SHALL treat an empty `MODEL_BUDGET_RATES` as "task-bound model execution is unavailable" and SHALL NOT treat it as free.
7. WHEN the deployment environment is `staging` or `production`, THE Recourse_Platform SHALL refuse to start a component whose primary, bulk or fallback model has no current rate record for its region.
8. THE Recourse_Platform SHALL label cost as "approved upper rates; not provider invoices" wherever it reports cost.
_Traces to old spec: none in the old R-numbers; docs/06 D39 item 4; old tasks 3.6_
### Requirement 2: Reservation before the provider call
**User Story:** As the platform owner, I want every call to hold its worst-case size before it runs, so that no call can spend more than was admitted.
#### Acceptance Criteria
1. WHEN the task model provider is asked for a completion, THE Recourse_Platform SHALL obtain an exact provider token count of the input before it reserves anything.
2. IF the provider cannot give an exact count, THEN THE Recourse_Platform SHALL refuse the call and SHALL NOT use an estimate.
3. IF the token counter is throttled or temporarily unreachable, THEN THE Recourse_Platform SHALL raise a retryable `ModelBudgetBusy` with nothing reserved.
4. THE Recourse_Platform SHALL reserve counted input tokens plus the output cap as tokens, and counted input times the input ceiling plus the output cap times the output ceiling as cost.
5. THE Recourse_Platform SHALL cap the output at the lowest of the caller's cap, `task_max_output_tokens` (or `builder_max_output_tokens` for a builder job), and what the remaining task, allowance and owner-policy balances allow after the input.
6. IF the narrowed output cap is below one token, THEN THE Recourse_Platform SHALL refuse the call with `ModelBudgetBusy` when outstanding reservations hold the balance, and with `ModelBudgetUnavailable` when the balance is spent.
7. THE Recourse_Platform SHALL add the reservation to every task in the chain and to every allowance row in the same transaction that writes the receipt.
8. THE Recourse_Platform SHALL save the reservation before it calls the provider.
9. THE Recourse_Platform SHALL pass the narrowed output cap to the provider as its maximum output.
_Traces to old spec: R16.6 (model part); old tasks 3.6, 6.7_
### Requirement 3: Admission is separate from application output
**User Story:** As the platform owner, I want a paid or uncertain call to survive any rollback, so that a failed step cannot hide spend.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL write reservations, settlements and releases in an accounting session separate from the session that commits application output.
2. IF the accounting session holds unrelated unsaved application edits, THEN THE Recourse_Platform SHALL refuse to commit and SHALL roll back.
3. WHEN a reservation is admitted, THE Recourse_Platform SHALL check in one conditional update that the job lease, the task fence and revision, the task and ancestor lifetimes, the rate expiry and the UTC day are all still current.
4. IF the conditional update matches no row, THEN THE Recourse_Platform SHALL reserve nothing and SHALL raise a lease error.
5. WHEN a reservation is admitted, THE Recourse_Platform SHALL save the immutable admission evidence in the same transaction as the receipt. The evidence SHALL hold the call, the chain, the allowance scopes, the owner policies bound and the check time.
6. THE Recourse_Platform SHALL NOT advance the task revision or extend any lease while it admits a call.
7. IF the admission evidence is missing or does not match the receipt, THEN THE Recourse_Platform SHALL keep the accounted usage and SHALL withhold the cached model output.
8. THE Recourse_Platform SHALL treat an admission as permission to reserve and run a model call only. It SHALL NOT treat it as legal release.
9. WHEN the task is cancelled, paused or revoked while a call is running, THE Recourse_Platform SHALL still account the call. It SHALL NOT release the output.
_Traces to old spec: R16.6 (atomic reservation); R22 (guarded commit, assigned to `durable-runtime`); old tasks 3.6, 6.7_
### Requirement 4: One call per job, lease and key
**User Story:** As the platform owner, I want a retry or a replaced worker never to buy the same answer twice, so that spend matches work.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL allow at most one receipt for each job, lease token and call key.
2. IF a worker tries to reserve a call that already has a receipt under the same job, lease and key, THEN THE Recourse_Platform SHALL refuse with a lease error.
3. IF a call key is reused with different input under the same lease, THEN THE Recourse_Platform SHALL refuse the call.
4. WHEN a settled receipt with the same job, key and input exists from an earlier lease, THE Recourse_Platform SHALL return its saved answer after checking its integrity and admission, and SHALL NOT reserve again.
5. IF the saved answer's hash does not match its text, THEN THE Recourse_Platform SHALL refuse with an integrity error.
6. IF a receipt for the same key is `reserved` under the current lease, THEN THE Recourse_Platform SHALL refuse the call as already running.
7. IF an earlier receipt for the same key is `uncertain`, `exceeded`, `reconciled` with a paid outcome, or `usage_disputed`, THEN THE Recourse_Platform SHALL refuse the call and SHALL NOT repeat inference automatically.
8. WHEN an earlier receipt is `no_execution`, or `reconciled` by an operator decision of `no_execution` with no later dispute decision, THE Recourse_Platform SHALL allow a fresh call for the key.
9. THE Recourse_Platform SHALL serve a saved answer without consuming daily call capacity.
10. THE Recourse_Platform SHALL derive the call key from the call's position in the job, so that a retried job asks for the same keys in the same order.
_Traces to old spec: none in the old R-numbers; R12.3 (no duplicate effect, assigned to `durable-runtime`); old tasks 3.6_
### Requirement 5: Task chain limits
**User Story:** As a client, I want my task's token, cost and call limits to hold, so that my agent cannot spend past what I confirmed.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL charge each model call to every task in the chain.
2. THE Recourse_Platform SHALL read each task's `max_tokens`, `max_cost_usd_nanos` and `max_model_calls` and SHALL NOT change them. These limits are set by `consent-and-agent-network` and `durable-runtime`.
3. IF a task's token or cost limit cannot hold even the smallest call, THEN THE Recourse_Platform SHALL raise a task limit error with dimension `tokens` or `cost` before it counts tokens or reserves. The task stop is `durable-runtime`.
4. IF outstanding reservations hold the rest of a task's balance, THEN THE Recourse_Platform SHALL raise `ModelBudgetBusy` and SHALL NOT expire the task.
5. WHEN a task has no explicit `max_model_calls`, THE Recourse_Platform SHALL apply `task_default_max_model_calls`.
6. IF a task's call count has reached its cap, THEN THE Recourse_Platform SHALL raise a task limit error with dimension `model_calls` before it counts tokens.
7. THE Recourse_Platform SHALL count a task's calls over the task and all its descendants, so sibling branches share the parent's count.
8. THE Recourse_Platform SHALL never let a child task enlarge a parent's explicit call limit. (Task creation enforces this in `task_service`; this feature relies on it.)
9. WHEN a model call's settled usage exceeds its reservation, THE Recourse_Platform SHALL keep the full usage, mark the receipt `exceeded`, expire the task tree and withhold the answer.
10. WHEN a task limit stops a task, THE Recourse_Platform SHALL leave the move to the stopped state, with the reason, to `durable-runtime` and SHALL NOT need a manual cancel.
_Traces to old spec: R12.5 (model tokens, cost and calls; the task state change is assigned to `durable-runtime`), R16.6; old tasks 3.6, 6.7_
### Requirement 6: Settlement
**User Story:** As the platform owner, I want each answered call recorded at its real usage, so that balances reflect what was spent.
#### Acceptance Criteria
1. WHEN the provider answers, THE Recourse_Platform SHALL settle the receipt in the accounting session before it returns the answer to the caller.
2. THE Recourse_Platform SHALL require provider-reported input tokens above zero, output tokens not below zero and the receipt's own model. It SHALL accept only the usage sources `provider_response` and `test_fixture`.
3. THE Recourse_Platform SHALL charge actual input and output tokens at the receipt's rate ceilings and SHALL release the whole reservation from the task chain and the allowance rows.
4. THE Recourse_Platform SHALL settle against the allowance rows the receipt was linked to at admission, on its admission day. A later UTC day SHALL NOT receive the charge.
5. IF the usage is missing or invalid, THEN THE Recourse_Platform SHALL mark the receipt `uncertain` with `usage_unavailable`, keep the whole reservation and refuse to return the answer.
6. IF the actual input exceeds the counted input or the actual output exceeds the output cap, THEN THE Recourse_Platform SHALL follow Requirement 5.9.
7. IF a reservation counter on any row is lower than the receipt's reservation, THEN THE Recourse_Platform SHALL mark the receipt `uncertain` with `reservation_counters_invalid`, release nothing and hold it for repair.
8. IF the receipt's allowance links are missing or no longer match their hash, THEN THE Recourse_Platform SHALL record the reported usage, mark the allocation `unassigned` and the receipt `uncertain`, and raise.
9. WHEN the receipt is already `settled` and the same result arrives again, THE Recourse_Platform SHALL change nothing. IF a different result arrives, THEN THE Recourse_Platform SHALL refuse to replace it.
10. IF the provider's finish reason is not `stop`, THEN THE Recourse_Platform SHALL keep the settled usage and SHALL NOT return the answer as a complete reply.
11. THE Recourse_Platform SHALL store only the settled answer text and its hash on the receipt. It SHALL NOT store prompts, raw responses or hidden reasoning there.
_Traces to old spec: none in the old R-numbers; old tasks 3.6_
### Requirement 7: Unknown outcomes stay uncertain
**User Story:** As the platform owner, I want a call that may have run to keep its full hold, so that capacity is never freed on a guess.
#### Acceptance Criteria
1. WHEN the provider call raises an error that is not a definitive pre-execution rejection, THE Recourse_Platform SHALL mark the receipt `uncertain` with `provider_outcome_unknown` and keep the whole reservation.
2. THE Recourse_Platform SHALL treat timeouts, disconnects after the request was sent, 5xx answers, unclassified errors and cancellation as unknown.
3. WHEN recording a settlement fails or is cancelled after the provider answered, THE Recourse_Platform SHALL mark the receipt `uncertain` rather than leave it `reserved`.
4. THE Recourse_Platform SHALL shield these writes from cancellation of the caller.
5. WHILE a receipt for a call key is `uncertain`, THE Recourse_Platform SHALL refuse to repeat that key and the job fails until an operator resolves the receipt (Requirement 19).
6. WHILE a receipt is `uncertain`, THE Recourse_Platform SHALL keep its reservation counted against the task chain and the allowance rows for every other call.
7. IF a late result for a `reserved` or `uncertain` receipt arrives, THEN THE Recourse_Platform SHALL settle it under Requirement 6.
_Traces to old spec: none in the old R-numbers; old tasks 3.6_
### Requirement 8: Definitive rejections release the reservation
**User Story:** As a client, I want a call the provider refused before doing any work to cost nothing and be retryable, so that a transient fault does not strand my request.
#### Acceptance Criteria
1. WHEN the provider returns a rejection before any inference (authentication, permission, model not found, rate limit, bad request including oversized context), or never establishes a connection, THE Recourse_Platform SHALL release the reservation and set the receipt to `no_execution`.
2. WHEN it releases, THE Recourse_Platform SHALL subtract the reservation from the task chain and from the original allowance rows, and set accounted tokens and cost to zero.
3. THE Recourse_Platform SHALL release only a receipt that is still `reserved`, and only once. A receipt in any other state SHALL stay as it is.
4. IF the original allowance rows cannot be proven, or a counter is below the reservation, THEN THE Recourse_Platform SHALL keep the receipt as `uncertain` with `allowance_binding_invalid` or `reservation_counters_invalid`.
5. IF releasing fails for any other reason, THEN THE Recourse_Platform SHALL keep the whole reservation as `uncertain`.
6. WHEN a late answer arrives for a `no_execution` receipt, THE Recourse_Platform SHALL withhold it and SHALL NOT subtract the hold again from counters other calls still use.
7. WHEN a `no_execution` receipt exists for a call key, THE Recourse_Platform SHALL allow the job to reserve that key again on a later attempt.
8. THE Recourse_Platform SHALL bound those retries by the job's attempt limit (`MAX_ATTEMPTS`, 3).
_Traces to old spec: none in the old R-numbers; old tasks 3.6_
### Requirement 9: Call limits per task and per day
**User Story:** As the platform owner, I want a cap on how many calls a task and a scope may make, so that a loop cannot spend through other limits first.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL count calls from the receipts, not from a separate counter.
2. THE Recourse_Platform SHALL count every receipt toward the task cap and the daily cap, whatever its state, including `uncertain` and `no_execution` receipts.
3. THE Recourse_Platform SHALL NOT refund a counted attempt when its reservation is released, or when an operator resolves it as `no_execution`.
4. THE Recourse_Platform SHALL NOT invent a count for a historical call.
5. THE Recourse_Platform SHALL count the daily total per allowance row from the call links, so each scope has its own count for its UTC day.
6. THE Recourse_Platform SHALL refuse a call when any applicable scope's daily count has reached the lowest of the allowance row's ceiling and the owner policy's call limit. The refusal SHALL say when the allowance resets.
7. IF an allowance row has no call ceiling, THEN THE Recourse_Platform SHALL refuse the call.
8. THE Recourse_Platform SHALL recheck the daily call cap after a lock wait, so that a limit lowered during provider counting is honoured.
9. WHEN an owner raises a call limit, THE Recourse_Platform SHALL NOT enlarge any task's own `max_model_calls`.
10. WHEN a grant carries no call limit, THE Recourse_Platform SHALL keep it unknown and SHALL still apply the server default cap.
11. THE Recourse_Platform SHALL show "admission attempts, including uncertain/no-execution calls" as the basis of the call count wherever it reports one.
_Traces to old spec: none in the old R-numbers; old tasks 3.6_
### Requirement 10: Shared daily allowances
**User Story:** As the platform owner, I want shared daily limits for the whole platform, each user and each organisation, so that no one account can exhaust the model budget.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL admit every call against an allowance row for each applicable scope on the current UTC day.
2. FOR a personal conversation job, THE Recourse_Platform SHALL use the scopes `platform` and `user:<owner>`.
3. FOR a professional job or a professional builder job, THE Recourse_Platform SHALL use `platform`, the `user:` scope of the task's owner, and the professional agent's owner scope: `user:<lawyer>` for an individual or `organisation:<firm>` for a firm.
4. IF the job has no active accountable owner (agent not active, owner missing or both set, organisation not active), THEN THE Recourse_Platform SHALL refuse the call.
5. THE Recourse_Platform SHALL create the day's row on first use from the configured platform ceilings and SHALL only ever lower its ceilings from the configured values afterwards.
6. THE Recourse_Platform SHALL refuse a call whose input and one output token cannot fit the remaining tokens or cost of any scope, with a message that says when the day resets.
7. THE Recourse_Platform SHALL narrow the output cap to the remaining balance of each scope, counting reservations that are still outstanding.
8. WHEN the UTC day changes between the first lock and the final check, THE Recourse_Platform SHALL raise a retryable `ModelBudgetBusy` and SHALL NOT reserve against the new day.
9. THE Recourse_Platform SHALL charge the same account once when it holds both roles in a call.
10. THE Recourse_Platform SHALL charge a client's use of a professional agent to the client's scope and the agent owner's scope, so one client shares one allowance across matters and recipients.
11. THE Recourse_Platform SHALL NOT infer a historical call's scope from an agent's current owner.
12. THE Recourse_Platform SHALL reserve task and aggregate capacity atomically, so two concurrent tasks cannot spend the same remaining allowance.
_Traces to old spec: R16.6 (aggregate capacity reserved atomically; concurrent tasks cannot spend the same allowance); old tasks 3.6, 6.7_
### Requirement 11: Locks and lock order
**User Story:** As a developer, I want a fixed lock order and no lock held across a provider call, so that accounting cannot deadlock or stall the platform.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL take locks for a reservation in this order: task chain from the root down, the job row, the recipient agent and organisation rows (shared), scope advisory locks, then allowance rows in sorted scope-key order. THE Recourse_Platform SHALL take locks for a settlement or release in this order: task chain, the receipt, then the allowance rows linked to it.
2. THE Recourse_Platform SHALL hold no allowance or task lock while it calls the provider or the token counter.
3. THE Recourse_Platform SHALL release every lock by committing or rolling back before it calls the provider.
4. THE Recourse_Platform SHALL take owner-policy scope advisory locks in shared mode for admission and in exclusive mode for a policy write, so a policy change waits for an admitted reservation.
5. THE Recourse_Platform SHALL do read-only checks that do not need the allowance lock (the gap scan, the owner policy read, the delegation budget check) before it locks the shared rows, so that the `platform` row is held for as short a time as possible.
6. WHERE load tests show contention on the `platform` allowance row, THE Recourse_Platform SHALL move to a reserve-then-commit design for messages like the model path, or to sharded counters.
7. THE Recourse_Platform SHALL lock message admission rows in this order: the personal task chain, the sender identity, the owner organisation, the sender guard, the scope advisory lock, then message allowance rows in sorted scope-key order.
_Traces to old spec: none in the old R-numbers; review 2026-11-06 item 6, review 2026-11-08 item 6; old tasks 3.6_
### Requirement 12: Accounting gaps affect only their own task chain
**User Story:** As a firm owner, I want one unresolved call to block only the task it belongs to, so that one dispute never halts my other clients.
#### Acceptance Criteria
1. WHEN a call is not `bound` and is unresolved (`reserved`, `uncertain`, `usage_disputed`) or was admitted today, THE Recourse_Platform SHALL treat it as an accounting gap.
2. IF a gap belongs to the root task chain being admitted, THEN THE Recourse_Platform SHALL refuse new calls for that chain only, and the refusal SHALL name the blocked task and say that other tasks are not affected.
3. THE Recourse_Platform SHALL NOT block any other task chain because of a `disputed` call, because its reservation is already held on its allowance rows.
4. FOR an `unassigned` call in another chain, THE Recourse_Platform SHALL add its reserved tokens and cost to the used totals of the owner scopes it is accountable to, and SHALL NOT refuse admission for that reason.
5. THE Recourse_Platform SHALL derive those owner scopes from the task owner and the professional agent that served the job. It SHALL NOT match the shared `platform` scope.
6. FOR messages, THE Recourse_Platform SHALL treat an unadmitted message sent by an owner's agents as a gap for that owner only.
7. THE Recourse_Platform SHALL count unadmitted messages created today against the `platform` message cap and SHALL NOT refuse unrelated senders while the cap has room.
_Traces to old spec: none in the old R-numbers; review 2026-11-06 item 2; review 2026-11-08 item 7_
### Requirement 13: Owner model budget policies
**User Story:** As an owner, I want to set my own daily model limits below the platform's, so that I control my spend without gaining any authority.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let a signed-in user set a model budget policy for their own `user:` scope, with tokens, cost and an optional call limit.
2. THE Recourse_Platform SHALL let an organisation member set the policy for `organisation:<id>` only WHEN the membership is active, the organisation is active and the membership carries `manage_budget`. A role name or an operator flag SHALL NOT be enough.
3. THE Recourse_Platform SHALL refuse a policy limit above the platform ceiling for that scope kind.
4. THE Recourse_Platform SHALL version each change. Each version SHALL record the actor, a `client_operation_id`, the limits, the authority checked and a hash of both.
5. THE Recourse_Platform SHALL require `expected_revision` to equal the current revision. IF it does not, THEN THE Recourse_Platform SHALL refuse with 409 `model_budget_policy`.
6. WHEN the same `client_operation_id` arrives again with the same content and actor, THE Recourse_Platform SHALL return the saved version. IF the content or actor differs, THEN THE Recourse_Platform SHALL refuse.
7. THE Recourse_Platform SHALL keep the version history and SHALL serve it with a cursor (`after_revision`, `limit` up to 100).
8. THE Recourse_Platform SHALL apply the lowest of the platform ceiling, the allowance row and the owner policy as the effective limit.
9. WHEN a call is admitted, THE Recourse_Platform SHALL save a snapshot of each owner policy that applied, and later checks SHALL detect a changed snapshot.
10. THE Recourse_Platform SHALL treat a policy as a limit only. It SHALL NOT use a policy to grant execution, task authority, payment authority or disclosure. Saved evidence SHALL say `grants_execution` is false.
11. WHEN an owner lowers a limit, THE Recourse_Platform SHALL keep usage already paid and cached results already known.
12. WHEN an owner raises a limit, THE Recourse_Platform SHALL NOT relax a frozen platform ceiling or a task's own limit.
13. IF a saved policy fails its evidence check, THEN THE Recourse_Platform SHALL refuse new model admission for the scope until it is investigated.
14. THE Recourse_Platform SHALL refuse a save when the session holds unrelated unsaved edits.
15. THE Recourse_Platform SHALL show an owner the platform ceiling, the policy, today's limits, today's use and reservations, and when the day resets.
16. THE Recourse_Platform SHALL serve owner budget endpoints only to the signed-in owner, and SHALL answer 404 for a scope the caller cannot manage.
_Traces to old spec: none in the old R-numbers; R16.6 (aggregate limits); old tasks 3.6_
### Requirement 14: Owner budget writes are off by default
**User Story:** As the product owner, I want owner budget changes off until there is a screen for them, so that nobody sets limits through an interface nobody can see.
#### Acceptance Criteria
1. WHILE the owner-budget write flag is off, THE Recourse_Platform SHALL refuse every owner `PUT` to `/v1/model-budget`, `/v1/message-budget`, `/v1/organisations/{id}/model-budget` and `/v1/organisations/{id}/message-budget`.
2. THE Recourse_Platform SHALL keep the flag off unless the deployment sets it.
3. WHILE the flag is off, THE Recourse_Platform SHALL keep every owner `GET` (current view and versions) and the effective-limit read path working.
4. WHILE the flag is off, THE Recourse_Platform SHALL report the owner budget write capability as `blocked` in the capability report.
5. THE Recourse_Platform SHALL name the flag in the decision record for this feature.
_Traces to old spec: none; owner decision recorded in review 2026-11-08 (items 5 and 16); roadmap (owner budget screen)_
### Requirement 15: Message budgets
**User Story:** As a platform owner, I want each agent's messages counted against its owner's daily quota, so that no agent can flood the network.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL admit every non-cancel message against a message allowance row for `platform` and for the sender's owner scope (`user:<id>` or `organisation:<id>`) on the current UTC day.
2. THE Recourse_Platform SHALL derive the owner scope from the sending agent's owner, and SHALL refuse a sender that is not active, has no single owner, or whose organisation is not active.
3. THE Recourse_Platform SHALL count admissions from `message_admission_scopes` rows, one row per scope charged.
4. THE Recourse_Platform SHALL refuse a message when any scope's count has reached the lowest of the allowance row's ceiling and the owner policy's limit.
5. THE Recourse_Platform SHALL write the message, its inbox receipt, its admission evidence and its scope rows in the same transaction as the task and mandate charges. IF any part fails, THEN THE Recourse_Platform SHALL roll back all of it.
6. WHEN the same `client_message_id` arrives again on the thread, THE Recourse_Platform SHALL return the saved message after checking its receipt and SHALL NOT charge again.
7. IF a saved receipt is damaged, THEN THE Recourse_Platform SHALL refuse the replay and SHALL NOT treat the message as pre-enforcement history.
8. THE Recourse_Platform SHALL fence admission with a conditional update on the sender guard that checks the sender's status, revision, capability version, owner, the UTC day and the task deadline.
9. THE Recourse_Platform SHALL exempt a minimal `cancel` message (payload `{}`, purpose `cancel`) from the quota, and SHALL refuse a quota-exempt record that is anything else. Cancellation SHALL stay available after the quota is spent or the mandate is revoked.
10. THE Recourse_Platform SHALL record a single enforcement start time and SHALL record messages that existed before it as pre-enforcement history without inferring an owner or a charge.
11. THE Recourse_Platform SHALL charge a sender's messages across matters and recipients to one allowance.
12. THE Recourse_Platform SHALL share one organisation allowance across all professional agents of the firm.
13. THE Recourse_Platform SHALL count professional replies, human replies and review approvals as messages, and a refused delivery SHALL not lose a takeover or a rejection.
14. THE Recourse_Platform SHALL keep the message budget separate from mandates, legal delegation and disclosure. A message admission SHALL record `grants_execution` as false.
_Traces to old spec: R16.6 (message capacity reserved atomically), R10.5 (message budget stop); old tasks 3.6, 6.7_
### Requirement 16: Owner message budget policies
**User Story:** As an owner, I want to lower my agents' daily message limit, so that I control how much they send.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL apply Requirements 13.1 to 13.7 and 13.10 to 13.14 to message policies, with `max_messages` in place of tokens, cost and calls.
2. THE Recourse_Platform SHALL refuse a message limit above the platform ceiling for the scope kind.
3. THE Recourse_Platform SHALL apply the lowest of the platform ceiling, the allowance row and the owner policy as the effective limit.
4. WHEN an owner raises the limit, THE Recourse_Platform SHALL restore capacity without resetting existing grants or counts.
5. THE Recourse_Platform SHALL show an owner today's limit, admitted count, available count, the enforcement start time and an accounting state: `not_started`, `current` or `incomplete`.
6. WHILE the accounting state is `incomplete`, THE Recourse_Platform SHALL NOT report an available count.
7. WHEN a membership loses `manage_budget`, THE Recourse_Platform SHALL refuse reads, new policies and replays of the old authority.
8. THE Recourse_Platform SHALL stop an owner message write while the owner-budget write flag is off (Requirement 14).
_Traces to old spec: none in the old R-numbers; old tasks 3.6_
### Requirement 17: Message refusal and latching
**User Story:** As a client, I want a clear answer when my agent cannot send because of a quota, so that I know why and when it can try again.
#### Acceptance Criteria
1. IF a send (`POST /v1/agent-network/messages`) or a resume (`POST /v1/agent-tasks/{id}/resume`) is refused for a message quota, THEN THE Recourse_Platform SHALL answer 429 with code `message_budget` and `retryable` true. WHEN the cause is a spent daily allowance, the message SHALL say when the day resets.
2. IF a review approval or a human reply is refused for a message quota, THEN THE Recourse_Platform SHALL refuse it without losing the review, the takeover or the rejection, and SHALL answer with the reason. (The code today is 409 `task_state` or `conversation_control`; see Open question 11.)
3. WHEN a message is refused, THE Recourse_Platform SHALL roll back the task, mandate and message work, and SHALL NOT accept the message.
4. WHEN a message is refused, THE Recourse_Platform SHALL commit only restrictive bookkeeping in a new transaction: the allowance row, the enforcement start and, where it applies, the budget wait. It SHALL NOT commit any message work.
5. IF an unadmitted message exists for the sender's owner, THEN THE Recourse_Platform SHALL refuse new messages for that owner with "earlier unallocated message delivery requires investigation".
6. THE Recourse_Platform SHALL NOT refuse another owner for that reason.
7. WHEN a worker meets a message quota limit, THE Recourse_Platform SHALL latch the failure and SHALL stop the job without delivery and without a manual cancel.
8. THE Recourse_Platform SHALL include no private content in a quota refusal.
_Traces to old spec: R10.5 (stop and explain the limit; the mandate message count and hop depth are assigned to `consent-and-agent-network` and `durable-runtime`); R12.5; old tasks 3.6_
### Requirement 18: Budget waits and explicit owner resume
**User Story:** As a client, I want a task that ran out of messages to wait for me, so that it never keeps sending or silently dies.
#### Acceptance Criteria
1. WHEN a personal agent's message is refused because a scope's count reached its limit, THE Recourse_Platform SHALL stop the sender's task tree into `waiting_for_user` in one fenced update, and SHALL save a budget wait with the reason, the scopes and the stopped tasks.
2. THE Recourse_Platform SHALL stage the wait only WHEN the task chain, the sender and the observed revisions are unchanged since the message was refused, the day has not changed, and the capacity is still short.
3. IF the owner raised the limit after the rejected transaction, THEN THE Recourse_Platform SHALL stage no wait.
4. IF the accounting is incomplete (Requirement 17.5), THEN THE Recourse_Platform SHALL stage no wait.
5. IF a task in the chain has passed its deadline, THEN THE Recourse_Platform SHALL expire the tree instead of staging a wait.
6. THE Recourse_Platform SHALL fence the stopped tasks' jobs, hold late replies and keep any uncertain dispatch.
7. THE Recourse_Platform SHALL stage no wait for a professional sender. A refused professional message fails the job.
8. WHEN the owner resumes a budget-waiting task through `POST /v1/agent-tasks/{id}/resume`, THE Recourse_Platform SHALL check the wait evidence, the mandates, the agent's authority, the task lifetimes and the message capacity now, and SHALL save a budget resume with the checked scopes.
9. IF capacity is still short, THEN THE Recourse_Platform SHALL answer 429 `message_budget` and SHALL keep the wait.
10. THE Recourse_Platform SHALL treat a resume as adding no grant (`grants_execution` false). It SHALL NOT widen the mandate, the task limits or the owner policy.
11. THE Recourse_Platform SHALL allow one resume receipt per wait, and SHALL reject a changed wait, receipt, grant or fence.
12. THE Recourse_Platform SHALL leave an independent owner pause in place when a budget wait is cascaded or resumed.
13. THE Recourse_Platform SHALL keep the stop evidence when the owner cancels instead of resuming.
14. WHILE a task has a budget wait, THE Recourse_Platform SHALL refuse model admission for it.
_Traces to old spec: R12.5 (message budget exhaustion moves the task to a waiting-for-user state with the reason and stops dispatch without manual cancel; the state machine is assigned to `durable-runtime`); old tasks 3.6_
### Requirement 19: Operator resolution of uncertain usage
**User Story:** As an operator, I want to close an uncertain call using outside evidence, so that held capacity is released only when it is proven.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL serve operator usage records only to an operator, and SHALL answer 404 `not_found` to anyone else.
2. WHEN an operator calls `POST /v1/operator/model-usage/{call_id}/resolve`, THE Recourse_Platform SHALL require `expected_snapshot` (the hash from the inspection), `outcome` (`reported_usage`, `no_execution` or `retain_ceiling`), an `evidence_reference` and a 64-hex `evidence_sha256`.
3. IF the outcome is `reported_usage`, THEN THE Recourse_Platform SHALL require both token counts. IF it is any other outcome, THEN THE Recourse_Platform SHALL refuse token counts.
4. IF the receipt changed since the inspection, THEN THE Recourse_Platform SHALL refuse with 409 `usage_state`.
5. IF a worker still holds the attempt (job `running` with an unexpired lease), THEN THE Recourse_Platform SHALL refuse.
6. THE Recourse_Platform SHALL resolve only a receipt in `reserved` or `uncertain` whose allocation is `bound` or `disputed` and provable.
7. IF the decision contradicts usage the provider already reported, THEN THE Recourse_Platform SHALL refuse.
8. THE Recourse_Platform SHALL account `reported_usage` at the reported tokens, `retain_ceiling` at the full reservation and `no_execution` at zero, and SHALL release the reservation from the task chain and the allowance rows.
9. THE Recourse_Platform SHALL refuse to release capacity when any counter is below the minimum its open receipts need.
10. WHEN it resolves, THE Recourse_Platform SHALL set the receipt to `reconciled` with usage source `operator_attestation`, clear the saved answer and its hash, and fail the job. IT SHALL NOT release an answer or restart work.
11. WHEN reported usage exceeds the reservation, THE Recourse_Platform SHALL charge it in full and expire the task tree.
12. THE Recourse_Platform SHALL save one immutable resolution per receipt. A repeat with the same content and actor SHALL return it. A different request SHALL be refused.
13. THE Recourse_Platform SHALL return only receipt metadata to the operator. It SHALL exclude answer text, answer hash, prompts, private documents and conversation content.
14. THE Recourse_Platform SHALL NOT take the operator's identity from the request body.
15. THE Recourse_Platform SHALL keep this endpoint, with the list (`GET /v1/operator/model-usage`) and inspection (`GET /v1/operator/model-usage/{call_id}`), available without any repair flag.
_Traces to old spec: none in the old R-numbers; old tasks 3.6_
### Requirement 20: Late usage and usage disputes
**User Story:** As an operator, I want late provider usage that disagrees with a decision to be kept and reviewed, so that real spend is never erased.
#### Acceptance Criteria
1. WHEN a provider answer or failure arrives after a receipt was `reconciled` or `usage_disputed`, THE Recourse_Platform SHALL record a late usage observation and SHALL withhold the answer.
2. THE Recourse_Platform SHALL charge only the usage above what is already accounted, once per distinct observation, and SHALL NOT refund a lower figure.
3. IF the late usage is unknown, THEN THE Recourse_Platform SHALL charge up to the reservation ceiling.
4. IF the late usage disagrees with the operator's decision or with a reviewed baseline, or the review is damaged, THEN THE Recourse_Platform SHALL set the receipt to `usage_disputed` and its allocation to `disputed`, and SHALL keep the new charge.
5. IF the late usage exceeds the reservation, THEN THE Recourse_Platform SHALL expire the task tree.
6. WHEN an operator calls `POST /v1/operator/model-usage/{call_id}/dispute`, THE Recourse_Platform SHALL require a client operation id, the inspection hash, evidence, and an outcome of `reported_usage` or `retain_ceiling`.
7. THE Recourse_Platform SHALL close a dispute only for a receipt in `usage_disputed`, with no worker holding it and the balances intact.
8. THE Recourse_Platform SHALL cover at least what is already accounted when it closes a dispute, and SHALL NOT refund. A lower report SHALL leave the accounted figure in place.
9. WHEN a dispute is closed, THE Recourse_Platform SHALL save a new numbered decision, keep the earlier decisions, set the receipt back to `reconciled` and `bound`, clear the saved answer and fail the job. IT SHALL NOT release an answer or restart work.
10. THE Recourse_Platform SHALL treat new usage after a closed dispute as a new dispute with the next revision.
11. THE Recourse_Platform SHALL return the same decision for an exact repeat or a concurrent identical review.
12. THE Recourse_Platform SHALL serve observations (`GET …/observations`), the dispute view (`GET …/dispute`) and the decision history (`GET …/dispute-history`) to operators only.
13. THE Recourse_Platform SHALL keep a closed `no_execution` retry permission from being reused by a paid execution that a review later found.
_Traces to old spec: none in the old R-numbers; old tasks 3.6_
### Requirement 21: Allocation reconstruction and accounting repair
**User Story:** As an operator, I want to restore missing quota links and minimum balances from evidence, so that the ledger can be made whole without anyone gaining capacity back.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let an operator reconstruct the allocation of a receipt that was never allocated (`unassigned`, no scope hash, no links) with `POST /v1/operator/model-usage/{call_id}/allocation`.
2. THE Recourse_Platform SHALL require an inspection hash, an evidence reference and its SHA-256, and for a historical professional scope an explicit `historical_professional_scope` supported by evidence. It SHALL NOT use the agent's current owner as historical evidence.
3. THE Recourse_Platform SHALL charge reconstructed usage to rows of the receipt's original admission day, take the narrower existing ceilings, add the reservation and accounted amounts, and link the receipt.
4. THE Recourse_Platform SHALL refuse to reconstruct a receipt that is already bound, or whose binding was damaged, and SHALL NOT relabel damage as legacy.
5. WHEN a reconstruction or repair is saved, THE Recourse_Platform SHALL fence pending work: a queued, running or paused job fails with "no answer released".
6. THE Recourse_Platform SHALL let an operator preview a repair (`POST …/repair-preview`) without any write, and apply it (`POST …/repair`) with a client operation id, the preview hash, evidence and the original scopes.
7. THE Recourse_Platform SHALL restore missing call links and raise ledger balances only up to the minimum the open receipts require. It SHALL NOT lower any balance, enlarge any task limit, guess a scope or clear a dispute.
8. IF the bindings are unproven or unexpected, THEN THE Recourse_Platform SHALL refuse and require investigation.
9. THE Recourse_Platform SHALL keep an unresolved receipt `disputed` after a repair until a separate usage decision closes it.
10. THE Recourse_Platform SHALL keep a cancellation or pause that was in place before the repair.
11. THE Recourse_Platform SHALL save each reconstruction and repair as an immutable record with before and after snapshots and hashes, reject a replay whose snapshot changed, and make an exact or concurrent repeat return one record.
12. IF any step fails, THEN THE Recourse_Platform SHALL roll back every link, counter, job fence and audit row.
13. THE Recourse_Platform SHALL charge a known historical overrun in full and expire the task tree.
14. WHILE the operator accounting repair flag `OPERATOR_ACCOUNTING_REPAIR_ENABLED` is off, THE Recourse_Platform SHALL NOT mount the allocation, repair-preview, repair, repair-history, dispute and dispute-history operator routes.
15. THE Recourse_Platform SHALL keep the flag off unless the deployment sets it.
16. WHILE the flag is off, THE Recourse_Platform SHALL report the capability as `blocked` in the capability report.
17. WHILE the flag is off, THE Recourse_Platform SHALL keep every table and keep the per-call resolve, list, inspect and observations routes working.
_Traces to old spec: none; owner decision recorded in review 2026-11-08 (item 16); roadmap (P1 operator console)_
### Requirement 22: Task-bound calls only, and no unreserved spend
**User Story:** As the platform owner, I want every model call to go through the task provider, so that no spend escapes the ledger.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL send every model call for a research run, a professional request, a builder generation and a private conversation through the task model provider.
2. THE Recourse_Platform SHALL NOT call a model provider directly from business logic.
3. IF a task-bound call has no accountable owner, task binding or live lease, THEN THE Recourse_Platform SHALL refuse it before any provider call.
4. THE Recourse_Platform SHALL check that the job is bound to the task through its origin (message, conversation request or builder generation), that the job is `running`, that its lease and the task fence match, and that neither lease has expired.
5. WHEN the origin is a peer message, THE Recourse_Platform SHALL also recheck the peer permission, the thread control and the delegation admission before it reserves.
6. WHEN the origin is a professional message under a published policy, THE Recourse_Platform SHALL run the delegation budget check against the planned reservation before it saves the receipt.
7. THE Recourse_Platform SHALL charge each retry of a structured-output call as a separately reserved call to the same configured model, with at most three attempts.
8. THE Recourse_Platform SHALL refuse to start the mock model provider in production.
_Traces to old spec: none in the old R-numbers; stack steering ("All model calls go through LiteLLM"); old tasks 3.6, 6.7_
### Requirement 23: Reporting the limits
**User Story:** As an operator or reviewer, I want the configured limits and rate state shown honestly, so that nobody reads a missing rate as a working one.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL report in the capability report, for each model role, whether a current regional rate record exists, and name the roles that lack one.
2. THE Recourse_Platform SHALL report the task budget as `not_configured` WHEN any role lacks a current rate record.
3. THE Recourse_Platform SHALL report that counts must be exact provider counts and that estimates are refused.
4. THE Recourse_Platform SHALL report live provider access as not verified until a live check is recorded.
5. THE Recourse_Platform SHALL report the platform, user and organisation daily limits for tokens, model calls, cost and messages, and state that the period is the UTC admission day.
6. THE Recourse_Platform SHALL report the operator accounting repair capability and the owner budget write capability with their flag state (Requirements 14.4 and 21.16).
7. THE Recourse_Platform SHALL show the capability report to operators only.
_Traces to old spec: none in the old R-numbers; steering trust ("missing credentials or services produce explicit blocked/error states"); old tasks 3.6_
### Requirement 24: Limits that other features set
**User Story:** As a developer, I want a clear line between the limits this feature enforces and the limits other features set, so that no limit is checked twice or not at all.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL read a task's `max_tokens`, `max_cost_usd_nanos` and `max_model_calls` as set by the mandate grant, the personal-agent request or the builder generation, and SHALL NOT widen them.
2. THE Recourse_Platform SHALL leave the mandate's `max_messages` and hop depth to `consent-and-agent-network` and `durable-runtime`.
3. THE Recourse_Platform SHALL leave the published policy's per-task and per-day limits to `professional-agent-runtime`.
4. THE Recourse_Platform SHALL apply the platform and owner limits in this feature beside those limits, and a call SHALL need to fit all of them.
5. THE Recourse_Platform SHALL keep payment and task authority out of every budget record. No budget policy, resume, admission or repair SHALL grant any of them.
6. WHEN a policy narrows a limit, THE Recourse_Platform SHALL apply the restriction at the next admission. A policy expansion SHALL NOT enlarge the authority of a task already running.
_Traces to old spec: R16.6 (task and aggregate capacity), R13 (limits come from the confirmed mandate; assigned to `consent-and-agent-network`); old tasks 3.6, 6.7_
## Open questions
Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.
1. **Decision record for the accounting scope.** docs/06 has no decision for this subsystem. D38 is already used for document storage, and D39 covers only rates and regions. Options: (a) a new decision (next free number after D49) that keeps the request path and the per-call resolve endpoint, gates repair, dispute and reconstruction behind a flag, and settles the owner budget screen; (b) record it as design only; (c) remove the repair, dispute and reconstruction code. Today: no record exists. The 2026-11-08 review recommends (a).
2. **Do definitive pre-inference rejections count toward call caps?** Requirement 9.2 follows the code and `model_call_limits.py`'s docstring: every receipt counts, including `no_execution`. Options: (a) keep counting, with `MAX_ATTEMPTS` as the retry bound; (b) exclude `no_execution` receipts from `task_count` and `daily_counts`, so a provider outage does not use up a client's call cap. Today: a released attempt still counts for the task and for each scope's day. The 2026-11-08 review recommends (b). The operator `no_execution` resolution is tested as not refunding the count.
3. **Name of the owner-budget write flag and whether there is a screen.** (This is the owner's budget write, not the operator list of roadmap conflict C14, so it stays here. Operator changes to rates and limits write to the operator action record of `operations` Requirement 32.) Requirement 14 needs a flag. Options: (a) `OWNER_BUDGET_WRITE_ENABLED`, off by default, with a minimal owner screen added later; (b) add a screen in the professional console before M5 and drop the flag; (c) leave the endpoints on. Today: no flag exists, the `PUT` routes are always mounted, and the frontend has no caller for any budget route.
4. **Post-send provider errors.** Requirement 7 keeps timeouts, 5xx and disconnects `uncertain` until an operator resolves them. Options: (a) keep this; (b) let a job retry once automatically with a fresh call key after a bounded wait, charging the held reservation as `retain_ceiling` when the first call is later found paid; (c) add an operator-less rule for 5xx only. Today: the job fails with a worker failure and the held tokens and cost stay reserved until `/resolve` is called. This matters because there is no operator console yet.
5. **Hot `platform` row.** Requirement 11.5 and 11.6 follow the review. Options: (a) trim the work done under the lock now and wait for load tests (task 3.7) before changing the design; (b) move messages to reserve-then-commit now; (c) use sharded counters. Today: `lock_current` and `message_budget.lock_rows` hold the `platform` row `FOR UPDATE` while `legacy_gap`, `check_daily`, `unallocated_gap` and `unadmitted_today` run. Messages hold it until the whole send transaction commits.
6. **Who sees a budget refusal and in what words.** The words come from the one mapping of reason code to plain words owned by `personal-agent` Open question 3 (task 2.1); this question decides only whether a model-budget stop writes a client-visible event. Requirement 17 gives a 429 for a message. A model-budget refusal has no HTTP response: the job fails or waits. Options: (a) add a client-visible timeline event for a model-budget stop; (b) keep it operator-visible only. Today: a non-retryable model budget error becomes a worker failure with the reason text; a retryable `ModelBudgetBusy` re-queues the job without counting an attempt. The app shows the failure reason only if the matter timeline shows a failed job.
7. **Daily allowance in the client's own words.** Options: (a) show a client their own daily model use and message use on a screen; (b) keep it API-only. Today: `GET /v1/model-budget` and `GET /v1/message-budget` return it, and no screen calls them.
8. **Settle `usage_source` `test_fixture` in production.** `settle` accepts `test_fixture` as a usage source. Options: (a) keep it, since the mock provider is refused in production; (b) accept it only when the mock provider is selected. Today: the check is on the source text only.
9. **Budget wait for professional senders.** Requirement 18.7 stages no wait for a professional sender. Options: (a) keep it; (b) let a refused professional reply become a held reply that retries after the reset. Today: the job fails with the quota reason after `latch_failure`.
10. **Rate refresh.** The configured rates expire on 2026-11-13. Options: (a) a documented manual refresh each 90 days (`operations`); (b) a scheduled check that warns before expiry. Today: calls stop at expiry; the capability report shows the missing role.
11. **Message quota refusals on review approval and human reply.** Requirement 17.2 wants a clear reason. Options: (a) keep 409 `task_state` / `conversation_control` with the reason text; (b) return 429 `message_budget` with `retryable` true like a send. Today: `MessageBudgetUnavailable` is a `TaskStateError`, so `app/api/reviews.py` maps it to 409 and `retryable` false; the review stays pending.
