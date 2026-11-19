# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
The credentialed smoke tests of old task 10.11, the deployed-URL acceptance (old task 10.4), the pilot gates and the recording are roadmap gates. Task 12 here supplies their evidence format and the checks to run. It does not own the gates.
The public-identifier question (the AWS account ID, the GCP project ID, the operator subject and the worker URL in tracked files) is deferred by the owner. It has no task.
## Tasks
- [ ] 1. A deployed container never runs as development
  - [x] 1.1 Make the image and the startup check fail closed
    - Add `ENV ENVIRONMENT=production` to the runtime stage of `backend/Dockerfile`.
    - In `deployment.require_deployment_settings`, raise `RuntimeError` when `settings.environment == "development"` and `K_SERVICE` or `K_REVISION` is set in the process environment. Name only `ENVIRONMENT` in the message.
    - Add tests: a development setting with `K_SERVICE` set is refused by both factories; a development setting without it still builds (local run and `conftest.py` keep working).
    - _Requirements: 2.1, 2.2, 2.3, 2.4_
    - _Old task: 1.4, 1.5_
  - [ ] 1.2 Cover the service files, the image check and the README
    - Add a test that reads `api-service.yaml` and `worker-service.yaml` and fails if either lacks an `ENVIRONMENT` value.
    - In `scripts/check_runtime_image.py`, assert that the image's configured environment is `production` (inspect `Config.Env`) and that a container started without `ENVIRONMENT` refuses to build with the fixture settings removed.
    - In `backend/README.md`, say that a local `docker run` of the image needs `-e ENVIRONMENT=development`.
    - _Requirements: 2.5, 2.6, 2.7, 19.7_
    - _Old task: 1.5_
- [ ] 2. Close the test gaps in what is built
  - [ ] 2.1 Test the worker-limit validator
    - Add a table-driven test of `Settings._check_worker_limits`: accept the defaults; refuse step >= request, request > lease, deadline <= request and deadline > 1800.
    - _Requirements: 3.7_
    - _Old task: 1.4_
  - [ ] 2.2 Test `/readyz` failure
    - Point the engine at an unreachable URL and assert a non-2xx Problem body, a correlation ID and no database text.
    - _Requirements: 11.3, 15.12_
    - _Old task: 1.5_
  - [ ] 2.3 Test the service files for scaling, ingress and timeout
    - Read both YAML files. Assert API `minScale` 1, worker `minScale` 0, both `timeoutSeconds` 300, worker `ingress: internal`, API `invoker-iam-disabled`, the worker lacking that annotation, the ClamAV sidecar pinned by `@sha256:` and the container dependency, and both app images pinned by digest.
    - _Requirements: 18.8, 19.1, 19.2, 19.3, 19.4, 19.5, 19.6_
    - _Old task: 1.5_
  - [ ] 2.4 Test the AWS policy files
    - Assert the permission policy allows only the invoke, stream and count-tokens actions on the two EU inference profiles and their EU foundation models through those profiles, and the trust policy names only audience `recourse-aws-bedrock` and one subject, the worker service account (after task 18.2 removes the API subject).
    - Needs: 18.2.
    - _Requirements: 21.5, 21.7_
    - _Old task: 1.4_
  - [ ] 2.5 Test the Hosting file
    - Assert `/v1`, `/v1/**`, `/healthz` and `/readyz` rewrite to `recourse-api` in `europe-west1`, no worker path and no `/docs` rewrite exist, the global headers include `no-store`, `nosniff` and `no-referrer`, and only `/assets/**` is immutable.
    - _Requirements: 11.6, 13.5, 14.4, 22.2, 22.3_
    - _Old task: 1.5_
  - [ ] 2.6 Add the property tests
    - Write Properties 1, 2, 3, 4, 5, 10, 11 and 13 from `design.md` as table-driven or Hypothesis tests. Properties 3 and 10 need tasks 1.1 and 5.1.
    - _Requirements: 2.1, 2.2, 2.3, 3.7, 4.6, 4.7, 5.1, 5.2, 5.4, 5.5, 5.6, 6.1, 6.2, 7.1, 7.2, 7.3, 7.4, 8.9, 8.10, 8.11, 13.1, 13.2, 13.3, 28.1_
    - _Old task: 1.4_
