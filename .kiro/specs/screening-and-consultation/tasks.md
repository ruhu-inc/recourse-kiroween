# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. That covers the screening state machine, the package, the client's screening consent, the screener's decisions, the inbox, expiry and withdrawal, and the helper `substantive_access` with its three callers. Under the corrected requirements that matter-and-recipient helper is status only and authorises nothing; task 1.4 builds the authoritative Gate on the exact attempted access and the separate Substantive consent. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
The work falls in four parts: close the gaps in the built gate (groups 1 and 2), put screening in front of people (groups 3 and 4), build the consultation workflow and export (groups 5 to 10), and write the acceptance journey (group 11). The consultation tasks (group 5) need a shape decision first (Open question 7). Until it is answered, they describe the work in terms that hold under every option. Open questions 1, 2, 4, 5, 6, 9, 10, 12 and 14 were decided on 2026-11-12; the tasks below state those decisions and carry no block label for them.
## Tasks
- [ ] 1. Tighten the substantive gate
  - [ ] 1.1 Bind a Clearance to the matter's current package
    - In `screening._screening_ok`, rebuild the package hash from the stored parties and the matter's current topic, and treat a cleared Screening whose hash differs as not current. Alternatively, mark cleared Screenings for the matter `withdrawn` with reason `superseded_by_change` in `inquiry_service._invalidate_dependents` when the topic changes. Pick the first: it needs no write on the matter path and it closes the gate on the next read.
    - Add a test: clear, change the topic, `substantive_access` is not allowed; restore it, and decide whether the old Clearance stays valid (it must not: a new decision is required).
    - _Requirements: 9.2, 12.4_
    - _Old task: 8.10_
  - [ ] 1.2 Re-check the Screener's authority when the gate runs
    - In `_screening_ok`, require that `decided_by_user_id` still holds `conflict_screen` for the Recipient (`authority.can_act_for_agent`). Treat a lost permission as not cleared.
    - Add a test: remove the membership permission after clearing and the gate closes. A restored permission reopens the gate, because the check reads live state.
    - _Requirements: 9.4, 12.4_
    - _Old task: 8.10_
  - [ ] 1.3 Run the screening sweep from the worker
    - Call `screening.expire_due` from the worker sweep that runs `task_service.expire_due_tasks` (`app/workers/service.py:253`), with its own session and commit, and log only counts.
    - Add a test that a lapsed `requested` Screening becomes `expired` after the sweep and that the sweep never writes any other state.
    - _Requirements: 8.2_
    - _Old task: 8.10_
  - [ ] 1.4 Build the Substantive consent record and the exact Gate (decided: open question 1)
    - Decided 2026-11-12: a general mandate is not Substantive consent. After a current Clearance, the client creates a separate Substantive consent that names the exact Matter and Recipient and binds the permitted purpose, fields, fact keys, file and excerpt ids, Package hash, Package revision and expiry. Add the record (new id, revision and hash each time), its preview-and-approve flow and its revoke route, with a migration. Revoking it does not touch the Screening. A Screening consent, a mandate preview, a general mandate, a final-package approval, a review approval or a policy publication is never read as Substantive consent, and a consent is never reused for a new purpose, field, fact key, file, excerpt, package hash, package revision, Recipient or Matter.
    - Expose one authoritative Gate operation that receives the Attempted access and returns `allowed`, `screening_ok`, `consent_ok`, the matched Screening and consent revisions and reason codes. `allowed` is true only when both halves are true and both records cover every element of the Attempted access; it is false when the Attempted access lacks a Matter, Recipient, purpose or package revision the action needs. Read live rows and database time on every call (fix the date-string compare) and cache nothing. A revoked or expired consent closes the Gate at once, even under a current Clearance.
    - Reduce `substantive_access(matter, recipient)` to non-authoritative UI status. No request flag, header, peer-supplied value or two-identifier helper opens the Gate. The consumers call the Gate with the exact Attempted access: `professional-agent-runtime` task 19, `private-documents` task 11.1 and `consent-and-agent-network` tasks 8.2 and 8.3.
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.7, 11.8, 12.1, 12.2, 12.5, 12.6, 12.12_
    - _Old task: 8.10_
  - [ ] 1.5 Test the gate with generated cases and label B09 to B12
    - Add Hypothesis tests for properties 1 to 8 in `design.md`: states, actors, clocks and operation ids.
    - Name or mark the existing tests with B09, B10, B11 (once built) and B12, and add a test per invalidation in 1.1 and 1.2. Replace the weak `test_pre_screening_uploads_stay_owner_scoped` with one that attempts a document read from a Recipient.
    - _Requirements: 1.5, 1.6, 4.2, 4.3, 5.1, 5.9, 5.6, 8.1, 8.7, 9.2, 9.4, 12.2, 12.3_
    - _Old task: 8.10_
  - [ ] 1.6 Record immutable package membership and the exact access decision for files and excerpts
    - When the client approves sharing a file or an excerpt with a named Recipient, record the immutable package membership (which versions and excerpts, for which Recipient, purpose, Package hash and revision) and the exact access decision. This feature owns that record and the consent; `private-documents` task 11.1 builds the Recipient read that consumes it and creates no membership of its own. Task 9.1 then builds the sharing workflow on the completed reader.
    - Depends on 1.4.
    - _Requirements: 22.8_
    - _Old task: 8.10_
