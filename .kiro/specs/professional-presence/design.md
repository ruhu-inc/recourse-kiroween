# Design Document
## Overview
This design covers who a professional is on the platform and how clients and peers find them. The implementation audit is against current repository revision `8baa52e`; requirements define the target contract, while "Current state and gaps" records what the code actually enforces. Symbol names are authoritative; inherited line pointers are non-normative snapshot aids.
The design has five parts:
1. **Profile.** `POST /v1/profiles` creates a `lawyer_profiles` row, provisions a `lawyer` or `firm` agent and holds a pending handle. `GET /v1/profiles/mine` lists the profiles the caller may act for. There is no update route.
2. **Verification.** An owner posts evidence, which creates a `pending` row. Only an operator can decide it. The target record stores a private stable internal reviewer id and resolves a safe name only for authorised views. Current code instead stores and returns the raw auth subject; this is a gap, not a supported response contract. `professional_service.is_verified` computes currency when it is read. Nothing changes a record's state when its date passes.
3. **Registry fact.** An agent is in the Registry when it has a published configuration, a `lawyer` or `firm` type and a current verification. Every surface that needs this fact repeats the check. No shared function exists.
4. **Handle.** `agent_handles` holds each handle and its history. `handles.py` holds the pure rules. `handle_service.py` holds the lifecycle. `docs/14-agent-handles.md` is absorbed into this design and can be retired (see "Handles: what docs/14 said, and where it lives now").
5. **Connections.** `professional_connections` holds one row per pair of profiles. Every change is a stored command with a receipt. A connection has no reference to any matter.
Pause, suspension, reports, support access and data requests are not built. They are specified in the requirements and listed as gaps.
Everything a live agent does with a request belongs to `professional-agent-runtime`. Everything about authoring and publishing a configuration belongs to `professional-agent-builder`. Search and ranking belong to `consent-and-agent-network`.
## Architecture
### Verification and listing
```mermaid
stateDiagram-v2
    [*] --> pending: owner posts evidence
    pending --> verified: operator approve (expires_at optional)
    pending --> rejected: operator reject
    verified --> rejected: operator decides the same record again
    rejected --> verified: operator decides the same record again
    verified --> lapsed: expires_at passes (computed on read, no state change)
    lapsed --> verified: new current record
```
`lapsed` is not a stored state. It is the result of `verification_current` returning false. `expired` and `revoked` appear in a model comment and are never written.

### Verification reviewer identity
The decision endpoint authenticates the operator through `identity-and-organisations`, derives `principal.user_id`, and stores that private stable id (or the immutable `operations` action-record id) on the verification decision. It never treats `principal.auth_subject` as a public reviewer value. Owner/client profile responses omit reviewer identity. An authorised operator history view may call `people.acting_person_name` and returns only a safe display name or `A team member`. This spec owns verification persistence and response exposure; identity owns stable people ids and name resolution, while operations owns the generic operator-action receipt.

