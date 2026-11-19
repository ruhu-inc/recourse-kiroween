# Requirements Document

## Introduction

This feature covers the whole path from a client choosing a lawyer to a delivered request and the answer the client sees. It is the client side of the agent network.

The path has five stages:

1. **Choose.** The client searches or browses verified lawyer and firm agents, or looks one up by `@handle`.
2. **Consent.** The client's personal agent builds a disclosure preview. The client reviews exactly what would be shared and confirms it. The platform turns the confirmed preview into a mandate and a coordination task.
3. **Send.** For each recipient the client's Personal_Agent opens a thread and sends a typed message under a mandate, or the client opens a direct professional thread under the immutable Direct-chat grant of Requirement 26. The server checks the exact authority and screening state before each protected step.
4. **Process.** A worker handles the request (see the handoffs below).
5. **See the result.** The client reads the outcome on the matter timeline and in the job status.

The users are:

- The **client**, who is signed in and has a matter with a confirmed jurisdiction.
- The client's **personal agent**, which acts only under a mandate the client granted.

The feature ends when the client has seen an outcome. It starts when the client opens the lawyer picker or the Find a lawyer page.

This feature hands off to other specs. It references them and does not specify them:

- `professional-presence`: profiles, verification, publication and handles. This feature only reads the registry and resolves a handle.
- `usage-budgets`: message, token, cost and model-call accounting. This feature only carries the limits the client confirmed.
- `durable-runtime`: durable tasks, leases, fencing, the worker service and task pause, resume and cancel.
- `professional-agent-runtime`: how a professional agent decides, releases, reviews and takes over a reply.
- `matters-and-memory`: matters, facts and fact correction. This feature reacts to a correction by requiring renewed consent.
- `screening-and-consultation`: conflict screening and separate substantive consent (its Requirements 1 to 13), and the consultation request that follows (its Requirements 14 to 19). Its Open question 1 asks whether the active mandate is the substantive consent.

Legal agents (R29 to R38) are post-P0. They do not appear in this feature.

Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust and product rules, the requirement states the rule and the gap is listed there.

## Glossary

- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Client**: A signed-in person who owns a matter and a personal agent.
- **Personal_Agent**: The client's own agent (`agent_type` `personal`). It is the only sender of client requests.
- **Professional_Agent**: A published agent of type `lawyer` or `firm` that is owned by a lawyer or firm.
- **Registry**: The set of Professional_Agents that have a published configuration and a currently verified profile.
- **Handle**: The unique `@name` of a Professional_Agent. Handles belong to `professional-presence`.
- **Match**: A Registry entry returned by `GET /v1/lawyer-matches` together with the plain-language reasons it was suggested.
- **Matter**: The client's inquiry. It has a jurisdiction, a topic, confirmed facts and a timeline.
- **Confirmed fact**: A fact in state `confirmed`. Only confirmed facts can be shared.
- **Disclosure preview** (**Preview**): The exact package the client must confirm before a mandate exists. It lists recipients, jurisdiction, the question, the shared facts with their current values, the message types and the limits. It is stored in `mandate_previews`.
- **Preview hash**: The SHA-256 of the canonical JSON of the package. A grant must present it.
- **Mandate**: The client's bounded authority for the Personal_Agent. It is stored in `agent_mandates` and equals the confirmed preview.
- **Bound question**: The exact question text confirmed in the preview. A send must carry exactly this text.
- **Shareable fact keys**: The fact keys named in the mandate. Everything else is excluded.
- **Coordination task**: The one root durable task created for each mandate. It carries the mandate's limits.
- **Thread**: A correlated conversation between two agents (`network_threads`), tied to one matter.
- **Typed message**: An `agent_messages` row with a `message_type`, a `client_message_id`, a payload hash and a sender resolved by the server.
- **Inbox receipt**: The `agent_inbox_receipts` row for a message. Its status is `received`, `archived_late` or `held_for_resume`.
- **Control message**: A `cancel` message. It needs no mandate.
- **Job**: The `processing_jobs` row a worker runs for one professional request.
- **Dispatch state**: Whether the worker wake for a committed job was sent: `dispatched`, `pending_retry`, `not_configured` or `not_needed`.
- **Immediately accepted send**: A send for which the exact screening-and-consent Gate permits immediate creation of Recipient-owned message, receipt and job records.
- **Held send intent**: An opaque, sender-owned record of a send that awaits the exact screening-and-consent Gate. The Held send intent carries the Original intent identity and no sensitive payload.
- **Original intent identity**: The stable Thread and `client_message_id` pair assigned before the first send attempt and reused by hold, release and retry.
- **Sender-side quarantine**: Owner-scoped storage under the sender principal for the sensitive payload of a Held send intent.
- **Re-consent**: A mandate flagged `needs_reconsent`. It cannot send until the client previews and grants again.
- **Timeline event**: A matter timeline entry with role `event` and a kind such as `mandate_granted` or `request_sent`.
- **Outcome**: What the professional side did with a request: `answered`, `review_opened`, `held_for_human`, `prepared_private`, `declined`, `human_answered` or `failed`.

## Requirements

### Requirement 1: Recipient registry

**User Story:** As a client, I want to see only verified and published lawyer and firm agents, so that I only contact agents the platform vouches for.

#### Acceptance Criteria

1. WHEN a signed-in user calls `GET /v1/agent-registry`, THE Recourse_Platform SHALL return each Professional_Agent that has a published configuration and a currently verified profile.
2. THE Recourse_Platform SHALL limit Registry entries to agents of type `lawyer` or `firm`.
3. THE Recourse_Platform SHALL return, for each entry: agent id, display name, profile id, owner display name, jurisdictions, practice areas, agent type, `verified` set to true, and the active handle if one exists.
4. IF a profile's verification is no longer current, THEN THE Recourse_Platform SHALL omit its agent from the Registry.
5. THE Recourse_Platform SHALL name the owner by organisation name, person name or profile name, and SHALL NOT expose an account identifier.
6. THE Recourse_Platform SHALL NOT present fee or availability values for an entry, because none are recorded.
7. IF a request carries no valid sign-in, THEN THE Recourse_Platform SHALL refuse it.

_Traces to old spec: R04.2, R04.4 (removal from the Registry only; the intake pause belongs to `professional-presence`); old tasks 6.1_

### Requirement 2: Lawyer matching for a matter

**User Story:** As a client, I want suggestions ranked by my matter, with the reason for each, so that I can pick the right lawyer without sharing anything yet.

#### Acceptance Criteria

