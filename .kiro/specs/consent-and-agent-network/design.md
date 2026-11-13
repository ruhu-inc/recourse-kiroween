# Design Document

## Overview

This design covers the client's path from choosing a lawyer to seeing the outcome. It describes the code as it is at HEAD `d4ea196`, then lists where the code is behind the requirements.

The design has four parts:

1. **Choose.** `GET /v1/agent-registry` and `GET /v1/lawyer-matches` read the registry of verified, published professional agents. `lawyer_matching.rank` scores them against the client's own matter. A query that starts with `@` is a handle lookup first.
2. **Consent.** `POST /v1/mandates/preview` builds a disclosure package from live state and stores it with a SHA-256 hash. `POST /v1/mandates` rebuilds the package, compares hashes, and only then creates a mandate and its coordination task.
3. **Send.** The client's personal agent opens one thread per recipient and sends a typed message. `inbox.stage_message` checks the message against the mandate, builds the shared-facts block on the server, reserves budget, stores the message with its receipt, and the API stores a processing job in the same transaction. A worker wake is sent after the commit.
4. **See the result.** The worker writes timeline events when it commits an outcome. The client reads them from the matter timeline and reads each job from `GET /v1/agent-network/jobs/{id}`.

The consent decision is made twice in code, on purpose. The preview and grant make the decision. The send re-checks every fact of that decision on each message: mandate state, recipient, type, question, fact keys and leaks.

Everything the professional side does with a request (policy, review, takeover, the reply itself) belongs to `professional-agent-runtime`. This design only covers how its result reaches the client.

## Architecture

### Sequence: preview, grant, send, worker, outcome

```mermaid
sequenceDiagram
    autonumber
    actor C as Client (web app)
    participant API as Backend API
    participant DB as Cloud SQL
    participant CT as Cloud Tasks
    participant W as Worker service
    participant P as Professional agent runtime

    C->>API: GET /v1/lawyer-matches?matter_id&q
    API->>DB: read registry, caller's matter (read only)
    API-->>C: matches + reasons
    C->>API: POST /v1/mandates/preview (ticked facts, question)
    API->>DB: lock matter; build package; store open preview
    API-->>C: package + preview_hash
    Note over C: contactSend.sendConfirmed: preview again with the ticked facts,<br/>previewDiffers() against the screen. Differs: stop, redraw.
    C->>API: POST /v1/mandates {preview_hash}
    API->>DB: lock matter, lock preview; rebuild package; compare hash
    API->>DB: insert mandate + coordination task; preview = consumed
    API->>DB: add timeline event mandate_granted (separate commit)
    API-->>C: 201 mandate
    loop each recipient
        C->>API: POST /v1/agent-network/threads
        API-->>C: 201 thread_id
        C->>API: POST /v1/agent-network/messages?acting_agent_id (fixed client_message_id)
        API->>DB: stage_message: authorise vs mandate, dedupe, reserve budget,<br/>insert message + receipt + processing job + request_sent event
        API->>CT: wake job (after commit)
        API-->>C: 202 message_id, job_id, state, dispatch_state
    end
    CT->>W: authenticated wake for job
    W->>DB: claim job, lease task, revalidate task + mandate
    W->>P: prepare reply
    P-->>W: prepared outcome
    W->>DB: one guarded commit: reply or review, timeline event, job completion
    loop every 750 ms, up to 30 s
        C->>API: GET /v1/agent-network/jobs/{id}
        API-->>C: state, outcome, reply text, provenance
    end
    C->>API: GET /v1/inquiries/{id}/timeline
    API-->>C: events with names, owner, handle, reply text resolved on the server
```

### Lock order

Rows are locked in this order. A transaction that takes a lock later in the list never takes an earlier one afterwards.

1. The matter row (`inquiries`, `_load_owned(..., lock=True)`).
2. The preview row (`mandate_previews`) on grant, or the mandate row (`agent_mandates`) on send.
3. The durable task chain, root first (`task_service.task_chain(..., lock=True)`).
4. The thread row (`network_threads`), taken in `stage_message` before the final duplicate check.
5. The message budget rows (`message_budget.begin` and `allocate`; see `usage-budgets`).

A fact correction takes lock 1 and then updates previews and mandates, so it queues behind a send in progress. `test_send_and_correction_have_one_transaction_order` proves this for the UI path.

Caveat, not verified: when a caller sends an explicit `task_id`, `_bound_task` locks the matter and the task chain before `_authorise_personal_request` locks the mandate. That is lock 3 before lock 2. The UI never sends a `task_id`, so the UI path follows the order above.

## Components and Interfaces

### Endpoints

All endpoints need a signed-in user. Errors use the problem shape `{code, message, retryable, correlation_id}` from `app/core/problem.py`. The HTTP status is the response status and is not in the body. A request body that fails validation returns FastAPI's default 422 `{"detail": [...]}`.

| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `GET /v1/agent-registry` | none | `{agents: RegistryAgent[]}` | unauthenticated |
| `GET /v1/lawyer-matches` | query `matter_id?` (max 64), `q` (max 500) | `{matches: LawyerMatch[], matter_id, matter_topic, matter_jurisdiction, query}` | 404 matter not the caller's |
| `POST /v1/mandates/preview` | `grantee_agent_id`, `matter_id`, `goal`, `question`, `recipient_agent_ids[]`, `message_types[]`, `requested_fact_keys[]`, `max_messages` (default 6), `max_hop_depth` (default 0, max 32), `max_tokens?`, `max_cost_usd_nanos?`, `max_model_calls?` | `MandatePreviewResponse`: the package fields plus `preview_hash` | 404 not owned; 422 `disclosure_invalid` |
| `POST /v1/mandates` | `{preview_hash}` | 201 `MandateResponse`: `id, goal, state, allowed_recipient_agent_ids, allowed_message_types, shareable_fact_keys, max_messages` | 409 `stale_preview` |
| `POST /v1/mandates/{id}/revoke` | none | 200 `MandateResponse` | 404 |
| `POST /v1/agent-network/threads` | `initiator_agent_id`, `recipient_agent_id`, `matter_id?`, `purpose?` | 201 `{thread_id, initiator_agent_id, recipient_agent_id}` | 404 |
| `GET /v1/agent-network/threads/{id}` | none | `{thread_id, participants[2], messages[]}` without payloads | 404 |
| `POST /v1/agent-network/messages?acting_agent_id=` | `thread_id`, `client_message_id`, `recipient_agent_id`, `message_type`, `purpose`, `payload`, `task_id?`, `mandate_id?`, `disclosed_fact_keys[]` | 202 `SendAcceptedView`: `message_id, job_id?, state, task_id?, dispatch_state?` | 403 `professional_send_not_allowed`, 403 `mandate_violation`, 404, 409 `duplicate_conflict`, 409 `task_limit`, 409 `task_state`, 422 `jurisdiction_required`, 429 `message_budget` (retryable) |
| `GET /v1/agent-network/jobs/{id}` | none | `JobStatusView` (see below) | 404 |
| `GET /v1/inquiries/{id}/timeline` | none | turns, with `data` enriched for network events | 404 |

The request schemas are in `app/api/schemas.py`. `SendMessageRequest` has no jurisdiction, category or sender field. The sender is the `acting_agent_id` query parameter and must be an agent the caller owns.

`JobStatusView` fields: `job_id`, `state` (`queued | running | done | failed`), `outcome`, `reply_message_id`, `review_opened`, `waiting_for_review`, `human_control`, `reply_text`, `reply_scope`, `provenance`, `responding_agent_display_name`, `responding_agent_type`, `responding_owner_display_name`, `reviewer_display_name`, `reason`.

`GET /v1/inquiries/{id}/timeline` is owned by `matters-and-memory`. This feature only defines the event kinds it writes and how `_enrich_event` (`app/api/inquiries.py`) fills in names at read time.

### Services

| Service | Responsibility |
|---|---|
| `app/api/network.py` | HTTP mapping for the endpoints above. Owns `_registry_agents`, the `@handle` branch in `lawyer_matches`, the `mandate_granted` and `request_sent` events, the dispatch-state mapping and `job_status`. |
| `app/services/lawyer_matching.py` | Deterministic ranking: tokenise, stem to 5 letters, drop stop words, score. No model call. |
| `app/services/handle_service.py` (`resolve`, `active_by_agent`) | Handle lookup only. Lifecycle is `professional-presence`. |
| `app/services/mandate_service.py` | `build_package`, `_canonical_hash`, `create_preview`, `grant_from_preview`. |
| `app/services/inbox.py` | `stage_message`: sender, recipient, type, mandate checks, server-built payload, dedupe, budget reservation, receipt. `_authorise_personal_request`, `_reserve_budget`, `_bound_task`. |
| `app/services/task_service.py` | `coordination_task` (one root per mandate), `reserve_message`, `validate_task` and `validate_permissions` (re-check the mandate on every wake). Task lifecycle is `durable-runtime`. |
| `app/services/inquiry_service.py` (`_invalidate_dependents`) | On a correction or a jurisdiction or topic change: marks previews stale, sets `needs_reconsent`, and invalidates pending reviews. The correction itself is `matters-and-memory`. |
| `app/workers/processor.py` (`enqueue_for_message`, `_record_outcome_turn`) | Creates the job with the server-resolved jurisdiction and category. Writes the outcome event inside the guarded commit. |
| `frontend/src/lib/contactSend.ts` | `sendConfirmed`, `previewDiffers`, `keptSelection`, `PreviewChanged`. The client send protocol. |
| `frontend/src/App.tsx` | `openRecipientPicker`, `buildPreview`, `confirmAndSend`, `showCurrentPreview`, `askAgent`, `turnContent` (event rendering). |
| `frontend/src/components/DisclosurePreview.tsx`, `LawyerDirectory.tsx`, `MatterTimeline.tsx` | The consent screen, the Find a lawyer page and the timeline items. |
| `frontend/src/lib/api.ts` | API client and `waitForJob` (30 s, 750 ms). |

### Matching rules

`rank(candidates, jurisdiction, context, query, limit=20)` scores each registry entry:

- +3 when the matter's jurisdiction matches one of the entry's jurisdictions (substring or shared word).
- +2 for each practice area that shares a word with the context or query.
- +1.5 when a word of the query matches the display name or owner name. The handle words are added to the name before matching.
- +2 when a query word matches a jurisdiction and the matter's jurisdiction did not.

An entry that scores 0 is dropped, unless the request has no words and no jurisdiction. Then everything is listed. The sort is score descending, then display name. The context is the topic, desired outcome, confirmed facts other than jurisdiction, and the last 10 user turns.