- [ ] 3. The startup capability log appears
  - [ ] 3.1 Configure the capability logger and test it
    - In `log_capabilities`, write through the `recourse.operations` logger (or configure `recourse.capabilities` the same way) as one JSON line per capability, with the same fields as `http_request` where they apply. Keep secrets out.
    - Add a test with a captured stream that proves the lines appear at the default `LOG_LEVEL`.
    - _Requirements: 10.1, 10.2, 10.3, 10.4_
    - _Old task: 1.4_
- [ ] 4. One error body
  - [ ] 4.1 Return the Problem body for unknown routes and methods, and a scrubbed validation body (decided: open question 4)
    - Add a handler for Starlette `HTTPException` in both app factories: an unknown route (404) and an unsupported method (405) return the Problem body with a stable code (for example `not_found`, `method_not_allowed`) and a fixed message. An application validation failure raised in a handler returns the Problem body too. None echoes the rejected input.
    - Keep the framework body `{detail: [...]}` for `RequestValidationError` (request-schema validation before application handling), and configure it so each item omits `input`, `ctx` and any private narrative.
    - Keep the headers from `PrivateResponseHeaders`.
    - Add tests on the API and the worker: an unknown route, a wrong method, and an invalid body that carries a marker value which must not appear in the response.
    - _Requirements: 12.5, 12.6, 12.8, 13.1_
    - _Old task: 1.5_
  - [ ] 4.2 Return 503 from `/readyz` (blocked: open question 5)
    - Catch the database error in `health.readyz`, record it with `record_failure`, and return a Problem body with status 503 and `retryable` true.
    - _Requirements: 11.3_
    - _Old task: 1.5_
- [ ] 5. API docs are hidden in every deployed environment
  - [x] 5.1 Change the condition and test it
    - In `main.create_app`, serve `/docs`, `/redoc` and `/openapi.json` only when `environment == "development"`.
    - Add a staging test next to `test_production_apps_hide_docs_and_refuse_unconfigured_startup`. Run `deploy-api.sh`'s `/docs` check against the deployed API after the next release (Requirement 25).
    - Open question 3 records the options; the requirement already states the rule.
    - _Requirements: 14.1, 14.2, 14.3, 14.5_
    - _Old task: 1.5_
- [ ] 6. Complete the capability report
  - [ ] 6.1 Add the legal corpus entry
    - Add `legal_corpus` with state `disabled_by_flag`, `not_configured` or `ready`, the base URL host, whether a key is present (never the key), and `live_access: not_verified`. Agree the field names with `legal-research` (its tasks.md, capability item).
    - _Requirements: 9.1, 9.2_
    - _Old task: 1.4_
  - [ ] 6.2 Show rate expiry
    - In `models.task_budget`, add for each role the `valid_until` date and the days left. Keep `missing_rate_roles`.
    - _Requirements: 9.3, 28.2_
    - _Old task: 1.4_
  - [ ] 6.3 Add the autonomous release and notifications entries
    - Add `autonomous_release` (flag state and the sentence that automatic substantive release is off until activation).
    - Add two notification entries. `notifications.in_app` is `configured`, `blocked` or `available` and follows task 17 (report `blocked` until the record and its routes exist). `notifications.email` is `not_built` until an SES sender, outbox dispatch, receipt reconciliation, safe payload and live check exist. Neither entry says that delivery works.
    - _Requirements: 9.4, 9.5_
    - _Old task: 1.4_
  - [ ] 6.4 Keep the report and the log in step
    - Add a test that every key in `capabilities` appears in the startup log output, and that each entry naming a provider, queue, identity or database has `live_access: not_verified`.
    - _Requirements: 8.9, 9.7_
    - _Old task: 1.4_
- [ ] 7. Scrubbed tracebacks
  - [x] 7.1 Write the scrubbing helper
    - In `app/core/telemetry.py` add `scrubbed_frames(error, limit=30)`. Walk the error and up to three `__cause__` or `__context__` links with `traceback.extract_tb`. Keep only the path relative to `app/` or the package, the function name and the line number. Never read `FrameSummary.line`, locals or `str(error)`. Add `error_fingerprint`: the SHA-256 of the class name and the frame list.
    - _Requirements: 16.1, 16.2, 16.3_
    - _Old task: 1.5_
  - [x] 7.2 Use it on both failure paths
    - Add the frames, fingerprint and `serviceContext` (`K_SERVICE`, `K_REVISION`) to the failure event in `RequestEvents.__call__` and in `record_failure`. Format the stack as Error Reporting accepts.
    - _Requirements: 16.1, 16.4, 16.5_
    - _Old task: 1.5_
  - [x] 7.3 Test that no private value leaks
    - Raise an exception whose message, arguments and a local variable hold a marker. Assert the event holds none of them, holds the frames, and that two raises at one place share a fingerprint.
    - _Requirements: 16.2, 16.3, 16.6_
    - _Old task: 1.5_
  - [ ] 7.4 Confirm grouping on the deployed service
    - After a staging release with 7.2, raise a synthetic error and check in Error Reporting that equal errors group and that a type-only last line still groups. Record the result as an evidence file (task 12.1 format).
    - _Requirements: 16.4_
    - _Old task: 1.5, 10.11_