Current code does not implement this boundary: `Verification.reviewer` is free text, `decide_verification` receives `operator_subject`, and `VerificationRecordResponse.reviewer` returns the raw value. The migration must preserve old decisions without re-exposing legacy subjects.
A profile is Listed only when all of these hold. The first three are enforced by current Registry code. The last two are required by this spec and are gaps.
```mermaid
flowchart LR
    C[Published configuration] --> L{Listed?}
    V[Current verification] --> L
    T[Agent type lawyer or firm] --> L
    S[Agent status active] -.gap.-> L
    P[Profile not paused or suspended] -.gap.-> L
    L --> R[Registry entry]
    L --> H[Handle resolves as active]
    L --> M[Mandate preview accepts it]
    L --> N[Connections: available]
```
### Handle lifecycle
```mermaid
stateDiagram-v2
    [*] --> pending: profile created (suggested) or draft claims
    pending --> released: draft changes it, or 30 days pass
    pending --> active: publication (same transaction)
    active --> previous: owner renames (once in 30 days)
    previous --> active: same owner takes it back
    released --> pending: claimed again (row reused)
    reserved --> [*]: never claimable (operator grant is not built)
```
Only a `released` row, or the same owner's `previous` row, can be re-pointed. Any other row with a held skeleton refuses a claim.
### Connection lifecycle
```mermaid
stateDiagram-v2
    [*] --> pending: request
    [*] --> blocked: block with no invitation
    pending --> accepted: recipient accepts
    pending --> declined: recipient declines
    pending --> blocked: either side blocks
    accepted --> blocked: either side blocks
    declined --> pending: the decliner invites
    declined --> blocked: either side blocks
    blocked --> blocked: the other side blocks too
```
Every arrow is a stored `connection_commands` row with an authority snapshot and a result snapshot. There is no arrow out of `blocked`.
### Lock order in `connections._mutate`
1. Both `lawyer_profiles` rows, ordered by id, `FOR UPDATE`.
2. The actor's agent and membership (through `can_act_for_agent(lock=True)`).
3. The existing command with the same `operation_id`, if any.
4. The connection row `FOR UPDATE`.
5. For `request` and `accept`: both `agent_identities` rows, `FOR SHARE`, then all of both profiles' `verifications`, `FOR SHARE`.
## Components and Interfaces
### Endpoints
All endpoints need a signed-in user. Errors use the problem shape `{code, message, retryable, correlation_id}` from `app/core/problem.py`. The HTTP status is the response status and is not in the body. A request body that fails validation returns FastAPI's default 422 `{"detail": [...]}`.
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /v1/profiles` | `display_name`, `organisation_id?`, `jurisdictions[]`, `practice_areas[]`, `languages[]` (default `["en"]`) | 201 `ProfileResponse` | 404 no access to the organisation |
| `GET /v1/profiles/mine` | none | `ProfileResponse[]` | none |
| `POST /v1/profiles/{id}/verification` | `check_type` (1 to 64), `evidence_reference?` (up to 2048) | 201 `{id, profile_id, check_type, state: "pending", expires_at}`; no reviewer identity | 404 |
| `POST /v1/verifications/{id}/decide` | `approve`, `expires_at?` (`YYYY-MM-DD`) | 200 decision view with state and expiry; an authorised operator history may include `reviewer_display_name`, never a raw subject | 404 not an operator or unknown id; 422 bad date |
| `GET /v1/handles/check` | query `handle` (max 64), `profile_id?` | `{handle, available, reason, message, similar_to, suggestions[]}` | 404 `profile_id` not editable; 429 `rate_limited` |
| `PUT /v1/profiles/{id}/handle` | `handle`, `expected_revision?` | 200 `ProfileResponse` | 404; 409 `revision_conflict`; 409 `handle_taken`; 422 `invalid_format` or `reserved`; 429 `rename_too_soon`; 429 `limit_reached` |
| `GET /v1/handles/{handle}` | none | `{handle, status, moved_to, agent_id, profile_id, display_name, agent_type, verified}` | 404 |
| `GET /v1/connections/profiles` | none | `{id, display_name, available}[]` | none |
| `GET /v1/connections/discover` | query `profile_id`, `q` (max 100), `after`, `limit` (1 to 50) | `{profiles: DirectoryItem[], after}` | 404; 422 bad query |
| `GET /v1/connections` | query `profile_id`, `before`, `limit` | `{connections: ConnectionView[], before}` | 404 |
| `POST /v1/connections` | `operation_id`, `actor_profile_id`, `peer_profile_id`, `expected_revision`, `action` (`request` or `block`) | `ConnectionResult {command_id, committed_revision, replayed, connection}` | 404; 409 `connection_state`; 429 `connection_rate_limit`; 422 extra field |
| `POST /v1/connections/{id}/respond` | `operation_id`, `actor_profile_id`, `expected_revision`, `action` (`accept`, `decline` or `block`) | `ConnectionResult` | 404; 409 `connection_state` |
`ProfileResponse` fields: `id`, `organisation_id`, `agent_id`, `agent_type`, `display_name`, `jurisdictions[]`, `practice_areas[]`, `languages[]`, `publication_state`, `verified`, `handle`, `handle_state`, `handle_expires_at`, `handle_rename_after`.

The two verification success shapes above are the required interfaces. Current `VerificationRecordResponse` still requires `reviewer: str`, and both submission and decision routes return the model field. The decision route also lets FastAPI validate the body before its in-handler operator check, so an invalid body can reveal 422 to a non-operator; the corrected implementation must authenticate the operator before body parsing or use an operator-gated dependency.
`GET /v1/agent-registry` and `GET /v1/lawyer-matches` are specified in `consent-and-agent-network`. They return `handle` through `handle_service.active_by_agent`.
Not built: update a profile, list or revoke verifications, pause, resume, suspend, report, support access, data request and any operator handle action.
### Services
| Service | Responsibility |
|---|---|
| `app/api/professional.py` | HTTP mapping for profiles, verification and handles. Owns `_profile_response` and the per-process handle check limiter `_check_rate`. |
| `app/services/professional_service.py` | `create_profile`, `_owned_profile`, `verification_current`, `is_verified`, `submit_verification_evidence`, `decide_verification`. The target `decide_verification` accepts the stable operator user id, records the decision date from database time and never returns a subject. The current signature accepts `operator_subject`; configuration/publication code in the same module belongs to `professional-agent-builder`. |
| `app/services/handles.py` | Pure rules: `PATTERN`, `normalize`, `skeleton`, `validate`, reserved words and fragments, `slugify`, `suggestions`, `numbered`. |
| `app/services/handle_service.py` | Lifecycle: `claim`, `check`, `suggest`, `reserve_suggested`, `activate_for_publish`, `resolve`, `active_by_agent`, `current`. |
| `app/api/connections.py` | HTTP mapping and request models. Maps `ConnectionAccessError` to 404, `ConnectionRateLimit` to 429 and `ConnectionConflict` to 409. |
| `app/services/connections.py` | `profiles`, `discover`, `listing`, `respond_peer`, `mutate` and `_mutate`, `_available`, `_view`. |
| `app/services/people.py` (`owner_name`) | The owner name shown with each agent. Rules are in `identity-and-organisations`. |
| `frontend/src/components/ProfessionalBuilder.tsx` | Create form, `HandleSummary`, verification evidence form, verified and published badges. The builder parts belong to `professional-agent-builder`. |
| `frontend/src/components/HandleField.tsx`, `frontend/src/lib/handles.ts` | The handle input with a 300 ms debounced check, `AgentHandle` chip, the typing-hint pattern. |
| `frontend/src/components/ConnectionsPanel.tsx` | The Connections tab. |
| `frontend/src/components/ProfessionalConsole.tsx` | The practice shell and its tabs. |
## Data Models
### LawyerProfile (`lawyer_profiles`)
`id`, `owner_user_id`, `organisation_id?`, `agent_id` (unique), `display_name`, `jurisdictions`, `practice_areas`, `languages` (comma-separated text), `publication_state` (`draft` default, `published`, comment says `suspended`), `handle_renamed_at?`, `revision`, timestamps. Shortcut: a list entry that contains a comma is stored as two entries.
### Verification (`verifications`)
Target fields are `id`, `profile_id`, `check_type`, `evidence_reference?`, `reviewer_user_id?` (private stable foreign key to `users.id`) and/or `operator_action_id?`, `state`, `checked_at?`, `expires_at?`, and timestamps. A public or owner-facing view carries no reviewer identity. An authorised operator history resolves `reviewer_display_name` at read time through `people.acting_person_name` and never persists that display as authority.

Current schema differs: it has `reviewer` as required free text, empty until decision and then populated with the operator's auth subject; code writes `verified` and `rejected`; `checked_at` is the application server's local date; and `expires_at` is text. This requires a data migration and compatibility reader for historical rows. The migration must not copy a raw subject into a new public field or infer an operator identity when no user match exists.
### AgentHandle (`agent_handles`)
`handle` (primary key, 30), `skeleton`, `profile_id?`, `owner_user_id?`, `state`, `expires_at?`, `revision`, timestamps. Constraints: format check, state check, `state = 'reserved' OR profile_id IS NOT NULL`, a unique index on `skeleton` over `pending`, `active`, `previous` and `reserved`, and one `active` and one `pending` row for each profile. Migration `c7e2a9d4b501_agent_handles.py` creates it and backfills existing profiles (published agents `active`, drafts `pending`). It adds `handle_renamed_at`, left null, so the first rename is free.
### ProfessionalConnection (`professional_connections`)
`id`, `profile_a_id` < `profile_b_id` (check), `requested_by_profile_id?`, `state`, `blocked_by_a`, `blocked_by_b`, `revision`, timestamps. Unique on the pair. A check ties `state = 'blocked'` to the two flags. A check ties the requester to one of the pair, or to null only when `blocked`. No matter or client column exists.
### ConnectionCommand (`connection_commands`)
`id`, `connection_id`, `actor_profile_id`, `actor_user_id`, `client_operation_id`, `action`, `expected_revision`, `intent_hash`, `authority_snapshot`, `authority_hash`, `result_snapshot`, `result_hash`. Unique on (`actor_profile_id`, `client_operation_id`) and on (`connection_id`, `expected_revision`).
### AgentIdentity fields used here
`agent_type`, `owner_user_id`, `owner_org_id`, `display_name`, `status` (`active` default; nothing writes another value), `verification_state` (`unverified` for professional agents; never updated). Defined in `identity-and-organisations`.
### Settings used here
`operator_subjects` (comma-separated auth subjects) and `connection_requests_per_day` (default 20, 1 to 1000).
## Handles: what docs/14 said, and where it lives now
This section carries the decisions of `docs/14-agent-handles.md` so the document can be retired. Each rule has a requirement.
- **Decision.** Every published lawyer or firm agent has a unique, human-readable `@handle`. It is a public business identifier and never a credential. Personal agents and legal agents have none (Requirement 14.12). Every person, including clients and firm staff, has a private handle of their own (D54, `identity-and-organisations` Requirement 22): a row in this table with `account_user_id` set, in the same namespace, which `resolve` never returns. Reason it is private: a lasting public name would tie a person to private legal problems and let firms link the same person across matters. Nobody needs to find a client.
- **Principles.** (1) One meaning, forever: a handle that has represented a published agent never names anyone else (Requirement 17.6). (2) The badge proves, the handle names: no status words in a handle (12.5, 12.9). (3) Hard to spoof by design: a small ASCII alphabet plus the skeleton check (12, 13). (4) The database enforces it: unique indexes, not screens (13.2). (5) No squatting: pending handles expire and each account holds three (14.8, 14.9). (6) Always shown together with the display name and badge (19.2). (7) One rule set, in `handles.py`, with a test that keeps the frontend pattern equal (12.6, 12.8). (8) Refer to agents by id and show the handle (17.8).
- **Format.** `^[a-z](?:[a-z0-9]|-(?=[a-z0-9])){2,29}$`. Unicode is not accepted in P0, because it needs full UTS #39 handling. Revisit with multilingual support.
- **Skeleton, version 1.** Remove `-`, then `rn`→`m`, `vv`→`w`, `cl`→`d` left to right, then `0`→`o`, `1`→`l`, `i`→`l`, `5`→`s`, `8`→`b`. A table change is a migration that recomputes skeletons and never takes a handle from its holder.
- **Reserved.** Routes and product words (`admin`, `api`, `login`, `search`, `practice` and others), roles (`staff`, `team`, `moderator`, `system`) and official-body words (`court`, `judge`, `police`, `gov`, `bar`, `sra`, `nba` and others) are refused by skeleton. `recourse`, `official`, `verified` and `operator` are refused anywhere in a handle. A short offensive list is refused. At HEAD these lists are constants in `handles.py`. docs/14 wants operators to extend them as data and to grant a reserved name to a matching verified holder, with an audit entry. Neither is built (Requirement 20).
- **Lifecycle.** `pending`, `active`, `previous`, `released`, `reserved` (see the diagram). Creating a profile holds a suggested pending handle. A draft changes it freely and the old one is released at once. A pending handle expires after 30 days and lasts while the profile has a `pending` verification record. Publishing makes it active in the same transaction and is refused without one. A rename is allowed once in 30 days, by an atomic conditional update of `handle_renamed_at`; the old handle becomes `previous` and keeps resolving with a moved result. Deleting an agent would keep its handles with the owner for good. No delete feature exists.
- **Race safety.** Each claim runs in a savepoint. A lost race on the skeleton index becomes `HandleTaken`, which the route maps to 409 `handle_taken`. It is never a server error.
- **API.** `GET /v1/handles/check`, `PUT /v1/profiles/{id}/handle`, `GET /v1/handles/{handle}`, and an `@` search in `GET /v1/lawyer-matches` that resolves first and follows a rename. Responses that show an agent carry `handle` and never an account id. Sign-in is required in P0.
- **Experience.** Practice setup has a handle field under the name, suggestions, a 300 ms debounced availability check, inline reasons and fixes, and an accessible input with a fixed `@` prefix. The handle shows beside the name, then the Verified badge, on the directory, the contact picker, the consent screen, conversation headers and the practice console.
- **Abuse.** Impersonation reports, operator suspend, forced rename and handle blocks, and the audit trail are required by docs/14 and not built (Requirements 20 and 30). The check is rate limited to 60 a minute for each account, which stops casual enumeration.
- **Phase 2.** Firm handles with prefix protection, public `/@handle` pages and DNS-verified domains are Requirements 34 to 37 and are designed in "Handles phase 2" below. Unicode handles stay post-P0 (Requirement 38).
- **Take-aways from the Cued study (docs/14 section 16).** Keep the database as the final word on uniqueness. Keep the display name separate from the handle. Enforce every rule on the server. Keep one rule set. Return 409, not 500, on a lost race. Never release an old name at once. Rate limit the check. Never suggest status words. Key files by id.
- **Open questions in docs/14.** (1) "Previous handles never reassigned": kept, with one exception the code allows (Requirement 17.7). (2) Publishing requires a handle: built. (3) Firm handles for launch: Open question 10. (4) The reserved authorities list for launch countries: Open question 9.
## Handles phase 2
Open question 10 is decided: firm handles, prefix protection, public pages and verified domains are built now. Unicode handles are not.
### Firm handles
A firm handle is a row in `agent_handles` with `organisation_id` set and `profile_id` null. Sharing the table keeps one skeleton index over agents and firms, so `@hale-okafor` cannot be both a firm and an agent, and a race between the two is settled by the same unique index.
```mermaid
stateDiagram-v2
    [*] --> pending: firm claims, no Listed agent yet
    [*] --> active: firm claims while it has a Listed agent
    pending --> active: a firm agent is published (same transaction)
    pending --> released: firm changes it, or 30 days pass
    active --> previous: firm renames (once in 30 days)
    previous --> active: the same firm takes it back
