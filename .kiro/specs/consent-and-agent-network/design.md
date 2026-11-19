# Design Document
## Overview
This design covers the client's path from choosing a lawyer to seeing the outcome, through a Personal_Agent under a mandate or through a direct chat under an immutable grant. The targeted implementation status was rechecked against repository HEAD `33277f2`; the requirements define the target contract and the status table records what remains absent. Live references name symbols, tables and routes, not source lines.

The design has five parts:

1. **Choose.** `GET /v1/agent-registry` and `GET /v1/lawyer-matches` read the registry of verified, published professional agents. `lawyer_matching.rank` scores them against the client's own matter. A query that starts with `@` is a handle lookup first.
2. **Consent.** `POST /v1/mandates/preview` builds a disclosure package from live state and stores it with a SHA-256 hash. `POST /v1/mandates` rebuilds the package, compares hashes, and only then creates a mandate and its coordination task. For direct chat, one confirmation creates an immutable Direct-chat grant (Requirement 26, planned).
3. **Immediately accepted send.** When the exact Gate permits immediate delivery, `inbox.stage_message` checks authority, builds the shared-facts block on the server and atomically reserves budget and stores the Recipient-owned message, receipt, processing job and `request_sent` event. The worker wake happens only after that transaction commits. This is the path the current code implements, except that the current code does not call the exact Gate first.
4. **Held-send intent.** When the exact Gate is closed for a request carrying client facts, files or substantive content, the sensitive payload stays in sender-side quarantine and one opaque sender-owned Held send intent records only the Original intent identity and references needed to retry release. Before release there is no Recipient-owned message, inbox receipt or job, no `request_sent` event and no worker wake. A fenced release creates those immediate-send records exactly once under the original thread and `client_message_id`, using the original budget reservation. `screening-and-consultation` owns quarantine, Gate-opening triggers, reconciliation and release; this feature calls the Gate and returns the held response (Requirements 13.9 and 18.12 to 18.17).
5. **See the result.** The worker writes timeline events when it commits an outcome. The client reads them from the matter timeline and reads each released or immediately accepted job from `GET /v1/agent-network/jobs/{id}`. The timeline maps all six server-supplied reply scopes.

**A mandate and a grant are disclosure authority, not substantive consent.** The mandate records what the client lets the Personal_Agent ask and share. The Direct-chat grant records what the client lets a direct workflow carry. Neither opens the Gate. The separate Substantive consent after a Clearance does, and it is specified and stored in `screening-and-consultation` (its Requirement 11). Neither a mandate nor a grant is ever read as that consent.

The consent decision is made twice in code, on purpose. The preview and grant make the decision. The send re-checks every fact of that decision on each message: mandate state, recipient, type, question, fact keys and leaks. A direct chat re-checks the grant before every protected step.

### Who owns what
| Rule | Owner | This feature's side |
|---|---|---|
| Registry, matching, handle lookup, preview, mandate, thread, typed message, job status, timeline events, Direct-chat grant, referral authority | this feature | specified here |
| Gate, Substantive consent, Clearance, quarantine of held payloads, release of held requests, package membership | `screening-and-consultation` | calls the Gate with the exact Attempted access; reports the held state |
| Reply, review, takeover, held-request outcome | `professional-agent-runtime` | carries its result to the client |
| Task states, pause, cancel, outbox, leases, fencing | `durable-runtime` | returns the durable job state unchanged |
| Profiles, verification, handles, agent pause | `professional-presence` | reads only |
| Message, token and cost accounting | `usage-budgets` | carries the confirmed limits |
| Fact corrections and topic | `matters-and-memory` | reacts through `_invalidate_dependents` |
| Notification record | `operations` Requirement 35 | emits no notification itself |

## Architecture
### Sequence: preview, grant, immediate acceptance or held intent, release, outcome
```mermaid
sequenceDiagram
    autonumber
    actor C as Client (web app)
    participant API as Backend API
    participant DB as Cloud SQL
    participant SC as screening-and-consultation
    participant OB as Durable outbox dispatcher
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
    API->>DB: insert mandate + coordination task; preview = consumed; event mandate_granted (target: same commit)
    API-->>C: 201 mandate
    loop each recipient
        C->>API: POST /v1/agent-network/threads
        API-->>C: 201 thread_id
        C->>API: POST /v1/agent-network/messages?acting_agent_id (fixed client_message_id)
        API->>DB: authorise, dedupe, build payload in memory, derive exact Attempted access
        API->>SC: authorize_access(exact Attempted access)
        alt Gate allows: Immediately accepted send
            API->>DB: one commit: reserve budget + message + receipt + job + request_sent
            API-->>C: 202 message_id, job_id, job state, task_id, dispatch_state
            API->>CT: wake job after commit
        else Gate closed: Held send intent
            API->>DB: one commit: reserve budget once + sender quarantine + opaque Held send intent
            Note over DB: no Recipient message, receipt or job; no request_sent event; no wake
            API-->>C: 202 state held + held_request_id only
        end
    end
    SC->>DB: any Gate-opening transition emits same held-release intent
    SC->>DB: reconciliation checks non-terminal held work within 5 minutes
    OB->>DB: fenced claim; revalidate Gate, entry authority, task, cancellation, expiry, budget
    OB->>DB: one commit under original thread + client_message_id:<br/>message + receipt + job + request_sent exactly once
    OB->>CT: wake released job after commit
    CT->>W: authenticated wake for job
    W->>DB: claim job, lease task, revalidate task + mandate + exact Gate
    W->>P: prepare reply
    P-->>W: prepared outcome
    W->>DB: one guarded commit: reply or review, timeline event, job completion
    loop every 750 ms, up to 30 s for jobs that exist
        C->>API: GET /v1/agent-network/jobs/{id}
        API-->>C: state (queued, running, paused, cancelled, done, failed), outcome, reply text, provenance
    end
    C->>API: GET /v1/inquiries/{id}/timeline
    API-->>C: events with names, owner, handle, reply text and six-scope label resolved on server
```
The two acceptance branches are disjoint. A 202 held response is acknowledgment of a Held send intent, not acceptance or delivery to the Recipient. The built code has only the immediate-storage shape and reaches it without an exact Gate check: `stage_message` stores the facts block in the Recipient-owned message and the worker declines later. Sender quarantine, held response, Gate-opening intents, bounded reconciliation and fenced release are not built and are tracked in "Current state and gaps".

### Sequence: direct chat under the immutable grant (not built)
```mermaid
sequenceDiagram
    autonumber
    actor C as Client
    participant API as Backend API
    participant DB as Cloud SQL
    participant SC as screening-and-consultation
    participant W as Worker
    C->>API: POST /v1/direct-chats/preview (professional agent, matter, purpose, fields, fact keys, files, excerpts)
    API-->>C: exact scope, workflow version, expiry, grant hash
    C->>API: POST /v1/direct-chats {grant_hash}
    API->>DB: lock matter; rebuild; compare; insert immutable grant (revision 1)
    API-->>C: 201 grant
    C->>API: message in the bound workflow (same grant, no new confirmation)
    API->>DB: grant live? scope covers? derive Original intent identity
    API->>SC: Gate on the exact Attempted access
    alt Gate closed
        API->>DB: sender quarantine + opaque Held send intent + one budget reservation
        Note over DB: no Recipient message, receipt or job; no worker wake
        API-->>C: 202 state held + held_request_id only
    else Gate allows
        API->>DB: message + receipt + job + one budget reservation
        API-->>C: 202 immediate-send fields
    end
    SC->>DB: Gate-opening transition or bounded reconciliation emits release intent
    SC->>DB: fenced release creates message + receipt + job once under original identity
    W->>DB: before every protected step: grant not revoked or expired, Gate allows exact access
    C->>API: POST /v1/direct-chats/{id}/revoke
    API->>DB: grant revoked; held requests for it cancelled; queued jobs fail at next check
```

