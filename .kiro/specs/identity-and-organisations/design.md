# Design Document
## Overview
This design covers who the caller is, what they own and how internal identities become safe display names. The implementation audit is against current repository revision `8baa52e`; requirements are the target contract. The "Current state and gaps" section distinguishes built, partial and unbuilt behavior. Symbol names are authoritative; inherited line pointers are non-normative snapshot aids.
The design has five parts:
1. **Sign-in.** `core/auth.get_principal` reads the bearer token, `verify_token` picks the verifier by the token's `alg` header and by what is configured, and `get_principal` builds a `Principal` and creates the `users` row on first sight. Clerk RS256 is the only production path. HS256 with `TEST_AUTH_SECRET` is test-only.
2. **Operators.** `Principal.is_operator` is true when the verified subject is in `OPERATOR_SUBJECTS`. Four modules check it and answer 404 to everyone else.
3. **Accounts and agents.** `GET/PUT /v1/account` store a harmless role label on `users`. `GET /v1/my-agent` and the first conversation message both provision the user's one personal agent under a user-row lock and a partial unique index. `create_profile` (in `professional-presence`) provisions `lawyer` and `firm` agents.
4. **Organisations.** `firm_service` creates a firm with a founder and changes members with a revision check and a last-manager guard. `authority.can_act_for_agent` answers who may act for a professional agent. Routes live in `api/builder.py` under `/v1/professional/firms`.
5. **Names and isolation.** `services/people.py` turns users and agents into display names. Ownership checks (`_load_owned`, `_owned_agent`, `_owned_profile`) raise one 404 for "missing" and "not yours".
Nothing in this feature calls a model. Authority is decided in code on every request.
## Architecture
### Sequence: a request from sign-in to Principal
```mermaid
sequenceDiagram
    autonumber
    actor U as Person (web app)
    participant CK as Clerk
    participant AG as AuthGate / lib/api.ts
    participant API as Backend API (get_principal)
    participant JW as Clerk JWKS
    participant DB as Cloud SQL
    U->>CK: sign in (Clerk SignIn form)
    CK-->>AG: session (useAuth)
    AG->>AG: useLayoutEffect: setTokenProvider(getToken)
    AG->>API: any /v1 call with Authorization: Bearer token
    API->>API: verify_token: read unverified alg header
    alt alg RS256 and Clerk configured
        API->>JW: signing key for token (cached 1 h, off the event loop)
        API->>API: decode: RS256, iss, exp, iat, sub, 5 s leeway; azp in parties
    else alg HS256 and test secret set and environment is not production
        API->>API: decode with TEST_AUTH_SECRET (tests only)
    else nothing configured
        API-->>AG: 401 "authentication is not configured"
    else anything else
        API-->>AG: 401 "unsupported token"
    end
    API->>DB: select user by auth_subject
    opt no row
        API->>DB: insert (auth_subject, display_name "") on conflict do nothing; commit; reselect
    end
    API->>API: is_operator = subject in OPERATOR_SUBJECTS
    API-->>AG: route runs with Principal(user_id, auth_subject, is_operator)
```
### Where each rule is checked
```mermaid
flowchart TD
    T[Bearer token] --> V[verify_token]
    V -->|401| X[Refused]
    V --> P[Principal]
    P --> O{Operator route?}
    O -->|not operator| N[404 not_found]
    O -->|operator| R[Operator route]
    P --> W{Record route}
    W -->|owner equals user_id| OK[Run]
    W -->|missing or not yours| N
    P --> F{Professional agent route}
    F --> A[authority.can_act_for_agent]
    A -->|user-owned: owner only| OK
    A -->|org-owned: active org + active membership + permission| OK
    A -->|otherwise| N
```
### Internal identity and display boundary
The verified auth subject is accepted only at the authentication boundary. `Principal.auth_subject` may be used to locate the private `users` row and to evaluate the server-configured operator list, but persisted business records name a person by `users.id`. A reviewer, author or operator action therefore stores a stable internal `user_id` or an immutable operator-action record id, never the raw auth subject as a public reviewer value.

When an authorised response needs a person-facing label, the server calls `people.person_name` or `people.acting_person_name`. Resolution uses the user's stored display name, then the eligible individual profile name, then `A team member`; missing users yield no person name. Owner labels use `people.owner_name`. Responses never fall back to `auth_subject` or another account identifier.