- [ ] 2. Tell the client the truth about a held request
  - [ ] 2.1 Add a held-for-screening outcome (decided: open question 5)
    - Hold a request that carries client facts to a Recipient without Substantive access under the client's principal, call no model for it and show its facts to no firm staff. Do not hold a request that carries no client facts, files or substantive purpose.
    - In `processor._record_outcome_turn` and the job outcome map, write a distinct event kind when the decision carries `screening_required`, with text that says the request is waiting for conflict screening and exact consent and what the client can do next: approve a screening package, give exact Substantive consent, or withdraw. Add the kind to the client's `turnContent` and to the neutral-update fallback (`personal-agent` task 8.4 renders it). Emit the `held_request_waiting` notification event (task 4.5).
    - Keep `declined` for a real decline.
    - _Requirements: 10.5, 13.1, 13.2, 13.3, 13.4_
    - _Old task: 8.10_
  - [ ] 2.2 Queue a held request automatically whenever the Gate opens (decided: open question 5)
    - Decided 2026-11-12: the client does not resend. Emit the same idempotent Held-release outbox intent for every committed state change that turns the exact Gate from closed to open: a current Clearance decision, fresh Substantive consent, restored `conflict_screen` permission, restored active Recipient status, or any later Gate-opening transition. The screening and consent transactions emit directly; the permission write in `identity-and-organisations` task 2.1 and the resume/lift status writes in `professional-presence` tasks 4.2 and 4.3 call the same intent service when their change opens the Gate.
    - Add `reconcile_held_requests` as a bounded recurring backstop over every non-terminal held request. Configure its interval at no more than five minutes. If a Gate-opening transition happened outside the screening or consent transaction, or direct emission was missed or failed, the next pass emits the same intent under the same idempotency key. Reconciliation never creates a second release identity and never bypasses the dispatcher.
    - Process the intent through the fenced outbox dispatcher from `durable-runtime` group 3. Under the claim fence, revalidate the immutable entry grant or mandate, current Clearance, exact consent, task state, cancellation, expiry and budget immediately before commit. Expose or copy only the subset the Clearance and consent cover; every unconsented field, fact, file and excerpt stays in owner-scoped quarantine.
    - Materialise exactly one Recipient message, inbox receipt, processing job and `request_sent` event under the held request's original `(thread_id, client_message_id)`, then issue one logical wake. Reuse the budget reservation made at hold time and never charge release again. Duplicate transition events, reconciliation, dispatcher retries and competing workers converge on that result.
    - Withdrawal, mandate or grant revocation, task cancellation and authority expiry mark the held request terminal. Immediate emission, reconciliation and a worker that claimed before the terminal transition must all reject release at the guarded commit. A valid transient failure remains retryable under the original intent identity.
    - Add service and integration tests for each Gate-opening source, a missed-emission recovery within the configured five-minute bound, duplicate and concurrent release attempts, one Original-identity materialisation and one budget charge, and revocation, cancellation and expiry races between claim and commit. The cross-store API regression is owned with `consent-and-agent-network` task 8.3.
    - Cross-spec prerequisite: `durable-runtime` group 3 must provide the outbox claim, lease, fence, retry and receipt before this release path can finish.
    - _Requirements: 10.8, 13.5, 13.7, 13.8, 13.9, 13.10, 13.11, 13.12, 13.13_
    - _Old task: 8.10_
  - [ ] 2.3 Keep confidential content off every Recipient surface until the Gate opens (decided: open question 14)
    - Decided 2026-11-12. Keep detailed text, facts, files and substantive package content that arrive through a peer entry or a direct professional entry in sender-principal, owner-scoped quarantine: a `held_requests` row under the client's principal, keyed by the same `(thread_id, client_message_id)`. The Held send intent stores the Original intent identity but no sensitive payload. Before the Gate opens, an optional Recipient queue reference is random and content-free; no Recipient-owned message, inbox receipt, processing job, index, model context or staff view stores the payload, and no consultation package field reaches a Recipient surface.
    - Today `inbox.stage_message` writes the facts block into the Recipient-owned message first. Store it with the sender instead and create the Recipient message, receipt and job only through the fenced release in task 2.2. Update `professional_agent` to read the released facts from the authorised stored location and re-check at every protected point and guarded commit. Copy no held narrative into a screening notice, opaque reference or screening package. The send-path side and cross-store API regression are owned by `consent-and-agent-network` task 8.3.
    - Add generated-marker isolation tests that search every Recipient store and model context before release and prove only one sender quarantine payload and one opaque, content-free intent exist. Add release tests that prove only the consented subset crosses the boundary under the Original intent identity, and that revoked, cancelled or expired terminal work cannot be revived by an immediate trigger, reconciliation or a stale claimed worker.
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.7, 13.6, 13.8, 13.11, 13.12, 16.8_
    - _Old task: 8.10_