### Lock order
Rows are locked in this order. A transaction that takes a lock later in the list never takes an earlier one afterwards.

1. The matter row (`inquiries`, `_load_owned(..., lock=True)`).
2. The preview row (`mandate_previews`) on grant, or the mandate row (`agent_mandates`) or Direct-chat grant row on send.
3. The durable task chain, root first (`task_service.task_chain(..., lock=True)`).
4. The thread row (`network_threads`), taken in `stage_message` before the final duplicate check.
5. The held request row (owned by `screening-and-consultation`), when a send is held or released.
6. The message budget rows (`message_budget.begin` and `allocate`; see `usage-budgets`).

A fact correction takes lock 1 and then updates previews, mandates and held requests, so it queues behind a send in progress. `test_send_and_correction_have_one_transaction_order` proves this for the UI path. Release of a held request takes the same order as a send.

Caveat, not verified: when a caller sends an explicit `task_id`, `_bound_task` locks the matter and the task chain before `_authorise_personal_request` locks the mandate. That is lock 3 before lock 2. The UI never sends a `task_id`, so the UI path follows the order above.

## Components and Interfaces
### Endpoints (built)
All endpoints need a signed-in user. Every custom application error uses the Problem body `{code, message, retryable, correlation_id}` from `app/core/problem.py`; the HTTP status is the response status and is not in the body. FastAPI's `{"detail": [...]}` appears only when request-schema validation fails before application code runs, and it omits rejected input.

| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `GET /v1/agent-registry` | none | `{agents: RegistryAgent[]}` | unauthenticated |
| `GET /v1/lawyer-matches` | query `matter_id?` (max 64), `q` (max 500) | `{matches: LawyerMatch[], matter_id, matter_topic, matter_jurisdiction, query}` | 404 matter not the caller's |
| `POST /v1/mandates/preview` | `grantee_agent_id`, `matter_id`, `goal`, `question`, `recipient_agent_ids[]`, `message_types[]`, `requested_fact_keys[]`, `max_messages` (default 6), `max_hop_depth` (default 0, max 32), `max_tokens?`, `max_cost_usd_nanos?`, `max_model_calls?` | `MandatePreviewResponse`: the package fields plus `preview_hash` | 404 not owned; 422 `disclosure_invalid` |
| `POST /v1/mandates` | `{preview_hash}` | 201 `MandateResponse`: `id, goal, state, allowed_recipient_agent_ids, allowed_message_types, shareable_fact_keys, max_messages` | 409 `stale_preview` |
| `POST /v1/mandates/{id}/revoke` | none | 200 `MandateResponse` | 404 |
| `POST /v1/agent-network/threads` | `initiator_agent_id`, `recipient_agent_id`, `matter_id?`, `purpose?` | 201 `{thread_id, initiator_agent_id, recipient_agent_id}` | 404 |
| `GET /v1/agent-network/threads/{id}` | none | `{thread_id, participants[2], messages[]}` without payloads | 404 |
| `POST /v1/agent-network/messages?acting_agent_id=` | `thread_id`, `client_message_id`, `recipient_agent_id`, `message_type`, `purpose`, `payload`, `task_id?`, `mandate_id?`, `disclosed_fact_keys[]` | Target union: Immediately accepted `SendAcceptedView` with `message_id, job_id?, state, task_id?, dispatch_state?`; or held `SendHeldView` with only `held_request_id, state: held` | 403 `professional_send_not_allowed`, 403 `mandate_violation`, 404, 409 `duplicate_conflict`, 409 `task_limit`, 409 `task_state`, 422 `jurisdiction_required`, 429 `message_budget` (retryable). Current code returns only the immediate-storage shape. |
| `GET /v1/agent-network/jobs/{id}` | none | `JobStatusView` (see below) | 404 |
| `GET /v1/inquiries/{id}/timeline` | none | turns, with `data` enriched for network events | 404 |

The request schemas are in `app/api/schemas.py`. `SendMessageRequest` has no jurisdiction, category or sender field. The sender is the `acting_agent_id` query parameter and must be an agent the caller owns.

`JobStatusView` fields: `job_id`, `state`, `outcome`, `reply_message_id`, `review_opened`, `waiting_for_review`, `human_control`, `reply_text`, `reply_scope`, `provenance`, `responding_agent_display_name`, `responding_agent_type`, `responding_owner_display_name`, `reviewer_display_name`, `reason`.

**Job state contract (Requirement 23.4).** `state` is one of `queued`, `running`, `paused`, `cancelled`, `done`, `failed`. The endpoint returns the durable job state unchanged (`durable-runtime` Requirement 16.4), so no server-side mapping is needed. The response model declares the six values as a closed enumeration and the TypeScript type mirrors it. The client treats them as follows:

| State | Settled | What the app says |
|---|---|---|
| `queued`, `running` | no | still being processed |
| `paused` | no | paused; resumes when the owner resumes it. Polling stops being useful; the 30-second notice applies |
| `cancelled` | yes | cancelled, with the stop reason; no reply is pending |
| `done` | yes | the outcome text |
| `failed` | yes | could not be processed, with the plain reason |

A held send has no job and no inbox receipt. Its 202 response carries only `state: held` and `held_request_id`; it carries no `message_id`, `receipt_id`, `job_id`, `task_id` or `dispatch_state` (Requirement 18.16). The client reads the held intent's sender-authorised status from `screening-and-consultation` and never polls a nonexistent job or reads a Recipient-side status that reveals content. After fenced release commits, the released send obtains the normal immediately accepted response and job-status contract under its Original intent identity (Requirements 18.14, 18.15 and 18.17).

`GET /v1/inquiries/{id}/timeline` is owned by `matters-and-memory`. This feature defines the event kinds it writes and how `_enrich_event` (`app/api/inquiries.py`) fills in names at read time.

### Endpoints (planned, not built)
Names are proposals. Requirement 26 fixes the behaviour, not the paths.

| Endpoint | Purpose | Owning task |
|---|---|---|
| `POST /v1/direct-chats/preview` | show the exact matter, Recipient, purpose, fields and fact keys, files and excerpts, workflow version and expiry; return the grant hash | 8.2 |
| `POST /v1/direct-chats` | create the immutable Direct-chat grant from the previewed hash (one confirmation) | 8.2 |
| `POST /v1/direct-chats/{id}/messages` | typed message under the grant; same idempotency, attribution, job-status and truthful-delivery rules as a mandate send | 8.2 |
| `POST /v1/direct-chats/{id}/revoke` | revoke the grant; stop pending protected work | 8.2 |
| `GET /v1/inquiries/{id}/mandates` | list mandates (Requirement 22.2) | 4.2 |
| `POST /v1/referral-authorities/preview`, `POST /v1/referral-authorities` | the client approves one exact referral recipient and package | 8.1 |
| `POST /v1/agent-network/referrals` | a professional agent sends the typed referral under that authority | 8.1 |

