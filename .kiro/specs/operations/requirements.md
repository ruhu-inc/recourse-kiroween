# Requirements Document
## Introduction
This feature covers how the platform is configured, deployed, observed and kept safe to run. It is the operator side of the platform. It has no end-user screens.
It has six parts:
1. **Configure.** `app/core/config.py` reads settings from the environment. `development`, `staging` and `production` are the only environments. A deployed container must never run as `development`.
2. **Check and refuse.** `app/core/deployment.py` checks a deployment's settings for the API and the worker. Both app factories call it and refuse to start on a failure. A pass is configuration evidence only.
3. **Report.** `GET /v1/operator/capabilities` and the startup log say what is configured and what is blocked. They never claim live access.
4. **Observe.** Request events, failure records, error bodies, response headers and health endpoints. No private content enters logs, URLs or errors.
5. **Deploy.** The runtime image, two Cloud Run services, the Cloud Tasks queue, the Cloud Scheduler job, identities, Secret Manager, Firebase Hosting, AWS federation for Bedrock, and CI. The API persists requests and dispatches wakes; only the private worker calls models.
6. **Prove and retain.** Evidence files, live readiness evidence, repository integrity, and the data lifecycle: retention classes, deletion, backups, provider data handling and incident procedures.
The users are:
- The **operator**, who deploys, configures and watches the platform.
- The **Recourse_Platform** itself, which must fail visibly when configuration is wrong.
The feature starts when a process reads its settings. It ends when the platform has told the operator, honestly, what is configured, what is blocked and what has been proved live.
This feature hands off to other specs. It references them and does not specify them:
- `identity-and-organisations`: who an operator is (`OPERATOR_SUBJECTS`), Clerk token checks, and the test-token path. This feature owns the deployment-wide rule that the test path and its secrets are refused in a deployment, and the live Clerk check.
- `durable-runtime`: worker invocation authentication, dispatch, leases, the reconcile sweep and the worker limits as behaviour. This feature owns the settings those limits come from, the services that run the worker, the queue and the scheduler.
- `usage-budgets`: what a rate record must contain and what refuses a model call. This feature owns the deployed rates, their expiry warning and the refresh procedure.
- `legal-research`: the Open Alvary adapter and its live coverage. This feature owns the capability entry for it and the evidence files that record live checks.
- `private-documents`: the document pipeline. This feature owns the bucket, the scanner sidecar and the live checks (EICAR, a stopped sidecar, public access) of `infra/cloud-run/documents-setup.md`. It also keeps the retention policy that the pipeline must follow.
- `matters-and-memory`: forgetting and fact deletion. This feature owns retention classes and backup expiry.
- `professional-presence`: profile reports, agent suspension, support-purpose access and data requests (its Requirements 28 to 32). This feature only requires that operator actions are recorded (Requirement 32) and leaves the rest to that spec.
- `professional-agent-builder`, `professional-agent-runtime`, `personal-agent`, `consent-and-agent-network`: they name this feature for deployment, alerts and data lifecycle of their tables. They add no operations rule of their own.
- `roadmap`: the acceptance gates. Task 10.11 (credentialed smoke tests), 10.4 (the deployed application URL), 10.6 (the recording), 10.7, 10.14 and 10.15 (pilot and activation) are gates, not work of this feature. This feature supplies the evidence format and the honest "not verified" report that those gates read.
- `screening-and-consultation`: conflict screening and the consultation workflow. This feature only supplies the capability report entry it asks for (its task 5.8) and the retention class for its tables (its Open question 12).
Legal agents (R29 to R38) are post-P0. They do not appear in this feature.
Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust, product, stack or package-integrity rules, the requirement states the rule and the gap is listed there.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers, the client web app and the infrastructure that runs them, taken together as one system.
- **Operator**: A person whose auth subject is in `OPERATOR_SUBJECTS`. Operator status is checked by `Principal.is_operator`.
- **Environment**: The value of `ENVIRONMENT`: `development`, `staging` or `production`. There is no demo environment (D33, D34).
- **Deployed container**: A container started from the runtime image on Cloud Run. Cloud Run sets `K_SERVICE` and `K_REVISION` in it.
- **Component**: `api` or `worker`. `RECOURSE_COMPONENT` selects it; `app/server.py` starts the matching ASGI app.
- **Deployment check**: `deployment_errors(settings, component)`. It returns safe messages that name settings and never show values.
- **Capability report**: The JSON from `capability_report(settings)`, served at `GET /v1/operator/capabilities` and logged at startup.
- **Capability state**: `configured`, `not_configured`, `blocked`, `gated`, `refused` or `available`, as each entry reports it.
- **Live access**: Proof that a provider, identity or resource really answers for this project. The report always says `not_verified`.
- **Live readiness evidence**: A dated record of a credentialed check (old task 10.11): the command, the exact resource ID returned, the region and the outcome.
- **Evidence file**: A JSON file in `backend/evidence/` that records a local or live check.
- **Operational event**: One JSON log line from `app/core/telemetry.py` with bounded fields: `http_request` or `operation_failed`.
- **Correlation ID**: The server-generated request ID. It is the `X-Request-ID` header and the `correlation_id` field of an error body.
- **Problem body**: The error body from `app/core/problem.py`: `{code, message, retryable, correlation_id}`. The HTTP status is the response status. It is not in the body.
- **Runtime image**: The image built from `backend/Dockerfile`. One image serves the API, the worker and the migration job.
- **Service file**: `infra/cloud-run/api-service.yaml` or `worker-service.yaml`.
- **Retention class**: A named kind of stored data with a stated keep period and deletion rule.
## Requirements
### Requirement 1: Environments
**User Story:** As an operator, I want exactly three environments with one meaning each, so that no mode exists that behaves like a demo.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL accept only `development`, `staging` and `production` as the value of `ENVIRONMENT` and SHALL refuse to start with any other value.
2. THE Recourse_Platform SHALL NOT offer a demo, canned-response or recording-only environment.
3. THE Recourse_Platform SHALL treat `development` as the environment for local work and automated tests only.
4. THE Recourse_Platform SHALL treat `staging` and `production` as deployed environments that run the deployment check for their component.
5. THE Recourse_Platform SHALL read `ENVIRONMENT` once per process, because `get_settings()` is cached.
_Traces to old spec: R08.4, R15.1 (no separate demo implementation); steering product.md (D34); docs/06 D33, D34; audit 3 A8; old tasks 1.4_
### Requirement 2: A deployed container never runs as development
**User Story:** As an operator, I want a container that is missing one variable to refuse to start, so that a mistake cannot open the platform.
#### Acceptance Criteria
1. WHEN `ENVIRONMENT` is not set in the process, THE Recourse_Platform SHALL NOT behave as `development` inside a deployed container.
2. IF `ENVIRONMENT` resolves to `development` and `K_SERVICE` or `K_REVISION` is set, THEN THE Recourse_Platform SHALL refuse to start with a safe message that names `ENVIRONMENT`.
3. THE Recourse_Platform SHALL make the runtime image safe by default, so that a service file which omits `ENVIRONMENT` gets `production` and not `development`.
4. THE Recourse_Platform SHALL keep local runs and automated tests on `development` by their own settings (`backend/.env`, `conftest.py`, CI), not by the image default.
5. THE Recourse_Platform SHALL require a staging service file to set `ENVIRONMENT=staging` explicitly.
6. WHEN the image is run locally, THE Recourse_Platform SHALL document that `-e ENVIRONMENT=development` is needed to run it as development.
7. THE Recourse_Platform SHALL test that the image or the refusal closes the case where a revision starts without `ENVIRONMENT`.
_Traces to old spec: R08.5 (test-only success is not deployment proof); steering trust-and-implementation ("Missing credentials or services produce explicit blocked/error states"); review 2026-11-06 item 10; review 2026-11-08 item 10; owner direction; old tasks 1.4, 1.5_
### Requirement 3: Settings groups and validation
**User Story:** As an operator, I want every setting to have one place, one type and one range, so that a bad value fails at startup and not in the middle of a request.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL read settings from environment variables and from an optional `.env` file in the working directory, ignore unknown names, and hide input values in validation errors (`hide_input_in_errors`).
2. THE Recourse_Platform SHALL group the platform settings in `Settings` as: environment and logging; database connection and pool; GCP project and region; model routing and provider locations; AWS federation; worker dispatch and invocation; worker limits; operators and Clerk; test-only secrets; feature flags; Open Alvary adapter; research plan limits; task defaults; model allowances; and message allowances.
3. THE Recourse_Platform SHALL keep document settings apart in `DocumentSettings` under the prefix `DOCUMENTS_`.
4. THE Recourse_Platform SHALL give each numeric setting a range, and SHALL refuse a value outside it.
5. WHEN `DATABASE_CONNECTION_MODE` is `url`, THE Recourse_Platform SHALL refuse any Cloud SQL setting and require a non-empty `DATABASE_URL`.
6. WHEN `DATABASE_CONNECTION_MODE` is `cloud_sql_iam`, THE Recourse_Platform SHALL require `CLOUD_SQL_INSTANCE` as `project:region:instance`, a database name and an IAM user without the `.gserviceaccount.com` suffix, and SHALL require the instance and `GCP_REGION` to be `europe-west1` and the instance project to equal `GCP_PROJECT_ID` when that is set.
7. THE Recourse_Platform SHALL require the worker limits to satisfy `0 < step budget < request timeout <= lease` and `request timeout < Cloud Tasks dispatch deadline <= 1800` seconds. The defaults are 240, 300, 300 and 360.
8. THE Recourse_Platform SHALL keep model strings, regions and limits in settings and SHALL NOT hardcode them in business logic.
9. THE Recourse_Platform SHALL keep the legal corpus, handoff and autonomous release flags off by default.
10. THE Recourse_Platform SHALL document every setting in `backend/.env.example` without a real value.
_Traces to old spec: stack steering ("Model strings live in config", "Durable tasks" operating targets), R08.6 (europe-west1); R08.5; docs/06 D24, D30, D35; old tasks 1.4_
### Requirement 4: Secrets handling
**User Story:** As an operator, I want secrets to stay on the server and out of code, images, logs and URLs, so that a leak of any one of them cannot expose private matters.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL read provider and signing secrets only from the server environment or Secret Manager, and SHALL NOT place them in code, the runtime image, the service files, build arguments, frontend variables or URLs.
2. THE Recourse_Platform SHALL hold the Open Alvary key as a `SecretStr` and SHALL load it in a deployment through a Secret Manager reference (`secretKeyRef`).
3. THE Recourse_Platform SHALL NOT store an AWS key for a deployed service. Cloud Run SHALL reach Bedrock through the Google ID token exchanged for `AWS_ROLE_ARN` (D39).
4. THE Recourse_Platform SHALL keep `.env`, `.env.local` and `.env.*.local` out of version control and out of the image build context, and SHALL track only `.env.example` files.
5. THE Recourse_Platform SHALL keep the build context to an allowlist (`backend/.dockerignore`, `backend/.gcloudignore`).
6. THE Recourse_Platform SHALL refuse the test-token secret and the worker development secret in `staging` and `production`.
7. THE Recourse_Platform SHALL keep secret values out of the deployment check output, the capability report, validation errors and operational events.
8. THE Recourse_Platform SHALL keep a server-side Clerk secret out of the frontend. Only the publishable key is built into the frontend.
9. THE Recourse_Platform SHALL refuse to publish a frontend build that holds a development Clerk key (`pk_test_`).
_Traces to old spec: steering trust-and-implementation ("Keep secrets server-side and sensitive narratives out of logs/URLs"; "Credentials stay server-side"); R08.4; docs/06 D39; audit 3 A8; old tasks 1.4, 1.5_
### Requirement 5: Deployment checks
**User Story:** As an operator, I want one function that lists everything wrong with a deployment's settings, so that I can fix it before the service serves anyone.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL return, from `deployment_errors(settings, component)`, one safe message for each failed check, and SHALL name settings and requirements and never values.
2. THE Recourse_Platform SHALL check, for both components: the environment is `staging` or `production`; `GCP_PROJECT_ID` is a valid project ID; the database mode is `cloud_sql_iam`; the GCP and Cloud Tasks regions are `europe-west1`; `VERTEX_LOCATION` is `global` for `vertex_ai/gemini-3.8-flash`; `AWS_REGION` is `eu-north-1`; `AWS_ROLE_ARN` is empty or an IAM role ARN; the test and worker development secrets are unset; `LLM_PROVIDER` is `litellm`; `WORKER_DISPATCH_MODE` is `cloud_tasks`; the Cloud Tasks project and queue are set; the worker URL and audience are HTTPS origins; the Cloud Tasks service account is a Google service account; and the Open Alvary base URL is an HTTPS URL without credentials or query.
3. WHILE a live legal corpus, handoff or autonomous release capability lacks its required current operational receipt for the exact deployment and category hashes, THE Recourse_Platform SHALL require the corresponding flag to be off. WHEN the receipt exists and matches, THE deployment check MAY accept the gated capability without relaxing any other check.
4. THE Recourse_Platform SHALL check, for each of the primary, bulk and fallback models, that the model uses the selected provider route (`vertex_ai/` or `bedrock/`) and has an unexpired `MODEL_BUDGET_RATES` record whose location equals the provider location.
5. THE Recourse_Platform SHALL check, for the API only: the Clerk JWKS URL and issuer are HTTPS URLs; `CLERK_AUTHORIZED_PARTIES` lists exact HTTPS origins; and `OPERATOR_SUBJECTS` is set.
6. THE Recourse_Platform SHALL check, for the worker only: `WORKER_INVOKER_SERVICE_ACCOUNTS` lists Google service accounts; the Cloud Tasks service account is in that list; and `WORKER_TRUST_CLOUD_RUN_IAM` is true.
7. THE Recourse_Platform SHALL accept a URL as an HTTPS origin only if it has no wildcard, backslash, whitespace, credentials, query, fragment, path (for an origin) or port other than 443.
8. THE Recourse_Platform SHALL NOT check the document storage backend, the scanner backend or the Open Alvary key in the deployment check. Those report as blocked in the capability report (Requirement 8).
9. THE Recourse_Platform SHALL state that a pass establishes configuration only, and not provider access, database grants, Cloud Run IAM, legal coverage or release approval.
_Traces to old spec: R08.5; R08.6 (worker Services in europe-west1); stack steering (Region, Auth, Durable tasks); docs/06 D24, D30, D37, D39; audit 3 A8 and F9; old tasks 1.4, 1.5_
### Requirement 6: Startup refusal and the check command
**User Story:** As an operator, I want a service with bad settings to stop at startup and to say why, so that a bad revision never takes traffic.
#### Acceptance Criteria
1. WHEN `create_app()` or `create_worker_app()` runs in `staging` or `production` and the deployment check returns any message, THE Recourse_Platform SHALL raise `RuntimeError` that lists the messages and SHALL NOT build the app.
2. WHEN the environment is `development`, THE Recourse_Platform SHALL skip the deployment check, subject to Requirement 2.
3. WHEN an operator runs `python -m app.core.deployment --component api|worker`, THE Recourse_Platform SHALL print one JSON object with `component`, `state` (`configuration_accepted` or `blocked`), `issues`, `live_access` set to `not_verified` and `release_approved` set to false, and SHALL exit non-zero when it is blocked.
4. IF the settings cannot be loaded at all, THEN THE Recourse_Platform SHALL print only the names of the invalid settings and SHALL NOT print their values.
5. THE Recourse_Platform SHALL run the check inside the image in CI with synthetic settings, and SHALL confirm that an unconfigured production container refuses to start.
_Traces to old spec: R08.5; R08.6; steering stack.md; audit 3 A8 and Open question 10 (the wiring is verified at HEAD); old tasks 1.4, 1.5_
### Requirement 7: Test doubles and development paths stay out of deployments
**User Story:** As an operator, I want every test double and development shortcut to be unavailable in a deployment, so that no canned success reaches a real user.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL refuse the mock LLM provider in `production` (`llm/factory.py`) and in a deployed environment through the deployment check.
2. THE Recourse_Platform SHALL refuse the HS256 test-token path and the worker HS256 development token in `production` regardless of the secret, and in `staging` through the deployment check.
3. THE Recourse_Platform SHALL refuse the `local_http` dispatcher in `production` and in `staging`.
4. THE Recourse_Platform SHALL refuse the local document storage backend outside `development`.
5. THE Recourse_Platform SHALL refuse the legal corpus, handoff and autonomous release flags in a prerelease deployment.
6. THE Recourse_Platform SHALL show, in the capability report, whether the test-token path and the development worker tokens are enabled.
7. THE Recourse_Platform SHALL keep fixtures, test doubles and simulated clocks in automated tests and in action-free builder simulation only, and SHALL NOT add canned replies, seeded personas or mock adapters to a production path.
8. THE Recourse_Platform SHALL fail visibly with a blocked or error state when a provider, credential or service is missing, and SHALL NOT substitute a canned success.
_Traces to old spec: R08.4 (isolate test fixtures, fail visibly), R15.1, R15.7; steering product.md (D34), trust-and-implementation ("Fixtures/test doubles belong only in automated tests and action-free builder simulation"); docs/06 D33, D34; old tasks 1.4, 1.5_
### Requirement 8: Capability report
**User Story:** As an operator, I want to see what is configured and what is blocked without claiming it works, so that I never mistake a setting for proof.
#### Acceptance Criteria
1. WHEN a signed-in operator calls `GET /v1/operator/capabilities`, THE Recourse_Platform SHALL return the capability report.
2. IF the caller is signed in and is not an operator, THEN THE Recourse_Platform SHALL respond 404, so that the route is not revealed.
3. IF the request has no valid sign-in, THEN THE Recourse_Platform SHALL respond 401.
4. THE Recourse_Platform SHALL report, in `capabilities`, these entries: `auth.clerk`, `models`, `worker.dispatch`, `worker.oidc`, `database`, `professional.substantive_responses` and `documents`.
5. THE Recourse_Platform SHALL report for `models` the provider, the primary, bulk and fallback model with state, provider, model ID and region, and a `task_budget` block that lists the roles with a missing, expired or wrong-region rate.
6. THE Recourse_Platform SHALL report for `documents` the storage, malware scanner, OCR, DOCX and PDF parser states and the upload limits, and SHALL mark the whole entry `blocked` while storage is not configured or no scanner is configured.
7. THE Recourse_Platform SHALL report `professional.substantive_responses` as `gated` with the task, the allowed and gated reply scopes and the two requirements (`cleared_conflict_screening`, `client_disclosure_consent`). It is a fixed state and not a setting.
8. THE Recourse_Platform SHALL report `environment`, `gcp_region`, the worker limits and the daily model and message allowances.
9. THE Recourse_Platform SHALL set `live_access` to `not_verified` on every entry that names a provider, identity, queue or database, and SHALL carry a note that configured is not live.
10. THE Recourse_Platform SHALL NOT return a secret value, a token or a credential. It MAY report that a setting is present and which setting is missing.
11. THE Recourse_Platform SHALL compute the report from settings and local state only, and SHALL NOT call a provider.
_Traces to old spec: R08.5; R19.1 (live coverage is not claimed); steering trust-and-implementation ("Missing credentials or services produce explicit blocked/error states"); audit 3 A8; old tasks 1.4_
### Requirement 9: Capability report completeness
**User Story:** As an operator, I want an entry for every capability that can be blocked, so that the report cannot say "fine" about something it never looked at.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL report a `legal_corpus` entry with the state `disabled_by_flag`, `not_configured` or `ready`, the base URL host, and `live_access` set to `not_verified` (asked for by `legal-research`).
2. THE Recourse_Platform SHALL report a `legal_corpus` entry that says whether the Open Alvary key is present, and SHALL NOT show the key.
3. THE Recourse_Platform SHALL report the model rate expiry date for each role and the number of days left, so that an expiring rate is visible before calls stop (asked for by `usage-budgets`).
4. THE Recourse_Platform SHALL report an `autonomous_release` entry that shows the flag state and says that automatic substantive release is off until the activation controls are approved.
5. THE Recourse_Platform SHALL report `notifications.in_app` as `configured`, `blocked` or `available` under Requirement 35. THE Recourse_Platform SHALL report `notifications.email` as `not_built` while no SES sender exists, and SHALL NOT imply that SES delivery works.
6. THE Recourse_Platform SHALL report the message budget and model budget limits that are in force, and SHALL report a zero limit as a refusal and not as unlimited.
7. THE Recourse_Platform SHALL keep the report and its startup log in step: every entry in one appears in the other.
_Traces to old spec: R19.1 (verify the deployed contract before live activation), R08.5; audit 3 A8; `legal-research` design note on `capability_report`; `usage-budgets` Open question 10; steering stack.md (Email); old tasks 1.4_
### Requirement 10: Startup capability log
**User Story:** As an operator, I want each service to log its capability states at startup, so that I can see a blocked capability in the first log lines of a revision.
#### Acceptance Criteria
1. WHEN an app factory finishes, THE Recourse_Platform SHALL write one log line per capability with its state, and for models one line per role with the model ID, region and `live_access`.
2. THE Recourse_Platform SHALL show those lines in the container's standard output at the default `LOG_LEVEL`.
3. THE Recourse_Platform SHALL NOT write a secret value or a setting value that is a credential.
4. THE Recourse_Platform SHALL write the lines in the same JSON shape as the operational events, so that Cloud Logging reads them as structured entries.
_Traces to old spec: R08.5; audit 3 A8; old tasks 1.4_
### Requirement 11: Health endpoints
**User Story:** As an operator, I want a liveness check and a readiness check, so that Cloud Run and Hosting can tell a running process from a usable one.
#### Acceptance Criteria
1. WHEN `GET /healthz` is called on the API, THE Recourse_Platform SHALL respond 200 `{"status": "ok"}` without a sign-in and without a database call.
2. WHEN `GET /readyz` is called on the API and the database answers `SELECT 1`, THE Recourse_Platform SHALL respond 200 `{"status": "ready"}` without a sign-in.
3. IF the database does not answer, THEN THE Recourse_Platform SHALL respond with a non-2xx problem body that carries a correlation ID and no database error text.
4. THE Recourse_Platform SHALL expose no health route on the private worker. Cloud Run reaches it by its TCP port, and an unauthenticated request to it is refused.
5. THE Recourse_Platform SHALL NOT put any setting, version, hostname or tenant data in a health response.
6. THE Recourse_Platform SHALL forward `/healthz` and `/readyz` through Firebase Hosting to the API.
_Traces to old spec: R08.5 (operations); steering stack.md; audit 3 A8; old tasks 1.5_
### Requirement 12: Error body
**User Story:** As a client developer or an operator, I want every error to have one shape with a correlation ID, so that I can match a failure to a log line without seeing private detail.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL return every custom application error as the Problem body `{code, message, retryable, correlation_id}` with the error status as the HTTP status.
2. THE Recourse_Platform SHALL NOT put the HTTP status, a stack trace, an exception message, a SQL fragment or a request value in the Problem body.
3. THE Recourse_Platform SHALL use the request's correlation ID in the Problem body when a request is in progress, and SHALL generate one otherwise.
4. WHEN an unhandled exception occurs before a response starts, THE Recourse_Platform SHALL return 500 with code `internal_error`, message "Unable to process the request", `retryable` false and the correlation ID.
5. WHEN FastAPI request-schema validation fails before application handling, THE Recourse_Platform SHALL return the framework body `{detail: [...]}` and SHALL configure that body to omit rejected input values and private narrative.
6. WHEN an unknown route, unsupported method or application validation failure occurs, THE Recourse_Platform SHALL return the Problem body and SHALL NOT echo the rejected input.
7. THE Recourse_Platform SHALL NOT use 403 for an ownership failure (see `identity-and-organisations`).
8. THE Recourse_Platform SHALL use this distinction on the API and the worker.
_Traces to old spec: R02.4 (404, not 403); docs/04 section 5 (problem responses); steering trust-and-implementation ("sensitive narratives out of logs/URLs"); audit 3 A8; old tasks 1.5_
### Requirement 13: Response headers
**User Story:** As a client, I want private responses never to be stored by my browser or a proxy, so that a shared device does not keep my matter.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL set `Cache-Control: no-store, private` and `X-Content-Type-Options: nosniff` on every HTTP response of the API and the worker, including errors, 404s and 401s.
2. THE Recourse_Platform SHALL replace a cache header set by a route with `no-store, private`.
3. THE Recourse_Platform SHALL preserve the status and body of each response and SHALL pass a streaming body through without buffering it.
4. THE Recourse_Platform SHALL set `X-Request-ID` to the server-generated correlation ID on every HTTP response, and SHALL NOT trust or echo an inbound ID.
5. WHEN Firebase Hosting serves the frontend, THE Recourse_Platform SHALL send `Cache-Control: no-store`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer` for every path, and SHALL send `public, max-age=31536000, immutable` only for fingerprinted files under `/assets/`.
_Traces to old spec: audit 3 A8 and C item 11 (non-cacheable headers on private responses); steering trust-and-implementation ("sensitive narratives out of logs/URLs"); old tasks 1.5_
### Requirement 14: API documentation routes
**User Story:** As an operator, I want no schema or interactive docs on a deployed API, so that a stranger cannot read the route list.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL disable `/docs`, `/redoc` and `/openapi.json` on the API in `staging` and `production`.
2. THE Recourse_Platform SHALL disable them on the worker in every environment.
3. THE Recourse_Platform MAY serve them in `development`.
4. THE Recourse_Platform SHALL NOT forward them through Firebase Hosting.
5. THE Recourse_Platform SHALL check in the post-deploy script that `/docs` answers 404 on the deployed API URL.
_Traces to old spec: R08.5; audit 3 A8; review 2026-11-08 item 10 (staging also exposes `/docs`); steering trust-and-implementation; old tasks 1.5_
### Requirement 15: Operational events and private content
**User Story:** As an operator, I want logs I can search that never hold a client's words, so that reading logs is not a privacy event.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL write one `http_request` event per HTTP request with UTC timestamp, severity, component, correlation ID, method, matched route template, status, duration and outcome (`completed`, `failed` or `interrupted`).
2. THE Recourse_Platform SHALL log an unmatched path as `unmatched` and SHALL NOT log the requested path.
3. THE Recourse_Platform SHALL NOT log request or response bodies, headers, query strings, raw resource IDs, exception messages or filenames.
4. THE Recourse_Platform SHALL write one `operation_failed` event for a failed dispatch or worker step with the operation name, correlation ID, exception class and the SHA-256 of the record ID.
5. THE Recourse_Platform SHALL limit an exception class name to a valid identifier of at most 64 characters, and SHALL log `Exception` otherwise.
6. THE Recourse_Platform SHALL disable the logs of known library namespaces that can hold payloads (LiteLLM, httpx, urllib3, boto3, google, vertexai, SQLAlchemy engine and pool) at startup.
7. THE Recourse_Platform SHALL turn off the gunicorn access log, which holds full query strings, and SHALL send the gunicorn error log to standard error.
8. THE Recourse_Platform SHALL hide SQL bind parameters in both database modes.
9. WHEN a response has started and the app then fails, THE Recourse_Platform SHALL interrupt the response with `ResponseInterrupted`, SHALL NOT present it as complete, and SHALL omit the original cause.
10. THE Recourse_Platform SHALL keep operational events separate from authority receipts, step ledgers and review records, and SHALL NOT treat a log line as an approval or a receipt.
11. THE Recourse_Platform SHALL NOT add a tracing agent or SDK callback exporter without a reviewed private-data design.
12. THE Recourse_Platform SHALL keep the database driver's own error text out of the HTTP response and the general log.
_Traces to old spec: steering trust-and-implementation ("sensitive narratives out of logs/URLs"); R08.3 (privacy gates before pilot); docs/04; audit 3 A8; `backend/README.md` "Operational events"; old tasks 1.5_
### Requirement 16: Scrubbed tracebacks
**User Story:** As an operator, I want to see where an unhandled error happened without seeing what it held, so that I can diagnose a production failure.
#### Acceptance Criteria
1. WHEN an unhandled exception occurs on a request or in a worker step, THE Recourse_Platform SHALL log, in the existing event, a list of frames with the file path relative to the application or the package, the function name and the line number, for at most 30 frames and at most three chained causes.
2. THE Recourse_Platform SHALL NOT log a frame's source text, local variables, an exception message or an exception argument.
3. THE Recourse_Platform SHALL log a fingerprint, the SHA-256 of the exception class and the frame list, so that equal failures group.
4. THE Recourse_Platform SHALL format the event so that Google Cloud Error Reporting can group it, and SHALL carry the service name and revision.
5. THE Recourse_Platform SHALL use the same helper for `record_failure` and for the request failure path.
6. THE Recourse_Platform SHALL test that a private value in a local variable, a message and an argument never appears in the event.
_Traces to old spec: steering trust-and-implementation ("sensitive narratives out of logs"); R08.3; review 2026-11-06 item 12; review 2026-11-08 item 12; owner direction; old tasks 1.5_
### Requirement 17: Database runtime
**User Story:** As an operator, I want one way to reach the database in each mode and no fallback between them, so that a deployed service never connects to the wrong database.
#### Acceptance Criteria
1. WHEN `DATABASE_CONNECTION_MODE` is `url`, THE Recourse_Platform SHALL connect with `DATABASE_URL` through psycopg.
2. WHEN `DATABASE_CONNECTION_MODE` is `cloud_sql_iam`, THE Recourse_Platform SHALL connect through the Cloud SQL Python Connector with native asyncpg, automatic IAM authentication and lazy refresh, with `CLOUD_SQL_IP_TYPE` and the connect timeout from settings.
3. THE Recourse_Platform SHALL NOT use `DATABASE_URL` or a password when `cloud_sql_iam` is selected, and SHALL NOT fall back to it when the connector fails.
4. THE Recourse_Platform SHALL create the connector on the first connection, in the running event loop, and SHALL NOT contact Google when the app is imported or when offline migrations run.
5. THE Recourse_Platform SHALL size each pool from `DATABASE_POOL_SIZE`, `DATABASE_MAX_OVERFLOW` and `DATABASE_POOL_TIMEOUT_SECONDS`, and SHALL ping connections before use.
6. WHEN a service shuts down, THE Recourse_Platform SHALL dispose the pool first and then close the connector, even if the pool cleanup fails.
7. THE Recourse_Platform SHALL run migrations only as a separate step (`alembic upgrade head`) under a migration identity, and SHALL NOT run them at API or worker startup.
8. THE Recourse_Platform SHALL give the API and worker identities data access only (DML), and SHALL keep DDL and extension rights with the migration identity.
9. THE Recourse_Platform SHALL use the same image digest for the API, the worker and the migration job of one release.
_Traces to old spec: stack steering (Database, "Cloud SQL connector … IAM auth"); R08.6; docs/06 D24, D30; audit 3 A8; old tasks 1.4, 1.5_
### Requirement 18: Runtime image
**User Story:** As an operator, I want one small, locked image that holds nothing it does not need, so that what I deploy is what I tested.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL build one image from `backend/Dockerfile` that serves the API, the worker and the migration job.
2. THE Recourse_Platform SHALL install dependencies from `uv.lock` without development dependencies (`uv sync --frozen --no-dev`).
3. THE Recourse_Platform SHALL run the image as UID 10001 and SHALL NOT include `.env`, tests, test tooling or local credentials.
4. THE Recourse_Platform SHALL package the Alembic migrations in the image.
5. WHEN the container starts, THE Recourse_Platform SHALL run `python -m app.server`, which starts gunicorn with one UvicornWorker on `PORT` (default 8080), a timeout and graceful timeout equal to the worker request timeout, and no access log.
6. IF `RECOURSE_COMPONENT` is not `api` or `worker`, or `PORT` is not a number from 1 to 65535, THEN THE Recourse_Platform SHALL refuse to start.
7. THE Recourse_Platform SHALL verify the image in CI with `scripts/check_runtime_image.py` using synthetic, action-free settings, and SHALL NOT call a provider or deploy.
8. THE Recourse_Platform SHALL pin the image by digest in the service files.
_Traces to old spec: R08.6; stack steering (Backend API, Background workers); audit 3 A8; old tasks 1.4, 1.5_
### Requirement 19: Cloud Run services
**User Story:** As an operator, I want two services with the access and scaling the design needs, so that the public API cannot be used to reach the worker.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL deploy two Cloud Run services in `europe-west1`: `recourse-api` and `recourse-worker`, each from its service file.
2. THE Recourse_Platform SHALL run the API with `minScale` 1, request timeout 300 seconds and its own service account.
3. THE Recourse_Platform SHALL run the worker with `minScale` 0, request timeout 300 seconds, its own service account and internal ingress, with `roles/run.invoker` held only by the Cloud Tasks and Cloud Scheduler identities.
4. THE Recourse_Platform SHALL run the ClamAV scanner as a sidecar of the worker, pinned by digest, and SHALL start the worker only after the sidecar is up.
5. WHEN the organisation policy blocks a public invoker binding, THE Recourse_Platform SHALL disable the invoker IAM check on the API only, and SHALL rely on Clerk token verification for every application route.
6. THE Recourse_Platform SHALL keep the worker's invoker IAM check on.
7. THE Recourse_Platform SHALL set every deployed setting explicitly in the service file, including `ENVIRONMENT`.
8. THE Recourse_Platform SHALL deploy a service with `--project` and `--region` set explicitly, and SHALL NOT use the active CLI project as an implicit target.
9. THE Recourse_Platform SHALL record the image digest and the service revision of each release.
_Traces to old spec: R08.6 (authenticated Cloud Run worker Services in europe-west1); stack steering (Durable tasks, Region); docs/06 D30, D35, D38, D39; audit 3 A8; old tasks 1.4, 1.5_
### Requirement 20: Queue, scheduler and identities
**User Story:** As an operator, I want the queue, the schedule and every identity to be defined in one place, so that I can rebuild the deployment and review who can do what.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL use one Cloud Tasks queue in `europe-west1`, `recourse-jobs`, with retry settings of 10 attempts, 10 to 300 seconds backoff and 4 doublings.
2. THE Recourse_Platform SHALL use one Cloud Scheduler job, `recourse-reconcile`, that calls `POST /tasks/reconcile` on the worker every minute with an OIDC token for the scheduler identity.
3. THE Recourse_Platform SHALL use five service accounts: API, worker, tasks invoker, scheduler and migrator.
4. THE Recourse_Platform SHALL grant `roles/cloudtasks.enqueuer` on the queue, and `roles/iam.serviceAccountUser` on the tasks invoker identity, to the API and worker accounts only.
5. THE Recourse_Platform SHALL grant `roles/run.invoker` on the worker to the tasks invoker and scheduler accounts only.
6. THE Recourse_Platform SHALL grant object access on the private document bucket to the API and worker accounts only, on that bucket only.
7. THE Recourse_Platform SHALL grant `roles/cloudsql.client` and `roles/cloudsql.instanceUser` to each runtime identity and SHALL create an IAM database user for each.
8. THE Recourse_Platform SHALL grant Secret Manager access to the identities that read the secret, and to no others. A secret with no runtime reader SHALL have none.
9. THE Recourse_Platform SHALL keep the queue, scheduler job, service accounts, IAM bindings, secrets, bucket and migration job defined in version-controlled files, and SHALL NOT rely on prose alone.
10. WHEN the reconcile sweep fails or dispatch is not configured, THE Recourse_Platform SHALL show the failure as a failing scheduler job and not hide it.
_Traces to old spec: R08.6; stack steering (Durable tasks, "authenticated OIDC requests and restricted invocation permissions"); docs/06 D30, D35; audit 3 A3 and A8; durable-runtime Introduction; old tasks 1.4, 1.5_
### Requirement 21: Regions and providers
**User Story:** As an operator, I want the regions and provider routes written down and enforced, so that a client's data goes only where the decisions say.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL place Cloud Run, Cloud SQL, the document bucket, Cloud Tasks and Cloud Scheduler in `europe-west1` (D24, D30).
2. THE Recourse_Platform SHALL call the primary model through Vertex AI at `global`, and SHALL use `global` only for model calls (D39).
3. THE Recourse_Platform SHALL call the bulk and fallback models through AWS Bedrock in `eu-north-1`, through the EU geo inference profiles (`bedrock/eu.anthropic.*`) and not the global profiles (D37, D39).
4. THE Recourse_Platform SHALL route every model call through LiteLLM in the private worker service. Neither the API service nor business logic SHALL call a provider SDK directly.
5. THE Recourse_Platform SHALL give the AWS role only the invoke and count-tokens actions, only on the two EU inference profiles and their underlying EU foundation models through those profiles.
6. THE Recourse_Platform SHALL limit model-invocation identity and permissions to the worker service account and SHALL give the API service no model-call path. The API SHALL persist requests and dispatch authenticated worker wakes only.
7. THE Recourse_Platform SHALL limit the AWS trust policy to the worker service account and the audience `recourse-aws-bedrock`.
8. THE Recourse_Platform SHALL keep `stack.md` and `opensrc-references.md` aligned with D37, D39 and D50: AWS is `eu-north-1` with EU profiles, Vertex model calls use `global`, and external examples of direct provider calls are non-normative patterns that cannot authorise Recourse application code.
9. THE Recourse_Platform SHALL NOT claim that an EU endpoint means EU-only processing. It SHALL state that Gemini calls at `global` may be processed outside the EU (D39).
10. THE Recourse_Platform SHALL refuse any region outside the list in the deployment check.
_Traces to old spec: stack steering (Region, Services, LLM routing); R08.6; docs/06 D24, D30, D37, D39; review 2026-11-06 item 13; review 2026-11-08 item 13; audit 3 A8 and Differences; old tasks 1.4_
### Requirement 22: Firebase Hosting
**User Story:** As a client, I want the web app and the API to share one address, so that sign-in works and no worker address is exposed.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL serve `frontend/dist` from Firebase Hosting and use `index.html` for every path that is not an API path.
2. THE Recourse_Platform SHALL forward `/v1`, `/v1/**`, `/healthz` and `/readyz` to `recourse-api` in `europe-west1`.
3. THE Recourse_Platform SHALL NOT forward any worker path through Hosting.
4. THE Recourse_Platform SHALL keep API requests to the same origin as the app, authenticated by the Clerk bearer token.
5. THE Recourse_Platform SHALL build the frontend with the production Clerk publishable key for a release, and SHALL stop the release if the bundle holds a `pk_test_` key.
6. THE Recourse_Platform SHALL keep every request that Hosting forwards inside Hosting's 60-second dynamic request limit, by returning 202 with a job for model work.
7. THE Recourse_Platform SHALL name the Hosting site and project explicitly in the deploy command.
_Traces to old spec: R08.6; R15.1 (the deployed UI is the real application); stack steering (Frontend); docs/06 D30; audit 3 A8; old tasks 1.5, 10.4 (the deployed URL itself is roadmap)_
### Requirement 23: CI
**User Story:** As a developer, I want every change checked by the same jobs, so that a change that breaks a gate cannot merge unseen.
#### Acceptance Criteria
1. WHEN a change is pushed to `main` or a pull request opens, THE Recourse_Platform SHALL run four jobs: `backend`, `frontend`, `spec` and `runtime-image`.
2. THE Recourse_Platform SHALL run in `backend`: ruff on `app`, `tests` and the Open Alvary contract script; mypy on `app`; `alembic upgrade head`; `alembic check`; and `pytest -q`, against a pgvector PostgreSQL service.
3. THE Recourse_Platform SHALL run in `frontend`: `npm run typecheck`, `npm test` and `npm run build`.
4. THE Recourse_Platform SHALL run in `spec`: `scripts/check_spec_package.py --expected-version 0.9.0` and, as a separate step, `scripts/sync_implementation_plan.py --check` (the per-spec graph and roadmap plan check, added in the 0.9.0 migration). That step is owned by `roadmap` task 2.1 and its Requirement 23 (conflict C21); this spec adds no second step for it.
5. THE Recourse_Platform SHALL build the locked image in `runtime-image` after the other three jobs pass and SHALL run `scripts/check_runtime_image.py` on it.
6. THE Recourse_Platform SHALL give the CI token read-only repository access.
7. THE Recourse_Platform SHALL use only test-only values in CI: `TEST_AUTH_SECRET`, `LLM_PROVIDER=mock`, `ENVIRONMENT=development`, a throwaway PostgreSQL password, and a placeholder Clerk key that is not a credential.
8. THE Recourse_Platform SHALL NOT deploy, sign in, call a model or use a live credential in CI.
9. THE Recourse_Platform SHALL document why the Clerk placeholder exists: without a publishable key Vite removes the app from the bundle.
10. THE Recourse_Platform SHALL pin third-party actions to a commit or an exact version.
11. THE Recourse_Platform SHALL run the browser specs for accessibility, keyboard use and feedback in CI. The screenshot specs SHALL run only after an approved Linux baseline set exists (requested by `personal-agent` task 10.7).
_Traces to old spec: R08.5; R15.1 (CI runs the real code, not a demo build); package-integrity steering ("Preserve every P0 task and approval gate"; plan validator); stack steering; audit 3 A8; old tasks 1.5_
### Requirement 24: Evidence files
**User Story:** As a reviewer, I want each evidence file to say what it checked and what it did not, so that a local check is never read as live proof.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep evidence files in `backend/evidence/` as dated JSON.
2. THE Recourse_Platform SHALL state in each file its date, its scope and its boundaries, including whether anything was deployed and whether live provider access was verified.
3. THE Recourse_Platform SHALL label local and synthetic checks as local and synthetic, and SHALL NOT use them as live readiness evidence.
4. THE Recourse_Platform SHALL NOT put a secret, a token, a private matter or a client name in an evidence file.
5. THE Recourse_Platform SHALL record the source commit or source hashes of the code a file describes.
6. WHEN a file records a rate or a price review, THE Recourse_Platform SHALL record its source, date and expiry, and SHALL state that it is not loaded automatically.
7. THE Recourse_Platform SHALL treat a configured name, a passing unit test and the capability report as non-evidence of live access.
8. THE Recourse_Platform SHALL keep a later file from silently replacing an earlier one. A new check is a new dated file.
_Traces to old spec: R08.5 (test-only success implies no live access); R15.6 (record the deployed build and receipts, referenced); steering trust-and-implementation ("Live integration evidence gates M4"); audit 3 A8; old tasks 10.11 (format only)_
### Requirement 25: Live readiness evidence
**User Story:** As the owner, I want the credentialed checks recorded in one format, so that M4, the pilot and the recording rest on facts.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL record each credentialed check with the date, the command, the exact resource ID returned, the region and the outcome, and SHALL redact confidential detail.
2. THE Recourse_Platform SHALL cover these checks, as `infra/cloud-run/README.md` section 6 lists them: a capability snapshot from each service; the Vertex primary model at the configured location; the Bedrock bulk and fallback models through federation; Clerk sign-in, an expired token and a wrong `azp`; worker invocation by an unauthenticated caller and by a caller outside the allowlist, and the form of the forwarded `Authorization` header; a Cloud Tasks wake end to end; recovery after a stopped worker and a paused queue; and the measured step durations against the 240, 300 and 360 second limits.
3. THE Recourse_Platform SHALL also record the checks of the document bucket and scanner: an EICAR file is quarantined, a stopped sidecar keeps a version quarantined, and the bucket refuses public access.
4. THE Recourse_Platform SHALL record the live Open Alvary schema, entitlement and coverage checks (`legal-research`).
5. THE Recourse_Platform SHALL keep `live_access` set to `not_verified` in every report until the matching evidence exists.
6. THE Recourse_Platform SHALL treat the recording of this evidence as the gate of task 10.11 and milestone M4. This feature supplies the format and the report. The `roadmap` spec owns the gate.
7. THE Recourse_Platform SHALL fail a check visibly when a resource is missing, and SHALL NOT mark it passed.
8. THE Recourse_Platform SHALL take the Open Alvary checks from `legal-research` task 10 and the worker restart, step-duration and forwarded-token checks from `durable-runtime` task 8: those specs run them and write their files in the format of Requirement 24 (task 12.1). Task 12.2 runs the other checks of criterion 2, and task 12.3 the document bucket and scanner checks of criterion 3. The gate that reads all of them is `roadmap` Requirement 5 and task 4.2 (conflict C18).
9. THE Recourse_Platform SHALL record an end-to-end smoke check for the in-app notification of Requirement 35: event commit, deduplicated notice creation, authorised listing, unauthorised omission and no private content in the notice. Email evidence SHALL remain blocked until an email sender exists.
_Traces to old spec: R08.5; R15.6 (the recording follows the live checks); R19.1; steering trust-and-implementation ("Live integration evidence gates M4"); docs/06 D33; old tasks 10.11 (format; the gate is roadmap)_
### Requirement 26: The deployed application is the real application
**User Story:** As an evaluator, I want the deployed app to be the same build that was tested, with real integrations, so that nothing I see is staged.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL deploy one application whose UI, API, authentication, database, worker, queue, model calls, document pipeline and Open Alvary adapter are the ones that CI built.
2. THE Recourse_Platform SHALL NOT add a separate demo deployment, demo account, canned response or recording-only bypass.
3. THE Recourse_Platform SHALL use ordinary tenant and matter permissions to isolate labelled sample matters from other users' data.
4. THE Recourse_Platform SHALL report an unavailable integration as blocked and SHALL NOT simulate it.
5. THE Recourse_Platform SHALL record the image digest, configuration and revision of the deployment that an evaluation or a recording used.
6. THE Recourse_Platform SHALL leave the recording itself (old task 10.6) and the deployed-URL acceptance (old task 10.4) to the `roadmap` spec.
_Traces to old spec: R15.1 (deployment-integrity part), R15.7, R08.4; steering product.md (D33, D34), package-integrity ("no separate demo implementation, mock integrations or canned outcomes"); old tasks 1.5, 10.4 (roadmap)_
### Requirement 27: Repository integrity
**User Story:** As a maintainer, I want the repository to keep what the submission needs and nothing it must not hold, so that a clean checkout is complete and safe.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep `.kiro` at the repository root and SHALL NOT list it in `.gitignore`.
2. THE Recourse_Platform SHALL keep an OSI-approved licence file at the repository root. It is the MIT licence.
3. THE Recourse_Platform SHALL track no `.env` file other than `.env.example`.
4. THE Recourse_Platform SHALL keep generated files, caches and logs (`*.log`, `dist/`, virtual environments, `node_modules/`) out of version control.
5. THE Recourse_Platform SHALL keep `.opensrc` out of version control, because it is a machine-specific link.
6. THE Recourse_Platform SHALL run a check in CI that fails if a tracked file matches a secret pattern or an ignored path is tracked.
_Traces to old spec: R15.3, R15.4; steering package-integrity; old tasks 1.6 (the check is here; making the repository public is `roadmap` Requirement 19.1, conflict C20), 1.5_
### Requirement 28: Model rate expiry
**User Story:** As an operator, I want to know before the approved rates expire, so that model calls do not stop without warning.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL refuse a model call when its rate has expired, and SHALL NOT treat a missing rate as free (`usage-budgets`).
2. THE Recourse_Platform SHALL show, in the capability report, the expiry date and days left for each configured rate (Requirement 9.3).
3. THE Recourse_Platform SHALL document one refresh procedure: review the provider price page, update `MODEL_BUDGET_RATES` in both service files with a new source, date and expiry of at most 90 days, and deploy both services.
4. THE Recourse_Platform SHALL warn the operator at least 14 days before the earliest expiry.
5. THE Recourse_Platform SHALL keep the API and worker service files carrying the same rates, and SHALL test that they do.
6. THE Recourse_Platform SHALL keep the local rate files in `backend/config/` out of deployed services.
_Traces to old spec: docs/06 D39 item 4 (90-day expiry); usage-budgets Open question 10; steering trust-and-implementation ("Reserve task and aggregate budgets atomically"); old tasks 1.4_
### Requirement 29: Retention classes, deletion and backups
**User Story:** As a client, I want to know how long my data is kept and when it is really gone, so that deleting it means something.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL have an approved list of retention classes before a real-user pilot: abandoned drafts, submitted inquiries, documents and extractions, consent and authority receipts, audit and operational logs, professional records, matter work memory and backups.
2. THE Recourse_Platform SHALL state for each class its keep period, its deletion trigger and its legal or professional exception, and SHALL NOT invent a fixed duration before the owner approves one.
3. THE Recourse_Platform SHALL apply the approved period to the stored data by a job or a bucket rule, and SHALL NOT add a lifecycle rule that deletes originals before the policy is written.
4. WHEN a client deletes a document, THE Recourse_Platform SHALL remove every stored generation of its originals after the deletion commits, and SHALL retry a failed removal in the reconcile sweep (`private-documents` owns the behaviour).
5. THE Recourse_Platform SHALL state the backup window for deleted data: the Cloud SQL backup retention, the bucket's 7-day soft-delete window and any noncurrent versions.
6. WHEN the platform reports a deletion as complete, THE Recourse_Platform SHALL say what remains until the backup window ends (`matters-and-memory` Requirement on honest completion).
7. THE Recourse_Platform SHALL test a database restore and record the date and result, and SHALL NOT call backups verified without that test.
8. THE Recourse_Platform SHALL let a client see what is saved, export their preparation record and ask for deletion, and SHALL separate profile deletion from private-record deletion.
9. THE Recourse_Platform SHALL show the retention classes and outstanding professional retention obligations to users before production.
_Traces to old spec: R08.2 (retention and deletion parts); R11.4 (forgetting, referenced); old task 9.4 (retention classes); docs/01 section 7 ("Users MUST see what is saved"), docs/03 section 6, docs/06 (retention of matter work memory); matters-and-memory Open question 3; old tasks 9.4_
### Requirement 30: Provider data handling
**User Story:** As a client, I want to know which providers see my data and where, so that I can decide what to share.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep a written record for each provider that receives client content: Vertex AI, AWS Bedrock, Clerk, Google Cloud Storage, Cloud SQL, the ClamAV sidecar (local to the worker) and Open Alvary.
2. THE Recourse_Platform SHALL state for each provider what it receives, where it is processed, whether it keeps the data and whether it trains on it, from the provider's own terms.
3. THE Recourse_Platform SHALL send no private document bytes, confidential identifier or full client narrative to the Open Alvary corpus search.
4. THE Recourse_Platform SHALL tell users, in a privacy notice before a real-user pilot, that Gemini calls at `global` may be processed outside the EU (D39).
5. THE Recourse_Platform SHALL NOT enable an OCR provider before the owner approves its processor, data terms and cost (D38 item 4).
6. THE Recourse_Platform SHALL NOT use a client upload, a lawyer correction or a held-out release case to train a model without a separate recorded decision.
7. THE Recourse_Platform SHALL refuse ambient provider callbacks, logging hooks and shared caches for private model calls.
_Traces to old spec: R08.2 (provider handling); old task 9.4 (provider handling); steering trust-and-implementation ("never send private document bytes … to corpus search"; Document 12 on training); docs/06 D38, D39; old tasks 9.4_
### Requirement 31: Incident procedures
**User Story:** As an operator, I want a written procedure for the failures that matter, so that I act quickly and the same way each time.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL have a written procedure, approved before a real-user pilot, for each of: a suspected leak of client content; a leaked secret; a wrong disclosure to a professional; a model or provider outage; a failed or stuck worker; a corrupted or lost database; and a critical error in an activated advisory category.
2. THE Recourse_Platform SHALL state in each procedure who decides, who is told, what is switched off, what is recorded and how service resumes.
3. WHEN a critical incident affects an advisory category, THE Recourse_Platform SHALL suspend that category until regression and authorised reactivation (`legal-research` owns the switch).
4. THE Recourse_Platform SHALL provide a way to stop all new model work and all outbound sends without a code change.
5. THE Recourse_Platform SHALL practise one incident exercise and record its date, scenario and findings before the pilot.
6. THE Recourse_Platform SHALL keep incident records separate from client content.
_Traces to old spec: old task 9.4 (incident procedures); R23 and R28 (critical incident suspends a category, referenced); docs/05 (E10 Operations: "Incident exercise and audit review"); steering trust-and-implementation; old tasks 9.4_
### Requirement 32: Operator action record
**User Story:** As an owner, I want every operator action on a profile, an agent or a record to be recorded with a reason, so that operator power is accountable.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL record each operator action that changes a profile, a verification, an agent's status, a handle, a rate or a category: who, what, on which object, when and why.
2. THE Recourse_Platform SHALL write the record in the same transaction as the action.
3. THE Recourse_Platform SHALL keep the record append-only.
4. THE Recourse_Platform SHALL record the operator by a stable ID and SHALL NOT expose a raw auth subject in a client-facing response.
5. THE Recourse_Platform SHALL leave profile reporting, agent suspension, support-purpose access and data requests to `professional-presence` (its Requirements 28 to 32), and SHALL apply this record to their actions.
6. THE Recourse_Platform SHALL give no operator a default right to read private matter content.
_Traces to old spec: R08.1 (accountable operation); old task 9.3 (referenced); steering trust-and-implementation ("Private records remain private"); professional-presence Open questions 9 and 11; identity-and-organisations Open question 8; old tasks 9.3_
### Requirement 33: Alerts and monitoring
**User Story:** As an operator, I want to be told when the platform is failing, so that I find out before a client does.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL alert the operator when the reconcile scheduler job fails, when `/readyz` fails, when the 5xx rate rises, when jobs stay queued longer than the redispatch window, when the Cloud Tasks queue backs up, and when a model rate is within 14 days of expiry.
2. THE Recourse_Platform SHALL test each alert with a synthetic failure before the pilot.
3. THE Recourse_Platform SHALL restrict log reader access to named operators and SHALL set a retention period for general logs.
4. THE Recourse_Platform SHALL keep payload debugging off for provider and SQL logs on private matters.
5. THE Recourse_Platform SHALL verify managed request logs and third-party SDK output in the deployment before it serves private matters.
_Traces to old spec: R08.3 (privacy and retry gates before pilot); `infra/cloud-run/README.md` "Operational logging"; docs/05 E10; audit 3 A8; old tasks 1.5, 9.4_
### Requirement 34: Kiro hooks and usage record
**User Story:** As the owner, I want the Kiro hooks the steering asks for and an honest record of how Kiro was used, so that the submission is truthful.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep real Kiro hooks, created by Kiro in its supported format, once implementation has begun.
2. THE Recourse_Platform SHALL NOT invent a hook schema or an execution history.
3. THE Recourse_Platform SHALL keep `.kiro/hooks/README.md` true: it SHALL NOT say that no application source exists.
4. THE Recourse_Platform SHALL record Kiro usage in `KIRO_USAGE.md` as it happens, and SHALL NOT present planning prepared outside Kiro as Kiro-driven work. This spec owns the upkeep of the log; `roadmap` Requirement 19.4 and 19.7 build the submission write-up from it (conflict C19).
5. THE Recourse_Platform SHALL keep the spec package check passing after steering or spec files change, and SHALL refresh the manifest and reading editions as `KIRO_START_HERE.md` says.
_Traces to old spec: R15.5 (Kiro usage recorded honestly: the hooks and the upkeep of the log are here; the submission write-up is `roadmap` Requirement 19.4); steering trust-and-implementation ("Add real Kiro hooks … when implementation begins"), package-integrity; review 2026-11-06 item 14; review 2026-11-08 "hook format evidence"; old tasks 1.2, 1.7 (roadmap)_
### Requirement 35: In-app notifications
**User Story:** As a screener or client, I want a safe in-app notice when gated work needs attention or changes state, so that P0 notification evidence has a real implementation owner without exposing private content.
#### Acceptance Criteria
1. WHEN a screening, exact-consent, held-request, review or consultation event needs a person to act, THE Recourse_Platform SHALL create one durable in-app notification for the authorised recipient principal in the same transaction as the event or through a transactional outbox intent.
2. THE Recourse_Platform SHALL store only the notification type, authorised principal, protected object id, safe status code, creation time, read time and stable deduplication key.
3. THE Recourse_Platform SHALL NOT store a party name, client name, matter narrative, fact value, document name, quote, draft or package content in a notification.
4. WHEN an authorised principal lists notifications, THE Recourse_Platform SHALL return only that principal's notifications and SHALL resolve any safe display label from current authorised records.
5. IF a caller is not authorised for a notification's protected object, THEN THE Recourse_Platform SHALL omit the notification and SHALL NOT reveal that the object exists.
6. WHEN the same event is retried, THE Recourse_Platform SHALL reuse the deduplication key and SHALL create at most one notification.
7. WHEN authority is withdrawn, THE Recourse_Platform SHALL stop future notification access to the protected object and SHALL leave only a content-free audit record.
8. THE Recourse_Platform SHALL make in-app notification delivery the P0 notification smoke check. Email SHALL remain a separate `not_built` capability until an SES sender, outbox dispatch, receipt reconciliation, safe payload and live check are implemented.
_Traces to old spec: R24.2, R24.4 (safe progress notices), R08.4 (planned integrations labelled); `screening-and-consultation` Requirements 6 and 13; roadmap Requirements 2.6 and 5; old task 10.11 notification smoke evidence_
## Open questions
Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.
1. **How to make the container safe by default.** (Decided 2026-11-12: both options (a) and (b), as the reviews recommend. Built in task 1.1.) Requirement 2 needs a fix. Options: (a) `ENV ENVIRONMENT=production` in the runtime stage of the Dockerfile; (b) refuse `development` when `K_SERVICE` or `K_REVISION` is set; (c) both. The reviews recommend (c). Today: the Dockerfile sets no `ENVIRONMENT`; `config.py` defaults to `development`; `require_deployment_settings` returns at once in `development`. The two service files set `ENVIRONMENT=staging`, so the live services are not affected, but a revision without it would be. With (a), staging must be set by the service file, and a local `docker run` needs `-e ENVIRONMENT=development`.
2. **What the owner calls the first deployment.** The service files say `staging`; the Hosting site serves them. Options: (a) keep `staging` until the pilot, then switch to `production`; (b) deploy as `production` now. Today: `staging` serves `/docs` and `/openapi.json` because main.py hides them only in `production` (Requirement 14). Staging and production otherwise run the same checks.
3. **Docs routes in staging.** (Decided 2026-11-12: option (a), the stricter choice. `main.py` serves `/docs`, `/redoc` and `/openapi.json` only when `environment == "development"`. The owner can relax it, for example to serve them in staging, by changing that condition.) Original text: Requirement 14 says disable them in every deployed environment. Options: (a) change the condition to `environment == "development"`; (b) keep them in staging and rely on Hosting not forwarding them; (c) protect them with operator sign-in. Today: option (b) by accident. `deploy-api.sh` expects 404 on `/docs` and would print 200 for a `staging` service.
4. **Framework error shape. Decided 2026-11-12.** Custom application and domain errors use the Problem body `{code,message,retryable,correlation_id}`. FastAPI returns `{detail:[...]}` only when request-schema validation fails before application handling, and the validation body omits rejected input values and private narrative.
5. **`/readyz` failure code.** Options: (a) catch the database error and return 503 with a Problem body; (b) keep the generic 500. Today: the error reaches `RequestEvents` and returns 500 `internal_error`. Cloud Run and uptime checks treat any non-2xx as not ready, so both work. 503 says more.
6. **Infrastructure as code.** Requirement 20.9 wants version-controlled definitions. Options: (a) shell scripts of the `gcloud` commands now in `README.md` and `documents-setup.md`, checked in under `infra/`; (b) Terraform, which needs a decision record because the stack steering lists no alternative; (c) keep prose and record each run. Today: only the two Cloud Run service files, two deploy scripts and the two AWS policies are files. The queue, scheduler, service accounts, IAM bindings, secrets, bucket, Cloud SQL and the migration job exist only as prose with dated outcomes.
7. **Public identifiers.** The AWS account ID `008582146518`, the GCP project ID `recourse-513902`, a Clerk subject (`OPERATOR_SUBJECTS`) and the worker URL appear in docs, service files, scripts and evidence files. The owner has deferred this. Options: (a) keep them; (b) move them to untracked files and substitute them at deploy time; (c) keep project IDs and move the AWS account ID and operator subject. Today: all are tracked. None is a credential. Do not act on this until the owner decides.
8. **Retention classes and periods.** Requirement 29 needs numbers that only the owner and counsel can give. Options: (a) approve a first list before the pilot, with periods marked provisional; (b) keep the pilot to labelled sample matters and defer. Today: no class is defined. Documents are purged after deletion; the bucket keeps 7 days of soft-delete and object versions; Cloud SQL backups are on, with no stated window and no restore test.
9. **Alert tooling.** Requirement 33 needs a place. Options: (a) Cloud Monitoring alert policies and Error Reporting, defined by script; (b) an external service, which the stack steering does not allow without a decision record. Today: none exist.
10. **Where the operator record lives.** (Owned here; `professional-presence` Open question 9 and its task 5.5 use the answer.) Requirement 32 requires one generic audit record for profile, handle, verification, rate and category changes. The remaining implementation choice is the table shape. Verification decisions store a private stable internal reviewer id and resolve only a safe display name; raw auth subjects are not public reviewer values.
11. **Operator list.** (Owned here; `identity-and-organisations` Open question 8 and task 4.7 point to this one.) Operators are a comma-separated setting. Options: (a) keep it and document that a change needs a new revision; (b) store operators in a table with who added whom. Today: (a). This is also `identity-and-organisations` Open question 8.
12. **Pinned dependencies.** The steering asks for exact or pinned versions. Options: (a) accept `uv.lock` and `npm ci` as the pin, with ranges in `pyproject.toml`; (b) pin exact versions in `pyproject.toml`; (c) add a CI check that the lock file is current. Today: (a), and CI uses `uv sync --locked`. GitHub Actions are pinned by tag (`@v4`), not by commit.
13. **Kiro hooks.** Requirement 34 needs Kiro-created hooks. Options: (a) create the hooks the README lists through the Kiro hook UI; (b) record why they are deferred. Today: `.kiro/hooks/README.md` is the only file, and it says "no application source exists", which is no longer true.
14. **Region and provider route. Decided 2026-11-12 (D37, D39 and D50).** Vertex model calls use `global`; AWS Bedrock and SES use `eu-north-1`, with `bedrock/eu.anthropic.*` profiles; every other GCP resource stays `europe-west1`. All model calls use LiteLLM in the private worker. External direct-provider examples are non-normative and cannot authorise Recourse code.
15. **Migration and image digests.** Requirement 17.9 wants one digest per release. Today: `documents-setup.md` records the migration job on digest `068c0f31…` and the services on `3ec7fe0c…`. Options: (a) re-run the migration job on the service digest at each release and record it; (b) accept a migration job that runs an earlier image.
