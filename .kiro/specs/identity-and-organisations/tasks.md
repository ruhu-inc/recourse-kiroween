# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
## Tasks
- [ ] 1. Keep the operator surface hidden
  - [ ] 1.1 Check operator status before the body and query are validated
    - Add a dependency (for example `require_operator` in `app/core/auth.py`) that raises `not_found()` WHEN `principal.is_operator` is false. FastAPI runs dependencies before it reports body and query errors, so a non-operator gets 404 and never 422.
    - Use it on `POST /v1/verifications/{id}/decide` (`api/professional.py`), the routes in `api/model_usage.py` (body models and the `Query` bounds on `GET /v1/operator/model-usage`), `api/capabilities.py` and `api/advisory.py`. Keep the checks inside the services as a second line.
    - Add tests: a non-operator sends an invalid body to `decide` and to `POST /v1/operator/model-usage/{id}/resolve`, and an out-of-range `limit` to `GET /v1/operator/model-usage`. Each gets the same 404 as a missing route.
    - _Requirements: 6.2, 6.3_
    - _Old task: 1.4, 2.3_
  - [ ] 1.2 Stop storing and returning the operator's auth subject as the reviewer (blocked: open question 8)
    - `professional_service.decide_verification` sets `verification.reviewer` to the raw subject, and `decide_verification` returns it. Store the operator's `user_id` instead, or a display name from `people`. Keep old rows readable. The column and the response belong to `professional-presence`; agree the change with that spec.
    - _Requirements: 6.4, 16.7_
    - _Old task: 2.1_
  - [ ] 1.3 Test that every operator route is guarded
    - Walk `app.routes`. For each route whose path starts with `/v1/operator` or equals `/v1/verifications/{verification_id}/decide`, call it as a signed-in non-operator with a valid and an invalid body, and assert 404 with the standard `not_found` body. Fail the test when a new operator route is not covered.
    - Add the route list from Requirement 6.1 to the test as the expected set.
    - _Requirements: 6.1, 6.2, 6.5_
    - _Old task: 1.4, 2.3_
- [ ] 2. Let a manager grant every permission
  - [ ] 2.1 Allow all eight permissions in one team change
    - In `api/builder.py`, change `MemberRequest.permissions` from `max_length=7` to the size of `firms.PERMISSIONS`. Add a test that a manager saves all eight and reads them back.
    - Add a test for a duplicate permission and an unknown permission (409 `team_state`) and for an unknown member ID (409 `team_state`, text mentions the member ID).
    - _Requirements: 13.3, 13.4, 13.11_
    - _Old task: 2.1_
  - [ ] 2.2 Label and offer every permission on the Team screen
    - In `ProfessionalBuilder.tsx`, add `conflict_screen` to `permissionLabels` with a plain label such as "Decide conflict screening". Keep `intake` marked as reserved until Open question 6 is answered. Show a fallback label for any permission the server returns that the app does not know, instead of `undefined`.
    - Add a frontend test that a member holding `conflict_screen` is shown with a label and that a manager can check it.
    - _Requirements: 19.9_
    - _Old task: 2.1_
- [ ] 3. Make agent identity rules hold in the database
  - [ ] 3.1 Add owner and type checks to `agent_identities`
    - Add a migration with a check that exactly one of `owner_user_id` and `owner_org_id` is set, a check that `agent_type` is `personal`, `lawyer` or `firm`, and a check that `personal` and `lawyer` have a user owner and `firm` has an organisation owner. Count violating rows first in the migration and stop with a clear message if there are any.
    - Add a test that each violation is refused.
    - _Requirements: 8.2, 8.3_
    - _Old task: 3.1_
  - [ ] 3.2 Decide what a non-active agent or organisation means for the code that reads it (blocked: open question 5)
    - The route that sets an agent's state is owned by `professional-presence` tasks 4.1 to 4.3, and the pause-aware check by its task 4.5. Here: make `my_agent` return 404 or a clear state for a non-active personal agent, add a route for an organisation's status if Open question 5 asks for one, and add a test that `can_act_for_agent` and `_owned_agent` refuse a non-active agent and organisation.
    - _Requirements: 8.6, 15.2, 15.4_
    - _Old task: 3.1_
  - [ ] 3.3 Apply the `verification_state` decision to the column (blocked: open question 9)
    - Owned by `professional-presence` task 8.1, which decides and, if the column is driven, writes it from verification decisions. Here: if the column is removed, drop it and the `demo_only` writes in `network_setup`, with a migration; if kept, read it nowhere as proof.
    - _Requirements: 8.8_
    - _Old task: 3.1_