### Services
| Service | Responsibility |
|---|---|
| `app/api/network.py` | HTTP mapping for the endpoints above. Owns `_registry_agents`, the `@handle` branch in `lawyer_matches`, the `mandate_granted` and `request_sent` events, the dispatch-state mapping and `job_status`. |
| `app/services/lawyer_matching.py` | Deterministic ranking: tokenise, stem to 5 letters, drop stop words, score. No model call. |
| `app/services/handle_service.py` (`resolve`, `active_by_agent`) | Handle lookup only. Lifecycle is `professional-presence`. |
| `app/services/mandate_service.py` | `build_package`, `_canonical_hash`, `create_preview`, `grant_from_preview`. |
| `app/services/inbox.py` | `stage_message`: sender, recipient, type, mandate checks, server-built payload, dedupe, budget reservation, receipt. `_authorise_personal_request`, `_reserve_budget`, `_bound_task`. Target: call the Gate before it stores a client-facts payload in a Recipient-owned row. |
| `app/services/direct_chat.py` (planned) | grant build, hash, revoke, `entry_grant_state`, and the direct send authorisation. |
| `app/services/referral.py` (planned) | referral authority preview, grant and the typed referral send. |
| `app/services/task_service.py` | `coordination_task` (one root per mandate), `reserve_message`, `validate_task` and `validate_permissions` (re-check the mandate on every wake). Task lifecycle is `durable-runtime`. |
| `app/services/inquiry_service.py` (`_invalidate_dependents`) | On a correction or a jurisdiction or topic change: marks previews stale, sets `needs_reconsent`, and invalidates pending reviews. Target: also cancels dependent held requests and open grants. The correction itself is `matters-and-memory`. |
| `app/workers/processor.py` (`enqueue_for_message`, `_record_outcome_turn`) | Creates the job with the server-resolved jurisdiction and category. Writes the outcome event inside the guarded commit. |
| `frontend/src/lib/contactSend.ts` | `sendConfirmed`, `previewDiffers`, `keptSelection`, `PreviewChanged`. The client send protocol. |
| `frontend/src/App.tsx` | `openRecipientPicker`, `buildPreview`, `confirmAndSend`, `showCurrentPreview`, `askAgent`, `turnContent` (event rendering). |
| `frontend/src/components/DisclosurePreview.tsx`, `LawyerDirectory.tsx`, `MatterTimeline.tsx` | The consent screen, the Find a lawyer page and the timeline items. |
| `frontend/src/lib/api.ts` | API client and `waitForJob` (30 s, 750 ms). |

### Direct-chat grant
The grant is the one approval for a direct workflow. It is immutable once created, and only revocation changes it.

- **Exactness.** The preview shows, and the grant binds, the Matter, Recipient, purpose, permitted fields and fact keys, selected files and excerpts, workflow version and expiry. The grant hash covers all of them. Later message text cannot add a field, file, recipient, purpose or action (Requirement 26.3). Free text from the client is itself a field class the grant names; when the Gate has not opened for it, the text is held, not stored with the Recipient.
- **Inside the workflow.** A message needs no new confirmation while the workflow is unchanged (26.8). That is not a waiver: every protected read, model call, review, reply and dispatch calls `screening.authorize_protected_step`, which first reads `direct_chat.entry_grant_state` (not revoked, not expired, by database time) and then the Gate on the exact Attempted access derived from the grant, the current package and the action (26.4). This feature owns the grant state. `screening-and-consultation` owns the composition and the Gate (its Requirement 23).
- **Revocation and expiry.** Revoking, or letting the grant expire, stops pending protected work, cancels held requests that depend on it, and requires a fresh entry confirmation for a new workflow (26.5). It never touches the Screening or the Substantive consent.
- **No second path.** Direct chat uses the same typed-message, idempotency, attribution, job-status and truthful-delivery rules as a mandate send (26.7). It never adds a status label of its own.

### Referral with exact client authority
A professional agent may refer a matter to another professional only through a separate typed referral path, never through the client send route (Requirement 17.1). The path needs a **referral authority** that the client approved for the exact second Recipient. It binds the Recipient, purpose, fact keys, file and excerpt ids, package revision and expiry (Requirement 17.4). The referral retains that authority: it cannot add a field, file or recipient, and it cannot outlive the authority's expiry or revocation. A professional connection never supplies it (17.5). When the authority is missing, expired, revoked or does not cover the exact package, the platform sends nothing, creates no recipient-side storage and returns a Problem 403 `referral_authority_required` (17.6). The second Recipient's access to any client fact still needs its own Clearance and Substantive consent through the Gate. The referring firm's Clearance never transfers.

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

A mandate is disclosure authority only. It has no field that makes it a Substantive consent.

### DirectChatGrant (`direct_chat_grants`, planned)
`owner_user_id`, `matter_id`, `recipient_agent_id`, `purpose`, `fields`, `fact_keys`, `file_ids`, `excerpt_ids`, `workflow_version`, `grant_hash`, `revision`, `expires_at`, `revoked_at`. Immutable except `revoked_at`. A thread opened under it records `entry_kind = 'direct_grant'` and `entry_id`; a thread under a mandate records `entry_kind = 'mandate'`.

### ReferralAuthority (`referral_authorities`, planned)
`owner_user_id`, `matter_id`, `referring_agent_id`, `recipient_agent_id`, `purpose`, `fact_keys`, `file_ids`, `excerpt_ids`, `package_revision`, `authority_hash`, `expires_at`, `revoked_at`. Immutable except `revoked_at`. Created only by the client's own approval of the previewed hash.

### NetworkThread (`network_threads`)
`initiator_agent_id`, `recipient_agent_id`, `matter_id`, `purpose`. No uniqueness: each call to `POST /v1/agent-network/threads` creates a row. Planned: `entry_kind`, `entry_id`.

### AgentMessage (`agent_messages`)
`thread_id`, `client_message_id` (max 128), `sender_agent_id` (from the authenticated agent), `recipient_agent_id`, `task_id`, `mandate_id`, `message_type`, `in_reply_to`, `correlation_id`, `purpose`, `payload` (for a personal sender: JSON `{question, facts}` built on the server), `payload_hash` (SHA-256 of type, purpose and payload), `provenance`, `reply_scope`.

Constraint: `uq_thread_msgid` unique on `(thread_id, client_message_id)`. Indexes on `sender_agent_id` and `created_at`.

**Rule.** An `AgentMessage` row is Recipient-visible. It is written only for an Immediately accepted send or by a successful fenced release after the Gate allows the exact Attempted access. Before release, the sensitive payload is in a sender-owned quarantine row and the separate opaque Held send intent carries no payload. The intent is keyed by the Original intent identity `(thread_id, client_message_id)` so a retry finds the same intent. Release creates the message under that identity, so the message dedupe constraint and the idempotent budget reservation hold. A held send reserves message budget at hold creation; release uses that reservation and never reserves again. A cancelled held intent stays counted, because a mandate is never renewed (Requirement 9.9).

### SenderQuarantinePayload and HeldSendIntent (planned; owned by `screening-and-consultation`)
`sender_quarantine_payloads`: `id`, `owner_principal`, encrypted payload, payload hash, covered field/fact/file/excerpt manifest, created time, expiry and deletion state. Authorisation filters on the sender principal before decryption.

`held_send_intents`: `id`, `owner_principal`, `thread_id`, `client_message_id`, Recipient id, entry kind/id/revision/hash, quarantine payload id/hash, Attempted-access hash, budget reservation id, state (`held | releasing | released | withdrawn | revoked | cancelled | expired`), release fence/revision, released message id and timestamps. The row is opaque: it stores no narrative, fact value, file bytes or content-derived external identifier. `(thread_id, client_message_id)` is unique and remains the Original intent identity for hold, retry and release.