- [ ] 3. Put screening in front of people
  - [ ] 3.1 Add the screening types and calls to the client library
    - In `frontend/src/lib/api.ts`, add types and functions for preview, request, list, get, withdraw, inbox and decision. Do not log or store party names outside component state.
    - _Requirements: 7.5_
    - _Old task: 8.10_
  - [ ] 3.2 Build the client's screening step
    - In the contact flow, after the client picks a Recipient: enter parties and roles, preview what is shared and what is excluded, approve with a fresh `client_request_id`, show the status per Recipient with a neutral `unavailable`, and a withdraw control. Say plainly that screening is not engagement. Ask only minimal party questions before the Gate opens.
    - After a Clearance, add the exact Substantive consent step of task 1.4: preview the Matter, Recipient, purpose, fields, fact keys, files and excerpts, package revision and expiry, then approve or revoke. When a Screening, Clearance or consent is invalidated for a recipient-side reason, show only the fixed label `Access needs fresh screening or consent`.
    - Show the held-request message from 2.1 when it exists.
    - _Requirements: 2.1, 2.5, 3.3, 7.1, 7.2, 7.5, 7.6, 7.8, 8.3, 10.6, 11.1, 13.4_
    - _Old task: 8.10_
  - [ ] 3.3 Build the screener's inbox and decision screen
    - In the professional console, for users with `conflict_screen`: list the inbox with counts only, open a package, show the expiry and revision, and decide with `expected_revision`, an `operation_id`, a reason code and validity days. Show refusals as text.
    - _Requirements: 5.1, 5.3, 5.4, 5.5, 6.1, 6.2, 6.3, 6.8_
    - _Old task: 8.4, 8.10_
  - [ ] 3.4 Replace the stale gating text
    - Change the text at `frontend/src/lib/api.ts:318` to `:326` and `frontend/src/preview/fixtures.ts:150` so they say the gate exists and name the two steps, not "until … built (task 8.10)". Check `capabilities.substantive_responses().detail` (`reply_scope.SUBSTANTIVE_BLOCKED`) for the same text.
    - This is the same stale text as `professional-agent-runtime` Open question 16. Do it once.
    - _Requirements: 12.11_
    - _Old task: 8.10_
  - [ ] 3.5 Add frontend tests
    - The client step (preview, approve, neutral conflict, withdraw) and the screener screen (inbox shows no names, decision sends the revision and operation id). A test that no party name is written to the console or a URL.
    - _Requirements: 6.2, 7.2, 7.5, 7.7_
    - _Old task: 8.10_