## Data Models

### MandatePreview (`mandate_previews`)

`grantor_user_id`, `grantee_agent_id`, `matter_id`, `goal`, `question`, `allowed_recipient_agent_ids` (comma-separated), `allowed_message_types`, `shareable_fact_keys`, `max_messages`, `max_hop_depth`, `max_tokens`, `max_model_calls` (nullable), `max_cost_usd_nanos`, `jurisdiction`, `preview_hash` (indexed), `state` (`open | consumed | stale`).

Constraint: partial unique index `uq_open_preview_hash` on `(grantor_user_id, preview_hash)` where `state = 'open'`.

The preview stores fact keys, not values. The grant rebuilds the values from live state and compares the hash. Values appear in the hash only.

### AgentMandate (`agent_mandates`)

`grantor_user_id`, `grantee_agent_id`, `matter_id`, `goal`, `question` (bound question; empty means legacy), `allowed_recipient_agent_ids`, `allowed_message_types`, `shareable_fact_keys`, `max_messages`, `messages_used`, `max_hop_depth`, `max_tokens`, `max_model_calls`, `max_cost_usd_nanos`, `expires_at` (ISO date string, never set by the grant), `state` (`active | revoked | expired`; `expired` is never written), `needs_reconsent` (bool).

`messages_used` is increased only by `inbox._reserve_budget`, a guarded `UPDATE … WHERE state = 'active' AND needs_reconsent = false AND (expires_at IS NULL OR expires_at >= today) AND messages_used < max_messages RETURNING`.

### NetworkThread (`network_threads`)

`initiator_agent_id`, `recipient_agent_id`, `matter_id`, `purpose`. No uniqueness: each call to `POST /v1/agent-network/threads` creates a row.

### AgentMessage (`agent_messages`)

`thread_id`, `client_message_id` (max 128), `sender_agent_id` (from the authenticated agent), `recipient_agent_id`, `task_id`, `mandate_id`, `message_type`, `in_reply_to`, `correlation_id`, `purpose`, `payload` (for a personal sender: JSON `{question, facts}` built on the server), `payload_hash` (SHA-256 of type, purpose and payload), `provenance`, `reply_scope`.

Constraint: `uq_thread_msgid` unique on `(thread_id, client_message_id)`. Indexes on `sender_agent_id` and `created_at`.

### AgentInboxReceipt (`agent_inbox_receipts`)

`message_id` (unique), `recipient_agent_id`, `status` (`received | archived_late | held_for_resume`). One per message. When there is no job, the API maps the status to `delivered`, `archived` or `held`.

### DurableTask fields used here

`mandate_id`, `owner_user_id`, `agent_id`, `matter_id`, `parent_task_id`, `state`, `expires_at`, `max_messages`, `messages_used`, `max_hop_depth`, `max_tokens`, `max_model_calls`, `max_cost_usd_nanos`, `cancel_requested`, `stop_reason`. Constraint: partial unique index `uq_root_task_mandate` on `mandate_id` where `parent_task_id IS NULL AND mandate_id IS NOT NULL`, so a mandate has one root. The coordination task copies the mandate's limits and `messages_used`. Its `expires_at` is the mandate's `expires_at` plus one day if set, else now plus `task_default_lifetime_seconds` (604800, 7 days).

### ProcessingJob fields used here

`kind` (`inbound_request` for this flow), `message_id` (unique), `jurisdiction`, `category`, `state`, `outcome` (JSON: `outcome`, `provenance`, `reply_message_id`, `review_id`, `reason`). The job and message are inserted in one transaction.

### Package hash

`_canonical_hash` serialises, with sorted keys and no spaces: grantee agent id, matter id, goal, question, sorted message types, recipients as `{agent_id, verified}` sorted by id, jurisdiction, shared facts as `{key, value}` sorted by key, `max_messages`, `max_hop_depth`, `max_tokens`, `max_cost_usd_nanos` and `max_model_calls` (omitted if `None`). It then takes the SHA-256.

The hash covers the recipient id and verified flag, not the recipient's name, jurisdictions or practice areas. The client compares those itself in `previewDiffers`.

## Key invariants

| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | A mandate is created only from an open preview whose package, rebuilt from live state, has the same hash. | `mandate_service.grant_from_preview` |
| 2 | The mandate's recipients, types, fact keys, question and limits are copied from the stored preview, never from the request. | `grant_from_preview` (`AgentMandate(...)` built from `current`); `GrantMandateRequest` has only `preview_hash` |
| 3 | Only confirmed facts can enter a package. | `mandate_service.build_package` (`_confirmed_facts`) |
| 4 | The jurisdiction comes from the matter, and a matter without one cannot be previewed or messaged. | `build_package`; `network.send_peer_message` (`jurisdiction_required`) |
| 5 | Every recipient is a `lawyer` or `firm` agent with a published configuration and current verification, at preview and again at grant. | `mandate_service._resolve_recipient` |
| 6 | The sender is the agent the caller owns and is a participant of the thread; the recipient is the other participant. | `network._owned_agent`; `inbox.stage_message` |
| 7 | A personal message needs an active, unexpired mandate without `needs_reconsent`, granted to the sender, naming the recipient and the type. | `inbox._authorise_personal_request` |
| 8 | The payload must equal the bound question, and a mandate without a bound question cannot send. | `inbox._authorise_personal_request` |
| 9 | Disclosed fact keys are a subset of the mandate's keys; facts are read from the database; text containing another confirmed value (3 characters or more) is refused. | `inbox._authorise_personal_request` (`_MIN_LEAK_LEN`) |
| 10 | The matter is locked before the mandate on both send and grant, and a correction locks the matter first. | `inbox._authorise_personal_request`; `grant_from_preview`; `inquiry_service._load_owned(lock=True)` |
| 11 | The mandate message budget is reserved in the same transaction as the message insert. | `inbox._reserve_budget` inside `stage_message`; the API commits once |
| 12 | A message is unique per (thread, `client_message_id`); a retry with other content is a conflict and spends nothing. | `AgentMessage` constraint `uq_thread_msgid`; `inbox.stage_message` dedupe, twice, before and after the thread lock |
| 13 | A fact correction or a jurisdiction or topic change marks open previews stale and flags mandates with messages left, in the correction's transaction. | `inquiry_service._invalidate_dependents` |
| 14 | A professional agent cannot send through the client route. | `network.send_peer_message` (`professional_send_not_allowed`) |
| 15 | The category and jurisdiction on the job come from the matter, not the request. | `network.send_peer_message`; `processor.enqueue_for_message` |
| 16 | The message, receipt, job and `request_sent` event commit together; the worker wake happens only after the commit. | `network.send_peer_message`; `dispatch.dispatch_job` |
| 17 | A job's reply content is readable only by the owner of the sending agent. | `network.job_status` |
| 18 | The outcome event commits with the guarded job completion and is dropped if the worker is fenced out. | `processor._record_outcome_turn` called from `professional_work.commit_result` |
| 19 | The app grants only a package equal to what the screen showed. | `contactSend.previewDiffers`, `sendConfirmed` |
| 20 | Each recipient gets one thread and one message id per confirmation, fixed before the first attempt. | `contactSend.sendConfirmed` |

## Correctness Properties

The repo already uses Hypothesis (`backend/.hypothesis`). Each property below is checkable with generated inputs.

### Property 1: Stale preview

For any preview and any later change to a disclosed fact value or key, a recipient (set, verification or publication), the jurisdiction, the question or a limit, the grant is refused with 409 `stale_preview` and creates no mandate and no task.

**Validates: Requirements 7.6, 7.7, 8.4, 8.5, 8.6**

### Property 2: Hash sensitivity

Changing any single hashed field changes the preview hash. Reordering recipients, message types or fact keys does not.

**Validates: Requirements 7.1, 7.2**

### Property 3: Disclosure bound

For any mandate and any accepted send, every fact in the stored payload has a key in the mandate's shareable keys and a value equal to the confirmed value at commit time.

**Validates: Requirements 15.10, 15.13**

### Property 4: Leak refusal

For any confirmed non-shareable value of 3 or more characters placed in the purpose or payload, the send is refused and nothing is stored.

**Validates: Requirements 15.12**

### Property 5: Idempotent budget

For any sequence of sends in which some (thread, `client_message_id`) pairs repeat with identical content, `messages_used` equals the number of distinct pairs and never exceeds `max_messages`.

**Validates: Requirements 9.3, 9.4, 14.2, 14.4**

### Property 6: Refusal leaves no trace

For any mandate that is not `active`, has `needs_reconsent`, or is past `expires_at`, a send adds no message, receipt, job or event and does not change `messages_used`.

**Validates: Requirements 15.2, 15.3, 15.4, 18.9**

### Property 7: Send and correction

For any interleaving of a send and a correction of a shared fact, either the send committed with the old value before the correction, or it was refused. No stored payload holds a value that was already superseded when the message committed.

**Validates: Requirements 11.6**

### Property 8: Registry only

For any matter and query, every match is a verified, published `lawyer` or `firm` agent, there are at most 20, and (after the fix to Requirement 3) the list is empty when nothing matches.

**Validates: Requirements 1.1, 1.2, 2.7, 2.9, 3.1**

### Property 9: Client protocol

For any sequence of injected failures between steps of `sendConfirmed`, retried with the same intent, each recipient's message id is sent in at most one successful call, the grant happens once unless a 403 or 404 occurred, and a changed preview never reaches `grantMandate`.

**Validates: Requirements 20.1, 20.2, 20.4, 20.5, 20.7, 20.8**

### Property 10: Outcome event atomicity

For any worker outcome, either the job is `done` and exactly one matching event exists, or neither exists.

**Validates: Requirements 24.2, 24.3**

## Error Handling

