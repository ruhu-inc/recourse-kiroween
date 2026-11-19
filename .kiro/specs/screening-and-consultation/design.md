# Design Document
## Overview
This design covers conflict screening, the separate Substantive consent, the Gate they form, the held-request path, and the consultation workflow that follows. It absorbs docs/09 section 7 (the enquiry-to-consultation workflow) and docs/11 section 3 (conflict screening before professional disclosure). Both documents are superseded background; the requirements win where they differ. The runtime steps of docs/09 section 7 (steps 1 to 8) stay in `professional-agent-runtime`.

**Evidence snapshot.** Current application behavior is described through symbols, tables, routes and tests. Corrected requirements and tasks define the target Gate, held-release and reconciliation contracts; no source-line or commit snapshot is treated as proof that those contracts are implemented.

The design has two halves.

1. **Screening and the legacy gate (built).** `app/services/screening.py` holds the state machine, the minimal party package, the client's screening-only consent, the Screener's decisions and `substantive_access(matter_id, recipient_agent_id)`. `app/api/screening.py` exposes it. Three tables hold the data. `backend/tests/test_conflict_screening.py` covers the existing flow. No client or screener screen uses it and no worker calls its sweep.
2. **Exact Gate, held requests, consultation, export and file sharing (not built).** The corrected requirements make five rules that the built code does not meet:
   - Substantive consent is its own client grant, bound to the exact scope of one Attempted access. Today an active mandate stands in for it.
   - A request that carries client facts waits in sender-side quarantine. Today `inbox.stage_message` writes the facts block into the Recipient-owned message row before the Gate is checked.
   - Before release, only an opaque Held send intent and, if used, a content-free Recipient queue reference exist; there is no Recipient message, inbox receipt, processing job or worker wake.
   - Every Gate-opening transition, including restored Screener permission and restored active Recipient status, emits the same idempotent release intent. A reconciliation pass no more than five minutes later is the backstop for missed or failed emission. Today nothing resumes held work.
   - Direct chat enters under an immutable grant and rechecks it at every protected step. No direct chat exists.

**Decision: one gate, one owner.** This feature owns the Gate. Callers pass an Attempted access and receive a decision. They never copy its logic and never use the two-identifier helper to authorise anything (Requirement 12.12).

### Who owns what
Each rule has one owner in this package. This table says where the rules in this design stop.

| Rule | Owner | This feature's side |
|---|---|---|
| Recipient choice, disclosure preview, mandate, typed send, Direct-chat grant creation, revocation and expiry | `consent-and-agent-network` (Requirements 6 to 10, 13, 17, 26) | Reads the grant and the mandate. Never enlarges either. |
| Held-request outcome and reviewer path | `professional-agent-runtime` (Requirements 14 and 37) | Calls the exact Gate and applies the released or held outcome; it does not own quarantine or release scheduling. |
| Sender quarantine, opaque Held send intent, Gate-opening triggers, bounded reconciliation and fenced release | this feature (Requirements 10, 12 and 13) | Creates no Recipient message, receipt or job before release; materialises them exactly once under the Original intent identity. |
| Outbox rows, dispatcher, leases and fencing | `durable-runtime` Requirement 13 and task group 3 | Prerequisite for held-release intents and consultation delivery. This feature writes idempotent intents; the dispatcher claims and executes them. |
| In-app notification record, deduplication, listing | `operations` (Requirement 35) | Emits events with safe status codes. Creates no notification table. |
| Recipient read of a file or excerpt | `private-documents` (Requirement 28) | Records package membership and the exact access decision first. The read route consumes them. |
| Matter facts, corrections, topic | `matters-and-memory` | Reacts to its invalidation events. |
| Source rules, `legal-assessment-2`, categories | `legal-research` | Binds the contract package to reading, assessment and source versions. |
| `conflict_screen` permission | `identity-and-organisations` | Checks the permission. |
| Verification and publication of the Recipient | `professional-presence` | Checks that the Recipient is published, verified and active. |
| B09 to B12, A16 and the recording | `roadmap` | Builds the tests and the journey script. |

Legal agents (R29 to R38) are post-P0 and do not appear here.

## Architecture
### Sequence: screening, Substantive consent and the exact Gate
Marks: steps 1 to 6 are built. Steps 7 to 10 are required and not built.

```mermaid
sequenceDiagram
    autonumber
    actor C as Client
    participant API as Backend API
    participant DB as Cloud SQL
    actor S as Screener (conflict_screen)
    participant G as Gate (authorize_access)
    C->>API: POST /v1/inquiries/{id}/conflict-screenings/preview (recipient, parties)
    API-->>C: package, package_hash, excluded list (nothing stored)
    C->>API: POST /v1/inquiries/{id}/conflict-screenings (hash, client_request_id)
    API->>DB: lock matter; rebuild package; compare hash; insert screening + screening consent + event
    S->>API: GET inbox (ids and counts only); GET {id} (package); POST decisions start_review, clear
    API->>DB: lock screening; check permission; transition; event; one commit
    Note over API,DB: 7. each state change emits a safe event for operations Requirement 35
    C->>API: POST /v1/inquiries/{id}/substantive-consents (exact scope, planned)
    API->>DB: require current Clearance; bind scope hash and expiry; insert consent
    G->>DB: AttemptedAccess -> live rows, database time
    DB-->>G: allowed only if Clearance covers intake scope and consent covers every element
```

### Sequence: held request, every Gate opening, reconciliation and fenced release (not built)
The sensitive request waits under the sender principal. Before release the Recipient has no message, receipt, job, index entry or model context. An optional queue reference is random and content-free.

```mermaid
sequenceDiagram
    autonumber
    actor C as Client
    participant API as Backend API
    participant DB as Cloud SQL
    participant X as External Gate-state writer
    participant RC as Held reconciliation
    participant OB as Outbox dispatcher (durable-runtime)
    participant CT as Cloud Tasks
    participant W as Worker (professional runtime)
    C->>API: send under mandate or Direct-chat grant (fixed thread + client_message_id)
    API->>DB: Gate on exact Attempted access: closed
    API->>DB: one commit: budget reservation + sender quarantine + opaque Held send intent
    API-->>C: 202 state held + held_request_id only
    Note over DB: no Recipient message, inbox receipt, job, request_sent event or worker wake
    alt screening/consent transaction opens exact Gate
        API->>DB: same commit: state change + idempotent held-release outbox intent
    else permission or Recipient status restoration opens exact Gate
        X->>DB: state change + same idempotent held-release outbox intent
    else immediate emission is missed or fails
        RC->>DB: within 5 minutes, scan bounded non-terminal intents and evaluate exact Gate
        RC->>DB: emit same idempotent held-release intent
    end
    OB->>DB: fenced claim of release intent
    OB->>DB: revalidate exact Gate, entry grant/mandate, task, cancellation, expiry, budget
    alt Held intent valid and Gate open
        OB->>DB: one guarded commit under original thread + client_message_id:<br/>message + receipt + job + request_sent; mark released
        OB->>CT: wake released job after commit
        CT->>W: authenticated wake
        W->>DB: every protected step calls exact Gate again
    else withdrawn, revoked, cancelled or expired
        OB->>DB: reject release; terminal intent remains terminal
    else valid but transient failure
        OB->>DB: keep same intent eligible for idempotent retry
    end
```