- [ ] 8. Rate expiry procedure and warning
  - [ ] 8.1 Write the refresh procedure
    - In `infra/cloud-run/README.md` add the steps: review the price pages, update `MODEL_BUDGET_RATES` in both service files with source, date and an expiry of at most 90 days, deploy both, run the deployment check. Note that the current rates expire on 2027-02-08.
    - _Requirements: 28.3, 28.6_
    - _Old task: 1.4_
  - [ ] 8.2 Warn 14 days before expiry (blocked: open question 9)
    - Alert on the days-left value from task 6.2 through the alert tool chosen in task 16.1.
    - _Requirements: 28.4_
    - _Old task: 1.4_
- [ ] 9. Infrastructure recorded as files
  - [ ] 9.1 Script the queue, scheduler, identities, bindings, secrets, bucket and migration job (blocked: open question 6)
    - Put the commands now in `README.md` sections 2 to 4 and `documents-setup.md` into checked-in scripts under `infra/`, one per resource, idempotent and taking the project and region as explicit arguments. Add a read-only script that lists who holds `run.invoker` on the worker and fails if anyone else does.
    - _Requirements: 20.1, 20.2, 20.3, 20.4, 20.5, 20.6, 20.7, 20.8, 20.9_
    - _Old task: 1.5_
  - [ ] 9.2 Add a release record
    - Define one file per release (for example `infra/releases/<date>.json`) with image digest, both revisions, the config hash of each service file, the migration head and the commit. `deploy-release.sh` writes it after a successful deploy.
    - _Requirements: 19.9, 26.5_
    - _Old task: 1.5_
  - [ ] 9.3 Make the README status true
    - Replace the "No Recourse cloud resource has been created or changed" paragraph in `infra/cloud-run/README.md` with a pointer to `documents-setup.md` and the release record. Fix the `VERTEX_LOCATION` row to say `global` for model calls (D39).
    - _Requirements: 19.9, 24.2_
    - _Old task: 1.5_
  - [ ] 9.4 Run the migration on the release digest (blocked: open question 15)
    - Decide the rule, then re-run `recourse-migrate` on the digest the services use and record it in the release record.
    - _Requirements: 17.9_
    - _Old task: 1.5_
- [x] 10. Steering drift
  - [x] 10.1 Annotate the stale region lines (done: open question 14 decided 2026-11-12)
    - Closed by the owner's decision (D50, 2026-11-12): the steering lines were updated to `eu-north-1` in commit 4a88c95 instead of annotated. Original text: add a one-line "Superseded by D37 and D39" note under each `us-east-1` line in `.kiro/steering/stack.md` (lines 12, 25, 26, 28) and `opensrc-references.md` (line 68), and in the old `public-platform/design.md` where it names the region. Do not rewrite the line.
    - This is the one task that annotates the region drift (conflict C15); `durable-runtime` has no copy. Run `scripts/refresh_spec_manifest.py`, regenerate the reading editions as `KIRO_START_HERE.md` says, run `check_spec_package.py`, and record the edit in `KIRO_USAGE.md`.
    - _Requirements: 21.8, 34.5_
    - _Old task: 1.4_
