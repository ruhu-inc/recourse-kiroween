# Design Document
## Overview
This design covers conflict screening, the separate substantive consent, the gate they form, and the consultation workflow that follows. It describes the code as it is at HEAD `a081e76`, then lists where the code is behind the requirements. It absorbs docs/09 section 7 (the enquiry-to-consultation workflow) and docs/11 section 3 (conflict screening before professional disclosure). Those two sections can be retired once this spec is accepted. The steps of docs/09 section 7 that belong to the runtime (steps 1 to 8) stay in `professional-agent-runtime`.
The design has two halves. The first half is built. The second half is not.
1. **Screening and the gate (built).** `app/services/screening.py` holds a state machine, a minimal party package, the client's screening-only consent, the human screener's decisions and the gate `substantive_access`. `app/api/screening.py` exposes it. Three tables hold the data. 38 tests cover it. No screen in the app uses it, no job sweeps expired rows, and the gate misses three of the invalidation rules in Requirement 9.
2. **Consultation and export (not built).** Nothing in the code creates a consultation request, a final client package, a professional's decision, a terminal status or an export. The code has the word only in the delegation vocabulary (`accept_consultation_request`, `prepare_consultation`) and the accepted message type `proposal`. This design proposes the shape of this half and marks every piece as planned.
The decision this design makes about the gate: `screening.substantive_access` is the one source of truth. Callers do not copy its logic. Today it has four callers (`professional_agent.screening_hold`, `reply_scope.require_for`, `thread_control`, and through `reply_scope` the review and human-reply routes). Every new reader of client material calls it.
## Architecture
### Sequence: screening, consent, gate (built, except where marked)
```mermaid
sequenceDiagram
    autonumber
    actor C as Client
    participant API as Backend API
    participant DB as Cloud SQL
    actor S as Screener (conflict_screen)
    participant W as Worker (professional runtime)
    C->>API: POST /v1/inquiries/{id}/conflict-screenings/preview (recipient, parties)
    API-->>C: package, package_hash, excluded list (nothing stored)
    C->>API: POST /v1/inquiries/{id}/conflict-screenings (hash, client_request_id)
    API->>DB: lock matter; rebuild package; compare hash
    API->>DB: insert screening(requested) + consent + event (one commit)
    API-->>C: 201 status requested
    Note over S: no notification is sent (Open question 6)
    S->>API: GET /v1/conflict-screenings/inbox (ids and counts only)
    S->>API: GET /v1/conflict-screenings/{id} (package with names)
    S->>API: POST .../decisions start_review, then clear (reason, valid_days, expected_revision)
    API->>DB: lock screening; check permission; transition; event; commit
    C->>API: mandate preview and grant (consent-and-agent-network)
    Note over C,DB: the active mandate is the substantive consent today (Open question 1)
    W->>DB: substantive_access(matter, recipient): live rows, database time
    DB-->>W: allowed only if cleared + unexpired + consent unrevoked + mandate active
```
### Sequence: consultation (planned, not built)
```mermaid
sequenceDiagram
    autonumber
    actor C as Client
    participant PA as Personal agent
    participant API as Backend API
    participant DB as Cloud SQL
    participant OB as Outbox dispatcher
    actor P as Assigned professional
    PA->>DB: prepare brief (private, current confirmed facts)
    C->>API: preview consultation package (recipient, fields, purpose, revision)
    C->>API: approve (package hash, revision)
    API->>DB: revalidate gate; one commit: approval + outbox intent (stable action id)
    OB->>DB: claim (fenced), revalidate approval, gate, recipient, cancellation
    OB->>DB: write package into recipient inbox; receipt
    P->>API: accept / decline / request_information (bound to package hash)
    API->>DB: one commit: decision + client-visible event
    API-->>C: terminal status (accepted_request is not a booking)
```
### Lock order
The code already locks the matter before the screening on a request (`request_screening` calls `_matter(lock=True)`, then locks open screenings for the matter and Recipient). A decision locks the screening, then checks the screener's membership with a read lock (`can_act_for_agent(lock=True)`). A planned consultation approval takes the matter, then the screening rows through the gate read, then the package. The sweep takes screenings with `SKIP LOCKED`.
## Components and Interfaces
### Endpoints (built)
All are in `app/api/screening.py`. Bodies are parsed by hand so a validation failure never echoes a party name. Every body forbids extra fields.
| Method and path | Caller | Result |
|---|---|---|
| `POST /v1/inquiries/{matter_id}/conflict-screenings/preview` | client | package, hash, excluded list; stores nothing |
| `POST /v1/inquiries/{matter_id}/conflict-screenings` | client | 201 new, 200 replay; client view with `replayed` |
| `GET /v1/inquiries/{matter_id}/conflict-screenings` | client | the caller's last 50 Screenings for the matter |
| `GET /v1/conflict-screenings/inbox` | screener | open Screenings, no names, limit 1 to 100 (default 50) |
| `GET /v1/conflict-screenings/{id}` | client or screener | client view first; else screener view with the package |
| `POST /v1/conflict-screenings/{id}/withdraw` | client | client view |
| `POST /v1/conflict-screenings/{id}/decisions` | screener | id, state, revision, expiry |
### Endpoints (planned, not built)
Proposed names. None exists.
| Method and path | Caller | Purpose |
|---|---|---|
| `POST /v1/inquiries/{id}/consultation-packages/preview` | client | the exact package for one Recipient |
| `POST /v1/consultation-packages/{id}/approve` and `/decline` | client | approval bound to hash and revision |
| `POST /v1/consultation-packages/{id}/withdraw` | client | before delivery |
| `GET /v1/inquiries/{id}/consultations` | client | requests and terminal statuses |
| `GET /v1/consultation-requests/inbox` | professional | pending requests, approved package only |
| `POST /v1/consultation-requests/{id}/decisions` | professional | accept, decline, request_information |
| `POST /v1/consultation-packages/{id}/exports` | person | manual export record and bundle |
### Services (built)
| Module | Role |
|---|---|
| `app/services/screening.py` | package, preview, request, withdraw, decide, sweep, views, inbox, gate |
| `app/models/screening.py` | three tables, state constants, `TRANSITIONS`, partial unique index, the human-clearance check |
| `app/services/authority.py` | `PERM_SCREEN = "conflict_screen"`, `can_act_for_agent`, `agents_user_can_act_for` |
| `app/services/reply_scope.py` | `require_for` and `ScreeningRequired`: the 409 `screening_required` for a Substantive scope |
| `app/services/professional_agent.py` | `screening_hold`: declines a request that carries facts when the gate is closed; called before the model and again at commit |
| `app/services/thread_control.py` | hides facts in the console when the gate is closed |
| `app/core/capabilities.py` | `substantive_responses()`: the fixed `gated` report |
| `app/api/reviews.py` | maps `ScreeningRequired` to 409 `screening_required` |
### Screening decisions
| Decision | From | To | Reason codes | Side effect |
|---|---|---|---|---|
| `start_review` | `requested` | `in_review` | none | none |
| `clear` | `in_review` | `cleared` | `no_conflict_found` | expiry set to database time plus 1 to 180 days (30 default) |
| `conflict` | `in_review`, `cleared` | `conflict` | `conflict_identified`, `cannot_act` | consent revoked |
| `needs_information` | `in_review` | `needs_information` | `need_party_identifiers`, `need_entity_relationships`, `need_role_clarification` | consent revoked |
| client withdraw | any active | `withdrawn` | `client_withdrew` | consent revoked |
| supersede | any active | `withdrawn` | `superseded_by_change` | consent revoked |
| lapse | any active past expiry | `expired` | `expired` | consent revoked |
### The gate
```
substantive_access(matter_id, recipient_agent_id):
    no matter id                       -> allowed false
    screening_ok: latest screening (by created_at) for matter + recipient is
                  cleared, decided by a human, expires_at > database time,
                  its consent is not revoked, recipient agent status is active
    consent_ok:   some mandate with matter_id, state active, needs_reconsent false,
                  naming the recipient, and expires_at empty or >= today's date string
    allowed = screening_ok and consent_ok
```
Callers and what they do with a closed gate:
| Caller | Closed gate means |
|---|---|
| `professional_agent.screening_hold` (only when the request carries a non-empty `facts` object) | decision `DECLINE`, mode `prohibited`, reason code `screening_required`; no model call; recomputed at commit unless a human takeover is active |
| `reply_scope.require_for` (review approve, human reply) | `ScreeningRequired`, API 409 `screening_required` |
| `thread_control` (console thread view) | the thread shows no facts |
| `capabilities.substantive_responses` | a fixed report, not a live check |
### Planned: consultation lifecycle
| State | Meaning | Next |
|---|---|---|
| `draft` | private brief, nothing shared | `awaiting_approval` |
| `awaiting_approval` | exact package shown to the client | `approved`, `declined_by_client`, `expired` |
| `approved` | approval and outbox intent committed | `dispatching`, `blocked`, `cancelled` |
| `dispatching` | fenced claim taken | `delivered`, `delivery_uncertain`, `blocked` |
| `delivered` | the Recipient's inbox acknowledged it | `accepted_request`, `declined_by_professional`, `information_requested`, `expired` |
| `information_requested` | question returned to the client | `awaiting_approval` (new revision) |
| `accepted_request` | the professional accepted the request | terminal; no booking, no engagement |
`blocked` and `cancelled` also cover revoked authority and an owner cancel. `delivery_uncertain` is reconciled under the original action identity (`durable-runtime` Requirement 13).
## Data Models
### ConflictScreening (`conflict_screenings`, built)
| Field | Notes |
|---|---|
| `matter_id`, `owner_user_id`, `recipient_agent_id` | one matter, one client, one Recipient |
| `client_request_id` | with `owner_user_id`, unique (`uq_screening_request`) |
| `state`, `revision` | state is one of eight; revision rises on every move |
| `package` (JSONB), `package_hash` | `{purpose, parties:[[role,name],…]}`; party names live only here |
| `expires_at` | 14 days when pending; the Screener's chosen validity when cleared |
| `decided_by_user_id`, `decided_at`, `reason_code` | set by a Screener's move |
| `consent_id` | the Screening consent row (a plain string, not a foreign key) |
Checks: `ck_screening_state`; `ck_screening_cleared_by_human` (state `cleared` needs `decided_by_user_id` and `expires_at`). Index `uq_screening_open_package`: unique on matter, Recipient and package hash where the state is `requested`, `in_review`, `needs_information` or `cleared`.
### ScreeningConsent (`screening_consents`, built)
`screening_id`, `grantor_user_id`, `recipient_agent_id`, `package_hash`, `purpose` (a check allows only `conflict_screening_only`), `revoked_at`.
### ScreeningEvent (`screening_events`, built)
Append-only. `screening_id`, `operation_id` (unique with the screening), `from_state`, `to_state`, `actor_user_id`, `actor_kind` (`client`, `screener`, `system`), `reason_code`, `resulting_revision`, `intent_hash`. No party data.
### Planned tables (not built)
| Table | Fields | Notes |
|---|---|---|
| `consultation_packages` | matter, owner, Recipient, revision, manifest (fields, source refs), package hash, state, approval time, approval expiry | immutable once approved; a change makes a new revision |
| `consultation_requests` | package id, outbox event id, action identity, delivery state, receipt id and time, terminal status | one per approved package |
| `consultation_decisions` | request id, decider, decision, reason code, package hash and revision, policy and configuration versions | append-only |
| `package_exports` | package id and hash, exporter, time, revisions, state (`exported`, `superseded`) | no `delivered` value |
| `screening_reads` | screening id, reader, time | audit of package reads (Open question 12) |
Table shapes are proposals. Open question 7 may replace them.
### Package hash (built)
`hash_payload({matter, recipient, purpose, parties})` with parties sorted by role and then case-folded name, duplicates dropped. The hash does not cover the matter's jurisdiction.
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | Only a human with `conflict_screen` for the Recipient can record any decision. | `screening._screener_screening`; `authority.can_act_for_agent` |
| 2 | No path writes `cleared` without a human actor. | `screening._transition` (actor kind `screener`); check `ck_screening_cleared_by_human` |
| 3 | The sweep and every lapse path write only `expired`. | `screening.expire_due`; `_lapse_if_due` |
| 4 | Expiry applies at once: the gate compares `expires_at` with database time on each call. | `screening._screening_ok`; `client_status`; `inbox` filter |
| 5 | A decision is idempotent on `operation_id` and guarded by `expected_revision`. | `screening._replayed`; `decide` |
| 6 | A screening request is idempotent on `client_request_id` and bound to the previewed hash. | `screening.request_screening` |
| 7 | The screening consent is its own row, limited to `conflict_screening_only`. | `ScreeningConsent` check `ck_consent_purpose` |
| 8 | Substantive access needs a cleared screening and a separate mandate-based consent. | `screening.substantive_access` |
| 9 | A client's changed package withdraws the earlier screening and revokes its consent. | `screening.request_screening` (supersede loop) |
| 10 | A conflict is reported to the client as `unavailable`. | `screening.client_status` |
| 11 | Party names are not in events, errors, logs or URLs. | `ScreeningEvent` columns; `api/screening._parse`; `_problem` |
| 12 | A non-screener, another firm and another client get the same 404. | `screening._screener_screening`; `ScreeningAccessError` → `not_found()` |
| 13 | A request that carries facts is declined without a model call when the gate is closed. | `professional_agent.screening_hold` (before the model and at commit) |
| 14 | A Substantive scope needs the gate when a review is approved or a human reply is sent. | `reply_scope.require_for` |
| 15 | The gate never reads the request. It reads matter and recipient from the thread. | `professional_agent.screening_hold` (reads `NetworkThread.matter_id`) |
Invariants for consultation, export and the three missing invalidations are requirements, not code, and are listed under gaps.
## Correctness Properties
The repo uses Hypothesis (`backend/.hypothesis`). Properties 1 to 8 describe built code and are checkable now. Properties 9 to 12 describe planned code and become checkable when it exists.
### Property 1: Human clearance only
For any sequence of API calls, service calls, sweeps and expiries, a Screening reaches `cleared` only through a `clear` decision by a user with `conflict_screen` for its Recipient, on a Screening in `in_review`.
**Validates: Requirements 1.5, 4.5, 5.1, 5.9, 8.2**
### Property 2: Both halves
For any state of screenings and mandates, `substantive_access.allowed` equals `screening_ok and consent_ok`. A closed half closes the gate, and neither half's row alone opens it.
**Validates: Requirements 1.6, 11.6, 12.1, 12.2**
### Property 3: Immediate expiry and withdrawal
For any Screening whose expiry is not in the future by database time, or whose consent is revoked, `screening_ok` is false on the same call, whatever the stored state and with no sweep run.
**Validates: Requirements 8.1, 8.3, 8.7, 12.3**
### Property 4: Binding to the package
For any change to the parties, roles or purpose after a preview, the request is refused with 409 `screening_stale`. For any changed package requested later, the earlier open Screening is withdrawn and its consent revoked.
**Validates: Requirements 3.1, 3.2, 9.1**
### Property 5: Idempotence
For any decision or request repeated with the same operation id and content, the result is the stored one and no second event is written. A reused id with other content is refused with 409 `screening_conflict`.
**Validates: Requirements 3.5, 3.6, 5.6**
### Property 6: Isolation
For any user who is not the matter's owner and not a Screener for the Recipient, every screening read and write answers 404 with the same body. For any two Recipients or two matters, a Clearance for one never opens the gate for the other.
**Validates: Requirements 1.6, 5.2, 6.4, 8.9**
### Property 7: No leak
For any party names, the names appear in no URL, log record, error body, event row, inbox listing or notice.
**Validates: Requirements 2.9, 4.7, 6.2, 7.7**
### Property 8: Terminal states stay terminal
For any sequence of decisions, a Screening in `conflict`, `expired` or `withdrawn` accepts no further move.
**Validates: Requirements 4.2, 4.3, 4.8**
### Property 9: Held means no model and no show
For any request that carries facts to a Recipient with a closed gate, no model is called and no facts reach the console.
**Validates: Requirements 13.1, 13.2, 12.7**
### Property 10: Exact package approval (planned)
For any change to a consultation package's Recipient, fields, purpose or revision after approval, delivery is refused and a new approval is required. For any approval, the delivered package equals the approved package byte for byte.
**Validates: Requirements 15.2, 15.4, 16.3, 16.7**
### Property 11: Single delivery (planned)
For any number of retries, restarts and competing workers, an approved package is delivered at most once and an uncertain delivery is reconciled and not resent.
**Validates: Requirements 16.1, 16.2, 16.4, 19.6**
### Property 12: Truthful status (planned)
For any consultation request, the status is `delivered` or later only after an acknowledgement, and no status creates an engagement, a booking or a calendar record.
**Validates: Requirements 18.2, 18.3, 18.4, 18.5**
## Error Handling
Bodies use the `Problem` shape `{code, message, retryable, correlation_id}` with the status as the HTTP status. Screening bodies are parsed by hand, so an invalid body is a `Problem` 422 `invalid_request` and not FastAPI's `{"detail": [...]}`. The messages are fixed strings with no party data.
| Condition | Response | Raised in |
|---|---|---|
| Body not valid JSON or wrong shape | 422 `invalid_request` | `api/screening._parse` |
| Party, role, count, recipient or `client_request_id` invalid; bad decision, reason code or validity | 422 `screening_input` | `screening.ScreeningInputError` |
| Matter or screening not the caller's; not a screener; unknown id | 404 `not_found` | `screening.ScreeningAccessError` |
| Package hash differs from the rebuilt package | 409 `screening_stale` | `screening.ScreeningStale` |
| Move not allowed; decision on an expired screening | 409 `screening_state` | `screening.IllegalTransition` |
| Operation or request id reused with other content; stale revision | 409 `screening_conflict` | `screening.ScreeningConflict` |
| Substantive scope without access (review approve, human reply) | 409 `screening_required` | `reply_scope.ScreeningRequired`, `api/reviews._scope_problem` |
| Missing reply scope | 422 `reply_scope_required` | `reply_scope.ReplyScopeRequired` |
| Request that carries facts, gate closed | job outcome `declined`, reason code `screening_required` | `professional_agent.screening_hold` |
Every mutation route commits once and rolls back on any `ScreeningError`. A decision on a lapsed screening raises `IllegalTransition` after the service flushed `expired`, and the route rolls that back. The next read still reports `expired`, because the gate and the views read the clock.
Planned codes (not built): 409 `consultation_stale` (package changed), 409 `consultation_state`, 409 `consultation_conflict`, 403 `consultation_not_permitted`, and 409 `export_not_permitted`. Names are proposals.
## Testing Strategy
### Existing tests mapped to requirements
`backend/tests/test_conflict_screening.py` has 38 tests. `backend/tests/screening_helpers.py::api_clear_screening` takes a matter through the real endpoints to `cleared`. No test carries a B09 to B12 label.
| Requirement | Tests |
|---|---|
| 1 Separate gate | `test_consent_alone_is_not_enough`; `test_screening_alone_is_not_enough`; `test_no_system_path_can_clear_a_screening`; `test_screening_is_per_recipient_and_per_matter` |
| 2 Package | `test_pre_screening_uploads_stay_owner_scoped` (asserts the package keys only); `test_http_flow_preview_request_replay_inbox_decide_status`; `test_http_errors_and_urls_never_carry_party_names` |
| 3 Approval | `test_request_is_idempotent_and_changed_package_is_stale`; `test_only_the_matter_owner_can_request`; `test_http_flow_…` |
| 4 States | `test_happy_path_through_every_state`; `test_other_outcomes`; `test_transition_table_has_no_way_out_of_terminal_states_or_back_to_start`; `test_illegal_transitions_from_requested_are_refused`; `test_terminal_states_cannot_be_decided_again` |
| 5 Decisions | `test_screener_decision_is_idempotent_and_revision_guarded`; `test_clearance_needs_a_reason_and_a_bounded_validity`; `test_only_a_member_with_the_screening_permission_can_decide`; `test_a_firm_can_revoke_a_clearance_it_gave`; `test_http_helper_clears_via_the_real_endpoints` |
| 6 Inbox | `test_http_flow_…` (inbox); `test_other_firms_and_other_clients_cannot_see_or_touch_a_screening` |
| 7 Client view | `test_a_conflict_is_reported_to_the_client_neutrally`; `test_party_names_never_reach_errors_events_or_logs` |
| 8 Expiry | `test_expiry_takes_effect_immediately_without_any_sweeper`; `test_client_withdrawal_revokes_a_clearance_immediately`; `test_sweeper_expires_pending_work_but_can_never_clear` |
| 9 Re-screen | `test_changed_parties_invalidate_the_earlier_clearance` (parties only) |
| 10 Pre-screen holds | `test_pre_screening_uploads_stay_owner_scoped` (weak, see gaps) |
| 11 Consent | `test_consent_alone_is_not_enough`; `test_both_open_the_gate_and_revoked_consent_closes_it` |
| 12 Gate | `test_both_open_the_gate_and_revoked_consent_closes_it`; `test_substantive_reply_needs_screening_and_consent_but_service_info_does_not`; `test_substantive_reply_is_allowed_when_both_conditions_hold`; `test_expiry_between_draft_and_approval_blocks_the_send`; `test_require_for_checks_both_halves_directly`; `test_professional_connections_never_confer_client_access` |
| 13 Held | `test_firm_model_gets_no_client_facts_without_screening`; `test_firm_model_runs_once_screening_and_consent_exist`; `test_service_queries_without_client_facts_are_never_held` |
| 14 to 24 | none |
### Scenario mapping
| Scenario | Nearest test today | Status |
|---|---|---|
| B09 direct upload before screening | `test_pre_screening_uploads_stay_owner_scoped` | Weak: it asserts the package holds no narrative. No direct entry and no upload sharing exist. |
| B10 no screen result, no screener or no response | `test_sweeper_expires_pending_work_but_can_never_clear`; `test_consent_alone_is_not_enough` | Partial: the sweeper is tested, not scheduled. |
| B11 limited intake | none | Not built (Open question 2). |
| B12 party, scope or firm change | `test_changed_parties_invalidate_the_earlier_clearance` | Parties only. |
| A16 whole journey | `test_m2_network_proof.py::test_m2_full_network_proof` | Nearest only; no consultation step. |
### Coverage gaps to close
1. Hypothesis tests for properties 1 to 8, generated over states, actors, clocks and operation ids.
2. A test per missing invalidation: topic change, screener authority loss, recipient agent status.
3. A test that `expire_due` runs from the worker sweep.
4. A client-view test for the held request (after Open question 5).
5. Frontend tests for the client step and the screener screen.
6. Label the existing tests with B09 to B12.
7. Consultation tests: exact approval, single delivery, restart, uncertain delivery, revocation, truthful status, export.
### Correctness properties
The properties are in the top-level "Correctness Properties" section above.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Line numbers are at HEAD `a081e76`.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1, 1.2, 1.3, 1.4, 1.5, 1.6 | Built | `screening.py` module doc and `substantive_access` (`:466`); `test_screening_alone_is_not_enough` | none |
| 2.1 to 2.9 | Built | `screening.py:115` `build_package`, `:151` `preview`; `api/screening.py:81`; `test_http_errors_and_urls_never_carry_party_names` | The party-role set is fixed; no aliases. |
| 3.1 to 3.8 | Built | `screening.py:222` `request_screening`; `models/screening.py` indexes; `test_request_is_idempotent_and_changed_package_is_stale` | 3.9 holds because nothing else is created; no test asserts it. |
| 4.1 to 4.8 | Built | `models/screening.py` `TRANSITIONS`, `ck_screening_cleared_by_human`; `screening.py:174` `_transition`; `test_transition_table_…` | The state names differ from docs/11 (see Differences). |
| 5.1 to 5.7, 5.9, 5.10 | Built | `screening.py:327` `decide`; `api/screening.py:174`; `test_screener_decision_is_idempotent_and_revision_guarded` | The requesting client can also clear (Open question 3). |
| 5.8 | Built | No automatic matching exists, so nothing can clear by matching | No flagging exists either. |
| 6.1, 6.2, 6.3, 6.4, 6.7 | Built | `screening.py:413` `inbox`, `:400` `screener_view`; `test_other_firms_and_other_clients_cannot_see_or_touch_a_screening` | The inbox has no state filter and no paging cursor. |
| 6.5 | Not built | `screener_view` writes nothing | No read audit (Open question 12). |
| 6.6 | Not built | No notification or email code exists | Open question 6. |
| 7.1, 7.2, 7.3, 7.4, 7.7 | Built | `screening.py:381` `client_status`, `:388` `client_view`; `test_a_conflict_is_reported_to_the_client_neutrally` | `GET /v1/conflict-screenings/{id}` tries the client view first, so a user who is both client and screener sees the client view. |
| 7.5 | Not built | `frontend/src` has no screening screen. `api.ts:318` and `:326` say substantive replies are unavailable "until conflict screening … are built (task 8.10)" | Build the client step (task 3.2). The text is stale. |
| 7.6 | Built | Statuses carry no engagement word | none |
| 8.1, 8.3, 8.4, 8.7, 8.8, 8.9 | Built | `screening.py:212` `_lapse_if_due`, `:282` `withdraw`, `:448` `_screening_ok`; `test_expiry_takes_effect_immediately_without_any_sweeper`; `test_client_withdrawal_revokes_a_clearance_immediately` | none |
| 8.2 | Partial | `screening.py:366` `expire_due` and its test exist; nothing calls it (the worker sweep at `workers/service.py:253` runs `expire_due_tasks` only) | Pending rows stay `requested` in the table until read. The client view and gate are right. Task 1.3. |
| 8.5 | Partial | The worker re-reads the gate at each wake (`screening_hold`); a revoked consent also stops the task's permission check | Nothing cancels queued disclosures at the moment of expiry or withdrawal, and no delivery exists to stop. |
| 8.6 | Built | `withdraw` needs no mandate | none |
| 9.1 | Built | `screening.py:222` supersede loop; `test_changed_parties_invalidate_the_earlier_clearance` | none |
| 9.2 | Not built | `_screening_ok` does not rebuild the package. `inquiry_service._invalidate_dependents` touches previews and mandates, not screenings | A topic change after a Clearance leaves the gate open. Task 1.1. |
| 9.3 | Built | The row binds `recipient_agent_id`; the gate looks up by Recipient | none |
| 9.4 | Not built | `_screening_ok` checks `decided_by_user_id is not None`, not that the Screener still holds the permission | Task 1.2. |
| 9.5 | Partial | The gate closes at the next read | No pending-disclosure invalidation. |
| 9.6, 9.7 | Built | A changed name is a changed hash, so it needs a new decision; `needs_information` can only be answered by a new package | none |
| 10.1 to 10.5 | Not built | No direct entry exists; `inbox.stage_message` stores the mandate's facts block in the Recipient's message at send time, and `screening_hold` and the console gate keep it from the model and the screen | Open question 14. Direct entry is Open question 10. |
| 10.6 | Built | No sharing path; `test_pre_screening_uploads_stay_owner_scoped` asserts the package keys only | The test does not touch a document. |
| 11.1, 11.2, 11.3 | Partial | `_consent_ok` accepts an active mandate; a preview does not count | Whether a mandate suffices is Open question 1. A mandate revoke closes the gate, but it also ends all sending. |
| 11.4, 11.5 | Partial | The gate reads live rows | It ignores the mandate's fact keys and question. |
| 11.7 | Built | `test_both_open_the_gate_and_revoked_consent_closes_it` | none |
| 12.1 to 12.3, 12.5, 12.6, 12.8, 12.9 | Built | `screening.py:466`; `reply_scope.py:68`; `api/reviews.py:49` | none |
| 12.4 | Not built | See 9.2 and 9.4 | Tasks 1.1, 1.2. |
| 12.7 | Partial | Callers: `professional_agent.py:199`, `reply_scope.py:82`, `thread_control.py:194` | No other firm-side read exists yet. Each new reader must call the gate. |
| 12.10 | Built | `capabilities.py:44`; fixed report, not a live check | none |
| 12.11 | Built | `substantive_access` takes only ids | none |
| 12.12 | Partial | `require_for` gates the reply approval | Reviewer reading of the draft is `professional-agent-runtime`'s. No test for the reviewer's own screening grant. |
| 13.1, 13.2 | Built | `professional_agent.py:194` `_carries_client_facts`, `:199`; `test_firm_model_gets_no_client_facts_without_screening`; `test_service_queries_without_client_facts_are_never_held` | none |
| 13.3 | Not built | `processor._record_outcome_turn` writes `declined`; the client sees "declined to answer automatically" | Open question 5. Task 2.1. |
| 13.4 | Not built | The client is not told to approve a screening package | Task 2.1. |
| 13.5 | Not built | The decision is `declined` and terminal; nothing resumes | Open question 5. Task 2.2. |
| 13.6 | Not built | See 10.1 | Open question 14. Task 2.3. |
| 14.1 to 14.7 | Not built | No brief, no package, no consultation path. Allowed delegation actions exist (`delegation_runtime.py:41`) | Tasks 5.1 to 5.2, 6.1. |
| 15.1 to 15.8 | Not built | none | Tasks 5.1, 5.3, 6.1. |
| 16.1 to 16.7 | Not built | `OutboxEvent` exists (`models/durable.py:384`); no dispatcher builds effects and no consultation type exists | Task 5.4. The dispatcher is `durable-runtime` Open question 4. |
| 17.1 to 17.10 | Not built | The runtime forbids `automatic` for `accept_consultation_request` (`delegation_runtime.py:151`); no decision exists | Tasks 5.5, 6.2. |
| 18.1 to 18.9 | Not built | `consent-and-agent-network` Requirement 25.11 states the rule for requests; no consultation status exists to apply it to | Tasks 5.6, 6.1. |
| 19.1 to 19.8 | Not built | Runtime branches exist for review (`professional-agent-runtime`); none for a package | Task 5.7. |
| 20.1 to 20.8 | Not built | No export code. `frontend/src` has no export | Tasks 7.1 to 7.3. |
| 21.1 to 21.7 | Not built | Assessments and readings exist in `legal-research` and `private-documents`; nothing binds them to a recipient-approved package | Tasks 8.1, 8.2. |
| 22.1 to 22.6 | Not built | No sharing path (`private-documents` 28.6) | Task 9.1. |
| 23.1, 23.3, 23.6 | Partial | The personal-agent path exists with a mandate; firm isolation is built in the registry and inbox | Consultation not on it. |
| 23.2, 23.4, 23.5 | Not built | No direct chat | Open question 10. Task 10.1. |
| 24.1 to 24.7 | Not built | `test_m2_network_proof.py::test_m2_full_network_proof` is the nearest | Tasks 11.1, 11.2. |
### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.
1. `get_screening` answers 404 only when the caller is neither the client nor a screener, so a Screener can read a package whose Screening is `expired` or `withdrawn`.
2. `decide` flushes an `expired` move and then raises `IllegalTransition`. The route rolls the flush back, so the stored row stays unexpired until the next write or sweep.
3. `_consent_ok` compares a date string to `expires_at`. Because no code sets `expires_at` (`consent-and-agent-network` Open question 1), the check passes.
4. `_screening_ok` picks the latest Screening by `created_at`. A new `requested` Screening after a `cleared` one (for example after `conflict`) closes the gate until the new one is cleared.
5. `ScreeningConsent` is not linked by a foreign key from the Screening. `consent_id` is a plain string.
6. The migration `a82cfb907a65` downgrade refuses to drop the screening tables when they hold rows.
7. The gate gives no reason to the caller beyond the two booleans. The worker records only `screening_required`.
## Differences from the old spec
1. **State names.** The old R24.1 and docs/11 use `not_started`, `pending`, `needs_information`, `restricted_intake`, `authorised_to_proceed`, `declined`, `expired` and `revoked`. The code uses `not_started`, `requested`, `in_review`, `cleared`, `conflict`, `needs_information`, `expired` and `withdrawn`. This spec uses the code's names. `cleared` stands for `authorised_to_proceed` without a scope. `restricted_intake` is not built (Open question 2). `conflict` stands for `declined`, shown to the client as `unavailable`. `withdrawn` covers client withdrawal and supersession, and a firm's later revoke is `conflict`.
2. **Substantive consent.** The old R24.2 says "separate package consent". The code uses the active mandate. This spec states the rule and records the question (Open question 1).
3. **Scope.** The old R24.1 says "field and role scope". The code has an expiry and a purpose, and no field scope.
4. **Pre-screen uploads.** The old task 8.10 says "owner-scoped pre-screen upload hold". The code has no sharing path and no direct entry, so the hold holds by absence. This spec makes it a rule for the path that will exist (Requirements 10 and 22).
5. **Screener inbox.** The old task 8.4 mixes the screener's inbox, the professional's response state and the review inbox. This spec keeps the screener's inbox (built) and the consultation inbox (planned). The review inbox is built in `professional-agent-runtime`.
6. **Package and manifest.** The old task 8.1 describes one immutable share package and manifest for every share. In the code, the disclosure preview and mandate in `consent-and-agent-network` do that for messages. This spec keeps the immutable package and manifest only for the final consultation package and for export.
7. **Native handoff.** The old task 11.6 (native Alvary handoff) stays deferred. P0 export is manual (Requirement 20.8).
8. **Consultation acceptance.** The old R07.1 lets the assigned professional accept. This spec adds that acceptance is a human act recorded as `human_required` and is not a booking or engagement, taken from docs/09 section 7 step 12 and `professional-agent-runtime` Requirement 12.
9. **Task status.** The old `tasks.md` shows 8.10 unchecked although it is built in part. This spec's `tasks.md` lists only what remains.
10. **Out of scope here.** The runtime's release, review and takeover (old R14, R16) stay in `professional-agent-runtime`. Referral between professionals (old R07.4) is `consent-and-agent-network` Open question 3. Professional connections (old R07.2, R07.3) are not in this spec. Retention rules go to `operations`.