The release key is the Original intent identity plus operation kind, never a new message id. Duplicate transition events, reconciliation and competing workers converge on one outbox intent and one Recipient materialisation. No release step reserves budget again.

### Sequence: direct chat entry (not built)
`consent-and-agent-network` creates and revokes the grant. This feature composes the check.

```mermaid
sequenceDiagram
    autonumber
    actor C as Client
    participant CN as consent-and-agent-network
    participant SC as screening (authorize_protected_step)
    participant G as Gate
    C->>CN: confirm entry (exact matter, recipient, purpose, fields, files, expiry)
    CN-->>C: immutable Direct-chat grant (hash, revision)
    C->>CN: message in the bound workflow
    CN->>SC: protected step (read, model call, review, reply, dispatch) with grant ref
    SC->>CN: entry_grant_state(grant): not revoked, not expired, by database time
    SC->>SC: derive AttemptedAccess from grant + current package + action (message text adds nothing)
    SC->>G: authorize_access(AttemptedAccess)
    G-->>SC: allowed, or deny with reason code and no Recipient payload
```

### Sequence: consultation (not built)
```mermaid
sequenceDiagram
    autonumber
    actor C as Client
    participant PA as Personal agent
    participant API as Backend API
    participant DB as Cloud SQL
    participant OB as Outbox dispatcher
    actor P as Assigned professional
    PA->>DB: prepare brief (client side only, current confirmed facts)
    C->>API: preview consultation package (recipient, fields, purpose, revision)
    C->>API: approve (package hash, revision)
    API->>DB: Gate; one commit: approval + outbox intent (action identity from hash and Recipient)
    OB->>DB: claim (fenced); revalidate approval, Gate, Recipient, cancellation, hash
    OB->>DB: write package into Recipient console surface; receipt
    P->>API: accept / decline / request_information (bound to package hash)
    API->>DB: one commit: decision + client-visible event
    API-->>C: terminal status (accepted_request is not a booking)
```

### File and excerpt sharing: one direction, no cycle
Requirement 22.8 fixes the order. Nothing in an earlier step needs a later one.

```mermaid
flowchart LR
    A["1. screening task 1.6: package membership record + exact access decision (immutable)"] --> B["2. private-documents task 11.1: guarded Recipient read consumes the record and calls the Gate"]
    B --> C["3. screening task 3.x: client selection and Recipient view use the read route"]
```

The membership record names the matter, Recipient, package hash and revision, and the file version ids or excerpt ids. It is written in the same transaction as the client's package approval. The read route in `private-documents` takes no decision of its own. It passes the exact file or excerpt, purpose, package hash and revision to the Gate and returns content only when the Gate allows it.

### Lock order
Locks are taken in this order and never in reverse:

1. The matter row.
2. The screening row, then its consent row.
3. The Substantive consent row (planned).
4. The sender quarantine row, opaque Held send intent and optional Recipient reference (planned).
5. The package row and its membership rows (planned).
6. The outbox row (`durable-runtime`).

The built code already locks the matter before the screening on a request. A decision locks the screening, then checks the Screener's membership with a read lock. The sweep takes screenings with `SKIP LOCKED`. The Gate takes no lock: it reads live rows.

## Components and Interfaces
### Endpoints (built)
All are in `app/api/screening.py`. Bodies are parsed by hand, so an invalid body is a Problem 422 `invalid_request` and never echoes a party name. Every body forbids extra fields.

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
Names are proposals. None exists.

| Method and path | Caller | Purpose | Owning task |
|---|---|---|---|
| `POST /v1/inquiries/{id}/substantive-consents/preview` and `POST /v1/inquiries/{id}/substantive-consents` | client | exact scope preview and creation, after a current Clearance | 1.4 |
| `POST /v1/substantive-consents/{id}/revoke` | client | revoke without touching the Screening | 1.4 |
| `GET /v1/inquiries/{id}/held-requests` and `POST /v1/held-requests/{id}/withdraw` | client | status of held work and withdrawal | 2.1 |
| `POST /v1/inquiries/{id}/consultation-packages/preview` | client | the exact package for one Recipient | 5.3 |
| `POST /v1/consultation-packages/{id}/approve`, `/decline`, `/withdraw` | client | approval bound to hash and revision | 5.3 |
| `GET /v1/inquiries/{id}/consultations` | client | requests and terminal statuses | 5.6 |
| `GET /v1/consultation-requests/inbox` | professional | pending requests, approved package only | 5.5 |
| `POST /v1/consultation-requests/{id}/decisions` | professional | accept, decline, request_information | 5.5 |
| `POST /v1/consultation-packages/{id}/exports` | person | manual export record and bundle | 7.1 |

### Services
| Module | Role | Status |
|---|---|---|
| `app/services/screening.py` | package, preview, request, withdraw, decide, sweep (`expire_due`), views, inbox, and the legacy gate `substantive_access` | built |
| `app/models/screening.py` | three tables, state constants, `TRANSITIONS`, the partial unique index, `ck_screening_cleared_by_human` | built |
| `app/services/authority.py` | `PERM_SCREEN`, `can_act_for_agent`, `agents_user_can_act_for` | built |
| `app/services/reply_scope.py` | `require_for`, `ScreeningRequired`: 409 `screening_required` for a Substantive scope | built; passes only matter and Recipient today |
| `app/services/professional_agent.py` | `screening_hold`: declines a request that carries facts when the Gate is closed | built; replaced by quarantine and release |
| `app/services/thread_control.py` | hides facts in the console when the Gate is closed | built; passes only matter and Recipient today |
| `app/core/capabilities.py` | `substantive_responses()`: the fixed `gated` report | built |
| `screening.authorize_access(AttemptedAccess)` | the exact Gate (Requirement 12) | planned, task 1.4 |
| `screening.authorize_protected_step(entry_ref, action)` | derives the Attempted access from an entry grant or mandate and calls the Gate (Requirement 23) | planned, task 10.1 |
| `screening.hold_request`, `screening.enqueue_held_release`, `screening.reconcile_held_requests`, `screening.release_held` | sender quarantine, opaque intent, all Gate-opening triggers, at-most-five-minute reconciliation and fenced original-identity release (Requirements 10 and 13) | planned by screening tasks 2.1 to 2.3; durable group 3 is the prerequisite; no implementation exists |
| `screening.record_package_membership` | immutable membership and exact access decision (Requirement 22.8) | planned, task 1.6 |

### The Attempted access and the Gate
```
AttemptedAccess:
    action          read | model_call | reply | delivery | export | review
    matter_id, recipient_agent_id, purpose
    fields[], fact_keys[], file_ids[], excerpt_ids[]
    package_hash, package_revision
    reply_scope?    (for a reply)
    entry_ref?      {kind: mandate | direct_grant, id, revision, hash}

authorize_access(attempted) -> GateDecision{allowed, screening_ok, consent_ok,
                                            screening_revision, consent_revision, reason_codes[]}
    any of matter, recipient, purpose, package revision missing -> allowed false
    screening_ok: latest Screening for matter + recipient + package hash is cleared,
                  decided by a human, expires_at > database time, screening consent not revoked,
                  recipient agent active, decider still holds conflict_screen,
                  matter topic and package still match, and the Clearance's recorded
                  intake scope (purpose, roles, field classes, files allowed) covers the attempt
    consent_ok:   one live Substantive consent whose matter, recipient, purpose, fields, fact keys,
                  file ids, excerpt ids, package hash, package revision are equal to, or supersets of,
                  the attempt, whose expiry is later than database time, and whose scope sits inside
                  the Clearance scope (consent may narrow, never widen)
    allowed = screening_ok and consent_ok
    reads live rows and database time on every call; no cache; no request flag, header or peer value
```

