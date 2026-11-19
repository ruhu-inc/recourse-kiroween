# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
The largest gaps are the control features: pause, suspension, revocation, reports, support access and data requests. None exists in the code. Most of them wait on open questions 2, 3, 7, 8 and 11.
## Tasks
- [ ] 1. One "listed" check, used everywhere
  - [ ] 1.1 Add `is_listed(session, agent)`
    - Put it beside `is_verified` in `professional_service.py`. It is true only when the agent has a `published` configuration, is a `lawyer` or `firm`, has `status == "active"`, and its profile has a current verification and a `publication_state` of `published` (not `suspended`).
    - Call it from `network._registry_agents`, `mandate_service._resolve_recipient`, `handle_service.resolve` (the `listed` value) and `connections._available`. Keep the owner-team exceptions in `resolve`.
    - Add a pause value once task 4.1 settles where it is stored.
    - Progress: `is_listed` exists and the Registry, `handle_service.resolve`, firm handles and public pages use it (task 11). `mandate_service._resolve_recipient` and `connections._available` still check verification only.
    - _Requirements: 11.2, 11.3, 18.4_
    - _Old task: 6.1, 6.5_
  - [ ] 1.2 Refuse new requests to an unlisted agent
    - In `network.open_thread` and `inbox.stage_message`, call `is_listed` for the recipient and refuse with the same 404 or 403 the surface uses today for an inactive recipient. Today a send under an existing mandate is accepted and the job fails at preparation.
    - Coordinate with `consent-and-agent-network`: both files are in its scope. Keep the change to the one call.
    - _Requirements: 8.4_
    - _Old task: 6.1, 6.5_
  - [ ] 1.3 Test a lapse across every surface
    - Expire a verification (set `expires_at` to yesterday) and assert: the Registry omits the agent; the handle resolves `unavailable` to an outsider and as the agent to the owning team; a preview is refused 422; a thread and a send are refused; a queued job fails with "profile verification is not current"; a connection cannot start or be accepted; publication is refused. Add a new current record and assert the agent is listed again without republishing.
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.8, 8.10_
    - _Old task: 6.1_
  - [ ] 1.4 Stamp the decision date with the database clock
    - In `decide_verification`, replace `date.today()` with the UTC date from `task_service.database_time`.
    - _Requirements: 7.2_
    - _Old task: 6.1_
- [ ] 2. Verification the owner and the operator can see and control
  - [ ] 2.1 Return a verification status on the profile
    - Add `verification: {state, expires_at}` to `ProfileResponse` (`schemas.py`, `_profile_response`). State is one of `none`, `pending`, `verified`, `rejected`, `expired`, taken from the newest relevant record. Never return the reviewer: remove `reviewer` from every owner-facing schema, including `VerificationRecordResponse` and the decision response.
    - _Requirements: 9.1, 9.5, 5.7_
    - _Old task: 6.1_
  - [ ] 2.2 Show the status and the right form on the agent's page
    - In `ProfessionalBuilder.tsx`, replace the "Verified / Not yet verified" badge with the status. While `pending`, say it waits for operator review and hide the form. For `rejected` or `expired`, say so and show the form. Add the type to `Profile` in `api.ts`.
    - Add a frontend test for each state.
    - _Requirements: 9.2, 9.3, 9.4, 33.9, 8.9_
    - _Old task: 6.1_
  - [ ] 2.3 Keep decision history and add revocation (blocked: open question 3)
    - Depends on the answer: a history table plus `decide` on `pending` records only, a `POST /v1/verifications/{id}/revoke` route with a reason, or a `revoked` record. Remove the silent overwrite in `decide_verification`.
    - Test that a decision is kept, that a decided record cannot be silently flipped, and that a revocation takes effect at once on every surface (task 1.3).
    - _Requirements: 6.9, 8.7, 28.8_
    - _Old task: 6.1, 9.3_
  - [ ] 2.4 Add the operator queue endpoint (blocked: open question 5)
    - `GET /v1/operator/verifications?state=pending` behind `principal.is_operator` (404 otherwise), returning the fields of Requirement 10.1 and the profile's earlier decisions.
    - _Requirements: 10.1, 10.3, 10.4_
    - _Old task: 9.3_
  - [ ] 2.5 Add the operator screen (blocked: open question 5)
    - A queue with approve (optional end date) and reject, reusing `POST /v1/verifications/{id}/decide`. Show it only when the account is an operator.
    - _Requirements: 10.2_
    - _Old task: 9.3_
  - [ ] 2.6 Decide what evidence is and whether an end date is required (blocked: open question 6)
    - Replace the fixed `bar_membership` type and the free-text reference with the chosen design. If an end date becomes required, enforce it in `DecideVerificationRequest`.
    - _Requirements: 5.1, 6.7_
    - _Old task: 6.1_
  - [ ] 2.7 Store a private reviewer identifier, never the raw subject
    - Replace the free-text `Verification.reviewer` (today the raw operator auth subject, which `decide_verification` stores and returns) with `reviewer_user_id`, a private stable foreign key to `users.id`, and the decision date; link the operator action record when `operations` task 15.1 exists. Add the migration, and keep old decisions without re-exposing legacy subjects.
    - Owner-facing and client-facing responses carry no reviewer identity. An authorised operator history resolves the display name at read time through `people.acting_person_name` (`identity-and-organisations` Requirement 16) and shows only the safe name or `A team member`.
    - Test the migration, that owner and client responses omit the reviewer, and that the authorised label is never an auth subject.
    - _Requirements: 5.7, 6.4, 6.5, 9.5_
    - _Old task: 6.1, 9.3_