This spec owns that identity-to-name rule. `professional-presence` owns verification records and must migrate `Verification.reviewer` to an internal reviewer id and return only an authorised safe display name. `operations` owns the generic operator-action record. `professional-agent-runtime` owns reviewer attribution on released replies and consumes these identifiers; none of those handoffs may redefine naming or expose raw subjects.
### Lock order
Rows locked in this feature are taken in this order:
1. The user row (`select users.id ... for update`) for first-access agent provisioning in `my_agent` and in `conversation_work`.
2. The organisation row (`firm_service.member_access`, `for update`), then the membership row (`set_member`, `for update`).
3. For `can_act_for_agent(lock=True)`: the agent row, then the organisation row, then the membership row, each with a shared lock (`for share`).
The organisation lock in `member_access` and the shared locks in `can_act_for_agent` are on the same rows. A team write therefore waits for a permission check in progress, and the reverse.
## Components and Interfaces
### Endpoints
Custom application errors use the Problem shape `{code, message, retryable, correlation_id}` as the flat body. The HTTP status is the response status. FastAPI request-schema validation that occurs before application handling uses the framework `{"detail": [...]}` 422 shape. `unauthorized` is 401 with code `unauthorized`. `not_found` is 404 with code `not_found` and the message "Resource not accessible". Identity-bearing responses return internal user or agent ids only where the caller is authorised to use them; they never return an auth subject as a display value. Verification response ownership belongs to `professional-presence`, which must return a safe reviewer display name only to authorised operator views and omit a reviewer identity from owner/client views.
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| any `/v1` route except `GET /v1/coverage` | `Authorization: Bearer <token>` | route runs | 401 `unauthorized` ("missing bearer token", "malformed token", "invalid token: <ExceptionClass>", "token was issued for an unauthorised party", "unsupported token", "authentication is not configured") |
| `GET /healthz`, `GET /readyz`, `GET /v1/coverage` | none | per route | none for auth |
| `GET /v1/account` | none | `AccountView {account_role: str or null, has_practice: bool, handle: str or null, handle_rename_after: datetime or null}`; gives a non-guest account its person handle on first call (Requirement 22.1); `handle_rename_after` is when the next change is allowed, null when it is allowed now | 404 if the user row is gone |
| `PUT /v1/account/handle` | `{handle}` | `AccountView` | 422 `invalid_format` or `reserved`; 409 `handle_taken`; 429 `rename_too_soon`; 404 for a guest |
| `GET /v1/handles/check?handle=&account=true` | none | `HandleCheckResponse`, answered for the caller's own handle | 429 `rate_limited` |
| `PUT /v1/account/role` | `{account_role: "personal" or "professional"}` | `AccountView` | 422 on any other value; 404 |
| `GET /v1/my-agent` | none | `MyAgentResponse {agent_id, agent_type, display_name, status}` | none expected |
| `GET /v1/professional/firms` | none | `{user_id, permissions[8 sorted], firms[{id, name, permissions[]}]}` | none |
| `POST /v1/professional/firms` | `{name}` (1 to 255 characters, trimmed, no extra fields) | 201 `{id, name}` | 422 |
| `GET /v1/professional/firms/{organisation_id}/members` | none | `{members[{user_id, permissions[], active, revision}]}` | 404 |
| `PUT /v1/professional/firms/{organisation_id}/members/{user_id}` | `{permissions[] (max 7 items today), active, expected_revision >= 0}` | `{user_id, revision}` | 404 not a manager or no such firm; 409 `team_state`; 422 |
| operator routes (listed under Operator routes) | per route | per route | 404 `not_found` for non-operators |
The request schemas for the account routes are in `app/api/schemas.py` (`AccountView`, `AccountRoleUpdate`, `MyAgentResponse`). The firm schemas (`FirmRequest`, `MemberRequest`) are in `app/api/builder.py`.
### Operator routes
All answer 404 `not_found` to a non-operator.
| Module | Routes | How the check is made |
|---|---|---|
| `api/capabilities.py` | `GET /v1/operator/capabilities` | `if not principal.is_operator: raise not_found()` in the handler |
| `api/advisory.py` | `POST` and `GET /v1/operator/advisory-categories`; `GET`, `PATCH /v1/operator/advisory-categories/{id}`; `POST .../approvals`; `POST .../transitions`; `GET /v1/operator/advice-admissions/{id}` | `_operator(principal)` first in each handler, then `_parse(request, Model)`, so the body is read after the check |
| `api/professional.py` | `POST /v1/verifications/{id}/decide` | `if not principal.is_operator: raise not_found()`, after FastAPI has already validated the body model `DecideVerificationRequest` |
| `api/model_usage.py` | `GET /v1/operator/model-usage`, `GET .../{call_id}`, `POST .../resolve`, `GET .../observations`, `GET` and `POST .../allocation`, `POST .../repair-preview`, `POST .../repair`, `GET .../repairs`, `GET` and `POST .../dispute`, `GET .../dispute-history` | `usage._operator(principal)` inside the services `model_reconciliation`, `model_allocation`, `model_accounting_repair`, `model_usage_dispute`; the route maps `UsageAccessError` to `not_found()` |
Operator status does not widen any other route. A grep of `is_operator` finds only these four modules and `Principal`.
### Services
| Service | Responsibility |
|---|---|
| `app/core/auth.py` | `verify_token`, `_verify_clerk`, `_verify_test_token`, `clerk_configured`, `test_auth_enabled`, `get_principal`. |
| `app/core/deployment.py` (`deployment_errors`, `require_deployment_settings`) | Startup refusal for incomplete Clerk, operator and test-secret settings (API component). |
| `app/core/capabilities.py` (`capability_report`) | The Clerk state shown to operators. |
| `app/core/problem.py` | `unauthorized()`, `not_found()` and the Problem shape. |
| `app/api/network.py` (`get_account`, `set_account_role`, `my_agent`, `_owned_agent`) | Account and personal-agent routes. These live in the consent feature's file for historical reasons. |
| `app/services/conversation_work.py` (create request) | Second place that provisions the personal agent, with the same user-row lock and an `ON CONFLICT DO NOTHING` insert. |
| `app/api/builder.py` (`my_firms`, `create_firm`, `members`, `update_member`) | Firm routes and their error mapping. |
| `app/services/firm_service.py` (`PERMISSIONS`, `member_access`, `create`, `set_member`) | Firm creation, team reads and team writes. |
| `app/services/authority.py` (`can_act_for_agent`, `agents_user_can_act_for`, `PERM_*`) | The one authority rule for professional agents. |
| `app/services/handle_service.py` (`ensure_person_handle`, `claim_person`, `person_current`) and `app/services/handle_words.py` | Person handles (Requirement 22): created on first use from two words and a number, renamed with the shared rules, and never resolved. |
| `app/services/people.py` (`own_name`, `person_name`, `acting_person_name`, `owner_name`) | The authoritative server-side conversion from stable internal user/owner ids to safe names. It filters empty names and values equal to the auth subject, uses `A team member` for a known unnamed reviewer/author, and never returns an auth subject. |
| `frontend/src/main.tsx`, `AuthGate.tsx`, `lib/api.ts` (`setTokenProvider`, `authToken`, `req`) | Sign-in screens and the token provider. |
| `frontend/src/lib/accountRole.ts`, `components/Onboarding.tsx`, `App.tsx` (`loadAccount`, `chooseRole`) | Role choice, cache and onboarding. |
| `frontend/src/components/ProfessionalBuilder.tsx` (`FirmTeam`, `permissionLabels`) | Team screen. |
### Token verification rules
- The verifier is chosen by the token's unverified `alg` header: `RS256` goes to Clerk if `CLERK_JWKS_URL` and `CLERK_ISSUER` are both set; `HS256` goes to the test path if `TEST_AUTH_SECRET` is set and the environment is not `production`. If neither verifier is usable the error is "authentication is not configured". Anything else is "unsupported token".
- Clerk path: `PyJWKClient(url, cache_keys=True, lifespan=3600)`, one client per URL (`lru_cache(maxsize=4)`). The key lookup runs in `asyncio.to_thread`. `jwt.decode` is called with `algorithms=["RS256"]`, `issuer`, `leeway=5` and `require` of `sub`, `exp`, `iat`, `iss`. No audience is passed.
- `azp` is compared after decoding. An empty parties list skips the check. A non-empty list refuses a missing `azp`.
- Every `jwt.PyJWTError` (including a JWKS fetch error) becomes `unauthorized("invalid token: <ClassName>")`.
## Data Models
### User (`users`)
`id` (32-character id from `IdMixin`), `auth_subject` (unique, indexed), `display_name` (empty on creation), `preferred_language` (default `en`; unused), `account_role` (nullable; check constraint allows `personal` or `professional`), `created_at`, `updated_at`.
### Organisation (`organisations`)
`id`, `name`, `org_type` (`firm` or `legal_aid`; no check constraint), `jurisdiction` (nullable; nothing reads it for firms made through the API), `status` (default `active`).
### Membership (`memberships`)
`id`, `user_id`, `organisation_id`, `role` (`founder` or `staff` in practice; free text), `permissions` (comma-separated string), `status` (`active` or `inactive`), `revision` (from `RevisionMixin`). Unique constraint `uq_user_org` on `(user_id, organisation_id)`.
Constraint gap: the permission strings are not validated by the database. `set_member` validates them; `create` writes a fixed string.
### AgentIdentity (`agent_identities`)
`id`, `agent_type` (`personal`, `lawyer`, `firm`; no check constraint), `owner_user_id`, `owner_org_id` (both nullable), `display_name`, `status` (default `active`), `capability_version` (default `"1"`), `verification_state` (default `demo_only`; `unverified` for agents made by `create_profile`), `revision`.
Constraint: partial unique index `uq_personal_agent_owner` on `owner_user_id` where `agent_type = 'personal' AND owner_user_id IS NOT NULL`.
Constraint gap: there is no database check that exactly one of `owner_user_id` and `owner_org_id` is set, or that a `firm` agent has an organisation owner. The three creation paths (`my_agent`, `conversation_work`, `professional_service.create_profile`) set them correctly. A check exists on other tables (the budget owner tables) but not here.
### Person handle (`agent_handles` row with `account_user_id`)
A person's own handle (D54, Requirement 22) is a row in `agent_handles`, which `professional-presence` owns, with `account_user_id` set and `profile_id` and `organisation_id` null. Rows are `active` or `previous`, never `pending`. The owner check allows exactly one of `profile_id`, `organisation_id` and `account_user_id`. A partial unique index allows one `active` row per `account_user_id`. `users.handle_renamed_at` carries the 30-day rename limit in the same atomic update as the rename, as `lawyer_profiles.handle_renamed_at` does for agents. `handle_service.resolve` returns nothing for such a row, so the handle is private by construction.
### Principal (in memory)
`user_id`, `auth_subject`, `is_operator`. Frozen dataclass built in `get_principal`. `auth_subject` remains inside the authentication and operator-membership boundary; it is not a business-record reviewer, author or actor identifier.
### Stable actor references (cross-spec handoff)
Records that attribute a professional or operator act use `users.id` (`reviewer_user_id`, `actor_user_id`, `decided_by_user_id`) or an immutable operator-action record id. Display names are derived at read time through `people`, under the caller's access. This is the target contract. Current `Verification.reviewer` is a free-text field populated with the raw operator subject and must be migrated by `professional-presence`; no new identity table is introduced here.
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | Only a token signed by Clerk's key, with the configured issuer and an allowed `azp`, becomes a Principal in a deployed environment. | `auth._verify_clerk`; `deployment.deployment_errors` (API component) |
| 2 | The HS256 test path is off in production, off when the secret is empty, and refused at startup in any deployed environment. | `auth.test_auth_enabled`; `deployment.deployment_errors` (`test_auth_secret` check) |
| 3 | With nothing configured every token is refused. | `auth.verify_token` ("authentication is not configured") |
| 4 | The user id, subject and operator flag come from the verified token and server settings only. | `auth.get_principal` |
| 5 | A first-sight user is stored with an empty name, never the subject. | `auth.get_principal` (`display_name=""`) |
| 6 | Concurrent first requests for one subject end with one user row. | `auth.get_principal` (`on_conflict_do_nothing` on `auth_subject`, then reselect) |
| 7 | Operator status comes only from `OPERATOR_SUBJECTS`. | `auth.get_principal` |
| 8 | A non-operator gets 404 on every operator route. | `capabilities.capabilities`; `advisory._operator`; `professional.decide_verification`; `model_reconciliation._operator` |
| 9 | Account role is never used to authorise. | `rg account_role` finds only the model, the schema and the two account handlers |
| 10 | A user has at most one personal agent, in code and in the database. | `network.my_agent` and `conversation_work` (user-row lock, `ON CONFLICT DO NOTHING`); index `uq_personal_agent_owner` |
| 11 | Only an active agent can be named as the acting agent; otherwise 404. | `network._owned_agent` |
| 12 | A user-owned professional agent is controlled only by its owner; an organisation-owned one only by an active member of an active organisation who holds the permission. | `authority.can_act_for_agent` |
| 13 | A founder gets `edit`, `manage_team`, `publish` only. | `firm_service.create` |
| 14 | Team writes need `manage_team`, serialise on the organisation, and check the member's revision. | `firm_service.member_access` (`manage=True`); `firm_service.set_member` |
| 15 | A change that removes or switches off the last `manage_team` member is refused. | `firm_service.set_member` (the `others` query) |
| 16 | An unknown or duplicate permission is refused. | `firm_service.set_member` |
| 17 | An outsider, an inactive member and a missing firm all get 404 on the team routes. | `firm_service.member_access` raises `OwnershipError`; `builder.members` and `builder.update_member` map it to `not_found()` |
| 18 | `people` never returns an auth subject as a display name; every downstream reviewer, author and owner view must resolve from a stable internal id through this service. | `people.own_name`, `person_name`, `acting_person_name`, `owner_name`. `professional-presence` verification decisions still violate the persistence/response part and are listed as a gap. |
| 19 | A matter that is missing and a matter that is not yours give the same error. | `inquiry_service._load_owned` |
| 20 | The browser sends only a token from Clerk's session. | `lib/api.authToken`; `AuthGate` (provider is `getToken`, removed on sign-out) |
## Correctness Properties
*A property is a characteristic or behavior that should hold across all valid executions of a system, a formal statement about what the system should do. Properties connect human-readable requirements to machine-verifiable guarantees.*