**Scope check.** Every list in the Attempted access must be a subset of the matching list in the consent. An empty consent list covers nothing, not everything. A narrow consent therefore cannot open a broader read, reply or delivery.

**The helper.** `substantive_summary(matter_id, recipient_agent_id)` keeps the two-identifier shape for UI status only. It returns `non_authoritative: true`. No read, model call, reply, delivery or export may call it for authority. Task 1.4 renames the existing function and moves every caller to `authorize_access`.

**Callers.** Each caller builds its own Attempted access and acts on the denial.

| Caller | Attempted access | A closed Gate means |
|---|---|---|
| `inbox.stage_message` (request that carries client facts) | action `delivery`, the mandate's fact keys, purpose and question | `hold_request`: quarantine under the client; no Recipient payload |
| Worker wake (`professional_agent`) | action `model_call` and `read`, exact facts the job carries | stop; no model call; outcome per `professional-agent-runtime` Requirement 14 |
| `reply_scope.require_for` (review approve, human reply) | action `reply`, scope, exact context | `ScreeningRequired`, 409 `screening_required` |
| `thread_control` (console thread view) | action `read` | the thread shows no facts |
| Reviewer reading a substantive draft | action `review` plus the reviewer's matter permission | draft hidden |
| `private-documents` Recipient read | action `read`, exact file or excerpt, package hash and revision | no content |
| Consultation delivery and export | action `delivery` or `export`, exact package | block; report honestly |

### Substantive consent and Clearance scope
The Screener's decision records the intake scope the Clearance covers: permitted purpose, roles, field or data classes, whether files are allowed, and expiry. The Substantive consent is a separate client act after a current Clearance. It binds one Matter and Recipient, the purpose, the permitted fields, fact keys, file and excerpt ids, the screening package hash, an access-package hash and revision, and an expiry. It never reads or reuses a Screening consent, a mandate preview, a general mandate, a package approval, a review approval or a policy publication. A change to any bound element needs a new consent with a new id, revision and hash. Revocation closes the Gate on the next call and leaves the Screening untouched.

### Held requests
`stage_message` and the direct-chat send path call the Gate before storing any Recipient-visible artifact. When it is closed and the request carries client facts, files or substantive purpose:

- The sensitive payload goes into `sender_quarantine_payloads`, authorised and encrypted under the sender principal. It is never copied to a Recipient-owned message, inbox receipt, processing job, index, model context or routine staff view before release.
- A separate `held_send_intents` row is opaque and sender-owned. It binds the Original intent identity, quarantine reference/hash, exact Attempted-access hash, entry authority, budget reservation and state, but stores no narrative, fact value or file bytes.
- A Recipient queue may contain one random `recipient_held_ref` with a content-free status. It is optional, not derived from matter, thread or content, and is not a message, receipt or job.
- The client receives only `state: held` and `held_request_id`, with "waiting for conflict screening and consent" and the permitted next steps. No worker wake occurs.
- A request that carries no client facts, files or substantive purpose is never held solely for screening (Requirement 13.2).

Every committed state change that turns the exact Gate from closed to open emits the same idempotent `held_request_release` outbox intent. Producers include:

1. a human Clearance or another screening decision that opens the exact Gate;
2. creation of fresh exact Substantive consent;
3. restoration of the clearing Screener's `conflict_screen` permission;
4. restoration of the Recipient's active status; and
5. any later transition that changes a live Gate predicate from false to true.

The state owner writes the outbox intent in the same transaction when it can. Changes owned by `identity-and-organisations` or `professional-presence` call the same release-intent service inside their transaction. Duplicate producers use the Held intent id plus release operation as their idempotency key.

A bounded reconciliation pass scans each non-terminal Held intent at a configured interval no greater than five minutes. It evaluates the exact Gate and emits the same intent when the Gate is open. Reconciliation is a backstop for an external transition, missed immediate emission or dispatch failure; it does not poll with model calls and does not release directly. `durable-runtime` group 3 is a prerequisite: its outbox dispatcher supplies claims, leases, fencing, retries and receipts.

The dispatcher release step revalidates the immutable entry grant or mandate, exact Gate, task state, cancellation, authority expiry and original budget reservation immediately before one guarded commit. A valid release copies only the covered subset into exactly one Recipient message, creates exactly one inbox receipt, processing job and `request_sent` event under the original thread and `client_message_id`, links them to the Held intent, and marks it `released`. It then wakes the job after commit. Uncovered fields, facts, files and excerpts stay in quarantine. Release does not reserve budget again.

A Held intent that is withdrawn, revoked, cancelled or expired is terminal. Immediate producers, reconciliation and stale workers all reject its release. A non-terminal valid intent whose release fails remains eligible for retry under the same identity while the exact Gate stays open. Reminder maximum or authority expiry moves unresolved work to `expired`, sends nothing and shows the client an unresolved status.

### Screening decisions
| Decision | From | To | Reason codes | Side effect |
|---|---|---|---|---|
| `start_review` | `requested` | `in_review` | none | none |
| `clear` | `in_review` | `cleared` | `no_conflict_found` | expiry set to database time plus 1 to 180 days (30 default); intake scope recorded (planned, task 4.1) |
| `conflict` | `in_review`, `cleared` | `conflict` | `conflict_identified`, `cannot_act` | consent revoked |
| `needs_information` | `in_review` | `needs_information` | `need_party_identifiers`, `need_entity_relationships`, `need_role_clarification` | consent revoked |
| client withdraw | any active | `withdrawn` | `client_withdrew` | consent revoked |
| supersede | any active | `withdrawn` | `superseded_by_change` | consent revoked |
| lapse | any active past expiry | `expired` | `expired` | consent revoked |

### Neutral client statuses
The client never learns who or what caused a refusal.

| Stored fact | Client sees |
|---|---|
| Screening `requested`, `in_review` | waiting for conflict screening |
| Screening `needs_information` | the reason code and a prompt to approve a new package |
| Screening `conflict` (firm decision or later revoke) | `unavailable`, without a reason |
| Screening `expired` (stored or by clock) | `expired` |
| Screening `withdrawn` | `withdrawn` |
| Clearance current, no live Substantive consent | cleared for conflict check only; exact consent still needed |
| Clearance, consent or entry invalidated for a recipient-side reason (Screener lost permission, Recipient inactive, firm revoke) | the fixed label `Access needs fresh screening or consent` |
| Held request waiting | waiting for conflict screening and consent; not declined, delivered or answered |
| Held request expired | unresolved; nothing was sent |

No status says engagement, acceptance or a guarantee of no conflict. No status, notice, package or audit display names another client, matter, party, fact, or an anonymized reference to one.

