# Requirements Document
## Introduction
This feature covers the client's conversation with their own personal agent, and the client app that holds it.
The path has five stages:
1. **Enter.** The client signs in, sees what the platform covers, and opens a chat. A chat is a matter that is created when the first message or document arrives.
2. **Send.** The client writes a message. The platform stores it as a user turn and as a private conversation request, and wakes a worker. Nothing is sent to anyone else.
3. **Prepare.** A worker revalidates the request, extracts candidate facts, and has the personal agent write a plain-language preparation reply. A guard replaces any reply that states a legal rule.
4. **Wait.** While the worker runs, the client sees the pending response and can pause, resume or cancel it. The client can leave and return.
5. **Read.** The reply and its candidate facts appear on the matter timeline and in the facts panel.
The users are:
- The **client**, who is signed in and owns the matter.
- The client's **personal agent**, which prepares replies and proposes candidate facts. It has no sources in this chat and no authority to contact anyone.
The feature starts when the client opens the app. It ends when the client has read the reply, or has been told that none will come.
This feature also owns the **timeline mechanism** (the endpoint, the roles, the order and the server-side naming of events) and the **client app shell** (views, sidebar, composer, pending response, timeline rendering). It does not own the events that other features write onto the timeline.
This feature hands off to other specs. It references them and does not specify them:
- `identity-and-organisations`: sign-in, accounts, roles, onboarding and the agent identity records. This feature only provisions the personal agent on first use. Versioned agent cards (old task 3.1) belong there.
- `matters-and-memory`: matters, facts, candidate and confirmed states, fact correction, the facts panel, conversation language, topic, and the memory retrieval rules. This feature only commits the candidate facts the worker proposes and builds the model context from the timeline. Old R01.3 and R11.2 belong there.
- `consent-and-agent-network` (done): the lawyer picker, the disclosure preview, mandates, sending to professional agents, and the network events on the timeline (`mandate_granted`, `request_sent`, `reply`, `waiting`, `prepared_private`, `declined`). Direct client chat with a professional agent (old R09.4) is its Open question 6. Its Requirement 24.9 and task 5.4 cover how an unknown event kind is shown.
- `professional-agent-runtime`: how a professional agent produces the `reply`, `waiting`, `declined`, `prepared_private` and `human_control` events.
- `durable-runtime`: tasks, leases, fencing, the guarded step commit, the worker service, wake dispatch and the reconcile sweep, and the semantics of pause, resume and cancel. This feature only calls them.
- `usage-budgets`: token, cost and model-call limits and accounting. This feature only copies the limits onto the request.
- `legal-research`: research plans and runs, sourced answers, `legal-assessment-2` replies, citations and their viewer, and the events `research_question`, `legal_assessment`, `research_run` and `assessment_stale`. This feature only routes a request to a plan and renders its text.
- `private-documents`: uploads, scanning, reading and document facts. The composer's attach button only passes files on.
- `professional-presence`, `professional-agent-builder`, `operations`: not used here.
- `roadmap`: receives the design-system and accessibility conventions (see Requirement 22).
Legal agents (R29 to R38) are post-P0. They do not appear in this feature.
Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust and product rules, the requirement states the rule and the gap is listed there.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Client**: A signed-in person who owns a matter and a personal agent.
- **Personal_Agent**: The client's own agent (`agent_type` `personal`). One per user. Display name "Personal agent".
- **Matter**: The client's inquiry (`inquiries`). It holds the timeline, facts and documents.
- **Turn**: A row in `conversation_turns` with role `user`, `agent`, `system` or `event`, a `kind`, JSON `data`, and a per-matter `seq`.
- **Timeline**: The turns of one matter, in the order of Requirement 13.
- **Conversation request**: A `conversation_requests` row. It binds one user turn, one private durable task and one job. Its identity is `(matter, client_request_id)`.
- **Client request id**: The `client_request_id` the app chooses for a message. It makes a retry safe.
- **Input hash**: The SHA-256 of the message text.
- **Context hash**: The SHA-256 of the matter fields, the facts the request depends on, the message and the history, taken at acceptance and compared at the worker.
- **Private task**: The durable task of a conversation request. It has `max_messages` 0, no recipient, no parent and no mandate. It is not a peer-disclosure mandate.
- **Job**: The `processing_jobs` row of kind `personal_conversation` that a worker runs.
- **Dispatch state**: Whether the worker wake for a committed job was sent.
- **Preparation graph**: The two-node LangGraph graph in `agents/conversation.py`: `extract`, then `respond`.
- **Extraction checkpoint**: The application-owned step `conversation.extract:<request id>` with its `conversation_extractions` artifact. It is committed before `respond` runs.
- **Result step**: The application-owned step `conversation.result:<request id>`. It commits facts, reply turn, job completion and task success together.
- **Candidate fact**: A fact in state `candidate`. It is not used as confirmed until the client confirms it. Fact semantics belong to `matters-and-memory`.
- **Legal guard**: `research/legal_guard.py`. It replaces a reply that states what the law says with a fixed redirect to a sourced research check.
- **Guarded reply**: A reply turn that the legal guard replaced. Its `data.guarded` is true.
- **Coverage**: What `GET /v1/coverage` reports about the legal corpus.
- **Coverage note**: The collapsed "Coverage" block in the sidebar.
- **Pending response**: A conversation request whose job is `queued`, `running` or `paused`.
- **App shell**: `App.tsx` with its sidebar, header, timeline, composer and views.
- **In-app notification**: A content-free state or action notice owned, stored, authorised and served by `operations` Requirement 35. This feature owns only the authenticated Client display and navigation.
## Requirements
### Requirement 1: Message request
**User Story:** As a client, I want to send my agent a message and get an immediate, honest acknowledgement, so that I know it is saved before any reply exists.
#### Acceptance Criteria
1. WHEN a signed-in user calls `POST /v1/inquiries/{id}/messages` with `message` and `client_request_id`, THE Recourse_Platform SHALL respond 202 with the conversation request view.
2. THE Recourse_Platform SHALL accept a `message` of 1 to 10,000 characters that contains at least one non-whitespace character, and SHALL respond 422 otherwise.
3. THE Recourse_Platform SHALL accept a `client_request_id` of 1 to 128 characters from `A-Z a-z 0-9 _ -`, and SHALL respond 422 otherwise.
4. IF the matter does not exist or belongs to another user, THEN THE Recourse_Platform SHALL respond 404 and SHALL NOT say which.
5. IF the request carries no valid sign-in, THEN THE Recourse_Platform SHALL refuse it.
6. THE Recourse_Platform SHALL take the owner from the sign-in and SHALL NOT accept an owner, agent or task id from the body.
7. THE Recourse_Platform SHALL ignore the deprecated `remember_as` field and SHALL NOT turn the message text into a confirmed fact.
8. THE Recourse_Platform SHALL NOT call a model provider while accepting a message.
9. WHEN the request is accepted, THE Recourse_Platform SHALL show the user turn on the timeline at once, before any reply exists.
_Traces to old spec: R09.2 (the preparation part); audit 1 A5, C5; old tasks 3.3_
### Requirement 2: Idempotency and one active response
**User Story:** As a client, I want a retried message to count once and my agent to answer one thing at a time, so that a bad connection never doubles my request.
#### Acceptance Criteria
1. WHEN the same `client_request_id` is posted again for the same matter with the same message, THE Recourse_Platform SHALL return the original request and job, and SHALL NOT create a second turn, task, request or job.
2. IF the same `client_request_id` is posted for the same matter with a different message, THEN THE Recourse_Platform SHALL respond 409 `conversation_conflict` and SHALL store nothing.
3. IF the stored request with that id belongs to another user, THEN THE Recourse_Platform SHALL respond 404.
4. WHILE any conversation request on the matter has a job that is `queued`, `running` or `paused`, THE Recourse_Platform SHALL respond 409 `conversation_conflict` to a message with a new `client_request_id`, and SHALL store nothing. A research run counts as a conversation request.
5. THE Recourse_Platform SHALL check the duplicate id before it checks for an active response, so that a retry of an accepted request returns that request even while it is still active.
6. WHEN the same message and id arrive at the same time from two callers, THE Recourse_Platform SHALL create one turn, one task and one job, by locking the matter first.
7. WHEN the earlier job is `done`, `failed` or `cancelled`, THE Recourse_Platform SHALL accept the next message.
8. IF the private task is in a state that cannot take new work, THEN THE Recourse_Platform SHALL respond 409 `conversation_conflict`.
9. THE Recourse_Platform SHALL keep the client request id of a chat message and the id of a research run apart. Research ids contain `:`, which the pattern in Requirement 1.3 excludes.
_Traces to old spec: R12.3 (no duplicate action after a retry); audit 1 C5; old tasks 3.3_
### Requirement 3: Personal agent on first use
**User Story:** As a client, I want my agent to exist the first time I need it, so that I never set anything up.
#### Acceptance Criteria
1. WHEN a signed-in user calls `GET /v1/my-agent` and has no personal agent, THE Recourse_Platform SHALL create one and return `agent_id`, `agent_type`, `display_name` and `status`.
2. WHEN a user sends a first message and has no personal agent, THE Recourse_Platform SHALL create one in the same transaction as the request.
3. THE Recourse_Platform SHALL keep at most one Personal_Agent for each user, including when two tabs or requests arrive at the same time.
4. THE Recourse_Platform SHALL keep the Personal_Agent's identity stable across chats, sessions, tasks and model providers. The identity is a database row and does not depend on any model.
5. THE Recourse_Platform SHALL name the agent "Personal agent" and SHALL show that name wherever it speaks.
_Traces to old spec: R09.1 (stable identity; the card and credential parts are assigned to `identity-and-organisations`, old task 3.1); audit 1 A2_
### Requirement 4: Private task and conversation request
**User Story:** As a client, I want my message to create private work that can only prepare a reply, so that sending a message never shares anything.
#### Acceptance Criteria
1. WHEN a message is accepted, THE Recourse_Platform SHALL store the private task, the user turn, the conversation request and the job in one commit, so that either all exist or none does.
2. THE Recourse_Platform SHALL create the private task with `max_messages` 0, `max_hop_depth` 0, no recipient, no parent and no mandate.
3. THE Recourse_Platform SHALL store on the request the input hash and the context hash.
4. THE Recourse_Platform SHALL compute the context hash from: the matter's revision, jurisdiction, topic, desired outcome and conversation language; every fact except candidate facts that this request's own turn will produce; the message; and the history of Requirement 12.
5. THE Recourse_Platform SHALL copy the token, cost and model-call limits from the task onto the request at acceptance. The limits themselves belong to `usage-budgets`.
6. WHEN the commit succeeds, THE Recourse_Platform SHALL send the worker wake. A failure to send it SHALL NOT undo the commit.
7. THE Recourse_Platform SHALL record the goal of the task as preparing a private response to the user's message.
_Traces to old spec: R12.1 (what the request holds; the durable fields belong to `durable-runtime`), R13 (a private task is not a mandate); audit 1 A5; old tasks 3.3_
### Requirement 5: Dispatch state and request views
**User Story:** As a client, I want to see whether my saved message has been handed to a worker, so that I am never told it is being processed when it is only stored.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL return, for each conversation request: `request_id`, `client_request_id`, `user_turn_id`, `task_id`, `job_id`, `state` (the job's state), `task_state`, `dispatch_state`, `reason` and `reply`.
2. THE Recourse_Platform SHALL report `dispatch_state` in the answer to `POST /v1/inquiries/{id}/messages` using the same four values as the network send: `dispatched`, `pending_retry`, `not_configured` and `not_needed`.
3. WHEN the job has a recorded dispatch, THE Recourse_Platform SHALL report `dispatched` on later reads. WHEN it has only failed attempts, THE Recourse_Platform SHALL report `pending_retry`. WHEN it has neither, THE Recourse_Platform SHALL report a value that says no wake was attempted.
4. THE Recourse_Platform SHALL leave a committed request queued when its wake fails. The reconcile sweep in `durable-runtime` sends it again.
5. WHEN a user calls `GET /v1/inquiries/{id}/requests`, THE Recourse_Platform SHALL return that user's 20 most recent requests on the matter, newest first, without the reply.
6. WHEN a user calls `GET /v1/inquiries/{id}/requests/{request_id}` and the job is `done`, THE Recourse_Platform SHALL include the reply: text, model, `is_legal_authority`, the confirmed facts, the candidate facts and, for a research reply, the assessment.
7. IF the matter or request is not the caller's, or the request does not belong to the matter, THEN THE Recourse_Platform SHALL respond 404.
8. THE Recourse_Platform SHALL report `task_state` as `unavailable` WHEN the task row cannot be read.
9. THE Recourse_Platform SHALL put the failure reason of the job in `reason`.
10. THE Recourse_Platform SHALL read the reply text from the stored reply turn, so that a guarded reply shows the guarded text.
_Traces to old spec: R12.3, R12.4 (client view); audit 1 A5, C4; old tasks 3.3_
### Requirement 6: Revalidation at the worker
**User Story:** As a client, I want my agent to refuse to answer from facts that changed after I asked, so that a reply never rests on a corrected value.
#### Acceptance Criteria
1. WHEN a worker claims a conversation job, THE Recourse_Platform SHALL validate the private task (state, lifetime and permissions) before any model call.
2. THE Recourse_Platform SHALL treat the task as valid only WHEN the request exists, its owner and matter equal the task's, the task is a root with no recipient, `max_messages` and `max_hop_depth` are 0, and the task's token and cost limits do not exceed the request's.
3. WHEN the request has a model-call limit, THE Recourse_Platform SHALL require the task's model-call limit to exist and not exceed it.
4. THE Recourse_Platform SHALL recompute the context hash at the worker. IF it differs from the stored hash, THEN THE Recourse_Platform SHALL fail the job with the reason "Facts or context changed; send a new message" and SHALL NOT write a reply or candidate facts.
5. THE Recourse_Platform SHALL NOT count the candidate facts that the request itself produces as a change of context.
6. THE Recourse_Platform SHALL check the message still matches its input hash, and that the user turn still belongs to the owner and the matter.
7. THE Recourse_Platform SHALL repeat the authority check inside the extraction step and inside the result step.
8. WHEN the request has a research plan, THE Recourse_Platform SHALL check the plan's authority instead of the chat history. That check belongs to `legal-research`.
_Traces to old spec: R12.4 (permissions, relevant memory revisions), R11.3 (a correction invalidates dependent drafts); audit 1 A5, C5; old tasks 3.3, 3.8_
### Requirement 7: Preparation graph and extraction checkpoint
**User Story:** As a client, I want my agent to survive a crash between its steps without asking the model twice or losing what it learned, so that I am not charged twice or shown a different answer.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL run the preparation as a two-node graph: `extract`, then `respond`.
2. THE Recourse_Platform SHALL compile the graph without a checkpointer, with no callbacks, a recursion limit of 4 and tracing disabled, so that a private narrative is never exported by ambient tracing configuration.
3. THE Recourse_Platform SHALL treat graph state as temporary. The application's own step records are the only ledger.
4. WHEN extraction returns facts that fail validation, THE Recourse_Platform SHALL continue with no facts.
5. THE Recourse_Platform SHALL commit the extraction checkpoint (step `conversation.extract:<request id>`, with the candidates hash and the next model-call sequence) under the task's fenced lease before the `respond` node runs.
6. WHEN a worker restarts after the checkpoint, THE Recourse_Platform SHALL validate the checkpoint and its receipts, start at `respond`, and continue the model-call sequence, so that no extraction call is paid for twice.
7. IF the checkpoint is corrupt, changed, not derived from the accounted source, or not backed by its step receipt, THEN THE Recourse_Platform SHALL hold the request and SHALL NOT generate a reply or write memory from it.
8. THE Recourse_Platform SHALL answer with the primary model, the history of Requirement 12, and the confirmed facts including the matter's jurisdiction, and SHALL tell the model that no sources are available.
9. THE Recourse_Platform SHALL hold no application output and no matter lock across a model call.
10. THE Recourse_Platform SHALL account every model call through the task's model provider. The accounting belongs to `usage-budgets`.
_Traces to old spec: R12.3 (resume without duplicate action), R22 (conversation steps; the step ledger belongs to `durable-runtime`); audit 1 A5; docs/11 (graph checkpoints are not the ledger); old tasks 3.3, 3.8_
### Requirement 8: Result step
**User Story:** As a client, I want the reply, the facts it proposed and the end of the work to appear together or not at all, so that I never see a reply whose facts are missing.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL commit, in the one result step: the candidate facts (origin `extracted`, with the source turn and quote), the agent turn, the job completion with outcome `answered` and the reply turn id, and the task state `succeeded`.
2. IF any part of the result step fails, THEN THE Recourse_Platform SHALL store none of it.
3. THE Recourse_Platform SHALL store the agent turn with `role` `agent` and `data` holding `request_id`, `model`, `is_legal_authority` false and `guarded`.
4. THE Recourse_Platform SHALL refuse the result IF the saved extraction no longer equals the proposals that the reply was written from.
5. THE Recourse_Platform SHALL refuse the result from a worker that no longer holds the lease or the task's fencing token.
6. THE Recourse_Platform SHALL store extracted facts as candidates. They are not confirmed and are not shared until the client confirms them.
_Traces to old spec: R11.2 (candidate state; the semantics belong to `matters-and-memory`), R22 (all-or-nothing commit; mechanics in `durable-runtime`); audit 1 A5; old tasks 3.8, 4.2_
### Requirement 9: Stop, failure and budget outcomes
**User Story:** As a client, I want a paused, cancelled or failed response to leave nothing half-written, so that I can trust what is on my timeline.
#### Acceptance Criteria
1. WHEN a pause or cancel takes effect during a model call, THE Recourse_Platform SHALL withhold the reply and the candidate facts and SHALL keep the recorded usage.
2. WHEN a new fact appears or the context otherwise changes while a reply is being generated, THE Recourse_Platform SHALL withhold both the reply and the candidate facts and SHALL keep the recorded usage.
3. WHEN authority, budget or context validation fails, THE Recourse_Platform SHALL complete the job as `failed` with a reason and SHALL NOT write a reply turn.
4. WHEN a task limit is reached, THE Recourse_Platform SHALL stop the task and release the job without a reply. The stop rules belong to `durable-runtime` and `usage-budgets`.
5. IF a provider call has an unknown outcome, THEN THE Recourse_Platform SHALL NOT repeat it under another identity as a new paid call.
6. WHEN a paused response is resumed, THE Recourse_Platform SHALL continue the same job with the task's current revision.
7. THE Recourse_Platform SHALL let the client learn that a request failed or was cancelled from the request view (`state` and `reason`). Whether the platform also writes a timeline event for it is Open question 3.
_Traces to old spec: R12.5 (stop on budget exhaustion, record the reason), R12.6 (paused, cancelled or expired work stops); audit 1 A5, C5; old tasks 3.3_
### Requirement 10: Legal guard on ordinary chat
**User Story:** As a client, I want my agent to say plainly that it cannot tell me what the law is, so that I never act on an unsourced rule.
#### Acceptance Criteria
1. WHEN a preparation reply states what the law says, requires, allows or prohibits, THE Recourse_Platform SHALL store and show the fixed text `GUARDED_TEXT` instead, and SHALL set `data.guarded` to true on the turn.
2. THE Recourse_Platform SHALL leave the draft's model receipt and hash unchanged. Only the shown text differs.
3. THE Recourse_Platform SHALL set `is_legal_authority` to false on every ordinary chat reply, in the stored turn and in the request view.
4. THE Recourse_Platform SHALL detect a legal rule with patterns that are broad on purpose, because a false positive costs a redirect and a false negative states unsourced law.
5. THE Recourse_Platform SHALL tell the model not to state a legal rule from memory, and SHALL enforce it with the guard in code, because a model instruction is not a control.
6. THE Recourse_Platform SHALL NOT treat model memory or a test corpus as verified legal authority. A statement of law is allowed only in a sourced research reply.
7. THE Recourse_Platform SHALL apply the guard to the reply text only. Candidate facts from the same draft are still committed.
8. THE Recourse_Platform SHALL NOT apply the guard to a research reply. Its validation belongs to `legal-research`.
_Traces to old spec: R03.4 (no model memory as authority), R03.1 (a legal claim without a permitted source is omitted; here it is replaced), R09.2 (preparation, not advice, without sources); steering trust-and-implementation.md; audit 1 C6; old tasks 5.9 (the label part)_
### Requirement 11: Routing to research and the client's way to start it
**User Story:** As a client, I want to be able to do what my agent offers, so that "I can run a sourced research check" is not an empty promise.
#### Acceptance Criteria
1. WHEN a conversation request has a research plan, THE Recourse_Platform SHALL run its job through the research runner instead of the preparation graph.
2. THE Recourse_Platform SHALL give research runs the same request views, the same one-active-response rule and the same pause, resume and cancel controls as chat messages.
3. Owned by `legal-research` Requirement 24.1 and its task 1.2: the control that starts a sourced research check. This spec only requires, in 11.5, that the guard text never offers a check the app cannot start.
4. WHEN a research reply arrives, THE Recourse_Platform SHALL show it on the timeline as an agent turn, and SHALL make its sources inspectable. The reply format and the source viewer belong to `legal-research`.
5. IF the app cannot start a research check, THEN THE Recourse_Platform SHALL NOT tell the client that one is available.
_Traces to old spec: R03.1, R03.2 (sourced explanation, assigned to `legal-research`), R09.2 (source-grounded research; the start control is `legal-research` Requirement 24.1), R21 (assigned to `legal-research`); steering product.md (complete user journeys); audit 1 A8, point 11; old tasks 5.3, 5.9_
### Requirement 12: Context given to the model
**User Story:** As a client, I want my agent to remember this chat and nothing else, so that another matter's details never appear in my reply.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give the model at most the 20 most recent `user` and `agent` turns of the same matter and owner, before the turn being answered, and at most 12,000 characters of them.
2. THE Recourse_Platform SHALL NOT include `event` or `system` turns.
3. THE Recourse_Platform SHALL replace the text of any superseded fact value in that history with `[superseded fact]`, matching whole words and ignoring case, so that history cannot restore a corrected fact.
4. THE Recourse_Platform SHALL give the model the confirmed facts of the matter and its jurisdiction, and SHALL NOT give it candidate facts as confirmed.
5. THE Recourse_Platform SHALL NOT import facts or turns from another matter.
6. WHEN a client returns in a new session, THE Recourse_Platform SHALL rebuild the context from stored turns and facts and SHALL NOT depend on browser state.
_Traces to old spec: R09.3 (return in a new session without unrelated private facts; retrieval rules belong to `matters-and-memory`), R11.3 (a corrected value is not revived); audit 1 C7; old tasks 4.2_
### Requirement 13: Timeline mechanism
**User Story:** As a client, I want my conversation and what happened on it to be there when I come back, so that nothing lives only in my browser.
#### Acceptance Criteria
1. WHEN a user calls `GET /v1/inquiries/{id}/timeline`, THE Recourse_Platform SHALL return every turn of the matter with `id`, `role`, `text`, `kind`, `data`, `seq` and `created_at`.
2. IF the matter is not the caller's, THEN THE Recourse_Platform SHALL respond 404.
3. THE Recourse_Platform SHALL use the roles `user`, `agent`, `system` and `event`. A plain turn has an empty `kind` and empty `data`. An event has a `kind` and structured `data`.
4. THE Recourse_Platform SHALL order turns by `(created_at, seq)`, where `seq` grows by one for each turn of a matter and is taken while the matter is locked.
5. THE Recourse_Platform SHALL store every turn on the server, so that reloading the app shows the same timeline.
6. WHEN a turn has role `event`, THE Recourse_Platform SHALL resolve at read time, from server records only: the recipient's display name (the published configuration's name, else the agent's), the owner's display name, the active handle, the reply text, the provenance, the reply scope and the human author's name.
7. THE Recourse_Platform SHALL NOT take any of those values from the client or from the stored event row.
8. IF a turn's stored `data` is not valid JSON, THEN THE Recourse_Platform SHALL return an empty object for it.
9. THE Recourse_Platform SHALL provide no endpoint that lets a client write a turn directly. A client turn is created only by a message request or a research request.
10. THE Recourse_Platform SHALL return the whole timeline in one response. Paging is Open question 6.
_Traces to old spec: R11 (nothing lives only in the browser), R10.3 and R14.1 (the names and attribution are resolved on the server; the events belong to other specs), R09.3; audit 1 A5, C1; old tasks 7.7_
### Requirement 14: Timeline event kinds
**User Story:** As a client, I want every entry on my timeline to say who did what, so that I never mistake a system note for something my agent or a lawyer said.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL create turns only in server code, through `inquiry_service.add_turn` or the conversation work.
2. THE Recourse_Platform SHALL write only the turn kinds listed in `design.md`, section "Timeline turn kinds and who owns them". Each kind has one owning spec.
3. WHEN a spec adds a turn kind, THE Recourse_Platform SHALL add it to that list and add its rendering in the app.
4. WHEN the app meets a kind it does not recognise, THE Recourse_Platform SHALL show a neutral update and SHALL NOT show it as something an agent said. The rule and its task are in `consent-and-agent-network` Requirement 24.9.
5. THE Recourse_Platform SHALL NOT write turns with role `system` from the backend. A `system` item in the app is a local note or a rendered event.
_Traces to old spec: R10.3, R14, R06.4, R11 (the event kinds were never listed); audit 1 C1 and question 14; old tasks 7.7_
### Requirement 15: Coverage endpoint
**User Story:** As a person deciding whether to share anything, I want to know what the platform really covers, so that I am not led to expect an answer it cannot give.
#### Acceptance Criteria
1. WHEN anyone calls `GET /v1/coverage`, THE Recourse_Platform SHALL answer without a sign-in and SHALL return no matter data.
2. WHILE the live legal corpus is switched off, THE Recourse_Platform SHALL return no jurisdictions, no topics, `languages` of `["en"]`, and a note that no legal jurisdiction is activated and legal answers are unavailable until a reviewed corpus is approved.
3. WHILE the corpus is switched on and its adapter is not configured, THE Recourse_Platform SHALL return `status` `blocked`, the adapter's `code`, no jurisdictions, topics or languages, and a note that legal answers are unavailable.
4. WHILE the corpus is switched on and configured, THE Recourse_Platform SHALL return `status` `available`, the jurisdictions Open Alvary reports (sorted), the source and version counts, the document count for each jurisdiction, no topics (because none is reported), and the upstream notice or a default note.
5. IF Open Alvary asks to retry later, THEN THE Recourse_Platform SHALL respond 503 with `code` and `status` `unavailable`. IF it fails otherwise, THEN THE Recourse_Platform SHALL respond 502 with `code`, `status` `error` and the `request_id`.
6. THE Recourse_Platform SHALL NOT invent a jurisdiction, topic, language or count, and SHALL NOT fall back to a canned value when the corpus is missing.
7. THE Recourse_Platform SHALL report what the corpus holds. It SHALL NOT say that a jurisdiction is approved for advice, because approval is a separate decision.
8. THE Recourse_Platform SHALL keep conversation language apart from jurisdiction and from source language.
_Traces to old spec: R01.2 (state the coverage gap), R01.3 (language apart from jurisdiction; matter storage belongs to `matters-and-memory`), R19 (live adapter, assigned to `legal-research`), R03.4; audit 1 A5 (Coverage); old tasks 1.3, 2.4, 5.1_
### Requirement 16: Coverage and entry in the app
**User Story:** As a client, I want to see what is covered before I type anything sensitive, so that I can decide what to share.
#### Acceptance Criteria
1. WHEN a signed-in client opens the app, THE Recourse_Platform SHALL request coverage and show a collapsed "Coverage" block in the sidebar. Its summary shall list the jurisdictions, or say "No reviewed jurisdiction yet" WHEN there are none. Opening it shall show the note.
2. IF the coverage request fails, THEN THE Recourse_Platform SHALL tell the client that coverage is unavailable, and SHALL NOT show an empty block or a missing one.
3. WHEN coverage is `blocked`, THE Recourse_Platform SHALL show that legal answers are unavailable and why, in plain words.
4. WHEN a matter's jurisdiction is not in the coverage, THE Recourse_Platform SHALL say so on that matter, SHALL offer preparation and lawyer discovery, and SHALL NOT give a legal answer.
5. WHEN a visitor who is not signed in opens the app, THE Recourse_Platform SHALL give guidance on what the service does, a way to find a lawyer, and a way to start professional onboarding. What exactly is shown is Open question 1.
6. THE Recourse_Platform SHALL start every chat in English and SHALL store the conversation language apart from the jurisdiction. P0 is English only.
_Traces to old spec: R01.1 (visitor entry; Open question 1), R01.2, R01.3; old tasks 2.4_
### Requirement 17: App shell
**User Story:** As a client, I want one place for my chats, my agent and my lawyer search, so that I can pick up where I left off.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give every account one navigation with: New chat, the user's chats, Find a lawyer, the agent's presence, the coverage note and a theme toggle. A professional account also sees its practice entries.
2. WHEN the app loads, THE Recourse_Platform SHALL fetch the personal agent, coverage and the user's matters, newest first, and SHALL show a loading state for the chat list until it arrives.
3. WHEN the client opens a chat, THE Recourse_Platform SHALL load the matter summary and timeline, and the documents, and SHALL clear the contact flow, local notes and pending uploads of the previous chat.
4. WHEN the client chooses New chat, THE Recourse_Platform SHALL show an empty conversation and SHALL create no matter until the first message or document.
5. WHEN there is no open matter, THE Recourse_Platform SHALL show a home screen with a heading, the composer, and example prompts that only fill the box and send nothing.
6. WHEN a matter is open, THE Recourse_Platform SHALL show its title, its jurisdiction or "Jurisdiction not confirmed yet", the document count, a Refresh control and a Matter facts control with the count of candidate facts to review.
7. WHEN the client switches matter, THE Recourse_Platform SHALL ignore any late answer that belongs to the matter left.
8. THE Recourse_Platform SHALL keep chat, practice and directory as separate views. The practice view belongs to the professional specs and the directory to `consent-and-agent-network`.
9. THE Recourse_Platform SHALL show the signed-in app only once a real session exists, and SHALL send the session token with every API call.
_Traces to old spec: R09.3 (return in a new session), R01.1 (entry), R02 (private summary, assigned to `matters-and-memory`); audit 1 A8; old tasks 2.4_
### Requirement 18: Composer and sending
**User Story:** As a client, I want to write and send a message the way I do in any chat, so that I do not have to learn the app.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL send the message WHEN the client presses Enter, SHALL start a new line on Shift+Enter, and SHALL NOT send while an input method is composing text.
2. THE Recourse_Platform SHALL disable Send while the box is blank or the composer is disabled.
3. WHEN the client sends the first message in a new chat, THE Recourse_Platform SHALL create the matter and then post the message to it.
4. THE Recourse_Platform SHALL choose one random client request id for each pair of matter and message text, and SHALL reuse it on a retry of the same pair until a call succeeds, so that a lost answer does not create a second request.
5. WHEN a send call returns or is lost, THE Recourse_Platform SHALL ask the server for the matter's requests, so that an accepted request is found even if its answer was lost.
6. IF sending fails, THEN THE Recourse_Platform SHALL put the text back in the box and show the error as a notification.
7. WHILE a response is pending or a send is in progress, THE Recourse_Platform SHALL disable the composer.
8. THE Recourse_Platform SHALL stop the client typing more than 10,000 characters, or say why a longer message was refused.
9. THE Recourse_Platform SHALL offer an attach button that passes the chosen files to the document upload, and SHALL start the matter if none exists. Upload and reading belong to `private-documents`.
10. THE Recourse_Platform SHALL show under the box that the agent can make mistakes and that important points should be checked.
_Traces to old spec: R12.3 (a retry does not duplicate), R09.2; audit 1 A5 (frontend), A8; old tasks 2.4_
### Requirement 19: Pending response in the app
**User Story:** As a client, I want to see that my message is being worked on and to stop it if I change my mind, so that I stay in control.
#### Acceptance Criteria
1. WHEN a chat is opened, THE Recourse_Platform SHALL fetch its requests, so that work started earlier, or in another session, appears as pending.
2. WHILE any request is `queued` or `running`, THE Recourse_Platform SHALL fetch the matter's requests every 1.5 seconds. WHEN none is, THE Recourse_Platform SHALL stop polling and refresh the matter summary and timeline once.
3. WHILE a response is `queued`, THE Recourse_Platform SHALL say the message is saved and waiting, and that the client can leave and return. WHILE it is `running`, THE Recourse_Platform SHALL say the agent is preparing a response. WHILE it is `paused`, THE Recourse_Platform SHALL say it is paused.
4. THE Recourse_Platform SHALL offer Pause (or Resume, when paused) and Cancel on a pending response, and SHALL refresh after each.
5. WHEN the client leaves the chat or closes the page, THE Recourse_Platform SHALL stop polling and SHALL NOT cancel the work.
6. WHEN the latest request has failed, THE Recourse_Platform SHALL tell the client that it could not be completed, that the message is saved, and what the reason was, in plain words.
7. WHEN the client cancels a response, THE Recourse_Platform SHALL tell the client that no reply is coming.
8. IF the request list cannot be refreshed, THEN THE Recourse_Platform SHALL say so and offer to check again.
9. THE Recourse_Platform SHALL show the agent's presence as working while a response runs, waiting while it is queued or paused, and ready otherwise, and SHALL show a typing indicator, announced to screen readers, while it prepares.
10. THE Recourse_Platform SHALL NOT call a pending message delivered, booked or engaged.
_Traces to old spec: R12.3 (browser closes, work resumes), R12.5 (the reason is recorded and shown), R12.6 (pause, cancel; semantics in `durable-runtime`); audit 1 A5 (frontend); old tasks 3.3, 7.7_
### Requirement 20: Timeline rendering of the client's own conversation
**User Story:** As a client, I want my words and my agent's replies to read clearly and to be labelled for what they are, so that I know what each one is worth.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL show a `user` turn as the client's message labelled "You" with its time, and an `agent` turn with the agent's avatar, the agent's display name and its time.
2. THE Recourse_Platform SHALL render an agent turn as safe Markdown: no HTML, no scripts, no remote images, and links that send no referrer and give the page no opener.
3. THE Recourse_Platform SHALL show a day separator WHEN the day changes, and SHALL scroll to the newest item when items are added.
4. THE Recourse_Platform SHALL show a guarded reply with its stored redirect text.
5. THE Recourse_Platform SHALL label every ordinary agent reply as preparation help that is not legal authority. What the label says is Open question 4.
6. THE Recourse_Platform SHALL show local notes (such as "You added a document") as `system` items that are not stored, and SHALL clear them WHEN the matter changes.
7. THE Recourse_Platform SHALL show a research reply (`legal_assessment`) as an agent turn. How its sources are shown belongs to `legal-research`.
8. THE Recourse_Platform SHALL render the event kinds of `consent-and-agent-network` as that spec says.
_Traces to old spec: R03 (the "not legal authority" label; sourced explanation to `legal-research`), R09.2, R10.3 (attribution; consent spec); steering trust-and-implementation.md (identify as AI); audit 1 A8, point 15; old tasks 7.7_
### Requirement 21: Agent presence and identification
**User Story:** As a client, I want to know I am talking to an AI agent that works for me, so that I judge its replies correctly.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL show the Personal_Agent's name and a presence state in the sidebar, with the words "Your personal legal agent".
2. THE Recourse_Platform SHALL map task states to presence as follows: running is working; queued and scheduled are thinking; waiting for the user needs your decision; waiting for an agent or a lawyer is waiting; paused, cancelled, expired and failed are idle; succeeded is done.
3. THE Recourse_Platform SHALL tell the client that the personal agent is an AI. Where and how is Open question 4.
_Traces to old spec: R09.1 (stable identity shown to the user), R10.3 (AI identification, for professional agents in `consent-and-agent-network`); steering trust-and-implementation.md; old tasks 7.7_
### Requirement 22: Phone layout and accessibility behaviours
**User Story:** As a client on a phone or with a keyboard or screen reader, I want the same journey to work, so that I am not locked out of my own matter.
#### Acceptance Criteria
1. WHILE the screen is 860 pixels wide or less, THE Recourse_Platform SHALL show a top bar with a menu button and a New chat button, and SHALL open the navigation as a drawer.
2. WHILE the drawer is open, THE Recourse_Platform SHALL treat it as a modal dialog: move focus into it, keep Tab inside it, close it on Escape, and return focus to the opener.
3. WHILE the facts sheet is open on a narrow screen, THE Recourse_Platform SHALL keep focus inside it and return focus on close.
4. THE Recourse_Platform SHALL give every interactive element a visible focus ring.
5. THE Recourse_Platform SHALL announce the pending response, request-status errors and notifications through live regions.
6. THE Recourse_Platform SHALL keep these checks in an automated browser test: an axe-core WCAG 2.1 AA scan of the main screens in light and dark themes, on desktop and phone.
7. THE Recourse_Platform SHALL NOT claim WCAG conformance from the automated scan. Conformance needs manual testing with assistive technology and expert review.
8. THE Recourse_Platform SHALL hand the design tokens, contrast rules, motion rules and the screenshot policy in `docs/design-system.md` to the roadmap as steering. They are not requirements of this feature.
_Traces to old spec: old task 10.2 (mobile, keyboard, screen-reader journey review; assigned to `roadmap` as a handoff, the concrete behaviours above stay here); steering package-integrity.md; docs/design-system.md_
### Requirement 23: Views of the agent and its work
**User Story:** As a client, I want to see my agent, what it is doing and what it remembers, so that I can trust and control it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give the client a place to see their personal agent: its name, status and the work it is doing across all matters.
2. THE Recourse_Platform SHALL show for each active piece of work its matter, its state, and controls to pause, resume or cancel it.
3. THE Recourse_Platform SHALL show remembered facts in the facts panel. That view belongs to `matters-and-memory`.
4. THE Recourse_Platform SHALL show network activity and approvals on the matter, as `consent-and-agent-network` says.
5. WHERE a view has no owner yet, THE Recourse_Platform SHALL not claim to have it. Which views P0 needs is Open question 5.
_Traces to old spec: old task 7.7 (My agent, Active work, Memory, Network activity, Approvals views); R09.3, R11.6 (inspect and control remembered facts; `matters-and-memory`)_
### Requirement 24: Client in-app notification surface
**User Story:** As a client, I want safe notices about work that needs attention or changes state, so that I can return to the right matter without private content appearing outside the matter.
#### Acceptance Criteria
1. WHEN an authenticated Client opens the App shell, THE Recourse_Platform SHALL list only the Client's In-app notifications returned by `operations` Requirement 35.
2. THE Recourse_Platform SHALL show an unread count and a newest-first notification list containing only the notification type, safe state or action text, and creation time.
3. THE Recourse_Platform SHALL NOT show a client name, party name, Matter narrative, Fact value, document name, quote, draft or package content in an In-app notification.
4. WHEN notifications share one stable deduplication key, THE Recourse_Platform SHALL show at most one notification for that key.
5. WHEN the Client marks an In-app notification as read, THE Recourse_Platform SHALL use the `operations` read route and update the unread count from the authorised server response.
6. WHEN the Client opens an In-app notification, THE Recourse_Platform SHALL navigate through authenticated application state to the owning Matter or task by opaque identifier.
7. THE Recourse_Platform SHALL NOT put notification content, a private narrative, a party name, a document name, a quote or a Fact value in a URL, query string, browser title or client log.
8. IF current authorisation no longer permits the Client to read the protected Matter or task, THEN THE Recourse_Platform SHALL remove the In-app notification from the displayed list and SHALL NOT reveal that the protected object exists.
9. THE Recourse_Platform SHALL treat an In-app notification only as a state or action notice and SHALL NOT treat an In-app notification as consent, authority, approval, delivery, engagement or a completed action.
10. THE Recourse_Platform SHALL leave notification storage, event creation, authorisation, deduplication and API ownership to `operations` Requirement 35.
11. THE Recourse_Platform SHALL own only the client display and authenticated navigation specified in this requirement.
_Traces to old spec: R24.2, R24.4 (safe progress notices), R08.4 (implemented capability shown honestly); old task 10.11 (notification smoke evidence); current personal-agent task 8.3; `operations` Requirement 35_
## Open questions
Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.
1. **Guidance for a visitor who is not signed in.** Requirement 16.5 follows old R01.1. Options: (a) a public page before sign-in with what the service does, the coverage note, a read-only lawyer directory and a "For lawyers and firms" entry; (b) keep sign-in only and change old R01.1 to "after sign-in"; (c) a minimal public page with the coverage note and sign-in. Today: `AuthGate` shows only the Clerk sign-in card and one line ("One account for everyone…"). `GET /v1/coverage` is public but the app never calls it before sign-in. The registry and matches need a sign-in.
2. **How the client starts a sourced research check.** Owned by `legal-research` Open question 1 and task 1.2; answer it there. This spec's part is task 3.1 (the guard text must not promise a check the app cannot start). Original options for reference: (a) a "Run a sourced check" button on the matter that calls `POST /v1/matters/{id}/research`, with the question and the date the client confirms; (b) the personal agent proposes the check in chat and the client accepts it with one tap; (c) until (a) or (b) exists, change `GUARDED_TEXT` so it does not promise the check. Recommended: (c) now, then (a). Today the guard text says "I can run a sourced research check", the backend has the research endpoints, and the app has no call to them. The research endpoints and plan rules belong to `legal-research`.
3. **What the client sees when a response fails or is cancelled.** This question also owns the one mapping from reason code to plain words that `consent-and-agent-network` (tasks 5.1, 5.2), `usage-budgets` (Open questions 6 and 11) and `professional-agent-runtime` (Open questions 4 and 9) use: they write events with a reason code and take their wording from this answer. Requirements 9.7 and 19.6 and 19.7. Options: (a) show `reason` as the server wrote it; (b) map reason codes to plain sentences in the app and show a generic line for unknown ones; (c) write a timeline event for a failed or cancelled request. Recommended: (b), plus (c) if the client should still see it after a reload. Today: a failed latest request shows "The response could not be completed. Your message is saved; you can send a new message." The reason is ignored. A cancelled request shows nothing. `reason` is the raw job error, for example "Facts or context changed; send a new message" or an exception message.
4. **Labelling the personal agent's replies, and saying it is an AI.** Requirements 20.5 and 21.3. Options: (a) a label on each agent turn built from `data.is_legal_authority` and `data.guarded`, for example "Preparation help, not legal advice"; (b) one fixed notice above the composer; (c) keep the composer hint only. Today the hint under the box says "Your agent can make mistakes". No turn is labelled and nothing says the agent is an AI. `is_legal_authority` appears in the timeline data and the request view, and the app ignores it.
5. **Which agent views P0 needs.** Requirement 23. Options: (a) a "My agent" page with identity and the list of active work (pending responses and tasks), using `GET /v1/agent-tasks`; Memory stays in the facts panel, Network activity and Approvals stay on the matter; (b) only the per-chat pending status that exists; (c) the five views of old task 7.7 as separate pages. Today: no named view exists. `GET /v1/agent-tasks` exists and the app does not call it.
6. **Timeline size and order.** Requirements 13.4 and 13.10. Options for order: (a) keep `(created_at, seq)`; (b) order by `seq` only. `created_at` is set by the application instance that writes the turn, while `seq` is taken under the matter lock, so clocks that differ between the API and the worker could put a later turn first. Options for size: (a) return everything; (b) return the latest page and let the app load older ones. Today: `(created_at, seq)` and the whole timeline.
7. **Dispatch state words for a chat message.** Requirement 5.2 and 5.3. Options: (a) map the POST answer to the four network values and keep three words for later reads (`dispatched`, `pending_retry`, `not_dispatched`); (b) one shared mapping for both, with `not_dispatched` added to the network list; (c) keep today's raw words. Today `POST /v1/inquiries/{id}/messages` returns the raw outcome of `dispatch_job` (`dispatched`, `duplicate`, `already_dispatched`, `not_needed`, `not_configured`, `failed`). Later reads return `dispatched`, `pending_retry` or `not_dispatched`. The app does not read the field.
8. **Unsupported jurisdiction on a matter.** Requirement 16.4. Options: (a) compare the matter's confirmed jurisdiction with the coverage list and show a notice on the matter; (b) show the global coverage note only; (c) decide per request at the research step and say it in the reply. Today: (b). Whether "covered" means "approved for advice" is a separate decision (Requirement 15.7).
9. **Closed list of timeline kinds.** Requirement 14. Options: (a) a closed list in code with a test that fails on an unlisted kind; (b) keep the list in the design only; (c) keep it open. Today `add_turn` accepts any kind, and `processor._record_outcome_turn` passes unknown outcomes through as kinds. The app shows any kind it does not know as "<name>: <kind>."
10. **Direct client chat with a professional agent. Decided 2026-11-12.** Direct chat remains P0 and is owned by `consent-and-agent-network` Requirement 26, with the Gate applied by `screening-and-consultation` Requirement 23. This feature adds no second authority path.
11. **Matter topic.** Owned by `matters-and-memory` Open question 5 and task 5.4; answer it there. The personal agent prompt asks for the jurisdiction only, and would change only if that answer asks it to collect the topic.