```
- **Who.** A member with `manage_team` (`firm_service.member_access(..., manage=True)`). Anyone else gets 404, as for every firm route.
- **Limits.** One `pending` and one `active` firm handle per firm, by partial unique indexes on `organisation_id`. Firm handles do not count toward an account's three pending agent handles.
- **Activation.** `handle_service.activate_for_publish` also activates the firm's pending handle when the profile belongs to a firm, in the publication transaction. A claim made while the firm already has a Listed agent is `active` at once.
- **Renames.** `organisations.handle_renamed_at` is set by a conditional `UPDATE … WHERE handle_renamed_at IS NULL OR handle_renamed_at < now() - 30 days`, the same pattern as profiles.
- **Taking back.** A `previous` firm row can be re-pointed only to the same firm. `_owned_by` already refuses it for any profile, because the row has no profile.
### Prefix protection
`handles.prefix_skeletons(h)` returns the skeleton of every leading part of `h` that ends just before a hyphen: for `hale-okafor-housing`, the skeletons of `hale` and `hale-okafor`. A claim by a profile or a firm is refused with reason `firm_prefix` when any of them equals the skeleton of an `active` or `previous` firm handle of another firm.

The unique index cannot express "starts with", so the check is serialised with transaction-level advisory locks:
- a claim locks `handle-prefix:{s}` for each prefix skeleton `s` of the new handle, in sorted order, before it reads firm handles;
- a firm claim, rename or activation locks `handle-prefix:{skeleton of the firm handle}` before it writes.

A firm that commits first is seen by every later claim. A claim that commits first keeps its handle (Requirement 35.4). Locks are taken with `pg_advisory_xact_lock(hashtextextended(key, 0))` and released at commit. Suggestions drop any candidate inside another firm's prefix.

A firm handle that is a common word, such as `@lagos`, would keep every handle starting `lagos-` for that firm. Protection starts only once the firm has a Listed, verified agent, and operators can force a rename (Requirement 20.3, not built).
### Public profile pages
```mermaid
flowchart LR
    B[Browser /@x] --> H[Firebase Hosting rewrite /@**]
    H --> A[recourse-api GET /@x]
    A --> R{public_profile.resolve}
    R -->|agent, Listed| P[Agent page 200]
    R -->|previous| M[301 /@current]
    R -->|firm or domain| F[Firm page 200]
    R -->|anything else| U[Not available 404]
