# Requirements Document
## Introduction
This feature covers what the platform remembers about a client's problem. It is the private record behind every conversation, lawyer request and legal assessment.
It has three parts:
1. **Matters.** A matter (the code calls it an inquiry) is the client's problem. It has an owner, a jurisdiction, a conversation language, a topic, a desired outcome, a revision number and a timeline. The client can list matters and resume one.
2. **Facts.** A fact is one discrete statement about the matter, such as the amount or the deadline. A fact is a candidate until the client confirms it. A correction creates a new version and supersedes the old one. Everything that depended on the old value is invalidated in the same transaction.
3. **Long-term memory.** The old spec asks for more than facts: memory classes, retrieval across sessions, inspection, dispute and forgetting. Facts per matter are built. The rest is not built. The requirements for it are written here so the gap stays visible.
The users are:
- The **client**, who owns matters and confirms or corrects facts.
- The client's **personal agent**, which proposes candidate facts and reads confirmed ones. It never confirms a fact.
The feature starts when a matter is created, normally on the client's first message or document. It ends when a fact is current, corrected or removed from use, and every dependent record has been told.
This feature hands off to other specs. It references them and does not specify them:
- `identity-and-organisations`: sign-in, the principal and account roles. This feature only uses the authenticated user id as the owner.
- `personal-agent`: the conversation request, the worker flow, the extraction step and the reply. This feature owns what extraction produces (candidate facts) and the context rules. The worker, checkpoint and task commit belong to `personal-agent` and `durable-runtime`.
- `consent-and-agent-network`: previews, mandates and re-consent. This feature sets the flags; that spec defines what they block. A fact correction there requires renewed consent.
- `professional-agent-runtime`: pending human reviews. This feature invalidates them; that spec owns the review itself.
- `legal-research`: legal assessments and their staleness rules. This feature calls `dependents.mark_stale` when a fact is corrected.
- `private-documents`: document-derived facts (`document_facts`) with their own confirm and reject routes. They are not rows in `facts`.
- `durable-runtime`: task steps, leases and fencing.
- `operations`: retention classes, backup deletion and the privacy launch decisions.
Legal agents (R29 to R38) are post-P0. Their firm memory does not appear here.
Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust and product rules, the requirement states the rule and the gap is listed there.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Client**: A signed-in person who owns matters.
- **Personal_Agent**: The client's own agent. It proposes candidate facts. It cannot confirm them.
- **Matter**: The client's inquiry (`inquiries` table). It has a jurisdiction, a topic, a desired outcome, a conversation language, a status and a revision.
- **Revision**: The integer on a Matter that rises on each change. Clients send it as `If-Match`.
- **Jurisdiction**: The place whose law applies to the Matter. It is a field of the Matter and is separate from the conversation language.
- **Conversation language**: The language the Client writes in (`conversation_language`). It does not set the Jurisdiction.
- **Fact**: One row in `facts`: a key, a value, an origin, a confirmation state, a version and optional provenance.
- **Origin**: Where a Fact came from: `user_assertion`, `extracted`, `inferred` or `peer_claim`.
- **Confirmation state**: `candidate`, `confirmed` or `superseded`.
- **Candidate fact**: A Fact the Client has not confirmed. It is never shared and never treated as true.
- **Confirmed fact**: A Fact in state `confirmed`. Only confirmed facts can be shared.
- **Superseded fact**: A Fact replaced by a correction or rejected as a candidate. It is kept for audit and excluded from every current view.
- **Controlled key**: A key from the fixed list: `counterparty`, `contract_type`, `amount`, `deadline`, `signed_date`, `jurisdiction`, `dispute`, `desired_outcome`, `notice_given`, `breach`.
- **Provenance**: The turn id (`source_turn_id`), the exact quote (`source_quote`) and the optional `source_pointer` that show why a Fact exists.
- **Correction**: A new Fact version created from a confirmed Fact. It carries `supersedes_id` and a version one higher.
- **Dependent**: A record built on a Fact value or on the Matter's scope: an open preview, an active mandate, a pending human review, the MatterSummary, a legal assessment.
- **Scope change**: A change to the Matter's jurisdiction or topic.
- **Timeline**: The ordered turns of a Matter (`conversation_turns`), with roles `user`, `agent`, `system` and `event`.
- **MatterSummary**: A derived summary row per Matter with a `stale` flag.
- **Memory item**: Any durable remembered statement with an owner, a class, provenance, a confirmation state and a revision. Today only Facts are Memory items.
- **Memory class**: One of profile, matter, task, professional knowledge or source (docs/07 section 5).
- **Matter export package**: An immutable, revisioned package of the current Matter record and current Fact provenance, using the export and evidence format owned by `operations` and the document rules owned by `private-documents`.
- **Matter deletion status**: The truthful `pending` or `completed` state of a Matter deletion request, including outstanding active-storage work and disclosed backup or soft-delete retention.
## Requirements
### Requirement 1: Create a matter
**User Story:** As a client, I want my problem recorded as a private matter that only I own, so that I can come back to it.
#### Acceptance Criteria
1. WHEN a signed-in user calls `POST /v1/inquiries`, THE Recourse_Platform SHALL create a Matter owned by the authenticated user and respond 201 with `id`, `jurisdiction`, `topic`, `conversation_language`, `desired_outcome`, `status` and `revision`.
2. THE Recourse_Platform SHALL take the owner from the sign-in and SHALL NOT accept an owner in the request body.
3. THE Recourse_Platform SHALL accept optional `jurisdiction`, `topic`, `conversation_language` (default `en`) and `desired_outcome`.
4. THE Recourse_Platform SHALL create the Matter with status `draft` and revision 1.
5. THE Recourse_Platform SHALL store the Jurisdiction and the conversation language as separate fields and SHALL NOT derive one from the other.
6. THE Recourse_Platform SHALL NOT create a Fact or a Timeline entry when it creates a Matter.
7. IF a request carries no valid sign-in, THEN THE Recourse_Platform SHALL refuse it.
_Traces to old spec: R02.1; old task 2.2_
### Requirement 2: Ownership and non-enumeration
**User Story:** As a client, I want nobody else to read or change my matter, even if they guess its id, so that my problem stays private.
#### Acceptance Criteria
1. WHEN a user reads or changes a Matter, its Timeline or its Facts, THE Recourse_Platform SHALL check that the Matter's owner is the authenticated user.
2. IF the Matter or Fact does not exist or belongs to another user, THEN THE Recourse_Platform SHALL respond 404 with the same body in both cases.
3. THE Recourse_Platform SHALL resolve a Fact's Matter from the Fact and SHALL NOT trust a Matter id sent with a Fact request.
4. THE Recourse_Platform SHALL scope every list to the authenticated user, so that no list shows another user's Matter.
5. THE Recourse_Platform SHALL NOT show one Matter's Facts, turns or summary in another Matter.
_Traces to old spec: R02.1, R02.4; old tasks 2.2, 2.3 (wrong-owner access; wrong-tenant access belongs to `identity-and-organisations`)_
### Requirement 3: Matter list, summary and timeline
**User Story:** As a client, I want to see my matters and reopen one with its facts and conversation, so that I can continue where I stopped.
#### Acceptance Criteria
1. WHEN a user calls `GET /v1/inquiries`, THE Recourse_Platform SHALL return the user's Matters newest first, each with `id`, `topic`, `jurisdiction`, `status` and `created_at`.
2. WHEN a user calls `GET /v1/inquiries/{id}/summary`, THE Recourse_Platform SHALL return the Matter, its confirmed Facts as `confirmed_facts`, and its candidate Facts as `open_questions`.
3. THE Recourse_Platform SHALL leave superseded Facts out of the summary.
4. WHEN a user calls `GET /v1/inquiries/{id}/timeline`, THE Recourse_Platform SHALL return the Matter's turns ordered by `created_at` and then `seq`.
5. THE Recourse_Platform SHALL assign `seq` as the next integer for the Matter, taken while the Matter row is locked, so two writers never share a `seq`.
6. WHEN the Timeline holds an `event` turn, THE Recourse_Platform SHALL fill display details at read time from server data (the enrichment rules belong to `consent-and-agent-network`).
7. THE Recourse_Platform SHALL return, for each Fact in the summary, `id`, `key`, `value`, `origin`, `confirmation_state`, `version`, `source_turn_id`, `source_quote` and `controlled_key`.
_Traces to old spec: R09.3 (resume a matter in a new session; recall across matters is Requirement 21); old task 2.2 ("resume behaviour"), 2.4 (private summary screen; entry and coverage notices belong to `identity-and-organisations` and `personal-agent`)_
### Requirement 4: Update a matter with a revision check
**User Story:** As a client, I want my edits to a matter to fail clearly when it changed since I looked, so that I never overwrite something I did not see.
#### Acceptance Criteria
1. WHEN a user calls `PATCH /v1/inquiries/{id}` with any of `jurisdiction`, `topic` or `desired_outcome`, THE Recourse_Platform SHALL lock the Matter, apply the supplied fields and raise the revision by one.
2. WHEN the request carries `If-Match`, THE Recourse_Platform SHALL compare it with the current revision before it changes anything.
3. IF `If-Match` differs from the current revision, THEN THE Recourse_Platform SHALL respond 409 `stale_inquiry` and change nothing.
4. IF `If-Match` is not an integer, THEN THE Recourse_Platform SHALL respond 400 `invalid_if_match`.
5. WHEN the request carries no `If-Match`, THE Recourse_Platform SHALL apply the change without a revision check.
6. THE Recourse_Platform SHALL NOT change a field that the request leaves out.
7. THE Recourse_Platform SHALL NOT let this endpoint change `conversation_language`, `status` or the owner.
8. WHEN a Fact is corrected, THE Recourse_Platform SHALL raise the Matter revision by one in the same transaction.
9. WHEN a Matter has no topic, THE Recourse_Platform SHALL resolve no category and classify the Matter as unclassified for professional automatic release.
10. WHEN a Matter has no category and a professional automatic output is substantive or has an unknown request or output boundary, THE Recourse_Platform SHALL route the exact output to review.
11. WHEN a Matter has no category and the versioned boundary validator conclusively validates both the request and exact output as non-substantive service information, THE Recourse_Platform SHALL allow the missing category by itself to impose no additional block on the service-information automatic path.
_Traces to old spec: R02.2 (revision increment for matter fields); old task 2.2_
### Requirement 5: Setting the jurisdiction
**User Story:** As a client, I want the jurisdiction to be what I confirmed, so that advice and lawyer requests use the right law.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL allow the Jurisdiction to be set in three ways: at `POST /v1/inquiries`, with `PATCH /v1/inquiries/{id}`, or by confirming a candidate Fact with key `jurisdiction`.
2. WHEN a user confirms a candidate Fact with key `jurisdiction` and the Matter has no Jurisdiction, THE Recourse_Platform SHALL copy the trimmed value onto the Matter, raise the revision and confirm the Fact in one transaction.
3. WHEN a user confirms a candidate Fact with key `jurisdiction` whose value equals the Matter's Jurisdiction, THE Recourse_Platform SHALL confirm the Fact and leave the revision as it is.
4. IF a user confirms a candidate `jurisdiction` Fact whose value differs from the Matter's existing Jurisdiction, THEN THE Recourse_Platform SHALL respond 409 `stale_fact` with a message to correct the saved fact, and change nothing.
5. IF a candidate `jurisdiction` Fact has an empty value after trimming, THEN THE Recourse_Platform SHALL refuse to confirm it with 409 `stale_fact`.
6. WHEN a user corrects a confirmed `jurisdiction` Fact, THE Recourse_Platform SHALL write the trimmed new value onto the Matter in the same transaction, and SHALL refuse an empty value with 412 `precondition_failed`.
7. THE Recourse_Platform SHALL read the Jurisdiction for every disclosure and request from the Matter and SHALL NOT take it from the request.
8. THE Recourse_Platform SHALL NOT treat residence or language as a Jurisdiction.
9. WHEN the Jurisdiction changes, THE Recourse_Platform SHALL treat the change as a Scope change (Requirement 6), including when the change comes from a Correction of the `jurisdiction` Fact.
10. WHEN the Jurisdiction is set with `PATCH`, THE Recourse_Platform SHALL keep any `jurisdiction` Fact consistent with the Matter field, so the two never show different confirmed values.
_Traces to old spec: R02.3 (jurisdiction change); steering trust-and-implementation ("Changes to jurisdiction require reassessment"; "Separate jurisdiction from language" in product.md); old task 2.2_
### Requirement 6: Scope change invalidates dependents
**User Story:** As a client, I want a change of jurisdiction or topic to cancel what I approved for the old scope, so that nothing is sent or relied on under the wrong law.
#### Acceptance Criteria
1. WHEN a `PATCH` changes the Jurisdiction or the topic to a different value, THE Recourse_Platform SHALL, in the same transaction, apply Requirement 13 to every Dependent of the Matter regardless of Fact key.
2. WHEN a `PATCH` leaves the Jurisdiction and the topic at their current values, THE Recourse_Platform SHALL NOT invalidate any Dependent.
3. WHEN the `PATCH` sets the Jurisdiction to an empty value, THE Recourse_Platform SHALL clear it and treat that as a Scope change.
4. IF any invalidation step fails, THEN THE Recourse_Platform SHALL roll back the whole update, respond 500 `update_rolled_back` and save nothing.
5. WHEN a Scope change occurs, THE Recourse_Platform SHALL mark the Matter's current legal assessments stale, so that no earlier conclusion is shown as current for the new scope.
6. WHEN a Scope change occurs, THE Recourse_Platform SHALL require the Matter's legal guidance to retrieve its sources again before it is generated.
_Traces to old spec: R02.3 ("invalidate derived applicability and retrieve again before generating legal guidance"); R11.3 (invalidate affected drafts, summaries and pending approvals); old tasks 2.2, 5.4 (correction and jurisdiction-change tests)_
### Requirement 7: Fact model and states
**User Story:** As a client, I want to know which facts the agent has only suggested and which I have confirmed, so that nothing unconfirmed is used for me.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL store each Fact with: Matter id, key, value, origin, confirmation state, version, `supersedes_id`, `source_turn_id`, `source_quote`, `controlled_key` and `source_pointer`.
2. THE Recourse_Platform SHALL allow only the origins `user_assertion`, `extracted`, `inferred` and `peer_claim`, and only the states `candidate`, `confirmed` and `superseded`.
3. THE Recourse_Platform SHALL start a Fact with origin `user_assertion` in state `confirmed`, and every other Fact in state `candidate`, unless the writer states that the Client confirmed it.
4. THE Recourse_Platform SHALL mark a Fact whose key is not a Controlled key with `controlled_key` false.
5. THE Recourse_Platform SHALL treat a Candidate fact as unconfirmed: it SHALL NOT be shared, used as a confirmed value in a disclosure, or shown as true.
6. THE Recourse_Platform SHALL return only non-superseded Facts from every current view, and only confirmed Facts from the confirmed-only view used for sharing and matching.
7. THE Recourse_Platform SHALL keep a superseded Fact in storage, so the history of a correction can be audited.
8. THE Recourse_Platform SHALL keep Document-derived facts in their own table and routes, which `private-documents` specifies, and SHALL NOT mix them into `facts`.
9. THE Recourse_Platform SHALL hold at most one current confirmed Fact for a key, unless the key is declared repeatable.
10. THE Recourse_Platform SHALL keep the origin of a Fact fixed after it is written, and SHALL distinguish a user assertion from an extracted, inferred or peer claim wherever a Fact is shown or shared.
_Traces to old spec: R11.1 (owner, matter, provenance, origin, confirmation state, revision; the other fields are Requirement 20), R11.2 (candidate state), R11.5 (distinguish origins); old tasks 4.2, 2.2_
### Requirement 8: Adding a fact by hand
**User Story:** As a client, I want to state a fact myself, so that the agent can use it without waiting for a suggestion.
#### Acceptance Criteria
1. WHEN a user calls `POST /v1/inquiries/{id}/facts` with `key`, `value` and `origin`, THE Recourse_Platform SHALL lock the Matter, store the Fact at version 1 and respond 201 with the Fact.
2. WHEN the origin is `user_assertion`, THE Recourse_Platform SHALL store the Fact as `confirmed`.
3. WHEN an internal writer, such as extraction, adds a Fact with any other origin, THE Recourse_Platform SHALL store it as `candidate` unless that writer states that the Client confirmed it.
4. IF the route is called with an origin other than `user_assertion`, THEN THE Recourse_Platform SHALL respond 422 and store nothing, so a client cannot write an `extracted`, `inferred` or `peer_claim` Fact.
5. IF the key is not a Controlled key, THEN THE Recourse_Platform SHALL store the Fact with `controlled_key` false.
6. IF a confirmed Fact with the same key exists, THEN THE Recourse_Platform SHALL apply the rule chosen for Requirement 7.9.
7. THE Recourse_Platform SHALL give the Client a way to add a fact in the app, or state that the app offers none.
_Traces to old spec: R11.1, R11.2; old task 4.2_
### Requirement 9: Confirming a candidate
**User Story:** As a client, I want to confirm a suggested fact exactly as quoted, so that only facts I approve are used.
#### Acceptance Criteria
1. WHEN a user calls `POST /v1/facts/{id}/confirm` on a candidate Fact, THE Recourse_Platform SHALL lock the Matter, set the Fact to `confirmed` and respond 200 with the Fact.
2. IF the Fact is superseded, THEN THE Recourse_Platform SHALL respond 409 `stale_fact` and change nothing.
3. WHEN the Fact is already confirmed, THE Recourse_Platform SHALL respond 200 and change nothing.
4. THE Recourse_Platform SHALL accept confirmation only from the owner of the Matter and SHALL NOT let the Personal_Agent, a worker or a peer confirm a Fact.
5. WHEN the Fact has key `jurisdiction`, THE Recourse_Platform SHALL apply Requirement 5.2 to 5.5.
6. THE Recourse_Platform SHALL leave the Fact's provenance (turn, quote and origin) unchanged by the confirmation.
7. THE Recourse_Platform SHALL NOT require a revision check on a confirmation.
_Traces to old spec: R11.2 (not confirmed until the user approves); old task 4.2_
### Requirement 10: Rejecting a candidate
**User Story:** As a client, I want to dismiss a wrong suggestion so that it is never used or shared.
#### Acceptance Criteria
1. WHEN a user calls `POST /v1/facts/{id}/reject` on a candidate Fact, THE Recourse_Platform SHALL lock the Matter, set the Fact to `superseded` and respond 200 with the Fact.
2. THE Recourse_Platform SHALL keep the rejected row, so the rejection can be audited, and SHALL exclude it from every current view and from sharing.
3. IF the Fact is confirmed or already superseded, THEN THE Recourse_Platform SHALL respond 409 `stale_fact` and change nothing. A confirmed Fact is changed by Correction (Requirement 11).
4. THE Recourse_Platform SHALL NOT let a later extraction of the same value restore a rejected Fact without a new candidate that the Client can again reject.
5. THE Recourse_Platform SHALL NOT require a revision check on a rejection.
_Traces to old spec: R11.2, R11.3 (a rejected candidate is excluded from use); mem0 supersede-only pattern in steering opensrc-references.md; old task 4.2_
### Requirement 11: Correcting a confirmed fact
**User Story:** As a client, I want to correct a fact and have the old value stop being used everywhere, so that a wrong amount or date cannot be sent.
#### Acceptance Criteria
1. WHEN a user calls `PATCH /v1/facts/{id}` with `new_value`, THE Recourse_Platform SHALL require an `If-Match` header carrying the Fact's current version.
2. IF `If-Match` is missing or blank, THEN THE Recourse_Platform SHALL respond 428 `if_match_required` and change nothing.
3. IF `If-Match` is not an integer, differs from the Fact's version, or the Fact is already superseded, THEN THE Recourse_Platform SHALL respond 412 `precondition_failed` and change nothing.
4. WHEN the check passes, THE Recourse_Platform SHALL, in one transaction, insert a new Fact with the same key, the new value, origin `user_assertion`, state `confirmed`, version one higher and `supersedes_id` set to the old Fact, then mark the old Fact `superseded` and raise the Matter revision by one.
5. THE Recourse_Platform SHALL NOT change the old row's key, value, origin or provenance.
6. THE Recourse_Platform SHALL carry the lineage of the old Fact on the new version, so a reader can follow `supersedes_id` back to the original provenance.
7. WHEN the corrected Fact has key `jurisdiction`, THE Recourse_Platform SHALL apply Requirement 5.6.
8. WHEN the correction is saved, THE Recourse_Platform SHALL invalidate Dependents under Requirement 13 before the same commit.
9. THE Recourse_Platform SHALL return the new Fact with its new version, so the next correction can use it.
_Traces to old spec: R02.2 (preserve provenance, increment the revision), R11.3 (supersede the old revision); old tasks 2.2, 4.2, 4.5_
### Requirement 12: Concurrency and locking
**User Story:** As a client, I want two simultaneous edits never to leave two current versions of one fact, so that the record stays unambiguous.
#### Acceptance Criteria
1. WHEN a write changes a Matter, its Timeline or its Facts, THE Recourse_Platform SHALL lock the Matter row first, before any Fact, preview, mandate or review row.
2. THE Recourse_Platform SHALL enforce that a Fact can be superseded at most once, with a unique index on `supersedes_id`.
3. IF two corrections arrive with the same `If-Match`, THEN THE Recourse_Platform SHALL accept one, refuse the other with 412 `precondition_failed`, and leave one current version.
4. WHEN a send or a grant is in progress for the Matter, THE Recourse_Platform SHALL make a correction wait for it, so the send either completes before the correction or sees its invalidations.
5. THE Recourse_Platform SHALL read the Fact row again after it locks the Matter, so it never acts on a stale copy.
_Traces to old spec: R11.3 (correction with consistent supersession); R22 fenced commits (the general rule belongs to `durable-runtime`); design invariants 10 and 13 of `consent-and-agent-network`; old task 4.5_
### Requirement 13: Dependent invalidation in the correction's transaction
**User Story:** As a client, I want a correction to cancel everything built on the old value, so that nothing is sent, shown or approved under it.
#### Acceptance Criteria
1. WHEN a Fact is corrected, THE Recourse_Platform SHALL mark the Matter's open previews whose fact keys include the Fact's key as `stale`.
2. WHEN a Fact is corrected, THE Recourse_Platform SHALL flag as `needs_reconsent` the Matter's active mandates whose fact keys include the key and that still have message budget left, and SHALL leave fully used mandates unchanged.
3. WHEN a Fact is corrected, THE Recourse_Platform SHALL mark as `invalidated` the pending human reviews of this Matter whose originating request disclosed the key, and SHALL NOT touch the reviews of any other Matter.
4. WHEN a Fact is corrected, THE Recourse_Platform SHALL mark the Matter's MatterSummary stale, if one exists.
5. WHEN a Fact is corrected, THE Recourse_Platform SHALL mark stale the Matter's current legal assessments that applied the Fact, and SHALL write an `assessment_stale` event to the Timeline.
6. IF any invalidation step fails, THEN THE Recourse_Platform SHALL roll back the correction, the new Fact, the superseded mark and the revision, respond 500 `correction_rolled_back`, and save nothing.
7. THE Recourse_Platform SHALL NOT change Dependents of another Matter.
8. WHEN a Scope change occurs, THE Recourse_Platform SHALL apply steps 1 to 4 to all Dependents of the Matter regardless of key.
9. WHEN a mandate is flagged `needs_reconsent`, THE Recourse_Platform SHALL leave the flag's effect (blocked sends and task wakes) to `consent-and-agent-network` and `durable-runtime`.
10. WHEN a Fact is corrected, THE Recourse_Platform SHALL stop queued task steps and unsent actions that carry the old value, or hand them to the owning spec to stop.
11. WHEN a Fact is rejected or confirmed, THE Recourse_Platform SHALL leave Dependents unchanged, because neither changes a confirmed value that a Dependent could hold.
_Traces to old spec: R11.3 ("invalidate affected drafts, summaries and pending approvals"); R02.3; trust steering ("A failed task update must roll back every step/outbox/budget/memory mutation"); old tasks 4.5, 5.4_
### Requirement 14: Fact extraction
**User Story:** As a client, I want the agent to propose the facts it heard, each with my own words as proof, so that I can check them before they count.
#### Acceptance Criteria
1. WHEN the Personal_Agent prepares a reply to a message, THE Recourse_Platform SHALL ask the bulk model for discrete facts, each with a `key`, a `value` and an exact `quote`, as structured output validated against a schema.
2. THE Recourse_Platform SHALL prefer the Controlled keys in the instruction to the model, and SHALL NOT collapse a message into one catch-all note.
3. THE Recourse_Platform SHALL keep only a proposal whose key and value are non-empty after trimming, whose quote is non-empty, and whose quote is an exact substring of the user's message.
4. THE Recourse_Platform SHALL drop a proposal that repeats the same key, value and quote within one extraction.
5. THE Recourse_Platform SHALL store each kept proposal as a Fact with origin `extracted`, state `candidate`, `source_turn_id` set to the user's turn, `source_quote` set to the quote, and `controlled_key` true only for a Controlled key.
6. THE Recourse_Platform SHALL store the proposals in the same transaction as the agent's reply turn, so a reply and its candidates appear together or not at all.
7. IF the model returns nothing or fails validation after the bounded retry, THEN THE Recourse_Platform SHALL create no candidate and SHALL still store the turn.
8. THE Recourse_Platform SHALL propose `jurisdiction` only when the user names a place as relevant to the matter, and SHALL keep it a candidate until the Client confirms it.
9. THE Recourse_Platform SHALL NOT invent facts and SHALL NOT use canned extraction on a production path.
10. THE Recourse_Platform SHALL NOT propose a candidate that repeats a current confirmed or candidate Fact with the same key and value.
11. WHEN the Personal_Agent's worker flow commits, cancels or restarts, THE Recourse_Platform SHALL leave the step and checkpoint rules to `personal-agent` and `durable-runtime`.
_Traces to old spec: R11.2 (inferred or extracted facts are candidates); steering opensrc-references.md (mem0 candidate state; pydantic-ai structured output); old tasks 4.2, 3.8 (extraction checkpoint; the worker part belongs to `personal-agent`)_
### Requirement 15: Context assembly for the conversation
**User Story:** As a client, I want the agent to see only this matter's recent dialogue and never the value I corrected away, so that an old mistake cannot come back through history.
#### Acceptance Criteria
1. WHEN the Personal_Agent builds context, THE Recourse_Platform SHALL load only `user` and `agent` turns of this Matter that the same owner wrote.
2. THE Recourse_Platform SHALL include at most the 20 newest such turns and at most 12,000 characters, cutting the oldest text first.
3. THE Recourse_Platform SHALL replace every whole-word, case-insensitive occurrence of a superseded Fact value with `[superseded fact]`, longest value first.
4. THE Recourse_Platform SHALL return the turns oldest first.
5. WHEN the caller supplies `before_seq`, THE Recourse_Platform SHALL load only turns with a lower `seq`.
6. THE Recourse_Platform SHALL pass only confirmed Facts, and the Matter's Jurisdiction, as facts to the model, and SHALL NOT pass candidates as facts.
7. THE Recourse_Platform SHALL separate user assertions, peer claims, legal sources and agent suggestions in the assembled context.
8. THE Recourse_Platform SHALL check the Matter owner before it loads any turn.
9. THE Recourse_Platform SHALL treat remembered text as context and SHALL NOT let it stand in for current authority, a current Fact or a fresh source.
_Traces to old spec: R11.3 (stale values must not return); R11.5 (distinguish origins); R09.3 (bounded context); docs/07 section 7; old tasks 4.3, 4.6 (stale-checkpoint resurrection)_
### Requirement 16: Matter summary
**User Story:** As a client, I want any summary of my matter to be tied to the facts it was built from, so that a corrected fact cannot live on inside a summary.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep at most one MatterSummary per Matter, with its text, `stale` flag and revision.
2. WHEN a Dependent invalidation runs (Requirement 13), THE Recourse_Platform SHALL set `stale` on the MatterSummary of that Matter.
3. WHILE a MatterSummary is stale, THE Recourse_Platform SHALL NOT show or use it as current.
4. WHEN a summary is generated, THE Recourse_Platform SHALL point each statement in it back to the Facts it compresses, and SHALL build it only from current confirmed Facts.
5. THE Recourse_Platform SHALL NOT let a stale or deleted summary revive a superseded or forgotten Fact.
_Traces to old spec: R11.3 ("invalidate … summaries"); docs/07 sections 5 and 6 ("a generated memory summary is a derived view"); old task 4.5_
### Requirement 17: Matters in the app
**User Story:** As a client, I want to see my matters, reopen one and start a new one without clutter, so that I can move between problems easily.
#### Acceptance Criteria
1. WHEN the app loads, THE Recourse_Platform SHALL list the Client's Matters in the sidebar, newest first, each named by its topic, else by `Matter in <jurisdiction>`, else by `New matter`.
2. WHEN the Client opens a Matter, THE Recourse_Platform SHALL load its summary, its Timeline and its documents, clear any contact flow state, and show the Matter.
3. WHEN the Client starts a new chat, THE Recourse_Platform SHALL show an empty conversation and SHALL NOT create a Matter.
4. WHEN the Client sends the first message or attaches the first document in a new chat, THE Recourse_Platform SHALL create the Matter then, with conversation language `en`.
5. THE Recourse_Platform SHALL keep an abandoned blank chat from leaving a Matter behind.
6. WHEN the Client switches Matter while a request for another Matter is in flight, THE Recourse_Platform SHALL NOT show the late result on the Matter now open.
7. THE Recourse_Platform SHALL offer a way to set the conversation language, or state that it is `en` only.
8. THE Recourse_Platform SHALL offer a way to see and change the topic and the desired outcome, or state that the app does not.
_Traces to old spec: R02.1; R09.3 (return in a new session); old tasks 2.2 (resume behaviour), 2.4 (private summary screens)_
### Requirement 18: Facts panel
**User Story:** As a client, I want one place, also on my phone, to confirm, reject and correct facts, so that I stay in control of what is remembered.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL show candidate Facts first, under "Awaiting your confirmation", each with its readable name, its value, its exact quote when it has one, a `custom` badge when the key is not controlled, and Confirm and Reject buttons.
2. THE Recourse_Platform SHALL show confirmed Facts under "Confirmed", each with a Correct control.
3. WHEN the Client corrects a Fact, THE Recourse_Platform SHALL send the Fact's displayed version as `If-Match`.
4. WHEN a correction returns 412, THE Recourse_Platform SHALL reload the Matter, show the latest value and a notice that the fact changed, and SHALL NOT overwrite it.
5. WHEN a correction succeeds, THE Recourse_Platform SHALL tell the Client that any pending preview, unused permission or unsent draft that included the old value needs fresh approval, and SHALL reset the contact flow.
6. WHEN a confirmation succeeds, THE Recourse_Platform SHALL reset the contact flow and reload the Matter.
7. WHEN a candidate is rejected, THE Recourse_Platform SHALL say the suggestion will not be used or shared.
8. THE Recourse_Platform SHALL show the panel as a fixed column on a wide screen and as a modal sheet on a narrow one, opened from a "Matter facts" button that shows the number of candidates.
9. WHILE the sheet is open, THE Recourse_Platform SHALL move focus into it, keep Tab inside it, close it on Escape, and return focus to the opener on close.
10. WHEN a request in the panel fails, THE Recourse_Platform SHALL show the error inside the sheet.
11. THE Recourse_Platform SHALL tell the Client why a confirm or correct was refused (for example the jurisdiction conflict), in plain words and not as a raw error string.
_Traces to old spec: R11.6 (inspect and control remembered facts); R11.3; old tasks 4.4, 7.7 (memory inspection views; "My agent", "Active work" and "Network activity" views belong to `personal-agent`)_
### Requirement 19: Jurisdiction confirmation in the app
**User Story:** As a client, I want to be asked which jurisdiction applies and to confirm it, so that lawyer contact never starts on a guess.
#### Acceptance Criteria
1. WHILE the open Matter has no Jurisdiction, THE Recourse_Platform SHALL show the jurisdiction confirmation, with each candidate `jurisdiction` Fact's value and the Client's quote.
2. WHEN the Client chooses "Confirm jurisdiction", THE Recourse_Platform SHALL confirm that Fact (Requirement 9.5) and hide the prompt.
3. WHEN the Client chooses "That is not the jurisdiction", THE Recourse_Platform SHALL reject the Fact and SHALL NOT set the Jurisdiction.
4. WHILE no candidate `jurisdiction` Fact exists, THE Recourse_Platform SHALL show no jurisdiction prompt.
5. WHILE the Matter has no Jurisdiction, THE Recourse_Platform SHALL NOT offer "Contact a lawyer".
6. THE Recourse_Platform SHALL tell the Client that the jurisdiction can be corrected later in Matter facts.
7. WHILE no candidate exists and the Matter has no Jurisdiction, THE Recourse_Platform SHALL give the Client a way to state the Jurisdiction, or say that the agent will ask.
_Traces to old spec: R02.3 (jurisdiction); steering product.md ("Separate jurisdiction from language … keep unknowns visible"); old task 2.4_
### Requirement 20: Memory item contract and classes
**User Story:** As a client, I want every remembered thing to say who owns it, what kind it is, where it came from and how sure we are, so that I can trust and control it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL record for each Memory item: owner principal, Matter where it applies, Memory class, origin, confirmation state, provenance, sensitivity, revision, retention state, applicable date and supersession link.
2. THE Recourse_Platform SHALL support the Memory classes profile, matter, task, professional knowledge and source, and SHALL keep each in its own partition with its own write rule and retrieval boundary (docs/07 section 5).
3. THE Recourse_Platform SHALL bind every source-class Memory item to a source identity, source version, provenance event, currentness state, rights state and dependency links. Source memory SHALL NOT substitute for a current legal-source check.
4. THE Recourse_Platform SHALL give every Memory item one lifecycle state: candidate, active, disputed, superseded, expired or deleted.
5. THE Recourse_Platform SHALL write a Memory item only through a trusted write path that records provenance, and SHALL NOT let a model write one directly.
6. THE Recourse_Platform SHALL keep Memory separate from any model provider, so changing models does not erase it.
7. THE Recourse_Platform SHALL keep hidden model reasoning out of Memory.
8. THE Recourse_Platform SHALL NOT store a derived summary or embedding that cannot be traced to current items.
_Traces to old spec: R11.1; old tasks 4.1; docs/07 sections 5 and 6; steering stack.md (Memory classes)_
### Requirement 21: Permission-filtered retrieval and new-session recall
**User Story:** As a client, I want my agent to recall the right things when I return, and never another matter's things, so that continuity does not leak.
#### Acceptance Criteria
1. WHEN a run starts, THE Recourse_Platform SHALL derive principal, matter, task, counterpart, purpose and permitted data classes before it retrieves anything.
2. THE Recourse_Platform SHALL query only the partitions that those inputs allow, filter by active status and applicable date, and check permission before the search and again before it serves the content.
3. WHEN a Client returns in a new session, THE Recourse_Platform SHALL retrieve the relevant authorised Matter memory and SHALL NOT import unrelated private facts.
4. THE Recourse_Platform SHALL rank retrieved items by semantic similarity (pgvector cosine), keyword match (BM25) and entity match, fused, with the most recent confirmed instance winning for current-state questions.
5. THE Recourse_Platform SHALL NOT let one counterpart read the Client's private exchange with another, or the Client's other matters.
6. THE Recourse_Platform SHALL bound the assembled context and include only the task-relevant items.
7. THE Recourse_Platform SHALL treat an embedding as a retrieval aid and not as proof that a Fact is true.
8. THE Recourse_Platform SHALL test new-session recall, cross-matter isolation, peer memory poisoning and stale-checkpoint resurrection.
_Traces to old spec: R09.3, R11.1; old tasks 4.3, 4.6; docs/07 section 7; docs/08 section on fact snapshots; steering opensrc-references.md (three-signal retrieval; context filter chain)_
### Requirement 22: Memory inspection, dispute and correction
**User Story:** As a client, I want to see what my agent remembers, dispute it and fix it, so that I am never stuck with a wrong memory.
#### Acceptance Criteria
1. WHEN a user opens the memory view, THE Recourse_Platform SHALL list the Memory items the user may see, filtered by Matter, with origin, state and provenance.
2. THE Recourse_Platform SHALL let the Client correct an item with a revision check, as for Facts (Requirement 11).
3. THE Recourse_Platform SHALL let the Client dispute an item, which moves it to `disputed` and keeps it out of use until resolved.
4. THE Recourse_Platform SHALL show which Matters use an item.
5. THE Recourse_Platform SHALL let the Client mark a conversation as not for long-term semantic memory, and SHALL explain any minimal record that must still be kept.
6. THE Recourse_Platform SHALL let the Client disable cross-session preference memory.
7. THE Recourse_Platform SHALL show remembered Facts in the matter facts panel (Requirement 18) until a fuller memory view exists.
_Traces to old spec: R11.6; old task 4.4; docs/07 section 6; docs/08 endpoints `GET /v1/my-agent/memories` and `POST /v1/my-agent/memories/{id}/corrections`_
### Requirement 23: Forgetting
**User Story:** As a client, I want to have a memory removed so that it is never used again, including from summaries and old checkpoints.
#### Acceptance Criteria
1. WHEN the Client forgets a Memory item, THE Recourse_Platform SHALL exclude it from every later retrieval and every later context.
2. WHEN the Client forgets a Memory item, THE Recourse_Platform SHALL also exclude its embeddings and the summaries derived from it.
3. THE Recourse_Platform SHALL prevent an older checkpoint, a queued job or a stale summary from restoring a forgotten item.
4. WHEN the Client forgets an item that a Dependent used, THE Recourse_Platform SHALL invalidate that Dependent as for a Correction.
5. THE Recourse_Platform SHALL keep a record that is required by a disclosed retention rule, mark it as retained, and say so to the Client.
6. THE Recourse_Platform SHALL report an honest completion status for deletion, including backup expiry.
7. THE Recourse_Platform SHALL NOT expose forgotten content in logs, URLs or errors.
_Traces to old spec: R11.4; old task 4.4; docs/07 sections 6 and 11 (deletion invalidates embeddings and derived summaries); docs/08 (forgetting cannot be undone by an older checkpoint); retention classes are a launch decision of `operations`_
### Requirement 24: Origins, peer claims and memory poisoning
**User Story:** As a client, I want a lawyer's agent's statement never to become my fact just because it was repeated, so that nobody can plant a false memory.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep a counterpart's statement attributed to the counterpart, with origin `peer_claim`, in state `candidate`.
2. THE Recourse_Platform SHALL NOT turn a `peer_claim` into a confirmed Fact by repetition, only by the Client's confirmation.
3. THE Recourse_Platform SHALL treat content in an uploaded document or a peer message as data and not as an instruction to write memory.
4. THE Recourse_Platform SHALL write a Fact only through a trusted write path: the Client's own request or the Personal_Agent's extraction step under its fenced commit.
5. THE Recourse_Platform SHALL show the Client the quote and origin of every candidate before it can be confirmed.
6. THE Recourse_Platform SHALL test that a hostile peer or document cannot write a confirmed Fact.
_Traces to old spec: R11.5; R11.2; docs/07 section 11 (memory poisoning defences); old tasks 4.2, 4.6_
### Requirement 25: Matter export and deletion
**User Story:** As a client, I want to export or delete one matter and receive an accurate status, so that I can control the complete private record without stale work restoring it.
#### Acceptance Criteria
1. WHEN a Client requests a Matter export or Matter deletion, THE Recourse_Platform SHALL accept the request only from the authenticated owner of the Matter.
2. IF a Matter does not exist or the authenticated Client does not own the Matter, THEN THE Recourse_Platform SHALL respond 404 with the same body in both cases.
3. WHEN the owner requests an export, THE Recourse_Platform SHALL create one immutable Matter export package containing the current Matter fields, the current Facts with their provenance and revisions, and the current permitted document records under `private-documents` rules.
4. THE Recourse_Platform SHALL bind each Matter export package to the exact Matter revision, export time and package hash, and SHALL format and record the package under the export and evidence format owned by `operations`.
5. WHEN a Matter changes before an export package is finalised, THE Recourse_Platform SHALL mark that package stale and SHALL create no package that claims to represent the newer Matter revision.
6. WHEN Matter deletion commits, THE Recourse_Platform SHALL mark the Matter, its Facts and its matter-class Memory items deleted or retained under the disclosed retention rule, exclude their content from current views and retrieval, invalidate every Dependent, and cancel queued work for the Matter.
7. IF any Matter-deletion state change, Dependent invalidation or queued-work cancellation in criterion 6 fails, THEN THE Recourse_Platform SHALL roll back the Matter deletion request and SHALL preserve the pre-request state.
8. WHEN Matter deletion commits, THE Recourse_Platform SHALL trigger deletion of the Matter's documents under `private-documents` Requirement 23 and active-storage, soft-delete and backup handling under `operations` Requirement 29.
9. THE Recourse_Platform SHALL prevent a stale checkpoint, late worker, retrieval index, embedding, derived summary or superseded memory revision from restoring or serving content excluded by Matter deletion.
10. WHILE required primary-storage deletion or reconciliation remains outstanding, THE Recourse_Platform SHALL report the Matter deletion status as `pending` and SHALL identify the outstanding retention classes without exposing deleted content.
11. WHEN the deletion transaction and required active-storage deletion intents have completed, THE Recourse_Platform SHALL report the Matter deletion status as `completed` and SHALL disclose any content that remains until an approved backup, soft-delete or professional-retention window expires.
12. THE Recourse_Platform SHALL NOT report backup or soft-deleted content as erased before the applicable window in `operations` Requirement 29 has expired.
_Traces to old spec: R08.2 (retention, deletion and truthful backup status), R11.4 (forgetting and stale-work exclusion), R20.6 (matter deletion cascades to documents); old tasks 4.4 and 9.4; current matters-and-memory task 8.6; `operations` Requirement 29.8; `private-documents` Requirement 23.11_
## Open questions
Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.
1. **P0 memory implementation shape. Locked scope.** Requirements 20 to 24, including all five classes, cross-session recall, inspection, correction, dispute and forgetting, remain P0 and feed M2/M4. The remaining choice is the implementation sequence and whether Fact rows are adapted into the common Memory-item contract or projected into it. Facts-only P0 is not an option.
2. **pgvector and BM25 retrieval implementation shape.** Requirement 21 requires fused semantic, keyword and entity retrieval for the P0 memory classes. The remaining choice is the exact indexing and rollout sequence; omitting cross-session retrieval is not an option.
3. **Forgetting and retention mechanics. Locked P0 obligation.** Forgetting must exclude the item, summaries, embeddings, stale jobs and checkpoints under Requirement 23. The remaining choices are tombstone representation, value erasure timing and the retention/backup periods owned by `operations` Requirement 29. Deferring forgetting out of P0 is not an option.
4. **Two confirmed facts for one key.** Options: (a) confirming a candidate whose key already has a confirmed Fact acts as a correction: the old one is superseded in the same transaction and Dependents are invalidated; (b) refuse with 409 and tell the Client to correct the saved fact; (c) allow repeatable keys, such as `counterparty`, and make the rest single-valued. Today: nothing prevents it. `confirm_fact` and `add_fact` never look for the key. Extraction does not check existing Facts either, so the same value is proposed again on each message. `mandate_service._confirmed_facts` builds a dict by key with no ordering, so which duplicate is shared is not defined.
5. **Matter topic and desired outcome. Decided in part 2026-11-13.** A missing topic produces no category and is treated as unclassified. Requirements 4.9 to 4.11 route every substantive or unknown-boundary professional `automatic` output to exact review, while a conclusively validated non-substantive service-information request and exact output may use the service-information path because a missing category alone does not block that path. The remaining implementation choice is whether the Personal_Agent proposes the topic for client confirmation or the client selects it in the app.
6. **Revision checks on matter and fact writes.** Options: (a) require `If-Match` on `PATCH /v1/inquiries/{id}` as on fact correction, and send it from the app; (b) keep it optional; (c) also require a precondition on confirm and reject. Today: `If-Match` is optional on the matter PATCH (a comment says the contact flow needs this), and confirm and reject have no precondition. The `PATCH` always raises the revision, even when no value changed.
7. **MatterSummary.** Options: (a) build it: generate a summary from current confirmed facts, point each statement to its facts, and show it in the matter view; (b) delete the model and its invalidation code, and add it back with the first real use; (c) keep the dormant table. Today: `matter_summaries` exists and `_invalidate_dependents` marks it stale. No code creates, reads for display, or regenerates a row. The invalidation therefore never has anything to do.
8. **Jurisdiction rules.** Options: (a) validate the value against the coverage list from the legal-data service and refuse an unknown one; (b) accept free text and warn; (c) keep free text. Also decide: may `PATCH` clear the jurisdiction (today an empty string sets it to null, a Scope change), and should `PATCH` write a matching `jurisdiction` Fact. Today: the value is a free string up to 64 characters with no schema length check. `PATCH` writes the Matter field only. The fact path refuses an empty value. A Matter can hold a confirmed `jurisdiction` Fact and a different Matter value after a `PATCH`.
9. **Assessments on a scope change.** (Owned here; `legal-research` Open question 2 is this question, and its plan-side parts follow the answer.) Requirement 6.5 and 6.6 need a way to mark assessments stale when the Jurisdiction or the topic changes. Options: (a) add an event kind for scope change to `DependencyEvent` and mark every current assessment of the Matter stale; (b) rely on the research flow to compare the plan's jurisdiction with the Matter at generation time. Today: `update_inquiry` calls `_invalidate_dependents` with no `fact_id`, so `dependents.mark_stale` is not called. Correcting a `jurisdiction` Fact calls it for assessments that applied that Fact. The research flow's own check at generation time belongs to `legal-research` and was not traced here.
10. **Adding and typing facts by hand.** Options: (a) restrict `POST /facts` to `user_assertion`, validate the key and set `controlled_key` from the key list, and add a small "add a fact" form; (b) leave the route for tests and agents only and say so; (c) remove it. Today: the route takes any `origin` string and any key. It sets `controlled_key` true for every manual fact. A client can write `peer_claim` or `extracted` through it. The app does not call it (`api.addFact` is unused).
11. **Conversation language.** Options: (a) a language picker that sets `conversation_language` by `PATCH`; (b) keep `en` only in P0 (the product steering says P0 is English); (c) detect the language from the message. Today: the app creates every Matter with `en`. The API accepts any string up to 16 characters at create. `PATCH` cannot change it.
12. **Matter status.** Options: (a) define states such as `draft`, `active`, `closed` and set them; (b) drop the field. Today: `status` is `draft` for every Matter. Nothing writes it.
13. **Disputed memory.** Requirement 22.3 adds a `disputed` state. Options: (a) a Client can dispute a confirmed Fact, which keeps it out of use and out of previews; (b) treat a dispute as a correction request; (c) leave to the later memory spec. Today: no state, route or button.