### Notification handoff
This feature emits a domain event for each change a person must see: `screening_requested`, `screening_decided`, `consent_needed`, `held_request_waiting`, `held_request_released`, `held_request_expired`, `consultation_delivered`, `consultation_decided`. Each carries a protected object id, a safe status code and a stable deduplication key (event kind, object id, revision). `operations` Requirement 35 owns the durable in-app record, listing, authorisation and deduplication, and creates the notice in the same transaction or through an outbox intent. No notification carries a party name, matter detail, fact, document name, draft or package content. Email is not built and this design does not depend on it.

### Planned: consultation lifecycle
| State | Meaning | Next |
|---|---|---|
| `draft` | private brief, nothing shared | `awaiting_approval` |
| `awaiting_approval` | exact package shown to the client | `approved`, `declined_by_client`, `expired` |
| `approved` | approval and outbox intent committed | `dispatching`, `blocked`, `cancelled` |
| `dispatching` | fenced claim taken | `delivered`, `delivery_uncertain`, `blocked` |
| `delivered` | the Recipient's surface acknowledged it | `accepted_request`, `declined_by_professional`, `information_requested`, `expired` |
| `information_requested` | question returned to the client | `awaiting_approval` (new revision) |
| `accepted_request` | the professional accepted the request | terminal; no booking, no engagement |

`blocked` and `cancelled` also cover revoked authority and an owner cancel. `delivery_uncertain` is reconciled under the original action identity (`durable-runtime` Requirement 13) and is never resent blindly.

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

Checks: `ck_screening_state`; `ck_screening_cleared_by_human`. Index `uq_screening_open_package`: unique on matter, Recipient and package hash where the state is `requested`, `in_review`, `needs_information` or `cleared`. Planned addition: `intake_scope` (JSONB) set on `clear` (task 4.1).

### ScreeningConsent (`screening_consents`, built)
`screening_id`, `grantor_user_id`, `recipient_agent_id`, `package_hash`, `purpose` (a check allows only `conflict_screening_only`), `revoked_at`.

### ScreeningEvent (`screening_events`, built)
Append-only. `screening_id`, `operation_id` (unique with the screening), `from_state`, `to_state`, `actor_user_id`, `actor_kind` (`client`, `screener`, `system`), `reason_code`, `resulting_revision`, `intent_hash`. No party data.

### Planned tables (not built)
Shapes are proposals. They keep the rules above whichever shape Open question 7 selects.

| Table | Fields | Notes |
|---|---|---|
| `substantive_consents` | matter, owner, Recipient, screening id and revision, purpose, fields, fact keys, file ids, excerpt ids, screening package hash, access-package hash and revision, expiry, revoked time, revision, hash | immutable except revocation; a change is a new row |
| `sender_quarantine_payloads` | id, owner principal, encrypted payload, payload hash, covered field/fact/file/excerpt manifest, created time, expiry, deletion state | sensitive row; sender-authorised before decrypt; never Recipient-owned |
| `held_send_intents` | owner principal, Recipient, entry kind/id/revision/hash, original thread and `client_message_id`, quarantine id/hash, Attempted-access hash, budget reservation id, state, revision, release fence, released message/job ids, timestamps | opaque sender-owned intent; no sensitive payload; state `held`, `releasing`, `released`, `expired`, `withdrawn`, `revoked`, `cancelled`; unique Original intent identity |
| `recipient_held_refs` | random opaque ref, Recipient, content-free status, created time | optional; no matter id, thread id, party, fact, content-derived value, message id, receipt id or job id |
| `held_release_outbox` | durable-runtime outbox row keyed by Held intent and release operation | one logical intent despite duplicate Gate-opening producers and reconciliation; claimed and fenced by durable-runtime group 3 |
| `package_memberships` | package id, matter, Recipient, package hash and revision, version or excerpt ids, access decision id, created time | immutable; written with the package approval |
| `access_decisions` | attempted-access hash, decision, screening and consent revisions, reason codes, decided time | receipt reference stored by callers such as `professional-agent-runtime` |
| `consultation_packages` | matter, owner, Recipient, revision, manifest (fields, source refs), package hash, state, approval time, approval expiry | immutable once approved |
| `consultation_requests` | package id, outbox event id, action identity, delivery state, receipt id and time, terminal status | one per approved package |
| `consultation_decisions` | request id, decider, decision, reason code, package hash and revision, policy and configuration versions | append-only |
| `package_exports` | package id and hash, exporter, time, revisions, state (`exported`, `superseded`) | no `delivered` value |
| `screening_reads` | screening id, reader, time | audit of package reads; ids only; retention class from `operations` |

### Package hash (built)
`hash_payload({matter, recipient, purpose, parties})` with parties sorted by role and then case-folded name, duplicates dropped. The hash does not cover the matter's jurisdiction. The Clearance is bound to this hash and to the matter's topic (task 1.1).

## Key invariants
Status says whether the code enforces the rule at the evidence snapshot.

| # | Rule | Where it is or will be enforced | Status |
|---|---|---|---|
| 1 | Only a human with `conflict_screen` for the Recipient can record any decision. | `screening._screener_screening`; `authority.can_act_for_agent` | built |
| 2 | No path writes `cleared` without a human actor. | `screening._transition`; check `ck_screening_cleared_by_human` | built |
| 3 | The sweep and every lapse path write only `expired`. | `screening.expire_due`; `_lapse_if_due` | built; the sweep is not scheduled (task 1.3) |
| 4 | Expiry applies at once: the Gate compares `expires_at` with database time on each call. | `screening._screening_ok`; `client_status` | built |
| 5 | A decision is idempotent on `operation_id` and guarded by `expected_revision`. | `screening._replayed`; `decide` | built |
| 6 | A screening request is idempotent on `client_request_id` and bound to the previewed hash. | `screening.request_screening` | built |
| 7 | The Screening consent is its own row, limited to `conflict_screening_only`. | `ck_consent_purpose` | built |
| 8 | A changed package withdraws the earlier Screening and revokes its consent. | `screening.request_screening` supersede loop | built |
| 9 | A conflict is reported to the client as `unavailable`. | `screening.client_status` | built |
| 10 | Party names are not in events, errors, logs or URLs. | `ScreeningEvent` columns; `api/screening._parse`; `_problem` | built |
| 11 | A non-screener, another firm and another client get the same 404. | `_screener_screening`; `ScreeningAccessError` | built |
| 12 | The Gate allows only when a current Clearance covers the intake scope and one live Substantive consent covers every element of the exact Attempted access. | `screening.authorize_access` | not built; the code checks matter and Recipient and accepts a mandate |
| 13 | The Gate never reads the request body or a peer flag. | `authorize_access` takes server-built fields | partly built; reads thread ids only |
| 14 | Before release, sender quarantine and an opaque Held send intent are the only records that hold the request; no Recipient message, receipt, job, index or model context contains it. | `hold_request`, sender-principal filter, cross-store checks | not built |
| 15 | Every Gate-opening transition emits the same idempotent Held-release intent, including restored Screener permission and restored active Recipient status. | transition hooks into `enqueue_held_release` | not built |
| 16 | Reconciliation evaluates every non-terminal Held intent at least once per configured interval of no more than five minutes and emits the same release intent when the exact Gate is open. | `reconcile_held_requests`; worker reconcile pass | not built |
| 17 | A held request is released only by a fenced step that revalidates entry, exact Gate, task, cancellation, expiry and budget, and creates Recipient records exactly once under the Original intent identity without another budget charge. | `release_held`; durable-runtime outbox dispatcher | not built; durable group 3 prerequisite |
| 18 | A direct-chat protected step rechecks the grant and the Gate for the exact attempted access. | `authorize_protected_step` | not built |
| 19 | Package membership is recorded before any Recipient read can use it. | `record_package_membership` | not built |
| 20 | Revoked or expired Substantive consent closes the Gate for every dependent access, whatever the Clearance state. | `authorize_access` live read | not built |
| 21 | A fresh Screening or consent never reactivates a prior grant. | new ids, revisions, hashes | partly built (screening only) |
| 22 | A Held intent in `withdrawn`, `revoked`, `cancelled` or `expired` is terminal and rejects immediate, reconciled and stale-worker release. | terminal-state predicate inside release fence | not built |
| 23 | Quarantine and release preserve principal isolation across stores: another client, matter or Recipient cannot read or release the intent by guessing any id. | owner-principal predicates on quarantine, intent, reconciliation and release | not built |