- [ ] 4. Decisions that change identity behaviour
  - [x] 4.1 Settle Clerk organisations and roles against the application tables (decided 2026-11-29, D53: option (a))
    - Done: docs/06 D53 and the steering stack file say that firms and permissions are application tables, and Requirement 11.8 and 11.9 record it. The owner turns off Clerk Organizations on each Clerk instance (Requirement 11.9). No code change: `_verify_clerk` already reads no organisation or role claim.
    - _Requirements: 11.1, 11.2, 11.3, 11.8, 11.9, 13.1_
    - _Old task: 2.1_
  - [ ] 4.2 Link the signed-out page to professional onboarding (blocked: open question 2)
    - The signed-out page is built by `personal-agent` task 5.1. Here: make its "For lawyers and firms" entry land in the onboarding of Requirement 18, and keep the sign-in screen of Requirement 17 unchanged. No other work in this spec.
    - _Requirements: 17.9, 18.3_
    - _Old task: 2.4_
  - [ ] 4.3 Settle the per-agent credential and the personal agent card (blocked: open question 3)
    - Either remove "credential" from the requirement and docstring in `models/identity.py`, or add the credential design. Decide whether the personal agent needs a card endpoint.
    - _Requirements: 10.5_
    - _Old task: 3.1_
  - [ ] 4.4 Let a person have a name (blocked: open question 4)
    - Per the answer: read a name claim at first sight in `get_principal`, or add `PUT /v1/account` with a name. Make sure `people.own_name` still treats a name equal to the subject as no name. Remove `preferred_language` or wire it.
    - _Requirements: 3.2, 16.2, 16.4_
    - _Old task: 2.1_
  - [ ] 4.5 Decide `legal_aid` and `intake` (blocked: open question 6)
    - Per the answer: keep both as reserved and add a check constraint with a comment, or remove them, or build them. If kept, add `PERM_INTAKE` to `authority.py` so the set and the constants match.
    - _Requirements: 11.1, 12.6_
    - _Old task: 2.1_
  - [ ] 4.6 Change how a colleague is added (blocked: open question 7)
    - Per the answer: keep the member-ID form, or add an invitation flow and show names in the list. Update `FirmTeam` text and Requirement 19.2 to match.
    - _Requirements: 13.4, 19.2, 19.5_
    - _Old task: 2.1_
  - [ ] 4.7 Apply how operators are managed (blocked: open question 8)
    - The decision is `operations` Open question 11, and the audit table is `operations` task 15.1. Here: read the operator list from wherever the answer puts it in `get_principal`; if the answer is the setting, document the redeploy step in `infra/cloud-run/README.md`.
    - _Requirements: 5.1, 5.2, 5.3_
    - _Old task: 1.4_
- [ ] 5. Frontend tests for sign-in and account
  - [ ] 5.1 Test the sign-in screens
    - Render `main.tsx` without `VITE_CLERK_PUBLISHABLE_KEY` and assert the "Authentication is not configured" text and that no request is sent. In `AuthGate`, assert the loading state, the sign-in form when signed out, and that `setTokenProvider(null)` runs on sign-out. In `lib/api.ts`, assert that a call with no provider or a null token throws before `fetch`.
    - _Requirements: 17.1, 17.2, 17.3, 17.6, 17.7_
    - _Old task: 2.1_
  - [ ] 5.2 Test role choice and onboarding
    - Test `accountRole()` for each combination of account, cached role and professional agents. Test that `Onboarding` disables Continue until a role is picked and calls `onChoose`. Test `chooseRole` keeps the choice when the save fails and shows the notice.
    - _Requirements: 7.8, 7.9, 18.1, 18.2, 18.3, 18.5_
    - _Old task: 2.4_