- [ ] 3. Profile details
  - [ ] 3.1 Refuse a blank display name
    - In `CreateProfileRequest`, trim and require at least one character; return 422. Add a test.
    - _Requirements: 1.11_
    - _Old task: 6.1_
  - [ ] 3.2 Add the update route (blocked: open question 1)
    - `PATCH /v1/profiles/{id}` with `expected_revision` (409 `revision_conflict`), `edit` permission (`publish` when published), and the re-verification rule chosen. It must not touch the published configuration.
    - Tests: revision conflict, permission, no change to the live configuration, the verification rule.
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_
    - _Old task: 6.1_
  - [ ] 3.3 Add the edit screen (blocked: open question 1)
    - A form on the agent's page for name, jurisdictions, practice areas and languages. Say what happens to verification before the owner saves.
    - _Requirements: 3.4, 33.10_
    - _Old task: 6.1_
  - [ ] 3.4 Let the owner pick languages (blocked: open question 13)
    - Add a language field to the create form and send it. Today `create` sends `["en"]`.
    - _Requirements: 33.10_
    - _Old task: 6.1_
  - [ ] 3.5 Add tests for `GET /v1/profiles/mine`
    - A firm member loses `edit` and `publish`: the profile disappears from the list. Another user's profile never appears.
    - _Requirements: 2.2, 2.4_
    - _Old task: 6.1_
- [ ] 4. Pause, suspension and revocation (blocked: open question 2)
  - [ ] 4.1 Store the state (blocked: open question 2)
    - Add the chosen column or values with a migration and a model change. Decide how `authority.can_act_for_agent` treats a paused or suspended agent so the owner keeps view, pause and resume. Do not store the pause only in `agent_identities.status` unless that function changes.
    - _Requirements: 27.2, 27.4, 28.4_
    - _Old task: 6.5_
  - [ ] 4.2 Owner pause and resume (blocked: open question 2)
    - Add the routes. Check the permission chosen in the answer, lock the profile, record who and when, refuse resume while suspended (409).
    - _Requirements: 27.1, 27.2, 27.3, 27.6, 27.7_
    - _Old task: 6.5_
  - [ ] 4.3 Operator suspend and lift (blocked: open question 2)
    - Add `POST /v1/operator/profiles/{id}/suspend` and `/lift`, 404 for non-operators. Require a reason; record operator, reason and time. Lifting restores the previous state and does not republish.
    - _Requirements: 28.1, 28.2, 28.3, 28.5, 28.7_
    - _Old task: 6.5, 9.3_
  - [ ] 4.4 Refuse publication while suspended (blocked: open question 2)
    - In `publish_configuration`, refuse with 409 `publication_blocked` when the profile is suspended or paused. Test that a suspended profile cannot republish itself.
    - _Requirements: 4.5, 28.6_
    - _Old task: 6.5_
  - [ ] 4.5 One "may this agent act now" check for the worker (blocked: open question 2)
    - Make `professional_agent.prepare_request`, `validate_prepared`, `message_budget` and `authority.can_act_for_agent` use the same predicate for status and pause. Keep the verification check.
    - _Requirements: 29.1, 29.2, 29.7_
    - _Old task: 6.5_
  - [ ] 4.6 Apply the rule for queued work (blocked: open question 4)
    - Implement the chosen rule: fail at the next wake (today), or cancel the agent's queued jobs and release their budget in the same transaction as the pause or suspension. Do not release a reply from a waiting review while the agent is stopped.
    - _Requirements: 29.1, 29.4, 29.5, 29.6_
    - _Old task: 6.5_
  - [ ] 4.7 Show pause and suspension in the app (blocked: open question 2)
    - Add Pause and Resume to the agent's page, show the state and, for a suspension, the reason. Show the stopped reason in plain words on a failed request.
    - _Requirements: 27.5, 28.4, 29.3, 33.11_
    - _Old task: 6.5_
  - [ ] 4.8 Test that a stopped agent answers nothing (blocked: open question 2)
    - Pause, suspend and lapse an agent in turn with a job queued, a job running and a review waiting. Assert no reply commits, mandates and messages are unchanged and the handle resolves `unavailable`.
    - _Requirements: 29.1, 29.2, 29.5, 29.6_
    - _Old task: 6.5_