The repository uses Hypothesis (`backend/.hypothesis`). Each property below is checkable with generated inputs.
### Property 1: Token acceptance
For any token, `verify_token` returns a subject only if the token verifies under the configured verifier: RS256 with the right key, issuer, unexpired, with the required claims and an allowed `azp`; or HS256 with the test secret when the test path is enabled. Every other token raises 401.
**Validates: Requirements 1.1, 1.3, 1.4, 1.5, 1.6, 2.1, 2.3, 2.4, 2.5**
### Property 2: Test path never in production
For any settings with `environment = production`, no HS256 token is accepted, whatever `TEST_AUTH_SECRET` holds.
**Validates: Requirements 2.2**
### Property 3: One user per subject
For any number of concurrent first requests with one subject, exactly one `users` row exists afterwards, with the same `user_id` for all of them.
**Validates: Requirements 3.2, 3.4**
### Property 4: No self-granted operator
For any request whose subject is not in `OPERATOR_SUBJECTS`, whatever the body, query, headers or token claims contain, `is_operator` is false and every route in Requirement 6.1 answers 404 with the same body as a missing route.
**Validates: Requirements 5.1, 5.3, 6.2, 6.3**
### Property 5: Role grants nothing
For any `account_role` value of a user, the set of records the user can read and the set of agents they can act for are the same.
**Validates: Requirements 7.6**
### Property 6: One personal agent
For any interleaving of `GET /v1/my-agent` calls and first conversation messages for one user, exactly one `personal` agent exists afterwards and every call sees its id.
**Validates: Requirements 9.1, 9.3, 9.4, 9.5**
### Property 7: Authority follows the membership
For any sequence of `set_member` changes, `can_act_for_agent` for an organisation-owned agent is true exactly for users with an active membership in an active organisation whose latest saved permission list contains the permission.
**Validates: Requirements 11.3, 11.4, 13.10, 15.4, 15.9**
### Property 8: A firm keeps a manager
For any sequence of valid `set_member` calls on an organisation that starts with a founder, at least one active member holds `manage_team` after every call.
**Validates: Requirements 13.8**
### Property 9: Stale revision loses
For any two `set_member` calls that carry the same `expected_revision` for one member, exactly one succeeds and the other is refused with 409 `team_state`.
**Validates: Requirements 13.5, 13.9**
### Property 10: Not found equals not yours
For any record kind and any id that is missing, and any id that exists and belongs to another user, the status code, error code and message are equal.
**Validates: Requirements 21.1, 21.2, 21.6**
### Property 11: Names never show a subject
For any user, agent, profile and organisation combination, no name returned by `people` equals the user's `auth_subject`.
**Validates: Requirements 16.1, 16.7**
### Property 12: Attributed people use stable internal identities
For any created record that attributes a reviewer, author or actor, the persisted attribution is the authenticated Principal's stable internal user id or immutable operator-action id, and every authorised display resolves to a safe name or `A team member` without returning an auth subject.
**Validates: Requirements 16.6, 16.7, 16.8, 20.4**
### Property 13: A person's handle stays private
For any two accounts A and B, no response to B contains A's person handle, and resolving A's handle (active or previous) answers 404 for every caller.
**Validates: Requirements 22.3, 22.10**
## Error Handling
| Condition | Response | Raised in |
|---|---|---|
| No bearer header | 401 `unauthorized` "missing bearer token" | `auth.get_principal` |
| Malformed token | 401 "malformed token" | `auth.verify_token` |
| Bad signature, expired, wrong issuer, JWKS error | 401 "invalid token: <ExceptionClass>" | `auth._verify_clerk`, `_verify_test_token` |
| `azp` missing or not allowed | 401 "token was issued for an unauthorised party" | `auth._verify_clerk` |
| Algorithm not accepted | 401 "unsupported token" | `auth.verify_token` |
| Nothing configured | 401 "authentication is not configured" | `auth.verify_token` |
| Non-operator on an operator route | 404 `not_found` | the four modules in Operator routes |
| Account row missing | 404 `not_found` | `network.get_account`, `set_account_role` |
| Role not `personal` or `professional` | 422 | FastAPI validation of `AccountRoleUpdate` |
| Firm: not active, not a member, not a manager, no such firm | 404 `not_found` | `firm_service.member_access` to `OwnershipError`; `builder.members`, `update_member` |
| Team change: unknown or duplicate permission, no such user, stale revision, last manager | 409 `team_state` | `firm_service.set_member` raises `PublicationError`; `builder.update_member` |
| Team change: body invalid (extra field, more than 7 permissions, negative revision) | 422 | FastAPI validation of `MemberRequest` |
| Create firm: empty or over-long name, unknown field | 422 | FastAPI validation of `FirmRequest` |
| Acting agent not owned, not active, or missing | 404 `not_found` | `network._owned_agent` |
| Deployed API with incomplete Clerk, operator or test-secret settings | startup `RuntimeError`, no secret values in the message | `deployment.require_deployment_settings` |
The browser shows the failed call's text. A missing token provider throws "Authentication is not configured: no token provider registered." and a null token throws "Not signed in: no session token available." before any request is sent.
## Testing Strategy
Use example-based unit tests for fixed authentication, route, UI and error cases; integration tests for database locks and HTTP boundaries; and one Hypothesis test per correctness property for input-varying business logic. Each property test runs at least 100 generated examples and carries the comment `Feature: identity-and-organisations, Property N: <property title>`.