- [ ] 6. Backend tests for sign-in, authority and isolation
  - [ ] 6.1 Walk the routes for not-found equals not-yours
    - For each owner-scoped route family (matters, facts, documents, agents, threads, jobs, tasks, mandates, firms, members, profiles), call it as user B with a real id of user A and with a made-up id. Assert equal status, `code` and `message`. List the route families in the test so a new family has to be added.
    - Check that `acting_agent_id` naming another user's agent gets the same 404.
    - _Requirements: 20.2, 21.1, 21.2, 21.3, 21.6, 21.7_
    - _Old task: 2.3_
  - [ ] 6.2 Add the missing token tests
    - Add tests for a Clerk token with no `azp` when parties are configured, an empty parties list, a missing required claim, a JWKS fetch failure (401 "invalid token: PyJWKClientError"), and a staging environment with a test secret set.
    - _Requirements: 1.2, 1.3, 1.4, 1.6, 2.2_
    - _Old task: 2.1_
  - [ ] 6.3 Add the missing service tests
    - Concurrent first requests for one subject end with one `users` row. Startup refuses without `OPERATOR_SUBJECTS`. `has_practice` is false for a member who owns no profile. Direct tests of `can_act_for_agent` for: a user-owned agent asked by another user, an inactive agent, an inactive organisation, an inactive membership, a missing permission, and `lock=True`. Duplicate and unknown member IDs in `set_member`. A team write and a locked permission check on the same organisation run one after the other.
    - _Requirements: 3.4, 4.3, 7.2, 13.4, 13.9, 15.2, 15.3, 15.4, 15.6_
    - _Old task: 2.3, 3.1_
  - [ ] 6.4 Add the property-based tests
    - Backend, with Hypothesis: token acceptance (property 1), test path never in production (2), one user per subject (3), no self-granted operator (4), role grants nothing (5), one personal agent (6), authority follows the membership (7), a firm keeps a manager (8), stale revision loses (9), not found equals not yours (10), names never show a subject (11). The names and statements are in `design.md`, "Correctness Properties".
    - _Requirements: 1.1, 1.3, 1.4, 1.5, 1.6, 2.1, 2.2, 2.3, 2.4, 2.5, 3.2, 3.4, 5.1, 5.3, 6.2, 6.3, 7.6, 9.1, 9.3, 9.4, 9.5, 11.3, 11.4, 13.5, 13.8, 13.9, 13.10, 15.4, 15.9, 16.1, 16.7, 21.1, 21.2, 21.6_
    - _Old task: 2.3, 3.1_
- [ ] 7. A private handle for every person (D54)
  - [x] 7.1 Store person handles
    - Migration: `agent_handles.account_user_id` (nullable, foreign key to `users`, indexed), the owner check widened to exactly one of `profile_id`, `organisation_id`, `account_user_id` (reserved rows none), a partial unique index on `account_user_id` where `state = 'active'`, and `users.handle_renamed_at`. Agree the table change with `professional-presence`, which owns `agent_handles`.
    - _Requirements: 22.1, 22.5, 22.8_
  - [x] 7.2 Create, rename and check person handles
    - In `handle_service`: `ensure_person_handle` (two words from `handle_words` and a number, retried on a collision, through `handles.validate`), `claim_person` (atomic 30-day limit on `users.handle_renamed_at`, firm-prefix and look-alike checks, own previous handles reclaimable) and the `account` mode of `check`. `resolve` returns nothing for a person row.
    - _Requirements: 22.2, 22.5, 22.6, 22.7, 22.8, 22.9, 22.10_
    - Needs: 7.1
  - [x] 7.3 Account routes for the handle
    - `AccountView.handle`; `GET /v1/account` creates the handle for a non-guest account; `PUT /v1/account/handle`; `account=true` on `GET /v1/handles/check`. Map errors as in `professional-presence` Requirement 14 and 17.
    - _Requirements: 22.1, 22.3, 22.4, 22.6, 22.7, 22.9_
    - Needs: 7.2
  - [x] 7.4 Tests for person handles
    - Creation is idempotent under concurrent first calls; a generated handle never contains the user's name or email; rename, the 30-day limit and the exempt first change; taking back an own previous handle; a person handle and an agent handle can never share a skeleton; firm prefix applies; `GET /v1/handles/{handle}` and lawyer search answer 404 for a person handle; no other account's response contains it (property 13).
    - _Requirements: 22.1 to 22.11_
    - Needs: 7.3
  - [x] 7.5 Show and change the handle in the apps
    - Web account area and the mobile account screen: show `@handle`, a field with a fixed `@`, the debounced check, and the rename rules in plain words. Say that only the person sees it.
    - Done: web "Your handle" page at `/account` (sidebar Account section) and the mobile Account screen. `AccountView.handle_rename_after` says when the next change is allowed, so both apps show the date instead of a refused save. The screens live on branch mobile-phase-1 and need this branch's backend.
    - _Requirements: 22.3, 22.4_
    - Needs: 7.3
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec.
- The account and personal-agent routes sit in `api/network.py`, and the firm routes sit in `api/builder.py`. Moving them into an `api/identity.py` file would help, but it is not required by any requirement and has no task here.
- Task 1.2 and task 3.3 touch tables that `professional-presence` owns. Agree each change with that spec before editing.
- Task 3.2 splits across two specs: `professional-presence` owns the route that sets an agent's state; this spec owns how the rest of the code reads it and the organisation status.
- Task 4.7 (operator list) follows `operations` Open question 11 and task 15.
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
        "2.1",
        "2.2",
        "3.1",
        "3.2",
        "3.3",
        "4.1",
        "4.2",
        "4.3",
        "4.4",
        "4.5",
        "4.6",
        "4.7",
        "5.1",
        "5.2",
        "6.1",
        "6.2",
        "6.3"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.3",
        "6.4",
        "7.1"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "7.2"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "7.3"
      ]
    },
    {
      "id": 4,
      "tasks": [
        "7.4",
        "7.5"
      ]
    }
  ]
}
```