```
- **Serving.** The API renders the page itself (`app/api/public_pages.py`), so link previews get real metadata without a browser. Firebase Hosting rewrites `/@**` to `recourse-api`; the Vite dev server proxies `/@` paths that are not Vite's own. The page is plain HTML and CSS, with no script and no request back to the API.
- **What it reads.** `app/services/public_profile.py` builds a view from the profile, the agent, `people.owner_name`, the firm and its verified domains. It uses `professional_service.is_listed`, the shared check of Requirement 11.3, so a lapse, a non-active agent or an unpublished profile turns the page into the not-available page at once.
- **One not-available page.** Unknown, released, reserved, pending and unlisted handles all return the same 404 body, so the page reveals nothing about which case applies (Requirement 18.6).
- **Headers.** `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`, `X-Robots-Tag: noindex` unless `public_profiles_indexable` is on, and `Cache-Control: public, max-age=60` for a found page.
- **Links.** "Talk to this agent" is `/?agent=@{handle}`. Canonical and Open Graph URLs use the `public_app_url` setting, or the forwarded host when it is unset.
- **Limit.** 120 requests a minute per client address and per process, keyed by the first `X-Forwarded-For` entry. Like the handle check limit, it stops casual scraping; it is not a defence against a determined crawler.
- **Caching.** `PrivateResponseHeaders` keeps a page's own `public, max-age=60` for `/@` paths and sets `no-store, private` on everything else, as before.
### Verified domains
A firm proves control of a domain with a DNS TXT record, following Bluesky's model. The `.well-known` file method is left out: fetching a URL the firm chooses from our servers needs protection against requests to internal addresses, and DNS alone is enough for firms that run their own website.
```mermaid
stateDiagram-v2
    [*] --> pending: member adds the domain
    pending --> verified: TXT record matches
    verified --> verified: recheck passes (every 7 days)
    verified --> lapsed: three failed rechecks, a day apart
    lapsed --> verified: member checks again and it matches
    pending --> removed: member removes it
    verified --> removed: member removes it
    lapsed --> removed: member removes it