## Correctness Properties
The repo uses Hypothesis (`backend/.hypothesis`). Properties 1 to 8 describe built code and are checkable now. Properties 9 to 18 describe required code and become checkable when it exists. Each property cites requirement criteria by exact number.

### Property 1: Human clearance only
For any sequence of API calls, service calls, sweeps and expiries, a Screening reaches `cleared` only through a `clear` decision by a user with `conflict_screen` for its Recipient, on a Screening in `in_review`.

**Validates: Requirements 1.5, 4.5, 5.1, 5.9, 8.2**

### Property 2: Both halves
For any state of Screenings and Substantive consents, `authorize_access.allowed` equals `screening_ok and consent_ok`. A closed half closes the Gate, and neither half's row alone opens it. A mandate, a preview, a package approval or a review approval never counts as the consent half.

**Validates: Requirements 1.6, 11.2, 11.6, 12.1, 12.2**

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
For any user who is not the matter's owner and not a Screener for the Recipient, every screening read and write answers 404 with the same body. For any two Recipients or two matters, a Clearance for one never opens the Gate for the other.

**Validates: Requirements 1.6, 5.2, 6.4, 8.9**

### Property 7: No leak
For any party names, the names appear in no URL, log record, error body, event row, inbox listing or notice.

**Validates: Requirements 2.9, 4.7, 6.2, 7.7**

### Property 8: Terminal states stay terminal
For any sequence of decisions, a Screening in `conflict`, `expired` or `withdrawn` accepts no further move.

**Validates: Requirements 4.2, 4.3, 4.8**

### Property 9: Exact scope binding
For any Attempted access and any Substantive consent, `consent_ok` is true only when every field, fact key, file id, excerpt id, purpose, package hash, package revision, Recipient and Matter of the access is covered by the consent and the consent has not expired or been revoked. For any element outside the consent, the Gate is closed even when the Clearance is current. A consent never widens the Clearance scope.

**Validates: Requirements 11.1, 11.4, 11.5, 12.5, 12.6**

### Property 10: Consent revocation and freshness
For any revoked or expired Substantive consent, every dependent Attempted access is denied on the next call while the Screening stays unchanged. A fresh consent gets a new id, revision and hash, and no access that bound the old record becomes allowed.

**Validates: Requirements 8.10, 11.3, 11.7, 11.8**

### Property 11: Cross-store sender-side quarantine
For any request that carries client facts, files or substantive content while the Gate is closed, generated marker content appears only in the sender-authorised quarantine payload. The Held send intent contains no sensitive payload, and no Recipient-owned message, receipt, job, index, model context or staff view contains a marker. Any optional Recipient queue reference reveals no matter, thread, party, fact or content-derived identifier.

**Validates: Requirements 10.1, 10.2, 10.3, 10.4, 10.7, 13.1, 13.6, 16.8**

### Property 12: Automatic release under original identity
For any Held request and any number or ordering of Gate-opening events, reconciliation passes and competing release workers, while the exact Gate is open and the entry grant, task, cancellation, expiry and budget remain valid, exactly one Recipient message, inbox receipt and processing job are created under the original thread and `client_message_id`, only the covered subset leaves quarantine, and budget is charged once. Before that commit none of those records or a worker wake exists; after commit the job wake is dispatched once logically. If an authority check has changed, nothing is released.

**Validates: Requirements 10.8, 13.5, 13.8, 13.10, 13.11, 13.13**

### Property 13: Direct entry gets no shortcut
For any direct-chat workflow and any later message text, the Attempted access is derived from the immutable grant and the current package only. Before every protected read, model call, review, reply or dispatch, a revoked or expired grant, or a Gate that does not cover the exact access, denies the step and exposes no confidential content to the Recipient.

**Validates: Requirements 23.4, 23.7, 23.8, 23.9, 23.10**

### Property 14: Neutral statuses
For any Screening, consent or held-request state, the client-visible status never contains another client's identity, matter, party, conflict reason, or an anonymized reference to another client, and never says engagement, acceptance or a guarantee of no conflict. A recipient-side invalidation shows the fixed label `Access needs fresh screening or consent`.

**Validates: Requirements 7.2, 7.3, 7.6, 7.8, 13.3, 22.7**

### Property 15: Exact package approval and single delivery
For any change to a consultation package's Recipient, fields, purpose or revision after approval, delivery is refused and a new approval is required. For any number of retries, restarts and competing workers, an approved package is delivered at most once, and an uncertain delivery is reconciled and not resent.

**Validates: Requirements 15.2, 15.4, 16.1, 16.2, 16.3, 16.4, 16.7, 19.6**

### Property 16: Truthful status and file-sharing order
For any consultation request, the status is `delivered` or later only after an acknowledgement, and no status creates an engagement, booking or calendar record. For any file or excerpt, a Recipient read succeeds only when an immutable package membership and access decision exist first and the Gate allows the exact read; withdrawal, deletion or supersession stops reads immediately.

**Validates: Requirements 18.2, 18.3, 18.4, 18.5, 22.1, 22.3, 22.4, 22.8**

### Property 17: Every Gate opening is release-triggering and reconciled
For any exact Attempted access whose Gate changes from closed to open because of Clearance, fresh Substantive consent, restored `conflict_screen` permission, restored active Recipient status or any later Gate predicate, the transition emits the same idempotent Held-release intent. If immediate emission is missed or fails, a reconciliation pass emits that intent no later than five minutes after the opening, provided the Held request remains non-terminal.

**Validates: Requirements 8.8, 9.4, 12.3, 12.4, 13.8, 13.9, 13.10**

### Property 18: Terminal Held intents never release
For any Held request in `withdrawn`, `revoked`, `cancelled` or `expired`, every immediate release, reconciliation pass, retry and stale-worker commit leaves all Recipient message, receipt and job stores unchanged. For any valid non-terminal Held request whose release fails transiently while the Gate remains open, the same intent remains retryable until exactly one release succeeds.

**Validates: Requirements 8.5, 8.7, 8.8, 11.7, 13.7, 13.11, 13.12, 13.13**

