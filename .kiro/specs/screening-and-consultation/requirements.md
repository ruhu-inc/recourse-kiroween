# Requirements Document
## Introduction
This feature covers the two controls that sit between a client's request and a lawyer's help: conflict screening with the client's separate consent, and the consultation workflow that follows. It is the gate every firm-side agent and reviewer passes before they see the client's facts, and the last steps of the client's journey.
The path has six stages:
1. **Screen.** The client approves a minimal package (party names and roles, nothing else) for one recipient and one matter. A human screener at that recipient clears it, finds a conflict, asks for more information, or lets it lapse.
2. **Consent.** The client gives separate substantive consent for what the recipient may then see. Screening consent is never reused for it.
3. **Gate.** From then on, one rule decides every substantive read and reply: a current cleared screening and a separate client consent, both for the same matter and recipient. Other specs call this rule. This feature owns it.
4. **Prepare and approve.** The client's agent prepares a consultation brief privately. The client approves the exact recipient and package.
5. **Deliver and decide.** The approved package is delivered once. The assigned professional accepts, declines or asks for information.
6. **Close.** The client sees a truthful final status. An accepted consultation request is not a booking and not an engagement.
The users are:
- The **client**, who owns the matter and approves each package.
- The **screener**: a person who holds `conflict_screen` for the recipient agent (the agent's individual owner, or a firm member with that permission).
- The **assigned professional**, who decides a consultation request.
- The client's **Personal_Agent** and the recipient **Professional_Agent**, which prepare and carry work but approve nothing.
The feature starts when a client asks to share party names with a recipient for screening. It ends when the client has seen the terminal status of a consultation request, or has withdrawn.
This feature hands off to other specs. It references them and does not specify them:
- `consent-and-agent-network`: choosing recipients, the disclosure preview, the mandate, typed message send and the immutable direct-chat entry grant. This feature owns the separate post-Clearance Substantive consent and reads the entry grant without enlarging it.
- `professional-agent-runtime`: how a published request is decided, reviewed and released. That spec calls the exact Gate (its Requirement 14) and applies the held-request outcome. This feature owns the Gate decision and the sender-side quarantine.
- `durable-runtime`: tasks, the outbox and its dispatcher, leases and fencing. The consultation delivery uses the outbox rules in its Requirement 13.
- `identity-and-organisations`: firms, memberships and the `conflict_screen` permission. This feature only checks the permission.
- `professional-presence`: verification, publication and agent status. A recipient that is not verified or not active cannot be screened or consulted.
- `matters-and-memory`: matters, facts and corrections. A correction invalidates a consultation package approval. This feature owns what the package does when that happens.
- `private-documents`: files and excerpts. No path shares a file today. This feature specifies the screening and consent side of a future path (Requirement 22).
- `legal-research`: categories, `legal-assessment-2` and source rules. The contract-to-opinion review (Requirement 21) uses them.
- `roadmap`: the acceptance gates. Scenarios B09 to B12 and A16, and the recorded journey, belong there. This feature supplies the steps (Requirement 24).
- `operations`: capability reports, retention classes and alerts for the tables named here.
Legal agents (R29 to R38) are post-P0. They do not appear in this feature.
Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust and product rules, the requirement states the rule and the gap is listed there. Requirements 1 to 13 describe code that exists. Requirements 14 to 24 describe work that is mostly not built.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Client**: A signed-in person who owns a matter.
- **Matter**: The client's inquiry (`inquiries`). It has a topic and a jurisdiction.
- **Recipient**: A Professional_Agent of type `lawyer` or `firm` that is published and currently verified.
- **Screener**: A signed-in person who holds the permission `conflict_screen` for a Recipient.
- **Screening**: A `conflict_screenings` row. It binds one Recipient, one Matter and one Package. It has a state and a revision.
- **Package** (screening package): The party names and roles the client approved for screening, plus the matter's topic as the purpose. It is stored in `conflict_screenings.package`. It holds no narrative, no document, no fact and no contract text.
- **Package hash**: The SHA-256 of the canonical JSON of the matter id, the Recipient id, the purpose and the sorted parties.
- **Screening consent**: A `screening_consents` row. It records the client's approval of one Package for screening only. Its purpose is always `conflict_screening_only`.
- **Clearance**: A Screening in state `cleared`. It has an expiry. It is not an engagement and not a guarantee of no conflict.
- **Substantive consent**: A separate client grant recorded after Clearance. It binds the exact Matter, Recipient, purpose, permitted fields, fact keys, file and excerpt ids, package hash, package revision and expiry. It is not the Screening consent, a mandate preview, a general mandate, a package approval or a review approval.
- **Attempted access**: One proposed protected read, model call, reply, delivery or export, with the exact Recipient, Matter, purpose, fields, fact keys, file and excerpt ids, package hash and revision.
- **Substantive access**: The result of the authoritative gate for one Attempted access. It is allowed only WHEN a current Clearance covers the intake scope and a current Substantive consent covers every element of that exact Attempted access.
- **Gate**: The rule that a substantive read, reply or delivery needs Substantive access.
- **Gate-opening transition**: A committed state change that changes the Gate result for an exact Attempted access from closed to open, including a Clearance, fresh Substantive consent, restored `conflict_screen` permission or restored active Recipient status.
- **Held-release intent**: An opaque, idempotent instruction to release one valid Held request under the Held request's original stable identity.
- **Held-request reconciliation**: A bounded recurring check of non-terminal Held requests that emits a Held-release intent when the exact Gate is open.
- **Substantive scope**: A reply scope in `legal_advice`, `legal_opinion` or `document_review`.
- **Held request**: A request that carries client facts to a Recipient that lacks Substantive access.
- **Consultation request**: The client's request to a Recipient for a consultation, carrying a Consultation package.
- **Consultation brief**: The private preparation of the matter's current facts, open questions and proposed contact method. It is held by the client's side until the client approves a Consultation package.
- **Consultation package**: The exact brief, recipient, fields, purpose and revision the client approved for delivery. It has a package hash.
- **Consultation decision**: The assigned professional's `accept`, `decline` or `request_information`.
- **Terminal status**: The last status the client sees for a Consultation request.
- **Manual export**: An approved package that a person exports from the platform to take outside it.
## Requirements
### Requirement 1: Screening is a separate gate
**User Story:** As a client and as a firm, I want a firm to receive my confidential material only after a person at the firm has checked for a conflict and I have consented, so that nobody is exposed to a conflicted firm.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL treat conflict screening as an access control that is separate from consent, from engagement and from review approval.
2. THE Recourse_Platform SHALL NOT treat a missing screening, a missing screener, a missing response, an empty search result or a detected non-match as a Clearance.
3. THE Recourse_Platform SHALL NOT infer engagement, representation or a consultation from a Screening, a Clearance or a Substantive access result.
4. THE Recourse_Platform SHALL let personal private analysis and public service information proceed without a Screening, because neither sends the client's facts to a Recipient.
5. THE Recourse_Platform SHALL keep the screening and consent decisions in application code. A model output, a confidence score, a timeout or a peer-supplied flag SHALL NOT clear a Screening or grant consent.
6. THE Recourse_Platform SHALL apply the Gate by recipient and by matter. A Clearance for one Recipient or one Matter SHALL NOT open the Gate for another.
_Traces to old spec: R24.1 (no match, missing capability or silence grants no intake), R24.5 (screening implies no engagement); steering trust-and-implementation.md ("Gate substantive professional access on human screening plus separate client consent"); docs/11 section 3; old tasks 8.10_
### Requirement 2: The minimal screening package
**User Story:** As a client, I want to see exactly which names go to the firm for screening and nothing else, so that screening does not become disclosure.
#### Acceptance Criteria
1. WHEN a client calls `POST /v1/inquiries/{matter_id}/conflict-screenings/preview` with a Recipient and parties, THE Recourse_Platform SHALL return the Recipient, the shared package, the package hash, the list of excluded items and a note, and SHALL persist nothing and send nothing.
2. THE Recourse_Platform SHALL accept between 1 and 20 parties. Each party SHALL have a role of `client`, `counterparty` or `related_entity` and a name of 1 to 200 characters after trimming and collapsing whitespace.
3. THE Recourse_Platform SHALL take the purpose from the matter's topic, cut to 128 characters, and SHALL NOT accept it from the request.
4. THE Recourse_Platform SHALL sort the parties by role and name and drop duplicates, so the hash does not depend on the order or repetition of the request.
5. THE Recourse_Platform SHALL state in the preview that the narrative, documents, facts and contract text are excluded.
6. THE Recourse_Platform SHALL describe the Recipient by agent id, display name, accountable owner and agent type.
7. IF the matter is not the caller's, THEN THE Recourse_Platform SHALL respond 404.
8. IF the Recipient is not a published, currently verified `lawyer` or `firm` agent, or a party is invalid, THEN THE Recourse_Platform SHALL respond 422 `screening_input`.
9. IF the request body is not valid, THEN THE Recourse_Platform SHALL respond 422 `invalid_request` and SHALL NOT echo the submitted names.
_Traces to old spec: R24.2 (minimal screening disclosure), R24.3 (nothing substantive in the package); docs/11 section 3 ("minimal party-package"); old tasks 8.10_
### Requirement 3: The client's approval of the screening package
**User Story:** As a client, I want my approval to cover exactly the previewed package for the named recipient, so that screening consent cannot be stretched.
#### Acceptance Criteria
1. WHEN a client calls `POST /v1/inquiries/{matter_id}/conflict-screenings` with the previewed package hash and a `client_request_id`, THE Recourse_Platform SHALL rebuild the package under the matter lock and compare its hash.
2. IF the hashes differ, THEN THE Recourse_Platform SHALL respond 409 `screening_stale` and create nothing.
3. WHEN the hashes match, THE Recourse_Platform SHALL create a Screening in state `requested`, a Screening consent for that package and Recipient, and an append-only event, in one transaction, and respond 201.
4. THE Recourse_Platform SHALL record a Screening consent whose purpose is `conflict_screening_only`, and SHALL NOT use it for any other disclosure.
5. WHEN the same client repeats a `client_request_id` for the same package, Recipient and matter, THE Recourse_Platform SHALL return the existing Screening with `replayed` true and respond 200.
6. IF a `client_request_id` was used for a different package, Recipient or matter, THEN THE Recourse_Platform SHALL respond 409 `screening_conflict`.
7. WHEN an unexpired Screening with the same package already exists for the matter and Recipient in state `requested`, `in_review`, `needs_information` or `cleared`, THE Recourse_Platform SHALL return it and SHALL NOT create a second one.
8. THE Recourse_Platform SHALL enforce Screening uniqueness for each `(Matter, Recipient, Package hash)` among open and cleared records, including concurrent requests.
9. THE Recourse_Platform SHALL give a pending Screening a lifetime of 14 days from the request.
10. THE Recourse_Platform SHALL NOT create a mandate, a thread, a message or a consultation request when a client approves a screening package.
_Traces to old spec: R24.2 (named-recipient consent for the minimal disclosure), R06.1 and R06.2 (exact package approval, renewed on change, applied to screening), R06.3 (retry reuses the action identity); docs/11 section 3 ("Users see two distinct steps"); old tasks 8.10, 8.1 (the package part for screening)_
### Requirement 4: Screening states and transitions
**User Story:** As a firm and as a client, I want the screening state machine to be small and closed, so that no path reaches a Clearance by accident.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL use the states `not_started`, `requested`, `in_review`, `cleared`, `conflict`, `needs_information`, `expired` and `withdrawn`.
2. THE Recourse_Platform SHALL allow only these moves: `not_started` to `requested`; `requested` to `in_review`, `withdrawn` or `expired`; `in_review` to `cleared`, `conflict`, `needs_information`, `withdrawn` or `expired`; `needs_information` to `withdrawn` or `expired`; `cleared` to `conflict`, `expired` or `withdrawn`.
3. THE Recourse_Platform SHALL treat `conflict`, `expired` and `withdrawn` as terminal.
4. THE Recourse_Platform SHALL raise the Screening's revision by one on each move and write one append-only event with the actor, actor kind, reason code, resulting revision and an intent hash.
5. THE Recourse_Platform SHALL refuse a move to `cleared` unless the actor is a human Screener, in both application code and a database check (`ck_screening_cleared_by_human`).
6. THE Recourse_Platform SHALL allow at most one open Screening for a matter, Recipient and package hash, by a partial unique index.
7. THE Recourse_Platform SHALL keep party names only in the Screening's package. Events, errors, logs and URLs SHALL carry codes and ids.
8. IF a move is not allowed, THEN THE Recourse_Platform SHALL respond 409 `screening_state`.
_Traces to old spec: R24.1 (screening states, party-package revisions, human decisions); docs/11 section 3 (state table; the code uses its own state names, see `design.md` "Differences from the old spec"); old tasks 8.10_
### Requirement 5: Who screens and how they decide
**User Story:** As a firm, I want only people I designate to decide a screening, and every decision to be exact and repeatable, so that a clearance is a recorded human act.
#### Acceptance Criteria
1. WHEN a user calls `POST /v1/conflict-screenings/{id}/decisions`, THE Recourse_Platform SHALL accept the decision only from a user who may act for the Recipient with the permission `conflict_screen`.
2. IF the user is not such a Screener or the Screening does not exist, THEN THE Recourse_Platform SHALL respond 404 with the same body for both.
3. THE Recourse_Platform SHALL accept the decisions `start_review`, `clear`, `conflict` and `needs_information`.
4. THE Recourse_Platform SHALL require a reason code for each decision: `no_conflict_found` for `clear`; `conflict_identified` or `cannot_act` for `conflict`; `need_party_identifiers`, `need_entity_relationships` or `need_role_clarification` for `needs_information`; none for `start_review`.
5. WHEN a Screener clears a Screening, THE Recourse_Platform SHALL require a validity of 1 to 180 days (30 when omitted) and SHALL set the Screening's expiry from database time plus that validity.
6. THE Recourse_Platform SHALL require an `operation_id` and an `expected_revision` on every decision. A repeat of the same operation with the same content SHALL return the stored result. A reuse of the id with other content SHALL respond 409 `screening_conflict`. A stale revision SHALL respond 409 `screening_conflict`.
7. THE Recourse_Platform SHALL let a Screener revoke a Clearance the firm gave by recording `conflict` on a `cleared` Screening.
8. THE Recourse_Platform SHALL use automatic matching, if it exists, only to flag a concern to the Screener. It SHALL NOT record any decision.
9. THE Recourse_Platform SHALL NOT let a timeout, a sweeper, the Personal_Agent or the Professional_Agent record `cleared`.
10. THE Recourse_Platform SHALL record the Screener's identity, the decision time and the reason code on the Screening.
_Traces to old spec: R24.1 (human decisions), R24.5 (automatic matches only flag; authorised humans decide); steering trust-and-implementation.md ("No timeout, confidence score or model instruction can approve"); docs/11 section 3 ("Only an authorised screener may record an intake grant"); old tasks 8.10_
### Requirement 6: The screener's inbox and package access
**User Story:** As a screener, I want to see the screenings addressed to my firm and read each package, and nobody else to, so that confidential names stay with the people who check them.
#### Acceptance Criteria
1. WHEN a user calls `GET /v1/conflict-screenings/inbox`, THE Recourse_Platform SHALL list the open Screenings (`requested`, `in_review`, `needs_information`, unexpired) addressed to Recipients the user may screen for, oldest first, at most 100.
2. THE Recourse_Platform SHALL list in the inbox each Screening's id, Recipient id, state, revision, party count, request time and expiry, and SHALL NOT list a party name.
3. WHEN a Screener calls `GET /v1/conflict-screenings/{id}`, THE Recourse_Platform SHALL return the package, the package hash, the state, the effective state and the revision.
4. IF the caller does not hold `conflict_screen` for the Screening's Recipient or the Screening does not exist, THEN THE Recourse_Platform SHALL respond 404 with the same body and SHALL NOT reveal which condition applies.
5. THE Recourse_Platform SHALL NOT show a Screening to another firm, to a professional connection or to another client.
6. THE Recourse_Platform SHALL record each Screener read of a package in an audit record that carries ids and not names.
7. WHEN a Screening is requested, THE Recourse_Platform SHALL create the safe in-app notification specified by `operations` Requirement 35 for the Screener side. The notice SHALL carry no party name and no matter detail.
8. THE Recourse_Platform SHALL show the Screener the Screening's expiry and the package revision it is deciding on.
_Traces to old spec: R24.2 (restricted screener access); docs/11 section 3 ("Minimal packages and screening-role access are separately auditable"; "Notifications reveal only safe progress"); old tasks 8.4 (the screener's inbox), 8.10_
### Requirement 7: What the client sees
**User Story:** As a client, I want a plain status for my screening that never reveals other clients, so that I know where I stand without learning what I should not.
#### Acceptance Criteria
1. WHEN a client calls `GET /v1/conflict-screenings/{id}` or `GET /v1/inquiries/{matter_id}/conflict-screenings` for their own Screenings, THE Recourse_Platform SHALL return the id, matter, Recipient, status, revision, expiry, the package hash and, for `needs_information`, the reason code.
2. THE Recourse_Platform SHALL report a Screening in state `conflict` to the client as `unavailable`.
3. THE Recourse_Platform SHALL NOT tell the client which other client, matter or party caused a conflict, nor the reason code of a conflict.
4. THE Recourse_Platform SHALL report a lapsed Screening as `expired` from the moment its expiry passes, whatever state is stored.
5. THE Recourse_Platform SHALL show the client, in the app, the screening status for each chosen Recipient, what the client has approved to share, and a withdraw control.
6. THE Recourse_Platform SHALL NOT describe a Clearance as engagement, acceptance or a guarantee of no conflict.
7. THE Recourse_Platform SHALL keep party names out of URLs, logs, error bodies, event rows and notifications.
8. WHEN a Screening, Clearance or consent is invalidated for any recipient-side reason, THE Recourse_Platform SHALL show the client the fixed neutral label `Access needs fresh screening or consent` and SHALL NOT reveal another client's identity, matter, party, conflict detail or even an anonymized reference to another client.
_Traces to old spec: R24.4 (neutral status does not reveal other clients or conflict reasons), R24.5 (screening does not imply engagement); docs/11 section 3 (`declined` returns a neutral status); old tasks 8.10_
### Requirement 8: Expiry, withdrawal and revocation
**User Story:** As a client and as a firm, I want a clearance to stop working the moment it expires or is withdrawn, so that old authority never opens a door.
#### Acceptance Criteria
1. WHEN a Screening's expiry passes, THE Recourse_Platform SHALL treat it as expired at once, on every check, by comparing the expiry with database time, whatever the stored state.
2. THE Recourse_Platform SHALL persist lapsed Screenings as `expired` by a recurring sweep that can write `expired` and nothing else.
3. WHEN a client calls `POST /v1/conflict-screenings/{id}/withdraw`, THE Recourse_Platform SHALL move the Screening to `withdrawn` and revoke its Screening consent, including a `cleared` Screening, at once.
4. WHEN a Screener records `conflict` or `needs_information`, THE Recourse_Platform SHALL revoke the Screening consent.
5. WHEN a Screening expires, is withdrawn or becomes `conflict`, THE Recourse_Platform SHALL stop pending substantive access and pending delivery for that matter and Recipient, and SHALL report in-flight delivery honestly.
6. THE Recourse_Platform SHALL keep client withdrawal available when no mandate is active.
7. THE Recourse_Platform SHALL treat a revoked Screening consent as closing the Gate, even when the Screening row is still `cleared`.
8. THE Recourse_Platform SHALL treat a Recipient that is no longer an active agent as closing the Gate.
9. IF the client withdraws a Screening that is not the caller's, THEN THE Recourse_Platform SHALL respond 404.
10. WHEN a prior Screening or Substantive consent was withdrawn, revoked or expired, THE Recourse_Platform SHALL let the client start a fresh Screening and, after a fresh Clearance, create a fresh Substantive consent. The fresh records SHALL NOT reactivate or reuse the prior grants.
_Traces to old spec: R24.4 (expiry and revocation invalidate screening grants and pending access and delivery); docs/11 section 3 (`expired` / `revoked`); old tasks 8.10, 8.2 (withdrawal for future access)_
### Requirement 9: Re-screen on change
**User Story:** As a firm, I want any change that could alter the conflict answer to need a new decision, so that a clearance covers only what was checked.
#### Acceptance Criteria
1. WHEN a client requests screening for a changed package (parties or roles) for the same matter and Recipient, THE Recourse_Platform SHALL withdraw the earlier open Screening with reason `superseded_by_change`, revoke its Screening consent, and start a new one.
2. WHEN the matter's topic changes after a Clearance, THE Recourse_Platform SHALL treat the Clearance as not covering the matter until the client approves and the Screener decides again.
3. WHEN the Recipient changes, THE Recourse_Platform SHALL require a new Screening, because a Screening binds one Recipient.
4. WHEN the Screener who cleared a Screening no longer holds `conflict_screen` for the Recipient, THE Recourse_Platform SHALL treat the Clearance as not current.
5. WHEN a Clearance is invalidated, THE Recourse_Platform SHALL invalidate pending substantive access and pending disclosures that relied on it, and SHALL show the client a neutral status.
6. THE Recourse_Platform SHALL NOT assume a changed name is immaterial. Only a Screener SHALL confirm a spelling correction as a new decision.
7. WHEN a Screening is in `needs_information`, THE Recourse_Platform SHALL let the client answer by approving a new package, and that SHALL supersede the earlier Screening.
_Traces to old spec: R24.4 (party, recipient, scope and reviewer-authority changes invalidate grants and pending access); docs/11 section 3 ("Changes to parties, relevant entity relationships, recipient firm, scope, screener authority or expiry invalidate the decision"); old tasks 8.10; B12_
### Requirement 10: Pre-screen holds
**User Story:** As a client, I want anything I send before screening to stay with me, so that a firm that may be conflicted never reads it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep detailed text, facts, files and substantive package content that arrive through a direct professional entry or a peer entry in client-side or sender-principal owner-scoped quarantine until the Gate authorises the exact attempted access.
2. BEFORE the Gate opens, THE Recourse_Platform SHALL store no confidential fact, file, narrative or substantive package content in a Recipient-owned message, inbox, index, model context, routine staff view or other Recipient surface.
3. BEFORE the Gate opens, THE Recourse_Platform MAY place only an opaque held-reference identifier and a content-free status in a Recipient queue, and SHALL keep the referenced payload under the client's principal.
4. THE Recourse_Platform SHALL NOT copy held narrative into a screening notice or into the screening package.
5. WHEN held material exists, THE Recourse_Platform SHALL tell the client in the app that a screening and exact consent are pending.
6. THE Recourse_Platform SHALL ask only minimal party questions before the Gate opens.
7. THE Recourse_Platform SHALL keep a file the client uploaded before screening owner-scoped, whatever its sharing state (see Requirement 22 and `private-documents` Requirement 28.7).
8. WHEN the Gate opens, THE Recourse_Platform SHALL expose or copy only the subset covered by the current Clearance and exact Substantive consent, and SHALL leave every unconsented field, fact, file and excerpt in owner-scoped quarantine.
_Traces to old spec: R24.3 (early substantive text and uploads stay owner-scoped and excluded from firm models, indexes and routine staff); docs/09 section 7 step 3; docs/11 section 3 ("Unexpected detailed text or uploads … held in owner-scoped quarantine"); old tasks 8.10; B09_
### Requirement 11: Separate substantive client consent
**User Story:** As a client, I want to consent separately to what a cleared firm may see, so that agreeing to a conflict check never opens my case.
#### Acceptance Criteria
1. AFTER a current Clearance exists, THE Recourse_Platform SHALL require the client to create a separate Substantive consent that names the exact Matter and Recipient and binds the permitted purpose, fields, fact keys, file and excerpt ids, package hash, package revision and expiry.
2. THE Recourse_Platform SHALL NOT accept a Screening consent, a mandate preview, a general mandate, a final-package approval, a review approval or a policy publication as Substantive consent.
3. THE Recourse_Platform SHALL keep Substantive consent revocable by the client at any time, without revoking or needing the Screening.
4. THE Recourse_Platform SHALL NOT reuse earlier consent for a new purpose, field, fact key, file, excerpt, package hash, package revision, Recipient or Matter.
5. THE Recourse_Platform SHALL read Substantive consent from live state on every Gate check and SHALL require its expiry to be in the future by database time.
6. THE Recourse_Platform SHALL NOT treat a Clearance as Substantive consent.
7. WHEN the client revokes or lets expire the Substantive consent, THE Recourse_Platform SHALL close the Gate immediately for every attempted access that depended on it, even if the Clearance is current.
8. WHEN the client creates a fresh consent after revocation or expiry, THE Recourse_Platform SHALL give the consent a new id, revision and hash and SHALL require every later access to bind the fresh record.
_Traces to old spec: R24.2 (substantive disclosure needs separate package consent), R13.3 (new sensitive information needs specific approval), R16.8 as used by `professional-agent-runtime` (consent and review are separate grants); steering trust-and-implementation.md ("Policy publication, client disclosure consent and exact-response review are separate grants"); docs/11 section 3 ("approve the specific substantive package"); old tasks 8.10_
### Requirement 12: The substantive-access gate
**User Story:** As a firm and as a client, I want one rule to decide every substantive read and reply, so that no code path can skip it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL expose one authoritative Gate operation that receives the Attempted access and returns `allowed`, `screening_ok`, `consent_ok`, the matched Screening and consent revisions, and reason codes.
2. THE Recourse_Platform SHALL set `allowed` only WHEN `screening_ok` and `consent_ok` are both true and both records cover every element of the Attempted access. Either alone SHALL NOT suffice.
3. THE Recourse_Platform SHALL set `screening_ok` only WHEN the most recent Screening for the Matter, Recipient and Package hash is `cleared`, has a human Screener's decision, has an expiry in the future by database time, has a Screening consent that is not revoked, covers the attempted intake scope, and its Recipient is an active agent.
4. THE Recourse_Platform SHALL set `screening_ok` false WHEN the Clearance no longer matches the Matter's current package, purpose or intake scope, or its Screener no longer holds `conflict_screen`.
5. THE Recourse_Platform SHALL set `consent_ok` only WHEN one live Substantive consent covers the exact Matter, Recipient, purpose, fields, fact keys, file and excerpt ids, Package hash, Package revision and expiry of the Attempted access.
6. THE Recourse_Platform SHALL return `allowed` false when the Attempted access lacks a Matter, Recipient, purpose or package revision required by the requested action.
7. THE Recourse_Platform SHALL read live rows and database time on each call and SHALL NOT cache a result.
8. THE Recourse_Platform SHALL apply the Gate to a request that carries client facts, to every protected Recipient read or model call, to a reply in a Substantive scope, to a human reply, to the console's view of facts, and to every firm-side delivery or export of client material.
9. THE Recourse_Platform SHALL allow the scopes `service_information`, `scheduling` and `intake_question` without substantive access only after the non-substantive request/output boundary validator passes, and SHALL refuse an unknown scope with 409 `screening_required`.
10. IF a protected read, model call, reply, approval, delivery or export is attempted without Substantive access, THEN THE Recourse_Platform SHALL respond 409 `screening_required` or return the equivalent internal denial and SHALL create no Recipient-visible payload.
11. THE Recourse_Platform SHALL report the capability `professional.substantive_responses` as `gated`, with the allowed scopes, the gated scopes and the two requirements `cleared_conflict_screening` and `client_disclosure_consent`.
12. THE Recourse_Platform SHALL NOT add a request flag, header, peer-supplied value or two-identifier summary helper that opens the Gate. A matter-and-recipient-only helper MAY report non-authoritative UI status and SHALL NOT authorise an action.
13. THE Recourse_Platform SHALL give a reviewer who reads a substantive draft both a current Clearance, the exact Substantive consent and the matter permission.
_Traces to old spec: R24.2 (substantive disclosure needs current authorised-to-proceed scope, separate package consent and matter permissions); R24.1; steering trust-and-implementation.md ("Gate substantive professional access on human screening plus separate client consent"); docs/11 section 3 ("A reviewer must have both the current screening grant and matter permission"); old tasks 8.10; B10_
### Requirement 13: Held requests and what the client is told
**User Story:** As a client, I want to know when my request is waiting for screening, so that I do not think the firm refused me.
#### Acceptance Criteria
1. WHEN a request carries client facts to a Recipient without Substantive access, THE Recourse_Platform SHALL hold the request under the client's principal, SHALL NOT call a model for it and SHALL NOT show its facts to firm staff.
2. THE Recourse_Platform SHALL NOT hold a request that carries no client facts, files or substantive purpose.
3. WHEN a request is held, THE Recourse_Platform SHALL tell the client that it is waiting for conflict screening and consent, and SHALL NOT describe it as declined, delivered or answered.
4. THE Recourse_Platform SHALL say what the client can do next: approve a screening package, give exact Substantive consent, or withdraw.
5. WHEN the Gate opens, THE Recourse_Platform SHALL automatically queue the held request under the original stable identity, after revalidating the immutable entry grant, current Clearance, exact consent, task state, cancellation and budget. The client SHALL NOT need to resend it.
6. THE Recourse_Platform SHALL keep a held request's facts, files and substantive package content from every Recipient surface until the Gate opens.
7. WHEN the held request reaches its reminder maximum or authority expiry before the Gate opens, THE Recourse_Platform SHALL expire the unresolved work, send nothing and show the client an unresolved status.
8. WHEN a screening decision, fresh Substantive consent, restored `conflict_screen` permission, restored active Recipient status or any other Gate-opening transition opens the exact Gate for a Held request, THE Recourse_Platform SHALL emit the same Held-release intent idempotently.
9. THE Recourse_Platform SHALL run Held-request reconciliation for every non-terminal Held request at a configured interval no greater than five minutes.
10. WHEN a Gate-opening transition occurs outside the screening or consent transaction, or immediate emission of the Held-release intent is missed or fails, THE Recourse_Platform SHALL use the next Held-request reconciliation to emit the same Held-release intent.
11. WHEN a Held-release intent is processed, THE Recourse_Platform SHALL revalidate the exact Gate, immutable entry grant, task state, cancellation, expiry and budget under the release fence immediately before the guarded commit and SHALL release a valid Held request exactly once under the original stable identity.
12. WHEN a Held request has been withdrawn, revoked, cancelled or expired, THE Recourse_Platform SHALL mark the Held request terminal and reject every immediate or reconciled release attempt.
13. WHILE the exact Gate is open and the Held request remains valid, THE Recourse_Platform SHALL keep failed Held-release attempts eligible for idempotent retry until one release succeeds.
_Traces to old spec: R24.3 (held until the gate passes), R24.4 (neutral status), R06.4 (pending is not accepted, booked or engaged); docs/09 section 7 step 3 ("No screen, no response or no detected match never means clearance"); old tasks 8.10_
### Requirement 14: Consultation request and private brief
**User Story:** As a client, I want my agent to prepare a consultation brief and offer a request without sending anything, so that I decide what is sent.
#### Acceptance Criteria
1. WHEN the client's goal is satisfied only by a consultation, or the client asks for one, THE Recourse_Platform SHALL let the Personal_Agent prepare a Consultation brief privately.
2. THE Recourse_Platform SHALL build the brief from current confirmed facts, unanswered questions and a proposed contact method, and SHALL NOT include a candidate or superseded fact.
3. THE Recourse_Platform SHALL NOT send, store at the Recipient or show to the Recipient anything from the brief until the client approves a Consultation package (Requirement 15).
4. THE Recourse_Platform SHALL NOT force a consultation when an eligible explanation satisfies the client's goal.
5. IF the client stops responding, THEN THE Recourse_Platform SHALL send no more than the configured permitted reminder maximum. WHEN that maximum is reached without a response, THE Recourse_Platform SHALL expire the unresolved work and record an unresolved status.
6. THE Recourse_Platform SHALL require, before the brief can be offered for approval, that the client has a Clearance and Substantive consent for the Recipient, or that the package contains no client facts.
7. THE Recourse_Platform SHALL NOT offer a consultation with a Recipient that is not published and currently verified.
_Traces to old spec: R18.1 (enquiry-to-consultation workflow, both entry paths), R18.2 (final client package in the journey), R06.1; docs/09 section 7 steps 9 and 10; old tasks 8.7, 8.1 (the final package)_
### Requirement 15: Final package approval
**User Story:** As a client, I want to approve the exact recipient and the exact package, so that earlier coordination authority cannot send something I did not see.
#### Acceptance Criteria
1. BEFORE any delivery, THE Recourse_Platform SHALL show the client the named Recipient, the exact fields, the purpose and the package revision.
2. THE Recourse_Platform SHALL bind the client's approval to the Recipient, the package hash and the revision, and SHALL NOT take any of them from the approval request.
3. THE Recourse_Platform SHALL treat the earlier mandate, Screening consent and Substantive consent as insufficient approval for the final package.
4. WHEN the Recipient or the package changes, including a fact correction, THE Recourse_Platform SHALL invalidate the approval and require a new one.
5. WHEN the client declines the package, THE Recourse_Platform SHALL send nothing and record the decision.
6. THE Recourse_Platform SHALL give each package a manifest that lists its fields and source references, and SHALL hash it.
7. THE Recourse_Platform SHALL expire an approval that is not used within a bounded time and SHALL NOT renew it by itself.
8. THE Recourse_Platform SHALL keep a client's approval available to withdraw for future delivery until the package is delivered.
_Traces to old spec: R06.1 and R06.2 (recipient and exact package approval; renewed approval on change), R13.3 (new sensitive information needs specific approval), R18.2 (final client package approval); docs/09 section 7 step 10; old tasks 8.1 (immutable package, manifest and recipient-specific approval), 8.2 (expiry and withdrawal), 8.7_
### Requirement 16: Delivery of the approved package
**User Story:** As a client and as a professional, I want an approved package delivered once to the named recipient, so that a retry never sends it twice.
#### Acceptance Criteria
1. WHEN the client approves a package, THE Recourse_Platform SHALL record the delivery as one outbox intent in the same transaction as the approval, with a stable action identity derived from the package hash and Recipient.
2. WHEN delivery is retried, THE Recourse_Platform SHALL reuse the action identity and SHALL NOT create a second request.
3. BEFORE dispatch, THE Recourse_Platform SHALL revalidate the approval, the Gate, the Recipient's status, the task's cancellation state and the package hash, and SHALL NOT dispatch if any has changed.
4. WHEN delivery is uncertain, THE Recourse_Platform SHALL reconcile under the original identity and SHALL NOT resend until the destination confirms the first attempt did not land.
5. WHEN the destination acknowledges the package, THE Recourse_Platform SHALL record a delivery receipt with the receiving record's id and time.
6. WHEN authority is revoked before dispatch starts, THE Recourse_Platform SHALL block the delivery. WHEN it is revoked after dispatch starts, THE Recourse_Platform SHALL report the delivery honestly and SHALL NOT claim retraction.
7. THE Recourse_Platform SHALL show the Recipient only the approved package, and SHALL give it to the Recipient's console only after the Gate holds.
8. BEFORE the Gate holds, THE Recourse_Platform SHALL store no Consultation package field, source reference, fact, file, excerpt or narrative on a Recipient surface; only an opaque held reference MAY exist in a delivery queue.
_Traces to old spec: R06.3 (retry reuses the action identity), R22.4 and R22.5 (fenced dispatch; reconcile, never blindly resend; revocation blocks not-started actions), R06.4; docs/09 section 7 step 11; old tasks 8.3 (idempotent consultation request, outbox dispatch, delivery receipt), 8.5, 8.7_
### Requirement 17: The professional's consultation decision
**User Story:** As a professional, I want to accept, decline or ask for more information on a consultation request, so that taking on a consultation is my decision.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL allow the assigned professional to accept, decline or request information about a Consultation request.
2. THE Recourse_Platform SHALL list pending Consultation requests for the Recipients a user may act for, in a professional inbox, with the approved package only.
3. THE Recourse_Platform SHALL require a person to accept. No Recourse_Platform policy, mode or model output SHALL accept a consultation automatically, and acceptance SHALL be recorded as `human_required`.
4. THE Recourse_Platform SHALL bind a decision to the package hash and revision, the decider, the decision time and the policy and configuration versions in force.
5. WHEN the package, the Gate or the decider's authority has changed since the request was delivered, THE Recourse_Platform SHALL refuse the decision and SHALL ask for reassessment.
6. WHEN a professional requests information, THE Recourse_Platform SHALL return the question to the client, and any new field SHALL go back through client consent and the Gate before it is sent.
7. WHEN a professional declines, THE Recourse_Platform SHALL record a reason code and SHALL show the client a neutral decline.
8. THE Recourse_Platform SHALL let only a currently authorised assigned professional for the Recipient decide. IF the caller is not authorised or the Recipient owner cannot be resolved, THEN THE Recourse_Platform SHALL respond 404, create no decision or event, and suppress recipient status detail.
9. WHEN an authorised professional decides, THE Recourse_Platform SHALL write one decision and one client-visible event in the same transaction.
10. WHILE a human has taken over the thread, THE Recourse_Platform SHALL let the decision be recorded only by a person and SHALL NOT let the agent send a competing reply.
_Traces to old spec: R07.1 (accept, decline or request information); R18.1; R18.2 (professional consultation decision); R14.1 (the decision is bound to exact content and version); docs/09 section 7 step 11; old tasks 8.4 (the professional response state), 8.7_
### Requirement 18: Truthful terminal status
**User Story:** As a client, I want the final status to say exactly what happened, so that I never believe I have a lawyer when I do not.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL use these terminal statuses: `declined_by_client`, `expired`, `cancelled`, `blocked`, `delivery_uncertain`, `information_requested`, `declined_by_professional` and `accepted_request`.
2. THE Recourse_Platform SHALL NOT label a request delivered until the destination has acknowledged it.
3. THE Recourse_Platform SHALL NOT label a request booked, scheduled or engaged from a consultation decision. `accepted_request` means only that the professional accepted the request.
4. THE Recourse_Platform SHALL NOT create an engagement, representation, booking or calendar record from any status in this requirement.
5. WHILE a request is pending, THE Recourse_Platform SHALL NOT describe it as accepted.
6. THE Recourse_Platform SHALL show with each terminal status what is outstanding and what the client can do next.
7. THE Recourse_Platform SHALL show the actual decision, store the receipts and the current confirmed memory, and end the task.
8. WHEN the status is `delivery_uncertain`, THE Recourse_Platform SHALL say so, SHALL NOT resend, and SHALL leave it for reconciliation or operational resolution.
9. THE Recourse_Platform SHALL show every status with the Recipient's safe display name, handle and "AI agent for <owner>", or the human decider's safe display name.
10. WHEN the Recipient owner or human decider cannot be resolved to a safe display name, THE Recourse_Platform SHALL suppress that identity and any derived status detail rather than show an account id, auth subject or guessed name.
_Traces to old spec: R06.4 (pending is not accepted, booked or engaged), R18.2 (accurate terminal status), R05.5 as used by `professional-agent-runtime` Requirement 12 (no inferred engagement); steering trust-and-implementation.md ("Never label a request as delivered, booked or engaged prematurely"); docs/09 section 7 step 12; old tasks 8.3, 8.7_
### Requirement 19: Exception branches
**User Story:** As a client and as a professional, I want every failure to end in a specified outcome, so that nothing is approved or sent by default.
#### Acceptance Criteria
1. WHEN a reviewer does not respond, THE Recourse_Platform SHALL route to an authorised backup only if configured, and then stop and report an unresolved status at the approved deadline. Silence SHALL NOT approve anything.
2. WHEN the client corrects a fact, THE Recourse_Platform SHALL supersede the fact, invalidate the dependent package approval and review, and repeat the affected checks. A delivered package SHALL stay as history and be shown as superseded.
3. WHEN a mandate, budget or policy expires, THE Recourse_Platform SHALL stop future substantive dispatch with the reason and SHALL NOT renew authority.
4. WHEN a reviewer's authority is revoked or a policy changes, THE Recourse_Platform SHALL stop pending work and require reassessment.
5. WHEN the client or the owner cancels, THE Recourse_Platform SHALL stop not-started work and propagate cancellation, and the minimal cancellation acknowledgement SHALL remain available.
6. WHEN the Recourse_Platform restarts during the workflow, THE Recourse_Platform SHALL resume from the committed state and SHALL NOT duplicate a delivery.
7. WHEN no source or review can support an answer, THE Recourse_Platform SHALL return a bounded coverage gap or unresolved outcome. Approval SHALL NOT manufacture evidence.
8. THE Recourse_Platform SHALL show a corrected-document restart as a new package revision that needs new approval.
9. WHEN a cited legal source is changed, withdrawn, no longer current or no longer applicable, THE Recourse_Platform SHALL block release, invalidate the dependent package and review, and require a new assessment and package revision with fresh approval.
_Traces to old spec: R18.4 as used for the consultation branches (the runtime branches stay in `professional-agent-runtime`), R13.4 (no self-renewal), R22.5, R14.3 (an edit invalidates earlier review); docs/09 section 7 "Exception outcomes"; old tasks 8.8 (the consultation branches), 8.5_
### Requirement 20: P0 manual export
**User Story:** As a client or a professional, I want to export an approved package to use outside the platform, so that help does not wait for an integration.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let a person export a package only after the client has approved that exact package for the named recipient.
2. THE Recourse_Platform SHALL check, before export, that the exporter has the right to export it: the client's approval for the Recipient, the Gate, and the rights recorded for each included source.
3. THE Recourse_Platform SHALL include in the export the exact artifact revisions and hashes, the source identities and versions, and the package manifest, and SHALL NOT include anything outside the approved package.
4. THE Recourse_Platform SHALL record each export with who exported, when, which package hash and which revisions.
5. THE Recourse_Platform SHALL mark an export `exported` and SHALL NOT mark it delivered, accepted, booked or engaged, because the platform cannot see what happens outside.
6. WHEN the package is superseded, withdrawn or its authority revoked, THE Recourse_Platform SHALL refuse a new export and SHALL mark earlier exports as superseded in the internal export record. The superseded mark SHALL NOT trigger an outbound notification or imply that an exported copy was retracted.
7. THE Recourse_Platform SHALL preserve the original language of a legal source and mark any translation as an explanation.
8. THE Recourse_Platform SHALL leave native Alvary workspace handoff out of P0. It stays deferred under old task 11.6 until its destination identity, permission and API contract are verified and a separate P1 approval is recorded. P0 SHALL NOT wait on it.
_Traces to old spec: R06.1 (recipient and exact package), R20.7 as used for source and artifact rights, R19 and R21 (source identity and versions kept with the artifact); old tasks 8.6 (P0 manual export with recipient and source rights, exact artifact revisions and truthful status), 11.6 (deferred); steering trust-and-implementation.md ("Preserve original source language and mark translations as explanations")_
### Requirement 21: Contract-to-opinion review package
**User Story:** As a client, I want a professional to review a contract opinion I approve sharing, and the released opinion to match what was reviewed, so that the opinion I get is the one that was checked.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL share a contract assessment with a professional only inside a Consultation package or review package that the client approved for the named Recipient.
2. THE Recourse_Platform SHALL bind the package to the document versions, the selected readings and the assessment version it contains.
3. THE Recourse_Platform SHALL bind the professional's review approval to those exact versions, so that it releases that opinion and no other.
4. WHEN a review wait ends, THE Recourse_Platform SHALL recheck the cited sources before release.
5. WHEN a document, selected reading, assessment or cited legal source changes, is withdrawn, loses currentness or applicability, THE Recourse_Platform SHALL block release, invalidate the package approval and review, and start a new package revision that needs fresh approval.
6. THE Recourse_Platform SHALL show a partial review as partial, and SHALL NOT imply whole-contract clearance.
7. THE Recourse_Platform SHALL NOT let a lawyer's approval add evidence the assessment does not have.
_Traces to old spec: R20 and R21 (contract assessments and release rules), R25 (selected readings), R14.1 (review bound to exact content, sources, recipient and version), R06.1; steering trust-and-implementation.md ("A partial review cannot imply whole-contract clearance"); docs/10 sections on release; old tasks 8.9_
### Requirement 22: Sharing files and excerpts
**User Story:** As a client, I want a file or an excerpt to leave my account only when I pick it for a named recipient, after screening and my consent, so that nobody reads a document I did not choose.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL share a file or an excerpt only WHEN the client has selected that version, or that excerpt, for the named Recipient in an approved package.
2. THE Recourse_Platform SHALL require the Gate before a Recipient reads any shared file or excerpt.
3. THE Recourse_Platform SHALL let a Recipient read only the versions inside the approved package.
4. WHEN the client withdraws a file or excerpt, deletes its document or supersedes its version, THE Recourse_Platform SHALL stop Recipient access immediately and SHALL NOT revive access through a summary, embedding, cached link or stale job.
5. THE Recourse_Platform SHALL provide no sharing path until this requirement is met. A professional connection, an agent, a citation or an artifact id SHALL NOT open a document.
6. THE Recourse_Platform SHALL treat file content as data. A document SHALL NOT change the package, the Gate or any grant.
7. THE Recourse_Platform SHALL NOT include in a package, notice, status, audit display or explanation any identity, matter, party, fact or anonymized reference derived from another client.
8. WHEN the client approves file or excerpt sharing, THE Recourse_Platform SHALL first record the immutable package membership and exact access decision owned by this feature. The Recipient read implementation in `private-documents` SHALL consume that record and SHALL NOT be a prerequisite for creating it.
_Traces to old spec: R20.7 (sharing needs recipient-specific client authority; an artifact id grants no access), R06.1, R24.2, R24.3; `private-documents` Requirement 28.3, 28.4, 28.5, 28.6; old tasks 8.10_
### Requirement 23: Entry paths
**User Story:** As a client, I want to reach a professional agent either through my own agent or directly, with the same protections, so that the way in does not change the rules.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL run the consultation workflow for a request that starts from the client's Personal_Agent under a mandate.
2. THE Recourse_Platform SHALL run the same workflow for a request that starts as a direct chat with a Professional_Agent, with appropriate client authority, once a direct path exists.
3. THE Recourse_Platform SHALL apply the same screening, consent, package approval and status rules on both paths.
4. THE Recourse_Platform SHALL NOT let a direct entry skip the Gate by being direct.
5. WHEN a request arrives through a direct entry before the Gate opens, THE Recourse_Platform SHALL treat any detailed text or upload as held (Requirement 10).
6. THE Recourse_Platform SHALL keep each firm's principal, credentials, inbox and memory separate. One firm's package, screening or decision SHALL NOT be visible to another firm without authority.
7. WHEN a request enters through direct professional chat, THE Recourse_Platform SHALL require the current immutable Direct-chat grant created by `consent-and-agent-network` Requirement 26.
8. THE Recourse_Platform SHALL derive the Attempted access from that grant, the current package and the protected action, and SHALL NOT let later message content enlarge the attempted scope.
9. BEFORE every protected read, model call, review, reply or dispatch in a direct-chat workflow, THE Recourse_Platform SHALL revalidate that the Direct-chat grant has not been revoked or expired and that the Gate authorises the exact Attempted access.
10. WHEN the Direct-chat grant is absent, revoked, expired or does not cover the Attempted access, THE Recourse_Platform SHALL deny the protected step and expose no confidential content to the Recipient.
_Traces to old spec: R18.1 (both direct chat and personal-agent entry), R18.3 (independent principals, inboxes and memory; one firm's response is not exposed to another), R09.4 (direct conversation with a professional agent; see `consent-and-agent-network` Open question 6), R24.3; docs/09 section 7 preamble; old tasks 8.7_
### Requirement 24: The services-contract acceptance journey
**User Story:** As the owner, I want one recorded journey through the real application that shows every control in this feature, so that the build is judged on a working workflow and not on parts.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL support one journey through the deployed application: a services contract with selected revisions, an independently released eligible finding, a held strategy request, conflict screening, a lawyer-added authority, exact review, a restart, an invalidation, the client's final package approval, the professional's decision and an accurate terminal status.
2. THE Recourse_Platform SHALL run the journey with two independent professional firms, each with its own policy, task, inbox and memory.
3. THE Recourse_Platform SHALL run the journey with labelled sample client matters and consenting, verified professionals under ordinary tenant and matter permissions, and SHALL NOT use a separate demonstration path, canned reply or seeded persona.
4. THE Recourse_Platform SHALL keep fixtures and test doubles to automated tests and to explicit action-free builder simulation.
5. THE Recourse_Platform SHALL show in the journey the autonomous eligible explanation, the strategy-review gate, the durable wait, the exact approved release, the final package approval, the professional consultation decision and the accurate terminal status.
6. THE Recourse_Platform SHALL hand the journey, scenarios B09 to B12 and A16, and the recorded evidence to `roadmap`, which owns when they run and how they are recorded.
7. THE Recourse_Platform SHALL NOT enable an advisory category only to record the journey.
_Traces to old spec: R18.2 (the demonstration steps), R15 (a recording of the real application), R22 to R28 as listed in old task 8.11, R24.5 (B09 to B12 pass); docs/09 section 7; old tasks 8.11, 8.7_
## Open questions
Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.
1. **Substantive consent. Decided 2026-11-12.** A general mandate is not Substantive consent. After Clearance, the client creates a separate consent bound to the exact Matter, Recipient, purpose, permitted fields, fact keys, selected files and excerpts, Package hash, Package revision and expiry. A narrow consent cannot open broader data. Requirements 11 and 12 own the rule.
2. **Scope of a Clearance. Decided 2026-11-12.** The Screener records the permitted intake purpose, roles, field or data classes, whether files are allowed and the expiry. The exact Substantive consent may narrow that scope and cannot widen it.
3. **May the requesting client also be the screener?** Options: (a) refuse a decision by the matter's owner; (b) allow it, because an individual lawyer who is also a client is rare; (c) refuse when the decider owns the matter or the thread's initiating agent. Today: `decide` checks only `conflict_screen` on the Recipient. A user who owns both the matter and a professional agent can clear their own request.
4. **Fresh request after conflict, revocation or lapse. Decided 2026-11-12.** A client may create a fresh Screening after a terminal result and may create fresh Substantive consent only after a fresh Clearance. The new records have new ids, revisions and hashes; no prior grant revives or counts.
5. **Held request after the Gate opens. Decided 2026-11-13.** Every Gate-opening transition, including restored Screener permission and restored active Recipient status, emits the same idempotent Held-release intent. Bounded Held-request reconciliation covers external state changes and missed or failed emissions. A valid request releases exactly once under its original stable identity; a withdrawn, revoked, cancelled or expired request remains terminal. Requirement 13 owns the rule.
6. **Notifications. Decided for P0 on 2026-11-12.** P0 uses the durable, content-free in-app notification record owned by `operations` Requirement 35 for Screener and client updates. Email stays unavailable until an SES sender, outbox receipt and live evidence exist.
7. **Shape of the consultation request.** Options: (a) a new table set (`consultation_packages`, `consultation_requests`, `consultation_decisions`) with an outbox event and a typed `proposal` message as the carrier; (b) a typed `proposal` message under a new mandate and no new tables; (c) a durable task type with its own ledger. Today: nothing exists. `proposal` is an accepted message type, `accept_consultation_request` and `prepare_consultation` are allowed delegation actions (`delegation_runtime.ACTIONS`), and the runtime forbids the `automatic` mode for acceptance.
8. **Who may decide a consultation.** The decision must come from a currently authorised assigned professional for the Recipient. An unauthorised decision creates no record, and an unknown owner suppresses status detail. The remaining implementation-shape choice is whether the permission is `review`, a new `consult_decide`, or the delegation policy's assigned reviewer.
9. **Where the final package lands. Decided for P0 on 2026-11-12.** The approved package lands in the Recipient's console only after the Gate holds. Email is a content-free optional notice after an email sender exists; calendar booking remains deferred and no consultation decision creates a booking.
10. **Direct client chat with a professional. Decided 2026-11-12.** Direct chat remains P0. `consent-and-agent-network` owns the entry grant: one explicit confirmation creates an immutable grant that binds the workflow. Every protected step revalidates that the grant has not been revoked or expired and applies the exact Gate; direct entry grants no shortcut.
11. **Manual export format and who exports.** Options: (a) the client downloads a bundle (PDF plus a JSON manifest) of an approved package; (b) the Recipient's professional downloads it from the console; (c) both. Today: nothing exists.
12. **Screening read audit and retention. Decided in part 2026-11-12.** Every Screener package read is recorded in a private audit record with ids and no names. Screening rows follow the retention class and periods owned by `operations` Requirement 29; the period remains an owner/counsel decision.
13. **Sharing files and excerpts. Locked P0 scope.** File and excerpt sharing may not be dropped. Screening owns the access decision, exact consent and package membership; `private-documents` owns the guarded Recipient read implementation. The remaining choices concern the package UI and excerpt selection shape.
14. **Pre-screen storage. Decided 2026-11-12.** Confidential facts, files, narrative and substantive package content stay client-side or under the sender principal. Before the Gate holds, a Recipient queue may contain only an opaque held reference and content-free status. No Recipient-owned message or surface stores the payload.