| Condition | Response | Raised in |
|---|---|---|
| Preview: grantee agent or matter not owned | 404 | `mandate_service.OwnershipError` |
| Preview: no recipient, no type, empty question, no jurisdiction, bad recipient, unconfirmed fact, bad limit | 422 `disclosure_invalid` | `mandate_service.PreviewError` |
| Grant: no open preview, hash drift, rebuild fails, no model-call limit | 409 `stale_preview` | `mandate_service.StalePreviewError` |
| Revoke: unknown or not the caller's | 404 | `network.revoke_mandate` |
| Thread or send: agent not owned, inactive, not a participant, unknown task | 404 | `_owned_agent`, `SenderMismatchError`, `TaskOwnershipError` |
| Send: professional sender | 403 `professional_send_not_allowed` | `network.send_peer_message` |
| Send: any mandate check fails, disallowed type, thread missing | 403 `mandate_violation` | `inbox.MandateViolationError` |
| Send: `client_message_id` reused with other content | 409 `duplicate_conflict` | `inbox.DuplicateConflictError` |
| Send: task limit, lifetime, cycle | 409 `task_limit`, and the task is stopped | `task_service.TaskLimitError` and `stop_for_limit` |
| Send: task not in a sendable state | 409 `task_state` | `task_service.TaskStateError` |
| Send: matter without jurisdiction | 422 `jurisdiction_required` | `network.send_peer_message` |
| Send: message budget unavailable | 429 `message_budget`, retryable, failure latched | `message_budget.MessageBudgetUnavailable` |
| Wake dispatch fails after commit | 202 with `dispatch_state: pending_retry`; the job stays `queued` | `dispatch.dispatch_job` |
| Worker revalidation fails (revoked, re-consent, expired, over allowance) | job `failed`, outcome `failed` with reason | `processor.process` to `worker_failure.record` |
| Job not found, not an inbound request, or not the caller's | 404 | `network.job_status` |

On every send failure the API rolls back before it raises, so nothing is stored. The message budget failure is the exception: it records a latch through `message_budget.latch_failure`.

The UI shows errors as text from the failed call. Two refusals have special handling in `contactSend.sendConfirmed`: 403 and 404 discard the mandate id so the next confirmation previews again. A preview that differs from the screen is not an error response: it throws `PreviewChanged` and `showCurrentPreview` redraws.

## Testing Strategy

### Existing tests mapped to requirements

| Requirement | Tests |
|---|---|
| 1 Registry | `test_api_network.py::test_clients_see_the_profile_name_not_the_owner_account_id`; `test_api_handles.py::test_handles_appear_where_agents_do_and_never_expose_account_ids` |
| 2 Matching | `test_lawyer_matching.py` (4 tests: stems, jurisdiction and words with reasons, search alone, nothing to go on); `test_api_network.py::test_lawyer_matches_use_only_the_callers_own_matter` |
| 3 No match | none (the fallback is asserted false only in the matter-matching test) |
| 4 Handle lookup | `test_api_handles.py::test_an_at_search_finds_the_exact_agent_and_follows_a_rename`; `test_someone_elses_draft_and_unknown_handles_do_not_resolve` (resolve endpoint only) |
| 5 Recipient picker | none |
| 6 Preview | `test_mandate_service.py::test_preview_resolves_only_confirmed_facts_and_owner`, `test_preview_refuses_candidate_fact`; `test_api_network.py::test_preview_requires_owned_agent`, `test_preview_refuses_unconfirmed_fact`, `test_preview_refuses_unverified_recipient`, `test_preview_refuses_matter_without_jurisdiction`; `test_api_network_e2e.py::test_jurisdiction_taken_from_matter_missing_refused` |
| 7 Hash and reuse | `test_consent_transactions.py::test_repeated_and_concurrent_previews_remain_grantable`; `test_api_network.py::test_model_budgets_are_bound_to_the_exact_confirmed_preview` |
| 8 Grant | `test_mandate_service.py::test_grant_matches_preview_exactly`, `test_grant_refused_when_recipient_loses_verification`; `test_api_network.py::test_preview_then_grant_matching_hash`, `test_grant_refused_when_fact_corrected_after_preview`; `test_consent_transactions.py::test_concurrent_grants_cannot_multiply_the_confirmed_budget`, `test_mandate_cannot_disclose_into_another_matter` |
| 9 Limits | `test_inbox.py::test_message_budget_is_enforced`, `test_expired_mandate_rejected` (sets `expires_at` by hand); `test_consent_transactions.py` (concurrent grants) |
| 10 Revoke | `test_api_network.py::test_revoke_mandate` (state only); `test_inbox.py::test_revoked_mandate_cannot_be_bypassed` |
| 11 Re-consent | `test_consent_transactions.py::test_correction_blocks_an_overlapping_send_until_reconsent`, `test_send_and_correction_have_one_transaction_order` |
| 12 Threads | `test_api_network.py::test_thread_cannot_be_opened_to_a_personal_agent_and_ids_are_not_probeable`; `test_connections_api.py` (thread view isolation) |
| 13 Messages | `test_inbox.py::test_send_with_mandate_creates_message_receipt_and_server_payload`, `test_non_participant_recipient_rejected`, `test_non_participant_sender_rejected`, `test_cancel_needs_no_mandate` |
| 14 Dedupe | `test_inbox.py::test_idempotent_retry_does_not_spend_budget`, `test_retry_with_different_content_conflicts`; `test_api_network_e2e.py::test_second_request_with_new_client_message_id_creates_new_message` |
| 15 Authority | `test_inbox.py::test_omitting_mandate_is_rejected`, `test_undeclared_private_content_is_refused`, `test_disclosure_key_outside_mandate_refused`, `test_mandate_of_another_agent_cannot_be_used`; `test_api_network_e2e.py::test_send_refuses_question_differing_from_preview`, `test_out_of_mandate_disclosure_refused_over_http` |
| 16 Jurisdiction, category | `test_api_network_e2e.py::test_client_category_cannot_widen_scope`, `test_matter_category_enables_automatic_release` |
| 17 Professional senders | `test_api_network.py::test_professional_owner_cannot_post_replies_through_the_send_route` |
| 18 Send and dispatch | `test_worker_service.py` (dispatch states `dispatched`, `pending_retry`, `not_configured`); `test_network_dispatch.py`; `test_api_network.py::test_outreach_without_task_id_has_durable_budget_and_child_controls` |
| 19 Follow-ups | none |
| 20 Send protocol | `frontend/tests/contact-send.test.mjs` (8 tests) |
| 21 Disclosure screen | `frontend/tests/disclosure-budget.test.mjs` (3 tests) |
| 22 Mandate control | none |
| 23 Job status | `test_api_network_e2e.py::test_console_published_agents_complete_the_exchange`, `test_another_user_cannot_read_reply`; `test_reply_scope.py` and `test_thread_control_api.py` (`human_answered`); `test_prepare_private.py` |
| 24 Timeline events | `test_prepare_private.py` (kinds on the timeline); `frontend/tests/timeline-consent.test.mjs` |
| 25 Outcomes | `frontend/tests/timeline-consent.test.mjs` covers the consent item and fact labels only |