## Error Handling
**Body shape.** Every application error, including every validation failure raised by application code, uses the Problem body `{code, message, retryable, correlation_id}` from `app/core/problem.py`, with the status as the HTTP status and not in the body. FastAPI's `{"detail": [...]}` appears only when schema validation fails before application code runs, and then it omits rejected input (`operations` Requirement 12). The screening routes parse bodies by hand, so their invalid bodies are Problem 422 `invalid_request` with a fixed message and no party data.

| Condition | Response | Raised in |
|---|---|---|
| Body not valid JSON or wrong shape | 422 `invalid_request` (Problem) | `api/screening._parse` |
| Party, role, count, recipient or `client_request_id` invalid; bad decision, reason code or validity | 422 `screening_input` | `screening.ScreeningInputError` |
| Matter or screening not the caller's; not a screener; unknown id | 404 `not_found` | `screening.ScreeningAccessError` |
| Package hash differs from the rebuilt package | 409 `screening_stale` | `screening.ScreeningStale` |
| Move not allowed; decision on an expired screening | 409 `screening_state` | `screening.IllegalTransition` |
| Operation or request id reused with other content; stale revision | 409 `screening_conflict` | `screening.ScreeningConflict` |
| Substantive scope or protected step without Substantive access | 409 `screening_required` | `reply_scope.ScreeningRequired`, `api/reviews._scope_problem`; planned `authorize_access` denial |
| Missing reply scope | 422 `reply_scope_required` | `reply_scope.ReplyScopeRequired` |
| Request that carries facts, Gate closed | planned: 202 with only `state: held` and `held_request_id`; no Recipient message, receipt, job or wake | `screening.hold_request` |
| Held release revalidation fails while intent remains valid | no release; same intent remains eligible for idempotent retry | `screening.release_held` through durable outbox dispatcher |
| Held intent withdrawn, revoked, cancelled or expired | no release; terminal state is unchanged | release fence and reconciliation terminal filter |
| Immediate release-intent emission missed or failed | next bounded reconciliation, no later than five minutes, emits the same intent if the exact Gate is open | `screening.reconcile_held_requests` |
| Held request after reminder maximum or authority expiry | planned: client status `unresolved`, nothing sent | `screening.release_held` |

Every mutation route commits once and rolls back on any `ScreeningError`. A decision on a lapsed screening raises `IllegalTransition` after the service flushed `expired`, and the route rolls that back. The next read still reports `expired`, because the Gate and the views read the clock. A failed hold rolls back quarantine, Held intent, optional Recipient reference, budget reservation, outbox intent and notification together. A failed fenced release rolls back every Recipient record and leaves the non-terminal intent eligible for the same idempotent retry; it never partially materialises or charges again.

Planned codes (names are proposals): 409 `substantive_consent_stale` (scope changed after preview), 409 `substantive_consent_state`, 409 `consultation_stale`, 409 `consultation_state`, 409 `consultation_conflict`, 404 for an unauthorised consultation decision (Requirement 17.8), 409 `export_not_permitted`.

## Testing Strategy
### Existing tests mapped to requirements
`backend/tests/test_conflict_screening.py` covers the built screening flow. `backend/tests/screening_helpers.py::api_clear_screening` takes a matter through the real endpoints to `cleared`. No test carries a B09 to B12 label.

| Requirement | Tests |
|---|---|
| 1 Separate gate | `test_consent_alone_is_not_enough`; `test_screening_alone_is_not_enough`; `test_no_system_path_can_clear_a_screening`; `test_screening_is_per_recipient_and_per_matter` |
| 2 Package | `test_http_flow_preview_request_replay_inbox_decide_status`; `test_http_errors_and_urls_never_carry_party_names` |
| 3 Approval | `test_request_is_idempotent_and_changed_package_is_stale`; `test_only_the_matter_owner_can_request` |
| 4 States | `test_happy_path_through_every_state`; `test_other_outcomes`; `test_transition_table_has_no_way_out_of_terminal_states_or_back_to_start`; `test_illegal_transitions_from_requested_are_refused`; `test_terminal_states_cannot_be_decided_again` |
| 5 Decisions | `test_screener_decision_is_idempotent_and_revision_guarded`; `test_clearance_needs_a_reason_and_a_bounded_validity`; `test_only_a_member_with_the_screening_permission_can_decide`; `test_a_firm_can_revoke_a_clearance_it_gave` |
| 6 Inbox | `test_other_firms_and_other_clients_cannot_see_or_touch_a_screening` |
| 7 Client view | `test_a_conflict_is_reported_to_the_client_neutrally`; `test_party_names_never_reach_errors_events_or_logs` |
| 8 Expiry | `test_expiry_takes_effect_immediately_without_any_sweeper`; `test_client_withdrawal_revokes_a_clearance_immediately`; `test_sweeper_expires_pending_work_but_can_never_clear` |
| 9 Re-screen | `test_changed_parties_invalidate_the_earlier_clearance` (parties only) |
| 10 Pre-screen holds | none that proves quarantine; `test_pre_screening_uploads_stay_owner_scoped` asserts only the package keys and is replaced by task 1.5 |
| 11 Consent | `test_consent_alone_is_not_enough`; `test_both_open_the_gate_and_revoked_consent_closes_it` (mandate-based; exact scope is untested) |
| 12 Gate | `test_substantive_reply_needs_screening_and_consent_but_service_info_does_not`; `test_substantive_reply_is_allowed_when_both_conditions_hold`; `test_expiry_between_draft_and_approval_blocks_the_send`; `test_require_for_checks_both_halves_directly`; `test_professional_connections_never_confer_client_access` |
| 13 Held | `test_firm_model_gets_no_client_facts_without_screening`; `test_firm_model_runs_once_screening_and_consent_exist`; `test_service_queries_without_client_facts_are_never_held` |
| 14 to 24 | none |

### Tests to add, by requirement
| Area | Test | Owning task |
|---|---|---|
| Exact scope (11, 12) | a consent for one fact key, one file or one purpose denies every other; a consent past expiry or revoked denies; consent may not widen the Clearance scope; the two-identifier helper is non-authoritative and never opens an access | 1.4, 1.5 |
| Cross-store quarantine (10, 13.6, 16.8) | after a closed-Gate send, search every Recipient-owned message, receipt, job, index, model context and staff view for generated fact, file-name and narrative markers: none; assert the Held intent is payload-free and any Recipient reference is random and content-free | screening 2.3 plus consent 8.3 |
| Original-identity fenced release (13.5, 13.11, 13.13) | race duplicate transition events, reconciliation and competing workers; exactly one message, receipt and job use the original thread and `client_message_id`, one budget reservation is consumed, only covered fields leave quarantine, and revoke between claim and commit releases nothing | screening 2.2 plus consent 8.3; needs durable 3 |
| Gate-opening triggers and bounded reconciliation (13.8 to 13.10) | independently open the Gate by Clearance, fresh consent, restored Screener permission and restored Recipient active status; each emits the same intent; suppress/fail immediate emission and prove reconciliation emits it within five minutes | screening 2.2; cross-spec hooks in identity/presence; needs durable 3 |
| Terminal Held intents (13.7, 13.12, 13.13) | withdrawn, revoked, cancelled and expired intents reject immediate and reconciled release; a transient failure on a valid non-terminal intent remains retryable under the same identity | screening 2.2 |
| Direct chat (23.7 to 23.10) | grant revoked or expired between two protected steps denies the second; later message text cannot add a field or file | 10.1 |
| Neutral statuses (7.8, 13.3, 22.7) | every recipient-side invalidation yields the fixed label; no status text contains another client's data | 3.2, 2.1 |
| File sharing order (22.8) | membership exists before the read route is callable; a read outside the membership, after withdrawal, deletion or supersession is denied | 9.1 and `private-documents` 11.1 |
| Notification handoff | each event creates at most one notice with no party name, through the `operations` record | 4.5 |
| Error shape | custom errors are Problem bodies; schema-validation-before-app returns `detail` without rejected input | 1.5 |
| Consultation | exact approval, single delivery, restart, uncertain delivery, revocation, truthful status, export | 5.9, 7.3 |