- [ ] 4. Settle the screening policy questions
  - [ ] 4.1 Record the scope of a Clearance (decided: open question 2)
    - Decided 2026-11-12. The Screener records the permitted intake purpose, roles, field or data classes, whether files are allowed and the expiry. Add those fields to the decision and the Screening with a migration, and enforce them in the Gate of task 1.4: `screening_ok` is false when the Clearance no longer matches the Matter's current package, purpose or intake scope. The exact Substantive consent may narrow that scope and cannot widen it. Add B11.
    - _Requirements: 12.3, 12.4_
    - _Old task: 8.10_
  - [ ] 4.2 Refuse a decision by the requesting client (blocked: open question 3)
    - In `screening.decide`, refuse when the decider owns the matter, if the answer is (a) or (c). Add a test with a user who owns both the matter and the Recipient agent.
    - _Requirements: 5.1_
    - _Old task: 8.10_
  - [ ] 4.3 Allow a fresh request after a terminal result, with new records (decided: open question 4)
    - Decided 2026-11-12. A client may create a fresh Screening after a conflict, revocation, withdrawal or lapse, and a fresh Substantive consent only after a fresh Clearance. The new records have new ids, revisions and hashes; no prior grant revives, counts or is reused. Return a neutral result.
    - In `request_screening`, enforce Screening uniqueness for each `(Matter, Recipient, Package hash)` among open and cleared records, including under concurrent requests (a database constraint, with a two-session test).
    - _Requirements: 3.8, 7.3, 8.10_
    - _Old task: 8.10_
  - [ ] 4.4 Audit Screener reads (open question 12 decided in part)
    - Decided in part 2026-11-12: record every Screener package read in a private audit record with ids and no names. Add a `screening_reads` table written by `screener_view`. Screening rows follow the retention class of `operations` Requirement 29 (its task 13.1); the period itself is still the owner's and counsel's decision, so set no period here.
    - _Requirements: 6.6_
    - _Old task: 8.10_
  - [ ] 4.5 Emit the events that notify the Screener side and the client (decided: open question 6)
    - Decided for P0 on 2026-11-12: notices are the durable, content-free in-app notification of `operations` Requirement 35. Email stays unavailable until an SES sender, an outbox receipt and live evidence exist.
    - Emit one domain event for each change a person must see: `screening_requested`, `screening_decided`, `consent_needed`, `held_request_waiting`, `held_request_released`, `held_request_expired`, `consultation_delivered` and `consultation_decided`. Each carries a protected object id, a safe status code and a stable deduplication key (event kind, object id, revision), and no party name, matter detail, fact, document name, draft or package content. Call the writer of `operations` task 17.2 in the same transaction or through an outbox intent; define no second notification table.
    - _Requirements: 6.7_
    - _Old task: 8.10_