An optional Recipient queue reference, if `screening-and-consultation` uses one under Requirement 10.3, contains only a random identifier and content-free state. It is not an `AgentMessage`, inbox receipt, job or dispatch receipt and is not derived from matter, thread or payload data.

At hold creation one transaction writes the sender quarantine row, Held send intent and one budget reservation. At release one fenced transaction revalidates every authority and writes exactly one `AgentMessage`, one `AgentInboxReceipt`, one `ProcessingJob` and one `request_sent` event, links their ids to the intent and marks it `released`. A unique Original-intent constraint plus the release fence rejects stale or duplicate workers. The worker wake occurs only after that release transaction commits.

### AgentInboxReceipt (`agent_inbox_receipts`)
`message_id` (unique), `recipient_agent_id`, `status` (`received | archived_late | held_for_resume`). One per stored message. For an Immediately accepted send with no job, the API maps the status to `delivered` or `archived`. `held_for_resume` describes a stored message paused after acceptance; it is not a pre-Gate Held send intent. A closed-Gate send has no message and therefore no receipt.

### DurableTask fields used here
`mandate_id`, `owner_user_id`, `agent_id`, `matter_id`, `parent_task_id`, `state`, `expires_at`, `max_messages`, `messages_used`, `max_hop_depth`, `max_tokens`, `max_model_calls`, `max_cost_usd_nanos`, `cancel_requested`, `stop_reason`. Constraint: partial unique index `uq_root_task_mandate` on `mandate_id` where `parent_task_id IS NULL AND mandate_id IS NOT NULL`, so a mandate has one root. The coordination task copies the mandate's limits and `messages_used`. Its `expires_at` is the mandate's `expires_at` plus one day if set, else now plus `task_default_lifetime_seconds` (604800, 7 days).

### ProcessingJob fields used here
`kind` (`inbound_request` for this flow), `message_id` (unique), `jurisdiction`, `category`, `state`, `outcome` (JSON: `outcome`, `provenance`, `reply_message_id`, `review_id`, `reason`). The job and message are inserted in one transaction. `state` takes the six durable values listed above.

### Package hash
`_canonical_hash` serialises, with sorted keys and no spaces: grantee agent id, matter id, goal, question, sorted message types, recipients as `{agent_id, verified}` sorted by id, jurisdiction, shared facts as `{key, value}` sorted by key, `max_messages`, `max_hop_depth`, `max_tokens`, `max_cost_usd_nanos` and `max_model_calls` (omitted if `None`). It then takes the SHA-256.

The hash covers the recipient id and verified flag, not the recipient's name, jurisdictions or practice areas. The client compares those itself in `previewDiffers`. The Direct-chat grant hash and the referral authority hash follow the same canonical rule over their own bound fields.

## Key invariants
Status says whether the code enforces the rule at the evidence snapshot.

| # | Rule | Where it is or will be enforced | Status |
|---|---|---|---|
| 1 | A mandate is created only from an open preview whose package, rebuilt from live state, has the same hash. | `mandate_service.grant_from_preview` | built |
| 2 | The mandate's recipients, types, fact keys, question and limits are copied from the stored preview, never from the request. | `grant_from_preview`; `GrantMandateRequest` has only `preview_hash` | built |
| 3 | Only confirmed facts can enter a package. | `mandate_service.build_package` (`_confirmed_facts`) | built |
| 4 | The jurisdiction comes from the matter, and a matter without one cannot be previewed or messaged. | `build_package`; `network.send_peer_message` (`jurisdiction_required`) | built |
| 5 | Every recipient is a `lawyer` or `firm` agent with a published configuration and current verification, at preview and again at grant. | `mandate_service._resolve_recipient` | built |
| 6 | The sender is the agent the caller owns and is a participant of the thread; the recipient is the other participant. | `network._owned_agent`; `inbox.stage_message` | built |
| 7 | A personal message needs an active, unexpired mandate without `needs_reconsent`, granted to the sender, naming the recipient and the type. | `inbox._authorise_personal_request` | built |
| 8 | The payload must equal the bound question, and a mandate without a bound question cannot send. | `inbox._authorise_personal_request` | built |
| 9 | Disclosed fact keys are a subset of the mandate's keys; facts are read from the database; text containing another confirmed value (3 characters or more) is refused. | `inbox._authorise_personal_request` (`_MIN_LEAK_LEN`) | built |
| 10 | The matter is locked before the mandate on both send and grant, and a correction locks the matter first. | `inbox._authorise_personal_request`; `grant_from_preview`; `inquiry_service._load_owned(lock=True)` | built |
| 11 | Message budget is reserved in the same transaction as either the Immediately accepted send records or the sender quarantine and Held send intent. Release reuses the reservation. | current immediate path: `inbox._reserve_budget` inside `stage_message`; held path planned | partial: immediate only |
| 12 | An Original intent is unique per (thread, `client_message_id`); identical retries return the same message or Held send intent, changed content conflicts and spends nothing. | `uq_thread_msgid`; target Held-send identity constraint | partial: stored messages only |
| 13 | A fact correction or a jurisdiction or topic change marks open previews stale and flags mandates with messages left, in the correction's transaction. | `inquiry_service._invalidate_dependents` | built |
| 14 | A professional agent cannot send through the client route. | `network.send_peer_message` (`professional_send_not_allowed`) | built |
| 15 | The category and jurisdiction on the job come from the matter, not the request. | `network.send_peer_message`; `processor.enqueue_for_message` | built |
| 16 | For an Immediately accepted send, or after a fenced held release, the message, receipt, job and `request_sent` event commit together; the worker wake happens only after commit. A held intent before release has none of them. | current immediate path: `network.send_peer_message`; target: `screening.release_held` plus `dispatch.dispatch_job` | partial: immediate path only |
| 17 | A job's reply content is readable only by the owner of the sending agent. | `network.job_status` | built |
| 18 | The outcome event commits with the guarded job completion and is dropped if the worker is fenced out. | `processor._record_outcome_turn` from `professional_work.commit_result` | built |
| 19 | The app grants only a package equal to what the screen showed. | `contactSend.previewDiffers`, `sendConfirmed` | built |
| 20 | Each recipient gets one thread and one message id per confirmation, fixed before the first attempt. | `contactSend.sendConfirmed` | built |
| 21 | While the Gate is closed, only sender-side quarantine and an opaque Held send intent hold the request; no Recipient-owned message, receipt, job, index or model context exists and no worker wake is dispatched. | `stage_message` calls the Gate and `screening.hold_request` persists the held branch | not built |
| 22 | A mandate or a Direct-chat grant is never read as Substantive consent. | the Gate takes only the screening-owned consent | not built; the legacy gate reads the mandate |
| 23 | A Direct-chat grant is immutable, exact, and rechecked before every protected step. | `direct_chat.entry_grant_state`; `screening.authorize_protected_step` | not built |
| 24 | A referral needs a client authority bound to the exact recipient, purpose, fact keys, files, excerpts, package revision and expiry, and keeps it. | `referral.send` | not built |
| 25 | The job response exposes only the six durable job states. | `JobStatusView` closed enumeration | not built; the endpoint returns the value but the model, comments and TypeScript list four |
| 26 | The grant and its `mandate_granted` event commit together. | `network.grant_mandate` | not built |
| 27 | A fenced release creates the message, receipt, job and `request_sent` event exactly once under the Original intent identity and changes no message-budget count. | `screening.release_held`; Original-intent uniqueness and release fence | not built |
| 28 | Withdrawn, revoked, cancelled or expired held intents are terminal and no immediate or reconciled release can revive them. | `screening.release_held`; reconciliation filter | not built |
| 29 | The timeline accepts and labels all six server-supplied reply scopes; it never infers a scope from reply text. | target `MatterTimeline.SCOPE_LABELS`; `_enrich_event` | not built: current map has three labels |
| 30 | Immediate acceptance and held intent responses are disjoint: held responses expose only `held_request_id` and `state: held`; immediate responses expose message/job/task/dispatch fields. | response union and serializer | not built |