### Scenario mapping
| Scenario | Nearest test today | Status |
|---|---|---|
| B09 direct upload before screening | `test_pre_screening_uploads_stay_owner_scoped` | Weak: asserts the package holds no narrative. Needs the quarantine test above. |
| B10 no screen result, no screener or no response | `test_sweeper_expires_pending_work_but_can_never_clear`; `test_consent_alone_is_not_enough` | Partial: the sweeper is tested, not scheduled. |
| B11 limited intake | none | Not built (task 4.1). |
| B12 party, scope or firm change | `test_changed_parties_invalidate_the_earlier_clearance` | Parties only. |
| A16 whole journey | `test_m2_network_proof.py::test_m2_full_network_proof` | Nearest only; no consultation step. |

### Coverage gaps to close
1. Implement one Hypothesis test per property. Properties 17 and 18 need generated Gate-opening transitions, clocks, duplicate intents, missed emissions and terminal states; Property 11 needs generated cross-store marker scans; Property 12 needs release races under the Original intent identity.
2. Screening task 2.2 now covers every Requirement 13.8 Gate-opening transition, the at-most-five-minute Requirement 13.9 backstop, missed emission, terminal intents and retries. It also names the cross-spec hooks for restored `conflict_screen` permission and restored active Recipient status. These paths and tests remain unimplemented.
3. The cross-spec plan now makes `durable-runtime` group 3 a prerequisite of screening 2.2. The outbox dispatcher, claim lease and fence remain implementation prerequisites and are not built merely because the edge exists.
4. Screening task 2.3 and consent task 8.3 now assign the cross-store no-leak and Original-identity exactly-once regressions. No test evidence exists yet.
5. Add a test that `expire_due` runs from the worker sweep.
6. Add frontend tests for the client step and the Screener screen.
7. Label the existing tests with B09 to B12.

### Correctness properties
The properties are in the top-level "Correctness Properties" section above.

## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**. Evidence names current symbols and tests. "Owning task" is the task in this or another spec's `tasks.md` that is supposed to close the gap. Corrected task coverage records planned work but does not count as application implementation or test evidence.

| Req | Status | Evidence | Gap and owning task |
|---|---|---|---|
| 1.1 to 1.6 | Built | module doc and `substantive_access` in `screening.py`; `test_screening_alone_is_not_enough` | none |
| 2.1 to 2.9 | Built | `build_package`, `preview`; `api/screening.py` preview route; `test_http_errors_and_urls_never_carry_party_names` | none |
| 3.1 to 3.8 | Built | `request_screening`; indexes in `models/screening.py` | none |
| 3.9, 3.10 | Built | nothing else is created on approval | no test asserts it (task 1.5) |
| 4.1 to 4.8 | Built | `TRANSITIONS`, `ck_screening_cleared_by_human`, `_transition`; `test_transition_table_…` | none |
| 5.1 to 5.7, 5.9, 5.10 | Built | `decide`; `test_screener_decision_is_idempotent_and_revision_guarded` | the requesting client can also clear (Open question 3; task 4.2) |
| 5.8 | Built | no automatic matching exists | no flagging either |
| 6.1 to 6.5, 6.8 | Built | `inbox`, `screener_view`; `test_other_firms_and_other_clients_cannot_see_or_touch_a_screening` | none |
| 6.6 | Not built | `screener_view` writes nothing | task 4.4 (`screening_reads`; retention class from `operations`) |
| 6.7 | Not built | no event emitted, no notification record | emit the event here (task 4.5); the record is `operations` Requirement 35, task 17 |
| 7.1 to 7.4, 7.6, 7.7 | Built | `client_status`, `client_view`; `test_a_conflict_is_reported_to_the_client_neutrally` | `GET /v1/conflict-screenings/{id}` tries the client view first |
| 7.5 | Not built | `frontend/src` has no screening screen | task 3.2 |
| 7.8 | Not built | no recipient-side invalidation label | tasks 1.1, 1.2, 3.2 |
| 8.1, 8.3, 8.4, 8.6 to 8.9 | Built | `_lapse_if_due`, `withdraw`, `_screening_ok`; expiry and withdrawal tests | none |
| 8.2 | Partial | `expire_due` and its test exist; the worker sweep runs `expire_due_tasks` only | task 1.3 |
| 8.5 | Partial | the worker re-reads the Gate at each wake | nothing cancels queued disclosures at expiry or withdrawal (tasks 2.2, 5.4) |
| 8.10 | Partial | a fresh Screening gets a new id; no Substantive consent exists | task 1.4 |
| 9.1, 9.3, 9.6, 9.7 | Built | supersede loop; per-Recipient binding; changed name is a changed hash | none |
| 9.2 | Not built | `_screening_ok` does not rebuild the package; `_invalidate_dependents` touches previews and mandates only | task 1.1 |
| 9.4 | Not built | `_screening_ok` checks `decided_by_user_id is not None`, not the live permission | task 1.2 |
| 9.5 | Partial | the Gate closes at the next read | no pending-disclosure invalidation (tasks 2.2, 5.7) |
| 10.1 to 10.5, 10.7 | Not built | `inbox.stage_message` stores the mandate's facts block in the Recipient-owned message; `screening_hold` and the console only hide it | tasks 2.3, 10.1; handoff to `consent-and-agent-network` Requirement 13.9 |
| 10.6 | Not built | no minimal-party-question flow | task 3.2 |
| 10.8 | Not built | no quarantine to release from | tasks 2.2, 2.3 |
| 11.1 to 11.4, 11.8 | Not built | `_consent_ok` accepts any active mandate that names the Recipient | task 1.4 |
| 11.5 | Partial | live rows are read; the date-string compare against `expires_at` is not database time | task 1.4 |
| 11.6 | Built | the Gate requires both halves | none |
| 11.7 | Partial | revoking the mandate closes the Gate and ends all sending | task 1.4 |
| 12.1, 12.2 | Partial | `substantive_access` returns the two halves; it takes only matter and Recipient | exact Attempted access: task 1.4 |
| 12.3, 12.4 | Partial | live expiry, consent, Recipient status | topic, package and Screener authority checks: tasks 1.1, 1.2 |
| 12.5, 12.6 | Not built | no exact-scope check | task 1.4 |
| 12.7 | Built | no cache; live rows | none |
| 12.8 | Partial | callers: `professional_agent`, `reply_scope`, `thread_control` | each new reader must call the Gate (tasks 5.4, 9.1) |
| 12.9 | Partial | `reply_scope.require_for` refuses unknown scope with 409 `screening_required` | the non-substantive boundary validator belongs to `professional-agent-runtime` Requirement 5.6 |
| 12.10 | Partial | 409 `screening_required` for review approve and human reply | no equivalent denial for every protected step; Recipient payload exists before the Gate (task 2.3) |
| 12.11 | Built | `capabilities.substantive_responses` | none |
| 12.12 | Not built | the two-identifier function is the authority | task 1.4 |
| 12.13 | Partial | `require_for` gates the reply approval | the reviewer's own Clearance, consent and matter permission are untested (task 1.5) |
| 13.1 | Partial | no model call and no facts on the console, but the payload sits in the Recipient-owned message row | sender-side quarantine and payload-free Held intent are not built (tasks 2.3, 10.1; consent 8.3) |
| 13.2 | Built | `test_service_queries_without_client_facts_are_never_held` | none |
| 13.3, 13.4 | Not built | the worker writes `declined`; the client reads "declined to answer automatically" | task 2.1 |
| 13.5 | Not built | the current decision is terminal; nothing resumes and no Original-intent release exists | task 2.2 must use the durable group 3 dispatcher |
| 13.6 | Not built | see 10.1 | tasks 2.3 and consent 8.3 now assign the cross-store marker tests; no implementation or test evidence exists |
| 13.7 | Not built | no reminder maximum or unresolved status | tasks 2.1, 2.2 |
| 13.8 to 13.10 | Not built | no Gate-opening producer emits a Held-release intent; no held reconciliation pass exists | task 2.2 now covers screening, consent, restored Screener permission, restored Recipient status, any later Gate-opening transition and reconciliation at no more than five minutes; durable 3 and identity/presence hooks remain implementation prerequisites |
| 13.11 | Not built | no release fence or exact pre-commit revalidation for Held work | task 2.2 plus durable 3 |
| 13.12, 13.13 | Not built | no terminal Held-intent predicate or retry state exists | task 2.2 now specifies terminal and transient-failure tests; implementation and evidence remain absent |
| 14.1 to 14.7 | Not built | no brief, no package, no consultation path; allowed delegation actions exist in `delegation_runtime.ACTIONS` | tasks 5.1, 5.2, 5.3 |
| 15.1 to 15.8 | Not built | none | tasks 5.1, 5.3, 6.1 |
| 16.1 to 16.7 | Not built | `OutboxEvent` exists; no dispatcher builds effects and no consultation type exists | task 5.4; dispatcher is `durable-runtime` task 3 |
| 16.8 | Not built | see 10.1 | tasks 2.3, 5.4 |
| 17.1 to 17.10 | Not built | the runtime forbids `automatic` for `accept_consultation_request` | tasks 5.5, 6.2 |
| 18.1 to 18.10 | Not built | no consultation status exists | tasks 5.6, 6.1 |
| 19.1 to 19.9 | Not built | runtime branches exist for review only | task 5.7 |
| 20.1 to 20.8 | Not built | no export code | tasks 7.1 to 7.3 |
| 21.1 to 21.7 | Not built | assessments and readings exist elsewhere; nothing binds them to an approved package | tasks 8.1, 8.2 |
| 22.1 to 22.8 | Not built | no sharing path; no membership record | task 1.6 (membership and exact access decision first), `private-documents` 11.1 (read route second), task 9.1 (sharing workflow and selection third). The plan edges run one way, `screening:1 → documents:11.1 → screening:9.1`, with the package-membership split in task 1.6. |
| 23.1, 23.3, 23.6 | Partial | the personal-agent path exists with a mandate; firm isolation is built in the registry and inbox | consultation is not on it |
| 23.2, 23.4, 23.5, 23.7 to 23.10 | Not built | no direct chat | grant: `consent-and-agent-network` task 8.2; composition here: task 10.1 |
| 24.1 to 24.7 | Not built | `test_m2_network_proof.py::test_m2_full_network_proof` is the nearest | tasks 11.1, 11.2; `roadmap` runs it |

### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.

1. `get_screening` answers 404 only when the caller is neither the client nor a screener, so a Screener can read a package whose Screening is `expired` or `withdrawn`.
2. `decide` flushes an `expired` move and then raises `IllegalTransition`. The route rolls the flush back, so the stored row stays unexpired until the next write or sweep.
3. `_consent_ok` compares a date string to the mandate's `expires_at`, and no code sets `expires_at`, so the check passes. The exact consent replaces it.
4. `_screening_ok` picks the latest Screening by `created_at`. A new `requested` Screening after a `cleared` one closes the Gate until the new one is cleared.
5. `ScreeningConsent` is not linked by a foreign key from the Screening. `consent_id` is a plain string.
6. The migration `a82cfb907a65` downgrade refuses to drop the screening tables when they hold rows.
7. The Gate gives no reason to the caller beyond the two booleans. The worker records only `screening_required`.

## Differences from the old spec
1. **State names.** The old R24.1 and docs/11 use `not_started`, `pending`, `needs_information`, `restricted_intake`, `authorised_to_proceed`, `declined`, `expired` and `revoked`. The code uses `not_started`, `requested`, `in_review`, `cleared`, `conflict`, `needs_information`, `expired` and `withdrawn`. This spec uses the code's names. `cleared` stands for `authorised_to_proceed` with a recorded intake scope. `restricted_intake` becomes that scope (task 4.1). `conflict` stands for `declined`, shown to the client as `unavailable`. `withdrawn` covers client withdrawal and supersession, and a firm's later revoke is `conflict`.
2. **Substantive consent.** The old R24.2 says "separate package consent". An earlier draft of this design let the active mandate serve. The corrected requirements forbid that: Substantive consent is its own exact, scope-bound record.
3. **Pre-screen storage.** The old task 8.10 says "owner-scoped pre-screen upload hold". The corrected rule is sender-side quarantine with an opaque Recipient reference for every substantive payload, not only uploads.
4. **Held requests.** The old design ended a held request as `declined`. The corrected rule releases it automatically when the Gate opens.
5. **Direct entry.** Docs/09 step 3 treated direct chat as a future path. It is P0 under an immutable grant that `consent-and-agent-network` owns and this feature rechecks.
6. **Screener inbox.** The old task 8.4 mixes the Screener's inbox, the professional's response state and the review inbox. This spec keeps the Screener's inbox (built) and the consultation inbox (planned). The review inbox is built in `professional-agent-runtime`.
7. **Package and manifest.** The old task 8.1 describes one immutable share package and manifest for every share. The disclosure preview and mandate in `consent-and-agent-network` do that for messages. This spec keeps the immutable package, manifest and membership for the final consultation package, for export and for file sharing.
8. **Native handoff.** The old task 11.6 stays deferred. P0 export is manual (Requirement 20.8).
9. **Consultation acceptance.** The old R07.1 lets the assigned professional accept. This spec adds that acceptance is a human act recorded as `human_required` and is not a booking or engagement.
10. **Notification.** The old R24 text implied email. P0 uses the in-app record owned by `operations` Requirement 35.
11. **Out of scope here.** The runtime's release, review and takeover stay in `professional-agent-runtime`. Referral between professionals is `consent-and-agent-network` Requirement 17.4. Professional connections are not in this spec. Retention rules go to `operations`.