- [ ] 5. Build the consultation workflow
  - [ ] 5.1 Add the consultation tables and states (blocked: open question 7)
    - Add the package, request and decision records and the lifecycle in `design.md`, with a migration. Keep the state machine in one module with a transition table, a revision on each move and append-only events, as `screening.py` does.
    - Make the Recipient, fields, purpose and revision part of the package hash.
    - _Requirements: 15.2, 15.6, 18.1_
    - _Old task: 8.1, 8.3_
  - [ ] 5.2 Prepare the brief privately
    - Add a service the Personal_Agent calls to build the brief from current confirmed facts and open questions, stored on the client side only. It must exclude candidate and superseded facts and must not appear in any Recipient view.
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.7_
    - _Old task: 8.7_
  - [ ] 5.3 Preview and approve the final package
    - Add the preview, approve, decline and withdraw routes. Approval takes only the hash and the client's id from the request, rebuilds the package under the matter lock, checks the gate, and commits the approval with the outbox intent in one transaction. Invalidate an open approval on a fact correction or a Recipient change (extend `inquiry_service._invalidate_dependents`).
    - _Requirements: 14.6, 15.1, 15.2, 15.3, 15.4, 15.5, 15.7, 15.8_
    - _Old task: 8.1, 8.2_
  - [ ] 5.4 Deliver the approved package through the outbox (blocked: `durable-runtime` open question 4)
    - Decided for P0 on 2026-11-12 (Open question 9): the approved package lands in the Recipient's console only after the Gate holds. Email is a content-free optional notice once an email sender exists; calendar booking stays deferred and no consultation decision creates a booking.
    - Add the outbox event type, a stable action identity from the package hash and Recipient, and the fenced dispatch step that revalidates approval, the Gate, Recipient status, cancellation and hash, writes the package into the Recipient's inbox and records a receipt. Reconcile uncertain delivery under the original identity. Before the Gate holds, store no package field, source reference, fact, file, excerpt or narrative on a Recipient surface; only an opaque held reference may sit in a delivery queue. Emit `consultation_delivered` (task 4.5).
    - Needs the dispatcher from `durable-runtime` task 3 (its Open question 4), which is still open.
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.5, 16.6, 16.7, 16.8_
    - _Old task: 8.3_
  - [ ] 5.5 Build the professional's inbox and decision (blocked: open question 8)
    - Add the inbox and the decision route: accept, decline or request information, bound to the package hash and revision and the deciding permission. Refuse when the package, the gate or the decider's authority changed. Require a person to accept. Only a currently authorised assigned professional for the Recipient may decide; an unauthorised caller, or a Recipient owner that cannot be resolved, gets 404 with no decision, no event and no status detail. Emit `consultation_decided` (task 4.5). Write the decision and the client event in one transaction.
    - _Requirements: 17.1, 17.2, 17.3, 17.4, 17.5, 17.6, 17.7, 17.8, 17.9, 17.10_
    - _Old task: 8.4, 8.7_
  - [ ] 5.6 Write the status and the timeline events
    - Add the terminal statuses and their client text. Show who stands behind each, what is outstanding and what the client can do next. Show every status with the Recipient's safe display name, handle and "AI agent for <owner>", or the human decider's safe display name; when a name cannot be resolved, suppress the identity and any derived detail and never show an account id, auth subject or guessed name. Add the event kinds to the matter timeline and to the client's neutral-update fallback.
    - _Requirements: 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 18.7, 18.8, 18.9, 18.10_
    - _Old task: 8.3, 8.7_
  - [ ] 5.7 Implement the exception branches
    - Reviewer silence and backup routing, fact correction, expiry, revoked reviewer, policy change, cancellation, restart and uncertain delivery, each with its specified status. Silence never approves. A changed, withdrawn, no-longer-current or no-longer-applicable cited legal source blocks release, invalidates the dependent package and review, and needs a new assessment and package revision with fresh approval. A client who stops responding gets no more than the configured reminder maximum, after which the unresolved work expires with an unresolved status.
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 19.5, 19.6, 19.7, 19.8, 19.9, 14.5_
    - _Old task: 8.8, 8.5_
  - [ ] 5.8 Report the consultation capability
    - Add a capability entry that is `blocked` until the dispatcher and the Recipient inbox are configured, and names what is missing. It must not report `ok` from a setting alone.
    - _Requirements: 16.3, 24.3_
    - _Old task: 8.7_
  - [ ] 5.9 Test the consultation workflow
    - Properties 10, 11 and 12: exact approval, single delivery under retries and competing workers, truthful status. Tests for duplicate confirmation, timeout, changed Recipient, restart mid-dispatch, revocation before and after dispatch, and no engagement or booking record from any status.
    - _Requirements: 15.2, 15.4, 16.2, 16.4, 16.6, 18.2, 18.3, 18.4, 19.6_
    - _Old task: 8.5, 8.8_
