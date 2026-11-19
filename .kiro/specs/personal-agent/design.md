# Design Document
## Overview
This design covers the client's conversation with their personal agent and the client app that holds it. It describes the code by symbol and contract, not by source line or commit, then lists where the code is behind the corrected requirements. Dated audit evidence is kept apart under "Audit history" in "Current state and gaps".
The design has six parts:
1. **Accept.** `POST /v1/inquiries/{id}/messages` calls `conversation_work.enqueue`. It locks the matter, deduplicates on `(matter, client_request_id)`, refuses a second active response, provisions the personal agent, and stores the private task, the user turn, the conversation request and the job in one commit. The API calls no model. It sends the worker wake after the commit.
2. **Prepare.** A worker runs `conversation_work.process`. It validates the private task, rebuilds the context hash, runs the two-node graph in `agents/conversation.py`, commits an extraction checkpoint between the nodes, and commits one result step. Only the worker calls a model, through the task-bound LiteLLM provider.
3. **Guard.** Before the reply turn is stored, `legal_guard.guard` replaces any reply that states a legal rule. If the request has a research plan, the job goes to the research runner instead.
4. **Show.** `GET /v1/inquiries/{id}/timeline` returns the turns in order. Event turns are enriched with server-resolved names. `GET …/requests` and `GET …/requests/{id}` return the state and the reply.
5. **App.** `App.tsx` holds the views, `useConversationWork` polls the request list, `lib/turnContent.ts` maps a turn to what the timeline renders, and `MatterTimeline` shows it.
6. **Handoffs.** The client app is where direct chat, research, notifications and package-wide error contracts meet the client. "Handoffs the client app depends on" lists who owns each piece, which task builds it, and what this feature does and does not do.
Facts, memory rules and fact correction belong to `matters-and-memory`. The step ledger, leases and the worker service belong to `durable-runtime`. Model accounting belongs to `usage-budgets`. Research runs, the start control and sourced replies belong to `legal-research`. The network events, direct chat authority and mandates belong to `consent-and-agent-network` and `professional-agent-runtime`. This design only covers how a conversation reaches the client.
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
The graph is `START → extract → respond → END`. When a valid checkpoint exists, the graph starts at `respond` with the saved facts. It is the only LangGraph use in the personal path. The graph state is a projection of the application's step records and grants no authority (`durable-runtime` Requirement 31.2). The owner's decision on a stack-wide LangGraph migration is still open (`durable-runtime` Open question 2 and task 5.1). This design therefore claims neither that the migration is done nor that the stack rule is retired, and nothing here changes under either answer.
### Lock order
The matter row is locked first (`_load_owned(..., lock=True)`) and then the user row (`SELECT … FOR UPDATE`) for first-access provisioning. `add_turn` locks the matter again. Task rows are locked inside `task_service.create`. The full order for consent and sending is in `consent-and-agent-network`. The two read endpoints for requests take no row lock.
### Handoffs the client app depends on
The personal agent is one of three client-facing surfaces: the private conversation, the research control and the professional contact flow. This table says who owns each piece the client meets, so that no second path appears here.
| Concern | Owner and requirement | Owner tasks | This feature's side | Today |
|---|---|---|---|---|
| Direct chat with a professional agent | `consent-and-agent-network` Requirement 26 (immutable Direct-chat grant, entry confirmation, revalidation at every protected step); `screening-and-consultation` Requirement 23 (the Gate) | consent task 8.2; screening task 10.1 | Adds no second authority path (Open question 10). The private task of a conversation request carries no recipient and no mandate (Requirements 4.2, 6.2), so a chat message can never become a send. The app shell must host a direct thread view and the entry confirmation, and render its events through the timeline mechanism (Requirements 13 and 14). A new turn kind goes into the list in this design | Not built. Every client request to a professional goes through the Personal_Agent and a mandate. The app has no direct-chat entry. The one-active-response rule (Requirement 2.4) counts personal conversation requests and research runs only. Whether a direct-chat job shares that limit is consent's decision |
| Sourced research | `legal-research` Requirement 24 (start control, plan progress, outcomes, citation viewer, stale and recheck) | legal-research tasks 1.1, 1.2, 1.3, 1.4, 1.5, 1.6 | Routes a request that has a plan to the research runner (Requirement 11.1). Gives research runs the same request views, one-active rule and controls (Requirement 11.2). Never offers a check the app cannot start (Requirement 11.5). Keeps the guard text honest until the control exists (task 3.1) | Backend routes exist. The app calls none of them. `GUARDED_TEXT` still says the agent can run a check |
| In-app notifications | `operations` Requirement 35 (durable content-free record, event/outbox write, principal-scoped authorisation, deduplication, list and read APIs); `screening-and-consultation` Requirements 6 and 13 produce events | `operations` task 17 owns storage, writers, authorisation, deduplication, APIs and smoke evidence; personal task 8.3 owns the Requirement 24 display, mark-read interaction and authenticated navigation | Consumes only the authorised operations read model. Shows the signed-in client's unread count and newest-first list, calls the operations read route, and opens the current protected object through application state using an opaque id. It stores and writes no notification, puts no private content in a URL, title or log, removes an omitted or newly unauthorised notice without revealing the object, and treats a notice as neither authority nor completion. Email remains a separate `not_built` capability | Not built. No notification table, route or persistent notice UI exists; the existing `Toast` is transient action feedback and does not implement Requirement 24 |
| A held request and screening state | `screening-and-consultation` Requirements 10, 13 and 14 | screening tasks 2.1, 2.2 | Renders the new held-for-screening kind when it is added to the list | Not built. A held request is shown like a decline |
| Failure words and reason codes | One map from reason code to plain words, owned here (Open question 3; roadmap conflict C11). `consent-and-agent-network` Requirement 24.6, `professional-agent-runtime` Open questions 4 and 9 and `usage-budgets` write codes and take wording from the map | personal tasks 2.1, 2.2; consent task 5.2 | Owns the map and its fixed sentences. The request view must return a code and a fixed sentence, not raw job text | Partial. `worker_failure.client_reason` already maps a few peer-request reasons to fixed sentences. The personal request view returns the stored `job.error` as `reason` |
| Error body | `operations` Requirement 12: Problem body `{code, message, retryable, correlation_id}` for custom application errors, unknown route, unsupported method and application validation; the framework `{detail: [...]}` body only for request-schema validation, with rejected input removed | operations task 4.1 | Uses the Problem body for every application error and adds no second shape. Request-schema failures (message length, request id pattern) take the framework body. The app reads `code` from the Problem body and the status for the rest | Partial. See "Error contracts shared with the package" |
| Dispatch vocabulary | `consent-and-agent-network` Requirement 18 defines four words: `dispatched`, `pending_retry`, `not_configured`, `not_needed`. This feature's Requirement 5.2 and Open question 7 settle the later-read words | personal tasks 1.1, 1.2, 1.3; consent task 5.3 | Maps the POST answer to the four words and tells the client when processing is delayed | Partial. The POST returns the raw `dispatch_job` word. The app does not read the field |
| Network job states | `consent-and-agent-network` Requirement 23.4: `queued`, `running`, `paused`, `cancelled`, `done`, `failed` | none | The request view already uses the same six job states. The app polls `queued` and `running`; a `paused` response shows its state and a Resume control | Built |
| Matter, facts, memory | `matters-and-memory` Requirements 14, 15, 20, 21, 22, 23 and 24 | matters tasks 8.1 to 8.5, 4.2 | Commits the candidate facts the worker proposes and builds the model context from stored turns and confirmed facts. A forgotten or corrected fact changes the context hash (matters `memory_epoch`), so a stale request fails | Context rules built. Long-term memory not built |
| Documents | `private-documents` | none here | The attach button passes files on and starts the matter if none exists (Requirement 18.9) | Built |
| Visitor entry and onboarding link | This spec (Open question 1, task 5) for the page; `identity-and-organisations` for the onboarding destination | personal tasks 5.1, 5.2 | Builds the signed-out page | Not built |
| Pause, resume, cancel | `durable-runtime` Requirements 16, 17, 18, 19 and 20 | none here | Calls `POST /v1/agent-tasks/{task_id}/pause`, `resume` and `cancel` and refreshes | Built |
| Model path | `durable-runtime` Requirement 26.13 and 26.14; `operations` Requirement 21 | none here | The API accepts a message and calls no model (Requirement 1.8). The worker calls models only through the task-bound LiteLLM provider. Reference examples that call a provider SDK directly are patterns, not Recourse code | Built |
### Planned: client notification surface (Requirement 24)
`operations` owns the notification record, event/outbox writer, authorisation, stable deduplication, storage, list route and mark-read route. Personal task 8.3 owns only the client-side display, read interaction and authenticated navigation. No notification code exists today; the existing transient `Toast` component is not this durable surface.