`pytest --collect-only` could not be run for the network tests in this environment: the default interpreter lacks `google.cloud.sql`. Only `test_mandate_service.py` and `test_lawyer_matching.py` collect there (8 tests). The mapping above comes from reading the test files.

### Coverage gaps to close

- No API test asserts the problem code of a stale preview (`test_grant_refused_when_fact_corrected_after_preview` asserts status 409 only).
- No test sends to a thread whose matter has no jurisdiction and expects 422 `jurisdiction_required`. The e2e test with a similar name covers the preview.
- No HTTP test for 409 `duplicate_conflict`.
- No test that a queued job under a revoked mandate fails and reports `failed` (Requirement 10.5).
- No test that the coordination task's deadline refuses a send with 409 `task_limit` (Requirement 9.8).
- No test that a thread view omits payloads (Requirement 12.7).
- No test of the lawyer picker, the Find a lawyer page, or `turnContent` rendering for each event kind.
- No test that the matter switch discards the contact flow state.
- No test that `expires_at` set through the API path is honoured; the only test writes the column directly.

### Correctness properties

The properties are in the top-level "Correctness Properties" section above. Task 9.4 and task 9.5 cover them.

## Current state and gaps

Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Line numbers are at HEAD `d4ea196`.

| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1 to 1.5, 1.7 | Built | `network.py:144` `_registry_agents`, `:177`; `test_clients_see_the_profile_name_not_the_owner_account_id` | none |
| 1.6 | Built | `RegistryAgent` has no fee or availability field (`schemas.py:493`) | none |
| 2.1 to 2.12 | Built | `network.py:185` to `:247`; `lawyer_matching.py:61`; `test_lawyer_matching.py` | Ranks by jurisdiction and does not filter on it (Open question 9). Only `test_with_nothing_to_go_on_everyone_is_listed_by_name` covers 2.8. |
| 3.1, 3.2 | Built | `lawyer_matches` returns the ranked list only; the `fallback` field is gone | Decided (Open question 4): empty list. `test_lawyer_matches_never_list_unmatched_agents` |
| 3.3 | Partial | `LawyerDirectory.tsx` `summaryLine` says "No one listed acts in X for this yet. Here is everyone currently listed (N)." and lists them with "Ask" buttons | The copy is honest, but the list is a recommendation by position. After 3.1 is fixed, `summaryLine` needs a no-match state. |
| 3.4 | Built | `LawyerDirectory.tsx` empty state "No lawyers or firms listed yet"; `App.tsx` picker empty state "No professional agents yet" | After 3.1, the directory empty state would also show for a no-match search and its text would be wrong. |
| 4.1 to 4.3, 4.5, 4.6 | Built | `network.py:222` to `:232`; `handle_service.py:381` `resolve`; `test_an_at_search_finds_the_exact_agent_and_follows_a_rename` | none |
| 4.4 | Built | An unresolved, unavailable or unlisted handle falls through to word matching (`network.py:222` to `:232`); `Resolution` details are never returned | An unknown `@handle` returns an empty list (tested). |
| 5.1 to 5.10 | Built | `App.tsx:434` `openRecipientPicker`, `:619` `askAgent`, `:772` (`!needsJurisdiction`); `LawyerDirectory.tsx` | No frontend test. |
| 6.1 to 6.15 | Built | `mandate_service.py:205` `build_package`, `:280` `create_preview`; `network.py:278` | It does not check that the recipient's jurisdictions include the matter's. `max_messages` has no upper limit. |
| 6.16 | Not built | `build_package` does not look at `message_types` beyond requiring at least one | A mandate can name a type, such as `result`, that `stage_message` always refuses for a personal sender. Task 2.3. |
| 7.1 to 7.5, 7.8 | Built | `mandate_service.py:159` `_canonical_hash`, `:280`; `models/network.py` `uq_open_preview_hash`; `test_repeated_and_concurrent_previews_remain_grantable` | The hash covers recipient id and verified flag only. Name, jurisdictions and practice areas are compared by the client. |
| 7.6, 7.7 | Built | `inquiry_service.py:288` `_invalidate_dependents`, called at `:449` (correction) and `:502` (matter update) | none |
| 8.1 to 8.11, 8.13 | Built | `mandate_service.py:336` `grant_from_preview`; `network.py:307`; `test_mandate_service.py`, `test_api_network.py`, `test_consent_transactions.py` | `test_grant_refused_when_fact_corrected_after_preview` checks status only. |
| 8.12 | Not built | `network.py:316` to `:338`: the grant commits inside `grant_from_preview`, then `add_turn` (`:325`) commits the event separately | A failure between the two commits leaves a mandate with no `mandate_granted` event. |
| 9.1 to 9.5, 9.9 | Built | `schemas.py:137` defaults; `inbox.py:172` `_reserve_budget`; `task_service.py:312` `coordination_task` | none |
| 9.6 | Blocked | `AgentMandate.expires_at` is never set; `grant_from_preview` ignores it; the preview has no input for it | Open question 1. |
| 9.7 | Built | `inbox.py:126`, `:178`; `task_service.py:148`, `:633` | `expires_at` is a date, so a mandate lasts to the end of its last day. The only test sets the column by hand. |
| 9.8 | Built | `task_service.py:123` `validate_task`; `network.py:657` maps `TaskLimitError` to 409 | No client-path test. The task default is 7 days, and docs/06 says 2 (Open question 1). |
| 10.1 to 10.4, 10.6, 10.7 | Built | `network.py:340` `revoke_mandate`; `test_revoke_mandate`, `test_revoked_mandate_cannot_be_bypassed` | `test_revoke_mandate` asserts state only. |
| 10.5 | Partial | `processor.py:process` calls `validate_task(permissions=True)`; failure goes to `worker_failure.record` and the job becomes `failed` | The job fails at its next wake, not at revocation. The client now sees a `failed` event (24.6). |
| 10.8 | Blocked | `revoke_mandate` writes no event | Open question 2. |
| 11.1 to 11.6 | Built | `inquiry_service.py:288` to `:345`; `inbox.py:122`; `test_consent_transactions.py` | The code comment on `needs_reconsent` (`models/network.py`) says "unused (messages_used == 0)". The code flags any mandate with `messages_used < max_messages`. The requirement follows the code. |
| 11.7 | Not built | `MandateResponse` has no `needs_reconsent`; the app discards the mandate on 403 and shows only the raw error | Open question 10. |
| 12.1 to 12.7 | Built | `network.py:480` `view_thread`, `:518` `open_thread`; `test_thread_cannot_be_opened_to_a_personal_agent_and_ids_are_not_probeable` | Each call creates a new thread; a lost response leaves an unused thread. No test for 12.7. |
| 13.1 to 13.8 | Built | `inbox.py:239` `stage_message`; `network.py:552`; `test_inbox.py` | `cancel` by a non-initiator is refused only when a task is bound (`inbox.py` task branch). |
| 14.1 to 14.6 | Built | `models/network.py` `uq_thread_msgid`; `inbox.py:285` to `:320`; `test_inbox.py` | A retry arriving after revocation, re-consent or expiry gets 403 `mandate_violation`, not the stored message, because authorisation runs before the dedupe check. |
| 15.1 to 15.8, 15.10 to 15.16 | Built | `inbox.py:104` `_authorise_personal_request`, `:213` `_bound_task` | The leak check is a case-insensitive substring match of 3 or more characters. A reformatted or short value passes. |
| 15.9 | Not built | `inbox.py`: `msg.purpose` is stored unchanged and is checked only by the leak check | The client chooses the purpose text at send time, and it reaches the recipient, though the client confirmed the goal. Compare `purpose` with `mandate.goal`. |
| 16.1 to 16.6 | Built | `network.py:587` to `:607`; `processor.py:62` `enqueue_for_message` | No test for 422 `jurisdiction_required` at send. |
| 17.1, 17.3, 17.5 | Built | `network.py:583`; `test_professional_owner_cannot_post_replies_through_the_send_route` | none |
| 17.2 | Built (other spec) | `professional_work.commit_result`, `review_service`, `thread_control` | Specified in `professional-agent-runtime`. |
| 17.4 | Blocked | No referral exists | Open question 3. |
| 18.1 to 18.10 | Built | `network.py:552` to `:697`; `_DISPATCH_STATE` at `:689`; `test_worker_service.py` | The TypeScript `SendAccepted` has no `dispatch_state`; the app ignores it. |
| 18.11 | Built | The API returns only `queued`/`running`/… job states and `delivered`/`archived`/`held` | The app copy is in 25.11. |
| 19.1 | Blocked | The personal agent never reacts to a professional message; a send must equal the bound question | Open question 7. |
| 19.2 | Partial | Refused with 403 (`inbox.py:139` to `:152`), but the client is not asked | Needs the follow-up design. |
| 19.3, 19.4 | Blocked | Not built | Open question 7. |
| 20.1 to 20.12 | Built | `contactSend.ts:86` `previewDiffers`, `:138` `sendConfirmed`; `App.tsx:508`, `:563`; `contact-send.test.mjs` | none |
| 20.13 | Not built | `buildPreview` (`App.tsx:465`) sends no `max_messages`, so the default of 6 applies | Open question 11. A 7th recipient gets 403 after the mandate and 6 requests exist. |
| 21.1 to 21.7, 21.9, 21.11, 21.12 | Built | `DisclosurePreview.tsx`; `disclosure-budget.test.mjs` | none |
| 21.8 | Partial | The empty-facts text says the professional "will only see your purpose and jurisdiction" | The question is also sent. Fix the copy. |
| 21.10 | Not built | The screen says the limits are "not a payment or a quote"; "no payment authority" appears only in the timeline consent item | Add the statement to the screen. |
| 22.1 to 22.6 | Not built | `MandateResponse` (`schemas.py:194`) has 7 fields; there is no list endpoint; the app has no mandate view | 22.4 and 22.5 wait on Open question 2; 22.6 on Open question 10. |
| 23.1 to 23.10 | Built | `network.py:699` `job_status`; `test_another_user_cannot_read_reply`; `test_reply_scope.py` | none |
| 24.1 to 24.5, 24.7, 24.8 | Built | `processor.py:324` `_record_outcome_turn`; `review_service.py:240`; `thread_control.py:518`; `inquiries.py:73` `_enrich_event` | The `waiting` event for `held_for_human` is distinguished only by `data.outcome`. |
| 24.6 | Built (inbound-request jobs) | `worker_failure._stage_failed_event` stages a `failed` turn (recipient id, `reason_code`, fixed plain `reason`; never the raw reason) in the failure commit; nothing is written when the worker is fenced out. Jobs that end through `release_after_failure` at the attempt limit and personal-conversation jobs write none. | `test_failure_event_and_sweep.py`. The wording is a local fixed map until `personal-agent` Open question 3 decides the shared mapping. |
| 24.9 | Built | `turnContent` default branch is a neutral system line | Tested in `timeline-consent.test.mjs`. |
| 25.1 to 25.8, 25.12 to 25.14 | Built | `lib/turnContent.ts` `turnContent`; `MatterTimeline.tsx` | Only the consent item and fact labels have tests. |
| 25.9 | Partial | The failure renders from the timeline event; `confirmAndSend` still ignores settled job states except to count unfinished ones | Show it from `waitForJob` results too (task 5.2). |
| 25.10 | Not built | `SendAccepted` in `api.ts` has no `dispatch_state`; the app shows "Request sent to X." in every case | Show a delayed state. |
| 25.11 | Partial | The notice reads "Request sent to X." while the job is `queued` | Reword, or show "stored" until the worker has started. |