- [ ] 6. Build the consultation screens
  - [ ] 6.1 Build the client's package approval and status
    - Show the Recipient, exact fields, purpose and revision; approve, decline or withdraw; show the terminal status with the Recipient's name, handle and "AI agent for <owner>". Never use "booked", "engaged" or "delivered" before the status says so.
    - _Requirements: 15.1, 15.5, 15.8, 18.5, 18.6, 18.9_
    - _Old task: 8.1, 8.7_
  - [ ] 6.2 Build the professional's consultation inbox and decision screen
    - List requests with the approved package only; accept, decline or request information, with the reason code and the package revision shown. Show a refusal as text.
    - _Requirements: 17.2, 17.3, 17.6, 17.7_
    - _Old task: 8.4_
- [ ] 7. Build the P0 manual export
  - [ ] 7.1 Add the export record and route (blocked: open question 11)
    - Export an approved package only: check the client approval for the Recipient, the gate and each source's rights; include artifact revisions, hashes, source identities and versions and the manifest; write an export record with the exporter and time; mark earlier exports superseded when the package is.
    - _Requirements: 20.1, 20.2, 20.3, 20.4, 20.5, 20.6, 20.7_
    - _Old task: 8.6_
  - [ ] 7.2 Build the export screen (blocked: open question 11)
    - Show what will be exported, to whom, and that the platform cannot see what happens next. Label the status `exported`.
    - _Requirements: 20.1, 20.5_
    - _Old task: 8.6_
  - [ ] 7.3 Test the export
    - Refuses an unapproved, superseded, withdrawn or gate-closed package; contains only the approved package; exact revisions; no `delivered` value.
    - _Requirements: 20.1, 20.2, 20.3, 20.5, 20.6_
    - _Old task: 8.6_
- [ ] 8. Build the contract-to-opinion review package
  - [ ] 8.1 Bind the package to document versions, readings and the assessment
    - Include the document version ids, the selected reading ids and the assessment version in the package hash. Bind the professional's review approval to them. Recheck the cited sources after the review wait.
    - Needs `private-documents` and `legal-research` services for the ids and the recheck.
    - _Requirements: 21.1, 21.2, 21.3, 21.4, 21.7_
    - _Old task: 8.9_
  - [ ] 8.2 Restart on a corrected document
    - A document correction, a changed reading or a changed assessment invalidates the package approval and the review and starts a new revision that needs new approval. Show a partial review as partial.
    - _Requirements: 21.5, 21.6, 19.8, 19.9_
    - _Old task: 8.9_
- [ ] 9. Build the sharing of files and excerpts (retained P0 scope; open question 13 chooses the implementation shape only)
  - [ ] 9.1 Build the sharing workflow on the guarded reader
    - File and excerpt sharing is P0. The order is fixed: task 1.6 records the immutable package membership and the exact access decision, `private-documents` task 11.1 builds the guarded Recipient read, and this task builds the workflow on top: let the client select versions or excerpts for a named Recipient in the final package, and show what is shared.
    - Require the Gate before every Recipient read and limit reads to the versions inside the approved package. When the client withdraws a file or excerpt, deletes its document or supersedes its version, stop Recipient access at once; a summary, an embedding, a cached link or a stale job never revives it. Treat file content as data: a document changes no package, Gate or approval. Put nothing derived from another client (identity, matter, party, fact or anonymised reference) in a package, notice, status, audit display or explanation.
    - Needs task 1.6 and `private-documents` task 11.1.
    - _Requirements: 22.1, 22.2, 22.3, 22.4, 22.5, 22.6, 22.7_
    - _Old task: 8.10_