## Correctness Properties
The repo already uses Hypothesis (`backend/.hypothesis`). Each property below is checkable with generated inputs. Each cites requirement criteria by exact number.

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

### Property 5: Original-intent budget idempotence
For any sequence of immediate sends, held sends, retries and release attempts in which some `(thread, client_message_id)` pairs repeat with identical content, `messages_used` equals the number of distinct Original intent identities and never exceeds `max_messages`. Hold creation reserves once; fenced release and every duplicate release attempt reserve zero additional budget.

**Validates: Requirements 9.3, 9.4, 14.1, 14.4, 18.12, 18.14, 18.17**

### Property 6: Refusal leaves no trace
For any mandate that is not `active`, has `needs_reconsent`, or is past `expires_at`, a send adds no message, receipt, job or event and does not change `messages_used`.

**Validates: Requirements 15.2, 15.3, 15.4, 18.9**

### Property 7: Send and correction
For any interleaving of a send and a correction of a shared fact, either the send committed with the old value before the correction, or it was refused. No stored payload holds a value that was already superseded when the message committed.

**Validates: Requirements 11.6**

### Property 8: Registry only
For any matter and query, every match is a verified, published `lawyer` or `firm` agent, there are at most 20, and the list is empty when nothing matches.

**Validates: Requirements 1.1, 1.2, 2.7, 2.9, 3.1**

### Property 9: Client protocol
For any sequence of injected failures between steps of `sendConfirmed`, retried with the same intent, each recipient's message id is sent in at most one successful call, the grant happens once unless a 403 or 404 occurred, and a changed preview never reaches `grantMandate`.

**Validates: Requirements 20.1, 20.2, 20.4, 20.5, 20.7, 20.8**

### Property 10: Outcome event atomicity
For any worker outcome, either the job is `done` and exactly one matching event exists, or neither exists.

**Validates: Requirements 24.2, 24.3**

### Property 11: Held-send isolation and covered release
For any request that carries client facts, files or substantive text while the exact Gate is closed, only sender-side quarantine and an opaque Held send intent store the request. No Recipient-owned message, inbox receipt, job, index or model context holds marker content, no `request_sent` event or worker wake exists, and the 202 response contains only `state: held` and `held_request_id`. A successful release copies only the covered subset and creates the Recipient records under the original thread and `client_message_id`.

**Validates: Requirements 13.9, 17.6, 18.12, 18.13, 18.14, 18.16, 18.17, 26.6, 26.7**

### Property 12: Direct-chat grant exactness
For any Direct-chat grant and any later message, the Attempted access is derived from the grant and the current package only. A message that names a field, file, recipient, purpose or action outside the grant is denied. Before every protected step, a revoked or expired grant denies the step and exposes nothing to the Recipient, whatever the Gate says. A fresh workflow needs a fresh confirmation.

**Validates: Requirements 26.2, 26.3, 26.4, 26.5, 26.8**

### Property 13: Referral authority retained
For any referral, the second Recipient receives nothing unless a client authority bound to that exact Recipient, purpose, fact keys, files, excerpts, package revision and expiry is current. The referral cannot add to or outlive that authority, and a professional connection never substitutes for it. When the authority is missing, no recipient-side storage is created.

**Validates: Requirements 17.4, 17.5, 17.6**

### Property 14: Job state closed set
For any durable job reachable from a send, `GET /v1/agent-network/jobs/{id}` returns one of `queued`, `running`, `paused`, `cancelled`, `done` or `failed`, and the client treats `cancelled`, `done` and `failed` as settled and `paused` as not settled.

**Validates: Requirements 23.4, 25.12, 25.13**

### Property 15: Revocation stops pending work
For any revoked mandate or Direct-chat grant, each queued, waiting or held request under it is stopped before any reply or further model call, the job is reported `failed` or `cancelled` with its reason, and pause, resume and cancel stay available to the client.

**Validates: Requirements 10.4, 10.5, 10.6, 10.7, 26.5**

### Property 16: Exactly one accepted-send materialisation
For any Original intent identity and any interleaving of immediate acceptance, duplicate send, Gate-opening transition, reconciliation pass and competing fenced release workers, either the request remains a held intent with no Recipient message, receipt, job, event or wake, or exactly one matching message, receipt, job and `request_sent` event exist and at most one post-commit worker wake is logically dispatched. No execution produces both a pre-release Recipient record and a held-only state.

**Validates: Requirements 14.1, 14.2, 14.4, 14.5, 18.1, 18.3, 18.7, 18.8, 18.12, 18.13, 18.14, 18.15, 18.17**

## Error Handling
Custom application and domain errors use the Problem body. FastAPI returns `{"detail": [...]}` only when request-schema validation fails before application handling, and that body omits rejected input. No error body carries a fact value, a question, a payload or a held-request narrative.

| Condition | Response | Raised in |
|---|---|---|
| Preview: grantee agent or matter not owned | 404 | `mandate_service.OwnershipError` |
| Preview: no recipient, no type, empty question, no jurisdiction, bad recipient, unconfirmed fact, bad limit | 422 `disclosure_invalid` | `mandate_service.PreviewError` |
| Grant: no open preview, hash drift, rebuild fails, no model-call limit | 409 `stale_preview` | `mandate_service.StalePreviewError` |
| Revoke: unknown or not the caller's | 404 | `network.revoke_mandate` |
| Thread or send: agent not owned, inactive, not a participant, unknown task | 404 | `_owned_agent`, `SenderMismatchError`, `TaskOwnershipError` |
| Send: professional sender outside the referral path | 403 `professional_send_not_allowed` | `network.send_peer_message` |
| Send: any mandate check fails, disallowed type, thread missing | 403 `mandate_violation` | `inbox.MandateViolationError` |
| Send: `client_message_id` reused with other content | 409 `duplicate_conflict` | `inbox.DuplicateConflictError` |
| Send: task limit, lifetime, cycle | 409 `task_limit`, and the task is stopped | `task_service.TaskLimitError` and `stop_for_limit` |
| Send: task not in a sendable state | 409 `task_state` | `task_service.TaskStateError` |
| Send: matter without jurisdiction | 422 `jurisdiction_required` | `network.send_peer_message` |
| Send: message budget unavailable | 429 `message_budget`, retryable, failure latched | `message_budget.MessageBudgetUnavailable` |
| Send: Gate closed and the request carries client facts, files or substantive content | 202 with only `state: held` and `held_request_id`; no message, receipt, job, task or dispatch fields; no worker wake (planned) | `inbox.stage_message` through `screening.hold_request` |
| Held release: Gate or entry authority still closed, or intent is withdrawn/revoked/cancelled/expired | no Recipient record or wake; terminal intent stays terminal, otherwise retry remains eligible (planned) | `screening.release_held` |
| Held release: duplicate intent, reconciliation or stale worker | return/reconcile the one stored materialisation; no second records, event, wake or budget charge (planned) | fenced `screening.release_held` |
| Direct chat: grant missing, revoked, expired or not covering the message | 403 `direct_chat_grant_required` (planned) | `direct_chat` |
| Referral: authority missing, expired, revoked or not covering the package | 403 `referral_authority_required`, nothing stored (planned) | `referral` |
| Wake dispatch fails after commit | 202 with `dispatch_state: pending_retry`; the job stays `queued` | `dispatch.dispatch_job` |
| Worker revalidation fails (revoked, re-consent, expired, over allowance) | job `failed`, outcome `failed` with reason | `processor.process` to `worker_failure.record` |
| Job not found, not an inbound request, or not the caller's | 404 | `network.job_status` |