### Observed behaviours not stated as requirements

These are true of the code and not worth a criterion today. Each could cause a problem later.

1. `stage_message` returns 403 `mandate_violation` ("thread not found") for an unknown thread.
2. `open_thread` is not idempotent. The client keeps the thread id in the attempt, but a lost response leaves an orphan thread.
3. The lock-order caveat for explicit `task_id` (see Architecture).
4. The two earlier audits say a `failed` outcome can reach `_record_outcome_turn` and that `dispatch_state` can be `not_dispatched`. Neither is true at HEAD: `_DISPATCH_STATE` maps to four values, and the processor event path only sees five outcomes.
5. The TypeScript `Mandate` type has no `question`, `messages_used`, `needs_reconsent` or `expires_at`, because the API does not return them.

## Differences from the old spec

1. **Vocabulary.** The old R06 and tasks 8.1 and 8.2 describe an immutable share package with a manifest, recipient-specific approval, consent expiry and withdrawal. The code has a disclosure preview, a preview hash and a mandate. This spec uses the code's words. The manifest is dropped: the preview is the manifest.
2. **One approval for the set.** The old R06.1 says "the recipient and exact package". The code asks for one approval of a set of named recipients and one question. This spec states that, and keeps the stale check per recipient.
3. **Expiry and withdrawal.** The old spec requires lifetime (R13.1) and withdrawal for future access (task 8.2). The code has `revoke` and a checked-but-never-set `expires_at`. This spec requires both and lists them as gaps (Requirements 9.6, 10.5, 10.8). The mandate default of 2 days in docs/06 conflicts with the 7-day task default in code; Open question 1 asks which holds.
4. **No-match.** The old R04.3 says to show no match. The code lists everyone. The requirement keeps R04.3. The code is listed as the gap (Requirement 3).
5. **Excluded fields.** The old R13.1 lists "excluded fields". The code has no list. Everything outside the shareable fact keys is excluded. This spec states that in Requirements 6 and 15.
6. **Follow-ups.** The old R13.2 says the system may answer a peer clarification inside the mandate. Nothing in the code does this, and a different question cannot be sent under a mandate. This spec keeps the intent as Requirement 19 and marks it as blocked on a design decision.
7. **Delivery receipt.** The old task 8.3 says "outbox dispatch and delivery receipt". The code uses a processing job, a worker wake after commit and an inbox receipt. The client sees `dispatch_state` and, when no job exists, the receipt status. There is no separate delivery receipt for the client.
8. **Three rules the old spec lacks.** The send must carry the confirmed purpose (Requirement 15.9), the preview must refuse message types no send can use (6.16), and the app must stop when recipients outnumber the message limit (20.13). The first follows from the consent rules in the trust steering. The other two prevent a grant that cannot be used. The code does none of the three.
9. **Task status.** The old `tasks.md` shows nearly every task unchecked, even those the code implements. This spec's `tasks.md` lists only work that remains.
10. **Handles.** The old spec has no handle requirement. Handle lookup is Requirement 4, from docs/14.
11. **Out of scope here.** The old R07.2 and R07.3 (professional connections), R14 (review and takeover), R12 (durable tasks), R22 (fenced commits) and R24 (screening) belong to other specs. This spec only keeps R07.3 as a negative rule (Requirement 17.5) and refers to the others.
