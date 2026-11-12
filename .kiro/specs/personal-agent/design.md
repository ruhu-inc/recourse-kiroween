# Design Document
## Overview
This design covers the client's conversation with their personal agent and the client app that holds it. It describes the code as it is at HEAD `d4ea196`, then lists where the code is behind the requirements.
The design has five parts:
1. **Accept.** `POST /v1/inquiries/{id}/messages` calls `conversation_work.enqueue`. It locks the matter, deduplicates on `(matter, client_request_id)`, refuses a second active response, provisions the personal agent, and stores the private task, the user turn, the conversation request and the job in one commit. The API sends the worker wake after the commit.
2. **Prepare.** A worker runs `conversation_work.process`. It validates the private task, rebuilds the context hash, runs the two-node graph in `agents/conversation.py`, commits an extraction checkpoint between the nodes, and commits one result step.
3. **Guard.** Before the reply turn is stored, `legal_guard.guard` replaces any reply that states a legal rule. If the request has a research plan, the job goes to the research runner instead.
4. **Show.** `GET /v1/inquiries/{id}/timeline` returns the turns in order. Event turns are enriched with server-resolved names. `GET …/requests` and `GET …/requests/{id}` return the state and the reply.
5. **App.** `App.tsx` holds the views, `useConversationWork` polls the request list, and `MatterTimeline` renders the turns.
Facts, memory rules and fact correction belong to `matters-and-memory`. The step ledger, leases and the worker service belong to `durable-runtime`. Model accounting belongs to `usage-budgets`. Research runs and sourced replies belong to `legal-research`. The network events belong to `consent-and-agent-network` and `professional-agent-runtime`. This design only covers how a conversation reaches the client.
## Architecture
### Sequence: message, worker, reply
```mermaid
sequenceDiagram
    autonumber
    actor C as Client (web app)
    participant API as Backend API
    participant DB as Cloud SQL
    participant CT as Cloud Tasks
    participant W as Worker service
    participant M as Model provider
    C->>API: POST /v1/inquiries/{id}/messages {message, client_request_id}
    API->>DB: lock matter; dedupe; check no active response
    API->>DB: personal agent (insert if none); private task; user turn; request; job (one commit)
    API->>CT: wake job (after commit)
    API-->>C: 202 request view (state queued, dispatch_state)
    loop every 1.5 s while queued or running
        C->>API: GET /v1/inquiries/{id}/requests
        API-->>C: latest 20 requests, no reply
    end
    CT->>W: authenticated wake
    W->>DB: claim job; validate task; rebuild context hash
    Note over W: hash differs: job failed "Facts or context changed"
    W->>M: extract facts (bulk model)
    W->>DB: commit step conversation.extract (candidates_hash, next call sequence)
    W->>M: respond (primary model)
    W->>DB: one guarded commit: candidate facts + agent turn (guarded?) + job done + task succeeded
    C->>API: GET /v1/inquiries/{id}/requests (no active job)
    C->>API: GET /v1/inquiries/{id}/summary and /timeline (onSettled)
    API-->>C: reply turn, candidate facts
```
### Worker flow
```mermaid
flowchart TD
    A[claim job] --> B{research plan?}
    B -- yes --> R[research runner: legal-research]
    B -- no --> C[validate_task: state, lifetime, require_personal_authority]
    C -- context hash differs --> F[worker_failure.record: job failed + reason]
    C --> D[load extraction checkpoint if any]
    D --> E{checkpoint?}
    E -- no --> X[extract node: bulk model]
    X --> K[commit step conversation.extract]
    K --> P[respond node: primary model]
    E -- yes --> P
    P --> G[legal_guard.guard on reply text]
    G --> S[commit step conversation.result: facts, agent turn, job done, task succeeded]
```
The graph is `START → extract → respond → END`. When a valid checkpoint exists, the graph starts at `respond` with the saved facts.
### Lock order
The matter row is locked first (`_load_owned(..., lock=True)`) and then the user row (`SELECT … FOR UPDATE`) for first-access provisioning. `add_turn` locks the matter again. Task rows are locked inside `task_service.create`. The full order for consent and sending is in `consent-and-agent-network`.
## Components and Interfaces
### Endpoints
All endpoints except coverage need a signed-in user. Errors use the problem shape from `app/core/problem.py`: `{code, message, retryable, correlation_id}`. A request body that fails validation returns FastAPI's 422 list instead.
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /v1/inquiries/{id}/messages` | `message` (1–10,000, must contain a non-space), `client_request_id` (`^[A-Za-z0-9_-]{1,128}$`), `remember_as?` (ignored) | 202 `ConversationRequestView` | 404 matter not the caller's; 409 `conversation_conflict` (reused id with another message, an active response, or a task that cannot take work); 422 validation |
| `GET /v1/inquiries/{id}/requests` | none | `ConversationRequestView[]`, newest 20, `reply` null | 404 |
| `GET /v1/inquiries/{id}/requests/{request_id}` | none | `ConversationRequestView` with `reply` when the job is `done` | 404 |
| `GET /v1/inquiries/{id}/timeline` | none | `{turns: TimelineTurnView[]}` | 404 |
| `GET /v1/my-agent` | none | `{agent_id, agent_type, display_name, status}` | unauthenticated |
| `GET /v1/coverage` | none, no sign-in | `CoverageResponse` | 503 `{code, status: "unavailable"}`; 502 `{code, status: "error", request_id}` |
`ConversationRequestView`: `request_id`, `client_request_id`, `user_turn_id`, `task_id`, `job_id`, `state` (job: `queued | running | paused | cancelled | done | failed`), `task_state` (or `unavailable`), `dispatch_state`, `reason`, `reply`.
`AgentReplyResponse` (the `reply`): `text`, `model`, `is_legal_authority`, `confirmed_facts[]`, `candidate_facts[]`, `assessment` (only for a `legal_assessment` turn).
`TimelineTurnView`: `id`, `role`, `text`, `kind`, `data`, `seq`, `created_at`.
`CoverageResponse`: `jurisdictions[]`, `topics[]`, `languages[]`, `note`, and, only when the live corpus flag is on, `status`, `code`, `counts`, `jurisdiction_document_counts`. Null fields are dropped from the response.
The pause, resume and cancel calls the app uses are `POST /v1/agent-tasks/{task_id}/pause|resume|cancel`. They belong to `durable-runtime`.
### Services
| Service | Responsibility |
|---|---|
| `app/api/inquiries.py` | HTTP mapping. `ask_agent` (:361), `conversation_requests` (:382), `conversation_request` (:400), `_conversation_view` (:322), `inquiry_timeline` (:187), `_enrich_event` (:73), `_to_turn_view` (:117). |
| `app/services/conversation_work.py` | `enqueue` (:118), `context` (:54), `require_personal_authority` (:91), `process` (:176). `ConversationConflict`. |
| `app/services/conversation_checkpoint.py` | Loads, authorises and stages the extraction artifact; `candidates` and `result_payload`. |
| `app/agents/conversation.py` | `prepare`: the two-node graph. |
| `app/services/personal_agent.py` | `explain`: the system prompt and the primary-model call. `AgentReply`. |
| `app/services/extraction.py` | `extract_facts` with the bulk model. Controlled keys belong to `matters-and-memory`. |
| `app/research/legal_guard.py` | `asserts_legal_rule`, `guard`, `GUARDED_TEXT`. |
| `app/services/inquiry_service.py` | `add_turn` (:132), `timeline` (:158), `conversation_context` (:173), `_next_seq` (:121). |
| `app/api/network.py` `my_agent` (:115) | Provisions the personal agent on first read. |
| `app/api/coverage.py` `coverage` (:18) | The coverage states. |
| `app/workers/dispatch.py` `dispatch_job` | Sends the wake after commit and returns an outcome word. |
| `frontend/src/App.tsx` | Views, load, `openMatter`, `newChat`, `createMatter`, `send`, `attach`, `turnContent`, the pending-response block and the sidebar wiring. |
| `frontend/src/lib/useConversationWork.ts` | `submit` with a stable request id, polling, `control`, `refresh`. |
| `frontend/src/components/Composer.tsx`, `AgentPresence.tsx`, `AppSidebar.tsx`, `MatterTimeline.tsx`, `MessageContent.tsx` | The input, the presence, the navigation and drawer, the timeline items and the safe Markdown. |
| `frontend/src/AuthGate.tsx` | Clerk sign-in; registers the token provider. |
### Timeline turn kinds and who owns them
Every `add_turn` caller at HEAD, with the role and kind it writes:
| Role | Kind | Written by | Owning spec | Rendered in `turnContent` |
|---|---|---|---|---|
| `user` | empty | `conversation_work.enqueue` | personal-agent | Yes, as "You" |
| `agent` | empty | `conversation_work.process` (result step) | personal-agent | Yes, as the agent's message |
| `user` | `research_question` | `research/service.py` (first run of a plan) | legal-research | Yes, as a user message |
| `agent` | `legal_assessment` | `research/service.py` `_record_reply`; `research/runner.py` | legal-research | Yes, as an agent message (text only) |
| `event` | `research_run` | `research/service.py` (second and later runs) | legal-research | No: default branch |
| `event` | `assessment_stale` | `research/dependents.py` | legal-research | No: default branch |
| `event` | `mandate_granted` | `api/network.py` `grant_mandate` | consent-and-agent-network | Yes, as a consent item |
| `event` | `request_sent` | `api/network.py` `send_peer_message` | consent-and-agent-network | Yes |
| `event` | `reply` | `workers/processor.py` `_record_outcome_turn`; `review_service.py`; `thread_control.py` | professional-agent-runtime | Yes, as a peer message |
| `event` | `waiting` | `processor._record_outcome_turn` (`review_opened`, `held_for_human`) | professional-agent-runtime | Yes |
| `event` | `prepared_private` | `processor._record_outcome_turn` | professional-agent-runtime | Yes |
| `event` | `declined` | `processor._record_outcome_turn` | professional-agent-runtime | Yes |
| `event` | `human_control` | `thread_control.py` | professional-agent-runtime | Yes |
| `event` | any other `outcome` string | `processor._record_outcome_turn` passes it through | professional-agent-runtime | No: default branch |
| `system` | none | no backend writer | personal-agent | Yes, for local notes only |
The model comment on `ConversationTurn` lists `failed` as an event kind. Nothing writes it at HEAD (consent-and-agent-network records this too).
### Coverage states
| Flag `live_legal_corpus_enabled` | Adapter | Response |
|---|---|---|
| off | not used | `jurisdictions []`, `topics []`, `languages ["en"]`, note "No legal jurisdiction or topic is activated yet…" |
| on | not configured | `status "blocked"`, `code` = adapter state, all lists empty, note "The legal corpus adapter is not configured; legal answers are unavailable." |
| on | configured, call succeeds | `status "available"`, sorted jurisdictions, `counts`, `jurisdiction_document_counts`, `topics []`, `languages []`, note = upstream notice or "Coverage as reported by Open Alvary; topic coverage is not reported." |
| on | upstream asks to retry | HTTP 503 `{code, status: "unavailable"}` |
| on | upstream error | HTTP 502 `{code, status: "error", request_id}` |
### The legal guard
`asserts_legal_rule(text)` tests seven case-insensitive patterns. They cover: a section or article number near "act", "code", "law", "statute" or "regulations"; "the law/courts/act … says/requires/prohibits/allows…"; "you/they/a landlord … are/is entitled/required/obliged/bound"; "is/would be … illegal/unlawful/void/unenforceable"; "legally/by law … required/entitled/binding…"; "under the … Act/Code/Law/Directive"; and "you can/must … legally/lawfully". `guard(text)` returns `(GUARDED_TEXT, True)` on a match, else `(text, False)`. `GUARDED_TEXT` says the agent has no sourced evidence in this chat, will not answer from memory, can run a sourced research check, and can meanwhile help list facts, documents and questions for a professional.
The system prompt in `personal_agent.py` also tells the model not to state a legal rule. The prompt is advice to the model. The guard is the enforcement.
### Client request id in the app
`useConversationWork.submit(message, matterId)` keeps `retry = {matterId, message, id}` in a ref. A new `crypto.randomUUID()` is made only when the pair differs from the saved one. The id is cleared when the call succeeds. In `finally` the hook refreshes the request list, so an accepted request whose answer was lost is found by the next poll.
## Data Models
### ConversationTurn (`conversation_turns`)
`inquiry_id`, `owner_user_id`, `role` (`user | agent | system | event`), `text`, `kind` (max 32), `data` (JSON text), `seq`, `created_at`, `updated_at`. `seq` is the maximum for the matter plus one, taken after the matter lock in `add_turn`. `created_at` is set by the application instance (`_now`) with a database default.
### ConversationRequest (`conversation_requests`)
`inquiry_id`, `owner_user_id`, `task_id`, `user_turn_id`, `client_request_id` (max 128), `input_hash`, `context_hash`, `max_tokens`, `max_model_calls` (nullable), `max_cost_usd_nanos`.
Constraints: unique `(inquiry_id, client_request_id)`, unique `task_id`, unique `user_turn_id`.
### ConversationExtraction (`conversation_extractions`)
`request_id` (unique), `step_commit_id` (unique), and the candidates hash and next call sequence. It is a private artifact. It is not memory and not an execution grant. Recovery needs its step receipt as well.
### ProcessingJob fields used here
`kind` `personal_conversation`, `conversation_request_id`, `state` (`queued | running | paused | cancelled | done | failed`), `outcome` (JSON: `outcome`, `reply_turn_id`, `model`, `step_commit_id`), `error`, `dispatched_at`, `dispatch_attempts`, `task_fencing_token`, `task_state_revision`.
### DurableTask fields used here
`max_messages` 0, `max_hop_depth` 0, no `recipient_agent_id`, no `parent_task_id`, no `mandate_id`, `matter_id`, `max_tokens`, `max_cost_usd_nanos`, `max_model_calls`, `state`. The lifecycle belongs to `durable-runtime`.
### AgentIdentity (personal)
`agent_type` `personal`, `owner_user_id`, `display_name` "Personal agent". Unique partial index `uq_personal_agent_owner` on `owner_user_id` where `agent_type = 'personal'`.
### Context hash
SHA-256 of the sorted-key JSON of: `[matter id, revision, jurisdiction, topic, desired outcome, conversation language]`; every fact row `[id, key, value, version, state, source turn, quote]` except candidates whose source is this request's own turn; the message; and `[role, content]` of each history message.
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | A message creates its task, user turn, request and job in one commit, or none of them. | `conversation_work.enqueue` (one `commit` at the end) |
| 2 | A request is unique per `(matter, client_request_id)`; a repeat with the same message returns the original, with another message is a conflict. | `enqueue` (`existing`, `ConversationConflict`); constraint `uq_conversation_client_request` |
| 3 | At most one conversation job per matter is queued, running or paused. | `enqueue` (`active` query); no database constraint |
| 4 | Two callers cannot both pass the checks, because the matter is locked first. | `inquiry_service._load_owned(lock=True)` in `enqueue` |
| 5 | One personal agent per user, even with two tabs. | user row `FOR UPDATE` in `my_agent` and `enqueue`; `ON CONFLICT DO NOTHING` on `uq_personal_agent_owner` |
| 6 | The private task carries no peer authority. | `enqueue` (`max_messages=0`); `require_personal_authority` (checks 0 messages, 0 hops, no recipient, no parent) |
| 7 | A job runs only if the context hash still matches. | `require_personal_authority` (`digest != request.context_hash`) |
| 8 | The request's own candidates do not change its context. | `conversation_work.context` (`basis` filter) |
| 9 | The graph keeps no state outside the application's records, and exports no trace. | `agents/conversation.py` (`checkpointer=False`, `tracing_context(enabled=False)`, `callbacks: []`) |
| 10 | Extraction is committed before the response is generated, and recovery starts at `respond`. | `process` (`checkpoint` callback, `commit_step`); `prepare(extracted=…)` |
| 11 | No matter lock or uncommitted output is held across a model call. | `process` (`session.rollback()` before the provider call) |
| 12 | Facts, agent turn, job completion and task success commit together, under the fencing token. | `process` (`apply` inside `commit_step`) |
| 13 | The result is refused if the saved extraction changed. | `process` (`authorize` compares `hash_payload` of the saved and the used proposals) |
| 14 | A reply that states a legal rule is replaced before it is stored, and `is_legal_authority` stays false. | `process` (`legal_guard.guard`, `data["is_legal_authority"] = False`) |
| 15 | The request view reads reply text from the stored turn and checks owner and matter. | `inquiries._conversation_view` |
| 16 | Timeline reads and request reads are owner-scoped; another user gets 404. | `inquiry_service.timeline` and `_load_owned`; `conversation_requests`, `conversation_request` |
| 17 | Event names, owner, handle and reply text come from server records at read time. | `inquiries._enrich_event` |
| 18 | `seq` is gap-free per matter and assigned under the matter lock. | `inquiry_service.add_turn`, `_next_seq` |
| 19 | The app reuses one request id for a retry of the same message. | `useConversationWork.submit` (`retry` ref) |
| 20 | Late answers for another matter never enter the open view. | `useConversationWork` (`selected` ref, `active` flag); `App.refreshMatter(onlyIfSelected)` |
## Correctness Properties
The repo already uses Hypothesis (`backend/.hypothesis`) and `node --test` for the app. Each property below is checkable with generated inputs.
### Property 1: Idempotent acceptance
For any number of repeated or concurrent posts of the same `(matter, client_request_id, message)`, exactly one user turn, one private task, one request and one job exist, and every call returns the same `request_id` and `job_id`.
**Validates: Requirements 2.1, 2.5, 2.6, 4.1**
### Property 2: Conflict stores nothing
For any `client_request_id` already bound to a message and any different message, the call returns 409 `conversation_conflict` and the counts of turns, tasks, requests and jobs do not change.
**Validates: Requirements 2.2**
### Property 3: One active response
For any matter with a queued, running or paused conversation job, a post with a new id returns 409 and stores nothing. For any matter whose jobs are all `done`, `failed` or `cancelled`, a post with a new id is accepted.
**Validates: Requirements 2.4, 2.7**
### Property 4: Private task has no peer authority
For any accepted message, the task has `max_messages` 0, `max_hop_depth` 0, no recipient, no parent and no mandate, and no message to another agent is ever produced by its job.
**Validates: Requirements 4.2, 6.2**
### Property 5: Context drift blocks the reply
For any change to a hashed element (a matter field, a non-own fact, the history) between acceptance and processing, the job ends `failed` with the context reason, and no reply turn and no candidate fact is written. For any change to the request's own candidates only, the job proceeds.
**Validates: Requirements 6.4, 6.5, 9.2**
### Property 6: Atomic result
For any crash or fence-out injected at any point of the result step, either all four effects exist (candidate facts, agent turn, job `done`, task `succeeded`) or none does.
**Validates: Requirements 8.1, 8.2, 8.5**
### Property 7: No repeated extraction call
For any crash after the extraction checkpoint commits, the recovered run does not call the extraction model again and continues the call sequence, so the number of paid extraction calls for a request is at most one.
**Validates: Requirements 7.5, 7.6, 9.5**
### Property 8: Guard completeness
For any reply text that matches a guard pattern, the stored text is `GUARDED_TEXT`, `data.guarded` is true, `data.is_legal_authority` is false, and the reply text does not contain any of the matched sentence.
**Validates: Requirements 10.1, 10.3**
### Property 9: Owner isolation
For any two users, the second never receives the first's request, reply or timeline, and receives 404 for them.
**Validates: Requirements 1.4, 5.7, 13.2**
### Property 10: Stable timeline order
For any set of turns written to one matter, `seq` values are 1..n without gaps, and the timeline order is deterministic for equal `created_at`.
**Validates: Requirements 13.4, 13.5**
### Property 11: Coverage honesty
For every combination of flag and adapter state, the response contains only what the table in "Coverage states" allows. With the flag off, no jurisdiction is listed.
**Validates: Requirements 15.2, 15.3, 15.4, 15.6**
### Property 12: Stable request id in the app
For any sequence of failed and lost submits of the same pair of matter and message, the app sends the same `client_request_id` each time. It sends a new one for a different message, and after a success.
**Validates: Requirements 18.4, 18.5**
## Error Handling
| Condition | Response | Raised in |
|---|---|---|
| Message empty, blank or over 10,000 characters; bad request id | 422 (FastAPI validation list) | `AskAgentRequest` |
| Matter missing or not the caller's | 404 | `inquiry_service.OwnershipError` to `not_found()` |
| Request id reused with another message | 409 `conversation_conflict` | `conversation_work.ConversationConflict` |
| Another response is active | 409 `conversation_conflict` ("Wait for or cancel the pending response before another message") | `ConversationConflict` |
| Private task cannot take work | 409 `conversation_conflict` | `task_service.TaskStateError` |
| Wake not sent | 202 with the dispatch word; job stays `queued` | `dispatch.dispatch_job` (never raises) |
| Worker: task or authority invalid, context changed | job `failed`, `reason` set | `TaskPermissionError`, `StepAuthorityError`, `ResourceBudgetUnavailable` to `worker_failure.record` |
| Worker: task limit reached | task stopped; job released | `TaskLimitError` to `task_service.stop_for_limit` |
| Worker: stale lease, fenced out, budget lease lost | job released for another worker; nothing written | `StaleLeaseError`, `ModelLeaseError`, `BudgetExhaustedError` to `StaleJobLeaseError` |
| Worker: model budget busy and retryable | re-raised for a retry | `ModelBudgetBusy` |
| Reply states a legal rule | reply replaced; `guarded: true` | `legal_guard.guard` |
| Coverage upstream asks to retry / fails | 503 / 502 | `coverage.py` |
The app shows an API error as text from the failed call (`ApiError.message`) in a notification. The ones with their own handling are: a failed send puts the text back in the box; a failed request poll shows "Response status could not be refreshed" with "Check again"; a failed coverage call is ignored without a message.
## Testing Strategy
### Existing tests mapped to requirements
| Requirement | Tests |
|---|---|
| 1 Message request | `test_api_inquiries.py::test_ask_agent_is_durable_and_reply_is_owner_scoped` (202, state queued, `dispatch_state` `not_configured`, 404 for another owner) |
| 2 Idempotency | `test_conversation_work.py::test_acceptance_is_atomic_idempotent_and_does_not_call_a_provider` (repeat returns the same request; changed message and a second id raise `ConversationConflict`); `::test_same_request_submitted_concurrently_has_one_turn_and_job` |
| 3 Personal agent | `test_api_network.py::test_my_agent_provisions_personal_agent`; `::test_concurrent_first_login_provisions_one_personal_agent` |
| 4 Private task | `test_conversation_work.py::test_acceptance_is_atomic…`; `test_conversation_migration.py` |
| 5 Views | `test_api_inquiries.py::test_ask_agent_is_durable…` (GET one with reply and `is_legal_authority` false, model starts with `mock/`) |
| 6 Revalidation | `test_conversation_work.py::test_context_change_before_processing_refuses_generation`; `::test_new_fact_during_generation_withholds_both_outputs_and_keeps_usage` |
| 7 Graph and checkpoint | `test_conversation_checkpoint.py` (13 tests: survive a projection crash, roll back a failed stage, corrupt continuation, fabricated projection, pause and resume, context change after checkpoint, cancellation between nodes, unknown response not repeated, structured retry position, changed artifact, proposals not derived from source, wrong continuation, pre-checkpoint receipts); `test_conversation_work.py::test_graph_does_not_export_private_context_to_ambient_tracing`; `::test_replacement_reuses_known_model_results_and_commits_one_reply` |
| 8 Result step | `test_conversation_work.py::test_worker_commits_reply_candidates_and_usage_under_private_authority`; `test_prepare_private.py::test_prepare_only_is_private_end_to_end` |
| 9 Stop and failure | `test_conversation_work.py::test_stop_during_model_call_withholds_output_but_keeps_usage`, `::test_ambiguous_provider_failure_cannot_be_retried_as_a_new_paid_call`, `::test_paused_private_task_resumes_its_own_job`; `test_task_controls.py` |
| 10 Legal guard | `test_research_units.py::test_guard_replaces_unsourced_legal_statements` (5 texts), `::test_guard_leaves_preparation_help_alone` (3 texts), `::test_chat_reply_that_states_law_is_replaced_and_marked` |
| 11 Research routing | `test_research_api.py` (belongs to `legal-research`) |
| 12 Context | `test_matter_memory.py` (history and redaction; belongs to `matters-and-memory`) |
| 13 Timeline | `test_matter_memory.py::test_timeline_persists_and_matters_are_listed`, `::test_network_events_are_persisted_on_the_timeline` |
| 14 Event kinds | none |
| 15 Coverage | `test_open_alvary_coverage.py` (flag off, flag on without key is blocked, real jurisdictions, upstream failure for 503 and 502); `test_api_inquiries.py::test_coverage_is_honest_when_unactivated` |
| 16 Coverage in app | none |
| 17 App shell | `matters.test.mjs` (matter titles and times); `e2e/keyboard.spec.ts` (navigation); no render test of `App.tsx` |
| 18 Composer | `conversation-work.test.mjs::a lost acceptance response reuses its request ID on an identical retry`; `e2e/keyboard.spec.ts::the composer takes several lines and sends with Enter` |
| 19 Pending response | `conversation-work.test.mjs` (5 tests: reopening discovers pending work and polling stops once it settles; late responses from another matter never enter the view; the lost-response retry; closing the view stops polling without cancelling; pause and resume) |
| 20 Rendering | `message-content.test.mjs` (4 tests: Markdown, untrusted HTML, links, attribution); `timeline-consent.test.mjs` (consent item) |
| 21 Presence | none |
| 22 Phone and accessibility | `e2e/accessibility.spec.ts` (axe scan of 8 screens, light and dark); `e2e/keyboard.spec.ts` (drawer focus, facts sheet focus, focus ring); `e2e/feedback.spec.ts`; `e2e/visual.spec.ts` (screenshots) |
| 23 Agent views | none |
Node tests run in CI (`npm test`). The Playwright specs are not in `.github/workflows/ci.yml`; `docs/design-system.md` says they run against the preview build in Chrome.
### Coverage gaps to close
- No HTTP test of the problem code of a reused id (`conversation_conflict`), of the one-active rule, of the 422 limits, or of the 20-request limit on `GET …/requests`.
- No HTTP test that another user gets 404 on the timeline and on `GET …/requests`.
- No test of `_enrich_event` for each kind, or of the order of equal timestamps.
- No test of the coverage 503 and 502 as HTTP responses through the app, or of the app when coverage fails.
- No test of `turnContent` for `user`, `agent` and `system` turns, of the failed and cancelled messages, of the paused message, or of the presence mapping.
- No test that the composer refuses a message over 10,000 characters.
- No test of the legal guard with a `has_sources` reply or a research reply.
- No test that `dispatch_state` has one vocabulary.
- No test that a conversation request and a research run on the same matter block each other.
- The Playwright specs are not part of CI.
### Correctness properties
The properties are in the top-level "Correctness Properties" section. Task 10.8 covers them.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Line numbers are at HEAD `d4ea196`.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1 to 1.8 | Built | `schemas.py:285` `AskAgentRequest`; `inquiries.py:361` `ask_agent`; `test_ask_agent_is_durable_and_reply_is_owner_scoped` | none |
| 1.9 | Built | `conversation_work.py:157` adds the user turn in the acceptance commit; `App.send` refreshes the matter | none |
| 2.1 to 2.9 | Built | `conversation_work.py:118` to `:172`; `test_acceptance_is_atomic_idempotent…`, `test_same_request_submitted_concurrently…` | No HTTP test of the 409 code. The one-active rule has no database constraint, only the matter lock. |
| 3.1 to 3.5 | Built | `network.py:115`; `conversation_work.py:149` to `:152`; `test_my_agent_provisions_personal_agent`, `test_concurrent_first_login_provisions_one_personal_agent` | The agent has no card, credential or rename (old task 3.1, assigned to `identity-and-organisations`). |
| 4.1 to 4.7 | Built | `conversation_work.py:153` to `:172`; `context` at `:54` | none |
| 5.1, 5.3 to 5.10 | Built | `inquiries.py:322` `_conversation_view`, `:382`, `:400` | none |
| 5.2 | Partial | `inquiries.py:377` returns the raw `dispatch_job` word to the client (`failed`, `duplicate`, `already_dispatched` are possible); the network send maps to four words (`network.py:689`) | Map the POST answer (Open question 7). The app does not read the field. |
| 6.1 to 6.7 | Built | `conversation_work.py:91` to `:115`; `test_context_change_before_processing_refuses_generation` | none |
| 6.8 | Built here, tested elsewhere | `conversation_work.py:94` to `:100` | `legal-research` owns the check. |
| 7.1 to 7.10 | Built | `agents/conversation.py:27` to `:66`; `conversation_work.py:211` to `:251`; `test_conversation_checkpoint.py` | Accounting is `usage-budgets`. |
| 8.1 to 8.6 | Built | `conversation_work.py:262` to `:312` | none |
| 9.1 to 9.6 | Built | `test_stop_during_model_call…`, `test_new_fact_during_generation…`, `test_ambiguous_provider_failure…`, `test_paused_private_task_resumes…`; `conversation_work.py:316` to `:329` | none |
| 9.7 | Partial | `worker_failure.record` completes the job as `failed`; no turn is written | The client sees only a generic line. Open question 3. |
| 10.1 to 10.4, 10.7, 10.8 | Built | `legal_guard.py:41`, `:45`; `conversation_work.py:289` to `:296`; `test_research_units.py` | The guard is pattern-based; a rule phrased outside the patterns passes. No test on non-English text. |
| 10.5 | Built | `personal_agent.py` system prompt | none |
| 10.6 | Built | `explain(has_sources=False)` is the only call | none |
| 11.1, 11.2 | Built | `conversation_work.py:182` to `:186`; `inquiries.py:392` `include_reply` | Plan creation is `legal-research`. |
| 11.3 | Not built | no call to `/v1/matters/{id}/research` anywhere in `frontend/src` (grep: only `FreeformBuilder.tsx` mentions research as a message type) | The guard text promises a check the client cannot start. The control is owned by `legal-research` (Open question 1, task 1.2); this spec's task 3.1 fixes the text. Steering: product.md (complete user journeys). |
| 11.4 | Partial | A `legal_assessment` turn renders as an agent message via `MessageContent` | No source viewer. Assigned to `legal-research`. |
| 11.5 | Not built | `GUARDED_TEXT` says "I can run a sourced research check" | Same as 11.3. |
| 12.1 to 12.6 | Built | `inquiry_service.py:173` to `:225` | Rules for what the history holds are `matters-and-memory`. |
| 13.1 to 13.9 | Built | `inquiries.py:187` to `:211`, `:73`; `inquiry_service.py:132` to `:170`; `test_timeline_persists_and_matters_are_listed` | Enrichment has no per-kind test. |
| 13.4 | Partial | Order is `(created_at, seq)`; `created_at` is the writer's clock | Open question 6. |
| 13.10 | Partial | The whole timeline is returned | Open question 6. |
| 14.1, 14.5 | Built | the `add_turn` callers listed in "Timeline turn kinds" | none |
| 14.2, 14.3 | Not built | The list exists only in this design | Open question 9. |
| 14.4 | Partial | `App.tsx:140` default branch prints "<name>: <kind>." for `research_run`, `assessment_stale` and any other outcome | Task is `consent-and-agent-network` 5.4; the research kinds need rendering from `legal-research`. |
| 15.1 to 15.6, 15.8 | Built | `coverage.py:18` to `:56`; `test_open_alvary_coverage.py`; `test_coverage_is_honest_when_unactivated` | `languages` is `["en"]` when the flag is off and `[]` when it is on. |
| 15.7 | Partial | `status: "available"` means only that the upstream answered | Approval for advice is not modelled in the response. Open question 8. |
| 16.1 | Built | `App.tsx:664` | none |
| 16.2, 16.3 | Not built | `App.tsx:197` `.catch(() => undefined)` hides a failed call; `api.ts:77` `Coverage` has no `status` or `code`; a blocked response shows "No reviewed jurisdiction yet" with the blocked note | Show the unavailable and blocked states. |
| 16.4 | Not built | The app compares nothing with the matter's jurisdiction | Open question 8. The guard still stops legal answers. |
| 16.5 | Not built | `AuthGate.tsx:65` onward shows only the sign-in card | Open question 1. |
| 16.6 | Built | `App.createMatter` sends `conversation_language: "en"` | P0 is English only. |
| 17.1 to 17.5, 17.7 to 17.9 | Built | `App.tsx`, `AppSidebar.tsx`, `AuthGate.tsx` | No render test of the shell. |
| 17.6 | Built | `App.tsx:763` to `:795` | none |
| 18.1 to 18.7, 18.9, 18.10 | Built | `Composer.tsx:44` to `:80`; `useConversationWork.ts:52` to `:72`; `App.tsx:325` to `:343`; `conversation-work.test.mjs`; `keyboard.spec.ts` | none |
| 18.8 | Not built | `App.tsx` passes no `maxLength` to `Composer`; the server answers 422 and the app shows "request failed (422)" | Limit the box and explain. |
| 19.1, 19.2, 19.4, 19.5, 19.8 to 19.10 | Built | `useConversationWork.ts:30` to `:46`, `:76`; `App.tsx:884` to `:906`; `conversation-work.test.mjs` | `paused` is not polled; the pause control refreshes. |
| 19.3 | Built | `App.tsx:885` to `:889` | none |
| 19.6 | Partial | `App.tsx:898`: "The response could not be completed. Your message is saved; you can send a new message." | The reason is not shown. Open question 3. |
| 19.7 | Not built | A cancelled request (state `cancelled`) shows nothing | Open question 3. |
| 20.1 to 20.4, 20.6, 20.7 | Built | `MatterTimeline.tsx:98` to `:223`; `MessageContent.tsx`; `message-content.test.mjs` | none |
| 20.5 | Not built | `turnContent` ignores `data.is_legal_authority` and `data.guarded` | Open question 4. Steering: trust-and-implementation.md. |
| 20.8 | Built | `App.tsx:73` to `:140` | See `consent-and-agent-network`. |
| 21.1, 21.2 | Built | `AgentPresence.tsx`; `AppSidebar.tsx` | none |
| 21.3 | Not built | No text says the agent is an AI | Open question 4. Steering: "all public agents identify themselves as AI"; the personal agent is private, so this is a product choice. |
| 22.1 to 22.5 | Built | `styles.css:926`; `AppSidebar.tsx:52` to `:69`; `e2e/keyboard.spec.ts` | Specs are not in CI. |
| 22.6 | Partial | `e2e/accessibility.spec.ts` | Not in CI. |
| 22.7, 22.8 | Built (policy) | `docs/design-system.md` | Handoff to `roadmap`. |
| 23.1, 23.2 | Not built | `GET /v1/agent-tasks` exists; no UI calls it. The sidebar shows the presence only. | Open question 5. Old task 7.7. |
| 23.3, 23.4 | Built elsewhere | `FactsPanel.tsx`; network events on the timeline | `matters-and-memory`, `consent-and-agent-network`. |
### Observed behaviours not stated as requirements
1. `GET …/requests` returns `dispatch_state` `not_dispatched` for a queued job that was never tried. When no dispatcher is configured the POST says `not_configured` and later reads say `not_dispatched`.
2. A request replayed with the same id and message calls `dispatch_job` again. The answer is `already_dispatched`.
3. The facts a `candidate` conversation produces are visible in the reply view `candidate_facts` and also in the summary. The app reads the summary.
4. `presence` in `App.tsx` is a local state (`idle`, `thinking`, `working`) that also drives the sidebar presence when no response is pending.
5. The agent's `data.model` is returned in the timeline to the client.
6. The `system` role is rendered but never stored.
7. `MatterSummary` (`models/conversation.py`) has no writer. Only invalidation reads it. It is `matters-and-memory`'s.
8. The app disables the composer while the contact picker or the disclosure preview is open, because they replace it in the layout.
## Differences from the old spec
1. **Request contract.** The old R09 has no criterion for the request, the dedupe, the one-active rule or the context hash. This spec states them (Requirements 1 to 6). They are in the code and were unspecced.
2. **Legal guard.** The old R03 says a legal claim without a permitted source is omitted. The code does not omit claims; it replaces a whole reply with a redirect. This spec states what the code does (Requirement 10) and keeps R03.1 as its reason.
3. **Research from the client.** The old R09.2 and R21 make sourced research central to the client journey. The backend has it. The app cannot start it. The requirement follows the old spec and product steering; the code is the gap (Requirement 11).
4. **Dispatch state.** The audit said `not_dispatched` and `not_configured` both appear on the network path. At HEAD the network path maps to four words and the conversation path returns raw words. This spec asks for one vocabulary (Requirement 5).
5. **Visitor entry.** The old R01.1 says a visitor sees guidance, lawyer discovery and onboarding. The app shows the sign-in card only. This spec keeps the requirement and asks (Open question 1).
6. **Failure visibility.** The old R12.5 says the reason is recorded. It is recorded on the job. The client is not shown it (Requirement 19.6).
7. **Views.** The old task 7.7 asks for five named views. None exists. This spec gives the agent and active-work views a requirement and leaves the other three to their owners (Requirement 23).
8. **Accessibility.** The old task 10.2 is a review of mobile, keyboard and screen-reader journeys. This spec keeps the concrete behaviours and hands the conventions to `roadmap` (Requirement 22). Conformance to WCAG is not claimed.
9. **Timeline events.** The set of event kinds was never listed. It is listed here with owners (Requirement 14). This feature owns the mechanism, not the events.
10. **Task status.** The old `tasks.md` shows nearly every task unchecked, even those the code implements. This spec's `tasks.md` lists only work that remains.
11. **Out of scope here.** The old R12 durable mechanics, R22 step ledger, R11 fact semantics, R19 adapter, R21 research, R10.3 and R14 attribution belong to other specs. This spec only keeps the parts the client sees.
