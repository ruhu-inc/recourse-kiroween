# Requirements Document
## Introduction
This feature covers who a professional is on the platform and how clients and peers find them. It is the public identity of a lawyer or firm agent.
It has six parts:
1. **Profile.** A lawyer or firm creates a profile. The platform provisions the professional agent that the profile publishes, and holds a suggested handle for it.
2. **Verification.** The owner submits evidence. Only a platform operator can decide it. A verification can lapse. A lapse removes the agent from every public surface.
3. **Registry fact.** An agent is "listed" when it has a published configuration and a current verification. The client-side search and ranking that read this fact are in `consent-and-agent-network`.
4. **Handle.** A published agent holds one unique, human-readable `@handle`. This feature owns the whole handle lifecycle, which was specified in `docs/14-agent-handles.md`. This spec absorbs that document.
5. **Connections.** A verified, published professional can invite another to connect, and the other can accept, decline or block. A connection grants no access to any client or matter.
6. **Control.** An owner can pause an agent, an operator can suspend it or end its verification, and anyone can report an agent. Support access and data requests are also owned here.
The users are:
- The **owner**: a lawyer who owns a lawyer agent, or a firm member who acts for a firm agent.
- The **peer**: another professional who receives a connection invitation.
- The **client**, who only sees the result (the registry entry, the handle and the verified badge).
- The **operator**: a person named in server configuration.
The feature starts when an owner opens "Your practice" and creates an agent. It ends when the agent is listed, found by handle or connected to a peer, or when it is paused, suspended or no longer verified.
This feature hands off to other specs. It references them and does not specify them:
- `identity-and-organisations`: who an operator is, firms, memberships and the permission set (`edit`, `publish`, `connect`, `review`). It also owns the owner-name rules (its Requirement 16). This feature only uses them.
- `professional-agent-builder`: the configuration, simulation, coverage and the publication checklist. Publication calls the handle rule in Requirement 16 and the verification rule in Requirement 7. The builder owns everything else about publication.
- `consent-and-agent-network`: `GET /v1/agent-registry`, `GET /v1/lawyer-matches`, `@handle` lookup in search, previews, mandates and sends. They read the fact defined in Requirement 11. Language filtering is its Open question 9. Professional-to-professional messaging and referral (old R07.4) are its Open question 3.
- `professional-agent-runtime`: what a live agent does, the AI-and-owner greeting (old R05.3), review, takeover and the worker checks that stop work for an agent that is not active.
- `durable-runtime`: leases, fencing and cancelling tasks.
- `operations`: the generic operator action record (its Requirement 32), deployment and the data lifecycle (retention classes, its Requirement 29). Agent pause and suspension, profile reporting, support access and data requests are owned here; `identity-and-organisations`, `professional-agent-builder` and `operations` hand them to this spec (roadmap conflicts C1 and C2).
- `screening-and-consultation`: the consultation request and the professional's accept, decline or request-for-information response (old R07.1; its Requirement 17).
- `roadmap`: the release gates. Phase 2 of docs/14 is now in this spec: firm handles and prefix protection (Requirements 34 and 35), public profile pages (Requirement 36) and domain-verified handles (Requirement 37). Unicode handles stay post-P0 (Requirement 38).
Legal agents (R29 to R38) are post-P0. They have no handle and do not appear in this feature.
Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust and product rules, the requirement states the rule and the gap is listed there.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Owner**: A person who may act for a professional agent: the user who owns a `lawyer` agent, or a member of the owning organisation who holds the needed permission.
- **Profile**: A `lawyer_profiles` row. It has a display name, jurisdictions, practice areas, languages, a `publication_state` and one professional agent.
- **Professional_Agent**: An agent of type `lawyer` (owned by a user) or `firm` (owned by an organisation). The profile provisions it.
- **Publication state**: `draft`, `published` or `suspended`. Only `draft` and `published` are ever written today.
- **Verification**: A `verifications` row. Its state is `pending`, `verified` or `rejected`. The model comment also lists `expired` and `revoked`; no code writes them.
- **Evidence**: The `check_type` and `evidence_reference` text an owner submits. The platform stores it and does not fetch or check it.
- **Current verification**: A record in state `verified` whose `expires_at` is empty or is today or later, by database time (UTC date).
- **Operator**: A caller whose auth subject is in the `OPERATOR_SUBJECTS` setting.
- **Registry**: The set of Professional_Agents that have a published configuration and a profile with a current verification.
- **Listed**: In the Registry, and (required by this spec, see Requirement 11) active and not paused or suspended.
- **Handle**: The unique `@name` of a Professional_Agent. Stored without `@`, lowercase, in `agent_handles`.
- **Skeleton**: A folded form of a handle used only to compare handles for look-alikes. It is never shown.
- **Handle state**: `pending` (held by a draft), `active` (current handle of a published agent), `previous` (an old handle that still resolves), `released` (given up or expired) or `reserved` (held by operators).
- **Moved result**: What resolving a `previous` handle returns: status `moved` and `moved_to`, the current handle.
- **Firm handle**: The handle of an organisation of type `firm`, such as `@hale-okafor`. It names the firm, not an agent, and shares the one handle namespace with agent handles.
- **Firm prefix**: The handles that start with a firm handle followed by a hyphen, compared by skeleton, such as `@hale-okafor-housing` for `@hale-okafor`.
- **Public profile page**: The page at `/@handle` that anyone can read without signing in.
- **Verified domain**: An internet domain, such as `okafor.law`, whose DNS a firm has shown it controls. It is a second handle for the firm, written `@okafor.law`.
- **Connection**: A `professional_connections` row between two profiles. Its state is `pending`, `accepted`, `declined` or `blocked`.
- **Connection command**: A request, accept, decline or block, with an `operation_id`, an expected revision and an intent hash. Stored in `connection_commands`.
- **Pause**: An owner stops the agent from taking new requests. The owner can resume it.
- **Suspension**: An operator stops the agent. Only an operator can lift it.
- **Report**: A signed-in person's record that an agent is misleading or abusive.
## Requirements
### Requirement 1: Creating a professional profile
**User Story:** As a lawyer or a firm member, I want to create a profile and get an agent for it, so that I can build and publish an agent that acts for me or my firm.
#### Acceptance Criteria
1. WHEN a signed-in user calls `POST /v1/profiles` with `display_name`, `jurisdictions[]`, `practice_areas[]` and `languages[]` and no `organisation_id`, THE Recourse_Platform SHALL create a profile in `publication_state` `draft` and a new agent of type `lawyer` owned by that user.
2. THE Recourse_Platform SHALL name the new agent "<display name> assistant", set its status to `active` and its `verification_state` to `unverified`.
3. WHEN the request carries an `organisation_id`, THE Recourse_Platform SHALL create a `firm` agent owned by that organisation, and only WHEN the organisation is active and the caller has an active membership with the `publish` permission.
4. IF the organisation does not exist, is not active, or the caller lacks an active `publish` membership, THEN THE Recourse_Platform SHALL respond 404 and SHALL create nothing.
5. THE Recourse_Platform SHALL take the profile's owner from the verified token and SHALL NOT take it from the request body.
6. THE Recourse_Platform SHALL bind each profile to exactly one professional agent, and SHALL NOT let a personal agent back a profile.
7. WHEN `languages` is omitted, THE Recourse_Platform SHALL store `en`.
8. THE Recourse_Platform SHALL return 201 with the profile id, organisation id, agent id, agent type, display name, jurisdictions, practice areas, languages, `publication_state`, `verified` (false) and the handle fields of Requirement 14.
9. THE Recourse_Platform SHALL hold a suggested handle for the new profile in the same transaction (Requirement 14.1).
10. THE Recourse_Platform SHALL NOT list the new agent, send anything or publish anything when a profile is created.
11. IF `display_name` is empty after trimming, THEN THE Recourse_Platform SHALL respond 422 and create nothing, because the verified name is shown beside the badge.
12. IF a request carries no valid sign-in, THEN THE Recourse_Platform SHALL refuse it.
_Traces to old spec: R04 (profile draft; the filter fields are stored here and read in `consent-and-agent-network`), R04.1 (stored jurisdictions, practice areas and languages); steering trust-and-implementation.md ("distinct persistent principals"); old tasks 6.1_
### Requirement 2: Listing my profiles
**User Story:** As an owner, I want to see every profile I can act for, so that I can open the right agent.
#### Acceptance Criteria
1. WHEN a signed-in user calls `GET /v1/profiles/mine`, THE Recourse_Platform SHALL return each profile whose agent the caller may act for with the `edit` or the `publish` permission.
2. THE Recourse_Platform SHALL NOT return a profile of another user or organisation the caller has no permission in.
3. THE Recourse_Platform SHALL return, for each profile, the fields of Requirement 1.8 with `verified` computed under Requirement 7.
4. WHEN a firm member's permissions are removed, THE Recourse_Platform SHALL stop returning that firm's profiles to that member on the next request.
_Traces to old spec: R04 (owner view of draft and published state); R17.6 (permission-scoped access, owned by `identity-and-organisations`); old tasks 6.1_
### Requirement 3: Updating a profile
**User Story:** As an owner, I want to correct my profile's name, jurisdictions, practice areas and languages, so that it stays true.
#### Acceptance Criteria
1. WHEN an owner with the `edit` permission (or `publish` for a published profile) calls an update route with `expected_revision`, THE Recourse_Platform SHALL change the display name, jurisdictions, practice areas or languages.
2. IF `expected_revision` differs from the profile's revision, THEN THE Recourse_Platform SHALL respond 409 `revision_conflict` and change nothing.
3. THE Recourse_Platform SHALL NOT change a published configuration when the profile changes. A new scope reaches clients only through a new published version.
4. WHEN the display name, jurisdictions or practice areas of a verified profile change, THE Recourse_Platform SHALL apply the rule chosen in Open question 1 so that the verified badge never covers a name or scope no operator checked.
5. THE Recourse_Platform SHALL keep the profile's id, agent and handle unchanged by an update.
_Traces to old spec: R04 (profiles stay accurate); R05.1 (the agent's name and scope must come from the verified profile, enforced at publication by `professional-agent-builder`); old tasks 6.1_
### Requirement 4: Publication state of a profile
**User Story:** As a client, I want "published" to mean the agent is really live, so that I am not shown an agent that cannot answer.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give a profile one of three publication states: `draft`, `published` or `suspended`.
2. WHEN a configuration is published, THE Recourse_Platform SHALL set the profile to `published` in the same transaction that publishes the configuration and activates the handle.
3. THE Recourse_Platform SHALL NOT set a profile to `published` in any other way.
4. THE Recourse_Platform SHALL NOT treat `published` alone as listing. Listing also needs a published configuration and a current verification (Requirement 11).
5. IF a profile is `suspended`, THEN THE Recourse_Platform SHALL refuse to publish a configuration for it and SHALL NOT return it to `published` except by lifting the suspension (Requirement 28).
6. THE Recourse_Platform SHALL leave a profile `published` when its verification lapses. It SHALL list the agent again when a current verification exists again.
_Traces to old spec: R04.4 (verified state removed on lapse, state otherwise kept); R05; steering product.md ("Publication requires valid verification and owner approval"); old tasks 6.1, 6.5_
### Requirement 5: Submitting verification evidence
**User Story:** As an owner, I want to give the platform my evidence of who I am and that I may practise, so that an operator can verify me.
#### Acceptance Criteria
1. WHEN an owner with the `edit` permission calls `POST /v1/profiles/{id}/verification` with `check_type` (1 to 64 characters) and an optional `evidence_reference` (up to 2048 characters), THE Recourse_Platform SHALL store a verification record in state `pending` with an empty reviewer and respond 201.
2. THE Recourse_Platform SHALL NOT mark the profile verified because of a submission.
3. THE Recourse_Platform SHALL NOT let the request set the state, the reviewer, the check date or the expiry.
4. IF the profile is not one the caller may edit, THEN THE Recourse_Platform SHALL respond 404.
5. THE Recourse_Platform SHALL store `evidence_reference` as text and SHALL NOT fetch it, open it or follow it as a link.
6. WHEN the same owner submits again, THE Recourse_Platform SHALL store another `pending` record.
7. THE Recourse_Platform SHALL NOT return an operator's identity to the owner.
_Traces to old spec: R04 (owner cannot verify themself, FR17 as cited in the code); R08.1 (operator verification); steering product.md ("Published professionals must be verified and consenting"), trust-and-implementation.md ("no arbitrary URL fetching"); old tasks 6.1_
### Requirement 6: Operator decision on a verification
**User Story:** As an operator, I want to approve or reject a submitted verification, so that only people the platform has checked are shown as verified.
#### Acceptance Criteria
1. WHEN a caller calls `POST /v1/verifications/{id}/decide`, THE Recourse_Platform SHALL check that the caller is an operator before it looks up the record.
2. IF the caller is not an operator, THEN THE Recourse_Platform SHALL respond 404, so the operator surface is not revealed.
3. WHEN an operator sends `approve` true, THE Recourse_Platform SHALL set the record to `verified`. WHEN `approve` is false, THE Recourse_Platform SHALL set it to `rejected`.
4. THE Recourse_Platform SHALL store a private stable internal reviewer identifier and the decision date. THE Recourse_Platform SHALL NOT store a raw auth subject as a public or client-facing reviewer value.
5. THE Recourse_Platform SHALL resolve an authorised reviewer display through `identity-and-organisations` Requirement 16 and SHALL show only the safe name or the fallback `A team member`.
6. THE Recourse_Platform SHALL accept an optional `expires_at` only as a calendar date in the form `YYYY-MM-DD`, and SHALL respond 422 for any other value.
7. WHEN `expires_at` is omitted, THE Recourse_Platform SHALL store no expiry, and the verification then has no end date.
8. IF the record does not exist, THEN THE Recourse_Platform SHALL respond 404.
9. THE Recourse_Platform SHALL keep an earlier decision when a record is decided again (Open question 3).
10. THE Recourse_Platform SHALL NOT take operator status from a request body, query or header.
_Traces to old spec: R04 (operator-only verification, FR17); R08.1 (operator verification); old tasks 6.1, 9.3_
### Requirement 7: Current verification and expiry
**User Story:** As a client, I want "verified" to mean checked and still valid, so that an old verification does not vouch for a lawyer today.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL treat a profile as verified only while at least one of its records is `verified` and has no expiry or an expiry that is today or later.
2. THE Recourse_Platform SHALL compare dates with the database clock, as a UTC date, and not the clock of the application server.
3. IF a record's `expires_at` is not a canonical `YYYY-MM-DD` date, THEN THE Recourse_Platform SHALL treat that record as not current.
4. THE Recourse_Platform SHALL compute currency when it is read. It SHALL NOT depend on a sweeper to change a record's state.
5. THE Recourse_Platform SHALL apply this rule in the Registry, handle resolution, mandate preview, the worker's preparation and its commit, publication, connection availability and `ProfileResponse.verified`.
6. THE Recourse_Platform SHALL treat a newer `rejected` or `pending` record as having no effect on an older record that is still `verified` and current.
7. THE Recourse_Platform SHALL show `verified` as false for a profile with no current record.
_Traces to old spec: R04.2 (verification state shown), R04.4 (removal when it expires); steering trust-and-implementation.md ("Publication requires valid verification"); old tasks 6.1_
### Requirement 8: What a lapse or revocation does
**User Story:** As a client, I want an agent whose verification has ended to stop taking new requests, so that nobody is treated as verified who is not.
#### Acceptance Criteria
1. WHEN a profile has no current verification, THE Recourse_Platform SHALL omit its agent from the Registry.
2. WHEN a profile has no current verification, THE Recourse_Platform SHALL resolve its handle as `unavailable` for everyone outside the owning team.
3. WHEN a profile has no current verification, THE Recourse_Platform SHALL refuse a new mandate preview that names its agent.
4. WHEN a profile has no current verification, THE Recourse_Platform SHALL refuse to open a thread to its agent and SHALL refuse to stage a new send to it, so that no new request is accepted for processing.
5. WHEN a request is already queued and the verification has lapsed, THE Recourse_Platform SHALL fail the job at preparation with the reason "profile verification is not current", and SHALL NOT answer.
6. WHEN a profile has no current verification, THE Recourse_Platform SHALL refuse to publish a configuration and SHALL refuse to start or accept a connection for it.
7. WHEN an operator ends a verification before its expiry, THE Recourse_Platform SHALL apply the same effects at once.
8. WHEN a lapsed profile gets a new current verification, THE Recourse_Platform SHALL list the agent again without republishing.
9. THE Recourse_Platform SHALL show the owner that the verification has lapsed or was rejected, and that submitting new evidence is the way back (Requirement 9).
10. THE Recourse_Platform SHALL keep the owner's own access to the profile, the draft and the handle while the verification is lapsed.
_Traces to old spec: R04.4 (verified state removed; "pause new public agent intake pending review" is Requirements 8.4 and 8.9; the review step is Open question 3); R08.1 (suspension); old tasks 6.5_
### Requirement 9: The owner sees the verification status
**User Story:** As an owner, I want to see whether my verification is missing, waiting, valid, rejected or ending, so that I know what to do next.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give the owner a verification status for each profile: none submitted, waiting for review, verified with its end date, rejected, or expired.
2. THE Recourse_Platform SHALL show that status on the profile in the practice screen, and not only a "Verified" or "Not yet verified" badge.
3. WHEN the verification is `rejected` or has expired, THE Recourse_Platform SHALL say so and show the evidence form again.
4. WHEN evidence is `pending`, THE Recourse_Platform SHALL say that it is waiting for operator review and that it does not verify the profile.
5. THE Recourse_Platform SHALL NOT show the operator's auth subject to the owner.
_Traces to old spec: R04.2 (display verification state); R04.4 (owner is told after a lapse); old tasks 6.1_
### Requirement 10: The operator's verification queue
**User Story:** As an operator, I want to see the pending verifications and decide them in the app, so that I do not need to call the API by hand.
#### Acceptance Criteria
1. WHEN an operator opens the verification queue, THE Recourse_Platform SHALL list `pending` records with the profile name, owner name, agent type, check type, evidence reference and submission date.
2. THE Recourse_Platform SHALL let the operator approve (with an optional end date) or reject from that list, using the decision rules of Requirement 6.
3. IF the caller is not an operator, THEN THE Recourse_Platform SHALL respond 404 to the queue as it does to the decision.
4. THE Recourse_Platform SHALL show the operator the profile's previous decisions.
_Traces to old spec: R08.1 (operator verification, "accountable"); R04; old tasks 9.3_
### Requirement 11: The registry as a published fact
**User Story:** As a client, I want the list of agents to contain only agents the platform vouches for, so that I never contact an agent that is not verified or not live.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL treat a Professional_Agent as in the Registry only when it has a configuration in status `published`, its type is `lawyer` or `firm`, and its profile has a current verification.
2. THE Recourse_Platform SHALL treat an agent as Listed only when it is also in agent status `active` and its profile is not `paused` or `suspended` (Requirements 27 and 28).
3. THE Recourse_Platform SHALL provide one shared check for this fact, and SHALL use it in the Registry, handle resolution, mandate preview, thread opening, send staging and connection discovery.
4. THE Recourse_Platform SHALL name each entry's owner by organisation name, person name or profile name, and SHALL NOT expose an account identifier.
5. THE Recourse_Platform SHALL NOT present a fee, a price or a live availability for any entry, because none is recorded.
6. WHEN a published configuration has an availability message, THE Recourse_Platform SHALL treat it as the owner's own text and SHALL NOT present it as verified fact.
7. THE Recourse_Platform SHALL leave search, ranking, the no-match result and language filtering to `consent-and-agent-network`.
_Traces to old spec: R04.2 (verification shown; "distinguish unknown availability or fees"), R04.4; steering product.md ("Do not invent … lawyer credentials, available APIs, reviews, prices"); old tasks 6.1_
### Requirement 12: Handle format and reserved names
**User Story:** As a client, I want every handle to be easy to read and hard to fake, so that I can tell which agent I am dealing with.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL accept a handle only in the form `^[a-z](?:[a-z0-9]|-(?=[a-z0-9])){2,29}$`: 3 to 30 characters, lowercase `a` to `z`, digits and single hyphens, starting with a letter, with no leading, trailing or doubled hyphen.
2. WHEN a person types a handle, THE Recourse_Platform SHALL trim it, remove one leading `@` and lower-case it before it checks the form.
3. THE Recourse_Platform SHALL refuse any non-ASCII character.
4. THE Recourse_Platform SHALL refuse a handle whose skeleton equals the skeleton of a reserved word, with reason `reserved`. The reserved words are the routes and product words, our roles and the official-body words listed in `app/services/handles.py`.
5. THE Recourse_Platform SHALL refuse a handle that contains `recourse`, `official`, `verified` or `operator`, or a blocked offensive fragment, in its skeleton, with reason `reserved`.
6. THE Recourse_Platform SHALL keep the format, skeleton, reserved words and suggestions in one backend module, and every write path SHALL call it.
7. THE Recourse_Platform SHALL refuse the same rejected inputs on every write path: mixed case after normalising, Unicode, reserved words and their look-alikes, and 31 characters.
8. THE Recourse_Platform SHALL keep the frontend pattern identical to the backend pattern, and a test SHALL fail if they differ.
9. THE Recourse_Platform SHALL NOT let a handle contain words that imply status, and SHALL NOT suggest one.
_Traces to old spec: none in the old R-numbers; docs/14 sections 2, 3 and 5; docs/14 acceptance 3, 12_
### Requirement 13: Look-alike check
**User Story:** As a professional, I want nobody to claim a handle that looks like mine, so that clients cannot be tricked.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL compute a skeleton for each handle by removing hyphens, replacing `rn` with `m`, `vv` with `w` and `cl` with `d` from left to right, and then mapping `0` to `o`, `1` and `i` to `l`, `5` to `s` and `8` to `b`.
2. THE Recourse_Platform SHALL allow only one handle for each skeleton among handles in state `pending`, `active`, `previous` or `reserved`, enforced by a unique index in the database.
3. IF a claim collides with a held skeleton, THEN THE Recourse_Platform SHALL respond 409 `handle_taken` and name the existing handle, which is public.
4. WHEN two claims for the same handle or for look-alike handles arrive at the same time, THE Recourse_Platform SHALL accept exactly one and respond 409 to the other, and SHALL NOT return a server error.
5. THE Recourse_Platform SHALL treat a skeleton-table change as a migration that recomputes skeletons and reports new collisions, and a new collision SHALL NOT take a handle from its holder.
_Traces to old spec: none in the old R-numbers; docs/14 section 4, section 7 (race safety) and acceptance 1, 2_
### Requirement 14: Claiming and holding a handle
**User Story:** As an owner, I want my agent to have a handle from the start that I can change until I publish, so that I can choose the name people will use.
#### Acceptance Criteria
1. WHEN a profile is created, THE Recourse_Platform SHALL hold a suggested handle for it in state `pending`, built from the profile's name, practice areas and jurisdictions and checked for availability.
2. IF the account already holds three pending handles, THEN THE Recourse_Platform SHALL create the profile without a handle, and the owner SHALL choose one before publishing.
3. WHEN an owner calls `PUT /v1/profiles/{id}/handle` with `handle` and an optional `expected_revision`, THE Recourse_Platform SHALL claim the handle for a draft profile.
4. THE Recourse_Platform SHALL require the `edit` permission for a draft profile, and the `publish` permission for a published profile.
5. IF the caller has no such permission, THEN THE Recourse_Platform SHALL respond 404.
6. IF `expected_revision` is given and differs from the profile's revision, THEN THE Recourse_Platform SHALL respond 409 `revision_conflict`.
7. WHEN a draft changes its pending handle, THE Recourse_Platform SHALL release the old handle at once.
8. THE Recourse_Platform SHALL let an account hold at most three pending handles at a time, and SHALL respond 429 `limit_reached` for a fourth.
9. WHEN a pending handle reaches 30 days, THE Recourse_Platform SHALL treat it as released, so anyone may claim it. It SHALL NOT release a pending handle while its profile has a verification record in state `pending`.
10. WHEN a claim names the handle the profile already holds, THE Recourse_Platform SHALL succeed and change nothing.
11. WHEN a handle is invalid or reserved, THE Recourse_Platform SHALL respond 422 with code `invalid_format` or `reserved`.
12. THE Recourse_Platform SHALL give a personal agent and a legal agent no way to obtain a handle. A person's own private handle (D54) is `identity-and-organisations` Requirement 22; it shares this namespace and these rules, and it never names an agent or firm.
13. WHEN a draft was given an automatic handle by the migration, THE Recourse_Platform SHALL show the owner a one-time prompt to confirm or change it.
_Traces to old spec: none in the old R-numbers; docs/14 sections 1, 6, 7 and 8; docs/14 acceptance 5, 10; old tasks 6.1_
### Requirement 15: Handle availability check
**User Story:** As an owner typing a handle, I want to know at once whether I can have it and what to try instead, so that I do not guess.
#### Acceptance Criteria
1. WHEN a signed-in user calls `GET /v1/handles/check` with `handle` (up to 64 characters), THE Recourse_Platform SHALL return `{handle, available, reason, message, similar_to, suggestions[]}`.
2. THE Recourse_Platform SHALL set `reason` to `invalid_format`, `reserved`, `taken`, `too_similar`, `limit_reached` or null.
3. WHEN `profile_id` is given, THE Recourse_Platform SHALL require that the caller may edit that profile (404 otherwise), and SHALL count that profile's own current handle, and its own previous handles, as available.
4. WHEN a handle is invalid, reserved, taken or too similar, THE Recourse_Platform SHALL return up to four suggestions that are valid, available and free of status words.
5. THE Recourse_Platform SHALL limit checks to 60 a minute for each account and respond 429 `rate_limited` above it.
6. THE Recourse_Platform SHALL require sign-in for the check.
_Traces to old spec: none in the old R-numbers; docs/14 sections 8, 9, 10 and acceptance 9_
### Requirement 16: Publication needs a handle
**User Story:** As a client, I want every listed agent to have a handle, so that I can name the exact agent I mean.
#### Acceptance Criteria
1. WHEN a configuration is published, THE Recourse_Platform SHALL turn the profile's pending handle `active` in the same transaction as the publication.
2. IF the profile has no handle, THEN THE Recourse_Platform SHALL refuse publication with 409 `publication_blocked` and the message "choose a handle for this agent before publishing", and SHALL change nothing.
3. WHEN a profile already holds an `active` handle, THE Recourse_Platform SHALL leave it unchanged on a later publication.
4. WHEN a pending handle becomes active, THE Recourse_Platform SHALL clear its expiry.
_Traces to old spec: R04 and R05 (publication preconditions; the checklist is in `professional-agent-builder`); docs/14 section 6 and acceptance 6; old tasks 6.1_
### Requirement 17: Renaming and previous handles
**User Story:** As an owner, I want to change my published handle sometimes, and as a client I want the old link to keep working, so that nothing I was given breaks.
#### Acceptance Criteria
1. WHEN an owner renames a published agent's handle, THE Recourse_Platform SHALL make the old handle `previous` and the new one `active` in one transaction.
2. THE Recourse_Platform SHALL allow one rename in any 30 days, and SHALL check the limit inside the same statement that records the change, not in a separate step.
3. IF a second rename is made inside 30 days, THEN THE Recourse_Platform SHALL respond 429 `rename_too_soon`.
4. WHEN two renames by the same owner arrive inside 30 days, THE Recourse_Platform SHALL accept exactly one.
5. THE Recourse_Platform SHALL NOT limit the first rename of a published agent.
6. THE Recourse_Platform SHALL keep a `previous` handle resolving to the agent, and SHALL NOT give it to any other profile.
7. THE Recourse_Platform SHALL let the same owner take back one of their own `previous` handles. "Owner" means the same profile, another profile of the same firm, or another profile of the same lawyer.
8. THE Recourse_Platform SHALL refer to agents by agent id in every stored message, mandate, link and file path, and SHALL look the handle up when it is shown, so a rename changes no stored record.
9. THE Recourse_Platform SHALL show the owner the date when the handle can next change.
_Traces to old spec: none in the old R-numbers; docs/14 section 6, section 2 (principles 1 and 8), section 16 and acceptance 4, 13, 14_
### Requirement 18: Resolving a handle
**User Story:** As a client given a handle, I want to learn which agent it names, or that it moved, without learning anything about handles that are not public.
#### Acceptance Criteria
1. WHEN a signed-in user calls `GET /v1/handles/{handle}`, THE Recourse_Platform SHALL normalise the handle (Requirement 12.2) and resolve it.
2. WHEN the handle is `active` and its agent is Listed, THE Recourse_Platform SHALL return `{handle, status: "active", agent_id, profile_id, display_name, agent_type, verified}`.
3. WHEN the handle is `previous`, THE Recourse_Platform SHALL return status `moved` with `moved_to` set to the current handle.
4. WHEN the agent is not Listed (draft, no current verification, paused or suspended), THE Recourse_Platform SHALL return `{handle, status: "unavailable"}` to anyone outside the owning team and SHALL return no agent, profile or name.
5. WHEN the caller is on the owning team, THE Recourse_Platform SHALL return the agent for a `pending` handle and for an unlisted agent.
6. IF the handle is unknown, `released`, `reserved`, or another team's `pending` handle, THEN THE Recourse_Platform SHALL respond 404 and SHALL NOT reveal which case applies.
7. IF the request carries no valid sign-in, THEN THE Recourse_Platform SHALL refuse it.
_Traces to old spec: none in the old R-numbers; docs/14 sections 6, 8 and acceptance 8, 4_
### Requirement 19: Where handles appear
**User Story:** As a client, I want to see an agent's handle next to its name wherever I meet it, so that I can tell two similar agents apart.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL return `handle` with each agent in the Registry, the lawyer matches, the mandate preview recipients, the professional's conversation and review lists, and the timeline's network events.
2. THE Recourse_Platform SHALL show the handle next to the display name, in a quieter tone, and the Verified badge after it when the agent is verified.
3. THE Recourse_Platform SHALL show the handle on the consent screen where the client approves what to share.
4. THE Recourse_Platform SHALL show the handle on the professional connections screen, for the signed-in owner's own profiles and for peers.
5. THE Recourse_Platform SHALL NOT return an owner's account identifier in any response that carries a handle.
6. THE Recourse_Platform SHALL announce the handle and the check result to screen readers, and SHALL NOT use colour alone to show the check result.
7. THE Recourse_Platform SHALL offer the owner a button that copies `@handle`.
_Traces to old spec: none in the old R-numbers; docs/14 sections 2 (principle 6), 9 and acceptance 7, 11; steering trust-and-implementation.md ("Private records remain private")_
### Requirement 20: Handle operations and audit
**User Story:** As an operator, I want to act on a handle that misleads people, and I want every change of a handle recorded, so that the platform can answer for it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL write an audit record for every change of a handle's state, with who made it, from which state to which, and why.
2. WHEN an operator acts on a handle, THE Recourse_Platform SHALL also record the support purpose.
3. THE Recourse_Platform SHALL let an operator force a rename (the handle becomes `previous` with resolution switched off), block a handle, and grant a reserved handle to a matching verified holder.
4. THE Recourse_Platform SHALL keep the reserved words and offensive fragments as data that operators can extend, and SHALL start with the list in `handles.py`.
5. THE Recourse_Platform SHALL NOT move a handle that has been used for published work to another profile in a name dispute. It SHALL rename the disputed agent and keep the old handle `previous`.
6. THE Recourse_Platform SHALL provide firm handles and prefix protection, public `/@handle` pages and domain-verified handles as Requirements 34 to 37, and SHALL leave Unicode handles to the post-P0 phase (Requirement 38, Open question 10).
_Traces to old spec: none in the old R-numbers; docs/14 sections 5, 7 (audit), 10 and 11; R08.1 (accountable operator action)_
### Requirement 21: Owner names on professional agents
**User Story:** As a client, I want to see that an agent is an AI and who is behind it, so that I know who stands behind what it says.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL show each Professional_Agent in the directory, the consent screen and the timeline with the label "AI agent for <owner>".
2. THE Recourse_Platform SHALL resolve the owner name on the server as `identity-and-organisations` Requirement 16 defines it, and SHALL return it as `owner_display_name`.
3. THE Recourse_Platform SHALL NOT show an auth subject or any account identifier in place of an owner name.
4. THE Recourse_Platform SHALL show the agent's configured display name and not the account's name.
5. THE Recourse_Platform SHALL leave the greeting an agent gives at the start of a conversation to `professional-agent-runtime`.
_Traces to old spec: R05.3 (the owner is named on every listing; the greeting is in `professional-agent-runtime`); R10.3; steering trust-and-implementation.md ("All public agents identify themselves as AI and name their owner"); old tasks 6.1_
### Requirement 22: Networking profiles and discovery
**User Story:** As a professional, I want to find other verified professionals by name and see my own networking identities, so that I can build a network.
#### Acceptance Criteria
1. WHEN a signed-in user calls `GET /v1/connections/profiles`, THE Recourse_Platform SHALL return each profile whose agent the caller may act for with the `connect` permission, with its display name and an `available` flag.
2. THE Recourse_Platform SHALL set `available` true only when the profile is `published`, has a current verification, and its agent is `active` and of type `lawyer` or `firm`.
3. WHEN a caller calls `GET /v1/connections/discover` with `profile_id`, THE Recourse_Platform SHALL require that the caller may act for that profile with `connect`, and SHALL respond 404 otherwise.
4. THE Recourse_Platform SHALL list only other profiles that meet the `available` rule, in id order, with optional `q` (up to 100 characters) matched against the display name ignoring case.
5. THE Recourse_Platform SHALL hide a profile from the discovery of any profile that has blocked it or that it has blocked.
6. THE Recourse_Platform SHALL page with `after` and `limit` (1 to 50, default 25), and SHALL respond 422 for a page size outside 1 to 50 or a `q` over 100 characters.
7. THE Recourse_Platform SHALL return for each peer only: id, display name, the connection with that peer if one exists, and whether the actor can request.
8. THE Recourse_Platform SHALL NOT return a peer's matters, clients, intake answers, documents or configuration.
_Traces to old spec: R07.2 (professional connection requests; discovery is the way a request starts); old tasks 9.1_
### Requirement 23: Requesting, responding and blocking
**User Story:** As a professional, I want to invite a peer, and to accept, decline or block, so that I choose who I am connected to.
#### Acceptance Criteria
1. WHEN an owner with `connect` posts `request` to `POST /v1/connections` with `operation_id`, `actor_profile_id`, `peer_profile_id` and `expected_revision`, THE Recourse_Platform SHALL create a connection in state `pending` requested by the actor's profile.
2. THE Recourse_Platform SHALL accept a request only WHEN both profiles meet the `available` rule. IF the actor's profile does not, THEN THE Recourse_Platform SHALL respond 409 `connection_state` with "publish and verify your professional profile first". IF the peer's profile does not, THEN THE Recourse_Platform SHALL respond 404.
3. WHEN a recipient posts `accept` or `decline` to `POST /v1/connections/{id}/respond`, THE Recourse_Platform SHALL move a `pending` connection to `accepted` or `declined`.
4. IF the caller is the requester or the connection is not `pending`, THEN THE Recourse_Platform SHALL respond 409 `connection_state` for `accept` and `decline`.
5. WHEN a connection is `declined`, THE Recourse_Platform SHALL let only the profile that declined start a new invitation, and SHALL NOT let the declined requester invite again.
6. WHEN either profile posts `block`, THE Recourse_Platform SHALL set the connection to `blocked` and record who blocked, even when no invitation exists yet.
7. IF a profile has already blocked, THEN THE Recourse_Platform SHALL respond 409 for a second block by the same profile.
8. WHEN a connection is `blocked`, THE Recourse_Platform SHALL refuse every later request, accept and decline on it with 409, and the platform has no unblock.
9. THE Recourse_Platform SHALL count `request` commands for each actor profile for the current UTC day and respond 429 `connection_rate_limit` at the daily limit (setting `connection_requests_per_day`, default 20).
10. THE Recourse_Platform SHALL NOT count `block`, `accept` or `decline` toward that limit, and SHALL let a profile block when the limit is reached.
11. IF a connection or a profile is not one the caller may reach, THEN THE Recourse_Platform SHALL respond 404.
12. THE Recourse_Platform SHALL list a profile's connections with `GET /v1/connections?profile_id=` for the actor only, newest update first, paged with `before` and `limit` (1 to 50).
13. THE Recourse_Platform SHALL show a peer that has become unavailable as "Unavailable professional", and SHALL refuse to accept for an unavailable peer.
_Traces to old spec: R07.2 (request, accept, decline, block); old tasks 9.1_
### Requirement 24: Idempotent, revision-checked, atomic commands
**User Story:** As a professional on a bad connection, I want a retried click to do nothing twice, and a stale screen to be refused, so that my network is never changed by accident.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL treat `operation_id` (1 to 128 characters) as unique for each actor profile.
2. WHEN a command is repeated with the same `operation_id` and the same intent, THE Recourse_Platform SHALL return the stored result with `replayed` true, and SHALL change nothing.
3. IF a command reuses an `operation_id` with a different intent, THEN THE Recourse_Platform SHALL respond 409.
4. THE Recourse_Platform SHALL compute the intent hash from the actor user, actor profile, peer profile, action, operation id and expected revision.
5. IF the stored receipt does not match its recorded hashes, THEN THE Recourse_Platform SHALL respond 409 "needs reconciliation" and SHALL NOT replay it as a new invitation.
6. THE Recourse_Platform SHALL require `expected_revision` to equal the connection's current revision (0 for a new pair), and SHALL respond 409 "connection changed; refresh before deciding" otherwise.
7. WHEN two responses race for the same displayed revision, THE Recourse_Platform SHALL commit one and refuse the other.
8. WHEN reverse requests race between two profiles, THE Recourse_Platform SHALL NOT accept either one implicitly.
9. THE Recourse_Platform SHALL store, in the same transaction as the change, a receipt with an authority snapshot (actor, peer, permission, membership permission hash, verification ids) and a result snapshot, each with a hash.
10. IF any step fails before the receipt commits, THEN THE Recourse_Platform SHALL roll the relationship back.
11. IF the session has an unrelated uncommitted change, THEN THE Recourse_Platform SHALL refuse the command with 409 and SHALL NOT commit that change.
12. THE Recourse_Platform SHALL reject any extra field in a connection request body.
_Traces to old spec: R07.2 (connection commands); steering trust-and-implementation.md ("inbox deduplication", "Execute idempotently"); old tasks 9.1_
### Requirement 25: A connection grants no client access
**User Story:** As a client, I want my lawyer's professional contacts to see nothing of my matter, so that being connected never opens my file.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL store no matter, client, thread or message reference on a connection.
2. WHEN a connection is accepted, THE Recourse_Platform SHALL grant neither profile access to any private client record, intake, document or conversation of the other.
3. THE Recourse_Platform SHALL NOT accept client content in any connection request. The request bodies SHALL allow only the fields of Requirement 24.
4. THE Recourse_Platform SHALL NOT use a connection as an authority in any consent, mandate, send, review or screening check.
5. THE Recourse_Platform SHALL NOT let an accepted peer enumerate the other's intake or clients through discovery or listing.
6. IF a caller is anonymous or is not an owner of the actor profile, THEN THE Recourse_Platform SHALL refuse every connection route.
_Traces to old spec: R07.3, R08 (private records stay private); steering trust-and-implementation.md ("Professional connections do not confer client access"); old tasks 9.2_
### Requirement 26: The Connections screen
**User Story:** As a professional, I want a screen where I see invitations, find peers and respond, so that I can manage my network without confusion.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL show the Connections tab in "Your practice" with the owner's networking profiles, a select to choose one, a name search, the connection list and the peer directory, each paged.
2. THE Recourse_Platform SHALL show each connection with its state, its direction (incoming or outgoing) and the controls the actor may use: Accept and Decline only for the recipient of a pending invitation, and Block when permitted.
3. WHEN the outcome of a command is uncertain, THE Recourse_Platform SHALL repeat it with the original `operation_id` and action, SHALL disable the profile switch, and SHALL NOT offer another action until it resolves.
4. WHEN a command is refused as stale, THE Recourse_Platform SHALL reload the current revision and require a new explicit decision.
5. WHEN the selected profile or search changes, THE Recourse_Platform SHALL ignore late responses for the earlier selection.
6. WHEN a networking profile becomes available later, THE Recourse_Platform SHALL show it after a refresh.
7. THE Recourse_Platform SHALL show the handle beside each name (Requirement 19.4).
8. THE Recourse_Platform SHALL say plainly that a connection shares no client information.
_Traces to old spec: R07.2; steering product.md ("complete user journeys"); old tasks 9.1, 9.2_
### Requirement 27: Owner pause and resume
**User Story:** As an owner, I want to stop my agent taking new requests at once, and start it again later, so that I stay in control without losing my configuration.
#### Acceptance Criteria
1. WHEN an owner with the permission chosen in Open question 2 pauses an agent, THE Recourse_Platform SHALL stop listing it and SHALL refuse new previews, threads and sends to it at once.
2. THE Recourse_Platform SHALL keep the published configuration, the handle and the verification unchanged by a pause.
3. WHEN an owner resumes a paused agent, THE Recourse_Platform SHALL list it again, if it is otherwise listed.
4. THE Recourse_Platform SHALL let the owner pause and resume, and view the profile, while the agent is paused.
5. THE Recourse_Platform SHALL show the paused state to the owner, and SHALL resolve its handle as `unavailable` for everyone else (Requirement 18.4). What a client sees for an unavailable handle in search is Open question 15.
6. IF the agent is suspended, THEN THE Recourse_Platform SHALL refuse the owner's resume.
7. THE Recourse_Platform SHALL record who paused or resumed and when.
_Traces to old spec: R04.4 (pause new public agent intake); R05 and old task 6.5 (agent pause); docs/09 section 4 ("Operate intake … pause work within role") and configuration state `paused`; docs/14 section 6 (suspension and the "isn't available right now" message); old tasks 6.5_
### Requirement 28: Operator suspension and lifting
**User Story:** As an operator, I want to suspend an agent that is misleading people, and as the platform I want only an operator to lift it, so that a suspended agent cannot reopen itself.
#### Acceptance Criteria
1. WHEN an operator suspends a profile or its agent with a reason, THE Recourse_Platform SHALL stop listing it and SHALL refuse new previews, threads, sends and connections for it at once.
2. IF the caller is not an operator, THEN THE Recourse_Platform SHALL respond 404.
3. THE Recourse_Platform SHALL keep the handle with the agent while it is suspended, and the handle SHALL resolve as `unavailable` to outsiders.
4. THE Recourse_Platform SHALL keep the owner's access to read the profile and the reason, and SHALL refuse the owner's edit, publish, pause and resume.
5. WHEN an operator lifts a suspension, THE Recourse_Platform SHALL restore the previous state and SHALL NOT republish or re-verify by itself.
6. THE Recourse_Platform SHALL refuse publication of a configuration while the profile is suspended (Requirement 4.5).
7. THE Recourse_Platform SHALL record the operator, the reason and the time of every suspension and lifting.
8. WHEN an operator ends a verification before its expiry, THE Recourse_Platform SHALL apply Requirement 8.7.
_Traces to old spec: R08.1 (agent suspension); R04.4 (revoked verification); steering trust-and-implementation.md ("Stop pending work when authority is revoked", "Professional policies … enforced in application code"); old tasks 6.5, 9.3_
### Requirement 29: Effects of pause, suspension and revocation on work
**User Story:** As a client with a request already in flight, I want to be told if the agent has been stopped, so that I am not left waiting for an answer that will not come.
#### Acceptance Criteria
1. WHEN an agent is paused, suspended or has no current verification, THE Recourse_Platform SHALL fail any job that has not yet prepared a reply, at its next wake, with a plain reason, and SHALL NOT answer.
2. WHEN an agent is paused, suspended or has no current verification, THE Recourse_Platform SHALL refuse to commit a prepared reply, and SHALL record the refusal.
3. THE Recourse_Platform SHALL show the client a timeline event that the request could not be processed, with the reason in plain words.
4. THE Recourse_Platform SHALL decide whether queued jobs are cancelled at once or fail at their next wake as Open question 4 chooses.
5. THE Recourse_Platform SHALL leave reviews already waiting for a lawyer open, and SHALL NOT release a reply from them while the agent is paused, suspended or unverified.
6. THE Recourse_Platform SHALL NOT delete or alter mandates, threads or messages when an agent is stopped.
7. THE Recourse_Platform SHALL use one shared status check for "may this agent act now", used by the API, the worker's preparation and its commit.
_Traces to old spec: old task 6.5 ("immediate effect on queued work"); R04.4; R08.1; R12 and R22 (the lease and fencing rules are in `durable-runtime`); steering trust-and-implementation.md ("Revalidate authority … before dispatch")_
### Requirement 30: Reporting a profile
**User Story:** As a client or a professional, I want to report an agent that looks like an impersonator or is misleading, so that the platform can act.
#### Acceptance Criteria
1. WHEN a signed-in user calls the report route with an agent id, a reason code and optional text, THE Recourse_Platform SHALL store a report with the reporter, the agent, the reason, the time and state `open`.
2. THE Recourse_Platform SHALL accept a report for any agent the user can see, and SHALL respond with the same answer for an agent that does not exist and one that is not visible.
3. THE Recourse_Platform SHALL NOT attach matter content, facts or documents to a report.
4. THE Recourse_Platform SHALL show "Report this agent" on any agent shown to a person.
5. WHEN an operator views reports, THE Recourse_Platform SHALL list open reports with the agent, handle, reporter and reason, and let the operator suspend the agent, force a rename, block the handle, or close the report with a note.
6. THE Recourse_Platform SHALL NOT tell the reported owner who reported.
7. THE Recourse_Platform SHALL limit reports for each reporter so one person cannot flood the queue.
_Traces to old spec: R08.1 (profile reporting); docs/14 section 10 ("Impersonation reports"); old tasks 9.3_
### Requirement 31: Support-purpose access
**User Story:** As the platform, I want an operator to see a private record only for a stated purpose, for a limited time, and on the record, so that support never becomes browsing.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give an operator no default right to browse private inquiry content.
2. WHEN an operator needs support access, THE Recourse_Platform SHALL require a purpose, a bounded duration, a permission and an audit record before it grants any read.
3. THE Recourse_Platform SHALL end the access at the stated time and SHALL record each read made under it.
4. THE Recourse_Platform SHALL show the affected owner or client that support access happened, or SHALL record why it did not (Open question 8).
5. THE Recourse_Platform SHALL record the support purpose on every operator action under Requirements 20, 28 and 30.
_Traces to old spec: R08.1 (accountable support access); docs/03 section 6 ("Support access requires a purpose, restricted duration, permission and audit record"); steering trust-and-implementation.md ("Private records remain private across users, organisations and agent tools"); old tasks 9.3_
### Requirement 32: Data requests
**User Story:** As a professional, I want to ask for my profile data to be exported, corrected or removed, so that I can use my rights over my own information.
#### Acceptance Criteria
1. WHEN an owner makes a data request for their profile, THE Recourse_Platform SHALL record the request, its type and its time.
2. THE Recourse_Platform SHALL keep a handle that has been active, even after an erasure request, because a handle that has represented a published agent never points to anyone else (docs/14 principle 1).
3. THE Recourse_Platform SHALL decide the request types and the response time as Open question 8 chooses, and SHALL NOT invent a retention period.
_Traces to old spec: R08.1 / old task 9.3 ("data requests"); docs/03 section 6 (retention is a launch decision); docs/14 section 6 ("Deleting an agent")_
### Requirement 33: Practice screens for profile, handle and verification
**User Story:** As an owner, I want to create my agent, choose my handle and see my verification in one place, so that I can reach "published" without guessing.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let a signed-in professional choose "individual", an existing firm or "a new firm" and enter a display name, jurisdictions and practice areas, and create the agent.
2. THE Recourse_Platform SHALL show a handle field under the name, fill it from the name until the person edits it, and claim the chosen handle after the profile is created.
3. WHEN the chosen handle cannot be held, THE Recourse_Platform SHALL keep the created agent and say which handle failed and why, and SHALL send the owner to choose another from the agent's page.
4. THE Recourse_Platform SHALL check the handle format on the device, then check availability 300 ms after the last keystroke, ignore an answer that arrives after a newer one, and cancel requests no longer needed.
5. IF the availability check fails, THEN THE Recourse_Platform SHALL show "Couldn't check right now" and SHALL let the server's answer on saving decide.
6. THE Recourse_Platform SHALL show the handle as a normal input with a fixed `@` prefix, an `aria-describedby` hint and a polite status announcement.
7. THE Recourse_Platform SHALL show on each agent its handle, its handle state, the date a pending handle is held until, and the date a published handle can next change.
8. THE Recourse_Platform SHALL disable "Publish" until the agent has a handle and a current verification, and say why.
9. THE Recourse_Platform SHALL show the verification status of Requirement 9 and the evidence form on the agent's page.
10. THE Recourse_Platform SHALL let the owner pick the languages the profile lists. Today the screen always sends `en`.
11. THE Recourse_Platform SHALL show the pause and suspension state of Requirements 27 and 28.
_Traces to old spec: R04.2; R04.4; R05 (owner journey to publication); steering product.md ("Prefer complete user journeys to disconnected feature panels"); docs/14 section 9; old tasks 6.1_
### Requirement 34: Firm handles
**User Story:** As a firm, I want a handle for the firm itself, so that people can find all of the firm's agents under one name and nobody else can pose as the firm.
#### Acceptance Criteria
1. WHEN a member with the `manage_team` permission calls `PUT /v1/professional/firms/{id}/handle` with `handle` and an optional `expected_revision`, THE Recourse_Platform SHALL claim the handle for the firm.
2. THE Recourse_Platform SHALL apply the format, reserved-word and skeleton rules of Requirements 12 and 13 to a firm handle, and SHALL keep firm handles and agent handles in one namespace, so a skeleton held by a firm cannot be claimed by an agent and the reverse.
3. THE Recourse_Platform SHALL let a firm hold at most one current firm handle, in state `pending` or `active`.
4. WHILE the firm has no Listed agent, THE Recourse_Platform SHALL hold the firm handle as `pending`, and SHALL release it after 30 days as in Requirement 14.9.
5. WHEN one of the firm's agents is published and Listed, or WHEN the firm claims a handle while it already has a Listed agent, THE Recourse_Platform SHALL make the firm handle `active` in the same transaction, and SHALL clear its expiry.
6. WHEN a firm renames an active firm handle, THE Recourse_Platform SHALL allow it at most once every 30 days, make the old handle `previous` in the same transaction, and keep the previous handle resolving to the firm with a moved result.
7. THE Recourse_Platform SHALL NOT give a firm's `previous` handle to any other firm or agent, and SHALL let the same firm take it back.
8. THE Recourse_Platform SHALL return the firm handle, its state, the date a pending firm handle is held until and the date it can next change, with each firm in `GET /v1/professional/firms`.
9. THE Recourse_Platform SHALL refuse a firm handle claim from a member without `manage_team` with 404, and SHALL use the same codes as Requirement 14 (`invalid_format`, `reserved`, `handle_taken`, `revision_conflict`, `rename_too_soon`).
10. THE Recourse_Platform SHALL check a firm handle with `GET /v1/handles/check?handle=&organisation_id=`, counting the firm's own current and previous handles as available.
_Traces to old spec: none in the old R-numbers; docs/14 sections 1, 6 ("Firm handles") and 11; Open question 10 (decided)_
### Requirement 35: Firm prefix protection
**User Story:** As a firm, I want handles that start with my firm's handle to be mine alone, so that nobody can make an agent that looks like one of ours.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL treat a handle as inside a firm's prefix when one of its leading parts, ending just before a hyphen, has the same skeleton as an `active` or `previous` firm handle of that firm. `@hale-okafor-housing` and `@haleokafor-housing` are inside the prefix of `@hale-okafor`; `@hale-okaforhousing` is not.
2. IF a profile that does not belong to the firm claims a handle inside the firm's prefix, THEN THE Recourse_Platform SHALL respond 409 `handle_taken` with the message "Handles that start with @{firm handle}- belong to {firm name}", and the check SHALL return reason `firm_prefix`.
3. THE Recourse_Platform SHALL let any profile of the same firm claim a handle inside the firm's prefix.
4. WHEN a firm handle becomes active, THE Recourse_Platform SHALL leave every handle already held inside its prefix with its holder, because a new collision never takes a handle away (Requirement 13.5).
5. WHEN a firm claim and a prefix claim arrive at the same time, THE Recourse_Platform SHALL serialise them, so that a handle inside an active firm prefix is never granted to an outsider after the firm handle is committed.
6. THE Recourse_Platform SHALL NOT suggest a handle inside another firm's prefix.
_Traces to old spec: none in the old R-numbers; docs/14 section 6 ("Firm handles"), principle 3_
### Requirement 36: Public profile pages
**User Story:** As someone given a handle or a link, I want to see who the agent is without signing up, so that I can decide whether to contact them.
#### Acceptance Criteria
1. WHEN anyone requests `/@{handle}` for an `active` agent handle whose agent is Listed, THE Recourse_Platform SHALL return an HTML page without sign-in that shows the display name, the handle, that it is an AI agent and who it acts for (Requirement 21), whether it is a lawyer or a firm, the Verified badge, jurisdictions, practice areas, languages, the firm's name and handle when it belongs to a firm, the firm's verified domains, and a "Talk to this agent" link into the app.
2. THE Recourse_Platform SHALL show nothing else on a public page: no account identifier, configuration, evidence, reviewer, verification date, connection, matter or count of conversations.
3. WHEN the handle is `previous` and its agent is Listed, THE Recourse_Platform SHALL redirect permanently to `/@{current handle}`.
4. WHEN the handle is a firm handle that is `active` or `previous`, or a verified domain of the firm, THE Recourse_Platform SHALL show the firm's page: the firm name, its firm handle, its verified domains and its Listed agents with their handles. A `previous` firm handle SHALL redirect to the current one.
5. IF the handle is unknown, `released`, `reserved` or `pending`, or its agent is not Listed, or its firm has no Listed agent, THEN THE Recourse_Platform SHALL return 404 with one page that says "This agent isn't available", identical for each of these cases.
6. THE Recourse_Platform SHALL give each page a title, a description, a canonical link and Open Graph and Twitter card metadata built from the same fields, with every value escaped.
7. THE Recourse_Platform SHALL send public pages with a content security policy that allows no script, and SHALL mark them `noindex` unless the `public_profiles_indexable` setting is on (Open question 16).
8. THE Recourse_Platform SHALL limit public page requests from one address to 120 a minute in each process, and SHALL respond 429 above it.
9. WHEN a person opens the app from "Talk to this agent" (`/?agent=@{handle}`), THE Recourse_Platform SHALL sign them in if needed and then open Find a lawyer searching for that handle.
10. THE Recourse_Platform SHALL make the copy button on the agent's page copy the public profile link.
_Traces to old spec: none in the old R-numbers; docs/14 sections 9 ("Copying") and 11; R04.2 (what a profile shows); steering trust-and-implementation.md (private records stay private)_
### Requirement 37: Domain-verified handles
**User Story:** As a firm, I want to show that I control my website's domain, so that people can tell my agents from impostors at a glance.
#### Acceptance Criteria
1. WHEN a member with `manage_team` adds a domain with `POST /v1/professional/firms/{id}/domains`, THE Recourse_Platform SHALL normalise it (trim, lower-case, remove one trailing dot, convert to its ASCII form), refuse an IP address, a single label, a label longer than 63 characters or a name longer than 253 characters with 422 `invalid_domain`, and store it as `pending` with a random token.
2. THE Recourse_Platform SHALL tell the member to publish a DNS TXT record named `_recourse.{domain}` with the value `recourse-domain={token}`.
3. WHEN a member calls `POST /v1/professional/firms/{id}/domains/{domain_id}/check`, THE Recourse_Platform SHALL look up that TXT record with a 5-second limit, and SHALL mark the domain `verified` when one value equals the expected text exactly.
4. IF the lookup finds no matching value, THEN THE Recourse_Platform SHALL keep the domain `pending` and say what it found, in plain words, without failing the request.
5. THE Recourse_Platform SHALL let one domain be `verified` for at most one firm at a time, enforced by a unique index, and SHALL respond 409 `domain_taken` to a second firm.
6. THE Recourse_Platform SHALL let a firm hold at most three domains that are not removed, and SHALL respond 429 `limit_reached` for a fourth.
7. THE Recourse_Platform SHALL recheck each verified domain at least every 7 days from the worker's reconcile pass, and after three failed checks in a row, a day apart, SHALL mark it `lapsed` and stop showing it.
8. WHEN a member removes a domain, THE Recourse_Platform SHALL mark it `removed` and stop showing it at once.
9. THE Recourse_Platform SHALL show a firm's verified domains beside its agents' handles in the Registry, lawyer matches, the consent screen and public pages, as the domain text, and SHALL NOT show them as the Verified badge.
10. WHEN a person searches for `@{domain}` or opens `/@{domain}`, THE Recourse_Platform SHALL treat it as the firm while the domain is verified, and as unknown otherwise.
11. THE Recourse_Platform SHALL limit domain checks to 10 a minute for each firm.
_Traces to old spec: none in the old R-numbers; docs/14 section 11 ("Domain-verified handles"), Bluesky's domain handle model (docs/14 section 15)_
### Requirement 38: Unicode handles stay post-P0
**User Story:** As the owner, I want Unicode handles held back until multilingual support exists, so that look-alike attacks across scripts cannot slip in early.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep refusing every handle outside the form in Requirement 12.1, including Unicode, on every write path.
2. THE roadmap SHALL hold Unicode handles with the deferred languages item (roadmap Requirement 20.4, French, Portuguese and Spanish), and they SHALL need full UTS #39 restriction levels and mixed-script checks before any task is scheduled.
_Traces to old spec: none in the old R-numbers; docs/14 sections 3 and 11_
## Open questions
Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.
1. **Editing a profile, and verification after a change.** Requirement 3 needs an update route. Options: (a) any change to name, jurisdictions or practice areas ends the current verification until an operator confirms again; (b) a change to the name ends it, a change of scope does not; (c) the owner may change everything and the operator is told. Today: no update route exists. A profile's name, jurisdictions, practice areas and languages are set once, at creation, and `_require_verified_identity` forces every published configuration to stay inside them. To widen scope an owner must create a new profile.
2. **Where pause and suspension are stored, and who may pause.** Requirements 27 and 28 need a state that the owner can still see and, for a pause, undo. Options: (a) `agent_identities.status` (`paused`, `suspended`), which most worker and API checks already read; (b) `lawyer_profiles.publication_state` (`suspended`, and a new `paused`); (c) both, with the profile as the owner's view and the agent status as the worker's. For who pauses: (a) any owner with `publish`; (b) any owner with `edit`; (c) the unused `intake` permission, which docs/09 calls "Operate intake". Today: nothing writes either column. `authority.can_act_for_agent` returns false for any agent whose status is not `active`. Option (a) for storage would therefore lock the owner out of the profile, the pause control and the resume control. The comment in `professional.py` lists `suspended` for the profile only, and the config model lists `paused` and `suspended` for configurations. This spec owns the question for agents; `identity-and-organisations` Open question 5 now covers organisations and accounts only. `professional-agent-builder` sets no pause (its Open question 3 covers narrowing only).
3. **Revocation, re-deciding, and the review step.** Requirements 6.8 and 8.7 need a way to end a verification and keep the history. Options: (a) keep today's re-decision of the same record and add a history table; (b) allow a decision only on a `pending` record and add `POST /v1/verifications/{id}/revoke` that sets `revoked`, with a reason; (c) a new record of state `revoked` that overrides older ones. For "pause new intake pending review", also decide whether a lapse opens a review task for an operator. Today: `decide_verification` loads the record by id and overwrites its state, reviewer, date and expiry whatever the old state was, so an operator can flip `rejected` to `verified` or `verified` to `rejected`, and the earlier decision is lost. The states `expired` and `revoked` are in a model comment and are never written. A new `rejected` record does not cancel an older current `verified` one (Requirement 7.6). No review task exists.
4. **Queued work when an agent stops.** Requirement 29.4 needs a rule. This is the one rule for queued work: `consent-and-agent-network` Open question 2 (a revoked mandate) and `professional-agent-runtime` Open question 12 (reviews on a stopped agent) take its answer and do not decide it separately. Options: (a) keep today's rule, where a queued job fails at its next wake; (b) cancel the agent's queued jobs and release their budget in the same transaction as the pause or suspension; (c) let the owner choose when pausing, and use (b) for a suspension. Today: `prepare_request` fails a job when verification is not current, and `validate_prepared` and `message_budget` refuse when agent status is not `active`. A send to a lapsed agent is still accepted with 202 and the job fails later. The client sees a failed-request event after the wake.
5. **Operator tooling.** Requirement 10 needs a queue. Options: (a) an operator page in the app; (b) read-only operator endpoints plus scripts; (c) keep the decision route only. Today: only the decision route exists. There is no way to list pending verifications, so an operator needs the record id from the database. The app has no operator screen.
6. **What evidence is, and how long a verification lasts.** Options: (a) keep one free-text reference and a fixed `bar_membership` type; (b) a controlled list of check types per jurisdiction, with an optional file in private storage; (c) an external register check. For expiry: (a) require an end date on every approval; (b) keep it optional. Today: the app always sends `check_type: bar_membership` and the text the owner typed. The reference is stored and never read. A decision without `expires_at` never ends.
7. **Reports.** Requirement 30 needs a scope. Options: (a) reports against agents only; (b) reports against agents and handles; (c) also reports against clients. Also decide who may report (any signed-in user, or only users who have contacted the agent) and the rate limit. Today: no report model, route or screen exists.
8. **Support access and data requests.** Requirements 31 and 32 need a design and an owner. They are owned here (decided in the roadmap's conflict resolution; `operations` Requirement 32.5 agrees). Options: (a) specify and build them here now; (c) defer both until the retention policy of `operations` Requirement 29 exists. Retention periods are not decided here: this spec follows `operations` Requirement 29. Today: there is no support-access mechanism, no operator audit table and no data-request code. Operators have no content-browsing route. `docs/03` says retention is a launch decision. Also decide whether the client or owner is told of a support read.
9. **Handle operations and audit.** Requirement 20 needs an audit record. The audit record is `operations` Requirement 32 and task 15.1, one generic table (that spec's Open question 10), and handle changes write to it; no handle-only table. Still open here: decide the reserved list for the first launch countries (docs/14 question 4) and whether the reserved and offensive lists move into data. Today: no audit entry is written for any handle change. Reserved words are a constant in `handles.py`. The `reserved` row state is allowed by the database and never written. No operator action on handles exists.
10. **Phase 2 of handles.** Decided by the owner on 2026-11-14: build firm handles, prefix protection, public `/@handle` pages and DNS-verified domains now (Requirements 34 to 37). Unicode handles stay post-P0 (Requirement 38). Domains are verified by DNS TXT record only; a `.well-known` file can be added later. Domains belong to firms only; a lawyer working alone can create a one-person firm.
11. **Which spec owns suspension, reports and support access.** Decided (roadmap conflicts C1 and C2): this spec owns agent pause and suspension, profile reports, support-purpose access and data requests, because they change the profile, handle and registry. `operations` keeps the operator action record (its Requirement 32); `professional-agent-runtime` owns the effect on work (its Requirement 32); `professional-agent-builder` owns narrowing a policy version only. Nothing is built.
12. **Agent `verification_state`.** `agent_identities.verification_state` is set to `unverified` at creation and never updated. Options: (a) drive it from verification decisions; (b) remove it and read the profile; (c) leave it. This spec owns the question; `identity-and-organisations` Open question 9 points here. The profile's verification records are the source of truth today.
13. **Controlled lists for jurisdictions and practice areas.** Options: (a) free text as today; (b) a controlled list shared with matters and the registry; (c) free text with suggestions. Today: both are comma-separated free text, and an entry that contains a comma is stored as two. The matcher compares words, so "Lagos" and "Lagos State" only match by shared words.
14. **Connections beyond the old spec.** Options: (a) keep request, accept, decline and block; (b) add unblock, withdraw an invitation and disconnect. Today: a block is permanent, an invitation cannot be withdrawn, and an accepted connection has no use inside the product apart from being listed.
15. **What a client sees for an unavailable handle.** `docs/14` section 6 wants "This agent isn't available right now" so a person who was given the handle is not left guessing. `consent-and-agent-network` Requirement 4.4 says an unknown, released, reserved, draft or unlisted handle must look the same in search. Options: (a) search stays silent and only `GET /v1/handles/{handle}` says `unavailable`; (b) search shows the message for a handle that was once active and is now unlisted, and stays silent otherwise. Today: the app never calls the resolve route, and search returns an empty list, so the message is never shown.
16. **Search engines and public pages.** Options: (a) public pages stay `noindex`, so they are reachable by link only; (b) they can be indexed, so people find lawyers from search engines; (c) each owner chooses. Today: the `public_profiles_indexable` setting is off, so every page is `noindex`.