1. WHEN a user calls `GET /v1/lawyer-matches` with `matter_id`, THE Recourse_Platform SHALL rank Registry entries using the matter's jurisdiction, topic and desired outcome, its confirmed facts other than jurisdiction, the last 10 messages the user wrote on it, and the optional `q` text.
2. IF `matter_id` names a matter the caller does not own or that does not exist, THEN THE Recourse_Platform SHALL respond 404.
3. THE Recourse_Platform SHALL rank by deterministic word matching and SHALL NOT call a model.
4. THE Recourse_Platform SHALL rank an entry higher WHEN its jurisdictions match the matter's jurisdiction, WHEN its practice areas match words from the matter or the search, or WHEN its name or owner name matches the search.
5. THE Recourse_Platform SHALL order matches best score first and break ties by display name.
6. THE Recourse_Platform SHALL attach plain-language reasons to every match.
7. WHEN the matter or the search supplies something to match on and an entry matches none of it, THE Recourse_Platform SHALL omit that entry.
8. WHEN the request supplies no jurisdiction and no words to match, THE Recourse_Platform SHALL list every Registry entry alphabetically by display name.
9. THE Recourse_Platform SHALL return at most 20 matches.
10. THE Recourse_Platform SHALL count an agent's handle words as part of its name when matching.
11. THE Recourse_Platform SHALL NOT disclose any matter content to any Professional_Agent while matching.
12. THE Recourse_Platform SHALL return the matter id, topic and jurisdiction and the query it used, so the app can say what the suggestions are based on.

_Traces to old spec: R04.1 (jurisdiction and practice area; the language part is Open question 9), R04.2; docs/14 section 13; old tasks 6.1_

### Requirement 3: No-match result

**User Story:** As a client, I want to be told plainly when nobody matches, so that I am not steered to a lawyer the platform has no reason to suggest.

#### Acceptance Criteria

1. WHEN the matter or the search supplies something to match on and no Registry entry matches, THE Recourse_Platform SHALL return an empty match list.
2. THE Recourse_Platform SHALL NOT return unmatched agents as suggestions.
3. WHEN the match list is empty, THE Recourse_Platform SHALL show the client that nothing matched and SHALL NOT present any agent as a recommendation.
4. WHEN the Registry itself is empty, THE Recourse_Platform SHALL show that no verified professional agents are published yet.

_Traces to old spec: R04.3; steering product.md ("do not invent … a recommendation"); old tasks 6.1_

### Requirement 4: Lookup by `@handle`

**User Story:** As a client, I want to type a lawyer's `@handle` and get exactly that agent, so that I can reach the one I was told about.

#### Acceptance Criteria

1. WHEN `q`, after trimming, starts with `@`, THE Recourse_Platform SHALL first resolve it as an exact handle, ignoring case and one leading `@`.
2. IF the handle names an agent that is in the Registry, THEN THE Recourse_Platform SHALL return exactly that agent as the only match, with the reason "Handle @name".
3. IF the handle is a previous handle that was renamed, THEN THE Recourse_Platform SHALL return the agent under its current handle, with the reason "@old is now @new".
4. IF the handle is unknown, released, reserved, another user's draft, or belongs to an agent that is not in the Registry, THEN THE Recourse_Platform SHALL treat it the same way for all of these cases and SHALL NOT reveal which one applies.
5. WHEN no exact handle match is returned, THE Recourse_Platform SHALL treat `q` as ordinary search text under Requirements 2 and 3.
6. THE Recourse_Platform SHALL require a signed-in user for handle lookup.

_Traces to old spec: none in the old R-numbers; docs/14 sections 5 and 13_

### Requirement 5: Choosing recipients in the app

**User Story:** As a client, I want to pick one or more lawyers from suggestions on my own matter, so that I decide who is asked.

#### Acceptance Criteria

1. THE Recourse_Platform SHALL offer "Contact a lawyer" on a matter only WHEN the matter has a confirmed jurisdiction.
2. WHEN a matter has no confirmed jurisdiction, THE Recourse_Platform SHALL show the jurisdiction confirmation instead of the contact option.
3. WHEN the client opens the picker, THE Recourse_Platform SHALL request matches for that matter and list them best first.
4. THE Recourse_Platform SHALL show, for each listed agent: display name, handle, a verified badge, "AI agent for <owner>", jurisdictions and the reasons.
5. THE Recourse_Platform SHALL let the client select one or more agents and SHALL disable "Review what you'll share" while none is selected.
6. WHEN the client chooses "Ask about this matter" on the Find a lawyer page, THE Recourse_Platform SHALL open that matter and select that agent in the picker if it is still listed.
7. WHEN the client chooses "Ask about a new matter", THE Recourse_Platform SHALL start a new chat and open the picker with that agent selected once the matter has a jurisdiction.
8. THE Recourse_Platform SHALL let the client choose which matter, or none, the Find a lawyer suggestions are based on, and SHALL default to the open matter or the most recent one.
9. THE Recourse_Platform SHALL state on the Find a lawyer page that searching shares nothing and that sharing needs the client's approval.
10. THE Recourse_Platform SHALL NOT create a preview, a mandate, a thread or a message when the client only selects recipients.

_Traces to old spec: R06.1 (recipient shown before delivery), R04.2 (verification shown); old tasks 2.4, 8.1_

### Requirement 6: Disclosure preview contents and refusals

**User Story:** As a client, I want to see exactly what would be shared and with whom before anything is granted, so that I consent to the real thing.

#### Acceptance Criteria

1. WHEN a user calls `POST /v1/mandates/preview`, THE Recourse_Platform SHALL build the package from live state: grantee agent, matter, goal, question, message types, recipients, jurisdiction, shared facts and limits.
2. THE Recourse_Platform SHALL describe each recipient by agent id, display name, agent type, owner display name, verified flag, jurisdictions, practice areas and handle.
3. THE Recourse_Platform SHALL take the jurisdiction from the matter and SHALL NOT accept it from the request.
4. THE Recourse_Platform SHALL resolve each shared fact to its current confirmed value on the server.
5. WHEN no fact keys are requested, THE Recourse_Platform SHALL build a package with no shared facts.
6. WHEN token, cost or model-call limits are omitted, THE Recourse_Platform SHALL apply the configured defaults and include them in the package.
7. IF the grantee agent is not owned by the caller or the matter is not owned by the caller, THEN THE Recourse_Platform SHALL respond 404.
8. IF there is no recipient, THEN THE Recourse_Platform SHALL respond 422 `disclosure_invalid`.
9. IF there is no message type, THEN THE Recourse_Platform SHALL respond 422 `disclosure_invalid`.
10. IF the question is empty after trimming, THEN THE Recourse_Platform SHALL respond 422 `disclosure_invalid`.
11. IF the matter has no jurisdiction, THEN THE Recourse_Platform SHALL respond 422 `disclosure_invalid`.
12. IF a recipient is not a `lawyer` or `firm` agent, has no published configuration, or is not currently verified, THEN THE Recourse_Platform SHALL respond 422 `disclosure_invalid`.
13. IF a requested fact key is not a currently confirmed fact of the matter, THEN THE Recourse_Platform SHALL respond 422 `disclosure_invalid`, so candidate and superseded facts are never shared.
14. IF a message limit, hop depth, token limit, cost limit or model-call limit is outside its allowed range, THEN THE Recourse_Platform SHALL respond 422 `disclosure_invalid`.
15. THE Recourse_Platform SHALL NOT create a mandate, a thread or a message when building a preview.
16. IF a message type is not one a personal agent may send (Requirement 13.3), THEN THE Recourse_Platform SHALL respond 422 `disclosure_invalid`, so that no mandate names a type that no send can use.