- [ ] 5. Handles
  - [ ] 5.1 Show the handle on the Connections screen
    - Add `handle` to `DirectoryItem` and `ConnectionView` (use `handle_service.active_by_agent` for the peer's agent), to `api.ts` types and to `ConnectionsPanel.tsx`.
    - _Requirements: 19.4, 26.7_
    - _Old task: 9.1_
  - [x] 5.2 Add a copy button for `@handle`
    - On the agent's page in `HandleSummary`. Copy `@handle` to the clipboard and announce it.
    - _Requirements: 19.7_
    - _Old task: 6.1_
  - [ ] 5.3 Prompt the owner to confirm a backfilled handle
    - Handles made by the migration need a marker (for example `handle_confirmed_at` on the profile, null for backfilled rows). Show a one-time prompt to confirm or change; clear it on confirm or change.
    - _Requirements: 14.13_
    - _Old task: 6.1_
  - [ ] 5.4 Fill the handle test gaps
    - Test that a pending handle outlives 30 days while a verification is `pending` and expires when none is; that an unlisted agent resolves as `unavailable` to an outsider and as the agent to the owning team; that the same owner takes back a `previous` handle and another owner cannot; that a profile list entry with a comma is split into two.
    - _Requirements: 14.9, 17.7, 18.4, 18.5_
    - _Old task: 6.1_
  - [ ] 5.5 Add handle audit and operator actions (blocked: open questions 9, 10)
    - Write an audit record on every handle state change, using the operator action record of `operations` task 15.1 (no handle-only table). Add operator routes to force a rename, block a handle and grant a reserved handle, each with a support purpose.
    - _Requirements: 20.1, 20.2, 20.3, 20.5_
    - _Old task: 9.3_
  - [ ] 5.6 Move the reserved and offensive lists to data (blocked: open question 9)
    - Start from the lists in `handles.py`; let operators extend them per launch country; keep `reserved_problem` as the single check.
    - _Requirements: 20.4, 12.4_
    - _Old task: 9.3_
  - [ ] 5.7 Add frontend tests for the handle and create screens
    - `HandleField`: debounce, a late answer is ignored, "Couldn't check right now", the `@` prefix, `aria-describedby`. `ProfessionalBuilder` create form: handle follows the name until edited; a failed claim keeps the created agent and shows the reason; publish is disabled without a handle. `HandleSummary`: locked until `handle_rename_after`.
    - _Requirements: 33.2, 33.3, 33.4, 33.5, 33.6, 33.7, 33.8_
    - _Old task: 6.1_
- [ ] 6. Reports (blocked: open question 7)
  - [ ] 6.1 Add the report model and route (blocked: open question 7)
    - A `profile_reports` table (reporter, agent, reason code, text, state, time) and `POST /v1/agents/{id}/reports`. Same answer for an unknown and an invisible agent. A per-reporter limit.
    - _Requirements: 30.1, 30.2, 30.3, 30.7_
    - _Old task: 9.3_
  - [ ] 6.2 Add the operator report queue and actions (blocked: open question 7)
    - List open reports; let the operator suspend the agent (task 4.3), force a rename or block the handle (task 5.5), or close with a note. Do not reveal the reporter to the owner.
    - _Requirements: 30.5, 30.6_
    - _Old task: 9.3_
  - [ ] 6.3 Add "Report this agent" in the app (blocked: open question 7)
    - On the directory card, the consent screen and the conversation header.
    - _Requirements: 30.4_
    - _Old task: 9.3_
- [ ] 7. Support access and data requests (blocked: open question 8)
  - [ ] 7.1 Build support-purpose access (blocked: open question 8)
    - Purpose, bounded duration, permission and audit before any read; end at the stated time; log each read. Operators keep no default browsing route.
    - _Requirements: 31.1, 31.2, 31.3, 31.4, 31.5_
    - _Old task: 9.3_
  - [ ] 7.2 Build data requests (blocked: open question 8)
    - Record the request type and time. Never release a handle that has been active.
    - _Requirements: 32.1, 32.2, 32.3_
    - _Old task: 9.3_
- [ ] 8. Agent verification state (blocked: open question 12)
  - [ ] 8.1 Drive or remove `agent_identities.verification_state`
    - Follow the answer to Open question 12 (`identity-and-organisations` Open question 9 and its task 3.3 point here). If kept, set it from verification decisions in the same transaction. The column change itself is made in `identity-and-organisations` task 3.3.
    - _Requirements: 7.5_
    - _Old task: 6.1_
- [ ] 9. Connections
  - [ ] 9.1 Say that a connection shares no client information
    - Add one line to `ConnectionsPanel.tsx` above the list and the directory.
    - _Requirements: 26.8_
    - _Old task: 9.2_
  - [ ] 9.2 Add unblock, withdraw and disconnect (blocked: open question 14)
    - Only if the answer asks for them. Each is a new action in `connection_commands` with the same idempotency and revision rules, and a migration for the check constraints.
    - _Requirements: 23.8_
    - _Old task: 9.1_
- [ ] 10. Properties as generated tests
  - [ ] 10.1 Write Hypothesis tests for properties 2, 4, 5, 7, 10 and 11
    - Property 2: expiry strings and dates against `verification_current`. Property 5: random strings against `handles.validate`. Properties 4, 7, 10 and 11: concurrent claims, renames and commands (extend the existing race tests).
    - _Requirements: 7.1, 7.3, 12.1, 13.4, 17.2, 17.4, 24.2, 24.3, 24.6, 24.7_
    - _Old task: 6.1, 9.1_
- [x] 11. Handles phase 2 (Open question 10, decided)
  - [x] 11.1 Store firm handles and verified domains
    - Migration: `agent_handles.organisation_id`, the owner check that a row names a profile or a firm, one `active` and one `pending` firm handle per organisation, `organisations.handle_renamed_at`, and the `firm_domains` table with its two partial unique indexes. Update the models.
    - Test the upgrade and the downgrade, and that existing agent handles are unchanged.
    - _Requirements: 34.2, 34.3, 37.5, 37.6_
  - [x] 11.2 Firm handle lifecycle
    - `handle_service`: claim, rename with the 30-day conditional update on `organisations`, take back the firm's own `previous` handle, activate the pending firm handle in `activate_for_publish`, and count only agent handles toward the three-pending limit. `GET /v1/handles/check` accepts `organisation_id`. `PUT /v1/professional/firms/{id}/handle`. Firm handle fields on `GET /v1/professional/firms`.
    - Tests: `manage_team` required; pending until a Listed agent, then active in the publication transaction; one current handle per firm; rename cooldown; a firm and an agent cannot share a skeleton.
    - Needs: 11.1
    - _Requirements: 34.1, 34.3, 34.4, 34.5, 34.6, 34.7, 34.8, 34.9, 34.10_
  - [x] 11.3 Prefix protection
    - `handles.prefix_skeletons`; the `firm_prefix` refusal in claims and checks for profiles and firms; advisory locks on prefix skeletons in claims and on the firm skeleton in firm claims, renames and activation; suggestions skip other firms' prefixes.
    - Tests: inside and outside the prefix (hyphen boundary, look-alikes), the firm's own agents allowed, existing holders kept, a concurrent firm activation and outsider claim never both win.
    - Needs: 11.2
    - _Requirements: 35.1, 35.2, 35.3, 35.4, 35.5, 35.6_
  - [x] 11.4 Resolve firm handles and domains
    - `handle_service.resolve` returns a firm (with its Listed agents) for a firm handle and for `@domain`; `GET /v1/handles/{handle}` adds `kind`, firm fields and `agents[]`; `@` search in lawyer matches lists the firm's agents.
    - Tests: active, moved and pending firm handles; a firm with no Listed agent answers 404; a lapsed domain is unknown.
    - Needs: 11.2, 11.6
    - _Requirements: 34.6, 37.10, 18.6_
  - [x] 11.5 Public profile pages
    - `app/services/public_profile.py` and `app/api/public_pages.py` (`GET /@{handle}`), the escaped metadata, the headers, the per-address limit, the `public_app_url` and `public_profiles_indexable` settings, the Firebase Hosting rewrite and the Vite dev proxy.
    - Tests: agent page fields and nothing more (no account id, evidence or reviewer), 301 for a moved handle, firm and domain pages, one identical 404 body for every unavailable case, a lapse removes the page, HTML escaping, no script, `noindex`, 429.
    - Needs: 1.1, 11.4
    - _Requirements: 36.1, 36.2, 36.3, 36.4, 36.5, 36.6, 36.7, 36.8_
  - [x] 11.6 Verify domains by DNS
    - `app/services/firm_domains.py`: normalise, add, check, remove, `recheck_due`; the routes under `/v1/professional/firms/{id}/domains`; the `domain_recheck` pass in the worker's reconcile; the per-firm check limit. Declare `dnspython` as a direct dependency.
    - Tests with a replaced lookup: a match verifies; no match stays pending with a plain reason; a DNS failure is reported; a domain verified by another firm answers 409; four domains answer 429; three failed rechecks lapse it; removal hides it.
    - Needs: 11.1
    - _Requirements: 37.1, 37.2, 37.3, 37.4, 37.5, 37.6, 37.7, 37.8, 37.11_
  - [x] 11.7 Show the firm handle and domains with each agent
    - Add `firm_handle` and `domains[]` to `RegistryAgent`, `LawyerMatch` and `DisclosureRecipientView`, and show them in the directory, the contact picker and the consent screen as plain text beside the handle, never as the Verified badge.
    - Needs: 11.2, 11.6
    - _Requirements: 37.9, 19.2, 19.3_
  - [x] 11.8 Firm handle and domains on the Team screen
    - A firm handle field (the same `HandleField`, checked with `organisation_id`) with its state and dates, and a domains list: add, the TXT record to publish with copy buttons, check, remove, and each state in plain words.
    - Browser tests for both, including accessibility.
    - Needs: 11.2, 11.6
    - _Requirements: 34.8, 37.1, 37.2, 37.4, 37.8_
  - [x] 11.9 Open the app from a public page and copy the profile link
    - Read `?agent=@handle` after sign-in and open Find a lawyer with that search. Make the copy button on the agent's page copy the public link (this also covers task 5.2).
    - Needs: 11.5
    - _Requirements: 36.9, 36.10, 19.7_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec.
- Tasks 4.x, 6.x and 7.x are the safety controls the old spec asked for in R04.4 and R08.1. They are large and none is started. Until they exist, the only ways to stop an agent are to let its verification lapse, to re-decide its verification record as rejected, or to publish a newer configuration.
- Groups 4, 6 and 7 stay here (Open question 11 is decided). `operations` task 15.1 supplies the action record they write to; `professional-agent-runtime` tasks 3 and 4 apply the effect on work; `professional-agent-builder` task 6.1 only narrows a policy version.
- Task 1.2 touches `network.py` and `inbox.py`, which `consent-and-agent-network` also changes. Land it as one small call to `is_listed` to avoid conflicts.
- No task here changes `docs/14-agent-handles.md`. The design carries its content. Retire the document only after open questions 9, 10 and 15 are answered. Open question 10 is answered; group 11 builds it.
## Task Dependency Graph
Tasks in a wave can start once every task in earlier waves they depend on is complete. Blocked tasks stay in the graph and still wait on their open question.
```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "1.4",
        "2.1",
        "2.3",
        "2.4",
        "2.6",
        "3.1",
        "3.2",
        "3.4",
        "3.5",
        "4.1",
        "5.1",
        "5.2",
        "5.3",
        "5.4",
        "5.5",
        "6.1",
        "7.1",
        "7.2",
        "8.1",
        "9.1",
        "9.2",
        "10.1",
        "11.1",
        "2.7"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.2",
        "2.2",
        "2.5",
        "3.3",
        "4.2",
        "4.3",
        "4.4",
        "4.5",
        "5.6",
        "5.7",
        "6.3",
        "11.2",
        "11.6"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "1.3",
        "4.6",
        "4.7",
        "6.2",
        "11.3",
        "11.4",
        "11.7",
        "11.8"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "4.8",
        "11.5"
      ]
    },
    {
      "id": 4,
      "tasks": [
        "11.9"
      ]
    }
  ]
}
```