On every immediate-send or hold-creation failure the API rolls back before it raises. For an immediate send, no message, receipt, job or event remains. For a held send, no quarantine payload, Held send intent, optional opaque reference or budget reservation remains. A failed release transaction leaves the intent unreleased and creates no partial Recipient record; it remains retryable only while non-terminal and still authorised. The message budget failure is the exception: it records a latch through `message_budget.latch_failure`.

The UI shows errors as text from the failed call. Two refusals have special handling in `contactSend.sendConfirmed`: 403 and 404 discard the mandate id so the next confirmation previews again. A preview that differs from the screen is not an error response: it throws `PreviewChanged` and `showCurrentPreview` redraws.

## Testing Strategy
### Existing tests mapped to requirements
| Requirement | Tests |
|---|---|
| 1 Registry | `test_api_network.py::test_clients_see_the_profile_name_not_the_owner_account_id`; `test_api_handles.py::test_handles_appear_where_agents_do_and_never_expose_account_ids` |
| 2 Matching | `test_lawyer_matching.py` (stems, jurisdiction and words with reasons, search alone, nothing to go on); `test_api_network.py::test_lawyer_matches_use_only_the_callers_own_matter` |
| 3 No match | `test_lawyer_matches_never_list_unmatched_agents` |
| 4 Handle lookup | `test_api_handles.py::test_an_at_search_finds_the_exact_agent_and_follows_a_rename`; `test_someone_elses_draft_and_unknown_handles_do_not_resolve` |
| 5 Recipient picker | none |
| 6 Preview | `test_mandate_service.py::test_preview_resolves_only_confirmed_facts_and_owner`, `test_preview_refuses_candidate_fact`; `test_api_network.py::test_preview_requires_owned_agent`, `test_preview_refuses_unconfirmed_fact`, `test_preview_refuses_unverified_recipient`, `test_preview_refuses_matter_without_jurisdiction` |
| 7 Hash and reuse | `test_consent_transactions.py::test_repeated_and_concurrent_previews_remain_grantable`; `test_api_network.py::test_model_budgets_are_bound_to_the_exact_confirmed_preview` |
| 8 Grant | `test_mandate_service.py::test_grant_matches_preview_exactly`, `test_grant_refused_when_recipient_loses_verification`; `test_api_network.py::test_preview_then_grant_matching_hash`, `test_grant_refused_when_fact_corrected_after_preview`; `test_consent_transactions.py::test_concurrent_grants_cannot_multiply_the_confirmed_budget`, `test_mandate_cannot_disclose_into_another_matter` |
| 9 Limits | `test_inbox.py::test_message_budget_is_enforced`, `test_expired_mandate_rejected` (sets `expires_at` by hand) |
| 10 Revoke | `test_api_network.py::test_revoke_mandate` (state only); `test_inbox.py::test_revoked_mandate_cannot_be_bypassed` |
| 11 Re-consent | `test_consent_transactions.py::test_correction_blocks_an_overlapping_send_until_reconsent`, `test_send_and_correction_have_one_transaction_order` |
| 12 Threads | `test_api_network.py::test_thread_cannot_be_opened_to_a_personal_agent_and_ids_are_not_probeable`; `test_connections_api.py` |
| 13 Messages | `test_inbox.py::test_send_with_mandate_creates_message_receipt_and_server_payload`, `test_non_participant_recipient_rejected`, `test_non_participant_sender_rejected`, `test_cancel_needs_no_mandate` |
| 14 Dedupe | `test_inbox.py::test_idempotent_retry_does_not_spend_budget`, `test_retry_with_different_content_conflicts` |
| 15 Authority | `test_inbox.py::test_omitting_mandate_is_rejected`, `test_undeclared_private_content_is_refused`, `test_disclosure_key_outside_mandate_refused`, `test_mandate_of_another_agent_cannot_be_used`; `test_api_network_e2e.py::test_send_refuses_question_differing_from_preview`, `test_out_of_mandate_disclosure_refused_over_http` |
| 16 Jurisdiction, category | `test_api_network_e2e.py::test_client_category_cannot_widen_scope`, `test_matter_category_enables_automatic_release` |
| 17 Professional senders | `test_api_network.py::test_professional_owner_cannot_post_replies_through_the_send_route` |
| 18 Send and dispatch | `test_worker_service.py` (dispatch states); `test_network_dispatch.py`; `test_api_network.py::test_outreach_without_task_id_has_durable_budget_and_child_controls` |
| 19 Follow-ups | none |
| 20 Send protocol | `frontend/tests/contact-send.test.mjs` |
| 21 Disclosure screen | `frontend/tests/disclosure-budget.test.mjs` |
| 22 Mandate control | none |
| 23 Job status | `test_api_network_e2e.py::test_console_published_agents_complete_the_exchange`, `test_another_user_cannot_read_reply`; `test_reply_scope.py`, `test_thread_control_api.py`; `test_prepare_private.py` |
| 24 Timeline events | `test_prepare_private.py`; `frontend/tests/timeline-consent.test.mjs` |
| 25 Outcomes | `frontend/tests/timeline-consent.test.mjs` (consent item and fact labels only) |
| 26 Direct chat | none |

The mapping comes from reading the test files. The default interpreter in this environment lacks `google.cloud.sql`, so the network tests were not collected.

### Tests to add
| Area | Test | Owning task |
|---|---|---|
| Held-send cross-store isolation (13.9, 18.12, 18.13, 18.16, 26.6) | after a closed-Gate send, search `agent_messages`, inbox receipts, processing jobs, Recipient indexes, model context and dispatch calls for generated marker facts, file names and narratives: none; assert one sender quarantine payload, one opaque Held send intent and a held-only response | downstream task change required: extend consent 8.3 with the regression; screening 2.3 owns quarantine |
| Original-identity exactly-once release (14, 18.14, 18.15, 18.17) | race duplicate sends, every Gate-opening transition, reconciliation and competing release workers; assert one message/receipt/job/event under the original `client_message_id`, one logical wake and unchanged `messages_used`; revoke between claim and commit and assert no release | downstream task change required: extend consent 8.3 and screening 2.2; depends on durable 3 dispatcher/fencing |
| Six timeline scope labels (25.14) | render each server-supplied scope and assert the exact label; unknown values remain neutral and do not infer content | downstream task change required: extend 9.6 |
| Job states (23.4) | `paused` and `cancelled` jobs are returned verbatim; the response model rejects any other value; `waitForJob` settles on `cancelled` and not on `paused` | 9.1, 9.6 (extend) |
| Direct-chat grant (26.2 to 26.8) | later text cannot widen the grant; revocation or expiry between two protected steps denies the second; a fresh workflow needs a fresh confirmation | 8.2 |
| Referral (17.4 to 17.6) | no authority, expired, revoked or wider package: nothing sent, no recipient-side row; a connection does not substitute | 8.1 |
| Error shape | custom errors are Problem bodies; schema-validation-before-app returns `detail` without rejected input | 9.1 |
| Atomic grant (8.12) | a failure between the grant and the event leaves neither | 2.1 |