```mermaid
sequenceDiagram
    autonumber
    actor C as Authenticated client
    participant P as Personal app shell
    participant O as Operations notification API
    participant A as Protected matter/task route
    C->>P: open app or notification drawer
    P->>O: GET /v1/notifications
    O-->>P: caller-authorised, deduplicated, content-free notices
    P->>P: newest first; derive unread count; render safe type/status/time only
    C->>P: mark notice read
    P->>O: POST /v1/notifications/{id}/read
    O-->>P: authorised current response
    P->>P: update list and unread count from server response
    C->>P: open notice
    P->>A: navigate in authenticated app state by object type + opaque id
    A-->>P: protected object, or non-enumerating refusal
    P->>P: on refusal/omission remove row; reveal no object existence
```

- The sidebar shows an unread count for the signed-in principal. Opening it lists authorised notices newest first. Each row renders only a safe label derived from `type` and `status_code`, plus `created_at`; it never renders a client or party name, matter narrative, fact value, document name, quote, draft or package content.
- The app consumes the proposed operations routes `GET /v1/notifications` and `POST /v1/notifications/{id}/read`. The requirements fix the behaviour; `operations` task 17 chooses the final route and response names. The app replaces local read/count state only with the authorised server response.
- Operations enforces one durable record per stable deduplication key. The client projection also shows at most one row per returned opaque deduplication key so retries cannot create a duplicate visual notice.
- Navigation uses `object_type` and an opaque `object_id` in authenticated application state. The app does not put notice content or protected-object details in a URL, query string, browser title, analytics event or client log.
- The app polls only while the window is visible. If operations omits a notice because authority changed, or protected navigation returns the package-wide non-enumerating refusal, the app removes the row and shows no existence-revealing message.
- A notice is only a state or action prompt. Its type, read state or navigation never grants consent, screening clearance, authority, approval, delivery, engagement or completed-action status; the protected workflow remains the source of truth.
- Requirement 24 now supplies the normative owner contract. Personal task 8.3 owns this surface and its tests after `operations` task 17 supplies the API. `personal-agent/tasks.md` still carries the superseded “no requirement here yet” blocker and Requirement 23 reference; the next task-plan update must remove that blocker, cite Requirement 24 and preserve the operations prerequisite.
### Error contracts shared with the package
The client app meets four error shapes. This table says what the code returns today and what the package contract requires.
| Case | Today | Contract | Closing work |
|---|---|---|---|
| Application error (`conversation_conflict`, 404) | Problem body `{code, message, retryable, correlation_id}` through `conflict()` and `not_found()` | `operations` Requirement 12.1 | none |
| `conversation_conflict` message | `str(exc)` of `ConversationConflict` or `TaskStateError`. `ConversationConflict` text is fixed in code. `TaskStateError` text is not reviewed for request values | `operations` Requirement 12.2: no exception message in the body | Use one fixed message per code (new task under personal-agent or `operations` task 4.1 follow-up) |
| Request-schema validation (message too long, bad id pattern) | FastAPI default 422 `{"detail": [...]}` with the rejected input echoed, which for a message means the private narrative | `operations` Requirement 12.5: framework body with input, `ctx` and narrative removed | `operations` task 4.1 |
| Unknown route, unsupported method | `{"detail": "Not Found"}` and `{"detail": "Method Not Allowed"}` | `operations` Requirement 12.6: Problem body | `operations` task 4.1 |
| Coverage upstream failure | HTTP 503 or 502 with `{"detail": {"code", "status"[, "request_id"]}}` from `HTTPException`, not the Problem body | Requirement 15.5 names `code`, `status` and `request_id`. `operations` Requirement 12.1 needs `message`, `retryable` and `correlation_id` | Reconcile in task 10.5 with `operations` task 4.1. Recommended: a Problem body whose `code` is the adapter code, with the HTTP status (503 versus 502) telling the app `unavailable` from `error`, and the upstream request id carried as the correlation id. Requirement 15.5 then changes wording only |
| Request view `reason` | The stored `job.error`, up to 512 characters, which can carry exception text | A code and a fixed sentence (Open question 3, Requirement 9.7) | Task 2.1 |
The app shows an API error as text from the failed call. Task 2.1 and the Problem body together let it show a fixed sentence by `code` and a generic line for an unknown code.
## Components and Interfaces
### Endpoints
All endpoints except coverage need a signed-in user. Custom errors use the Problem body from `app/core/problem.py`. A request body that fails FastAPI schema validation returns the framework's 422 list today. The target body for that case is in "Error contracts shared with the package".
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /v1/inquiries/{id}/messages` | `message` (1–10,000, must contain a non-space), `client_request_id` (`^[A-Za-z0-9_-]{1,128}$`), `remember_as?` (ignored) | 202 `ConversationRequestView` | 404 matter not the caller's; 409 `conversation_conflict` (reused id with another message, an active response, or a task that cannot take work); 422 schema validation |
| `GET /v1/inquiries/{id}/requests` | none | `ConversationRequestView[]`, newest 20, `reply` null | 404 |
| `GET /v1/inquiries/{id}/requests/{request_id}` | none | `ConversationRequestView` with `reply` when the job is `done` | 404 |
| `GET /v1/inquiries/{id}/timeline` | none | `{turns: TimelineTurnView[]}` | 404 |
| `GET /v1/my-agent` | none | `{agent_id, agent_type, display_name, status}` | unauthenticated |
| `GET /v1/coverage` | none, no sign-in | `CoverageResponse` | 503 and 502 as in "Error contracts shared with the package" |
`ConversationRequestView`: `request_id`, `client_request_id`, `user_turn_id`, `task_id`, `job_id`, `state` (job: `queued | running | paused | cancelled | done | failed`), `task_state` (or `unavailable`), `dispatch_state`, `reason`, `reply`.
`AgentReplyResponse` (the `reply`): `text`, `model`, `is_legal_authority`, `confirmed_facts[]`, `candidate_facts[]`, `assessment` (only for a `legal_assessment` turn).
`TimelineTurnView`: `id`, `role`, `text`, `kind`, `data`, `seq`, `created_at`.
`CoverageResponse`: `jurisdictions[]`, `topics[]`, `languages[]`, `note`, and, only when the live corpus flag is on, `status`, `code`, `counts`, `jurisdiction_document_counts`. Null fields are dropped from the response.
The pause, resume and cancel calls the app uses are `POST /v1/agent-tasks/{task_id}/pause|resume|cancel`. They belong to `durable-runtime`. `GET /v1/agent-tasks` lists a client's tasks and no screen calls it.
### Services
| Service | Responsibility |
|---|---|
| `app/api/inquiries.py` | HTTP mapping. `ask_agent`, `conversation_requests`, `conversation_request`, `_conversation_view`, `inquiry_timeline`, `_enrich_event`, `_to_turn_view`. |
| `app/services/conversation_work.py` | `enqueue`, `context`, `require_personal_authority`, `process`. `ConversationConflict`. |
| `app/services/conversation_checkpoint.py` | Loads, authorises and stages the extraction artifact; `candidates` and `result_payload`. |
| `app/agents/conversation.py` | `prepare`: the two-node graph. |
| `app/services/personal_agent.py` | `explain`: the system prompt and the primary-model call. `AgentReply`. |
| `app/services/extraction.py` | `extract_facts` with the bulk model. Controlled keys belong to `matters-and-memory`. |
| `app/research/legal_guard.py` | `asserts_legal_rule`, `guard`, `GUARDED_TEXT`. |
| `app/services/inquiry_service.py` | `add_turn`, `timeline`, `conversation_context`, `_next_seq`. |
| `app/services/worker_failure.py` | `record`; `client_reason` (the fixed sentences for peer-request failures); `_stage_failed_event`, which writes the `failed` event for inbound peer requests and skips personal conversation, builder and follow-up jobs. |
| `app/api/network.py` `my_agent` | Provisions the personal agent on first read. |
| `app/api/coverage.py` `coverage` | The coverage states. |
| `app/workers/dispatch.py` `dispatch_job` | Sends the wake after commit and returns an outcome word. |
| `frontend/src/App.tsx` | Views, load, `openMatter`, `newChat`, `createMatter`, `send`, `attach`, the pending-response block and the sidebar wiring. |
| `frontend/src/lib/turnContent.ts` | `turnContent`: maps a stored turn to a timeline item and shows an unknown kind as a neutral update. |
| `frontend/src/lib/useConversationWork.ts` | `submit` with a stable request id, polling, `control`, `refresh`. |
| `frontend/src/components/Composer.tsx`, `AgentPresence.tsx`, `AppSidebar.tsx`, `MatterTimeline.tsx`, `MessageContent.tsx` | The input, the presence, the navigation and drawer, the timeline items and the safe Markdown. |
| `frontend/src/AuthGate.tsx` | Clerk sign-in; registers the token provider. |
### Timeline turn kinds and who owns them
Every `add_turn` caller, with the role and kind it writes. A new kind is added to this table by its owning spec in the same change (Requirement 14.3).
| Role | Kind | Written by | Owning spec | Rendered in `turnContent` |
|---|---|---|---|---|
| `user` | empty | `conversation_work.enqueue` | personal-agent | Yes, as "You" |
| `agent` | empty | `conversation_work.process` (result step) | personal-agent | Yes, as the agent's message |
| `user` | `research_question` | `research/service.py` (first run of a plan) | legal-research | Yes, as a user message |
| `agent` | `legal_assessment` | `research/service.py` `_record_reply`; `research/runner.py` | legal-research | Yes, as an agent message (text only) |
| `event` | `research_run` | `research/service.py` (second and later runs) | legal-research | No: neutral update |
| `event` | `assessment_stale` | `research/dependents.py` | legal-research | No: neutral update |
| `event` | `mandate_granted` | `api/network.py` `grant_mandate` | consent-and-agent-network | Yes, as a consent item |
| `event` | `request_sent` | `api/network.py` `send_peer_message` | consent-and-agent-network | Yes |
| `event` | `reply` | `workers/processor.py` `_record_outcome_turn`; `review_service.py`; `thread_control.py` | professional-agent-runtime | Yes, as a peer message |
| `event` | `waiting` | `processor._record_outcome_turn` (`review_opened`, `held_for_human`) | professional-agent-runtime | Yes |
| `event` | `prepared_private` | `processor._record_outcome_turn` | professional-agent-runtime | Yes |
| `event` | `declined` | `processor._record_outcome_turn` | professional-agent-runtime | Yes |
| `event` | `human_control` | `thread_control.py` | professional-agent-runtime | Yes |
| `event` | `failed` | `worker_failure._stage_failed_event`, in the failure commit, for an inbound peer request on a matter | consent-and-agent-network (Requirement 24.6) | Yes, as a system line with a fixed sentence |
| `event` | any other `outcome` string | `processor._record_outcome_turn` passes it through | professional-agent-runtime | No: neutral update, never in an agent's voice |
| `system` | none | no backend writer | personal-agent | Yes, for local notes only |
Planned kinds that other specs must add here when they build them: a held-for-screening kind (`screening-and-consultation` task 2.1) and the direct-chat events (`consent-and-agent-network` task 8.2). A failed or cancelled personal conversation request writes no turn today (Requirement 9.7, Open question 3).
The model comment on `ConversationTurn` lists `failed` as an event kind, and the code now writes it for peer requests only.
### Coverage states
| Flag `live_legal_corpus_enabled` | Adapter | Response |
|---|---|---|
| off | not used | `jurisdictions []`, `topics []`, `languages ["en"]`, note "No legal jurisdiction or topic is activated yet…" |
| on | not configured | `status "blocked"`, `code` = adapter state, all lists empty, note "The legal corpus adapter is not configured; legal answers are unavailable." |
| on | configured, call succeeds | `status "available"`, sorted jurisdictions, `counts`, `jurisdiction_document_counts`, `topics []`, `languages []`, note = upstream notice or "Coverage as reported by Open Alvary; topic coverage is not reported." |
| on | upstream asks to retry | HTTP 503 with `code` and `status "unavailable"` |
| on | upstream error | HTTP 502 with `code`, `status "error"` and `request_id` |
### The legal guard
`asserts_legal_rule(text)` tests seven case-insensitive patterns. They cover: a section or article number near "act", "code", "law", "statute" or "regulations"; "the law/courts/act … says/requires/prohibits/allows…"; "you/they/a landlord … are/is entitled/required/obliged/bound"; "is/would be … illegal/unlawful/void/unenforceable"; "legally/by law … required/entitled/binding…"; "under the … Act/Code/Law/Directive"; and "you can/must … legally/lawfully". `guard(text)` returns `(GUARDED_TEXT, True)` on a match, else `(text, False)`. `GUARDED_TEXT` says the agent has no sourced evidence in this chat, will not answer from memory, can run a sourced research check, and can meanwhile help list facts, documents and questions for a professional. The last promise is untrue until `legal-research` task 1.2 exists, so task 3.1 rewrites it.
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
`request_id` (unique), `step_commit_id` (unique), and the candidates hash and next call sequence. It is a private artifact. It is not memory and not an execution grant. Recovery needs its step receipt as well. A forgotten or corrected fact makes the request's context hash differ, so a stale artifact cannot restore it (`matters-and-memory`).
### ProcessingJob fields used here
`kind` `personal_conversation`, `conversation_request_id`, `state` (`queued | running | paused | cancelled | done | failed`), `outcome` (JSON: `outcome`, `reply_turn_id`, `model`, `step_commit_id`), `error`, `dispatched_at`, `dispatch_attempts`, `task_fencing_token`, `task_state_revision`.
### DurableTask fields used here
`max_messages` 0, `max_hop_depth` 0, no `recipient_agent_id`, no `parent_task_id`, no `mandate_id`, `matter_id`, `max_tokens`, `max_cost_usd_nanos`, `max_model_calls`, `state`. The lifecycle belongs to `durable-runtime`.
### AgentIdentity (personal)
`agent_type` `personal`, `owner_user_id`, `display_name` "Personal agent". Unique partial index `uq_personal_agent_owner` on `owner_user_id` where `agent_type = 'personal'`.
### Context hash
SHA-256 of the sorted-key JSON of: `[matter id, revision, jurisdiction, topic, desired outcome, conversation language]`; every fact row `[id, key, value, version, state, source turn, quote]` except candidates whose source is this request's own turn; the message; and `[role, content]` of each history message. When `matters-and-memory` adds a memory epoch, the epoch joins this input.
### Planned: notification read model
The personal app consumes, but does not persist, an operations-owned notice projection: `{id, type, object_type, object_id, status_code, created_at, read_at, deduplication_key}`. `object_id` and `deduplication_key` are opaque. The app renders only `type`, a safe label resolved from `status_code`, and `created_at`; it uses the remaining fields only for unread state, defensive visual deduplication and authenticated in-app navigation. The operations service remains authoritative for principal scope, object access, deduplication and read state.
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
| 21 | An event kind the app does not know is shown as a neutral update, never as an agent's message. | `turnContent` default branch |
| 22 | The API process calls no model while accepting a message. | `ask_agent` calls `conversation_work.enqueue` and `dispatch_job` only |
| 23 | Notification storage, event creation, authorisation, deduplication and APIs remain in operations; personal code owns only display, read interaction and navigation. | Planned: operations task 17 and personal task 8.3; not built |
| 24 | A notification displays no private content, grants no authority and navigates only through current authenticated application state by opaque id. | Planned: personal task 8.3; not built |
## Correctness Properties
The repo already uses Hypothesis (`backend/.hypothesis`) and `node --test` for the app. Each property below is checkable with generated inputs. Properties 13 to 16 are acceptance tests for existing gaps. Properties 17 and 18 cover the unbuilt Requirement 24 notification surface owned by task 8.3.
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
For any accepted message, the task has `max_messages` 0, `max_hop_depth` 0, no recipient, no parent and no mandate, and no message to another agent is ever produced by its job. A direct professional chat never reuses this task.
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
### Property 13: Failure words are fixed (not built)
For any failed or cancelled request and any stored job error, the request view and the app show a code and a sentence from the fixed map, never the stored text, and an unknown code shows the generic line.
**Validates: Requirements 5.9, 9.7, 19.6, 19.7**
### Property 14: The offer matches the capability (not built)
For any build of the app, `GUARDED_TEXT` mentions a sourced research check only when the app has a control that starts one, and no reply text promises a check the app cannot start.
**Validates: Requirements 11.5**
### Property 15: Unknown kinds never speak as an agent (built, untested)
For any timeline turn whose kind is not in the table, `turnContent` returns a neutral update with role `system` and never an `agent` or `peer` item, and the stored `data` is never rendered as text.
**Validates: Requirements 14.4, 13.7**
### Property 16: Delayed is not delivered (not built)
For any send whose dispatch state is `pending_retry` or `not_configured`, the app says the message is saved and processing is delayed, and never says the agent is preparing a response or that anything was delivered, booked or engaged.
**Validates: Requirements 5.2, 5.3, 19.3, 19.10**
### Property 17: Notification projection is minimal, ordered and deduplicated (not built)
For any authorised operations notification response, the personal app displays the notices newest first, derives the unread count exactly from unread records, displays at most one row for each stable deduplication key, and renders only the notification type, safe state or action text and creation time, with no client name, party name, matter narrative, fact value, document name, quote, draft or package content.
**Validates: Requirements 24.1, 24.2, 24.3, 24.4**
### Property 18: Notification interaction neither leaks nor grants authority (not built)
For any notification and any later authorisation state, marking it read updates client state only from the authorised operations response; opening it navigates by opaque identifier through authenticated application state; a newly inaccessible object removes the row without revealing existence; no associated private content reaches a URL, browser title or client log; and the notice never counts as consent, authority, approval, delivery, engagement or completion.
**Validates: Requirements 24.5, 24.6, 24.7, 24.8, 24.9**
## Error Handling
| Condition | Response | Raised in |
|---|---|---|
| Message empty, blank or over 10,000 characters; bad request id | 422 (FastAPI schema validation; target body in "Error contracts shared with the package") | `AskAgentRequest` |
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
The app shows an API error as text from the failed call (`ApiError.message`) in a notification. The ones with their own handling are: a failed send puts the text back in the box; a failed request poll shows "Response status could not be refreshed" with "Check again"; a failed coverage call is ignored without a message (task 4.1).
## Testing Strategy
### Existing tests mapped to requirements
The mapping comes from reading the tests. Counts are not stated because parametrised tests change them.
| Requirement | Tests |
|---|---|
| 1 Message request | `test_api_inquiries.py::test_ask_agent_is_durable_and_reply_is_owner_scoped` (202, state queued, `dispatch_state` `not_configured`, 404 for another owner) |
| 2 Idempotency | `test_conversation_work.py::test_acceptance_is_atomic_idempotent_and_does_not_call_a_provider` (repeat returns the same request; changed message and a second id raise `ConversationConflict`); `::test_same_request_submitted_concurrently_has_one_turn_and_job` |
| 3 Personal agent | `test_api_network.py::test_my_agent_provisions_personal_agent`; `::test_concurrent_first_login_provisions_one_personal_agent` |
| 4 Private task | `test_conversation_work.py::test_acceptance_is_atomic_idempotent_and_does_not_call_a_provider`; `test_conversation_migration.py` |
| 5 Views | `test_api_inquiries.py::test_ask_agent_is_durable_and_reply_is_owner_scoped` (GET one with reply and `is_legal_authority` false, model starts with `mock/`) |
| 6 Revalidation | `test_conversation_work.py::test_context_change_before_processing_refuses_generation`; `::test_new_fact_during_generation_withholds_both_outputs_and_keeps_usage` |
| 7 Graph and checkpoint | `test_conversation_checkpoint.py` (survive a projection crash, roll back a failed stage, corrupt continuation, fabricated projection, pause and resume, context change after checkpoint, cancellation between nodes, unknown response not repeated, structured retry position, changed artifact, proposals not derived from source, wrong continuation, pre-checkpoint receipts); `test_conversation_work.py::test_graph_does_not_export_private_context_to_ambient_tracing`; `::test_replacement_reuses_known_model_results_and_commits_one_reply` |
| 8 Result step | `test_conversation_work.py::test_worker_commits_reply_candidates_and_usage_under_private_authority`; `test_prepare_private.py::test_prepare_only_is_private_end_to_end` |
| 9 Stop and failure | `test_conversation_work.py::test_stop_during_model_call_withholds_output_but_keeps_usage`, `::test_ambiguous_provider_failure_cannot_be_retried_as_a_new_paid_call`, `::test_paused_private_task_resumes_its_own_job`; `test_task_controls.py` |
| 10 Legal guard | `test_research_units.py::test_guard_replaces_unsourced_legal_statements`, `::test_guard_leaves_preparation_help_alone`, `::test_chat_reply_that_states_law_is_replaced_and_marked` |
| 11 Research routing | `test_research_api.py` (belongs to `legal-research`) |
| 12 Context | `test_matter_memory.py` (history and redaction; belongs to `matters-and-memory`) |
| 13 Timeline | `test_matter_memory.py::test_timeline_persists_and_matters_are_listed`, `::test_network_events_are_persisted_on_the_timeline` |
| 14 Event kinds | `frontend/tests/timeline-consent.test.mjs` covers the `failed` kind and the neutral update; the backend has no kind-list test |
| 15 Coverage | `test_open_alvary_coverage.py` (flag off, flag on without key is blocked, real jurisdictions, upstream failure for 503 and 502); `test_api_inquiries.py::test_coverage_is_honest_when_unactivated` |
| 16 Coverage in app | none |
| 17 App shell | `matters.test.mjs` (matter titles and times); `e2e/keyboard.spec.ts` (navigation); no render test of `App.tsx` |
| 18 Composer | `conversation-work.test.mjs::a lost acceptance response reuses its request ID on an identical retry`; `e2e/keyboard.spec.ts::the composer takes several lines and sends with Enter` |
| 19 Pending response | `conversation-work.test.mjs` (reopening discovers pending work and polling stops once it settles; late responses from another matter never enter the view; the lost-response retry; closing the view stops polling without cancelling; pause and resume) |
| 20 Rendering | `message-content.test.mjs` (Markdown, untrusted HTML, links, attribution); `timeline-consent.test.mjs` (consent item) |
| 21 Presence | none |
| 22 Phone and accessibility | `e2e/accessibility.spec.ts` (axe scan of the main screens, light and dark); `e2e/keyboard.spec.ts` (drawer focus, facts sheet focus, focus ring); `e2e/feedback.spec.ts`; `e2e/visual.spec.ts` (screenshots) |
| 23 Agent views | none |
| 24 Client in-app notifications | none. The current `Toast` tests cover transient action feedback, not operations-owned durable notifications, principal filtering, read state or protected navigation |
Node tests run in CI (`npm test`). The Playwright specs are not in `.github/workflows/ci.yml` (`operations` task 11.4); `docs/design-system.md` says they run against the preview build in Chrome.
### Coverage gaps to close
- No HTTP test of the problem code of a reused id (`conversation_conflict`), of the one-active rule, of the 422 limits, or of the 20-request limit on `GET …/requests`. Tasks 10.1 and 10.2.
- No HTTP test that another user gets 404 on the timeline and on `GET …/requests`. Task 10.2.
- No test of `_enrich_event` for each kind, or of the order of equal timestamps. Task 10.3.
- No test of the coverage 503 and 502 as HTTP responses through the app, or of the app when coverage fails. Task 10.5.
- No test of `turnContent` for `user`, `agent` and `system` turns, of the failed and cancelled messages, of the paused message, or of the presence mapping. Task 10.6.
- No test that the composer refuses a message over 10,000 characters. Task 7.
- No test of the legal guard with a `has_sources` reply or a research reply. Task 10.4.
- No test that `dispatch_state` has one vocabulary. Task 1.1.
- No test of Requirement 24: owner-filtered operations responses, minimal/newest-first/deduplicated projection, unread count, mark-read refresh, opaque authenticated navigation, revocation removal, private-content sink exclusion or the rule that a notice grants no authority. Personal task 8.3 owns these frontend/property tests; operations task 17 owns storage, writer, authorisation, deduplication and API tests.
- No test that a conversation request and a research run on the same matter block each other. Task 10.1.
- No test that a request-schema failure omits the rejected message, or that the request view hides raw job text. `operations` task 4.1 and task 2.1.
- The Playwright specs are not part of CI. Task 10.7.
### Correctness properties
The properties are in the top-level "Correctness Properties" section. Task 10.8 covers properties 1 to 12. Properties 13 to 16 belong to tasks 2.1, 2.2, 3.1, 1.3 and 10.6, and task 10.8 needs extending when those land. Personal task 8.3 owns the Requirement 24 implementation and the example, integration and generated-input tests for Properties 17 and 18; operations task 17 supplies and tests the backing API.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). The Evidence column names symbols and tests, not source lines.
| Req | Status | Evidence | Gap and owner task |
|---|---|---|---|
| 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8 | Built | `schemas.AskAgentRequest`; `inquiries.ask_agent`; `test_ask_agent_is_durable_and_reply_is_owner_scoped` | none |
| 1.9 | Built | `conversation_work.enqueue` adds the user turn in the acceptance commit; `App.send` refreshes the matter | none |
| 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9 | Built | `conversation_work.enqueue`; `test_acceptance_is_atomic_idempotent_and_does_not_call_a_provider`, `test_same_request_submitted_concurrently_has_one_turn_and_job` | No HTTP test of the 409 code (task 10.1). The one-active rule has no database constraint, only the matter lock |
| 3.1, 3.2, 3.3, 3.4, 3.5 | Built | `network.my_agent`; `conversation_work.enqueue` provisioning; `test_my_agent_provisions_personal_agent`, `test_concurrent_first_login_provisions_one_personal_agent` | The agent has no card, credential or rename (old task 3.1, assigned to `identity-and-organisations`) |
| 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7 | Built | `conversation_work.enqueue`, `context` | none |
| 5.1, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.10 | Built | `inquiries._conversation_view`, `conversation_requests`, `conversation_request` | none |
| 5.2 | Partial | `ask_agent` returns the raw `dispatch_job` word (`failed`, `duplicate`, `already_dispatched` are possible); the network send maps to four words (`network._DISPATCH_STATE`) | Task 1.1; later-read words are Open question 7, task 1.2. The app does not read the field (task 1.3) |
| 5.9 | Partial | `_conversation_view` returns the stored `job.error` as `reason` | The reason can carry exception text. Task 2.1 and the Problem-body rule of `operations` 12.2 |
| 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7 | Built | `conversation_work.require_personal_authority`; `test_context_change_before_processing_refuses_generation` | none |
| 6.8 | Built here, tested elsewhere | `conversation_work.process` hands a plan to the research runner | `legal-research` owns the check |
| 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 7.8, 7.9, 7.10 | Built | `agents/conversation.py`; `conversation_work.process`; `test_conversation_checkpoint.py` | Accounting is `usage-budgets` |
| 8.1, 8.2, 8.3, 8.4, 8.5, 8.6 | Built | `conversation_work.process` (`apply`, `authorize`) | none |
| 9.1, 9.2, 9.3, 9.4, 9.5, 9.6 | Built | `test_stop_during_model_call_withholds_output_but_keeps_usage`, `test_new_fact_during_generation_withholds_both_outputs_and_keeps_usage`, `test_ambiguous_provider_failure_cannot_be_retried_as_a_new_paid_call`, `test_paused_private_task_resumes_its_own_job` | none |
| 9.7 | Partial | `worker_failure.record` completes the job as `failed`; the failed-event writer skips `personal_conversation` jobs, so no turn is written for a failed chat request | The client sees only a generic line. Open question 3. `consent-and-agent-network` Requirement 24.6 says "a job fails" and the built writer covers inbound peer requests only; whether chat jobs join is this question |
| 10.1, 10.2, 10.3, 10.4, 10.7, 10.8 | Built | `legal_guard.guard`; `conversation_work.process`; `test_research_units.py` | The guard is pattern-based; a rule phrased outside the patterns passes. No test on non-English text (task 10.4) |
| 10.5, 10.6 | Built | `personal_agent.py` system prompt; `explain(has_sources=False)` is the only call | none |
| 11.1, 11.2 | Built | `conversation_work.process` routes a plan to the research runner; `inquiries._conversation_view` (`include_reply`) | Plan creation is `legal-research` |
| 11.3 | Not built | the app has no call to `/v1/matters/{id}/research` (`frontend/src/lib/api.ts` has no research call) | `legal-research` Requirement 24.1 and task 1.2 (Open question 1 there). This spec's task 3.1 fixes the text |
| 11.4 | Partial | A `legal_assessment` turn renders as an agent message through `MessageContent` | No source viewer. `legal-research` tasks 1.3, 1.4, 1.5 |
| 11.5 | Not built | `GUARDED_TEXT` says "I can run a sourced research check" | Task 3.1 |
| 12.1, 12.2, 12.3, 12.4, 12.5, 12.6 | Built | `inquiry_service.conversation_context` | Rules for what the history holds are `matters-and-memory` |
| 13.1, 13.2, 13.3, 13.5, 13.6, 13.7, 13.8, 13.9 | Built | `inquiries.inquiry_timeline`, `_enrich_event`; `inquiry_service.timeline`, `add_turn`; `test_timeline_persists_and_matters_are_listed` | Enrichment has no per-kind test (task 10.3) |
| 13.4 | Partial | Order is `(created_at, seq)`; `created_at` is the writer's clock | Task 9.1 (Open question 6) |
| 13.10 | Partial | The whole timeline is returned | Task 9.1 (Open question 6) |
| 14.1, 14.5 | Built | the `add_turn` callers listed in "Timeline turn kinds" | none |
| 14.2, 14.3 | Not built | The list exists only in this design; `add_turn` accepts any kind | Task 9.2 (Open question 9) |
| 14.4 | Built | `turnContent` default branch shows a neutral update; `consent-and-agent-network` task 5.4 is done | Test: `timeline-consent.test.mjs`. The research kinds need real rendering from `legal-research` task 1.5 |
| 15.1, 15.2, 15.3, 15.4, 15.6, 15.8 | Built | `coverage.coverage`; `test_open_alvary_coverage.py`; `test_coverage_is_honest_when_unactivated` | `languages` is `["en"]` when the flag is off and `[]` when it is on (task 4.3) |
| 15.5 | Partial | The 503 and 502 are produced by `HTTPException` with a `{code, status}` detail, not the Problem body | See "Error contracts shared with the package"; task 10.5 with `operations` task 4.1 |
| 15.7 | Partial | `status: "available"` means only that the upstream answered | Approval for advice is not modelled in the response. Open question 8 |
| 16.1 | Built | `App.tsx` coverage block | none |
| 16.2, 16.3 | Not built | the `api.coverage()` call in the load effect swallows errors; the `Coverage` type has no `status` or `code`; a blocked response shows "No reviewed jurisdiction yet" with the blocked note | Task 4.1 |
| 16.4 | Not built | The app compares nothing with the matter's jurisdiction | Task 4.2 (Open question 8). The guard still stops legal answers |
| 16.5 | Not built | `AuthGate.tsx` shows only the sign-in card | Tasks 5.1, 5.2 (Open question 1) |
| 16.6 | Built | `App.createMatter` sends `conversation_language: "en"` | P0 is English only |
| 17.1, 17.2, 17.3, 17.4, 17.5, 17.7, 17.8, 17.9 | Built | `App.tsx`, `AppSidebar.tsx`, `AuthGate.tsx` | No render test of the shell (task 10.6) |
| 17.6 | Built | `selectedMatter` ref guards in `refreshMatter`, `confirmFact`, `send` | none |
| 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 18.7, 18.9, 18.10 | Built | `Composer.tsx`; `useConversationWork.submit`; `conversation-work.test.mjs`; `e2e/keyboard.spec.ts` | none |
| 18.8 | Not built | `App.tsx` passes no `maxLength` to `Composer`; the server answers 422 and the app shows "request failed (422)" | Task 7 |
| 19.1, 19.2, 19.4, 19.5, 19.8, 19.9, 19.10 | Built | `useConversationWork`; the pending block in `App.tsx`; `conversation-work.test.mjs` | `paused` is not polled; the pause control refreshes |
| 19.3 | Built | the pending block in `App.tsx` | Task 1.3 adds the delayed-processing wording |
| 19.6 | Partial | The pending block shows "The response could not be completed. Your message is saved; you can send a new message." | The reason is not shown. Task 2.1 (Open question 3) |
| 19.7 | Not built | A cancelled request (state `cancelled`) shows nothing | Task 2.2 (Open question 3) |
| 20.1, 20.2, 20.3, 20.4, 20.6, 20.7, 20.8 | Built | `MatterTimeline.tsx`; `MessageContent.tsx`; `turnContent.ts`; `message-content.test.mjs` | none |
| 20.5 | Not built | `turnContent` ignores `data.is_legal_authority` and `data.guarded` | Task 6.1 (Open question 4) |
| 21.1, 21.2 | Built | `AgentPresence.tsx`; `AppSidebar.tsx` | none |
| 21.3 | Not built | No text says the agent is an AI | Task 6.2 (Open question 4). Steering says public agents identify as AI; the personal agent is private, so this is a product choice |
| 22.1, 22.2, 22.3, 22.4, 22.5 | Built | `styles.css` phone rules; `AppSidebar.tsx`; `e2e/keyboard.spec.ts` | Specs are not in CI (task 10.7) |
| 22.6 | Partial | `e2e/accessibility.spec.ts` | Not in CI. Task 10.7 |
| 22.7, 22.8 | Built (policy) | `docs/design-system.md` | Handoff to `roadmap` |
| 23.1, 23.2 | Not built | `GET /v1/agent-tasks` exists; no UI calls it. The sidebar shows the presence only | Task 8.1 (Open question 5). Old task 7.7 |
| 23.3, 23.4 | Built elsewhere | `FactsPanel.tsx`; network events on the timeline | `matters-and-memory`, `consent-and-agent-network` |
| 23.5 | Built | No view claims to exist that has no owner | none |
| 24.1 to 24.11 | Not built | No operations notification model or API exists, and the personal app has no durable notice list, unread count, mark-read call or protected-object navigation. `Toast.tsx` is transient local feedback only. | Personal task 8.3 owns display, read interaction, safe projection and authenticated navigation after operations task 17 supplies storage, authorisation, deduplication and APIs. The task file still needs its stale blocker and Requirement 23 reference updated to Requirement 24. |
### Handoff gaps and task-plan follow-up
| Item | Owner | State |
|---|---|---|
| Direct chat entry, thread and events in the app | `consent-and-agent-network` task 8.2; `screening-and-consultation` task 10.1 | Not built. This spec's shell must host it (task 8.4); no personal requirement states the hosting yet |
| Notice storage, writer, authorisation, deduplication and APIs | `operations` Requirement 35 and task 17; personal Requirement 24 and task 8.3 own only display/read/navigation | Not built. The requirement now exists and unblocks the design; `personal-agent/tasks.md` still needs a later task-plan edit to remove “no requirement here yet”, cite Requirement 24 and retain the operations prerequisite |
| Fixed message per code on `conversation_conflict` | `operations` Requirement 12.2 | No task. `operations` task 4.1 covers framework errors only |
| Request view `reason` as code plus fixed sentence | Task 2.1 | Task 2.1 covers the server-side view change and the wording in the app |
| Failed chat request timeline event | Open question 3 option (c); `consent-and-agent-network` Requirement 24.6 | Undecided |
### Plan and task status
- The canonical plan currently feeds `personal:4`, `personal:5`, `personal:8` and `personal:9` to M4. Requirement 24 makes task 8.3 the personal-side owner of the required notification surface, but tasks 1, 2, 3, 6, 7 and 10 are still not named in any milestone feed even though they close retained P0 behaviour (honest dispatch, failure words, the research promise, the AI label, the composer limit, and the tests). The roadmap design now calls out `personal 8.3` explicitly; the machine plan and task text require a later task-plan update.
- `tasks.md` carries no block label for a decided or reassigned question: Open question 10 is decided (task 8.4 hosts the direct thread), and Open question 2 is owned by `legal-research`. Task 8.3 no longer lacks a requirement: Requirement 24 owns the surface. Its stale “no requirement here yet” blocker and Requirement 23 reference remain task-plan follow-up because this change is design-only.
### Observed behaviours not stated as requirements
1. `GET …/requests` returns `dispatch_state` `not_dispatched` for a queued job that was never tried. When no dispatcher is configured the POST says `not_configured` and later reads say `not_dispatched`.
2. A request replayed with the same id and message calls `dispatch_job` again. The answer is `already_dispatched`.
3. The facts a conversation produces are visible in the reply view `candidate_facts` and also in the summary. The app reads the summary.
4. `presence` in `App.tsx` is a local state (`idle`, `thinking`, `working`) that also drives the sidebar presence when no response is pending.
5. The agent's `data.model` is returned in the timeline to the client.
6. The `system` role is rendered but never stored.
7. `MatterSummary` has no writer. Only invalidation reads it. It is `matters-and-memory`'s.
8. The app disables the composer while the contact picker or the disclosure preview is open, because they replace it in the layout.
### Audit history
- First drafted from the code on 2026-11-12. Exact source lines recorded then are not kept, because they drift.
- Re-read against the working tree on 2026-11-13. Changes since the first audit that matter here: `turnContent` moved from `App.tsx` to `lib/turnContent.ts` and gained the `failed` kind and the neutral default (consent tasks 5.1 and 5.4 are done); the lawyer search no longer returns a fallback list. `inquiries.py`, `conversation_work.py`, `legal_guard.py`, `useConversationWork.ts` and `AuthGate.tsx` are unchanged by those commits. Test and file names in this design were checked against the collected test ids and the repository tree on that date.
- No application test suite was run for this update. The statements above come from reading code and from test collection.
## Differences from the old spec
1. **Request contract.** The old R09 has no criterion for the request, the dedupe, the one-active rule or the context hash. This spec states them (Requirements 1, 2, 3, 4, 5 and 6). They are in the code and were unspecced.
2. **Legal guard.** The old R03 says a legal claim without a permitted source is omitted. The code does not omit claims; it replaces a whole reply with a redirect. This spec states what the code does (Requirement 10) and keeps R03.1 as its reason.
3. **Research from the client.** The old R09.2 and R21 make sourced research central to the client journey. The backend has it. The app cannot start it. The requirement follows the old spec and product steering; the code is the gap (Requirement 11), and `legal-research` owns the control.
4. **Dispatch state.** The network path maps to four words and the conversation path returns raw words. This spec asks for one vocabulary (Requirement 5).
5. **Visitor entry.** The old R01.1 says a visitor sees guidance, lawyer discovery and onboarding. The app shows the sign-in card only. This spec keeps the requirement and asks (Open question 1).
6. **Failure visibility.** The old R12.5 says the reason is recorded. It is recorded on the job. The client is not shown it (Requirement 19.6), and a raw reason must not be shown when it is shown.
7. **Views.** The old task 7.7 asks for five named views. None exists. This spec gives the agent and active-work views a requirement and leaves the other three to their owners (Requirement 23).
8. **Accessibility.** The old task 10.2 is a review of mobile, keyboard and screen-reader journeys. This spec keeps the concrete behaviours and hands the conventions to `roadmap` (Requirement 22). Conformance to WCAG is not claimed.
9. **Timeline events.** The set of event kinds was never listed. It is listed here with owners (Requirement 14). This feature owns the mechanism, not the events.
10. **Direct chat.** The old R09.4 asks for direct client-to-professional chat. It is retained P0 and owned by `consent-and-agent-network` Requirement 26. This feature adds no authority path and only hosts the thread in the shell.
11. **Out of scope here.** The old R12 durable mechanics, R22 step ledger, R11 fact semantics, R19 adapter, R21 research, R10.3 and R14 attribution belong to other specs. This spec keeps the parts the client sees.