- [ ] 11. CI
  - [ ] 11.2 Add a tracked-file check
    - Add a job step that fails when a tracked file matches a secret pattern (private key blocks, `AKIA`, `sk-`, Clerk `sk_live_`) or when an ignored path (`.env`, `*.log`, `dist/`) is tracked. Use a short script in `scripts/` with no new dependency.
    - _Requirements: 4.4, 27.3, 27.4, 27.6_
    - _Old task: 1.5_
  - [ ] 11.3 Pin the actions (blocked: open question 12)
    - Pin `actions/checkout`, `actions/setup-node` and `astral-sh/setup-uv` to a commit or exact version.
    - _Requirements: 23.10_
    - _Old task: 1.5_
  - [ ] 11.4 Run the browser specs
    - Add a `frontend` step that installs Playwright browsers and runs the `accessibility`, `keyboard` and `feedback` specs against the built app with a fake Clerk key and no backend calls they cannot satisfy. Leave `visual.spec.ts` out until an approved Linux screenshot set exists. Close `personal-agent` task 10.7 when this is done.
    - _Requirements: 23.11_
    - _Old task: 1.5_
- [ ] 12. Live readiness evidence
  - [ ] 12.1 Define the evidence format
    - Add `backend/evidence/README.md` with the fields of Requirement 25.1 and a JSON shape (date, command, resource ID returned, region, outcome, redactions, commit and image digest). Add a small check in `scripts/` that validates a file against it. State that a live file never overwrites a local one.
    - _Requirements: 24.1, 24.2, 24.5, 24.8, 25.1_
    - _Old task: 10.11_
  - [ ] 12.2 Record the credentialed checks of `README.md` section 6 (owner credentials needed)
    - Run each check of Requirement 25.2 on the deployed services, except the worker restart, step-duration and forwarded-token checks that `durable-runtime` tasks 8.1 and 8.2 run and the Open Alvary checks of `legal-research` task 10 (Requirement 25.8) and write one evidence file. This task needs the owner's signed-in terminals. The `roadmap` gate for task 10.11 reads the result. Until it exists, the report keeps `live_access: not_verified`.
    - _Requirements: 25.2, 25.5, 25.7, 25.8_
    - _Old task: 10.11_
  - [ ] 12.3 Record the document pipeline checks (owner credentials needed)
    - These are the live checks of `private-documents`' pipeline and its `documents-setup.md`; this spec owns them (no task in `private-documents` repeats them). Upload an EICAR file and confirm quarantine, stop the sidecar and confirm a version stays quarantined, and confirm the bucket refuses public access. Write an evidence file.
    - _Requirements: 25.3_
    - _Old task: 10.11_
- [ ] 13. Data lifecycle and incidents (blocked: open question 8)
  - [ ] 13.1 Approve the retention classes
    - Write the list of Requirement 29.1 with keep period, deletion trigger and exception for each, marked provisional until the owner and counsel approve. Put it in `docs/` and link it from the privacy notice. This is the one retention policy (conflict C12): `private-documents` task 7, `matters-and-memory` task 8.4 and `professional-presence` Open question 8 apply it and write none of their own.
    - _Requirements: 29.1, 29.2, 29.3_
    - _Old task: 9.4_
  - [ ] 13.2 State the backup window and test a restore
    - State the Cloud SQL backup retention, the bucket soft-delete window and the noncurrent-version rule. Restore a backup into a scratch instance and record the date and result as evidence.
    - _Requirements: 29.5, 29.6, 29.7_
    - _Old task: 9.4_
  - [ ] 13.3 Write the provider record
    - For Vertex AI, Bedrock, Clerk, GCS, Cloud SQL, the ClamAV sidecar and Open Alvary, record what each receives, where, retention and training, from the provider's terms.
    - _Requirements: 30.1, 30.2_
    - _Old task: 9.4_
  - [ ] 13.4 Write the privacy notice text
    - State the retention classes, the providers, that Gemini at `global` may process outside the EU (D39), and the backup window. Hand the screen to `personal-agent`.
    - _Requirements: 21.9, 29.8, 29.9, 30.4_
    - _Old task: 9.4_
  - [ ] 13.5 Write the incident procedures and run one exercise
    - Write the seven procedures of Requirement 31.1. Add a way to stop new model work and outbound sends without a code change (a setting read at admission; coordinate with `usage-budgets`). Run one exercise and record it.
    - _Requirements: 31.1, 31.2, 31.3, 31.4, 31.5, 31.6_
    - _Old task: 9.4_
- [ ] 14. Kiro hooks and usage record (blocked: open question 13)
  - [ ] 14.1 Create the hooks with Kiro
    - Create the hooks listed in `.kiro/hooks/README.md` through the Kiro hook UI. Commit what Kiro generates. Do not write the schema by hand.
    - _Requirements: 34.1, 34.2_
    - _Old task: 1.7_
  - [ ] 14.2 Make the hooks README true
    - Remove "no application source exists" from `.kiro/hooks/README.md` and list the hooks that exist. Record the change in `KIRO_USAGE.md`.
    - _Requirements: 34.3, 34.4_
    - _Old task: 1.7_