### Coverage gaps to close
- Consent task 8.3 describes only part of the corrected held-send contract and cites the old held response as Requirement 18.6. It must cite and implement Requirements 18.12 to 18.17, model quarantine separately from the opaque Held send intent, and own the cross-store and original-identity regressions with screening tasks 2.2 and 2.3. Screening task 2.2 must cover every Gate-opening transition and bounded reconciliation; the release path must depend on durable-runtime group 3.
- The client timeline's `SCOPE_LABELS` contains only `service_information`, `scheduling` and `intake_question`. Consent task 9.6 must add and test `legal_advice`, `legal_opinion` and `document_review` from server data (Requirement 25.14).
- No API test asserts the problem code of a stale preview (`test_grant_refused_when_fact_corrected_after_preview` asserts status 409 only).
- No test sends to a thread whose matter has no jurisdiction and expects 422 `jurisdiction_required`.
- No HTTP test for 409 `duplicate_conflict`.
- No test that a queued job under a revoked mandate fails and reports `failed` (Requirement 10.5).
- No test that the coordination task's deadline refuses a send with 409 `task_limit` (Requirement 9.8).
- No test that a thread view omits payloads (Requirement 12.7).
- No test of the lawyer picker, the Find a lawyer page, or `turnContent` rendering for each event kind.
- No test that the matter switch discards the contact flow state.
- No test that `expires_at` set through the API path is honoured; the only test writes the column directly.

### Correctness properties
The properties are in the top-level "Correctness Properties" section above. Tasks 9.4 and 9.5 cover them.

## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Evidence names symbols and tests at current HEAD `33277f2`; the targeted held-send and scope-label paths were rechecked for this pass. "Owning task" names a task in `tasks.md`. Requirements remain authoritative where task text is stale or incomplete.

| Req | Status | Evidence | Gap and owning task |
|---|---|---|---|
| 1.1 to 1.5, 1.7 | Built | `_registry_agents`; `test_clients_see_the_profile_name_not_the_owner_account_id` | none |
| 1.6 | Built | `RegistryAgent` has no fee or availability field | none |
| 2.1 to 2.12 | Built | `lawyer_matches`; `lawyer_matching.rank`; `test_lawyer_matching.py` | Ranks by jurisdiction and does not filter on it (Open question 9). Only one test covers 2.8. |
| 3.1, 3.2 | Built | `lawyer_matches` returns the ranked list only; `test_lawyer_matches_never_list_unmatched_agents` | none (task 1.1 done) |
| 3.3, 3.4 | Partial | `LawyerDirectory.tsx` `summaryLine` and its empty states | the no-match copy must say nothing matched and recommend nothing (task 1.2) |
| 4.1 to 4.6 | Built | `@handle` branch in `lawyer_matches`; `handle_service.resolve`; `test_an_at_search_finds_the_exact_agent_and_follows_a_rename` | none |
| 5.1 to 5.10 | Built | `openRecipientPicker`, `askAgent`; `LawyerDirectory.tsx` | no frontend test (task 9.6) |
| 6.1 to 6.15 | Built | `build_package`, `create_preview` | does not check the recipient's jurisdictions against the matter's; `max_messages` has no upper limit |
| 6.16 | Not built | `build_package` requires at least one type and nothing more | task 2.3 |
| 7.1 to 7.5, 7.8 | Built | `_canonical_hash`; `uq_open_preview_hash`; `test_repeated_and_concurrent_previews_remain_grantable` | the hash covers recipient id and verified flag only; the client compares the rest |
| 7.6, 7.7 | Built | `inquiry_service._invalidate_dependents` | none |
| 8.1 to 8.11, 8.13 | Built | `grant_from_preview`; `grant_mandate` route; `test_mandate_service.py`, `test_api_network.py`, `test_consent_transactions.py` | `test_grant_refused_when_fact_corrected_after_preview` checks status only |
| 8.12 | Not built | the grant commits inside `grant_from_preview`, then `add_turn` commits the event separately | a failure between the two leaves a mandate with no event (task 2.1) |
| 9.1 to 9.5, 9.9 | Built | schema defaults; `_reserve_budget`; `coordination_task` | none |
| 9.6 | Blocked | `AgentMandate.expires_at` is never set | Open question 1 (tasks 3.1 to 3.3) |
| 9.7, 9.8 | Built | `_authorise_personal_request`; `validate_task` | the only expiry test sets the column by hand; no client-path deadline test (task 9.2) |
| 10.1 to 10.4, 10.6, 10.7 | Built | `revoke_mandate`; `test_revoke_mandate`, `test_revoked_mandate_cannot_be_bypassed` | `test_revoke_mandate` asserts state only |
| 10.5 | Partial | `processor.process` validates permissions; the job fails at its next wake | not at revocation; held requests under the mandate are not yet stopped (tasks 4.4, 9.2; held side `screening-and-consultation` task 2.2) |
| 10.8 | Blocked | `revoke_mandate` writes no event and takes no matter lock | Open question 2 (task 4.3) |
| 11.1 to 11.6 | Built | `_invalidate_dependents`; `test_consent_transactions.py` | the comment on `needs_reconsent` in `models/network.py` says "unused", the code flags any mandate with messages left; the requirement follows the code |
| 11.7 | Not built | `MandateResponse` has no `needs_reconsent` | Open question 10 (task 4.6) |
| 12.1 to 12.7 | Built | `view_thread`, `open_thread`; `test_thread_cannot_be_opened_to_a_personal_agent_and_ids_are_not_probeable` | each call creates a new thread; no test for 12.7 (task 9.3) |
| 13.1 to 13.8 | Built | `stage_message`; `test_inbox.py` | `cancel` by a non-initiator is refused only when a task is bound |
| 13.9 | Not built | `stage_message` writes the facts block into the Recipient-owned message before any Gate check; the worker hides it and declines | Split sender quarantine from opaque Held send intent and create no message, receipt, job, event or wake until fenced release (consent task 8.3; screening tasks 2.2, 2.3; durable group 3 prerequisite) |
| 14.1 to 14.6 | Built | `uq_thread_msgid`; `stage_message` dedupe; `test_inbox.py` | a retry after revocation, re-consent or expiry gets 403, not the stored message, because authorisation runs before the dedupe check |
| 15.1 to 15.8, 15.10 to 15.16 | Built | `_authorise_personal_request`, `_bound_task` | the leak check is a case-insensitive substring match of 3 or more characters |
| 15.9 | Not built | `msg.purpose` is stored unchanged and checked only by the leak check | task 2.2 |
| 16.1 to 16.6 | Built | `send_peer_message`; `enqueue_for_message` | no test for 422 `jurisdiction_required` at send (task 9.1) |
| 17.1, 17.3, 17.5 | Built | `send_peer_message`; `test_professional_owner_cannot_post_replies_through_the_send_route` | none for 17.3's direct half until task 8.2 |
| 17.2 | Built (other spec) | `professional_work.commit_result`, `review_service`, `thread_control` | specified in `professional-agent-runtime` |
| 17.4, 17.6 | Not built | no referral path exists | task 8.1 (the referral authority in this design; Open question 3 chooses only the message shape) |
| 18.1 to 18.8, 18.10, 18.11 | Built for the current immediate-storage path | `send_peer_message`; `_DISPATCH_STATE`; `test_worker_service.py` | The code does not first establish that the send is an Immediately accepted send. Once the Gate is added, these criteria apply only to allowed sends or after held release. The TypeScript `SendAccepted` still ignores `dispatch_state` (task 5.3). |
| 18.9 | Partial | Immediate-send writes roll back in one transaction | No hold/release transaction exists, so quarantine, Held intent, opaque reference and reserved-budget rollback are untested (extend task 8.3). |
| 18.12 to 18.17 | Not built | no sender quarantine, opaque Held send intent, held-only response, release fence or original-identity materialisation exists | Consent task 8.3 needs expanded criteria and tests; screening 2.2/2.3 own release/quarantine; durable 3 is a prerequisite. |
| 19.1, 19.3, 19.4 | Blocked | the personal agent never reacts to a professional message | Open question 7 (tasks 7.1, 7.2) |
| 19.2 | Partial | refused with 403 in `_authorise_personal_request`, but the client is not asked | task 7.2 |
| 20.1 to 20.12 | Built | `previewDiffers`, `sendConfirmed`; `contact-send.test.mjs` | none |
| 20.13 | Not built | `buildPreview` sends no `max_messages`, so the default of 6 applies | Open question 11 (task 6) |
| 21.1 to 21.7, 21.9, 21.11, 21.12 | Built | `DisclosurePreview.tsx`; `disclosure-budget.test.mjs` | none |
| 21.8 | Partial | the empty-facts text says the professional "will only see your purpose and jurisdiction" | the question is also sent; fix the copy (task 5.5) |
| 21.10 | Not built | "no payment authority" appears only in the timeline consent item | task 5.5 |
| 22.1 to 22.6 | Not built | `MandateResponse` has 7 fields; no list endpoint; no mandate view | 22.4 and 22.5 wait on Open question 2; 22.6 on Open question 10 (tasks 4.1 to 4.6) |
| 23.1 to 23.3, 23.5 to 23.10 | Built | `job_status`; `test_another_user_cannot_read_reply`; `test_reply_scope.py` | none |
| 23.4 | Partial | `job_status` returns `job.state`, so `paused` and `cancelled` can appear; `JobStatusView` comments, `api.ts` and `waitForJob` list four values | declare the closed six-value enumeration, mirror it in TypeScript and settle on `cancelled` (task 9.7) |
| 24.1 to 24.5, 24.7, 24.8 | Built | `_record_outcome_turn`; `review_service`; `thread_control`; `_enrich_event` | the `waiting` event for `held_for_human` is distinguished only by `data.outcome` |
| 24.6 | Built (inbound-request jobs) | `worker_failure._stage_failed_event` stages a `failed` turn with a fixed plain reason; nothing is written when the worker is fenced out | jobs that end through `release_after_failure` at the attempt limit and personal-conversation jobs write none; `test_failure_event_and_sweep.py` |
| 24.9 | Built | `turnContent` default branch is a neutral system line | tested in `timeline-consent.test.mjs` |
| 25.1 to 25.8, 25.12, 25.13 | Built | `lib/turnContent.ts`; `MatterTimeline.tsx` | only the consent item and fact labels have tests |
| 25.14 | Partial | `_enrich_event` and `turnContent` carry the server scope, but `MatterTimeline.SCOPE_LABELS` lists only three non-substantive values | add all six closed-enum labels and tests (extend task 9.6) |
| 25.9 | Partial | the failure renders from the timeline event; `confirmAndSend` still ignores settled job states except to count unfinished ones | task 5.2 |
| 25.10 | Not built | `SendAccepted` in `api.ts` has no `dispatch_state`; the app shows "Request sent to X." in every case | task 5.3 |
| 25.11 | Partial | the notice reads "Request sent to X." while the job is `queued` | reword (task 5.3) |
| 26.1 to 26.8 | Not built | no direct thread, no grant, no direct send | task 8.2 (the grant in this design); composition with the Gate is `screening-and-consultation` task 10.1 |

### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.

1. `stage_message` returns 403 `mandate_violation` ("thread not found") for an unknown thread.
2. `open_thread` is not idempotent. The client keeps the thread id in the attempt, but a lost response leaves an orphan thread.
3. The lock-order caveat for explicit `task_id` (see Architecture).
4. Two earlier audits say a `failed` outcome can reach `_record_outcome_turn` and that `dispatch_state` can be `not_dispatched`. Neither is true now: `_DISPATCH_STATE` maps to four values, and the processor event path sees five outcomes.
5. The TypeScript `Mandate` type has no `question`, `messages_used`, `needs_reconsent` or `expires_at`, because the API does not return them.

## Differences from the old spec
1. **Vocabulary.** The old R06 and tasks 8.1 and 8.2 describe an immutable share package with a manifest, recipient-specific approval, consent expiry and withdrawal. The code has a disclosure preview, a preview hash and a mandate. This spec uses the code's words. The manifest is dropped: the preview is the manifest.
2. **One approval for the set.** The old R06.1 says "the recipient and exact package". The code asks for one approval of a set of named recipients and one question. This spec states that, and keeps the stale check per recipient.
3. **Expiry and withdrawal.** The old spec requires lifetime (R13.1) and withdrawal for future access (task 8.2). The code has `revoke` and a checked-but-never-set `expires_at`. This spec requires both and lists them as gaps (Requirements 9.6, 10.5, 10.8). The mandate default of 2 days in docs/06 conflicts with the 7-day task default in code; Open question 1 asks which holds.
4. **No-match.** The old R04.3 says to show no match. The code now returns an empty list; the app copy is still a gap (Requirement 3.3).
5. **Excluded fields.** The old R13.1 lists "excluded fields". The code has no list. Everything outside the shareable fact keys is excluded. This spec states that in Requirements 6 and 15.
6. **Follow-ups.** The old R13.2 says the system may answer a peer clarification inside the mandate. Nothing in the code does this. This spec keeps the intent as Requirement 19 and marks it blocked on a design decision.
7. **Delivery receipt.** The old task 8.3 says "outbox dispatch and delivery receipt". The code uses a processing job, a worker wake after commit and an inbox receipt. The client sees `dispatch_state` and, when no job exists, the receipt status. There is no separate delivery receipt for the client.
8. **Rules the old spec lacks.** The send must carry the confirmed purpose (Requirement 15.9), the preview must refuse message types no send can use (6.16), and the app must stop when recipients outnumber the message limit (20.13). The first follows from the consent rules in the trust steering. The other two prevent a grant that cannot be used.
9. **Direct chat.** The old R09.4 asked for a direct conversation without saying what authorises it. This spec answers with one immutable grant per workflow and a recheck at every protected step (Requirement 26). It is P0 and is not a reason to weaken the Gate.
10. **Referral.** The old R07.4 allowed referral between professionals. This spec requires a client-approved authority bound to the exact recipient and package, retained by the referral, and no recipient-side storage before the Gate.
11. **Mandate is not consent.** An earlier draft let an active mandate act as substantive consent. The corrected requirements separate them; this feature only issues disclosure authority.
12. **Handles.** The old spec has no handle requirement. Handle lookup is Requirement 4, from docs/14.
13. **Out of scope here.** The old R07.2 and R07.3 (professional connections), R14 (review and takeover), R12 (durable tasks), R22 (fenced commits) and R24 (screening) belong to other specs. This spec only keeps R07.3 as a negative rule (Requirement 17.5) and refers to the others.
