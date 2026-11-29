# Requirements Document
## Introduction
This feature covers who a caller is and what they own. It is the base every other feature builds on.
It has five parts:
1. **Sign-in.** The platform checks the caller's Clerk session token on every request. It turns the verified token into a `Principal`, and creates the user's row the first time it sees them.
2. **Operators.** A short list of platform staff, set in server configuration. They reach a small set of `/v1/operator` routes and the verification decision route. Everyone else gets 404 there.
3. **Accounts and agents.** A person picks how they use Recourse (`personal` or `professional`). That choice shapes the app and grants nothing. Each user gets one personal agent. Lawyer and firm agents are separate identities, owned by exactly one user or one organisation.
4. **Organisations.** A firm is an organisation with members. Each member holds an explicit set of permissions. `authority.can_act_for_agent` decides who may act for a lawyer or firm agent.
5. **Names and tenant isolation.** The platform shows people by name and never by sign-in subject. Every record belongs to an owner taken from the token. A record that is missing and a record that is not yours look the same: 404.
The users are:
- A **signed-in person**, who may be a client, a lawyer, a firm member or all three.
- A **firm manager**, who holds `manage_team` in an organisation.
- A **platform operator**, who is named in server configuration.
The feature starts when a request reaches the API or when the app loads. It ends when the request has a `Principal` or is refused, and when the owner, the agent and the member permissions are settled for the other features to use.
This feature hands off to other specs. It references them and does not specify them:
- `professional-presence`: professional profiles, verification records and their operator decisions, handles and publication. This feature only provides the operator check that `POST /v1/verifications/{id}/decide` uses, and the agent identity that `create_profile` provisions for a `lawyer` or `firm` agent.
- `matters-and-memory`: matters, facts and the timeline. Those routes apply the ownership rule in Requirement 20 and Requirement 21. The matter's own rules are in that spec.
- `personal-agent`: what the personal agent says and does. This feature only gives it a stable identity (Requirement 9).
- `consent-and-agent-network`: registry, mandates, threads and messages. They resolve agent owners with the names in Requirement 16.
- `professional-agent-builder` and `professional-agent-runtime`: how a permission such as `publish` or `review` is used. This feature only defines the permission set, who holds it and the check (Requirement 11 to Requirement 15).
- `durable-runtime`: worker authentication (Cloud Tasks OIDC and the worker dev secret). The worker routes do not use `get_principal`.
- `usage-budgets`: `manage_budget` is a permission in the set. The budget routes and what they do are in that spec.
- `professional-presence`, `operations`: agent pause and suspension, profile reporting, accountable support access and data requests (old R08.1) belong to `professional-presence` (its Requirements 27 to 32). `operations` keeps only the operator action record (its Requirement 32) and the release gates. This feature only says who an operator is and where operator status is checked.
- `legal-agents`: legal agents (R29 to R38), a drafted and unscheduled spec (D51). `roadmap`: any later agent type. Legal agents are post-P0 and do not appear here.
- `screening-and-consultation`: the `conflict_screen` permission is in the set here; screening is specified there (its Requirement 5).
Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust and product rules, the requirement states the rule and the gap is listed there.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Clerk**: The external sign-in service. It issues the session tokens the platform verifies.
- **Auth subject** (`sub`): The opaque account id in a verified token. It identifies a person to the platform and is not a name.
- **User**: A row in `users`, keyed by auth subject. The platform creates it on first sight.
- **Principal**: The caller, as the platform sees them after verification: `user_id`, `auth_subject`, `is_operator`. It is built on the server for each request.
- **Operator**: A caller whose auth subject appears in `OPERATOR_SUBJECTS`. Operator status is never set through the API.
- **Account role**: The user's own answer to "How will you use Recourse?": `personal`, `professional` or not chosen. It grants nothing.
- **Practice**: A professional profile owned by the user (`has_practice` in `GET /v1/account`).
- **Agent identity**: A row in `agent_identities`. It has an `agent_type` of `personal`, `lawyer` or `firm`, one owner, a `status`, a `capability_version` and a `verification_state`.
- **Personal_Agent**: The agent with `agent_type` `personal`. Each user has one.
- **Professional_Agent**: An agent of type `lawyer` (owned by a user) or `firm` (owned by an organisation).
- **Owner**: The accountable principal of an agent: exactly one of `owner_user_id` and `owner_org_id`.
- **Organisation**: A row in `organisations` with `org_type` `firm` or `legal_aid`. In practice only `firm` is created.
- **Membership**: A row in `memberships` that gives a user an explicit set of permissions in an organisation. It has a `revision`.
- **Permission**: One of `edit`, `publish`, `review`, `intake`, `connect`, `manage_budget`, `manage_team`, `conflict_screen`. The set is fixed in `firm_service.PERMISSIONS`.
- **Founder**: The user who created an organisation. They start with `edit`, `manage_team` and `publish`.
- **Team manager**: A member who holds `manage_team`.
- **Member ID**: The user's `users.id`. A manager types it to add a colleague.
- **Person handle**: A person's own `@handle` (D54), held in `agent_handles` with `account_user_id` set. It shares one namespace and one rule set with agent and firm handles (`professional-presence` Requirements 12, 13 and 35) and is private to its owner.
- **Problem**: The error body `{code, message, retryable, correlation_id}` from `app/core/problem.py`.
## Requirements
### Requirement 1: Verified Clerk session tokens
**User Story:** As a signed-in person, I want the platform to accept only genuine Clerk sessions, so that nobody can act as me.
#### Acceptance Criteria
1. WHEN a request carries `Authorization: Bearer <token>` with an RS256 token and both `CLERK_JWKS_URL` and `CLERK_ISSUER` are set, THE Recourse_Platform SHALL verify the signature against the signing key in Clerk's JWKS that matches the token.
2. THE Recourse_Platform SHALL cache signing keys for one hour per JWKS URL and SHALL fetch them without blocking the event loop.
3. THE Recourse_Platform SHALL require the claims `sub`, `exp`, `iat` and `iss`, SHALL require `iss` to equal `CLERK_ISSUER`, and SHALL allow 5 seconds of clock leeway.
4. WHEN `CLERK_AUTHORIZED_PARTIES` is not empty, THE Recourse_Platform SHALL refuse a token whose `azp` claim is missing or not in that list.
5. THE Recourse_Platform SHALL accept only the RS256 algorithm for Clerk tokens.
6. IF the signature, issuer, expiry or key lookup fails, THEN THE Recourse_Platform SHALL respond 401 with code `unauthorized` and a message that names only the kind of failure, never the token.
7. IF the `Authorization` header is missing, is not a bearer header, or the token is malformed, THEN THE Recourse_Platform SHALL respond 401 with code `unauthorized`.
8. WHEN verification succeeds, THE Recourse_Platform SHALL take the auth subject from the verified `sub` claim only.
_Traces to old spec: R02.1 (the authenticated owner); steering stack.md ("JWT validated server-side on every request"); old tasks 2.1_
### Requirement 2: Test tokens and fail-closed sign-in
**User Story:** As an operator, I want a deployment with no sign-in configured to refuse everyone, so that a missing setting never opens the API.
#### Acceptance Criteria
1. WHEN `TEST_AUTH_SECRET` is set and the environment is not `production`, THE Recourse_Platform SHALL accept HS256 tokens signed with that secret, with claims `sub` and `exp`.
2. IF the environment is `production`, THEN THE Recourse_Platform SHALL refuse HS256 tokens even when `TEST_AUTH_SECRET` is set.
3. WHILE neither Clerk nor the test secret is usable, THE Recourse_Platform SHALL refuse every token with 401 and the message "authentication is not configured".
4. THE Recourse_Platform SHALL refuse an unsigned token (`alg: none`) and any algorithm other than the ones configured, with 401 "unsupported token".
5. WHEN only Clerk is configured, THE Recourse_Platform SHALL refuse an HS256 token.
6. THE Recourse_Platform SHALL NOT offer any other development sign-in, header or default user.
7. THE Recourse_Platform SHALL report the Clerk setting state and whether the test path is enabled to operators in `GET /v1/operator/capabilities`, and SHALL NOT return secret values.
8. THE Recourse_Platform SHALL keep the test-token path out of the product: only automated tests and local development use it.
_Traces to old spec: R02.1; R08.4 (test-only path isolated; deployment-wide fixture isolation belongs to `operations`); steering trust-and-implementation.md and product.md (D34); old tasks 2.1, 1.4_
### Requirement 3: Principal and first-sight user creation
**User Story:** As a new signed-in person, I want my account to exist the first time I use the app, so that I can start without a separate sign-up step.
#### Acceptance Criteria
1. WHEN a request passes verification, THE Recourse_Platform SHALL build a Principal with `user_id`, `auth_subject` and `is_operator` on the server.
2. WHEN no user row exists for the auth subject, THE Recourse_Platform SHALL create one with an empty `display_name`.
3. THE Recourse_Platform SHALL NOT store the auth subject as a name.
4. WHEN several first requests for one subject arrive at once, THE Recourse_Platform SHALL end with exactly one user row.
5. THE Recourse_Platform SHALL require a Principal on every `/v1` route, except `GET /v1/coverage`.
6. THE Recourse_Platform SHALL serve `GET /healthz` and `GET /readyz` without sign-in.
7. THE Recourse_Platform SHALL NOT take the user id, owner, role or operator flag from a request body, query or header.
_Traces to old spec: R02.1; R02.4 (direct identifiers do not confer access); old tasks 2.1, 2.3_
### Requirement 4: Deployments refuse incomplete sign-in settings
**User Story:** As an operator, I want a deployed API to refuse to start with sign-in half-configured, so that I find the mistake before users do.
#### Acceptance Criteria
1. WHEN the API starts outside `development`, THE Recourse_Platform SHALL refuse to start unless `CLERK_JWKS_URL` and `CLERK_ISSUER` are HTTPS URLs.
2. WHEN the API starts outside `development`, THE Recourse_Platform SHALL refuse to start unless `CLERK_AUTHORIZED_PARTIES` lists one or more exact HTTPS origins.
3. WHEN the API starts outside `development`, THE Recourse_Platform SHALL refuse to start unless `OPERATOR_SUBJECTS` is not empty.
4. WHEN the API starts outside `development`, THE Recourse_Platform SHALL refuse to start if `TEST_AUTH_SECRET` is set, so that no deployed environment (including staging) can accept test tokens.
5. THE Recourse_Platform SHALL NOT include secret values in the startup refusal.
6. THE Recourse_Platform SHALL NOT treat complete settings as proof that Clerk is reachable. `operations` owns the live check.
_Traces to old spec: R08.5 (a settings check is not live evidence); steering stack.md (Auth); old tasks 1.4_
### Requirement 5: Platform operators
**User Story:** As the platform owner, I want operator status to come only from server configuration, so that nobody can grant it to themselves.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL treat a caller as an operator only WHEN their verified auth subject is in `OPERATOR_SUBJECTS`, a comma-separated list read from server settings.
2. THE Recourse_Platform SHALL evaluate that list on each request.
3. THE Recourse_Platform SHALL NOT provide any route, body field, token claim or Clerk role that grants or removes operator status.
4. THE Recourse_Platform SHALL give an operator an ordinary user row, matters and personal agent, with the same ownership rules as everyone.
5. THE Recourse_Platform SHALL NOT let operator status read or change another person's matter, agent, thread or document. It only opens the routes in Requirement 6.
_Traces to old spec: R08.1 (the operator identity part; suspension, reporting, support access and data requests are in `professional-presence`, and the operator action record is in `operations`); steering trust-and-implementation.md ("Professional connections do not confer client access"); old tasks 1.4_
### Requirement 6: Operator-only routes answer 404 to everyone else
**User Story:** As an operator, I want the operator surface hidden from other callers, so that it cannot be probed.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL require operator status on these routes: `GET /v1/operator/capabilities`; `POST /v1/operator/advisory-categories`, `GET /v1/operator/advisory-categories`, `GET`, `PATCH` on `/v1/operator/advisory-categories/{id}`, `POST /v1/operator/advisory-categories/{id}/approvals`, `POST /v1/operator/advisory-categories/{id}/transitions`; `GET /v1/operator/advice-admissions/{id}`; `POST /v1/verifications/{id}/decide`; and the twelve routes under `/v1/operator/model-usage`.
2. IF a caller who is not an operator calls any of those routes, THEN THE Recourse_Platform SHALL respond 404 with code `not_found`, the same as for a route that does not exist, and SHALL NOT respond 403.
3. THE Recourse_Platform SHALL check operator status before validating the request body, the query or the named record, so that a non-operator cannot tell a valid request from an invalid one.
4. WHEN an operator acts, THE Recourse_Platform SHALL record the actor from the Principal and SHALL NOT accept an actor from the request.
5. THE Recourse_Platform SHALL keep the list in criterion 1 complete: a new operator route SHALL carry the same check and the same 404.
_Traces to old spec: R08.1 (operator access control); R02.4 (404 rather than 403); steering trust-and-implementation.md ("No timeout, confidence score or model instruction can approve"); old tasks 1.4, 2.3_
### Requirement 7: Account role
**User Story:** As a new person, I want to say whether I use Recourse for myself or as a lawyer, so that the app opens on the right screen without giving me any professional power.
#### Acceptance Criteria
1. WHEN a signed-in user calls `GET /v1/account`, THE Recourse_Platform SHALL return `account_role` (`personal`, `professional` or null) and `has_practice`.
2. THE Recourse_Platform SHALL set `has_practice` to true WHEN the user owns at least one professional profile, and SHALL NOT set it for a user who is only a member of a firm.
3. WHEN a signed-in user calls `PUT /v1/account/role` with `account_role` of `personal` or `professional`, THE Recourse_Platform SHALL save it on that user's row and return the same view.
4. IF `account_role` is any other value, THEN THE Recourse_Platform SHALL respond 422.
5. THE Recourse_Platform SHALL let the user change the role at any time.
6. THE Recourse_Platform SHALL NOT use `account_role` for any authorisation decision. Professional authority comes only from a verified profile, publication and explicit firm permissions.
7. THE Recourse_Platform SHALL keep each person's role separate: one user's choice is never visible to or changed by another.
8. WHEN a user has a practice or a professional agent they can act for, THE Recourse_Platform SHALL show the professional view, whatever role is saved.
9. WHEN the account cannot be loaded, THE Recourse_Platform SHALL use the role last saved on the device, SHALL save a device-only choice to the account at the next load, and SHALL NOT block the app.
_Traces to old spec: R01.1 (the professional onboarding entry); R17.6 ("membership alone SHALL NOT grant every permission"); steering product.md; old tasks 2.1_
### Requirement 8: Agent identities and owners
**User Story:** As a platform operator, I want every agent to be a separate identity with one accountable owner, so that nobody can mistake who stands behind it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give every agent an identity row with `agent_type` of `personal`, `lawyer` or `firm`, a `display_name`, a `status` (default `active`), a `capability_version` and a `verification_state`.
2. THE Recourse_Platform SHALL give every agent exactly one owner: a user (`owner_user_id`) or an organisation (`owner_org_id`), never both and never neither.
3. THE Recourse_Platform SHALL own a `personal` agent by a user, a `lawyer` agent by a user, and a `firm` agent by an organisation.
4. THE Recourse_Platform SHALL keep an agent's identity independent of any chat session, task, thread or model provider: its id does not change when those change.
5. THE Recourse_Platform SHALL keep a personal agent and a professional agent as separate rows. A personal agent SHALL NOT be reused as a professional agent, and the reverse.
6. THE Recourse_Platform SHALL accept an agent as acting only WHEN its `status` is `active`.
7. THE Recourse_Platform SHALL bind a message-budget reservation and a waiting task's wake to the sending agent's `capability_version` and `revision`, so that a changed agent does not spend an allowance reserved for the old one. The budget rules are in `usage-budgets`.
8. THE Recourse_Platform SHALL NOT use `verification_state` as proof that a professional is verified. Verification belongs to `professional-presence`.
_Traces to old spec: R09.1; R10.1 (distinct principal ID); old tasks 3.1_
### Requirement 9: One personal agent per user
**User Story:** As a client, I want a personal agent that is always the same one for me, so that my matters and consent stay with it.
#### Acceptance Criteria
1. WHEN a signed-in user calls `GET /v1/my-agent` and has no personal agent, THE Recourse_Platform SHALL create one owned by that user, named "Personal agent", and return it.
2. WHEN the user already has a personal agent, THE Recourse_Platform SHALL return that same agent: `agent_id`, `agent_type`, `display_name`, `status`.
3. THE Recourse_Platform SHALL create at most one personal agent per user, even WHEN several requests, tabs or first conversation messages arrive at once.
4. THE Recourse_Platform SHALL enforce that limit in the database, not only in code.
5. THE Recourse_Platform SHALL use the same agent whether it is created by `GET /v1/my-agent` or by the first conversation message.
6. THE Recourse_Platform SHALL derive the owner from the Principal and SHALL NOT take an owner or agent type from the request.
7. WHEN the app loads, THE Recourse_Platform SHALL request the user's personal agent, so that it exists before the user's first message or contact.
_Traces to old spec: R09.1 (shared with `personal-agent`); R10.1; old tasks 3.1_
### Requirement 10: Independence of agents
**User Story:** As a lawyer, I want my agent to be a separate principal from every other agent, so that nobody shares my agent's identity or inbox.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give each agent its own id, and SHALL resolve a message's sender and recipient by those ids.
2. THE Recourse_Platform SHALL key an agent's inbox receipts, threads, mandates, tasks and configuration by agent id, so that two agents with different owners share none of them.
3. THE Recourse_Platform SHALL NOT let one owner's agent act under another owner's agent id.
4. WHEN two professional agents have different owners, THE Recourse_Platform SHALL treat them as independently owned.
5. THE Recourse_Platform SHALL describe an agent's memory partition and credential. The memory partition is per agent and matter, and is specified in `matters-and-memory`. A separate per-agent credential is Open question 3.
_Traces to old spec: R10.1 (distinct principal ID, separate inbox; memory partition in `matters-and-memory`; credential is Open question 3); steering trust-and-implementation.md ("distinct persistent principals, private memory and capabilities"); old tasks 3.1_
### Requirement 11: Organisations, memberships and the permission set
**User Story:** As a firm, I want each colleague to hold only the permissions I give them, so that being on the team does not give access to everything.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL define a fixed permission set: `edit`, `publish`, `review`, `intake`, `connect`, `manage_budget`, `manage_team`, `conflict_screen`.
2. THE Recourse_Platform SHALL store a membership as one row per user and organisation, with a role label, a comma-separated permission list, a `status` of `active` or `inactive`, and a `revision`.
3. THE Recourse_Platform SHALL grant a permission only WHEN it is in the member's own list. Membership, role label and organisation ownership grant no permission by themselves.
4. THE Recourse_Platform SHALL treat only an `active` membership of an `active` organisation as authority.
5. THE Recourse_Platform SHALL NOT let a permission give access to any client's matter. Matter access is a separate rule in the spec that owns the matter.
6. THE Recourse_Platform SHALL keep `review` and `conflict_screen` as grants separate from `edit`, `publish` and `manage_team`.
7. WHEN a user belongs to several organisations, THE Recourse_Platform SHALL keep a separate membership and permission list for each.
8. THE Recourse_Platform SHALL take organisations, memberships, roles and permissions only from its own tables. It SHALL NOT read a Clerk organisation or role claim, and a Clerk organisation SHALL grant nothing (D53).
9. THE Clerk instance the platform uses SHALL NOT ask a person to choose or create an organisation to sign in or sign up, on the web or in the apps (D53).
_Traces to old spec: R17.6 (separate editing, publication, review and intake permissions; membership alone does not grant all); R16.5 (reviewer needs the permission; the review wait is in `professional-agent-runtime`); old tasks 2.1_
### Requirement 12: Create a firm
**User Story:** As a lawyer, I want to create a firm and become its first manager, so that I can invite colleagues.
#### Acceptance Criteria
1. WHEN a signed-in user calls `POST /v1/professional/firms` with a `name` of 1 to 255 characters, THE Recourse_Platform SHALL create an organisation of type `firm`, active, and return its `id` and `name`.
2. WHEN it creates the firm, THE Recourse_Platform SHALL add the caller as an active member with role `founder` and the permissions `edit`, `manage_team` and `publish`, in the same transaction.
3. THE Recourse_Platform SHALL NOT give the founder `review`, `intake`, `connect`, `manage_budget` or `conflict_screen`. The founder must grant them explicitly.
4. THE Recourse_Platform SHALL refuse a request body with unknown fields.
5. THE Recourse_Platform SHALL NOT require the caller to have chosen the `professional` account role.
6. THE Recourse_Platform SHALL NOT create an organisation of type `legal_aid` through any route. That type is Open question 6.
_Traces to old spec: R17.6; R05.1 (firm ownership; the profile is in `professional-presence`); old tasks 2.1_
### Requirement 13: Change a team member
**User Story:** As a team manager, I want to add, change and switch off a colleague's permissions safely, so that the right people hold the right power and the firm is never left unmanaged.
#### Acceptance Criteria
1. WHEN a caller calls `PUT /v1/professional/firms/{organisation_id}/members/{user_id}` with `permissions`, `active` and `expected_revision`, THE Recourse_Platform SHALL require the caller to be an active member of an active firm who holds `manage_team`.
2. IF the caller is not such a member, or the firm does not exist, THEN THE Recourse_Platform SHALL respond 404.
3. THE Recourse_Platform SHALL refuse a permission outside the fixed set and a duplicate permission, with 409 `team_state`.
4. IF no user exists with the given id, THEN THE Recourse_Platform SHALL refuse with 409 `team_state` and say that the colleague must sign in and share their Recourse member ID.
5. THE Recourse_Platform SHALL compare `expected_revision` with the member's current revision, treating a person who is not yet a member as revision 0, and SHALL refuse a mismatch with 409 `team_state`.
6. WHEN the target is not yet a member, THE Recourse_Platform SHALL add them with role `staff` and revision 1. Otherwise it SHALL add 1 to the revision.
7. THE Recourse_Platform SHALL save the permissions as a sorted, comma-separated list and the status as `active` or `inactive`.
8. IF the change would leave the organisation with no other active member who holds `manage_team`, THEN THE Recourse_Platform SHALL refuse it with 409 `team_state`, WHEN the change removes `manage_team` from an existing member or switches that member off.
9. THE Recourse_Platform SHALL serialise team writes and permission-sensitive reads for one organisation by locking the organisation row first.
10. THE Recourse_Platform SHALL stop an inactive member's authority at once: the next check by any feature sees no permission.
11. THE Recourse_Platform SHALL accept any subset of the eight permissions, including all eight.
12. THE Recourse_Platform SHALL return the member's `user_id` and new `revision`.
_Traces to old spec: R17.6; R17.8 (revision checks stop two editors approving different versions, here for team changes); R16.7 (restriction applies at once; the task side is in `professional-agent-runtime`); old tasks 2.1_
### Requirement 14: See my firms and my team
**User Story:** As a firm member, I want to see my firms and who is on the team, so that I know what I may do.
#### Acceptance Criteria
1. WHEN a signed-in user calls `GET /v1/professional/firms`, THE Recourse_Platform SHALL return their own `user_id`, the full permission set, and each active firm where they hold an active membership, with the firm `id`, `name` and the user's own permissions.
2. THE Recourse_Platform SHALL NOT list a firm that is not active or where the membership is not active.
3. WHEN an active member of an active firm calls `GET /v1/professional/firms/{organisation_id}/members`, THE Recourse_Platform SHALL return each membership row of that firm, including inactive ones: `user_id`, `permissions`, `active`, `revision`.
4. THE Recourse_Platform SHALL NOT return the auth subject or any name in that list.
5. IF the caller is not an active member of the active firm, or the firm does not exist, THEN THE Recourse_Platform SHALL respond 404.
6. THE Recourse_Platform SHALL let any active member read the list, and only a team manager change it.
_Traces to old spec: R17.6; R02.4; old tasks 2.1, 2.3_
### Requirement 15: Authority to act for a professional agent
**User Story:** As a firm, I want one rule to decide who may act for each agent, so that every feature gives the same answer.
#### Acceptance Criteria
1. WHEN a feature asks whether a user may act for an agent with a permission, THE Recourse_Platform SHALL answer through `authority.can_act_for_agent`.
2. THE Recourse_Platform SHALL answer no WHEN the agent is not `active` or is not of type `lawyer` or `firm`.
3. WHEN the agent is owned by a user, THE Recourse_Platform SHALL answer yes for that user and no for everyone else, whatever permission is asked.
4. WHEN the agent is owned by an organisation, THE Recourse_Platform SHALL answer yes only WHEN the organisation is active, the user has an active membership, and the permission is in that membership's list.
5. IF the agent has no owner, THEN THE Recourse_Platform SHALL answer no.
6. WHEN a feature asks with the lock option, THE Recourse_Platform SHALL read the agent, the organisation and the membership with a shared row lock, so that a concurrent revocation is seen.
7. WHEN a feature asks which agents a user may act for with a permission, THE Recourse_Platform SHALL return the user's own active professional agents and the active agents of each active organisation where the user holds that permission.
8. THE Recourse_Platform SHALL NOT let a personal agent be acted for through this rule.
9. THE Recourse_Platform SHALL treat a revoked, switched-off or removed permission as no permission on the next call, without waiting for a token to expire.
_Traces to old spec: R17.6; R16.5 (a reviewer must hold the permission); R16.3 (the authority decision before protected reads; the decision record is in `professional-agent-runtime`); old tasks 2.1, 3.1_
### Requirement 16: Names for people and owners
**User Story:** As a client, I want to see who stands behind an agent by name, so that I am never shown an account id.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL treat a stored `display_name` that is empty or equals the auth subject as no name.
2. WHEN a person's name is needed, THE Recourse_Platform SHALL use the user's own stored name, then the display name of the individual (non-organisation) profile they own, and otherwise return no name.
3. WHEN an agent's owner is needed, THE Recourse_Platform SHALL use the organisation's name for an organisation-owned agent.
4. WHEN a user owns the agent, THE Recourse_Platform SHALL use the user's own name, then the display name of the profile that belongs to that agent, and otherwise the label "Unnamed owner".
5. IF the owner row is missing, THEN THE Recourse_Platform SHALL show "Unknown organisation" or "Unknown owner".
6. WHEN naming a person who reviewed or wrote a reply, THE Recourse_Platform SHALL use the person's name, or "A team member" WHEN the user exists and has no name, and no name WHEN the user does not exist.
7. THE Recourse_Platform SHALL NOT show an auth subject as a name, owner, reviewer or author in any response or screen.
8. THE Recourse_Platform SHALL resolve these names on the server.
_Traces to old spec: R05.3 (the owner is named here; the greeting is `professional-agent-runtime` Requirement 10); R10.3 (owner identified on a response); steering trust-and-implementation.md ("All public agents identify themselves as AI and name their owner"); old tasks 3.1_
### Requirement 17: Sign-in screen and token provider
**User Story:** As a person opening the app, I want to sign in with Clerk or be told that sign-in is unavailable, so that I never see a half-working app.
#### Acceptance Criteria
1. WHEN the app loads without `VITE_CLERK_PUBLISHABLE_KEY`, THE Recourse_Platform SHALL show "Authentication is not configured" and SHALL NOT issue any API request.
2. WHEN Clerk has not finished loading, THE Recourse_Platform SHALL show a loading state.
3. WHEN the visitor is signed out, THE Recourse_Platform SHALL show the Clerk sign-in form, the Recourse mark and a note that lawyers and firms set up their practice after signing in.
4. WHEN the visitor is signed in, THE Recourse_Platform SHALL register Clerk's `getToken` as the API token provider before any child component sends a request, and SHALL render the app.
5. THE Recourse_Platform SHALL ask the provider for a token before every API request and send it as a bearer token.
6. IF no provider is registered or the provider returns no token, THEN THE Recourse_Platform SHALL fail the call without sending a request.
7. WHEN the user signs out, THE Recourse_Platform SHALL remove the provider.
8. THE Recourse_Platform SHALL NOT mint, store or fall back to any other token in the browser.
9. Owned by `personal-agent` Requirement 16.5 and its Open question 1. Until that spec's page exists, this spec's sign-in screen shows no guidance, lawyer discovery or coverage to a signed-out visitor.
_Traces to old spec: R01.1 (the sign-in screen only; the signed-out guidance is `personal-agent` Requirement 16.5); R02.1; steering stack.md (Auth); old tasks 2.1, 2.4_
### Requirement 18: How-will-you-use-Recourse screen
**User Story:** As a new person, I want a clear first choice, so that I land in the right place.
#### Acceptance Criteria
1. WHEN a signed-in user has no saved role, no matters and no professional agent, THE Recourse_Platform SHALL show the "How will you use Recourse?" screen with the two choices.
2. WHEN the user already has matters, THE Recourse_Platform SHALL treat them as `personal` until they choose.
3. WHEN the user picks `professional`, THE Recourse_Platform SHALL open the practice view. WHEN the user picks `personal`, THE Recourse_Platform SHALL open the chat view.
4. THE Recourse_Platform SHALL say on that screen that the choice only decides what is shown first and can be changed later.
5. WHEN saving the choice to the account fails, THE Recourse_Platform SHALL keep it on the device and tell the user it will be saved next time.
_Traces to old spec: R01.1 (professional onboarding entry); old tasks 2.4_
### Requirement 19: Team screen
**User Story:** As a team manager, I want a screen to see the team and change permissions, so that I do not need support to do it.
#### Acceptance Criteria
1. WHEN a user belongs to a firm, THE Recourse_Platform SHALL show that firm's team, with each member's active state and permissions in plain words.
2. THE Recourse_Platform SHALL show "You" for the caller and "Team member" for everyone else, and the member's ID, and SHALL NOT show a sign-in subject.
3. WHEN the caller holds `manage_team`, THE Recourse_Platform SHALL show the edit controls. WHEN the caller does not, THE Recourse_Platform SHALL show the list only.
4. WHEN a manager saves, THE Recourse_Platform SHALL send only the permissions checked and the member's current revision, with 0 for a person not yet on the team.
5. THE Recourse_Platform SHALL tell the user that a colleague must sign in first and share their Recourse member ID, and that membership gives no automatic access to anyone's matters.
6. THE Recourse_Platform SHALL show the caller's own member ID.
7. WHEN the caller belongs to no firm, THE Recourse_Platform SHALL say so and point to creating a firm agent.
8. WHEN the server refuses a change, THE Recourse_Platform SHALL show the refusal text and keep the form.
9. THE Recourse_Platform SHALL offer and label every permission in the fixed set, and SHALL NOT show a blank label for any of them.
_Traces to old spec: R17.6; old tasks 2.1_
### Requirement 20: Owner comes from the token only
**User Story:** As a client, I want every record I create to be mine without me saying so, so that nobody can create or claim records in my name.
#### Acceptance Criteria
1. WHEN a route creates a record that has an owner (a matter, a personal agent, a task, a mandate, a firm, a profile, a document), THE Recourse_Platform SHALL set the owner from the Principal's `user_id`.
2. THE Recourse_Platform SHALL NOT accept an owner id, an acting user id, a sender id or an operator flag in a request body or query. A route that takes an acting agent id (such as `acting_agent_id`) SHALL check that the caller owns or may act for that agent.
3. WHEN a route reads or changes a record, THE Recourse_Platform SHALL compare the record's owner with the Principal, and not with any value the client sent.
4. THE Recourse_Platform SHALL derive a person named in the record (a reviewer, an author, an actor) from the Principal and not from the request.
_Traces to old spec: R02.1; R02.4; steering trust-and-implementation.md ("Enforce authorisation and state transitions in code"); old tasks 2.1, 2.3_
### Requirement 21: Not found and not yours look the same
**User Story:** As a client, I want nobody to learn that my records exist, so that ids cannot be probed.
#### Acceptance Criteria
1. WHEN a caller names a record that does not exist and WHEN a caller names a record that belongs to someone else, THE Recourse_Platform SHALL respond with the same status, code and message: 404, `not_found`, "Resource not accessible".
2. THE Recourse_Platform SHALL apply this to matters, facts, documents, agents, threads, jobs, tasks, mandates, firms, members, profiles and operator routes.
3. THE Recourse_Platform SHALL give a caller no access to a record because they know its id.
4. WHEN a caller belongs to the same organisation as a record's owner, THE Recourse_Platform SHALL grant access only through an explicit permission and the rule of the spec that owns the record.
5. THE Recourse_Platform SHALL keep a professional connection from giving a person access to another person's client records.
6. THE Recourse_Platform SHALL return the same shape of 404 for an agent that is inactive as for one that is missing, WHEN the caller names it as their acting agent.
7. THE Recourse_Platform SHALL NOT use 403 to answer an ownership failure. A 403 is reserved for an authority check the caller is told about, such as `mandate_violation` and `professional_send_not_allowed`.
_Traces to old spec: R02.4; R10.1 (private records stay private across owners); steering trust-and-implementation.md ("Private records remain private across users, organisations and agent tools"); old tasks 2.3_
### Requirement 22: A private handle for every person
**User Story:** As a person using Recourse, I want a handle of my own that nobody else can look up unless I share it, so that I can be referred to by one name without becoming findable.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give every signed-in account that is not a guest exactly one active person handle, created the first time `GET /v1/account` or `PUT /v1/account/handle` is called.
2. WHEN it creates a person handle, THE Recourse_Platform SHALL build it from two words of a fixed list and a number, such as `quiet-river-482`, check it with the same format, reserved-word, look-alike and firm-prefix rules as any handle, and SHALL NOT build it from the person's name, email or auth subject.
3. THE Recourse_Platform SHALL return the caller's own handle as `handle` in `AccountView`, and SHALL return no other person's handle in any response.
4. WHEN a person calls `PUT /v1/account/handle` with `handle`, THE Recourse_Platform SHALL make it their active handle at once, keep the old one in state `previous`, and return `AccountView`.
5. THE Recourse_Platform SHALL apply `professional-presence` Requirements 12, 13 and 35 to person handles, in the one namespace shared with agent and firm handles, so a handle never names both a person and an agent or firm.
6. IF the handle is invalid or reserved, THEN THE Recourse_Platform SHALL respond 422 `invalid_format` or `reserved`. IF it is held by anyone else, too similar to a held handle or inside another firm's prefix, THEN THE Recourse_Platform SHALL respond 409 `handle_taken` without saying who holds it.
7. IF the person changed their handle less than 30 days ago, THEN THE Recourse_Platform SHALL respond 429 `rename_too_soon` and change nothing. The change away from an automatic handle is not limited.
8. WHEN a person names one of their own previous handles, THE Recourse_Platform SHALL let them take it back. THE Recourse_Platform SHALL NOT give a person's active or previous handle to anyone else, even after the account is closed.
9. WHEN a signed-in caller passes `account=true` to `GET /v1/handles/check`, THE Recourse_Platform SHALL answer for the caller's own handle, count the caller's current and previous handles as available, and apply the rate limit of `professional-presence` Requirement 15.5.
10. THE Recourse_Platform SHALL answer a person handle as unknown (404 `not_found`) in `GET /v1/handles/{handle}`, in handle search and in every other lookup, for every caller including its owner.
11. THE Recourse_Platform SHALL keep every record keyed by user and agent ids, and SHALL NOT store a person handle in place of an id.
_Traces to old spec: none in the old R-numbers; D54; docs/14 sections 1, 3 to 6 and 12, and acceptance 10 as amended_
## Open questions
Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.
1. **Clerk organisations and roles, or the application's own tables. Decided 2026-11-29 (D53): option (a).** The application's tables are the only source of firms, members and permissions; the steering and docs/06 now say so, and Clerk Organizations is off (Requirement 11.8 and 11.9). Question text as history: the steering said "Clerk organisations for firms. Clerk roles for lawyer / user / staff hierarchy", and docs/06 gives "built-in organisations and roles" as the reason for choosing Clerk. Options: (a) keep the application's own `organisations`, `memberships` and permission list as the only source, and change the steering and docs/06 to say so; (b) read Clerk organisation id and role from the token and map them to the tables; (c) keep the tables as the source and sync members from Clerk. Today: the token's `sub`, `exp`, `iat`, `iss` and `azp` are the only claims read. No Clerk organisation or role claim is read. All firm and permission state is in Cloud SQL. The eight permissions are finer than any Clerk role.
2. **What a signed-out visitor sees.** Owned by `personal-agent` Open question 1 and task 5, which build the page. The professional-onboarding entry on that page lands in this spec's onboarding (Requirement 18). Original wording kept for the options: old R01.1 says a visitor should be offered guidance, lawyer discovery and professional onboarding. Options: (a) keep sign-in first (today) and change R01.1; (b) add a public landing page with coverage (`GET /v1/coverage` is already unauthenticated) and a read-only description of how discovery works, leaving the registry behind sign-in; (c) make the registry public too. Today: `AuthGate` shows only the Clerk form and a one-line note. The app and its coverage call are behind the gate, so the unauthenticated coverage route is not reachable from the UI. `GET /v1/agent-registry` needs sign-in.
3. **A per-agent credential.** Old R10.1 says each agent has "a separate credential", and `models/identity.py` says each agent has its own. Options: (a) define the credential as the agent id plus the owner's authenticated session, which is what the code does, and drop the word from the requirement; (b) issue a per-agent signing key or token for any future peer or external agent. Today: no credential exists. Every action is authorised by the owner's token and the agent id the caller names. The personal agent also has no versioned card endpoint (old task 3.1 says "versioned cards").
4. **Who sets a person's name.** Requirement 16 needs names, but no route sets `users.display_name`, and the Clerk token's name claims are not read. Options: (a) read a name claim from the Clerk token on first sight; (b) add `PUT /v1/account` with a name the person types; (c) leave names to profiles only. Today: user rows are created with an empty name. An individual lawyer is named by their profile. A person's handle (Requirement 22, D54) is not a name and does not answer this question. A client has no name, so a firm sees only the owner label "Unnamed owner" if it ever resolves one. `preferred_language` exists on `users` and nothing reads or writes it.
5. **Suspending or removing an account or a firm.** Agent pause and suspension are owned by `professional-presence` (its Requirements 27 to 29 and Open question 2, which also decides where the state is stored); this spec only defines how the rest of the code reads a non-`active` agent (Requirement 8.6). What remains here: Requirement 15.2 treats a non-`active` organisation as no authority. Options: (a) an operator route to suspend an organisation (an action recorded under `operations` Requirement 32); (b) a self-service "close my firm" for team managers; (c) both. Today: `organisations.status` and `memberships.status` are read, but no code path writes `status` on an organisation. A membership can be switched off by a manager. There is no way to deactivate a user or delete an account.
6. **The `legal_aid` organisation type and the `intake` permission.** The model lists `legal_aid`, and the permission set lists `intake`. Options: (a) keep both as reserved and say so; (b) remove them until a feature needs them; (c) build them now. Today: `firm_service.create` always writes `firm`; nothing writes `legal_aid`. No code checks the `intake` permission. `authority.py` defines constants for the other seven and none for `intake`.
7. **How a colleague is added.** The manager types a colleague's raw member ID, and the list shows "Team member" with the ID. Options: (a) keep it; (b) invite by email through Clerk and add the member when they accept; (c) let the manager search people who have shared a handle or name; (d) let the manager type the handle the colleague gives them (Requirement 22; it would need the colleague's consent to resolve a private handle). Today: `set_member` needs an existing `users` row for the typed ID and returns 409 otherwise. The list shows no names, so a manager cannot tell members apart without keeping a record of IDs.
8. **Operator administration.** Owned by `operations` Open question 11 and Requirement 32; answer it there. Operators remain server-configured unless a later decision creates an audited table. Verification and operator actions store a private stable internal actor id and resolve only safe display names; raw auth subjects are not public reviewer values.
9. **Agent `verification_state` and the `demo_only` default.** Owned by `professional-presence` Open question 12 and task 8.1 (the profile is the source of truth); this spec's task 3.3 only applies the answer to the `agent_identities` column. The column defaults to `demo_only`. Professional agents are created as `unverified`, and nothing updates it after that. Options: (a) remove the column and read verification from the profile (the source of truth); (b) keep it and drive it from verification decisions in `professional-presence`; (c) rename the default. Today: only `network_setup` (a test helper) writes `demo_only`; the personal agent keeps the default. D34 bans demo labels in the product.
