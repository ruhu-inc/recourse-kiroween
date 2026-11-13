# Requirements Document
## Introduction
This feature covers how long-running work survives restarts, waits, cancellation and competing workers. It also covers the one route every model call takes. It is the engine under the personal agent, the agent network and the professional agent.
The runtime has five parts:
1. **Tasks.** A durable task records who owns the work, what it may spend, when it ends and what state it is in. Tasks form trees. The owner can pause, resume or cancel a tree.
2. **Steps.** Work moves forward one guarded step at a time. A step commits its state change, its authority evidence, its output and its outward intent in one database transaction, or it commits nothing.
3. **Jobs and workers.** A processing job is one unit of worker work. A private worker service claims a job under a fenced lease, runs one bounded step and ends the request. A reconcile sweep repairs everything a wake missed.
4. **Dispatch.** The job row is the source of truth. Cloud Tasks only wakes the worker.
5. **Model route.** Every model call goes through LiteLLM. A task-bound wrapper puts the call under a reservation, a privacy guard and a failure classifier.
The users are the platform's own services and the worker, and the task owner through the control routes. The feature starts when a service creates a task or a job. It ends when the job is done, failed or cancelled and the step is projected.
This feature hands off to other specs. It references them and does not specify them:
- `usage-budgets`: reservation, settlement, allowances, call limits and message budgets. This feature carries the limits on the task, calls the budget services at fixed points and specifies the `TaskModelProvider` interface only. The budget consequence of a provider failure belongs there.
- `personal-agent`: the conversation request, the extraction step, the reply and the personal conversation graph. This feature owns the step, lease and job mechanics they use.
- `consent-and-agent-network`: mandates, messages, receipts, the send route and the client's view of a job. This feature owns what happens to a task when a mandate changes.
- `professional-agent-runtime`: how a professional agent decides, reviews, releases and takes over. This feature owns only the mechanics of its ledgers.
- `professional-agent-builder`: the builder generation job. This feature owns how it is claimed and committed.
- `legal-research`: research runs, `research_reconcile` and the change feed. This feature owns the sweep that calls them.
- `private-documents`: the document stage a `document_version` job runs. This feature owns how the job is dispatched and claimed.
- `matters-and-memory`: facts, memory and correction. This feature only rechecks their revisions where a step names them.
- `identity-and-organisations`: Clerk sign-in. Worker routes do not use it.
- `operations`: the deployment gate, the capability report, Cloud Scheduler and Cloud Run configuration. This feature states the runtime settings those checks enforce.
- `roadmap`: milestones. Requirement 32 lists the runtime scenarios (B01 to B28) that gate them.
- `screening-and-consultation`: the substantive-access gate and the consultation delivery (its Requirements 12 and 16). Its delivery uses the outbox rules of Requirement 13 here.
Legal agents (R29 to R38) are post-P0. The task state `waiting_for_agent` is kept for them and nothing writes it today.
Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust and product rules, the requirement states the rule and the gap is listed there.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Durable task** (**Task**): A `durable_tasks` row. It holds owner, agent, matter, goal, state, limits, lease and lifetime.
- **Root task**: A task with no parent. A mandate has one root, the coordination task. A personal conversation or research run has its own root.
- **Task tree**: A root and all its descendants, linked by `parent_task_id`.
- **Chain**: A task and its ancestors, root first.
- **State revision**: `state_revision`. A counter that rises on every guarded change.
- **Fencing token**: `lease_fencing_token`. A counter that rises each time a lease is claimed or a task is stopped. A holder of an older token cannot commit.
- **Lease**: `lease_expires_at` on a task, and on a job. A live lease keeps a second worker out.
- **Step**: One logical unit of progress, with a stable `step_id`. Its row is an `application_step_commits` record.
- **Step ledger**: The set of step rows. It is the authoritative record of progress.
- **Request hash**: The hash of a step's identity, inputs, next state, budget, outward intent and result binding. A replay must match it.
- **Authority proof**: The evidence a step carries that the actor had current authority. It is stored as an `authority_decisions` row.
- **Outbox event**: An `outbox_events` row. It records an intent to act outside the database.
- **Projection**: A `task_projections` row. It is a rebuildable view of the latest committed step. It grants no authority.
- **Processing job** (**Job**): A `processing_jobs` row. One unit of worker work, with a kind, a lease token and an attempt count.
- **Job kind**: `inbound_request`, `personal_conversation`, `professional_builder`, `delegation_followup` or `document_version`. Research runs use `personal_conversation`.
- **Wake**: A Cloud Tasks HTTP task named `job-<job_id>-<dispatch_seq>` that tells the worker which job to claim.
- **Dispatch state**: Whether the wake for a committed job was created. It is held in `dispatch_seq`, `dispatch_attempts`, `dispatched_at` and `dispatch_error`.
- **Reconcile sweep**: `POST /tasks/reconcile`. A bounded repair pass called by Cloud Scheduler.
- **Worker service**: The private ASGI app in `app/workers/service.py`. It is a separate Cloud Run service from the API.
- **Invoker**: The service account that called the worker, proven by an OIDC token.
- **Step budget**: The 240 s a worker has to finish one step.
- **Budget wait**: A `task_budget_waits` row. It stops a task tree whose sender has used its message allowance, until the owner resumes it.
- **Model route**: LiteLLM, the single path for model calls.
- **Model role**: `primary`, `bulk` or `fallback`. Configuration maps each to a model string.
- **TaskModelProvider**: The wrapper that puts each task-bound model call under a reservation and a settlement.
- **Private SDK**: The LiteLLM module after `private_sdk()` has locked its logging, callback and cache settings.
## Requirements
### Requirement 1: Durable task record and states
**User Story:** As the platform, I want every long-running piece of work to have one durable record with a known state, so that it can be found, controlled and resumed after any restart.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL store, for each task: owner user, acting agent, optional matter, optional parent task, optional mandate, optional recipient agent, goal, state, state revision, plan version, checkpoint id, cancel flag, stop reason, lifetime and limits.
2. THE Recourse_Platform SHALL accept only these task states: `queued`, `running`, `waiting_for_user`, `waiting_for_agent`, `waiting_for_lawyer`, `scheduled`, `paused`, `succeeded`, `failed`, `cancelled` and `expired`.
3. THE Recourse_Platform SHALL treat `succeeded`, `failed`, `cancelled` and `expired` as terminal, and SHALL treat a terminal task as unable to run, resume or lease again.
4. THE Recourse_Platform SHALL treat every non-terminal, non-paused state as executable, except that a task with a budget wait (`budget_wait_id` set) is not executable until the owner resumes it.
5. THE Recourse_Platform SHALL create a task with state `queued`, revision 0, fencing token 0 and a goal of 1 to 10000 characters after trimming.
6. WHEN a task belongs to a matter, THE Recourse_Platform SHALL require the creating user to own that matter and to own an active agent that is the task's agent.
7. THE Recourse_Platform SHALL store at most one root task for a mandate.
8. THE Recourse_Platform SHALL set `checkpoint_id` to the id of the latest projected step, and SHALL NOT use it to decide what a task may do.
9. WHEN a task waits for a user, a lawyer or a timed event, THE Recourse_Platform SHALL hold only database state, and SHALL NOT keep a process or a model call open.
_Traces to old spec: R12.1 (goal, plan version, checkpoint, mandate, budgets; pending messages, action receipts and wake rules are derived, see design "Current state and gaps"), R12.2; docs/08 section 6; old tasks 3.3_
### Requirement 2: Limits carried on a task
**User Story:** As a task owner, I want every task to carry the limits I confirmed, so that no step can spend or send more than I allowed.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL carry on each task: `max_messages`, `max_hop_depth`, `max_tokens`, `max_cost_usd_nanos` and `max_model_calls`, with the used and reserved counters for tokens and cost and the used counter for messages.
2. WHEN a task is created without explicit token, cost or model-call limits, THE Recourse_Platform SHALL take the defaults from settings: 200000 tokens, 1000000000 cost nanos and 100 model calls.
3. THE Recourse_Platform SHALL refuse a task with a negative message limit, a hop depth outside 0 to 32, tokens outside 0 to 1000000000, cost outside 0 to 1000000000000 nanos, or model calls outside 0 to 1000000 or not an integer.
4. WHEN a task is the coordination task of a mandate, THE Recourse_Platform SHALL copy the mandate's limits to the task, and SHALL treat a task limit above its mandate as no current permission.
5. WHEN a task is a child, THE Recourse_Platform SHALL refuse a message, token, cost or model-call limit above its parent's limit.
6. WHEN a message is staged under a task, THE Recourse_Platform SHALL add its cost to every task in the chain under lock, and SHALL refuse it when any ancestor would exceed its message limit.
7. THE Recourse_Platform SHALL leave reservation, settlement, allowances and call counting to `usage-budgets`, and SHALL only call them from the fixed points in Requirements 9 and 27.
_Traces to old spec: R12.1 (budgets), R12.5 (limits on the task), R10.5 (message and hop limits), R13.4 (a child or a task cannot enlarge its parent's or mandate's limits); R16.6 belongs to `usage-budgets`; R33 (legal-work budgets) is post-P0 backlog held by `roadmap` (its Requirement 20.3), not by `usage-budgets`; old tasks 3.6_
### Requirement 3: Task tree
**User Story:** As a task owner, I want work that fans out to stay inside one tree under one owner, so that controlling the root controls everything under it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL link a child task to its parent through `parent_task_id`, and SHALL require the child to have the same owner, agent and matter as every task in its chain.
2. THE Recourse_Platform SHALL refuse a chain longer than 33 tasks, and SHALL refuse a new child when the tree already holds 100 tasks.
3. WHEN the Recourse_Platform locks a chain, THE Recourse_Platform SHALL lock the matter first and then the tasks from the root down, and SHALL lock a task before its jobs, reviews and outbox rows.
4. WHEN a child is created, THE Recourse_Platform SHALL lock the parent chain and take the root's mandate as the child's mandate.
5. WHEN a child names a recipient agent, THE Recourse_Platform SHALL require that agent to be in the root mandate's allowed recipients.
6. THE Recourse_Platform SHALL find a task's descendants breadth first under lock, and SHALL refuse a descendant with another owner, agent or matter.
7. IF a chain would loop, THEN THE Recourse_Platform SHALL refuse it as an invalid delegation chain.
8. THE Recourse_Platform SHALL let `GET /v1/agent-tasks`, `GET /v1/agent-tasks/{id}` and the control routes see only tasks owned by the caller, and SHALL answer 404 for any other task.
_Traces to old spec: R12.6 (descendants stop with the root), R10.5 (delegation scope); docs/08 section 7 (cancellation reaches the tree); old tasks 3.6_
### Requirement 4: Hop depth and delegation cycles
**User Story:** As a task owner, I want delegation to stop at the depth and recipients I allowed, so that work cannot wander into a loop or a third party.
#### Acceptance Criteria
1. WHEN a child is created under a parent whose `max_hop_depth` is 0, THE Recourse_Platform SHALL refuse it with a hop limit stop on the parent.
2. WHEN a child's `max_hop_depth` is not below its parent's, THE Recourse_Platform SHALL refuse it as an invalid task state without stopping the parent.
3. WHEN a child or a message would name a recipient agent that is already a recipient in the chain, THE Recourse_Platform SHALL refuse it with a cycle stop.
4. WHEN a limit stop is persisted for a hop or cycle failure, THE Recourse_Platform SHALL recheck the condition under lock and SHALL stop only the task named in the stop.
5. WHEN a child is refused for a reason other than a limit, THE Recourse_Platform SHALL leave the parent running.
6. THE Recourse_Platform SHALL enforce task hop depth only where a child task is created, and SHALL leave the professional policy's own hop limit to `professional-agent-runtime`.
_Traces to old spec: R10.5 (hop depth and recipient scope stop and are explained by the stop reason), R12.5 (hop depth exhausted), docs/08 section 8 (a cycle or exhausted budget stops cleanly); old tasks 3.6_
### Requirement 5: Task lifetime and expiry
**User Story:** As a task owner, I want every task to end by a known deadline, so that nothing keeps running or holding authority forever.
#### Acceptance Criteria
1. WHEN a task is created without a deadline, THE Recourse_Platform SHALL set `expires_at` to database time plus `task_default_lifetime_seconds`, which is 604800 seconds (7 days) by default.
2. WHEN a task is created with a deadline, THE Recourse_Platform SHALL require it to be timezone-aware and in the future.
3. WHEN a child is created, THE Recourse_Platform SHALL set its deadline to the earliest deadline in its chain.
4. WHEN a mandate has an `expires_at` date, THE Recourse_Platform SHALL set the coordination task's deadline to 00:00 UTC on the day after that date.
5. WHEN a mandate has no `expires_at`, THE Recourse_Platform SHALL leave the coordination task on the default lifetime.
6. IF a task's deadline is reached, THEN THE Recourse_Platform SHALL refuse to validate, lease, claim or commit for that task, and SHALL persist the expiry for the whole tree.
7. WHEN the reconcile sweep runs, THE Recourse_Platform SHALL expire up to the batch limit of non-terminal tasks whose deadline has passed, oldest deadline first, including paused tasks and their descendants.
8. WHEN a task expires, THE Recourse_Platform SHALL set it and its descendants to `expired` with the stop reason, bump their revisions and fencing tokens, clear their leases and stop their jobs, outbox rows and pending reviews.
9. THE Recourse_Platform SHALL NOT extend a task's deadline after creation, except to give a legacy root with no deadline the default lifetime when its first message is reserved.
10. THE Recourse_Platform SHALL NOT let resume or a budget wait revive an expired task or extend its deadline.
11. THE Recourse_Platform SHALL read "now" for lifetime checks from database time.
_Traces to old spec: R12.6 (expired tasks suppress dispatch), R13.4 (no self-renewal of expired authority), R13.1 (lifetime; the client-facing part belongs to `consent-and-agent-network`); docs/06 "Runtime budgets and mandate defaults"; old tasks 3.6_
### Requirement 6: Owner controls: pause, resume, cancel
**User Story:** As a task owner, I want to pause, resume or cancel my work whatever happened to the mandate, so that I can always stop it.
#### Acceptance Criteria
1. WHEN the owner calls `POST /v1/agent-tasks/{id}/pause`, THE Recourse_Platform SHALL set the task and every non-stopped descendant to `paused`, remember each previous state, bump revision and fencing token, clear the lease, and pause their queued and running jobs and pending outbox rows.
2. WHEN a descendant is already paused, stopped or in a budget wait, THE Recourse_Platform SHALL leave it as it is.
3. WHEN a running job is paused, THE Recourse_Platform SHALL give back its attempt, so a job paused on its last attempt can still run after resume.
4. WHEN the owner calls `POST /v1/agent-tasks/{id}/cancel`, THE Recourse_Platform SHALL set the task and every non-terminal descendant to `cancelled` with the cancel flag set, clear any budget wait and pause marks, bump revision and fencing token, and cancel their jobs, pending outbox rows and pending reviews.
5. WHEN a cancelled job is stopped, THE Recourse_Platform SHALL record the outcome `cancelled`, or `expired` for an expired task, with the stop reason.
6. WHEN an outbox row is `dispatching` at the time of a stop, THE Recourse_Platform SHALL mark it `reconciliation_required` and SHALL NOT resend it.
7. THE Recourse_Platform SHALL accept pause, resume and cancel from the task's owner whatever the state of the mandate.
8. WHEN the owner calls `POST /v1/agent-tasks/{id}/resume`, THE Recourse_Platform SHALL accept only a paused task or a task in a budget wait, and SHALL refuse a task with the cancel flag set.
9. WHEN a task is resumed, THE Recourse_Platform SHALL recheck, under lock, that every ancestor is executable and unexpired, that the agent is active and owned by the caller, and that every mandate in the tree is active, not flagged for re-consent and not past its expiry date.
10. WHEN a descendant's deadline has passed at resume, THE Recourse_Platform SHALL expire it and SHALL NOT revive it.
11. WHEN a task resumes, THE Recourse_Platform SHALL restore each resumed task to its previous state (or `queued`), bump revision and fencing token, return paused jobs to `queued` under a new dispatch name, set paused outbox rows to `pending` and release held inbox receipts as `received`.
12. WHEN the resume route has committed, THE Recourse_Platform SHALL dispatch the wakes for queued jobs of the tree after the commit.
13. IF pausing, cancelling or resuming names a task the caller does not own, THEN THE Recourse_Platform SHALL answer 404.
14. THE Recourse_Platform SHALL leave the routes' request and response shape unchanged: the task view with state, revision, counters, stop reason, pause mark and budget wait id.
_Traces to old spec: R12.6 (paused, cancelled, expired suppress future dispatch), R13.4 (resume grants nothing new), docs/08 section 8 (cancel works after mandate expiry or revocation); old tasks 3.6, 3.7_
### Requirement 7: Limit stops and budget waits
**User Story:** As a task owner, I want a task that has used its allowance to stop on its own with a reason, so that I do not have to cancel it by hand.
#### Acceptance Criteria
1. WHEN a step or an action fails because a task limit would be exceeded, THE Recourse_Platform SHALL roll back the failed action, then in a new transaction recheck the limit under lock and persist the stop.
2. THE Recourse_Platform SHALL support these stop dimensions: `messages`, `tokens`, `cost`, `model_calls`, `hops`, `cycle` and `lifetime`.
3. IF the recheck finds the limit is not exceeded, or the task is already terminal, THEN THE Recourse_Platform SHALL persist nothing and report that no stop happened.
4. WHEN a stop is persisted, THE Recourse_Platform SHALL expire the task and its descendants with the stop reason recorded on the task.
5. WHEN a sender's message allowance is exhausted, THE Recourse_Platform SHALL stop the task tree in `waiting_for_user` with a budget wait record, remember each previous state and clear the leases.
6. IF an owner raised the allowance after the rejected transaction, or the accounting has an unallocated gap, or the UTC day changed, THEN THE Recourse_Platform SHALL create no budget wait.
7. WHEN a task is in a budget wait, THE Recourse_Platform SHALL refuse to validate, lease or commit for it until the owner resumes it.
8. WHEN the owner resumes a budget wait, THE Recourse_Platform SHALL check the current capacity, record the resume and grant no new authority.
9. THE Recourse_Platform SHALL show the stop reason on the task view.
10. THE Recourse_Platform SHALL leave the rules that decide whether a message, token, cost or call allowance is exhausted to `usage-budgets`.
_Traces to old spec: R12.5 (budget exhausted moves the task to a terminal or waiting-for-user state, records the reason and stops dispatch without manual cancel), R10.5 (stop and explain the limit; the explanation text belongs to `consent-and-agent-network` and `personal-agent`); steering opensrc-references ("budget exhaustion to expired with reason"); old tasks 3.6_
### Requirement 8: Leases and fencing
**User Story:** As the platform, I want exactly one worker to hold a task at a time and a replaced worker to be unable to commit, so that a restart cannot cause duplicate work.
#### Acceptance Criteria
1. WHEN a worker claims a task lease, THE Recourse_Platform SHALL update the task in one conditional statement that raises the fencing token by one, sets the lease to the shorter of the lease length and the earliest deadline, and returns the new token and revision.
2. THE Recourse_Platform SHALL grant the lease only when the cancel flag is clear, there is no budget wait, the state is executable, and the existing lease is absent or past.
3. IF the lease would end at or before database time, THEN THE Recourse_Platform SHALL refuse the lease.
4. THE Recourse_Platform SHALL NOT take over a live lease.
5. THE Recourse_Platform SHALL take the lease length from `worker_lease_seconds`, which is 300 seconds, and SHALL NOT renew a lease while a step runs.
6. WHEN a lease is requested while the caller's session has uncommitted application changes, THE Recourse_Platform SHALL refuse it and roll back, so that a lease commit never commits application output.
7. WHEN a task is paused, cancelled, expired, resumed or put in a budget wait, THE Recourse_Platform SHALL raise its fencing token and clear its lease, so the old holder's next commit fails.
8. WHEN a worker commits a step, THE Recourse_Platform SHALL require the token and revision it holds to equal the task's current token and revision, and the lease to be unexpired by database time.
9. WHEN a job claims a task, THE Recourse_Platform SHALL store the task's token and revision on the job, and a step SHALL commit only against those values.
10. WHEN the job's work ends, THE Recourse_Platform SHALL clear the task lease when the job's stored token still equals the task's token.
11. WHEN a task lease is held by a sibling job of the same task, THE Recourse_Platform SHALL report the new job as waiting and SHALL NOT count an attempt.
12. THE Recourse_Platform SHALL provide a cancel request that cancels the whole tree through the owner control service with the task owner's authority.
_Traces to old spec: R12.6 (stale workers), R22.1 (live lease/revision guard), R22.5 (late events and stale writes fail closed), docs/08 section 8 (two workers racing; a stale lease cannot dispatch); steering trust-and-implementation ("worker leases and fencing", "reject late stale-worker writes"); old tasks 3.5_
### Requirement 9: Guarded step commit
**User Story:** As the platform, I want each step to commit its state, authority, output and intent together or not at all, so that a failed guard cannot leave a half-applied step.
#### Acceptance Criteria
1. WHEN a step commits, THE Recourse_Platform SHALL perform these in one database transaction: the guarded task update, the authority decision, the message-cost accounting for the step, the application writer's changes and the outbox intent. Model reservations are not in this transaction, by design (Requirement 27).
2. THE Recourse_Platform SHALL guard the task update on task id, fencing token, state revision, cancel flag clear, executable state, no budget wait, an unexpired lease, an unexpired task and an unexpired earliest deadline, all against database time.
3. IF the guarded update changes no row, THEN THE Recourse_Platform SHALL roll back every staged change and raise a stale-lease error.
4. THE Recourse_Platform SHALL make the guarded update succeed before it writes the step row, the authority row, the outbox row or any budget change.
5. IF the step's message cost would take any task in the chain above its message limit, THEN THE Recourse_Platform SHALL roll back, persist the stop by Requirement 7 and raise a budget-exhausted error.
6. IF current authority denies the output, THEN THE Recourse_Platform SHALL roll back and raise an authority error that is not a worker takeover.
7. IF any other error occurs, THEN THE Recourse_Platform SHALL roll back before it re-raises.
8. THE Recourse_Platform SHALL refuse a step whose application writer was run before the guard, with a clear error.
9. THE Recourse_Platform SHALL refuse to commit a task's bookkeeping fields through any path other than a guarded step or an owner control.
10. THE Recourse_Platform SHALL refuse a next state of `paused` or `cancelled` in a step, because those belong to the owner control service.
11. THE Recourse_Platform SHALL refuse an outbox intent on a step whose next state is terminal.
12. THE Recourse_Platform SHALL run no external side effect inside the step transaction.
13. WHEN the step commits, THE Recourse_Platform SHALL mark its projection as pending and return the commit id.
_Traces to old spec: R22.1 (single transaction; failed guard rolls back every mutation), docs/11 section 1 steps 1 to 4 (compare-and-swap, one returned row, no outbox or budget after a failed guard, commit then projection), docs/08 section 8; steering trust-and-implementation ("A failed task update must roll back every step/outbox/budget/memory mutation"); old tasks 3.8_
### Requirement 10: Authority proofs and receipts
**User Story:** As an auditor, I want every committed worker step to carry the authority evidence it was checked against, so that I can see why it was allowed or denied.
#### Acceptance Criteria
1. WHEN a worker step, a review decision or a conversation control commits, THE Recourse_Platform SHALL require an authority proof from the owning service and SHALL store it as one `authority_decisions` row bound to the step.
2. THE Recourse_Platform SHALL store the proof's action type, decision (`allow` or `deny`), reason codes, a JSON snapshot and the snapshot's SHA-256, and SHALL store the same hash on the step.
3. THE Recourse_Platform SHALL require the proof to match the step: same task, owner and acting agent, the same input (context) hash and the same result hash.
4. THE Recourse_Platform SHALL require the action type to match the job kind and step: `private_extraction_commit`, `private_preparation_commit`, `private_builder_commit`, `delegation_followup_commit`, `professional_result_commit`, `worker_failure_record`, `human_review_decision` or `human_thread_control`.
5. THE Recourse_Platform SHALL require a builder step to be bound to its generation id and a follow-up step to its follow-up id, and SHALL refuse an outward action or message cost on either.
6. THE Recourse_Platform SHALL treat a `deny` proof as diagnostic evidence only. It grants no output and no outward effect.
7. THE Recourse_Platform SHALL treat an authority receipt as internal evidence, and SHALL NOT treat it as a lawyer's approval or as legal release.
8. THE Recourse_Platform SHALL give each ledger's business decision (what the proof must contain) to the owning spec.
_Traces to old spec: R22.1 (authority decision in the same transaction), R22.2 (stable IDs); docs/11 section 1 step 3 (persist the AuthorityDecision); steering trust-and-implementation ("Revalidate authority … at each wake and before dispatch"); old tasks 3.8_
### Requirement 11: Step identity, replay and conflicts
**User Story:** As the platform, I want a retried step to return what was already committed and a changed step to fail loudly, so that no retry spends twice or hides a change.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give each step a stable `step_id` of 1 to 128 characters, unique within its task, and SHALL derive its commit id from the task id and step id.
2. THE Recourse_Platform SHALL compute a request hash over the task, step id, input hash, next state, message cost, outbox type, payload and key, and, where present, the job, review or control binding and the result hash.
3. WHEN a step with the same task and step id has already committed with the same request hash, THE Recourse_Platform SHALL roll back the new attempt's staged writes and return the recorded result, flagged as a replay.
4. IF a step id is reused with a different request hash, or the recorded step has no complete intent record, THEN THE Recourse_Platform SHALL raise a step conflict error and commit nothing.
5. WHEN a step is replayed, THE Recourse_Platform SHALL check the recorded result snapshot against its hash, the recorded authority snapshot against its hash, and the outbox row against the requested intent, and SHALL raise a step conflict if any check fails.
6. IF an outbox idempotency key already belongs to another committed step or task, THEN THE Recourse_Platform SHALL raise a step conflict error.
7. THE Recourse_Platform SHALL let two different tasks use the same local step id.
8. WHEN a replacement lease replays a committed step, THE Recourse_Platform SHALL NOT change its inputs, result state, budget or outward action.
9. THE Recourse_Platform SHALL validate a request before use: a task id, a step id of 1 to 128 characters, an input hash of 1 to 64 characters, a known next state, a non-negative integer message cost, a fencing token of at least 1 and a non-negative revision.
_Traces to old spec: R22.2 (stable IDs; a reused identity with changed inputs is rejected; retries reconcile committed results before replanning or spending), docs/11 section 1 ("An idempotency collision with different content is an error"), B01, B04; old tasks 3.8_
### Requirement 12: Specialised step ledgers
**User Story:** As a developer, I want the private, professional, review and control steps to share one commit mechanism, so that each cannot weaken the guards of the others.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL commit a private preparation step through `private_step.authorize`, which checks the task is bound to its accepted request, carries no mandate, has zero message and hop limits, and has settled model receipts with bound allowances.
2. THE Recourse_Platform SHALL commit a professional result through `professional_work.commit_result`, with the step id `professional.result:<message_id>`, the next state `waiting_for_lawyer` when the release gate routes to review and `waiting_for_user` otherwise, and the job's completion and the timeline event in the same transaction.
3. THE Recourse_Platform SHALL commit a human review decision with the step id `human.review:<review_id>` and a conversation control with `human.control:<operation_id>`, and SHALL accept them only from the review's reviewer or the control operation's actor.
4. THE Recourse_Platform SHALL require every model call attributed to a step to be settled with finish reason `stop` and a bound allowance, and SHALL treat anything else as needing reconciliation before output.
5. THE Recourse_Platform SHALL ignore receipts for calls the provider rejected before running, because they hold no capacity.
6. THE Recourse_Platform SHALL refuse a step that finds the task's accounted model work above its token or cost allowance.
7. THE Recourse_Platform SHALL validate the receipt of a review decision against its review (`review_receipts.receipt_valid`) and the receipt of a control against its operation (`thread_control.receipt_valid`), at commit replay and at projection.
8. THE Recourse_Platform SHALL leave the business decisions of each ledger (release gate, review, takeover, what a private reply contains) to `professional-agent-runtime`, `personal-agent` and `professional-agent-builder`.
_Traces to old spec: R22.1 (single transaction for every step), R22.2 (stable step ids), R14 (review binding; the decisions belong to `professional-agent-runtime`); docs/11 section 1; tests named in `design.md`; old tasks 3.8_
### Requirement 13: Outbox events and action identity
**User Story:** As the platform, I want any outward action to be recorded as an intent in the step that created it and sent once under one identity, so that a retry never sends twice.
#### Acceptance Criteria
1. WHEN a step needs an outward action, THE Recourse_Platform SHALL record it as one `outbox_events` row in the step's transaction, with a type, a JSON payload, the payload hash, a unique idempotency key and the status `pending`.
2. THE Recourse_Platform SHALL keep at most one outbox row for an idempotency key, and SHALL NOT overwrite it.
3. THE Recourse_Platform SHALL accept these statuses: `pending`, `paused`, `dispatching`, `reconciliation_required`, `delivered`, `failed` and `cancelled`.
4. WHEN a task is paused or cancelled, THE Recourse_Platform SHALL hold or cancel its `pending` rows, and SHALL mark its `dispatching` rows `reconciliation_required`.
5. WHEN a task resumes, THE Recourse_Platform SHALL return its `paused` rows to `pending`.
6. WHEN an outbox row is dispatched, THE Recourse_Platform SHALL claim it with its own fenced lease and a conditional move from `pending` to `dispatching`, after rechecking current permissions, policy, cancellation, takeover, recipient screening, artifact, review and input versions and budget.
7. WHEN an outbox row is claimed, THE Recourse_Platform SHALL store the exact action hash and a unique dispatch identity, and SHALL reuse that identity on every retry.
8. WHEN a provider's acceptance is uncertain, THE Recourse_Platform SHALL reconcile under the original identity, and SHALL NOT resend until the destination's idempotency or receipt lookup confirms the first attempt did not land.
9. IF a destination offers neither idempotency nor a receipt lookup, THEN THE Recourse_Platform SHALL leave an uncertain send to operational resolution.
10. WHEN a revocation or restriction is observed, THE Recourse_Platform SHALL block rows that have not started, and SHALL report and reconcile rows already in flight without claiming retraction.
11. THE Recourse_Platform SHALL NOT mark a request delivered, booked or engaged before the destination acknowledges it.
12. THE Recourse_Platform SHALL check the action lease and revision when it writes a receipt.
_Traces to old spec: R22.4 (dispatch has its own conditional fenced claim; uncertain delivery is reconciled under the original identity), R22.5 (revocation blocks not-started actions and reports in-flight ones; B03, B04); docs/11 section 1 (dispatch paragraph); steering trust-and-implementation ("Execute idempotently and record acknowledgment. Never label a request as delivered … prematurely"); old tasks 3.8_
### Requirement 14: Projection and recovery
**User Story:** As the platform, I want the progress view to be rebuilt from the step ledger after any crash, so that a lost write to the view can never lose or repeat work.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL treat the step ledger as authoritative and the projection as a view that can be rebuilt from it.
2. WHEN a step has committed, THE Recourse_Platform SHALL project it in a later transaction, writing one `task_projections` row for the task and setting the step's projection state to `projected`.
3. THE Recourse_Platform SHALL carry the step id and state revision in the projection, and SHALL NOT let a projection overwrite a newer one or describe a revision ahead of the task.
4. IF the task has moved past the step's revision, THEN THE Recourse_Platform SHALL mark the step `obsolete` and leave the projection alone.
5. IF a step's output snapshot, authority snapshot, receipt binding or revision is missing, inconsistent or corrupt, THEN THE Recourse_Platform SHALL mark it `reconciliation_required`, log only the error name and write no projection.
6. THE Recourse_Platform SHALL refuse to project a denial as successful output, and SHALL refuse a projection of a review, control or failure step that has an outbox row.
7. WHEN the reconcile sweep runs, THE Recourse_Platform SHALL project up to the batch limit of `pending` steps, oldest first, and a transient error SHALL leave a step `pending`.
8. WHEN a worker finds its job already done or failed, THE Recourse_Platform SHALL recover the job's pending projections before answering.
9. THE Recourse_Platform SHALL NOT replay a model call or an action to rebuild a projection.
10. THE Recourse_Platform SHALL NOT assume that a separate graph saver shares the application transaction.
_Traces to old spec: R22.3 (graph checkpoints are reconstructible projections; a separate saver is not assumed atomic), R12.3 (resume from durable state), docs/11 section 1 step 4 and the paragraph on projections, B02; old tasks 3.8, 3.5_
### Requirement 15: Worker failure ledger
**User Story:** As an operator, I want a failed job to end through the same ledger without any model call or outward effect, so that a failure cannot produce output.
#### Acceptance Criteria
1. WHEN a job cannot complete for an authority, budget, configuration or retry-exhaustion reason, THE Recourse_Platform SHALL record the failure through a restricted step with the step id `worker.failure:<job_id>`.
2. THE Recourse_Platform SHALL make that step a `deny` proof with the single permitted effect `record_failure`, no model call, no memory write, no outbox row and no message cost.
3. THE Recourse_Platform SHALL bound the recorded reason to 1 to 512 characters and keep its hash in the proof.
4. WHEN the job is a personal conversation or a builder job, THE Recourse_Platform SHALL move the task to `failed`; WHEN it is any other task-bound job, THE Recourse_Platform SHALL move the task to `waiting_for_user`.
5. WHEN the failed job is a delegation follow-up, THE Recourse_Platform SHALL also stop the follow-up with the reason.
6. IF a job has no task, THEN THE Recourse_Platform SHALL close only the job row as `failed`, and SHALL NOT create a task or step.
7. WHEN the reconcile sweep finds a job that has used all its attempts and is queued or has an expired lease, THE Recourse_Platform SHALL claim it, hold a brief internal `closing` state, and close it through the failure step in one transaction. A job that is not closed SHALL roll back.
8. THE Recourse_Platform SHALL NOT give an exhausted job a fresh execution allowance.
9. THE Recourse_Platform SHALL reject a failure receipt whose job, state, proof schema, effect list or reason hash does not match.
_Traces to old spec: R12.3 (no duplicate action after restart), R22.1 (failed steps still commit through the ledger), R12.5 (the reason is recorded); steering opensrc-references ("budget exhaustion to expired/failed with reason"); old tasks 3.5, 3.8_
### Requirement 16: Processing jobs
**User Story:** As the platform, I want every request to have one durable job created in the same transaction as the request, so that a crash after the response cannot lose the work.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL create a job in the same transaction that stores its origin (message, conversation request, builder generation, delegation follow-up or document version).
2. THE Recourse_Platform SHALL give each job exactly one origin and one kind, and SHALL allow at most one job per origin.
3. THE Recourse_Platform SHALL allow at most one queued or running `document_version` job per document version.
4. THE Recourse_Platform SHALL accept these job states: `queued`, `running`, `paused`, `cancelled`, `done` and `failed`, plus an uncommitted internal `closing`.
5. WHEN a message goes to a lawyer or firm agent and is not a control message, THE Recourse_Platform SHALL stage one `inbound_request` job for it, carrying the jurisdiction and category the server resolved from the matter.
6. WHEN a retried send finds a job for the message, THE Recourse_Platform SHALL return that job and create no second one.
7. THE Recourse_Platform SHALL store on each job: lease token, attempts, bound task fencing token and revision, lease expiry, outcome, error and dispatch fields.
8. THE Recourse_Platform SHALL require a job's task token and revision to be set together or not at all.
9. WHEN a job's task is cancelled, expired or paused, THE Recourse_Platform SHALL cancel or pause the job and raise its lease token, so a running worker's completion fails.
10. WHEN a job completes, THE Recourse_Platform SHALL set its final state, outcome and error only if the caller holds the current lease token and an unexpired lease, in the same transaction as the step.
_Traces to old spec: R12.1, R12.3 (resume from durable state), R22.1 (completion in the step transaction); docs/06 D35 (the job row is the source of truth); old tasks 3.2, 3.5_
### Requirement 17: Job claim, release and attempts
**User Story:** As the platform, I want a job to be claimable by exactly one worker and retried a bounded number of times, so that a crashing job cannot loop forever.
#### Acceptance Criteria
1. WHEN a worker claims a job, THE Recourse_Platform SHALL in one conditional update move it from `queued` (or from `running` with an expired lease) to `running`, raise its lease token and attempts by one and store the task token, revision and lease expiry.
2. THE Recourse_Platform SHALL refuse a claim when the job has reached `MAX_ATTEMPTS`, which is 3.
3. WHEN a job is task-bound, THE Recourse_Platform SHALL validate the whole task chain and claim the task lease before it claims the job, and SHALL return no claim when either fails.
4. IF a task's chain has no deadline, THEN THE Recourse_Platform SHALL take a normal short lease, count the attempt and close the job as failed through the failure step with the reason "needs renewed permission: this task has no deadline". It SHALL NOT extend the task's authority, and the sweep SHALL NOT wake the closed job again.
5. IF the chain is past its deadline, THEN THE Recourse_Platform SHALL persist the expiry and return no claim.
6. THE Recourse_Platform SHALL provide `claim_next` (oldest runnable job, `FOR UPDATE SKIP LOCKED`) for tests and the development runner only.
7. WHEN a worker fails transiently, THE Recourse_Platform SHALL release the job to `queued` under a fenced update, clear its lease and the task lease, record the error name and keep the attempt.
8. WHEN the failure leaves attempts exhausted, THE Recourse_Platform SHALL close a task-bound job through the failure step (Requirement 15) and any other job as `failed`.
9. WHEN capacity is held by other calls (a retryable budget busy state), THE Recourse_Platform SHALL release the job to `queued` and give back the attempt.
10. IF the worker's lease was replaced, THEN THE Recourse_Platform SHALL change nothing and report that it was superseded.
11. THE Recourse_Platform SHALL provide a one-shot development runner that claims and processes up to N jobs, never loops or waits, and refuses to run in production.
12. THE Recourse_Platform SHALL run jobs of one task one at a time.
_Traces to old spec: R12.3, R12.6, R22.1; steering opensrc-references (openworker loop `rehydrate → validate_authority → execute_step → commit_checkpoint → dispatch_or_wait`); docs/06 D35; old tasks 3.5, 3.7_
### Requirement 18: Worker service: process-job
**User Story:** As Cloud Tasks, I want one endpoint that takes a wake for one job and answers in a way that tells me whether to retry, so that a wake is neither lost nor repeated for no reason.
#### Acceptance Criteria
1. WHEN `POST /tasks/process-job` receives `{job_id}`, THE Recourse_Platform SHALL read the job, claim it, run one step, and end the request after the step commits.
2. THE Recourse_Platform SHALL require every request to pass invoker authentication (Requirement 22).
3. WHEN the `X-CloudTasks-QueueName` header is present and a queue is configured, THE Recourse_Platform SHALL refuse a different queue with 403 `forbidden`.
4. WHEN the `X-CloudTasks-TaskName` header is present, THE Recourse_Platform SHALL refuse a name that does not start with `job-<job_id>-` with 403 `forbidden`.
5. THE Recourse_Platform SHALL treat these headers as checks on top of authentication, and SHALL NOT trust them alone.
6. THE Recourse_Platform SHALL answer 200 with a `result` of: `unknown_job`, `already_completed`, `paused`, `cancelled`, `attempts_exhausted`, `leased_elsewhere`, `superseded`, `processed` or `waiting`.
7. WHEN a job is already `done` or `failed`, THE Recourse_Platform SHALL recover its pending projections first.
8. WHEN a queued job waits only for a sibling job's live task lease, THE Recourse_Platform SHALL answer 409 with `result` `task_busy` and `retryable` true, so the queue delivers it again.
9. WHEN the step raises a transient error or exceeds the step budget, THE Recourse_Platform SHALL release the job in a fresh session and answer 503 with `result` `retry`.
10. WHEN the failure left attempts exhausted, THE Recourse_Platform SHALL answer 200 `attempts_exhausted`.
11. WHEN the worker's outputs were rolled back because a newer lease exists, THE Recourse_Platform SHALL answer 200 `superseded`.
12. WHEN a document stage reports `blocked`, THE Recourse_Platform SHALL answer 200 `waiting` and leave the job queued for the reconcile sweep.
13. THE Recourse_Platform SHALL run the step under `asyncio.wait_for` with the step budget, and SHALL treat a request timeout as no proof that an in-flight effect did not happen.
14. WHEN the worker app starts, THE Recourse_Platform SHALL apply the deployment settings check for the worker component.
_Traces to old spec: R12.3, R12.6, R22.1 and R22.4 (a late wake cannot override a newer lease), R8.6 (worker Services; deployment itself belongs to `operations`); steering stack.md ("Durable tasks"); docs/06 D30, D35; old tasks 1.4 (worker part), 3.5, 3.7_
### Requirement 19: Operating limits
**User Story:** As an operator, I want the worker's time limits to fit together, so that a live step is never taken over and the queue never gives up before the worker answers.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL use these settings by default: application step budget 240 s, worker request timeout 300 s, worker lease 300 s, Cloud Tasks dispatch deadline 360 s, reconcile batch limit 50, re-dispatch age 900 s and dispatch call timeout 10 s.
2. THE Recourse_Platform SHALL refuse to start when the step budget is not below the request timeout, the request timeout exceeds the lease, the dispatch deadline is not above the request timeout or the dispatch deadline exceeds 1800 s.
3. THE Recourse_Platform SHALL split work that cannot finish inside the step budget into bounded continuation steps that each commit.
4. THE Recourse_Platform SHALL treat these limits as selected starting values to validate under task 3.7, and SHALL NOT present them as performance guarantees.
5. THE Recourse_Platform SHALL run the worker as a private Cloud Run service in europe-west1 with no unauthenticated access and a scale-to-zero minimum.
_Traces to old spec: R8.6 (worker Services in europe-west1), R12.2 (waits hold no process); steering stack.md ("P0 operating targets"); docs/06 D30; old tasks 1.4 (worker part), 3.7_
### Requirement 20: Reconcile sweep
**User Story:** As an operator, I want one bounded repair pass that fixes what wakes missed, so that a lost wake, a late deadline or an unprojected step is repaired without manual work.
#### Acceptance Criteria
1. WHEN `POST /tasks/reconcile` is called, THE Recourse_Platform SHALL require invoker authentication and accept an optional `limit` of 1 to 500, defaulting to the batch limit.
2. THE Recourse_Platform SHALL run these passes in this order: enqueue due delegation follow-ups, expire due tasks, project pending steps, resume due research plans and recheck gap plans and consume the change feed, purge originals of deleted documents, then re-dispatch jobs.
3. THE Recourse_Platform SHALL bound every pass by the limit.
4. THE Recourse_Platform SHALL isolate a failure in the follow-up pass, the expiry pass, the research pass and the document purge: roll back, record it, report the error name in `sweep_errors` and still run the later passes and the dispatch pass. The projection pass isolates a failure per step.
5. IF no dispatcher is configured, THEN THE Recourse_Platform SHALL answer 503 `dispatch_not_configured` after the earlier passes have run.
6. THE Recourse_Platform SHALL, in the dispatch pass, first close jobs that have used all attempts (Requirement 15.7), then re-dispatch jobs that were never dispatched, whose confirmed wake is older than the re-dispatch age, or whose lease expired.
7. THE Recourse_Platform SHALL give a replaced confirmed wake a new `dispatch_seq`, and an unconfirmed wake keep its name.
8. THE Recourse_Platform SHALL answer 200 with counts: examined, dispatched, duplicates, failed, exhausted, expired tasks, projected steps, scheduled jobs, the research report and purged originals.
9. THE Recourse_Platform SHALL be safe to call at any time and concurrently, because every pass claims its rows with `SKIP LOCKED` or a conditional update.
10. IF the follow-up pass or the expiry pass raises, THEN THE Recourse_Platform SHALL record it, report its name under `sweep_errors`, report that pass's count as null and run every later pass. The next call repeats it.
_Traces to old spec: R12.3, R12.4, R12.6 (expired tasks and late events), R22.3 (projection recovery); docs/06 D35 ("Outbox and recovery"); old tasks 3.4 (partly, see Requirement 23), 3.5, 3.7_
### Requirement 21: Wake dispatch
**User Story:** As the platform, I want the wake for a committed job to be sent after the commit and repeated safely, so that a failed dispatch never loses or fails the request.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL treat the `processing_jobs` row as the source of truth and a wake as a hint only.
2. THE Recourse_Platform SHALL dispatch a wake only after the job's transaction has committed.
3. THE Recourse_Platform SHALL name a wake `job-<job_id>-<dispatch_seq>`, so a retried wake of the same sequence is a duplicate in Cloud Tasks.
4. WHEN Cloud Tasks reports the task already exists, THE Recourse_Platform SHALL count the wake as dispatched.
5. THE Recourse_Platform SHALL carry only the job id in the wake body.
6. THE Recourse_Platform SHALL set `dispatched_at` only when the wake is confirmed created, and only if `dispatch_seq` is unchanged.
7. IF a dispatch fails, THEN THE Recourse_Platform SHALL record `dispatch_error`, count the attempt, leave the job queued and return `failed` without raising.
8. THE Recourse_Platform SHALL return a dispatch outcome of `dispatched`, `duplicate`, `already_dispatched`, `not_needed`, `not_configured` or `failed`. `not_needed` means the job is not `queued` or `running`.
9. THE Recourse_Platform SHALL build an authenticated Cloud Tasks HTTP task with an OIDC token for the configured service account and audience, the process-job URL, and the dispatch deadline.
10. THE Recourse_Platform SHALL accept an optional schedule time on a wake and set it on the Cloud Tasks task.
11. WHEN dispatch mode is `none`, THE Recourse_Platform SHALL build no dispatcher and the capability report SHALL say dispatch is not configured with the missing settings named.
12. THE Recourse_Platform SHALL refuse the `local_http` development dispatcher in production, and SHALL refuse a future schedule time on it.
13. THE Recourse_Platform SHALL end the read transaction before the network call to Cloud Tasks.
_Traces to old spec: R12.3 (no lost work), R22.4 (dispatch is separate from the step), R8.6; docs/06 D35 ("Wake trigger"); steering stack.md ("Task queue / inbox"); old tasks 3.4 (partly), 3.7_
### Requirement 22: Worker invocation authentication
**User Story:** As an operator, I want only Cloud Tasks and Cloud Scheduler to call the worker, so that nobody else can trigger work.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL require a bearer OIDC ID token on every worker request.
2. WHEN the audience or the invoker allowlist is not configured, THE Recourse_Platform SHALL refuse every request with 401 and name the missing setting.
3. WHEN a token is missing or malformed, THE Recourse_Platform SHALL answer 401.
4. WHEN a token has an intact Google RS256 signature, THE Recourse_Platform SHALL verify it with `google-auth` against Google's certificates, with the audience and a 10 second skew.
5. IF Google's certificates cannot be fetched, THEN THE Recourse_Platform SHALL answer 503 `auth_unavailable` with `retryable` true.
6. WHEN a token's signature is `SIGNATURE_REMOVED_BY_GOOGLE`, THE Recourse_Platform SHALL accept it only when `worker_trust_cloud_run_iam` is set, and SHALL still check the audience, expiry, issued-at, a Google issuer and the email.
7. WHEN `worker_trust_cloud_run_iam` is not set and the signature is redacted, THE Recourse_Platform SHALL answer 401.
8. WHEN a token is HS256, THE Recourse_Platform SHALL accept it only when a development secret is set and the environment is not production, and SHALL otherwise answer 401.
9. THE Recourse_Platform SHALL require a verified email in the token that is in the invoker allowlist, and SHALL answer 403 otherwise.
10. THE Recourse_Platform SHALL refuse to start a deployed worker unless the allowlist holds Google service accounts, includes the Cloud Tasks service account, and `worker_trust_cloud_run_iam` is set.
11. THE Recourse_Platform SHALL NOT use the Clerk sign-in on worker routes.
_Traces to old spec: R8.6 (authenticated Cloud Run worker), R12.6 (nobody else can wake work); steering stack.md ("authenticated OIDC requests and restricted invocation permissions"); docs/06 D35 (redacted-signature paragraph); old tasks 1.4 (worker part)_
### Requirement 23: Timer wakes and waiting
**User Story:** As a task owner, I want timed behaviour, such as follow-ups and research waits, to happen on time without a process waiting for it, so that waiting costs nothing and still ends.
#### Acceptance Criteria
1. WHEN work must wait for a user, a lawyer, a peer or a time, THE Recourse_Platform SHALL persist the wait in the database and end the request, and SHALL NOT hold a process, a loop or a model call.
2. THE Recourse_Platform SHALL have no general timer subsystem and no per-task wake time field.
3. THE Recourse_Platform SHALL carry each timed behaviour in its own table with its own due time: delegation follow-ups (`due_at`), research waits (`wait_until`) and task deadlines (`expires_at`).
4. WHEN the reconcile sweep runs, THE Recourse_Platform SHALL act on every such behaviour that is due, up to the batch limit.
5. THE Recourse_Platform SHALL treat the reconcile schedule as the timing resolution of every timed behaviour. The reference deployment calls it every minute.
6. THE Recourse_Platform SHALL NOT use the Cloud Tasks schedule time for any wake today.
7. WHEN a follow-up becomes due, THE Recourse_Platform SHALL revalidate the client's current authority before it creates the follow-up job, and SHALL stop the follow-up if the authority is gone.
8. THE Recourse_Platform SHALL leave the content and quiet-hours rules of follow-ups to `professional-agent-runtime`, and research waits to `legal-research`.
_Traces to old spec: R12.2 (waiting persists state without model generation), R12.1 (wake rules); old tasks 3.4 (event and timer wakes without model polling; met by the sweep only, see Open question 1); docs/06 D35 ("`schedule_time` is available for later timer wakes")_
### Requirement 24: Recovery from restarts, duplicates and closed browsers
**User Story:** As a user, I want my work to carry on after the browser closes or a worker restarts, and not to be done twice, so that I can leave and come back.
#### Acceptance Criteria
1. WHEN the client closes the browser after a request is accepted, THE Recourse_Platform SHALL continue the job, because the job and its wake do not depend on the client.
2. WHEN a worker dies mid-step, THE Recourse_Platform SHALL leave its staged writes uncommitted, so the next worker that claims the job after the lease expires starts from the last committed step.
3. WHEN a new worker claims a job, THE Recourse_Platform SHALL rehydrate from durable state, revalidate authority and then run the next bounded step.
4. WHEN a wake is delivered twice, THE Recourse_Platform SHALL produce one output and one receipt, because the second delivery finds the job done, leased or superseded.
5. WHEN a stale worker commits late, THE Recourse_Platform SHALL fail its guard and roll back all its writes, including its job completion, timeline event and outbox row.
6. WHEN a step committed but its projection did not, THE Recourse_Platform SHALL rebuild the projection from the ledger without a new model call or action.
7. WHEN a request is cancelled during a model call, THE Recourse_Platform SHALL keep the accounted usage and roll back the output.
8. WHEN a late reply, review or event arrives for a cancelled, paused or expired task, THE Recourse_Platform SHALL archive or hold it and SHALL NOT start new outward action.
9. WHEN a model call's outcome is unknown, THE Recourse_Platform SHALL NOT repeat it on a delivery retry.
10. THE Recourse_Platform SHALL treat test fault injection as a test tool and not as product behaviour.
_Traces to old spec: R12.3 (browser closes or worker restarts; no duplicate outward action), R12.6 (late events and stale workers), R22.5 (provider acceptance races); docs/08 section 8 (runtime acceptance scenarios 1 to 6); old tasks 3.7_
### Requirement 25: Wake-time revalidation
**User Story:** As a client, I want a task to recheck what it may do each time it wakes, so that old permission cannot be used after it has gone.
#### Acceptance Criteria
1. WHEN a job is claimed, THE Recourse_Platform SHALL validate the whole task chain for cancellation, state, budget wait and lifetime.
2. WHEN a request is processed or a step commits for a mandate-bound task, THE Recourse_Platform SHALL recheck, under lock, that the mandate is active, not flagged for re-consent and not past its expiry date, that its grantor, grantee and matter match the root, and that the task limits do not exceed the mandate's.
3. WHEN a task has no mandate, THE Recourse_Platform SHALL recheck the builder or personal-agent authority instead, and SHALL require a personal agent for a private task.
4. WHEN a received request is validated, THE Recourse_Platform SHALL recheck its named recipient, message type, thread, sender and task branch.
5. WHEN a step commits, THE Recourse_Platform SHALL ask the owning service to recheck authority, input and evidence revisions, and SHALL use the result as the authority proof.
6. WHEN a take-over, revocation or restriction lands while a model response is in flight, THE Recourse_Platform SHALL hold the accounted result without failing the client's ability to receive a human reply.
7. THE Recourse_Platform SHALL leave the recheck of source freshness and of memory or fact revisions to the owning services (`legal-research`, `personal-agent`, `matters-and-memory`), and SHALL fail the step when their check fails.
8. THE Recourse_Platform SHALL NOT treat a stored snapshot or a cached permission result as current authority.
_Traces to old spec: R12.4 (recheck permissions, source freshness, memory revisions, cancellation and budget before every wake and dispatch), R13.4 (no authority from the past), R22.1 (authority revision); steering trust-and-implementation ("Revalidate authority, memory, source freshness, cancellation and budget at each wake and before dispatch"); docs/08 section 6; old tasks 3.3, 3.5_
### Requirement 26: Model route and roles
**User Story:** As a developer, I want one route for every model call and the model for each role set in configuration, so that providers can change without code changes and nothing bypasses the guards.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL send every model call through LiteLLM. Only `app/llm/litellm_provider.py` SHALL call it for inference, and `app/llm/privacy.py` SHALL be the only other module that imports it.
2. THE Recourse_Platform SHALL select the provider through `get_provider()`, which builds a LiteLLM provider unless `llm_provider` is `mock`.
3. IF `llm_provider` is `mock` and the environment is production, THEN THE Recourse_Platform SHALL refuse to build a provider.
4. THE Recourse_Platform SHALL refuse to start a deployed (staging or production) service when `llm_provider` is not `litellm`.
5. THE Recourse_Platform SHALL map the roles `primary`, `bulk` and `fallback` to model strings in settings. The defaults are `vertex_ai/gemini-3.8-flash`, `bedrock/eu.anthropic.claude-haiku-5-5` and `bedrock/eu.anthropic.claude-sonnet-5-5`.
6. THE Recourse_Platform SHALL keep model strings out of business logic, and callers SHALL ask for a role.
7. WHEN a model is on Vertex AI, THE Recourse_Platform SHALL route to the configured Vertex project and location, which is `europe-west1` or `global`.
8. WHEN a model is on Bedrock, THE Recourse_Platform SHALL route to the configured AWS region, which is `eu-north-1`, and, when a role ARN is set, SHALL use the Google identity token with the configured audience to assume that role, and SHALL store no AWS key.
9. THE Recourse_Platform SHALL use the EU inference-profile model strings for Bedrock in deployments, as D39 requires.
10. THE Recourse_Platform SHALL refuse to start a deployed service unless each role's model string uses the matching provider prefix and has a current, regional budget rate.
11. THE Recourse_Platform SHALL NOT send sampling parameters to Gemini 3 models.
12. THE Recourse_Platform SHALL NOT treat a configured model name as proof of availability in the region or account.
13. THE Recourse_Platform SHALL NOT call a model from the API process. Only the worker, through the task-bound wrapper, calls models.
_Traces to old spec: stack steering ("LLM routing via LiteLLM", "Model strings live in config"), R3 (model memory is not legal authority; belongs to `legal-research`), R8.6; docs/06 D20, D21, D24, D37, D39; steering drift on the AWS region is Open question 3; old tasks 1.4_
### Requirement 27: Provider interface and the task-bound wrapper
**User Story:** As a developer, I want one small provider interface and a wrapper that puts every task-bound call under a reservation, so that no call spends outside a task's limits.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL define the provider interface as: `model_for(role)`, `plan_completion(messages, role, max_tokens)`, `complete(messages, role, temperature, max_tokens)` and `complete_structured(messages, schema, role, temperature)`.
2. THE Recourse_Platform SHALL define a completion result with text, concrete model, input and output tokens, usage source and finish reason, and a completion plan with the exact input count, the output cap, the count source and the approved per-token rates and their expiry.
3. THE Recourse_Platform SHALL make `plan_completion` count the input with the provider's own counter, refuse an estimate, and refuse a missing or expired rate or a rate whose region does not match the route.
4. THE Recourse_Platform SHALL give each task-bound job a `TaskModelProvider` built from the raw provider, the task id, the job id, the lease token and a call sequence.
5. WHEN `TaskModelProvider.complete` runs, THE Recourse_Platform SHALL, in this order, return a cached result for the same call key and input hash, plan the completion, reserve capacity, call the provider, and settle the result in a separate session.
6. THE Recourse_Platform SHALL cap each call's output at the setting `task_max_output_tokens` (1536), or `builder_max_output_tokens` (4096) for a builder job, and a caller's smaller cap.
7. WHEN the provider rejects a call before it ran, THE Recourse_Platform SHALL release the reservation with an error code.
8. WHEN the outcome is any other failure, including a cancellation, THE Recourse_Platform SHALL mark the reservation uncertain, shielded from the cancellation.
9. IF settling fails after the provider answered, THEN THE Recourse_Platform SHALL mark the reservation uncertain.
10. THE Recourse_Platform SHALL refuse a result whose finish reason is not `stop`, and keep its usage and draft.
11. WHEN the token counter is throttled or unreachable, THE Recourse_Platform SHALL raise a retryable busy error and reserve nothing.
12. THE Recourse_Platform SHALL give the reservation, settlement, release and uncertain rules, the allowances and the call limits to `usage-budgets`.
_Traces to old spec: R12.5 and R16.6 (the interface point; accounting belongs to `usage-budgets`), R22.1 (budget reservation in the step); steering stack.md ("All model calls go through LiteLLM. Never call provider SDKs directly"); old tasks 3.6, 1.4_
### Requirement 28: Provider privacy guard
**User Story:** As a client, I want my private text kept out of provider logs, callbacks and shared caches, so that the model route cannot leak it.
#### Acceptance Criteria
1. WHEN a model call is about to run, THE Recourse_Platform SHALL call `private_sdk()`, which sets LiteLLM's message logging off, debug and raw logging off, redaction on and the no-log flag, as process-wide settings.
2. IF LiteLLM has any success, failure, input, service or audit callback, any pre or post call rule, any cache, a breadcrumb or a user logger function, THEN THE Recourse_Platform SHALL refuse the call with a privacy-unavailable error and SHALL NOT remove the integration.
3. THE Recourse_Platform SHALL load the Gemini context-caching helper before the first call, accept only the "cache" markers that import adds, and remove only those.
4. THE Recourse_Platform SHALL refuse the call if the helper adds anything else.
5. THE Recourse_Platform SHALL pass `no-log`, `caching` off and empty callback lists with every call.
6. THE Recourse_Platform SHALL recheck the guard on every call, including each structured retry and each token count.
7. WHEN the guard fails, THE Recourse_Platform SHALL refuse before counting tokens, generating or queueing a retry, and the failure SHALL reach the job as a resource-budget stop, which ends in the failure ledger (Requirement 15).
8. THE Recourse_Platform SHALL disable library logs that may carry content.
_Traces to old spec: steering trust-and-implementation ("sensitive narratives out of logs/URLs", "Keep secrets server-side"), R8 (privacy gates); audit 3 A5; no numbered old criterion; old tasks 1.4_
### Requirement 29: Provider failure classification
**User Story:** As the platform, I want to know whether a failed provider call did any work, so that the right capacity is held or released.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL classify a provider failure as a no-execution rejection only when the provider answered before inference with an authentication, permission, model-not-found, rate-limit or bad-request error (including context too large), or when the connection was never established.
2. THE Recourse_Platform SHALL give each no-execution rejection a stable error code (for example `provider_authentication_rejected`, `provider_rate_limited`, `provider_connection_not_established`).
3. THE Recourse_Platform SHALL NOT classify any timeout as a no-execution rejection, because the request may have run.
4. THE Recourse_Platform SHALL treat every unclassified failure as unknown.
5. THE Recourse_Platform SHALL classify a failure as transient when its status is 408, 429, 500, 502, 503 or 504, or its type names a timeout, rate limit, outage or connection error, searching the exception chain to a depth of 8.
6. THE Recourse_Platform SHALL use the transient test only for calls that do no billable work, such as token counting.
7. THE Recourse_Platform SHALL leave what each class does to capacity to `usage-budgets`.
_Traces to old spec: R12.3 (an unknown provider outcome is not repeated blindly), R22.4 (uncertain provider outcomes are reconciled, not resent); steering trust-and-implementation ("Do not treat a request timeout as cancellation of an in-flight effect"); audit 3 A5; old tasks 3.8_
### Requirement 30: Structured output and bounded retry
**User Story:** As a developer, I want a model's structured answer checked by the schema and retried a fixed number of times, so that bad output never reaches the application as valid.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL declare each structured model output as a Pydantic model and return only a validated instance.
2. WHEN validation fails, THE Recourse_Platform SHALL retry the same model with the previous answer and a list of the failing field paths and messages, up to 2 retries, which is 3 attempts.
3. THE Recourse_Platform SHALL leave the failing input values out of the retry message and the error summary.
4. IF the last attempt still fails validation, THEN THE Recourse_Platform SHALL raise the validation error to the caller.
5. THE Recourse_Platform SHALL NOT use a second model to repair an answer.
6. WHEN a structured call is task-bound, THE Recourse_Platform SHALL put the schema in the prompt as JSON Schema text, SHALL send each attempt as its own reserved call and SHALL validate with the schema's JSON parser.
7. WHEN a structured call is not task-bound, THE Recourse_Platform SHALL pass the schema as the provider's response format.
_Traces to old spec: steering opensrc-references ("All LLM outputs are Pydantic BaseModel … On schema failure, retry"), stack.md; R21 (the draft shape belongs to `legal-research`); audit 3 A5 (retry mechanics were not traced; they are traced here); old tasks 1.4_
### Requirement 31: Agent state machines and LangGraph
**User Story:** As a developer, I want to know where LangGraph is used and where the application ledger rules, so that no one assumes a graph checkpoint is durable state.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep state transitions, memory access and authorisation in application code, and SHALL NOT leave them to a model.
2. THE Recourse_Platform SHALL use LangGraph only for the personal preparation graph (extract, then respond), compiled with the checkpointer disabled and a recursion limit of 4, with tracing off.
3. THE Recourse_Platform SHALL treat that graph's state as ephemeral, and recover from the application's committed extraction step.
4. THE Recourse_Platform SHALL run the professional agent and the delegation runtime as hand-written code in the worker, not as graphs.
5. THE Recourse_Platform SHALL NOT use `AsyncPostgresSaver`, `interrupt()` or the `create_deep_agent` base today.
6. THE Recourse_Platform SHALL treat the task state names and the human-wait states as the application's, as `durable_tasks.state` and review rows, not as graph nodes.
_Traces to old spec: stack steering ("LangGraph for all agent state machines"), steering opensrc-references (AsyncPostgresSaver, `interrupt()`, deepagents), R22.3 (graph is a projection); see Open question 2; old tasks 3.1 (the graph part), 3.3, 3.8_
### Requirement 32: Runtime acceptance scenarios
**User Story:** As a release owner, I want the runtime scenarios B01 to B28 mapped to the requirements that carry them, so that each milestone gate can be checked against a named behaviour.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL pass B01 (stale fencing token or revision: zero step, outbox, memory or budget mutation) through Requirements 8, 9 and 11.
2. THE Recourse_Platform SHALL pass B02 (crash after commit before projection: rehydrate, one action identity, no second spend) through Requirements 11 and 14.
3. THE Recourse_Platform SHALL pass B03 (revocation or takeover races dispatch: block not-started sends, reconcile in-flight sends, no false retraction) through Requirements 6 and 13.
4. THE Recourse_Platform SHALL pass B04 (timeout after provider acceptance, duplicate id with a changed payload: reconcile the original identity, reject the conflict, no blind resend) through Requirements 11, 13 and 29.
5. THE Recourse_Platform SHALL carry the other scenarios B05 to B28 on their owning specs, and SHALL pass them using these requirements: guarded commit and receipts for B08, B15 and B22 (Requirements 9, 10); stop and invalidation of pending work for B12 and B15 (Requirement 6); stale evidence and withdrawn sources for B23 (Requirements 14, 25); category suspension for B28 (Requirement 25).
6. WHEN the roadmap gates a milestone on B01 to B28, THE Recourse_Platform SHALL treat a passing check of this requirement as necessary and not as sufficient.
7. THE Recourse_Platform SHALL treat B01 to B28 as acceptance scenarios, and SHALL NOT treat a passing package check or a unit test of one guard as proof that the scenario passes end to end.
_Traces to old spec: R22.5 (B01 to B04), R28 and docs/11 section 8 (B01 to B28 as one table), old task 10.13 (runtime scenarios only; the rest belongs to the specs named in `design.md`, "B01 to B28 mapping")_
## Open questions
Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.
1. **Timer wakes: sweep or general timers.** Requirement 23 records that timed behaviour happens only through the reconcile sweep. Options: (a) keep the sweep as the only timer, with a one-minute cadence, and rewrite old task 3.4 to say so; (b) also create a Cloud Tasks wake with `schedule_time` at each due time, with the sweep as the backstop; (c) add a general `wake_at` and `wake_reason` to the task, as docs/08 section 6 shows. Today: `Wake.schedule_time` and the Cloud Tasks `schedule_time` field exist but nothing passes a value. Follow-ups use `due_at`, research uses `wait_until`, and tasks use `expires_at`. Cloud Scheduler calls the sweep every minute in the reference setup, so a timed behaviour can be up to a minute late and an outage of the scheduler delays all of it.
2. **LangGraph.** (Owned here; the steering change is the roadmap's steering handoff S5, not a task of this spec.) stack.md says LangGraph for all agent state machines, with `AsyncPostgresSaver`, `interrupt()` at review nodes and `create_deep_agent`. Options: (a) record a decision in docs/06 that the application ledger replaces the saver and that agents are hand-written, and update stack.md; (b) migrate the professional and delegation runtimes to graphs that project from the ledger; (c) do (a) now and revisit when legal agents arrive. Today: LangGraph is used for one two-node graph with the checkpointer off. No saver, no `interrupt()`, no deep agent. R22.3 and docs/11 already say the graph is a projection, which the code satisfies by having none.
3. **AWS region in steering.** The steering annotation is owned by `operations` Open question 14 and task 10.1 (roadmap conflict C15, steering handoff S4); answered there. Decided 2026-11-12 (D50): steering uses `eu-north-1` for AWS and Vertex `global` for model calls only; steering was updated in commit 4a88c95. This spec keeps only the code side (the `eu.` profile check, task 4.4). The question text follows as history. Earlier, stack.md and trust-and-implementation said AWS `us-east-1` for Bedrock and SES. D37 moved it to `eu-north-1` and D39 added the EU inference profiles and the Vertex `global` endpoint. Options: (a) update the steering files; (b) add a drift note to docs/06 and leave the steering as history. Today: config and the deployment check require `eu-north-1`. The `bulk_model` and `fallback_model` defaults are now the EU profile strings `bedrock/eu.anthropic.claude-haiku-5-5` and `...sonnet-5-5` (changed 2026-11-12), matching the deployment settings. Nothing in code checks that a deployed Bedrock model string is an `eu.` profile.
4. **Outbox dispatch.** Requirement 13 states the rule from docs/11 section 1: a fenced `pending → dispatching` claim, an action hash, a dispatch identity and reconciliation. Options: (a) build the dispatcher before the first external effect (email through SES, a referral, a calendar item); (b) drop the table from the contract until an external effect exists. Today: `commit_step` can write an outbox row, but no caller passes an outbox type. Replies are written to the database inside the step. The pause, cancel and resume code handles outbox statuses, and nothing claims, sends or reconciles a row. No code sends email.
5. **`waiting_for_agent` and `scheduled`.** Options: (a) keep them for legal agents (group 12) and mark them reserved; (b) remove them until needed. Today: they are in `TASK_STATES` and count as executable, and nothing writes them. Follow-ups use their own `scheduled` state on `delegation_followups`, not on the task.
6. **Tasks with no deadline.** Decided 2026-11-12: option (c), the stricter one; `_take_lease` closes such a job as failed through `worker_failure.record` (reason "needs renewed permission: this task has no deadline"), with no migration that silently extends authority. Question text as history: A legacy task with no `expires_at` is never claimed. Options: (a) a migration that gives each live legacy root the default lifetime; (b) make the sweep set it; (c) fail those jobs with a clear reason. Today: `_take_lease` returns no claim, the wake answers `leased_elsewhere`, the job stays queued without an attempt, and the sweep wakes it again every 15 minutes. `create` always sets a deadline, so only rows from before that rule are affected. `reserve_message` gives a legacy root a deadline when a message is reserved, which a job-only task never reaches.
7. **Lease renewal.** The lease is 300 s and the step budget is 240 s, with no renewal. Options: (a) keep it; (b) add a renewal for continuation steps that need longer. Today: no renewal. A step that finishes in 240 s commits inside the lease. Any longer step must be split.
8. **Direct task creation.** `POST /v1/agent-tasks` creates a root or child task. The app uses only pause, resume and cancel. Options: (a) keep it as the way child tasks are made, for the delegation work to come; (b) restrict it to children; (c) remove create, list and get until a client needs them. Today: a root task made through it has no mandate and no job, so it can run nothing, and no runtime code creates child tasks. Task hop depth is therefore enforced only for tasks made through this route.
9. **Failure state of inbound tasks.** After a failed inbound or follow-up job the task goes to `waiting_for_user`, not `failed`. Options: (a) keep, so the coordination task stays usable for other recipients; (b) use `failed` for the branch and keep the root running. Today: `waiting_for_user`, with the reason on the task. A client sees a waiting task with a stop reason.
10. **Mandate expiry date and time zone.** The coordination task ends at 00:00 UTC on the day after `expires_at`. The permission check compares the date string to the database date. Resume compares it to the server's local `date.today()`. Options: (a) use UTC database time in all three; (b) keep. Today: they can differ near midnight on a server not on UTC. `AgentMandate.expires_at` is never set (see `consent-and-agent-network` Open question 1), so it has not shown.
11. **Fallback model.** Options: (a) route to the fallback role when the primary fails validation twice; (b) remove the role until it is needed. Today: `ModelRole.FALLBACK` is configured, priced and checked at deployment, and no code asks for it. `bulk` is used for fact extraction only.
12. **Structured retry outside a task.** `LiteLLMProvider.complete_structured` retries with the provider's response format and does not set `num_retries`. Options: (a) pin `num_retries=0` and test it, as `complete` does; (b) leave it. Today: only the worker's task-bound wrapper is used in production, which sets no response format and reserves each attempt. The raw path is reached by tests only. Whether LiteLLM would retry silently was not verified.
13. **Isolation of the first sweep passes.** Decided 2026-11-12: option (a), isolate all passes (`isolated_pass` in `app/workers/service.py`). Question text as history: Requirement 20.10 records that a raise in the follow-up or expiry pass stops the sweep before dispatch, while the research and purge passes are isolated. Options: (a) isolate all passes, so one failure never blocks re-dispatch; (b) keep, so a persistent fault shows as a failing scheduler job. Was: (b). The scheduler job fails and the next call repeats the passes, but no job is re-dispatched while the fault lasts.