- [ ] 15. Operator action record (blocked: open question 10)
  - [ ] 15.1 Add the audit table and write it from every operator action
    - This is the one audit table (conflict C14; `professional-presence` task 5.5 and `identity-and-organisations` task 4.7 use it). Add one append-only table (operator ID, action, object, reason, time) and write it in the same transaction as each operator action of `professional-presence` (verification, suspension, handle, report, support access) and of rate and category changes.
    - _Requirements: 32.1, 32.2, 32.3, 32.4_
    - _Old task: 9.3_
- [ ] 16. Alerts (blocked: open question 9)
  - [ ] 16.1 Define and test the alerts
    - Define alerts for Requirement 33.1 by script. Raise a synthetic failure for each and record it. Set log reader access and retention.
    - _Requirements: 33.1, 33.2, 33.3, 33.4, 33.5_
    - _Old task: 1.5, 9.4_
- [ ] 17. In-app notifications
  - [ ] 17.1 Add the notification record
    - Add one table and its Alembic migration (proposed `app/models/notification.py`): notification type, authorised principal, protected object id, safe status code, creation time, read time and a stable deduplication key with a unique constraint. Store no party name, client name, matter narrative, fact value, document name, quote, draft or package content.
    - This is the one notification table. `screening-and-consultation`, `consent-and-agent-network`, `professional-agent-runtime` and `personal-agent` define none of their own.
    - _Requirements: 35.2, 35.3_
  - [ ] 17.2 Write notifications with the event, exactly once
    - Add the writer (proposed `app/services/notifications.py`) that a producer calls inside the transaction of the event that needs a person to act, or through a transactional outbox intent. The deduplication key is the event kind, protected object id and revision; a retried event creates no second row and a rolled-back event leaves none.
    - Producers are the screening, exact-consent, held-request, review and consultation events (`screening-and-consultation` tasks 3, 4.5 and 5 emit theirs). Take no lock that changes the order `durable-runtime` defines.
    - Tests for Property 15: one notification per retried event, rollback leaves none, no private value stored.
    - Needs: 17.1.
    - _Requirements: 35.1, 35.6_
  - [ ] 17.3 List and read notifications for the authorised principal only
    - Add `GET /v1/notifications` (the caller's notices, newest first, with `after_id` and `limit`) and `POST /v1/notifications/{id}/read` (proposed `app/api/notifications.py`). Resolve any safe display label from current authorised records at read time.
    - Omit a notice whose protected object the caller may not see now, with no sign that it exists. When authority is withdrawn, stop access to the object and keep only a content-free audit record.
    - Set `notifications.in_app` in the capability report (task 6.3). Hand the client notice surface to `personal-agent`.
    - Tests: principal-scoped list, omission without an existence signal, access stops on withdrawal.
    - Needs: 17.2.
    - _Requirements: 35.4, 35.5, 35.7, 9.5_
  - [ ] 17.4 Record the in-app notification smoke check (needs a deployed service)
    - On the deployed services, record in the task 12.1 format the five observations as separate checks: event commit, deduplicated notice creation, authorised listing, unauthorised omission, and no private content in the notice. State that email is `blocked` and that no email evidence exists. This is the P0 notification smoke check for M4; `roadmap` task 4.2 collects it.
    - Needs: 12.1, 17.3.
    - _Requirements: 25.9, 35.8_
    - _Old task: 10.11_
- [ ] 18. Model path isolation and provider-reference correction
  - [ ] 18.1 Require `global` for the primary Vertex model
    - In `deployment_errors` and the `Settings.vertex_location` default, require `global` for `vertex_ai/gemini-3.8-flash` and stop accepting `europe-west1` for model calls (D39). Update `test_vertex_model_calls_may_use_global_by_owner_decision_d39` and the rate-location check to match. `durable-runtime` task 4.6 adds the route test on its side.
    - _Requirements: 5.2, 21.2_
    - _Old task: 1.4_
  - [ ] 18.2 Give the API no model-call identity
    - Remove `AWS_ROLE_ARN` from `infra/cloud-run/api-service.yaml` and the API service account subject from `infra/aws/bedrock-trust-policy.json`, so only the worker service account can assume the Bedrock role. The API persists requests and dispatches authenticated worker wakes only.
    - Applying the trust policy and confirming it in a live federation check need the owner's credentials; record the result as Requirement 25 evidence with task 12.2.
    - _Requirements: 21.4, 21.6, 21.7_
    - _Old task: 1.4_
  - [x] 18.3 Apply the owner-authorised LiteLLM-only steering correction
    - The owner authorised this correction in the final task-phase instruction; it is not blocked on another question. Update `.kiro/steering/opensrc-references.md` so the external `vertex:` identifier and direct Vertex `generate_content` example are explicitly labelled non-normative reference patterns that cannot authorise Recourse application code.
    - State the Recourse adaptation next to those examples: every Recourse model call runs only from the private worker through LiteLLM, using model strings from deployment configuration; no API or business-logic path calls a provider SDK directly. Keep the external examples as references rather than implementation instructions.
    - Refresh the manifest and combined reading edition and run the package checks after the separately approved steering edit, as `KIRO_START_HERE.md` requires. M4 cannot close before this correction has evidence.
    - Applied in the 2026-11-12 package-maintenance pass: `opensrc-references.md` labels both examples as external reference patterns and states the LiteLLM-only Recourse adaptation (`vertex_ai/gemini-3.8-flash`). The manifest, reading edition and package checks were refreshed in the same pass.
    - _Requirements: 21.8, 34.5_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec.
- Task 1 is the owner's direction and is not blocked. Open question 1 only records the options; the recommended fix is both parts.
- Task 5.1 is not blocked even though Open question 3 exists, because the requirement already states the rule and the live API is `staging`.
- Task 4.1 is no longer blocked: Open question 4 was decided on 2026-11-12. It touches both app factories. `durable-runtime` owns the worker routes; the handlers change only the error body.
- Tasks 6.1 to 6.3 add keys to the report. `legal-research` and `usage-budgets` ask for them, so agree names with their tasks before merging.
- Task 7 follows the 2026-11-08 review, item 12. The review did not fetch the Error Reporting format page, so task 7.4 checks grouping on a real deployment.
- Task 10.1 is done: the owner decided (D50) that steering uses `eu-north-1`, and commit 4a88c95 made the edit.
- Tasks 12.2 and 12.3 need the owner's credentials and a deployed service. They are the evidence the `roadmap` spec's task 10.11 gate reads, not the gate itself.
- The old task 1.6 (public repository) and 1.7 (Kiro usage write-up) are `roadmap`. Only the hooks (task 14) are here.
- Task 17 is the one in-app notification record (Requirement 35). It follows the producers' events in `screening-and-consultation` (tasks 3, 4.5 and 5) and the evidence format of task 12.1. Email stays `not_built`.
- Task 18 closes the model path: `global` for the primary Vertex model, no model-call identity for the API, and the owner-authorised LiteLLM-only correction to the direct-provider reference wording. Task 18.2 changes the trust policy file here; applying it needs the owner's credentials. Task 18.3 is an M4 prerequisite and is not blocked on another owner question.
- Task 11.4 answers `personal-agent` task 10.7. `.github/workflows/ci.yml` belongs to this spec.
- The task-graph step of the `spec` job (Requirement 23.4) is `roadmap` task 2.1, which ports the job and its test when the old validators retire (conflict C21). There is no task 11.1 here.
## Task Dependency Graph
Tasks in a wave can start once every task in earlier waves they depend on is complete. Blocked tasks stay in the graph and still wait on their open question.
```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "2.1",
        "2.2",
        "2.3",
        "2.5",
        "3.1",
        "4.1",
        "5.1",
        "6.1",
        "6.2",
        "6.3",
        "7.1",
        "8.1",
        "9.1",
        "9.2",
        "9.3",
        "9.4",
        "10.1",
        "11.2",
        "11.3",
        "11.4",
        "12.1",
        "13.1",
        "14.1",
        "15.1",
        "16.1",
        "17.1",
        "18.1",
        "18.2",
        "18.3"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "1.2",
        "2.6",
        "4.2",
        "6.4",
        "7.2",
        "8.2",
        "12.2",
        "12.3",
        "13.2",
        "13.3",
        "13.5",
        "14.2",
        "2.4",
        "17.2"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "7.3",
        "7.4",
        "13.4",
        "17.3"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "17.4"
      ]
    }
  ]
}
```