_Traces to old spec: R06.1, R13.1 (named recipients, purpose, permitted facts, limits), R02.1; docs/08 section 5; old tasks 7.1, 8.1_

### Requirement 7: Preview hash, persistence and reuse

**User Story:** As a client, I want the grant to be bound to the exact package I saw, so that nothing changes between my review and my approval.

#### Acceptance Criteria

1. THE Recourse_Platform SHALL compute the Preview hash as the SHA-256 of the canonical JSON of: grantee agent, matter, goal, question, sorted message types, recipients with their verified flag, jurisdiction, fact key and value pairs, the message, hop, token and cost limits, and the model-call limit.
2. WHEN any hashed element changes, THE Recourse_Platform SHALL produce a different Preview hash.
3. THE Recourse_Platform SHALL store each Preview in state `open` with the exact scope it describes.
4. WHEN a user previews a package whose hash equals one of their open previews, THE Recourse_Platform SHALL reuse that preview and SHALL NOT create a second row.
5. THE Recourse_Platform SHALL allow at most one open preview for each user and hash, including when requests arrive at the same time.
6. WHEN a confirmed fact is corrected, THE Recourse_Platform SHALL mark the matter's open previews whose fact keys include that key as `stale`, in the same transaction as the correction.
7. WHEN the matter's jurisdiction or topic changes, THE Recourse_Platform SHALL mark all open previews of the matter as `stale`, in the same transaction.
8. WHEN a package is previewed again after its earlier preview was consumed or became stale, THE Recourse_Platform SHALL create a new open preview.

_Traces to old spec: R06.1, R06.2, R02.3; design invariant 5; old tasks 8.1_

### Requirement 8: Mandate grant from a preview

**User Story:** As a client, I want my approval to create exactly the authority I reviewed and nothing more, so that my agent cannot act beyond it.

#### Acceptance Criteria