- [ ] 10. Build the direct entry path (decided: open question 10)
  - [ ] 10.1 Compose the Gate with direct client chat
    - Decided 2026-11-12: direct chat stays in P0. `consent-and-agent-network` task 8.2 owns the entry and its immutable Direct-chat grant; this task composes it with the Gate. Require the current grant for a request that enters through direct professional chat. Derive the Attempted access from the grant, the current package and the protected action; later message content never enlarges it.
    - Before every protected read, model call, review, reply and dispatch in the workflow, revalidate that the grant is not revoked or expired and that the Gate authorises the exact Attempted access (`screening.authorize_protected_step`). When the grant is absent, revoked, expired or does not cover the access, deny the step and expose no confidential content to the Recipient.
    - Run the same screening, consent, package approval and status rules as the Personal_Agent path, and hold detailed text and uploads under the client's principal until the Gate opens (task 2.3). A direct entry never skips the Gate by being direct.
    - Needs `consent-and-agent-network` task 8.2.
    - _Requirements: 10.1, 10.2, 10.4, 10.5, 10.6, 23.2, 23.3, 23.4, 23.5, 23.7, 23.8, 23.9, 23.10_
    - _Old task: 8.7_
- [ ] 11. Prepare the acceptance journey
  - [ ] 11.1 Write the services-contract journey script
    - List the steps for the roadmap's A16 and the recording: sample matter, contract upload, selected revisions, independent eligible finding, held strategy request, screening, lawyer-added authority, exact review, restart, invalidation, final package approval, the professional's decision and the terminal status, with two firms. Name the preconditions, the data and the evidence each step leaves.
    - Write it as steps in this spec's notes or in the test's docstring. The roadmap owns when it runs.
    - _Requirements: 24.1, 24.2, 24.3, 24.5, 24.6, 24.7_
    - _Old task: 8.11_
  - [ ] 11.2 Add the journey as an automated local test
    - Drive the real API with test doubles only where the design allows. Assert the steps in 11.1 and the property checks that apply. It is evidence for the build, and the deployed run is the roadmap's.
    - _Requirements: 24.4, 24.6_
    - _Old task: 8.11_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec. Old task 8.10 is built in part; only its gaps appear here. Old tasks 8.1, 8.3 and 8.4 are split: the client-side mandate and message parts are in `consent-and-agent-network`, the review inbox is in `professional-agent-runtime`, and the consultation parts are here. Old task 8.8 is split between `professional-agent-runtime` (review branches) and group 5.7 here.
- Native Alvary handoff (old task 11.6) stays deferred and has no task. P0 export (group 7) does not wait on it.
- Docs/09 section 7 and docs/11 section 3 are absorbed in `design.md`. They can be retired once this spec is accepted. Docs/09 section 7 steps 1 to 8 stay with `professional-agent-runtime`.
- B09 to B12 and A16 are run and recorded by `roadmap`. Group 1.5 and group 11 supply the tests and the script.
- Still open and still blocking: Open question 3 (task 4.2), 7 (the consultation shape, task 5.1), 8 (who decides, task 5.5), 11 (export, tasks 7.1 and 7.2) and `durable-runtime` Open question 4 (the dispatcher, task 5.4). Open question 13 chooses only the shape of sharing; groups 9 and 10 are retained P0 scope and feed M4.
- The in-app notification record is `operations` task 17; this spec only emits the events (task 4.5).
- No task here adds a mock or canned path to production code. Test doubles stay in tests.
## Task Dependency Graph
Tasks in a wave can start once every task in earlier waves they depend on is complete. Blocked tasks stay in the graph and still wait on their open question.
```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "1.2",
        "1.3",
        "1.4",
        "2.1",
        "2.3",
        "3.1",
        "4.1",
        "4.2",
        "4.3",
        "4.4",
        "4.5",
        "5.1"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.5",
        "2.2",
        "3.2",
        "3.3",
        "3.4",
        "5.2",
        "5.3",
        "5.8",
        "1.6"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "3.5",
        "5.4",
        "7.1",
        "8.1",
        "9.1"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "5.5",
        "7.2",
        "7.3"
      ]
    },
    {
      "id": 4,
      "tasks": [
        "5.6",
        "5.7",
        "6.2",
        "10.1"
      ]
    },
    {
      "id": 5,
      "tasks": [
        "5.9",
        "6.1",
        "8.2"
      ]
    },
    {
      "id": 6,
      "tasks": [
        "11.1"
      ]
    },
    {
      "id": 7,
      "tasks": [
        "11.2"
      ]
    }
  ]
}
```