### Existing tests mapped to requirements
| Requirement | Tests |
|---|---|
| 1 Clerk tokens | `test_auth.py`: `test_clerk_token_verified`, `test_clerk_wrong_issuer_rejected`, `test_clerk_token_signed_by_other_key_rejected`, `test_clerk_authorised_party_enforced` |
| 2 Test tokens, fail closed | `test_auth.py`: `test_unsigned_token_rejected`, `test_token_signed_with_wrong_secret_rejected`, `test_test_tokens_refused_in_production`, `test_nothing_configured_fails_closed`, `test_expired_test_token_rejected`, `test_valid_test_token_accepted`, `test_hs256_not_accepted_when_only_clerk_configured`; `test_worker_service.py` (capability report called by an operator) |
| 3 Principal | `test_api_inquiries.py::test_requires_auth`; `test_documents_api.py::test_requires_auth`. Every API test creates its user through `get_principal`. |
| 4 Deployment | `test_deployment.py`: `test_clerk_requires_exact_https_origins`, `test_development_or_incomplete_configuration_cannot_start` (includes `test_auth_secret`), `test_production_apps_hide_docs_and_refuse_unconfigured_startup`, `test_validation_does_not_disclose_secret_values` |
| 5 Operators | `test_model_reconciliation.py::test_operator_api_exposes_only_usage_metadata_and_derives_the_actor` (sets `OPERATOR_SUBJECTS`) |
| 6 Operator routes | `test_api_professional.py::test_non_operator_cannot_decide_verification`; `test_advisory_admission.py::test_operator_api_walks_the_gates_and_hides_from_everyone_else`; `test_model_reconciliation.py` (ordinary caller gets 404 on `/v1/operator/model-usage`); `test_reply_scope.py` and `test_worker_service.py` (capabilities as operator) |
| 7 Account role | `test_api_network.py::test_account_role_is_recorded_per_person_and_grants_nothing`; `test_account_role_migration.py::test_existing_accounts_keep_no_role_and_downgrade_drops_it` |
| 8 Agent identities | `test_agent_builder.py::test_firm_team_roles_and_revocation_are_enforced` (asserts a `firm` agent has an organisation owner and no user owner) |
| 9 Personal agent | `test_api_network.py::test_my_agent_provisions_personal_agent`, `test_concurrent_first_login_provisions_one_personal_agent` |
| 10 Independence | `test_inbox.py::test_non_participant_sender_rejected`, `test_mandate_of_another_agent_cannot_be_used`; `test_api_network.py::test_thread_cannot_be_opened_to_a_personal_agent_and_ids_are_not_probeable` |
| 11 Memberships | `test_connections.py::test_org_membership_needs_explicit_networking_permission`; `test_delegation.py::test_firm_edit_permission_is_explicit_and_revocation_takes_effect`; `test_conflict_screening.py::test_only_a_member_with_the_screening_permission_can_decide` |
| 12 Create firm | `test_agent_builder.py` setup (`POST /v1/professional/firms` in `setup(firm=True)`) |
| 13 Change a member | `test_agent_builder.py::test_firm_team_roles_and_revocation_are_enforced` (grant, stale-looking revision, outsider 404, switch off, last manager 409); `test_agent_builder.py::test_firm_requires_separate_reviewer_before_publication` |
| 14 See firms and team | `test_agent_builder.py::test_firm_team_roles_and_revocation_are_enforced` (outsider gets 404 on the member list; `GET /v1/professional/firms` returns `user_id`) |
| 15 Authority | `test_delegation.py::test_firm_edit_permission_is_explicit_and_revocation_takes_effect`; `test_connections.py::test_org_membership_needs_explicit_networking_permission`; `test_freeform_builder.py::test_revoked_firm_editor_cannot_generate_but_can_cancel_their_own_job` |
| 16 Names | `test_people.py` (3 tests); `test_api_network.py::test_clients_see_the_profile_name_not_the_owner_account_id`; `test_api_handles.py::test_handles_appear_where_agents_do_and_never_expose_account_ids` |
| 17 Sign-in screen | frontend `tests/auth-gate.test.mjs` (initial child requests carry the Clerk token, including strict mode) |
| 18 Onboarding | none |
| 19 Team screen | frontend `tests/professional-builder.test.mjs`: `team membership alone does not expose grant controls`; `team manager saves only the explicitly checked permissions and member revision`; `a manager without configuration permissions can still open their firm team` |
| 20 Owner from token | `test_api_inquiries.py::test_other_user_cannot_read_summary`, `test_patch_inquiry_rejects_other_user`; `test_api_network.py::test_preview_requires_owned_agent`, `test_task_cannot_attach_another_users_matter_or_negative_budget` |
| 21 Not found equals not yours | `test_api_inquiries.py::test_other_user_cannot_read_summary`; `test_documents_api.py::test_cross_user_and_cross_matter_are_404`; `test_api_reviews.py::test_other_pro_cannot_see_inbox`; `test_api_network_e2e.py::test_another_user_cannot_read_reply`; `test_api_network.py::test_other_user_cannot_see_task` |
The backend test names were read from the files. `pytest --collect-only` could not import `app.core.auth` in this shell (no `google.cloud.sql` module), so the counts come from reading the files, not from collection.
### Coverage gaps to close
- No test that a non-operator gets 404 (and not 422) on an operator route with an invalid body or query (Requirement 6.3). `decide_verification` and the `model_usage` routes validate first.
- No test that every operator route in Requirement 6.1 answers 404 to a non-operator. Only some routes are tested.
- No test for `azp` missing when parties are configured, or for an empty parties list.
- No test for a JWKS fetch failure (Requirement 1.6) or for the one-hour key cache (Requirement 1.2).
- No test that concurrent first requests for one subject end with one user row (Requirement 3.4). `test_concurrent_first_login_provisions_one_personal_agent` covers the agent only.
- No test that startup refuses without `OPERATOR_SUBJECTS` (Requirement 4.3).
- No test that `GET /v1/account` marks `has_practice` false for a member who owns no profile (Requirement 7.2).
- No direct test of `authority.can_act_for_agent` for a user-owned agent asked by another user, an inactive agent, an inactive organisation, or `lock=True`.
- No test that a team manager can grant all eight permissions (it cannot: see the gaps table).
- No test of the add-a-colleague error for an unknown member ID (Requirement 13.4), or of duplicate permissions.
- No test that `set_member` and `can_act_for_agent(lock=True)` serialise (Requirement 13.9).
- No test of `Onboarding`, `accountRole()`, `loadAccount` or `chooseRole` (Requirements 7.8, 7.9, 18).
- No test of the "not configured" screen in `main.tsx` (Requirement 17.1).
- No test that the sign-in screen is shown when signed out, or that the provider is removed on sign-out.
- No test that the Team screen labels every permission (Requirement 19.9).
### Correctness properties
The properties are in the top-level "Correctness Properties" section above. Task 6.4 covers them.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Evidence names current symbols and contracts at repository revision `8baa52e`; requirements remain authoritative if the implementation changes.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1 to 1.8 | Built | `auth.py:58` `_verify_clerk`, `:86` `verify_token`, `:103` `get_principal`; `test_auth.py` | No audience check (Clerk session tokens carry none); see Observed behaviours 1. A JWKS fetch error returns 401 "invalid token: PyJWKClientError", which is correct but untested. |
| 2.1 to 2.6 | Built | `auth.py:54` `test_auth_enabled`, `:75` `_verify_test_token`, `:86` `verify_token`; `test_auth.py`; `main.tsx:19` | The runtime test-path guard is `environment != production`, so a `staging` process with the secret set accepts HS256. Startup refuses that (`deployment.py:57`), so a correctly started staging API cannot. See Requirement 4.4. |
| 2.7 | Built | `capabilities.py:93` (`clerk` block), `api/capabilities.py:18` | none |
| 2.8 | Built | CI sets `TEST_AUTH_SECRET` only for tests (`.github/workflows/ci.yml:31`); `.env.example` marks it test-only | none |
| 3.1 to 3.4 | Built | `auth.py:103` to `:127` | No concurrency test for the user row (task 6.3). |
| 3.5, 3.6 | Built | `grep -L get_principal api/*.py` returns only `coverage.py`, `health.py`, `schemas.py`, `__init__.py` | Worker routes use their own auth (`durable-runtime`). |
| 3.7 | Built | `Principal` is built in `get_principal` only; no schema carries an owner | none |
| 4.1 to 4.3, 4.5, 4.6 | Built | `deployment.py:88` to `:94`; `test_deployment.py` | Operator-subjects refusal has no test (task 6.3). |
| 4.4 | Built | `deployment.py:57`; `test_deployment.py` parametrised `test_auth_secret` | none |
| 5.1, 5.2, 5.3, 5.4 | Built | `auth.py:125` to `:127`; `config.py:118` | none |
| 5.5 | Built | `is_operator` appears in four modules only | none |
| 6.1, 6.2 | Built | See "Operator routes" | Not every route is tested (task 1.3). |
| 6.3 | Partial | `advisory._operator` runs first and `_parse` after. `decide_verification` and the `model_usage` routes with a body model or `Query` bounds are validated by FastAPI before the handler runs. | A non-operator who sends an invalid body or query gets 422, not 404. Task 1.1. |
| 6.4 | Partial | Advisory category actions derive `operator_user_id=principal.user_id`. Verification decisions instead pass `principal.auth_subject`. | `professional-presence` must store the operator's stable internal user id or action-record id and migrate legacy reviewer values; task 1.2. |
| 6.5 | Partial | A convention, no automated check | A new operator route can omit the check. Task 1.3 adds a test that walks the router. |
| 7.1 to 7.7 | Built | `network.py:83` to `:112`; `models/identity.py:19` to `:32`; `test_account_role_is_recorded_per_person_and_grants_nothing` | none |
| 7.8, 7.9 | Built | `accountRole.ts`; `App.tsx:208`, `:595` | No frontend test (task 5.2). |
| 8.1 to 8.3 | Built | `models/identity.py:57`; creation in `network.py:132`, `conversation_work.py:146`, `professional_service.py:140` | The owner rule is not a database constraint (task 3.1). |
| 8.4, 8.5 | Built | Agent ids are separate rows; no code converts a type | none |
| 8.6 | Partial | Every creator of `agent_identities.status` leaves `active`; `_owned_agent` and `can_act_for_agent` read it. No code writes another value. | Nothing can set a non-`active` status (Open question 5). `my_agent` returns the status without refusing. |
| 8.7 | Built | `message_budget.py:374` to `:384`; `task_budget_wait.py:91` | none |
| 8.8 | Partial | `verification_state` is not read by any gate | The column still carries `demo_only` as a default and has no writer after creation (Open question 9; task 3.3). |
| 9.1 to 9.6 | Built | `network.py:116` to `:140`; `conversation_work.py:140` to `:150`; `models/identity.py:64`; `test_api_network.py:71`, `:81` | The conversation-work path has no direct concurrency test. |
| 9.7 | Built | `App.tsx:196` | none |
| 10.1, 10.2, 10.3, 10.4 | Built | Foreign keys to `agent_identities.id` in `models/network.py` (`sender_agent_id`, `recipient_agent_id`, `grantee_agent_id`, `initiator_agent_id`); `network._owned_agent` | none |
| 10.5 | Blocked | Memory partition is `matters-and-memory`. No credential exists. | Open question 3. |
| 11.1, 11.2 | Built | `firm_service.py:10` and `models/identity.py:44` | The permission strings are not checked by the database. |
| 11.3, 11.4, 11.7 | Built | `authority.py:23` to `:62` | none |
| 11.5 | Built | No permission check opens a matter; matter routes use `_load_owned` | none |
| 11.6 | Built | `firm_service.create` writes `edit,manage_team,publish` | none |
| 11.8 | Built | `core/auth.py` reads `sub`, `exp`, `iat`, `iss`, `azp` and the verified email only; authority comes from `authority.py` | No test asserts that an organisation claim in a token is ignored. |
| 11.9 | Configuration | Clerk Organizations is a dashboard setting, not code (D53) | The owner turns it off on each instance; nothing in the repository checks it. |
| 12.1 to 12.5 | Built | `firm_service.py:56` to `:73`; `builder.py:66` | `FirmRequest` has no test of the 255 limit or of extra fields. |
| 12.6 | Built | Nothing writes `legal_aid` | Open question 6. |
| 13.1, 13.2 | Built | `firm_service.py:17` to `:53`; `builder.py:112` | none |
| 13.3 to 13.7 | Built | `firm_service.py:75` to `:127` | Duplicate permissions and unknown member ID are untested (task 6.3). |
| 13.8 | Built | `firm_service.py:103` to `:119` | The guard is the same for a manager editing a non-manager; it still holds because the caller is an other manager. |
| 13.9, 13.10 | Built | `member_access` locks the organisation `for update`; `can_act_for_agent(lock=True)` reads `for share` | No concurrency test. |
| 13.11 | Not built | `builder.py:32` sets `max_length=7` on `permissions`; the set has eight entries | A manager cannot grant all eight permissions in one call. The app offers only seven (no `conflict_screen`). Task 2.1. |
| 13.12 | Built | `builder.py:130` | none |
| 14.1, 14.2, 14.5, 14.6 | Built | `builder.py:37` to `:63`, `:76` to `:109` | none |
| 14.3 | Built | `builder.py:81` to `:100` | Inactive rows are listed to every active member; this matches the criterion. |
| 14.4 | Built | The response has `user_id` only | none |
| 15.1 to 15.5, 15.7 to 15.9 | Built | `authority.py:23` to `:107` | No direct unit tests (task 6.3). |
| 15.6 | Built | `authority.py:30` to `:52` | none |
| 16.1 to 16.6 | Built | `people.py:19` to `:78`; `test_people.py` | none |
| 16.7 | Partial | `people` filters subjects and all normal owner/author views use it. `professional-presence.decide_verification` persists and returns the operator's raw auth subject as `Verification.reviewer`. | Migrate verification attribution to a stable internal id, remove the raw subject from response schemas, and resolve only an authorised safe name; `professional-presence` owns the record change. |
| 16.8 | Partial | `people` is called by `network`, `inquiries`, `mandate_service` and `thread_control`. | Verification views bypass server-side safe-name resolution; `professional-presence` owns the correction. |
| 17.1 | Built | `main.tsx:19` to `:34` | No test (task 5.1). |
| 17.2 to 17.7 | Built | `AuthGate.tsx:41` to `:80`; `lib/api.ts:332` to `:348`; `auth-gate.test.mjs` | The tests cover the registration order and strict mode only. |
| 17.8 | Built | `lib/api.ts` has no other token source | none |
| 17.9 | Blocked | `AuthGate` shows only sign-in | Open question 2. |
| 18.1 to 18.5 | Built | `Onboarding.tsx`; `App.tsx:595` to `:610`, `:687` | No test (task 5.2). |
| 19.1, 19.3, 19.4, 19.5, 19.6, 19.7, 19.8 | Built | `ProfessionalBuilder.tsx:411` to `:470`; `professional-builder.test.mjs` | none |
| 19.2 | Built | `ProfessionalBuilder.tsx:446` to `:450` | The list shows the raw member ID. Open question 7. |
| 19.9 | Not built | `permissionLabels` (`ProfessionalBuilder.tsx:16`) has seven keys and no `conflict_screen` | The screen cannot grant it, and a member who holds it shows "undefined" in the list. Task 2.2. |
| 20.1 to 20.4 | Built | Owner assignments use `principal.user_id` in `inquiries.py`, `network.py`, `builder.py`, `professional.py`; `acting_agent_id` is checked by `_owned_agent` | Each feature spec carries its own tests. A cross-cutting test is task 6.1. This spec did not read every route; task 6.1 is the check. |
| 21.1, 21.2, 21.3, 21.6, 21.7 | Built | `not_found()` in `problem.py:39` is the only 404 constructor and no caller passes another message; `inquiry_service._load_owned`; `network._owned_agent`; `firm_service.member_access`; the only 403s in `api/` are `professional_send_not_allowed` and `mandate_violation` (`network.py:583`, `:650`) | No test walks the route list (task 6.1). |
| 21.4, 21.5 | Built | `can_act_for_agent` permissions; matter routes ignore memberships | none |
| 22.1 to 22.11 | Built | Migration `e5b9a3c4d812`; `handle_service.ensure_person_handle`, `claim_person`, `taken_message`, `hide_private_holder`; `network.get_account` (with `handle_rename_after`), `set_account_handle`; `professional.check_handle` (`account`); `test_person_handles.py`, `test_person_handles_migration.py`. Apps (branch mobile-phase-1): web `HandlePage.tsx` at `/account`, mobile `account.tsx` and `HandleInput.tsx`, shared `api.setAccountHandle` and `checkHandle(..., account)`; `frontend/tests/person-handle.test.mjs`, `mobile/src/__tests__/HandleInput.test.tsx` | None. |
## Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.
1. **No audience check.** `_verify_clerk` does not pass `audience`. Clerk session tokens carry no `aud`, so PyJWT accepts them. A token that carries an `aud` claim would raise `InvalidAudienceError` and become a 401. If Clerk later adds `aud`, every sign-in breaks.
2. **Operator list is read on each request.** `get_principal` parses `operator_subjects` from `Settings` each time. `get_settings` is cached in the process, so a changed list needs a new revision (Open question 8).
3. **Two 403s remain.** `professional_send_not_allowed` and `mandate_violation` are authority answers inside `consent-and-agent-network`. The caller already owns the sending agent, so they do not reveal another person's record. `stage_message` also answers `mandate_violation` for an unknown thread (see that spec).
4. **`has_practice` counts profiles the user owns.** `GET /v1/account` checks `lawyer_profiles.owner_user_id`. A firm profile created by a user counts for that user. A member who did not create it does not get `has_practice`, but `accountRole()` still shows the professional view if `GET /v1/professional/profiles/mine` returns agents.
5. **`my_agent` returns the agent whatever its status.** It does not refuse an agent whose `status` is not `active`. `_owned_agent` does refuse it when the agent is named as the actor.
6. **Roles are free text.** `Membership.role` is `founder` or `staff`. No code reads it for authority.
7. **`org.jurisdiction` is unused** for firms made through the API. `network_setup` (a test helper) writes `"configured_jurisdiction"`.
8. **Verification attribution breaches the required identity boundary.** `professional_service.decide_verification` writes `Principal.auth_subject` into the free-text `Verification.reviewer` column, and both verification response paths return it. This is a current implementation defect, not a compatibility contract. `professional-presence` must migrate to a stable internal reviewer id, preserve historical accountability, and omit or safely resolve the display value according to the caller.
9. **`preferred_language` is unused.** The column exists with default `en`.
10. **Team lists show every member to every member.** Any active member of an active firm sees all membership rows, including inactive ones and each person's permissions.
## Differences from the old spec
1. **Clerk organisations and roles.** The steering stack and docs/06 say "Clerk organisations for firms. Clerk roles for lawyer / user / staff hierarchy". The code reads no Clerk organisation or role. Firms, members and permissions are application tables, with a fixed set of eight permissions that is finer than any Clerk role. D53 (2026-11-29) keeps the code's model: the tables are the only source, and the steering now says so (Open question 1).
2. **Signed-out entry.** The old R01.1 says a visitor is offered guidance, lawyer discovery and professional onboarding. The code shows only sign-in to a signed-out visitor. This spec records the code and asks (Open question 2).
3. **Old R02.1 and R02.4.** The old text speaks of inquiries only. This spec states the rule for every record (Requirements 20 and 21), because the trust steering requires private records to stay private across users, organisations and agent tools. The matter's own rules stay in `matters-and-memory`.
4. **Operators and attribution.** The old spec has no operator requirement apart from R08.1. This spec owns operator identity, internal person identifiers and safe name resolution. `professional-presence` owns verification records, pause, suspension, reports, support access and data requests; `operations` owns the generic operator-action record. The current verification reviewer subject is a defect at that handoff, not a second naming rule.
5. **Old R10.1 "separate credential".** The code has no per-agent credential. The requirement keeps the principal and inbox parts and records the credential as Open question 3.
6. **Old task 3.1 "versioned cards".** The agent identity has a `capability_version` and a `revision` but no card endpoint or card table. Professional configuration versions are in `professional-agent-builder`. A card for the personal agent is not in this spec.
7. **R17.6 permissions.** The old text names four areas: draft editing, policy publication, response review and intake operations. The code has eight permissions, adds `connect`, `manage_budget`, `manage_team` and `conflict_screen`, and never checks `intake` (Open question 6).
8. **Account role.** The old spec has no account role. It was added for onboarding (`users.account_role`, migration `b3d41f6e2a10`) and is stated here as a rule that it grants nothing.
9. **Task status.** The old `tasks.md` shows 2.1, 2.3 and 3.1 unchecked, though the code does most of them. This spec's `tasks.md` lists only work that remains.
10. **Out of scope here.** The old R05 (the assistant), R04 (profiles and verification records), R12 (durable tasks), R16 (delegation) and R24 (screening) belong to other specs. This spec keeps the permission set and the authority check they all use.