1. WHEN a user calls `POST /v1/mandates` with a `preview_hash`, THE Recourse_Platform SHALL grant only from an open preview of that user with that hash.
2. THE Recourse_Platform SHALL copy recipients, message types, shareable fact keys, question and limits from the stored preview, and SHALL NOT take scope from the request body.
3. THE Recourse_Platform SHALL lock the matter, then the preview, then rebuild the package from live state and compare its hash with the preview's hash.
4. IF no open preview of the caller matches the hash (unknown, consumed, stale or another user's), THEN THE Recourse_Platform SHALL respond 409 `stale_preview` and create nothing.
5. IF the rebuilt hash differs (a fact value changed, a recipient changed, lost verification or was unpublished, or the jurisdiction changed), THEN THE Recourse_Platform SHALL respond 409 `stale_preview` and create nothing.
6. IF the rebuild fails validation (for example a fact is no longer confirmed), THEN THE Recourse_Platform SHALL respond 409 `stale_preview` and create nothing.
7. IF the stored preview has no explicit model-call limit, THEN THE Recourse_Platform SHALL respond 409 `stale_preview`.
8. WHEN a mandate is granted, THE Recourse_Platform SHALL create exactly one coordination task for it with the mandate's limits and mark the preview `consumed`, in the same transaction.
9. WHEN two grants for the same preview run at the same time, THE Recourse_Platform SHALL create at most one mandate and one coordination task.
10. WHEN a mandate is granted, THE Recourse_Platform SHALL respond 201 with the mandate id, goal, state `active`, allowed recipients, allowed message types, shareable fact keys and message limit.
11. WHEN a mandate is granted, THE Recourse_Platform SHALL append a `mandate_granted` event to the matter timeline holding the recipient ids, shareable fact keys and the question.
12. THE Recourse_Platform SHALL commit the grant and its `mandate_granted` event together.
13. THE Recourse_Platform SHALL NOT let a mandate disclose into a matter other than the one it was granted for.

_Traces to old spec: R06.1, R06.2, R13.1, R13.4 (no enlargement); design invariant 5; old tasks 7.1, 8.1, 8.2, 8.5_

### Requirement 9: Mandate limits and lifetime

**User Story:** As a client, I want my agent's authority to be limited in count, cost and time, so that it ends without me having to remember it.

#### Acceptance Criteria

1. THE Recourse_Platform SHALL give a mandate the message limit and hop depth of its preview, which default to 6 messages and 0 hops when the request omits them.
2. THE Recourse_Platform SHALL give a mandate and its coordination task the token, cost and model-call limits of the preview, and SHALL refuse any task allowance larger than the mandate's.
3. WHILE a mandate's messages used equal its message limit, THE Recourse_Platform SHALL refuse further sends under it with 403 `mandate_violation`.
4. THE Recourse_Platform SHALL reserve each message against the mandate with one guarded update in the same transaction that stores the message.
5. WHEN a mandate names several recipients, THE Recourse_Platform SHALL count messages to all of them against the same message limit.
6. WHEN a mandate is granted, THE Recourse_Platform SHALL set a lifetime that ends the mandate, and SHALL show it in the preview.
7. WHILE a mandate's `expires_at` date is earlier than today, THE Recourse_Platform SHALL refuse sends, task wakes and task resumes under it.
8. WHILE the coordination task's deadline has passed, THE Recourse_Platform SHALL refuse sends under it with 409 `task_limit` and stop the task.
9. THE Recourse_Platform SHALL NOT extend, renew or reactivate a mandate. New authority needs a new preview and a new grant.

_Traces to old spec: R13.1 (lifetime and cost limits), R13.4, R10.5 (message limit stops and explains), R12.5 (budget end, referenced only); docs/06 "Runtime budgets and mandate defaults"; old tasks 7.1, 8.2_

### Requirement 10: Revocation

**User Story:** As a client, I want to withdraw my agent's authority at any time, so that no further disclosure or work happens under it.

#### Acceptance Criteria

1. WHEN the grantor calls `POST /v1/mandates/{id}/revoke`, THE Recourse_Platform SHALL set the mandate's state to `revoked` and respond 200 with the mandate.
2. IF the mandate does not exist or belongs to another user, THEN THE Recourse_Platform SHALL respond 404.
3. WHEN a mandate that is already revoked is revoked again, THE Recourse_Platform SHALL respond 200 and leave it revoked.
4. WHILE a mandate is revoked, THE Recourse_Platform SHALL refuse sends under it with 403 `mandate_violation`.
5. WHILE a mandate is revoked, THE Recourse_Platform SHALL stop each queued or waiting job under it before any reply is produced or any further model call is made, and SHALL report that job as `failed` with the reason.
6. THE Recourse_Platform SHALL NOT make a revoked mandate active again.
7. WHEN a mandate is revoked, THE Recourse_Platform SHALL leave the client able to pause, resume and cancel the tasks under it, because task control does not depend on mandate state.
8. WHEN a mandate is revoked, THE Recourse_Platform SHALL record a timeline event so the client sees it on reload.

_Traces to old spec: R12.6 (stale or revoked authority suppresses dispatch; execution is in `durable-runtime`), R13; steering trust-and-implementation ("Stop pending work when authority is revoked"); docs/08 sections 7 and 8; old tasks 8.2_

### Requirement 11: Re-consent after a change

**User Story:** As a client, I want my agent to stop and ask again when a fact I approved sharing has changed, so that an old value is never sent under my earlier approval.

#### Acceptance Criteria

1. WHEN a confirmed fact is corrected, THE Recourse_Platform SHALL set `needs_reconsent` on each active mandate of that matter that lists the fact's key and has messages left, in the same transaction as the correction.
2. WHEN the matter's jurisdiction or topic changes, THE Recourse_Platform SHALL set `needs_reconsent` on each active mandate of that matter that has messages left, in the same transaction.
3. WHEN a mandate has used all its messages, THE Recourse_Platform SHALL leave it unchanged on a correction.
4. WHILE a mandate has `needs_reconsent`, THE Recourse_Platform SHALL refuse sends under it with 403 `mandate_violation`, and SHALL refuse task wakes and task resumes under it.
5. THE Recourse_Platform SHALL NOT clear `needs_reconsent`. Renewed consent is a new preview and a new grant.
6. WHEN a send and a correction overlap, THE Recourse_Platform SHALL serialise them so that a send that committed first keeps the value it sent, and every later send is refused.
7. WHEN a mandate needs re-consent, THE Recourse_Platform SHALL tell the client which request is blocked and offer to review it again.

_Traces to old spec: R06.2 (changed package needs renewed approval), R11.3 (dependent invalidation), R02.3; old tasks 4.5, 8.2_

### Requirement 12: Threads

**User Story:** As a client, I want each lawyer's conversation kept in its own thread on my matter, so that replies and permissions never mix between lawyers.

#### Acceptance Criteria

1. WHEN a user calls `POST /v1/agent-network/threads`, THE Recourse_Platform SHALL require that the caller owns the initiating agent and that it is active, and otherwise respond 404.
2. IF the recipient is unknown, inactive or not a `lawyer` or `firm` agent, THEN THE Recourse_Platform SHALL respond with the same 404 in every case.
3. IF `matter_id` is given and the matter is not the caller's, THEN THE Recourse_Platform SHALL respond 404.
4. WHEN a thread is created, THE Recourse_Platform SHALL respond 201 with the thread id, initiator and recipient, and SHALL send nothing.
5. THE Recourse_Platform SHALL NOT treat opening a thread as authority to disclose anything.
6. WHEN a user calls `GET /v1/agent-network/threads/{id}`, THE Recourse_Platform SHALL return it only if the caller owns one of the two participant agents, and otherwise respond 404.
7. THE Recourse_Platform SHALL list in a thread view each message's id, client message id, sender, recipient, type, purpose and provenance, and SHALL NOT include the message payload.

_Traces to old spec: R10.2 (thread binding), R10.1; docs/08 section 7; old tasks 3.2_

### Requirement 13: Typed messages and the inbox

**User Story:** As a client, I want every message to carry a verified sender, recipient and type, so that nobody can forge a request in my name.

#### Acceptance Criteria

1. WHEN a user calls `POST /v1/agent-network/messages`, THE Recourse_Platform SHALL take the sender from the `acting_agent_id` query parameter and SHALL require that the caller owns that agent and that it is active, and otherwise respond 404.
2. IF the sender is not a participant of the thread, or the recipient is not the other participant, THEN THE Recourse_Platform SHALL respond 404.
3. THE Recourse_Platform SHALL accept from a personal sender only these message types: `capability_query`, `service_query`, `research_request`, `review_request`, `clarification_request` and `proposal`, plus the control type `cancel`.
4. IF a personal sender uses any other message type, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
5. WHEN the thread initiator sends `cancel`, THE Recourse_Platform SHALL accept it without a mandate, store an empty payload and create no job.
6. IF a sender other than the thread initiator sends `cancel` for a task, THEN THE Recourse_Platform SHALL refuse it and leave the task unchanged.
7. THE Recourse_Platform SHALL store with every message its thread, sender, recipient, message type, client message id, task, mandate and a hash of type, purpose and payload.
8. THE Recourse_Platform SHALL create exactly one inbox receipt for each stored message, with status `received`, `archived_late` or `held_for_resume`.
9. WHEN a client request contains facts, files or substantive package content and the exact screening-and-consent Gate is not open, THE Recourse_Platform SHALL follow `screening-and-consultation` Requirement 10: keep the payload under the sender principal and place no confidential payload in a Recipient-owned message or receipt.

_Traces to old spec: R10.1, R10.2 (sender, recipient, purpose, thread, task, message id, mandate), R10.4 (forged); docs/08 sections 3 and 4; old tasks 3.2, 7.2, 7.6_

### Requirement 14: Deduplication and retry

**User Story:** As a client, I want a retried send to be the same request, so that a lost response never produces a second request or a second charge against my limits.

#### Acceptance Criteria

1. THE Recourse_Platform SHALL treat a message as the same message WHEN its thread and `client_message_id` are the same.
2. WHEN the same pair arrives with the same type, purpose and server-built payload, THE Recourse_Platform SHALL return the existing message and job with 202 and SHALL create no second message, receipt or job.
3. WHEN the same pair arrives with different content, THE Recourse_Platform SHALL respond 409 `duplicate_conflict`.
4. WHEN a retry is returned, THE Recourse_Platform SHALL NOT spend message budget a second time.
5. WHEN two identical sends arrive at the same time, THE Recourse_Platform SHALL store exactly one message and return it to both.
6. THE Recourse_Platform SHALL treat the same `client_message_id` in a different thread as a different message.

_Traces to old spec: R10.4, R06.3, R22 (idempotent dispatch, referenced); old tasks 3.2, 8.3, 8.5_

### Requirement 15: Authority for personal-agent messages

**User Story:** As a client, I want the server to check every request against what I approved, so that my agent cannot ask a different question or share a different fact.

#### Acceptance Criteria

1. IF a personal sender's message has no `mandate_id`, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
2. IF the mandate is not in state `active`, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
3. IF the mandate has `needs_reconsent`, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
4. IF the mandate's `expires_at` is earlier than today, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
5. IF the mandate was not granted to the sender, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
6. IF the recipient or the message type is not named in the mandate, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
7. IF the mandate has no bound question, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
8. IF the payload, after trimming, differs from the bound question, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
9. IF the message's purpose differs from the mandate's goal, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
10. IF a disclosed fact key is not among the shareable fact keys, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation` and name the keys.
11. IF the mandate has no matter and any fact key is requested, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
12. IF the purpose or payload text contains, ignoring case, the value of a confirmed fact that is not shareable and the value has at least 3 characters, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation` and name the key.
13. THE Recourse_Platform SHALL build the stored payload on the server as the question plus the shareable facts at their current confirmed values, and SHALL NOT send any value supplied by the caller.
14. IF the thread's matter is not the mandate's matter, THEN THE Recourse_Platform SHALL respond 403 `mandate_violation`.
15. WHEN a message has no `task_id`, THE Recourse_Platform SHALL bind it to the mandate's coordination task.
16. IF the message would exceed the task's lifetime, hop, delegation or message allowance, THEN THE Recourse_Platform SHALL respond 409 `task_limit` or `task_state`, or 429 `message_budget`, and store nothing.

_Traces to old spec: R10.2, R10.5 (recipient scope and message limit stop and explain), R13.3 (new information or authority is not sent without new approval); docs/08 section 5; old tasks 7.1, 7.6_

### Requirement 16: Jurisdiction and category resolved on the server

**User Story:** As a client, I want the jurisdiction and topic of my request to come from my matter, so that nobody can widen the request's scope from the browser.

#### Acceptance Criteria

1. WHEN a message is sent on a thread that has a matter, THE Recourse_Platform SHALL read the jurisdiction and the category from that matter's jurisdiction and topic on the server.
2. THE Recourse_Platform SHALL NOT read a jurisdiction or category from the send request.
3. IF the recipient is a Professional_Agent, the message is not a control message and the resolved jurisdiction is empty, THEN THE Recourse_Platform SHALL respond 422 `jurisdiction_required` and store nothing.
4. THE Recourse_Platform SHALL exempt control messages from the jurisdiction check.
5. THE Recourse_Platform SHALL store the resolved jurisdiction and category on the job for the worker.
6. WHEN the matter has no topic, THE Recourse_Platform SHALL store no category on the job.

_Traces to old spec: R01.3 and R02.3 (jurisdiction is separate from language and changes invalidate; referenced), steering "Separate jurisdiction from language"; old tasks 7.2_

### Requirement 17: Professional senders and professional-to-professional messages

**User Story:** As a client, I want a professional's words to reach me only through the paths that review and attribute them, so that no one can write a reply in a lawyer's name.

#### Acceptance Criteria

1. IF the acting agent is not a personal agent and the request is not an authorised professional referral under criterion 4, THEN THE Recourse_Platform SHALL respond 403 `professional_send_not_allowed` on `POST /v1/agent-network/messages` and store nothing.
2. THE Recourse_Platform SHALL deliver a professional reply to a client only through an approved review, a human reply under conversation control, or the agent's published policy, all specified in `professional-agent-runtime`.
3. THE Recourse_Platform SHALL accept Personal_Agent-mediated client requests to a Professional_Agent only under a mandate, and SHALL accept direct client requests only under Requirement 26.
4. WHEN a professional agent refers a matter to another professional, THE Recourse_Platform SHALL require a separate typed referral path with recipient-specific client authority bound to the exact recipient, purpose, fact keys, files, excerpts, package revision and expiry.
5. THE Recourse_Platform SHALL NOT give a professional access to a client's thread, job or matter through a professional connection.
6. WHEN a referral lacks the exact client authority in criterion 4, THE Recourse_Platform SHALL send nothing and SHALL NOT create recipient-side storage.

_Traces to old spec: R07.4, R09.4 (direct conversation; see Open question 6), R07.3 (a connection grants no client access), R10.1; steering trust-and-implementation ("Professional connections do not confer client access"); old tasks 7.2, 7.3_

### Requirement 18: Accepting a send and reporting dispatch

**User Story:** As a client, I want an honest status after I send, so that I know whether my request is stored, queued or delayed, and never told it was delivered when it was not.

#### Acceptance Criteria

1. WHEN a send is an Immediately accepted send, THE Recourse_Platform SHALL store the message, its receipt and, for a non-control message to a Professional_Agent, its job in one transaction.
2. WHEN an Immediately accepted send is stored, THE Recourse_Platform SHALL respond 202 with message id, job id, job state, task id and dispatch state.
3. AFTER the transaction for an Immediately accepted send commits, THE Recourse_Platform SHALL ask the worker service to wake for the job.
4. IF the wake request for an Immediately accepted send fails, THEN THE Recourse_Platform SHALL keep the committed request and job, report `pending_retry`, and leave the job `queued` for the reconcile sweep.
5. THE Recourse_Platform SHALL report dispatch state `dispatched` when the wake was sent or was already sent, `pending_retry` when it failed, `not_configured` when worker dispatch is not set up, and `not_needed` when the job needs no wake.
6. WHEN an Immediately accepted send creates no job, THE Recourse_Platform SHALL report `state` as `delivered` or `archived` from the inbox receipt, with no job id and no dispatch state.
7. WHEN an Immediately accepted professional request is created on a thread that has a matter, THE Recourse_Platform SHALL append a `request_sent` event holding the recipient id, recipient display name, message type and job id, in the same transaction as the message.
8. WHEN a send is a retry of a stored message or a Held send intent, THE Recourse_Platform SHALL append no second `request_sent` event.
9. IF initial acceptance or hold creation fails, THEN THE Recourse_Platform SHALL roll back every message, receipt, job, Sender-side quarantine payload, Held send intent, opaque held reference, budget reservation and timeline event created by that attempt.
10. THE Recourse_Platform SHALL map failures to: 403 `mandate_violation`, 409 `duplicate_conflict`, 409 `task_limit`, 409 `task_state`, 422 `jurisdiction_required`, 429 `message_budget` (retryable), and 404 for an unknown sender, thread participant or task.
11. THE Recourse_Platform SHALL NOT report a request as accepted, delivered, booked or engaged on the strength of a stored or queued message or a Held send intent.
12. WHEN the exact screening-and-consent Gate is closed for a send that contains facts, files or substantive package content, THE Recourse_Platform SHALL atomically store the sensitive payload only in Sender-side quarantine, reserve the message budget exactly once, and store one opaque Held send intent under the Original intent identity.
13. BEFORE the Gate opens for a Held send intent, THE Recourse_Platform SHALL create no Recipient-owned `AgentMessage`, Inbox receipt or Job and SHALL dispatch no worker wake.
14. WHEN the Gate opens for a valid Held send intent, THE Recourse_Platform SHALL use one fenced and idempotent release under the Original intent identity and budget reservation to create the Recipient-owned message, receipt and job exactly once.
15. AFTER the release in criterion 14 commits, THE Recourse_Platform SHALL apply criteria 2 to 8 to the released send and dispatch the worker wake.
16. WHEN the Recourse_Platform stores a Held send intent, THE Recourse_Platform SHALL respond 202 with `state` `held` and the held request id, and SHALL return no message id, receipt id, job id or dispatch state.
17. THE Recourse_Platform SHALL apply the Immediately accepted send criteria only to an Immediately accepted send or to a Held send intent after the release in criterion 14.

_Traces to old spec: R06.3, R06.4, R22 (dispatch after commit, referenced); docs/06 D35; old tasks 8.3, 8.5_

### Requirement 19: In-scope follow-ups

**User Story:** As a client, I want my agent to answer a lawyer's follow-up inside what I approved without asking me again, and to stop when it would need anything new.

#### Acceptance Criteria

1. WHEN a Professional_Agent asks a clarification that needs only recipients, message types and fact keys already in an active mandate, THE Recourse_Platform SHALL let the Personal_Agent answer without a new approval.
2. WHEN a follow-up would disclose a fact key outside the mandate, name a new recipient, use a message type the mandate lacks, or change the bound question, THE Recourse_Platform SHALL stop, send nothing, and ask the client for a new approval.
3. THE Recourse_Platform SHALL count each follow-up against the mandate's message limit and end follow-ups when the mandate ends.
4. WHILE a follow-up waits for the client's approval, THE Recourse_Platform SHALL keep the wait in durable state and make no model calls.

_Traces to old spec: R13.2, R13.3; docs/08 section 5; old tasks 7.4_

### Requirement 20: The client send protocol

**User Story:** As a client, I want "Confirm and send" to grant once, send each recipient once, and finish cleanly after a failure, so that I never send a request twice or grant something I did not read.

#### Acceptance Criteria

1. WHEN the client confirms, THE Recourse_Platform SHALL rebuild the package from live server state with only the ticked fact keys, and compare it with what the screen showed: goal, question, jurisdiction, message types, limits, each recipient's name, owner, type, verified flag, jurisdictions and practice areas, and each ticked fact's key and value.
2. IF the rebuilt package differs from the one shown, THEN THE Recourse_Platform SHALL grant nothing and send nothing, redraw the preview from live state, and tell the client that nothing was sent and why.
3. WHEN the preview is redrawn after a change, THE Recourse_Platform SHALL keep a fact ticked only if the client had ticked it and its value is the one the client saw.
4. WHEN the rebuilt package matches, THE Recourse_Platform SHALL grant the mandate once with its Preview hash.
5. THE Recourse_Platform SHALL open one thread on the matter for each recipient and send one message per recipient, with a `client_message_id` fixed before the first attempt.
6. THE Recourse_Platform SHALL send the goal as the purpose, the question as the payload, and the ticked fact keys as the disclosed keys.
7. WHEN the client confirms the same intent again after a failure, THE Recourse_Platform SHALL skip recipients already sent, reuse the thread and message id of the others, and reuse the mandate.
8. WHEN a send is refused with 403 or 404, THE Recourse_Platform SHALL discard the mandate id, and the next confirmation SHALL preview and grant again while still skipping recipients already reached.
9. WHEN the question, goal, ticked facts, recipients or jurisdiction differ from the earlier attempt, THE Recourse_Platform SHALL treat the confirmation as a new request for every recipient.
10. WHEN only some recipients were sent before a failure, THE Recourse_Platform SHALL show how many of the total were sent and that confirming again sends only the rest.
11. WHEN all recipients are sent, THE Recourse_Platform SHALL clear the attempt, show a success notice, and refresh the timeline.
12. WHEN the client switches to another matter, THE Recourse_Platform SHALL discard the contact flow state and any attempt in progress.
13. IF the number of recipients is larger than the preview's message limit, THEN THE Recourse_Platform SHALL stop the client before confirming and say why.

_Traces to old spec: R06.1, R06.2, R06.3; old tasks 8.3, 8.5_

### Requirement 21: The disclosure screen

**User Story:** As a client, I want a clear screen that shows what I am about to share, so that I can confirm it knowingly or back out.

#### Acceptance Criteria

1. THE Recourse_Platform SHALL show, for each recipient: display name, verified badge, handle, "AI agent for <owner>", jurisdictions and practice areas.
2. THE Recourse_Platform SHALL show an editable purpose and an editable question, and SHALL say that the question is exactly what will be asked.
3. WHILE the question is empty after trimming, THE Recourse_Platform SHALL disable "Confirm and send" and say that a question is required.
4. THE Recourse_Platform SHALL show the message type, the message limit and the matter's jurisdiction.
5. THE Recourse_Platform SHALL show the model-call, token and cost limits and say they are a usage limit and not a payment or a quote.
6. IF any of those limits is missing or invalid, THEN THE Recourse_Platform SHALL disable "Confirm and send" and show an alert, and SHALL keep a limit of zero distinct from a missing limit.
7. THE Recourse_Platform SHALL list only confirmed facts, each with its label and current value and a checkbox, and SHALL leave every checkbox unticked at the start.
8. WHEN there are no confirmed facts, THE Recourse_Platform SHALL say that the professional will see the purpose, the question and the jurisdiction only.
9. THE Recourse_Platform SHALL state that nothing is sent until the client confirms.
10. THE Recourse_Platform SHALL state that the approval gives no payment authority.
11. WHEN the client cancels, THE Recourse_Platform SHALL grant nothing, send nothing and close the screen.
12. WHILE a confirmation is in progress, THE Recourse_Platform SHALL disable "Confirm and send" and "Cancel".

_Traces to old spec: R06.1, R13.1 (plain-language plan), R10.3 (AI agent and owner named), steering trust-and-implementation (agents identify as AI and name their owner); old tasks 7.1, 8.1_

### Requirement 22: Mandate visibility and control in the app

**User Story:** As a client, I want to see what my agent may do and to withdraw it, so that I stay in control after I have confirmed.

#### Acceptance Criteria

1. THE Recourse_Platform SHALL return in the mandate response its question, messages used, `needs_reconsent` and `expires_at`, as well as the fields it returns now.
2. THE Recourse_Platform SHALL let a user list their mandates for a matter.
3. THE Recourse_Platform SHALL show each mandate with its recipients, question, facts shared, messages used against its limit, and state: active, revoked, expired or needing renewed consent.
4. THE Recourse_Platform SHALL offer a revoke control on an active mandate and say in plain words what revoking does.
5. WHEN the client revokes a mandate, THE Recourse_Platform SHALL show the new state without a reload.
6. WHEN a mandate needs renewed consent, THE Recourse_Platform SHALL offer to open a new preview for the same recipients and question.

_Traces to old spec: R13.1 (plan visible), R12.6 (revocation visible), R11.3; old tasks 7.7 (Network activity, Approvals), 8.2_

### Requirement 23: Job status for the client

**User Story:** As a client, I want to read the real status and reply of each request I sent, and no one else to be able to read it.

#### Acceptance Criteria

1. WHEN a user calls `GET /v1/agent-network/jobs/{id}`, THE Recourse_Platform SHALL return it only if the caller owns the sending agent of the job's message, and otherwise respond 404.
2. IF the job does not exist or is not an inbound request, THEN THE Recourse_Platform SHALL respond 404.
3. THE Recourse_Platform SHALL return the job id, job state, outcome, reply message id, whether a review was opened, whether it is waiting for review, whether a human has control, the reply text, reply scope, provenance, responding agent name, type and owner, reviewer name and the reason.
4. THE Recourse_Platform SHALL report job state as `queued`, `running`, `paused`, `cancelled`, `done` or `failed`.
5. THE Recourse_Platform SHALL return reply text only WHEN a reply was actually sent, either automatically under policy or after a lawyer approved the exact text, and SHALL NOT return drafts.
6. WHILE a review is pending, THE Recourse_Platform SHALL report `waiting_for_review` as true and return no reply text.
7. WHEN a review was approved and its reply sent, THE Recourse_Platform SHALL return the sent text with provenance `human_reviewed` and the reviewer's name.
8. WHEN a human-authored reply to the request exists, THE Recourse_Platform SHALL report outcome `human_answered`, return that reply with provenance `human_authored` and the author's name, and give it precedence over the agent's outcome.
9. THE Recourse_Platform SHALL name the responding agent by its published configuration name, or its display name if none, and SHALL name the owner under the rule in Requirement 1.5.
10. WHEN a job failed, THE Recourse_Platform SHALL return outcome `failed` and the reason.

_Traces to old spec: R10.3 (owner, sources, scope and review status), R14.2 and R14.4 (client view of takeover; behaviour in `professional-agent-runtime`), R06.4; old tasks 8.3_

### Requirement 24: Timeline events written by this flow

**User Story:** As a client, I want every step of my outreach to be on my matter timeline, so that reloading or opening another device shows what happened.

#### Acceptance Criteria

1. THE Recourse_Platform SHALL write these event kinds: `mandate_granted` (Requirement 8.11), `request_sent` (Requirement 18.7), `reply`, `waiting`, `prepared_private`, `declined` and `human_control`.
2. WHEN a worker commits an outcome, THE Recourse_Platform SHALL write one event in the same transaction as the job's completion: `reply` for `answered`, `waiting` for `review_opened` or `held_for_human`, `prepared_private` for `prepared_private`, and `declined` for `declined`.
3. IF the worker is fenced out and its commit is rolled back, THEN THE Recourse_Platform SHALL write no event.
4. WHEN a lawyer approves a review, THE Recourse_Platform SHALL write a `reply` event with provenance `human_reviewed` and the reply scope.
5. WHEN a professional takes over, replies as a human or returns control, THE Recourse_Platform SHALL write a `reply` or `human_control` event with provenance `human_authored`.
6. WHEN a job fails, THE Recourse_Platform SHALL write a timeline event that says the request could not be processed and why.
7. WHEN the timeline is served, THE Recourse_Platform SHALL resolve recipient name, owner name, handle, reply text, provenance, reply scope and human author name from server records, and SHALL NOT take them from the stored event or from the client.
8. THE Recourse_Platform SHALL write each event to the timeline of the matter's owner.
9. WHEN the app meets an event kind it does not know, THE Recourse_Platform SHALL show it as a neutral update and not as a message from an agent.

_Traces to old spec: R10.3, R14 (client view), R06.4, R11 (visibility); old tasks 7.7, 8.3_

### Requirement 25: Outcomes the client sees

**User Story:** As a client, I want each outcome explained in plain words with who stands behind it, so that I know what happened and what to expect next.

#### Acceptance Criteria

1. WHEN a reply arrives, THE Recourse_Platform SHALL show it with the agent's name, handle, "AI agent for <owner>", the reply text, a provenance label, and a reply-scope label where one exists.
2. THE Recourse_Platform SHALL label provenance `automated_under_policy` as "automated under the firm's policy", `human_reviewed` as "reviewed by a lawyer before sending", and `human_authored` as "written by a lawyer".
3. WHEN a reply is human-authored, THE Recourse_Platform SHALL show the author's name and the owner it is written for instead of "AI agent for".
4. WHEN a `waiting` event follows `review_opened`, THE Recourse_Platform SHALL say the agent prepared an answer that is waiting for a lawyer to review before it is sent.
5. WHEN a `waiting` event follows `held_for_human`, THE Recourse_Platform SHALL say the message is waiting for the professional who took over the conversation.
6. WHEN a `prepared_private` event arrives, THE Recourse_Platform SHALL say the agent received the request, its policy does not allow an automatic reply, and no reply is pending from it.
7. WHEN a `declined` event arrives, THE Recourse_Platform SHALL say the agent declined to answer automatically.
8. WHEN a `human_control` event arrives, THE Recourse_Platform SHALL say that a professional took over the conversation and automated replies are held, or that control returned to the assistant.
9. WHEN a request failed, THE Recourse_Platform SHALL say that it could not be processed and give the reason in plain words.
10. WHEN a send returned dispatch state `pending_retry` or `not_configured`, THE Recourse_Platform SHALL say the request is stored and processing is delayed.
11. THE Recourse_Platform SHALL NOT describe a pending request as accepted, delivered, booked or engaged.
12. WHEN the client confirms a send, THE Recourse_Platform SHALL poll each job every 750 ms for up to 30 seconds, then refresh the timeline.
13. IF a job has not finished after 30 seconds, THEN THE Recourse_Platform SHALL tell the client that some requests are still being processed and that reloading the matter will show their replies.
14. WHEN the client timeline displays a reply scope, THE Recourse_Platform SHALL take the scope from server data and show the matching label for `service_information`, `scheduling`, `intake_question`, `legal_advice`, `legal_opinion` or `document_review`.

_Traces to old spec: R10.3, R06.4, R14.1 (client view only); old tasks 7.7, 8.3_

### Requirement 26: Direct client chat authority

**User Story:** As a client, I want one clear entry approval for a direct chat with a professional agent, so that the workflow is convenient without weakening consent or screening.

#### Acceptance Criteria

1. WHEN a client starts a direct chat with a Professional_Agent, THE Recourse_Platform SHALL show the exact Matter, Recipient, purpose, permitted fields and fact keys, selected files and excerpts, workflow version and expiry before creating authority.
2. WHEN the client confirms the direct-chat entry, THE Recourse_Platform SHALL create one immutable Direct-chat grant bound to the exact values shown and SHALL record its hash and revision.
3. THE Recourse_Platform SHALL treat the entry confirmation as authority for that bound workflow only. Later message text SHALL NOT widen the grant or add a field, file, recipient, purpose or action.
4. BEFORE every protected read, model call, review, reply or dispatch in the direct-chat workflow, THE Recourse_Platform SHALL revalidate that the Direct-chat grant is current and not revoked and that `screening-and-consultation` Requirement 12 authorises the exact attempted access.
5. WHEN the grant is revoked or expires, THE Recourse_Platform SHALL stop pending protected work and SHALL require a fresh entry confirmation for a new workflow.
6. THE Recourse_Platform SHALL keep confidential direct-entry text, facts and files under the client principal until the Gate opens, as `screening-and-consultation` Requirement 10 requires.
7. THE Recourse_Platform SHALL apply the same typed-message, idempotency, attribution, job-status and truthful-delivery rules to direct chat as to Personal_Agent-mediated requests.
8. THE Recourse_Platform SHALL NOT require a new entry confirmation for each message inside the unchanged bound workflow, and SHALL NOT treat this convenience as a waiver of the protected-step revalidation in criterion 4.
_Traces to old spec: R09.4 (direct client-to-professional conversation), R18.1 (same consultation workflow on both entry paths), R24.2 to R24.4 (screening and exact consent); old tasks 8.7, 8.8_

## Open questions

Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.

1. **Mandate lifetime.** Requirement 9.6 needs a lifetime. Options: (a) a default of 2 days, as docs/06 "Runtime budgets and mandate defaults" says, with the client able to change it in the preview and the lifetime inside the Preview hash; (b) a fixed default with no choice; (c) no mandate lifetime, and the coordination task deadline is the only limit. Today: `AgentMandate.expires_at` is checked on every send and task wake but is never set. `grant_from_preview` ignores it and the preview has no expiry input. The state `expired` is never written. The effective limit is the coordination task's deadline, which defaults to 7 days (`task_default_lifetime_seconds` = 604800), not the 2 days in docs/06. Also decide whether an ended mandate should write a timeline event.
2. **Revoke control in the app, and what revoke does to pending work.** Requirements 10.8 and 22 need a revoke control, a mandate list and a timeline event. What revoke does to pending work follows the one rule for queued work in `professional-presence` Open question 4 (a stopped agent and a revoked mandate use the same rule); do not answer it separately here. Options: (a) keep today's behaviour, where queued and waiting jobs fail at their next wake; (b) cancel the coordination task and its jobs in the same transaction as the revoke; (c) ask the client at revoke time whether to cancel. Today: `POST /v1/mandates/{id}/revoke` only sets the state. It takes no matter lock, writes no event and does not cancel tasks. No endpoint lists mandates. The app has no revoke control. A queued job under a revoked mandate fails at its next validation with outcome `failed`, and the client sees no event for it.
3. **Professional-to-professional messaging and referral implementation shape. Locked authority obligation.** A professional referral may not proceed without recipient-specific client sharing authority. The remaining choice is the typed referral message and package shape; calendar and native handoff integrations remain deferred. A general professional connection never supplies the authority.
4. **Lawyer-search fallback. Decided 2026-11-12.** Return an empty match list. A separately labelled browse-all action may be added later, but unmatched agents are not recommendations.
5. **Message types other than `service_query` in the app.** Options: (a) keep `service_query` only in P0; (b) let the client choose among the personal types, for example `research_request` or `review_request`. Today: the app always previews and sends `service_query`. The API accepts any list of message types at preview and does not check them against the types a personal agent may send, so a mandate can name a type that no send can use.
6. **Direct client chat with a professional agent. Decided 2026-11-12.** Direct chat remains P0 and uses Requirement 26. One explicit entry confirmation creates an immutable workflow grant; each protected step revalidates that the grant is not revoked or expired and applies the exact screening-and-consent Gate. The remaining implementation work is the direct thread and UI shape, not whether to remove R09.4.
7. **Follow-ups. Owner-approved P0 scope decision.** In-scope follow-ups remain in P0 under Requirement 19 and may not be removed. The open questions concern only implementation shape: (a) whether the client or the Personal_Agent supplies an in-scope answer; (b) how the scope test represents and checks the bound question, recipient, message type and approved fact keys; (c) which clarification and answer messages count against the mandate budget and how the count commits atomically; and (d) how the durable wait, wake and resume states work. Today: a message must carry exactly the bound question, so a different follow-up needs a new preview and grant. The Personal_Agent does not react to a professional's `clarification_request`.
8. **Matter topic and the category.** Owned by `matters-and-memory` Open question 5 and task 5.4; answer it there. This spec only passes the matter's category to the worker and needs no change of its own.
9. **Language in matching.** R04.1 asks to filter by language. Options: (a) filter out agents that do not list the conversation language; (b) rank by language and show it; (c) drop the criterion. Today: languages are stored on the profile and ignored by the Registry and matching. Matching also ranks by jurisdiction rather than filtering on it: an agent whose practice area matches is listed even if it does not list the matter's jurisdiction.
10. **Re-consent flow.** Options: (a) keep "new preview, new mandate" (today); (b) add a re-consent action that carries the same recipients and question into a new preview. Today: the flag blocks sends and task wakes. There is no endpoint that clears it. The app discards the mandate on 403 and previews again only when the client confirms the same intent. The app does not tell the client why a send was refused.
11. **Message limit against recipient count.** The app asks for the default limit of 6 messages for all recipients together. Options: (a) cap the number of recipients at the limit; (b) set the limit to the number of recipients, or a multiple of it, in the preview. Today: a client who selects 7 recipients is granted a mandate with 6 messages, and the 7th send fails with 403 after the mandate and six requests exist.