```
- **Record.** Name `_recourse.{domain}`, value `recourse-domain={token}`, where the token is 32 random hex characters kept for the life of the row.
- **Lookup.** `firm_domains.lookup_txt` uses `dns.asyncresolver` with a 5-second lifetime. Tests replace it. A timeout or a server failure is reported as "couldn't reach DNS"; no record, or no matching value, is reported plainly with what was found.
- **Uniqueness.** A partial unique index on `domain` where `state = 'verified'`. A second firm's check that would verify a domain another firm holds answers 409 `domain_taken` and leaves its row `pending`.
- **Rechecks.** The worker's `/tasks/reconcile` runs a `domain_recheck` pass through `isolated_pass`. It takes verified domains whose `next_check_at` is due, oldest first, up to the batch limit. A pass sets `next_check_at` 7 days ahead; a failure adds one to `failed_checks` and sets it 1 day ahead; the third failure in a row sets `lapsed`.
- **As a handle.** Input containing a dot is never an agent handle (Requirement 12.1), so `@okafor.law` is looked up as a verified domain and resolves to the firm.
### Phase 2 endpoints
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `PUT /v1/professional/firms/{id}/handle` | `handle`, `expected_revision?` (the firm's handle revision) | 200 firm view | 404; 409 `revision_conflict`, `handle_taken`; 422 `invalid_format`, `reserved`; 429 `rename_too_soon` |
| `GET /v1/handles/check` | adds `organisation_id?` | as before; `reason` may be `firm_prefix` | 404 when `organisation_id` is given and the caller lacks `manage_team` |
| `GET /v1/handles/{handle}` | `handle` may be a firm handle or `@domain` | adds `kind` (`agent` or `firm`), `organisation_id`, `firm_name`, `firm_handle`, `domains[]`, `agents[]` | 404 |
| `GET /v1/professional/firms/{id}/domains` | none | `{domains: [{id, domain, state, record_name, record_value, verified_at, checked_at, last_result}]}` | 404 |
| `POST /v1/professional/firms/{id}/domains` | `domain` | 201 domain view | 404; 409 `domain_exists`; 422 `invalid_domain`; 429 `limit_reached` |
| `POST /v1/professional/firms/{id}/domains/{domain_id}/check` | none | 200 domain view with `last_result` | 404; 409 `domain_taken`; 429 `rate_limited` |
| `DELETE /v1/professional/firms/{id}/domains/{domain_id}` | none | 204 | 404 |
| `GET /@{handle}` | none, no sign-in | 200 HTML, 301 to `/@current`, or 404 HTML | 429 HTML |

`GET /v1/professional/firms` adds `handle`, `handle_state`, `handle_expires_at`, `handle_rename_after` and `handle_revision` to each firm. `RegistryAgent`, `LawyerMatch` and `DisclosureRecipientView` add `firm_handle` and `domains[]`.
### Phase 2 data
- `agent_handles.organisation_id` (nullable, foreign key to `organisations`). The owner check becomes `state = 'reserved' OR (profile_id IS NULL) <> (organisation_id IS NULL)`, so a row names a profile or a firm, never both. New partial unique indexes: one `active` and one `pending` row per `organisation_id`.
- `organisations.handle_renamed_at` (nullable timestamp).
- `firm_domains`: `id`, `organisation_id`, `domain` (253), `token` (64), `state` (`pending`, `verified`, `lapsed`, `removed`), `verified_at?`, `checked_at?`, `next_check_at?`, `failed_checks`, `last_result` (64), `created_by_user_id`, `revision`, timestamps. A unique index on `domain` where `state = 'verified'`, and one on (`organisation_id`, `domain`) where `state <> 'removed'`.
- Settings: `public_app_url` (optional), `public_profiles_indexable` (default false).
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | A profile and its agent belong to the caller or to an organisation where the caller holds `publish`. | `professional_service.create_profile`; `_owned_profile` |
| 2 | A profile is bound to a `lawyer` or `firm` agent. | `create_profile` (`PROFESSIONAL_TYPES`); `LawyerProfile.agent_id` unique |
| 3 | An owner submission never produces `verified`. | `professional_service.submit_verification_evidence` (state `pending`); `SubmitVerificationEvidenceRequest` has no state, reviewer or expiry |
| 4 | Only an operator can decide, a non-operator gets 404 before record or body details are exposed, and the decision is attributed by private stable internal id rather than raw subject. | Operator and stable-name rules come from `identity-and-organisations`; current `api/professional.decide_verification` checks operator status in the handler but still validates the body first and `professional_service.decide_verification` stores the raw subject, so this invariant is partial. |
| 5 | An expiry is a canonical calendar date. | `schemas.DecideVerificationRequest.expiry_is_calendar_date`; `verification_current` |
| 6 | Verification currency uses the database date, on read. | `professional_service.is_verified` (`database_time`) |
| 7 | The Registry omits an agent without a current verification. | `api/network._registry_agents` |
| 8 | A preview refuses a recipient without a current verification. | `mandate_service._resolve_recipient` |
| 9 | A prepared reply is refused when verification or agent status changed. | `professional_agent.validate_prepared`; `prepare_request` |
| 10 | Handle format, reserved words and skeleton come from one module. | `handles.validate`, `handles.skeleton` |
| 11 | Handle uniqueness is a database index on the skeleton. | `AgentHandle` `uq_agent_handles_skeleton`; `handle_service.claim` (savepoint, `HandleTaken`) |
| 12 | The rename limit is part of the update that records the rename. | `handle_service.claim` (conditional `UPDATE … WHERE handle_renamed_at …`) |
| 13 | A pending handle is active only through publication, in its transaction. | `handle_service.activate_for_publish` called from `publish_configuration` |
| 14 | A `previous` handle is never given to another owner. | `handle_service._put` (`_owned_by`) |
| 15 | Unknown, released, reserved and other teams' pending handles all answer 404. | `handle_service.resolve` returning `None`; `api/professional.resolve_handle` |
| 16 | An unlisted agent resolves as `unavailable` to outsiders, with no name. | `handle_service.resolve`; `resolve_handle` returns only handle and status |
| 17 | A pending handle outlives its 30 days while a verification is under review. | `handle_service._live_pending` (`review_open`) |
| 18 | Handle checks are limited per account. | `api/professional._check_rate` (per process) |
| 19 | The actor of a connection command needs `connect` for that profile. | `connections._actor` |
| 20 | Both profiles must be available to request or accept. | `connections._mutate` (`_available`) |
| 21 | An operation id is idempotent per actor profile and bound to its intent. | `connections._mutate` (`ConnectionCommand` lookup, `intent_hash`); `uq_connection_operation` |
| 22 | A command applies only at the displayed revision. | `connections._mutate` (revision compare; conditional `UPDATE … revision`); `uq_connection_revision` |
| 23 | A connection carries no client or matter reference. | `models/connection.py` (no such column); `api/connections.Operation` (`extra="forbid"`) |
| 24 | The daily invitation count uses the UTC day and excludes blocks. | `connections._mutate` (`ConnectionCommand` count, `action == "request"`) |
| 25 | A relationship change and its receipt commit together or not at all. | `connections.mutate` (rollback on any exception) |
## Correctness Properties
*A property is a characteristic or behavior that should hold across all valid executions of a system, a formal statement about what the system should do. Properties connect human-readable requirements to machine-verifiable guarantees.*

The repository uses Hypothesis (`backend/.hypothesis`). Each property below is checkable with generated inputs.
### Property 1: Owner cannot verify
For any sequence of owner calls, no profile becomes verified unless an operator decided a record for it.
**Validates: Requirements 5.2, 5.3, 6.1, 6.2**
### Property 2: Verification currency
For any record, `verification_current` is true only when its state is `verified` and its expiry is empty or a canonical date on or after the database date. An expiry of any other form is never current.
**Validates: Requirements 7.1, 7.2, 7.3**
### Property 3: Lapse removes listing
For any profile whose last current record is no longer current, the Registry omits its agent, its handle resolves as `unavailable` to outsiders, a preview naming it is refused and a connection to it cannot start or be accepted.
**Validates: Requirements 8.1, 8.2, 8.3, 8.6, 11.3**
### Property 4: Handle uniqueness
For any set of concurrent claims, at most one handle holds a given skeleton among `pending`, `active`, `previous` and `reserved`, and every losing claim gets 409 and not a server error.
**Validates: Requirements 13.2, 13.3, 13.4**
### Property 5: Valid handles only
For any input string, `validate` returns a handle that matches the pattern and is not reserved, or raises `HandleError`. The frontend pattern equals the backend pattern.
**Validates: Requirements 12.1, 12.2, 12.4, 12.5, 12.7, 12.8**
### Property 6: One meaning, forever
For any handle that was `active` for a profile, every later resolution returns that profile's agent or `unavailable`, never another owner's agent.
**Validates: Requirements 17.6, 17.7**
### Property 7: Rename cooldown
For any sequence of rename calls on a published agent, at most one succeeds in any 30-day window, and every other is 429.
**Validates: Requirements 17.2, 17.3, 17.4**
### Property 8: Resolution leaks nothing
For any handle that is unknown, released, reserved or another team's pending, the response is identical.
**Validates: Requirements 18.4, 18.6**
### Property 9: No account ids
For any response that carries a handle or an owner name, the body contains no owner account id or auth subject.
**Validates: Requirements 11.4, 19.5, 21.3**
### Property 10: Command idempotence
For any connection command repeated with the same `operation_id` and intent, the stored relationship and receipt count are unchanged and the second response has `replayed` true. With a different intent, the second call is 409.
**Validates: Requirements 24.1, 24.2, 24.3**
### Property 11: Revision guard
For any two commands that carry the same displayed revision, at most one commits.
**Validates: Requirements 24.6, 24.7**
### Property 12: No client access through a connection
For any state of any connection, no connection route and no consent, send, review or screening check reads it as authority, and no route returns a peer's matters, clients or intake.
**Validates: Requirements 25.1, 25.2, 25.4, 25.5**
### Property 13: Stopped agents answer nothing
For any agent that is paused, suspended or unverified, no job commits a reply after that moment.
**Validates: Requirements 29.1, 29.2, 29.5**
### Property 14: Verification attribution stays private and safe
For any verification decision and any authorised or unauthorised reader, the stored reviewer reference is the authenticated operator's stable internal id, owner/client responses expose no reviewer identity, and an authorised reviewer label is either a safe server-resolved name or `A team member`, never an auth subject.
**Validates: Requirements 5.3, 5.7, 6.4, 6.5, 9.5**
## Error Handling
| Condition | Response | Raised in |
|---|---|---|
| Create profile: no access to the organisation, organisation inactive | 404 | `professional_service.OwnershipError` |
| Submit evidence: profile not editable | 404 | `OwnershipError` |
| Decide: not an operator, or unknown id | 404 | operator-gated decision route; current handler check must move before framework body validation |
| Decide: expiry not `YYYY-MM-DD` | framework 422 `{"detail": [...]}` | `DecideVerificationRequest`; this shape is distinct from custom Problem errors |
| Decide: safe attribution unavailable or legacy reviewer unresolved | no reviewer field in owner/client view; authorised operator history uses `A team member` or no name | target identity/presence boundary; not built |
| Handle check: profile not editable | 404 | `_owned_profile` |
| Handle check: over 60 a minute | 429 `rate_limited` | `_check_rate` |
| Claim: no permission | 404 | `_owned_profile` |
| Claim: `expected_revision` differs | 409 `revision_conflict` | `claim_handle` |
| Claim: bad format or reserved | 422 `invalid_format` or `reserved` | `handles.HandleError` |
| Claim: skeleton held | 409 `handle_taken` | `handle_service.HandleTaken` |
| Claim: rename inside 30 days | 429 `rename_too_soon` | `handle_service.RenameTooSoon` |
| Claim: fourth pending handle | 429 `limit_reached` | `handle_service.PendingLimit` |
| Publish: no handle | 409 `publication_blocked` | `PublicationError` (from `HandleRequired`) |
| Resolve: unknown, released, reserved, other's draft | 404 | `handle_service.resolve` |
| Connection: no `connect` permission, unknown profile or connection, peer unavailable | 404 | `connections.ConnectionAccessError` |
| Connection: stale revision, wrong state, reused operation id, actor not available, pending change in session, blocked | 409 `connection_state` | `connections.ConnectionConflict` |
| Connection: daily limit | 429 `connection_rate_limit` | `connections.ConnectionRateLimit` |
| Connection: extra field, bad id length, bad page size | 422 | request models |
Each connection command rolls the session back on any exception. The handle claim's savepoint rolls back a lost race and leaves the outer transaction usable.
The handle check limiter keeps a list of timestamps for each user id in memory. It is per process, so each Cloud Run instance limits on its own. It never evicts a user. Shortcut: acceptable for casual-enumeration protection; replace it with a shared limiter if abuse appears.
## Testing Strategy
Use example-based tests for UI, HTTP and fixed state transitions; integration/concurrency tests for database uniqueness, cooldown and locks; and one Hypothesis test per input-varying correctness property. Each property test runs at least 100 generated examples and carries the comment `Feature: professional-presence, Property N: <property title>`.

### Existing tests mapped to requirements
| Requirement | Tests |
|---|---|
| 1 Create | `test_professional_service.py::test_create_profile_and_draft_config`, `test_profile_without_agent_provisions_a_lawyer_agent`, `test_personal_agent_cannot_back_a_profile`, `test_firm_profile_requires_publish_membership`; `test_api_handles.py::test_a_new_profile_holds_a_suggested_handle_it_can_change` |
| 2 List mine | none directly |
| 3 Update | none (no route) |
| 4 Publication state | `test_professional_service.py::test_publish_requires_verification`, `test_publishing_supersedes_previous` (state of the configuration, not the profile) |
| 5 Evidence | `test_professional_service.py::test_owner_evidence_is_pending_not_verified`; `test_api_professional.py::test_owner_cannot_self_verify_and_publish` |
| 6 Decision | `test_professional_service.py::test_operator_decision_verifies`; `test_api_professional.py::test_non_operator_cannot_decide_verification`, `test_operator_verifies_then_owner_publishes`, `test_operator_verification_rejects_non_calendar_expiry_dates` (3 cases) |
| 7 Currency | `test_professional_service.py::test_expired_verification_does_not_count` |
| 8 Lapse | `test_mandate_service.py::test_grant_refused_when_recipient_loses_verification`; `test_api_network.py::test_preview_refuses_unverified_recipient`; `test_professional_agent.py::test_expired_verification_stops_execution` |
| 11 Registry | `test_api_network.py::test_clients_see_the_profile_name_not_the_owner_account_id`; `test_api_handles.py::test_handles_appear_where_agents_do_and_never_expose_account_ids` |
| 12 Format | `test_handles.py` (35 cases in total): `test_valid_handles_come_back_canonical`, `test_bad_formats_are_refused`, `test_reserved_words_and_their_look_alikes_are_refused`, `test_the_pattern_matches_the_database_check`, `test_suggestions_are_valid_whole_words_and_never_claim_status`; `frontend/tests/handles.test.mjs::the app's handle pattern is exactly the server's` |
| 13 Look-alike | `test_handles.py::test_look_alikes_share_a_skeleton`; `test_api_handles.py::test_check_explains_taken_similar_reserved_and_invalid`, `test_concurrent_claims_of_one_handle_or_look_alikes_give_one_success` |
| 14 Claim | `test_api_handles.py::test_a_new_profile_holds_a_suggested_handle_it_can_change`, `test_an_expired_pending_handle_can_be_claimed_by_someone_else`, `test_publishing_without_a_handle_is_refused` (also covers the limit of three), `test_a_person_cannot_take_an_agent_handle_by_profile`; `test_agent_handles_migration.py` |
| 15 Check | `test_api_handles.py::test_checks_are_rate_limited`, `test_check_explains_taken_similar_reserved_and_invalid` |
| 16 Publish needs a handle | `test_api_handles.py::test_publishing_activates_the_handle_and_renames_keep_the_old_one_forever`, `test_publishing_without_a_handle_is_refused` |
| 17 Rename | `test_api_handles.py::test_publishing_activates_the_handle_and_renames_keep_the_old_one_forever`, `test_concurrent_renames_inside_the_cooldown_give_one_success` |
| 18 Resolve | `test_api_handles.py::test_someone_elses_draft_and_unknown_handles_do_not_resolve`, `test_an_at_search_finds_the_exact_agent_and_follows_a_rename` |
| 19 Where handles appear | `test_api_handles.py::test_handles_appear_where_agents_do_and_never_expose_account_ids`; `frontend/tests/handles.test.mjs` (typing hints, first suggestion) |
| 21 Owner names | `test_api_network.py::test_clients_see_the_profile_name_not_the_owner_account_id` |
| 22 Discovery | `test_connections_api.py::test_connection_pages_and_directory_cursors_keep_actor_scope`; `test_connections.py::test_peer_unavailability_stops_acceptance_and_hides_new_private_profile_text` |
| 23 Request, respond, block | `test_connections.py::test_only_recipient_responds_and_history_survives_reopening`, `test_decline_prevents_repeat_invitations_but_allows_recipient_led_reconnection`, `test_either_participant_can_block_even_before_an_invitation`, `test_daily_rate_limit_does_not_prevent_blocking`, `test_daily_invitation_limit_uses_utc_even_if_database_time_has_another_offset`; `test_connections_api.py::test_real_http_invitation_recipient_response_and_exact_retry`, `test_http_rate_limit_is_explicit_and_does_not_stop_a_restricting_block` |
| 24 Commands | `test_connections.py::test_exact_retry_does_not_repeat_an_invitation_or_hide_newer_state`, `test_reverse_requests_race_without_implicit_acceptance`, `test_only_one_racing_response_commits_for_a_displayed_revision`, `test_failure_before_receipt_commit_rolls_back_the_relationship`, `test_connection_mutation_does_not_flush_or_commit_an_unrelated_private_edit`, `test_damaged_receipt_cannot_be_replayed_as_a_new_invitation`, `test_wrong_owner_and_revoked_role_cannot_read_act_or_replay`, `test_org_membership_needs_explicit_networking_permission`; `test_connection_migration.py` (3 tests) |
| 25 No client access | `test_connections_api.py::test_accepted_connection_cannot_enumerate_peer_intake_or_private_client_data`, `test_connection_payload_rejects_client_content_and_anonymous_or_wrong_principals` |
| 26 Connections screen | `frontend/tests/connections-panel.test.mjs` (5 tests: ambiguous response reuses the action, stale command refreshes, late data from another profile, recipient buttons separate, refresh discovers a new profile) |
| 27 to 32 | none (not built) |
| 33 Practice screens | `frontend/tests/professional-builder.test.mjs` covers the builder, publish gating and team, not the create form, the handle field or the evidence form |
`pytest --collect-only` collects `test_handles.py` (35), `test_professional_service.py` (21), `test_connections.py` (17), `test_connection_migration.py` (3) and `test_agent_handles_migration.py` (1). `test_api_handles.py`, `test_api_professional.py` and `test_connections_api.py` fail to collect in this environment (a missing database module). Their test names above come from reading the files: 12, 6 and 5 tests.
### Coverage gaps to close
- No migration or API test proves that verification decisions store only a stable internal reviewer/action id, owner/client responses omit reviewer identity, and authorised operator history resolves a safe name without exposing an auth subject (Requirements 5.7, 6.4, 6.5 and 9.5).
- No test proves a non-operator with an invalid decision body gets the same 404 as every other non-operator, before schema validation reveals 422.
- No test lists a lapse across all surfaces at once: Registry, handle resolution, preview, thread opening, send and connection availability (Property 3).
- No test that a send under an existing mandate to a lapsed agent is refused at send time (it is accepted today).
- No test of `GET /v1/profiles/mine` for a firm member whose permission was removed.
- No test that a pending handle outlives 30 days while a verification is `pending` (`_live_pending`).
- No test that an unlisted agent's handle resolves as `unavailable` for outsiders and as the agent for the owning team.
- No test that a verification can be decided twice and what is lost (Open question 3).
- No test that a new `rejected` record does not cancel an older current `verified` record.
- No test for `create_profile` with an inactive organisation, or with a blank display name.
- No frontend test of the create form, `HandleField` (debounce, ignored late answers, "Couldn't check right now"), `HandleSummary` or the evidence form.
- No test that a profile's list entries containing commas are split.
- Property 4, 7, 10 and 11 exist as example tests, not as generated tests.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Evidence names current symbols and contracts at repository revision `8baa52e`; target requirements take precedence over current shortcuts.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1 to 1.10, 1.12 | Built | `professional_service.py:106` `create_profile`; `api/professional.py:88`; `test_create_profile_and_draft_config` | none |
| 1.11 | Not built | `CreateProfileRequest.display_name` is a plain `str` (`schemas.py:346`) | Refuse a blank name with 422. |
| 2.1, 2.2, 2.3 | Built | `api/professional.py:105` | Add a test (2.4). |
| 2.4 | Built (untested) | `agents_user_can_act_for` runs on each request | Add a test. |
| 3 | Not built | no route changes name, jurisdictions, practice areas or languages | Blocked: open question 1. |
| 4.1, 4.2, 4.3, 4.6 | Built | `publish_configuration` sets `published` (`professional_service.py:595`); nothing else writes it | none |
| 4.4 | Built | the Registry reads the configuration and verification, not the profile state | none |
| 4.5 | Not built | `publish_configuration` never reads `profile.publication_state`; a suspended profile could be republished | Add the check (Blocked on open question 2 for the stored state). |
| 5.1 to 5.6 | Built | `professional_service.submit_verification_evidence`; `api/professional.submit_verification` | Current response includes an empty `reviewer` field; remove it from owner-facing schema. |
| 5.7 | Not built | `VerificationRecordResponse` always includes `reviewer`; decided rows can expose the raw value through the decision response. | Owner-facing responses must omit operator identity. |
| 6.1, 6.2, 6.3, 6.7, 6.9, 6.10 | Built | `api/professional.decide_verification`; `professional_service.decide_verification` | The operator check occurs in the handler after framework body validation; cross-spec Requirement 6.1-6.3 hardening remains. |
| 6.4, 6.5 | Not built | `decide_verification` accepts `operator_subject`, stores it in `Verification.reviewer`, and returns it. | Migrate to a private stable internal reviewer/action id and resolve only an authorised safe name through `people`; never expose a raw subject. Task 2.7. |
| 6.6 | Built | `DecideVerificationRequest.expiry_is_calendar_date`; bad dates are 422. | none |
| 6.8 | Not built | `decide_verification` overwrites state, reviewer, date and expiry of any record, in any state | Blocked: open question 3. |
| 7.1, 7.3, 7.4, 7.6, 7.7 | Built | `professional_service.py:193` `verification_current`; `:205` `is_verified` | none |
| 7.2 | Partial | currency uses the database date; `decide_verification` stamps `checked_at` with the server's local `date.today()` (`:236`) | Use the database date for `checked_at`. |
| 7.5 | Built | Registry `network.py:160`; handle `handle_service.py:401`; preview `mandate_service.py:133`; prepare `professional_agent.py:135`; commit `:305`; publish `professional_service.py:534`; connections `connections.py:70`; `ProfileResponse` `professional.py:66` | none |
| 8.1, 8.2, 8.3, 8.5 | Built | Registry, handle, `_resolve_recipient`, `prepare_request` | none |
| 8.4 | Partial | `open_thread` checks agent type and status only (`network.py:527`); `stage_message` does not check verification. A send under an existing mandate is accepted and the job fails later | Add the shared check to thread opening and staging. |
| 8.6 | Partial | publication and connections check verification; nothing else | none beyond 8.4 |
| 8.7 | Partial | an operator can re-decide the same record as `rejected`, which has the effect at once. No explicit revocation, no reason | Blocked: open question 3. |
| 8.8 | Built | currency is computed on read | none |
| 8.9 | Not built | `ProfileResponse.verified` is a boolean; the app shows "Not yet verified" | See Requirement 9. |
| 8.10 | Built | `_owned_profile` does not check verification | none |
| 9 | Not built | `ProfessionalBuilder.tsx:291` shows only a badge; the evidence form stays after a submit; no status endpoint | Add a verification status to `ProfileResponse` and the screen. |
| 10 | Not built | no list route; no operator screen | Blocked: open question 5. |
| 11.1 | Built | `network.py:144` `_registry_agents` | none |
| 11.2, 11.3 | Not built | the Registry checks no agent status or profile state; there is no shared check; `open_thread` is the only place that reads `status` | Build one `is_listed` function and call it from every surface. |
| 11.4, 11.5 | Built | `people.owner_name`; no fee or availability field | none |
| 11.6 | Built | `availability_message` is used only in the agent's prompt (`professional_agent.py:417`); the Registry does not return it | none |
| 11.7 | Built | specified in `consent-and-agent-network` | none |
| 12.1 to 12.9 | Built | `handles.py:21` `PATTERN`; `validate`; `test_handles.py`; `handles.test.mjs` | none |
| 12.4 (operator-extended list) | Partial | lists are constants in `handles.py` | Requirement 20.4. |
| 13.1 to 13.4 | Built | `handles.skeleton`; `uq_agent_handles_skeleton`; `handle_service.py:269` `claim`; `test_concurrent_claims_of_one_handle_or_look_alikes_give_one_success` | none |
| 13.5 | Built | `SKELETON_VERSION = 1` | none |
| 14.1, 14.3 to 14.12 | Built | `handle_service.py:334` `reserve_suggested`; `api/professional.py:270` | none |
| 14.2 | Built | `reserve_suggested` returns `None` at three | none |
| 14.9 (extension) | Built (untested) | `_live_pending` `review_open` (`handle_service.py:59`). The 2nd audit says it is missing; it is there | Add a test. |
| 14.13 | Not built | no prompt exists in the app | Add the one-time prompt for backfilled handles. |
| 15.1 to 15.6 | Built | `handle_service.py:178` `check`; `api/professional.py:251` | none |
| 16 | Built | `handle_service.py:360` `activate_for_publish`; `professional_service.py:590` | none |
| 17.1 to 17.8 | Built | `handle_service.py:269`; `test_publishing_activates_the_handle_and_renames_keep_the_old_one_forever` | none |
| 17.7 | Partial | built, and docs/14 principle 1 says "ever" | Open question (see "Differences"). |
| 17.9 | Built | `handle_rename_after` | none |
| 18.1 to 18.7 | Built | `handle_service.py:381` `resolve`; `api/professional.py:310` | none |
| 18.4 (suspension) | Partial | `resolve` hides unlisted agents; it cannot see a pause or suspension | Follows 11.2. |
| 19.1, 19.2, 19.3, 19.5, 19.6 | Built | `active_by_agent`; `LawyerDirectory.tsx:80`; `DisclosurePreview.tsx:61`; `HandleField.tsx` | none |
| 19.4 | Not built | `ConnectionsPanel.tsx` and `DirectoryItem` carry no handle | Add `handle` to connection views and the panel. |
| 19.7 | Not built | no copy button | Add it. |
| 20 | Not built | no audit table, no operator handle action, no reserved grant; `reserved` row state never written | Blocked: open questions 8, 9 and 10. |
| 21 | Built | `LawyerDirectory.tsx:84`; `DisclosurePreview.tsx:62`; `MatterTimeline.tsx:183`; `people.owner_name` | none |
| 22.1 to 22.5, 22.7, 22.8 | Built | `connections.py:127`, `:192`; `api/connections.py:83`, `:90` | none |
| 22.6 | Built | `Query(ge=1, le=50)` and `max_length=100` give 422 at the route | The service-level 409 is unreachable by HTTP. |
| 23.1 to 23.13 | Built | `connections.py:289` `_mutate`; `test_connections.py` | none |
| 24.1 to 24.12 | Built | `connections.py:279` `mutate`; `ConnectionCommand` constraints | none |
| 25.1 to 25.6 | Built | `models/connection.py`; `test_accepted_connection_cannot_enumerate_peer_intake_or_private_client_data` | none |
| 26.1 to 26.6 | Built | `ConnectionsPanel.tsx`; `connections-panel.test.mjs` | none |
| 26.7 | Not built | no handle in the panel | Same as 19.4. |
| 26.8 | Not built | no text says a connection shares no client information | Add it. |
| 27 | Not built | no route or state; `PAUSED` is a constant (`professional_service.py:43`) never set | Blocked: open question 2. |
| 28 | Not built | `SUSPENDED` constant never set; `publication_state` comment lists `suspended` only | Blocked: open questions 2 and 11. |
| 29.1, 29.2 | Partial | `prepare_request` and `validate_prepared` refuse on verification and `status != active`; nothing sets a stopped status | Follows 27 and 28. |
| 29.3 | Not built | `worker_failure.record` fails the job and writes no timeline event. This is `consent-and-agent-network` gap 24.6 | Fixed there; this spec only needs the stopped-agent reason text. |
| 29.4 | Blocked | Open question 4 | none |
| 29.5, 29.6, 29.7 | Not built | no shared status check; reviews are not examined | Specified in `professional-agent-runtime` for the review release; the shared check is a task here. |
| 30 | Not built | no model, route or screen | Blocked: open question 7. |
| 31 | Not built | no mechanism, no audit table | Blocked: open question 8. |
| 32 | Not built | no code | Blocked: open question 8. |
| 33.1 to 33.7 | Built | `ProfessionalBuilder.tsx:60` `create`; `HandleField.tsx`; `HandleSummary` | none |
| 33.8 | Partial | "Publish" is disabled without a handle or verification; the reason is shown for verification and for the handle (`:375`, `:385`) | none |
| 33.9 | Partial | the evidence form shows; status does not | Follows Requirement 9. |
| 33.10 | Not built | `create` sends `languages: ["en"]` (`ProfessionalBuilder.tsx:70`) | Add a language field or confirm Open question 13. |
| 33.11 | Not built | follows Requirements 27 and 28 | none |
| 34 | Built | `handle_service.claim_firm`, `firm_current`, `_activate_firm`; `api/firm_presence.py`; `test_firm_handles.py` | none |
| 35 | Built | `handles.prefix_skeletons`; `handle_service._lock_prefixes`, `_prefix_firm`; `test_firm_handles.py` | none |
| 36 | Built | `api/public_pages.py`, `services/public_profile.py`; `firebase.json` rewrite; `test_public_pages.py` | Open question 16 decides indexing. |
| 37 | Built | `services/firm_domains.py`; `api/firm_presence.py`; the worker's `domain_recheck` pass; `test_firm_domains.py` | The `.well-known` method is not built (Open question 10). |
| 38 | Built | `handles.validate` refuses non-ASCII on every write path | none (held as backlog) |
### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.
1. `GET /v1/handles/{handle}` is not called by the app. The `@` search goes through `GET /v1/lawyer-matches`. The "unavailable" result and the "isn't available right now" message are therefore never shown to a client.
2. `PUT /v1/profiles/{id}/handle` raises the profile's `revision` even when the handle does not change.
3. `can_act_for_agent` returns false for any agent whose status is not `active`. Setting such a status today would remove the owner's own access (Open question 2).
4. `create_profile` has an optional `agent_id` argument that the HTTP route never passes. It lets code attach a profile to an existing professional agent.
5. A user may own any number of profiles. The pending-handle cap of three limits drafts only.
6. `submit_verification_evidence` creates a new record on every call. A rejected owner can submit again, and an operator sees several rows.
7. `decide_verification` does not reject a decision on a record that is already decided. It also overwrites the private reviewer field with a raw auth subject and returns that field. The overwrite and exposure are implementation defects; neither is a compatibility promise.
8. The Registry reads jurisdictions and practice areas from the published configuration, not from the profile.
9. `ConnectionView.peer_display_name` is "Unavailable professional" for a peer that is no longer available, even in a list of past connections.
## Differences from the old spec
1. **No handle requirement.** The old spec has none. Handles are Requirements 12 to 20, from docs/14. The old R-numbers do not trace to them.
2. **R04.1 is split.** Profiles store jurisdictions, practice areas and languages here. The filter is a search rule and lives in `consent-and-agent-network` (Open question 9 there). The code ignores languages.
3. **R04.3 is not here.** The no-match rule is `consent-and-agent-network` Requirement 3. The code lists everyone as a fallback; that gap is listed there.
4. **R04.4 is split in three.** The removal of the verified state and the effect on every surface is Requirement 8. "Pause new public agent intake pending review" has two parts: refuse new requests (8.4, built in part) and a review step (Open question 3, not built). The code has no pause state and no revoke.
5. **R08.1 ownership and identity.** Suspension is Requirements 27 to 29, reporting is 30 and support access is 31. This spec owns those state transitions and verification records. `identity-and-organisations` alone owns stable people ids and safe display-name resolution, and `operations` owns the generic operator-action record. The current raw verification reviewer subject conflicts with that handoff and is not sanctioned by the old spec.
6. **R07.1 and R07.4 are elsewhere.** The professional's response to a consultation request belongs to `screening-and-consultation`. Referral authority is `consent-and-agent-network` Open question 3. Neither exists in the code.
7. **R07.2 and R07.3 are built.** The old spec says only "request, accept, decline, block" and "grant no access". The code adds idempotent operation ids, revision checks, a daily limit, the `connect` permission and a stored authority snapshot. Requirements 23 to 25 state these, since they are the safety properties.
8. **Verification revocation.** The old spec says "expires or is revoked". The code has expiry, and a re-decision that works as revocation by accident. Requirement 6.8 and Open question 3 ask for a real revocation and a history.
9. **Docs/14 against the code.**
   - Previous handles: docs/14 says "never reassigned". The code lets the same lawyer, firm or profile take back its own `previous` handle (`_owned_by`). Requirement 17.7 states this.
   - The pending-handle extension while a verification is under review is built (`_live_pending`). The 2nd audit says it is not.
   - The data model in docs/14 has an `organisation_id` column for firm handles and a `last_renamed_at` column. The code has neither; it has `handle_renamed_at` on `lawyer_profiles`.
   - Audit entries on every state change are not built.
   - The one-time prompt for backfilled handles is not built.
   - The copy button is not built.
   - The rate limiter is per process, as docs/14 section 17 says.
10. **Task status.** The old `tasks.md` shows nearly every task unchecked, even those the code implements. This spec's `tasks.md` lists only work that remains.
11. **R05.3 ownership (resolved).** The greeting is owned by `professional-agent-runtime` (its Requirement 10); `identity-and-organisations` now says so. This spec keeps the owner label on listings (Requirement 21).
