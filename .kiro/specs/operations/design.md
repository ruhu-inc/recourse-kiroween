# Design Document
## Overview
This design covers how the platform is configured, checked, reported on, observed and deployed. It describes the code and infrastructure files as they are at HEAD `d4ea196`, then lists where they are behind the requirements.
The design has six parts:
1. **Configure.** `Settings` in `app/core/config.py` loads environment variables once (`get_settings` is cached). `ENVIRONMENT` is `development`, `staging` or `production`. The default is `development`, and the runtime image does not change it. That is the fail-open gap (Requirement 2).
2. **Check and refuse.** `deployment_errors(settings, component)` in `app/core/deployment.py` lists failed checks as safe messages. `require_deployment_settings` raises `RuntimeError` in `staging` and `production`. `create_app()` (`app/main.py`) and `create_worker_app()` (`app/workers/service.py`) call it before they build the app. `python -m app.core.deployment` prints the same result as JSON.
3. **Report.** `capability_report(settings)` in `app/core/capabilities.py` builds one JSON report from settings and local state. `GET /v1/operator/capabilities` serves it to operators. `log_capabilities` is meant to log it at startup.
4. **Observe.** `RequestEvents` (`app/core/telemetry.py`) writes one JSON line per request and turns an unhandled error into a generic 500. `PrivateResponseHeaders` sets `no-store, private`. `Problem` (`app/core/problem.py`) is the error body. `/healthz` and `/readyz` are in `app/api/health.py`.
5. **Deploy.** One image (`backend/Dockerfile`) runs both components through `app/server.py`. Two Cloud Run service files, a Cloud Tasks queue, a Cloud Scheduler job, Secret Manager, Firebase Hosting and AWS federation make up the deployment. CI builds and checks the image.
6. **Prove and retain.** Evidence files in `backend/evidence/` record local and synthetic checks. Live readiness evidence (old task 10.11) is not recorded yet. The data lifecycle (retention classes, backups, provider handling, incidents) is mostly not written.
The code has one rule that runs through all six parts: configured is not live. Every report says `live_access: not_verified` until a credentialed check is recorded.
This feature does not own the behaviour of the worker, the budgets, the research adapter or the document pipeline. It owns the settings, the services and the evidence around them.
## Architecture
### Deployment topology
```mermaid
flowchart LR
    U[Client browser] -->|HTTPS| FH[Firebase Hosting<br/>site recourse-513902]
    FH -->|/v1/**, /healthz, /readyz rewrite| API[Cloud Run recourse-api<br/>min 1, timeout 300 s<br/>public, Clerk-guarded]
    FH -->|everything else| STATIC[frontend/dist]
    API -->|Cloud SQL connector, IAM auth| SQL[(Cloud SQL recourse-pg<br/>europe-west1)]
    API -->|create task, OIDC as tasks-invoker| CT[Cloud Tasks queue recourse-jobs]
    CT -->|POST /tasks/process-job, OIDC| W[Cloud Run recourse-worker<br/>min 0, timeout 300 s<br/>ingress internal, IAM invoker]
    CS[Cloud Scheduler recourse-reconcile<br/>every minute] -->|POST /tasks/reconcile, OIDC| W
    W --- CLAM[ClamAV sidecar :3310]
    W -->|Cloud SQL connector| SQL
    API --> GCS[(GCS private documents bucket)]
    W --> GCS
    API -->|LiteLLM| VX[Vertex AI global/europe-west1]
    W -->|LiteLLM| VX
    API -->|ID token to STS, role recourse-bedrock| BR[Bedrock eu-north-1<br/>eu.anthropic.* profiles]
    W -->|same| BR
    W -->|HTTPS, key from Secret Manager| OA[Open Alvary API]
    MJ[Cloud Run job recourse-migrate<br/>alembic upgrade head] --> SQL
```
### Startup sequence
```mermaid
sequenceDiagram
    autonumber
    participant CR as Cloud Run
    participant S as app.server
    participant G as gunicorn + UvicornWorker
    participant F as create_app / create_worker_app
    participant D as require_deployment_settings
    CR->>S: python -m app.server (RECOURSE_COMPONENT, PORT)
    S->>S: server_command(): validate component and PORT, read request timeout
    S->>G: execvp gunicorn app.main:app | app.workers.service:app
    G->>F: import module (app = create_app())
    F->>D: settings, component
    alt environment is development
        D-->>F: return, no checks
    else staging or production
        D->>D: deployment_errors()
        D-->>F: RuntimeError if any message
    end
    F->>F: add PrivateResponseHeaders, RequestEvents; Problem handler; routers
    F->>F: log_capabilities()
    F-->>G: app
```
The import runs the factory, so a refusal stops the container before it listens. Cloud Run then marks the revision unhealthy.
### Lock and ownership
No transaction or row lock belongs to this feature. The database runtime only builds pools. The one ordering rule is the shutdown order: pool first, then connector (`DatabaseRuntime.close`).
## Components and Interfaces
### Endpoints
| Endpoint | Auth | Success | Errors |
|---|---|---|---|
| `GET /healthz` (API) | none | 200 `{"status": "ok"}` | none |
| `GET /readyz` (API) | none | 200 `{"status": "ready"}` after `SELECT 1` | database failure: 500 `internal_error` |
| `GET /v1/operator/capabilities` | signed-in operator | 200 capability report | 401 no sign-in; 404 not an operator |
| `POST /tasks/process-job`, `POST /tasks/reconcile` (worker) | OIDC invoker | see `durable-runtime` | 401, 403, 503 |
The worker has no health route. The API has docs routes (`/docs`, `/redoc`, `/openapi.json`) in `development` and `staging`.
The error body is `{code, message, retryable, correlation_id}`. The status is the HTTP status. `Problem` (an `HTTPException` subclass) carries it in `detail`, and the handler in each app factory returns `detail` as the body (`_problem_handler`). The unhandled-error 500 built by `RequestEvents` has the same four fields.
Framework errors do not go through `Problem`. An unknown route returns 404 `{"detail": "Not Found"}` and a wrong method returns 405 `{"detail": "Method Not Allowed"}`. I checked both locally with `TestClient` at HEAD. A request-validation error returns the framework's 422 `{"detail": [...]}`. I did not run a 422, but no `RequestValidationError` handler exists (`grep exception_handler`).
### Modules
| Module | Responsibility |
|---|---|
| `app/core/config.py` | `Settings`, `ModelBudgetRate`, `get_settings`. Two model validators: database connection and worker limits. Derived properties `effective_cloud_tasks_project`, `effective_vertex_project`, `effective_worker_audience`, `worker_invokers`. |
| `app/documents/settings.py` | `DocumentSettings` with prefix `DOCUMENTS_`. Storage, scanner, limits and ZIP bounds. Owned by `private-documents`; reported here. |
| `app/core/deployment.py` | `deployment_errors`, `require_deployment_settings`, `main` (the CLI). `_https_url` checks an HTTPS origin or URL. |
| `app/core/capabilities.py` | `capability_report`, `_model`, `substantive_responses`, `document_capability`, `log_capabilities`. |
| `app/api/capabilities.py` | `GET /v1/operator/capabilities`. 404 for a non-operator. |
| `app/core/telemetry.py` | `RequestEvents`, `record_failure`, `exception_name`, `configure_events`, `quiet_library_logs`, `ResponseInterrupted`, the `correlation_id` context variable. |
| `app/core/problem.py` | `Problem`, `not_found`, `conflict`, `unauthorized`. |
| `app/core/response_headers.py` | `PrivateResponseHeaders`. |
| `app/api/health.py` | `/healthz`, `/readyz`. |
| `app/server.py` | `server_command`, `main`. Builds the gunicorn command and `exec`s it. |
| `app/db/runtime.py` | `DatabaseRuntime`, `database_url`. URL mode and Cloud SQL IAM mode. |
| `app/db/session.py`, `app/db/lifecycle.py` | The module-level `database`, `engine`, `SessionLocal`, `get_session`; `database_lifespan` closes the runtime. |
| `backend/Dockerfile`, `.dockerignore`, `.gcloudignore` | The image and its allowlisted build context. |
| `infra/cloud-run/api-service.yaml`, `worker-service.yaml` | The two services. |
| `infra/cloud-run/deploy-api.sh`, `deploy-release.sh` | Apply the service files, publish Hosting and run status checks. |
| `infra/cloud-run/README.md`, `documents-setup.md` | The deployment guide and the dated record of what exists. |
| `infra/aws/bedrock-trust-policy.json`, `bedrock-invoke-policy.json` | AWS federation role. |
| `infra/docker-compose.yml`, `init-pgvector.sql` | Local PostgreSQL with pgvector. Not for deployment. |
| `firebase.json` | Hosting site, headers and rewrites. |
| `.github/workflows/ci.yml` | Four CI jobs. |
| `scripts/check_runtime_image.py` | Local checks of the built image. |
| `scripts/check_spec_package.py`, `sync_implementation_plan.py`, `refresh_spec_manifest.py` | Package integrity and the task graph. CI runs the first one. |
| `backend/evidence/*.json` | Dated evidence files. |
### Infrastructure as the repository records it
| Resource | Defined in | Notes |
|---|---|---|
| `recourse-api` | `api-service.yaml` | `minScale` 1, `maxScale` 5, 1 CPU, 1 GiB, concurrency 40, timeout 300, `ingress: all`, `invoker-iam-disabled`, `ENVIRONMENT=staging`, image by digest |
| `recourse-worker` | `worker-service.yaml` | `minScale` 0, `maxScale` 5, 1 CPU, 1 GiB, concurrency 4, timeout 300, `ingress: internal`, ClamAV sidecar (1 CPU, 3 GiB) pinned by digest, `ENVIRONMENT=staging` |
| Cloud Tasks queue `recourse-jobs` | `README.md` section 2 (command only) | 10 attempts, backoff 10 to 300 s, 4 doublings |
| Scheduler job `recourse-reconcile` | `README.md` section 3 (command only) | Every minute, OIDC as the scheduler account |
| Service accounts, IAM bindings | `README.md` section 4 and `documents-setup.md` (prose) | Five accounts |
| Cloud SQL `recourse-pg` | `documents-setup.md` (prose, dated 2026-11-10) | PostgreSQL 16, `db-g1-small`, IAM auth, backups on, deletion protection on, public IP with no authorised networks |
| Migration job `recourse-migrate` | `documents-setup.md` (prose) | Ran `alembic upgrade head` on image `068c0f31…` |
| Document bucket | `documents-setup.md` (commands) | Uniform access, public access prevention, versioning, 7-day soft delete |
| Secrets `open-alvary-api-key`, `recourse-pg-postgres-password` | `documents-setup.md` (prose) | The second has no runtime reader |
| AWS role `recourse-bedrock` | `infra/aws/*.json` | Trust: Google ID token, audience `recourse-aws-bedrock`, two service-account IDs. Permissions: invoke and count tokens on two EU profiles |
| Hosting site `recourse-513902` | `firebase.json` | Rewrites and headers |
### CI jobs
| Job | Steps | What it gates |
|---|---|---|
| `backend` | `uv sync --locked --extra dev`; ruff; mypy; `alembic upgrade head`; `alembic check`; `pytest -q` against a pgvector service. Env: `ENVIRONMENT=development`, `LLM_PROVIDER=mock`, `TEST_AUTH_SECRET` (test-only) | Code quality, migrations without drift, the full test suite |
| `frontend` | `npm ci`; typecheck; tests; build with a placeholder Clerk key | The UI compiles and its unit tests pass. Playwright specs are not run (Requirement 23.11). |
| `spec` | `check_spec_package.py --expected-version 0.9.0`, then `sync_implementation_plan.py --check` | Package integrity, then the per-spec task graphs and the roadmap plan. `backend/tests/test_spec_plan.py` also covers the second script inside `pytest`. |
| `runtime-image` | Needs the three above; builds the image; runs `check_runtime_image.py` | The image is non-root, has no `.env` or tests, applies the SDK privacy rules, refuses an unconfigured production start, hides docs and logs no private probe |
The workflow has `permissions: contents: read`. Actions are pinned by tag (`@v4`, `@v3`).
## Data Models
### Settings groups
`Settings` is a pydantic settings model read from the environment. Choices are `Literal` types: `ENVIRONMENT` is `development`, `staging` or `production`; `DATABASE_CONNECTION_MODE` is `url` or `cloud_sql_iam`; `WORKER_DISPATCH_MODE` is `none`, `cloud_tasks` or `local_http`. Numeric settings carry `ge` and `le` bounds. Secrets are `SecretStr` or empty strings by default, and this document records no values.
| Group | Settings (env name) | Notes |
|---|---|---|
| Environment | `ENVIRONMENT`, `LOG_LEVEL` | Default `development`, `INFO`. |
| Database | `DATABASE_URL`, `DATABASE_CONNECTION_MODE`, `CLOUD_SQL_INSTANCE`, `CLOUD_SQL_DATABASE`, `CLOUD_SQL_IAM_USER`, `CLOUD_SQL_IP_TYPE`, `DATABASE_CONNECT_TIMEOUT_SECONDS`, `DATABASE_POOL_SIZE`, `DATABASE_MAX_OVERFLOW`, `DATABASE_POOL_TIMEOUT_SECONDS` | `_check_database_connection` validates the two modes. Defaults: mode `url`, IP type `private`, connect timeout 30 s, pool size 5, overflow 5, pool timeout 30 s. |
| GCP | `GCP_PROJECT_ID`, `GCP_REGION` | Region default `europe-west1`. |
| Models | `LLM_PROVIDER`, `PRIMARY_MODEL`, `BULK_MODEL`, `FALLBACK_MODEL`, `VERTEX_PROJECT`, `VERTEX_LOCATION`, `AWS_REGION`, `AWS_ROLE_ARN`, `AWS_WEB_IDENTITY_AUDIENCE`, `MODEL_BUDGET_RATES` | Defaults: LiteLLM, the three stack model strings, `europe-west1`, `eu-north-1`. |
| Worker dispatch | `WORKER_DISPATCH_MODE`, `CLOUD_TASKS_PROJECT`, `CLOUD_TASKS_LOCATION`, `CLOUD_TASKS_QUEUE`, `WORKER_SERVICE_URL`, `WORKER_OIDC_AUDIENCE`, `WORKER_TASKS_SERVICE_ACCOUNT`, `WORKER_INVOKER_SERVICE_ACCOUNTS`, `WORKER_TRUST_CLOUD_RUN_IAM`, `WORKER_DEV_AUTH_SECRET` | Default mode `none`; Cloud Tasks location `europe-west1`; an empty Cloud Tasks project falls back to `GCP_PROJECT_ID`. |
| Worker limits | `WORKER_STEP_BUDGET_SECONDS` 240, `WORKER_LEASE_SECONDS` 300, `WORKER_REQUEST_TIMEOUT_SECONDS` 300, `CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS` 360, `WORKER_RECONCILE_BATCH_LIMIT` 50, `WORKER_REDISPATCH_AFTER_SECONDS` 900, `WORKER_DISPATCH_TIMEOUT_SECONDS` 10 | `_check_worker_limits` validates the order. |
| Identity | `OPERATOR_SUBJECTS`, `CLERK_JWKS_URL`, `CLERK_ISSUER`, `CLERK_AUTHORIZED_PARTIES`, `TEST_AUTH_SECRET` | The last one is test-only. |
| Flags | `ALVARY_HANDOFF_ENABLED`, `LIVE_LEGAL_CORPUS_ENABLED`, `AUTONOMOUS_RELEASE_ENABLED` | All default false. |
| Open Alvary | `OPEN_ALVARY_BASE_URL`, `OPEN_ALVARY_API_KEY` (`SecretStr`, alias `OPEN_ALVARY_KEY`), `OPEN_ALVARY_TIMEOUT_SECONDS`, `OPEN_ALVARY_MAX_ATTEMPTS`, `OPEN_ALVARY_REQUESTS_PER_MINUTE` | Owned by `legal-research`. |
| Research | `RESEARCH_*` (ten limits) | Owned by `legal-research`. |
| Task defaults | `TASK_DEFAULT_*`, `TASK_MAX_OUTPUT_TOKENS`, `BUILDER_MAX_OUTPUT_TOKENS` | Owned by `durable-runtime` and `usage-budgets`. |
| Allowances | `MODEL_PLATFORM_*`, `MODEL_USER_*`, `MODEL_ORGANISATION_*`, `MESSAGE_*`, `CONNECTION_REQUESTS_PER_DAY` | Owned by `usage-budgets` and `professional-presence`. |
| Documents | `DOCUMENTS_*` | Separate class. |
### Capability report shape
`capability_report` returns:
- `environment`, `gcp_region`.
- `capabilities`, with these keys:
  - `auth.clerk`: `state`, `authorized_parties_checked`, `test_token_path_enabled`, `live_access`, and `missing` when a setting is absent.
  - `models`: `provider`; `primary`, `bulk` and `fallback`, each with `state`, `provider`, `model_id`, `region`, `project_configured` (Vertex) and `live_access`; `task_budget` with `state`, `missing_rate_roles`, `counting`, `cost_accounting`, `live_access`; and a `detail` when the mock provider is selected.
  - `worker.dispatch`: `state`, `mode`, `detail`, `missing`; for Cloud Tasks also `location`, `queue`, `dispatch_deadline_seconds`, `live_access`.
  - `worker.oidc`: `state`, `audience_configured`, `allowed_invokers` (a count), `cloud_run_iam_trusted`, `development_tokens_enabled`, `live_access`, `missing`.
  - `database`: `state` (always `configured`), `mode`, `iam_authentication`, `detail`, `live_access`.
  - `professional.substantive_responses`: a fixed `gated` state (`task` 8.10).
  - `documents`: `state`, `storage`, `malware_scanner`, `ocr`, `docx_parser`, `pdf_parser`, `limits`, `live_access`.
- `limits`: the worker limits, `model_daily` (platform, user, organisation) and `message_daily`.
- `note`: "configured is not live".
There is no entry for the legal corpus, the rate expiry date, autonomous release or email. `legal-research` and `usage-budgets` each ask for more.
### Operational event shapes
| Event | Fields |
|---|---|
| `http_request` | `timestamp`, `severity`, `event`, `component`, `correlation_id`, `method`, `route` (template or `unmatched`), `status`, `duration_ms`, `outcome` (`completed`, `failed`, `interrupted`), `error_type` on failure |
| `operation_failed` | `timestamp`, `severity` (WARNING), `event`, `operation` (`dispatch_lookup`, `dispatch_send`, `dispatch_record`, `dispatch_rollback`, `worker_step`, `worker_release`), `correlation_id`, `error_type`, `record_sha256` |
The `recourse.operations` logger has its own handler and does not propagate. The capability log uses a different logger, `recourse.capabilities`, which nothing configures.
### Evidence file shapes
Each file in `backend/evidence/` is a single JSON object with no shared schema. The fields most files have are a date (`date`, `reviewed_on`, `reviewed_at` or `observed_at`), `scope`, `checks`, and a block of limits (`boundaries`, `limitations`, `remaining` or `remaining_gates`). The verification and public-metadata files also carry `schema`. Several carry `source_sha256` or `git_head`, and flags such as `deployed: false`, `cloud_deployed: false` and `live_dialogue_verified: false` state what the file does not claim. The files are:
| File | Claims | Does not claim |
|---|---|---|
| `kiroween-rules-review-2026-11-06.json` | Submission-rule review, category fit, repository observations | Eligibility confirmed (`eligibility_confirmed: false`), public repository or application URL verified |
| `local-verification-2026-11-06.json`, `-provider-privacy.json` | Local backend, image and spec checks at a commit | Integrated P0 acceptance |
| `local-jurisdiction-budget-checks-2026-11-06.json` | Budget configuration and jurisdiction confirmation; a Vertex 403 and 404, Bedrock counts, a throttled generation | A passing live dialogue (`live_dialogue_verified: false`), a deployment |
| `local-gemini-checks-2026-11-07.json` | A temporary all-Gemini local route; model count and dialogue verified locally | Any change to the production defaults |
| `local-professional-builder-checks-2026-11-07.json` | The guided builder, with source hashes | A live profile verified or published (`live_profile_verified: false`), a commit or deployment |
| `local-workflow-generation-checks-2026-11-07.json` | Workflow generation checks | A deployment |
| `local-acceptance-checks-2026-11-08.json` | Scoped local acceptance, 953 passed and 1 failed in the full backend suite, real Clerk development session, real Gemini replies on synthetic matters | Cloud deployment (`cloud_deployed: false`), legal coverage activated, professional publications |
| `local-live-acceptance-receipts-2026-11-08.json` | Seven local jobs with accounted amounts at admission rates | Provider invoices |
| `model-budget-prices-2026-11-06.json` | Reviewed price inputs, expiring 2026-11-13 | Being loaded by the app |
| `open-alvary-public-metadata-2026-11-05.json` | Public Open Alvary metadata | Authenticated live coverage (old task 1.3) |
No file records a task 10.11 check. Three name the GCP project ID.
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | In `staging` and `production`, an app is not built when any deployment check fails. | `deployment.require_deployment_settings`, called by `main.create_app` and `workers.service.create_worker_app`; `test_production_apps_hide_docs_and_refuse_unconfigured_startup` |
| 2 | A deployment check message names a setting and never a value. | `deployment.deployment_errors`; `test_validation_does_not_disclose_secret_values` |
| 3 | The deployment check output says `live_access: not_verified` and `release_approved: false`. | `deployment.main` |
| 4 | The capability report never holds a secret and never claims live access. | `capabilities.capability_report` (`NOT_VERIFIED`); `test_capability_report_states_configuration_not_live_access` |
| 5 | The capability route is 404 for a non-operator. | `api.capabilities.capabilities`; `test_capability_endpoint_is_operator_only` |
| 6 | The test-token path and the worker development token are off in `production` whatever the secret. | `core.auth.test_auth_enabled`; `workers.auth.dev_auth_enabled` |
| 7 | The mock provider and the `local_http` dispatcher are refused in `production`. | `llm.factory` (line 21); `workers.dispatch.dispatch_capability` and `get_dispatcher` |
| 8 | Local document storage is refused outside `development`. | `documents.interfaces.storage_status` |
| 9 | The worker limits keep the step inside the request, the request inside the lease and the deadline above the request. | `config.Settings._check_worker_limits` |
| 10 | Cloud SQL IAM mode never uses `DATABASE_URL` and never falls back to it. | `db.runtime.database_url`, `DatabaseRuntime._create_engine`; `test_connector_failure_has_no_local_database_fallback` |
| 11 | The connector is created on first use, and closed after the pool. | `DatabaseRuntime._connect_cloud_sql`, `close`; `test_connector_is_lazy_shared_and_closed_after_the_pool` |
| 12 | Every HTTP response carries `no-store, private` and `nosniff`. | `response_headers.PrivateResponseHeaders`; `test_response_headers_override_cacheable_routes_and_preserve_status` |
| 13 | A log event holds no body, header, query string, raw ID or exception message. | `telemetry._event`, `RequestEvents.__call__`, `record_failure`; `test_operational_events.py` |
| 14 | An unhandled error before the response starts becomes a generic 500 with a correlation ID. | `telemetry.RequestEvents.__call__`; `test_unhandled_error_returns_private_safe_response_without_traceback` |
| 15 | A response that already started is interrupted, never completed. | `telemetry.ResponseInterrupted`; `test_started_stream_failure_is_not_completed_or_logged_with_its_cause` |
| 16 | Library loggers that can hold payloads are disabled. | `telemetry.quiet_library_logs`; `test_library_payload_logs_are_suppressed_while_application_events_remain_available` |
| 17 | The container refuses a bad component or port. | `server.server_command`; `test_invalid_container_arguments_are_refused` |
| 18 | The image runs as UID 10001 and holds no `.env`, tests or pytest. | `Dockerfile`; `scripts/check_runtime_image.py` |
| 19 | The deployed services carry the same model rates, and each rate matches its model's location. | `test_deployed_services_share_rates_that_match_their_model_locations` |
| 20 | API docs are served only in `development`; staging and production return 404 (decided 2026-11-12). | `main.create_app` (`docs_url`, `redoc_url`, `openapi_url`); `test_api_docs_are_served_only_in_development` |
## Correctness Properties
The repo uses Hypothesis (`backend/.hypothesis`). Each property below is checkable with generated or table-driven inputs.
### Property 1: Deployment check completeness
*For any* settings object that differs from a known-good deployment configuration in exactly one checked field, `deployment_errors` returns at least one message that names that field, and no message contains the field's value.
**Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5, 4.7**
### Property 2: Startup refusal
*For any* settings with `environment` in `staging` or `production` and a non-empty `deployment_errors`, building either app raises `RuntimeError` and returns no app. *For any* valid deployment settings, building the app succeeds.
**Validates: Requirements 6.1, 6.2**
### Property 3: Fail-closed environment
*For any* process environment that contains `K_SERVICE` or `K_REVISION` and resolves to `development`, startup is refused. *For any* environment without `ENVIRONMENT` in the image, the resolved environment is not `development`.
**Validates: Requirements 2.1, 2.2, 2.3**
### Property 4: Test paths closed in a deployment
*For any* deployed settings, the test-token path, the worker development token, the mock provider and the `local_http` dispatcher are unavailable, whatever secret values are present.
**Validates: Requirements 7.1, 7.2, 7.3, 7.4, 4.6**
### Property 5: Report never claims live access
*For any* settings, every entry of the capability report that names a provider, queue, identity or database has `live_access` equal to `not_verified`, and the serialised report contains none of the secret setting values.
**Validates: Requirements 8.9, 8.10, 8.11**
### Property 6: Operator only
*For any* signed-in non-operator, `GET /v1/operator/capabilities` returns 404 with the Problem body. *For any* request without a valid token it returns 401.
**Validates: Requirements 8.1, 8.2, 8.3**
### Property 7: Logs hold no private content
*For any* request path, query string, header and body, and any exception message, the operational events and the container's output contain none of them. Only the route template, status, duration, outcome and exception class appear.
**Validates: Requirements 15.1, 15.2, 15.3, 15.4, 15.5, 15.6, 15.7**
### Property 8: Scrubbed traceback
*For any* exception raised with a message, arguments and local variables that hold a marker string, the failure event holds no marker. The frames hold only relative path, function and line, and two raises at the same place give the same fingerprint.
**Validates: Requirements 16.1, 16.2, 16.3, 16.5, 16.6**
### Property 9: One error shape
*For any* request that ends in an error, the response body has exactly the keys `code`, `message`, `retryable` and `correlation_id`, the body ID equals the `X-Request-ID` header, and the body holds no request input.
**Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5, 13.4**
### Property 10: Private headers on every response
*For any* route and status, including 401, 404, 405, 422 and 500, the response carries `Cache-Control: no-store, private` and `X-Content-Type-Options: nosniff`.
**Validates: Requirements 13.1, 13.2, 13.3**
### Property 11: Worker limit order
*For any* four integers for the step budget, request timeout, lease and dispatch deadline, `Settings` accepts them if and only if `0 < step < request <= lease`, `request < deadline` and `deadline <= 1800`.
**Validates: Requirements 3.7**
### Property 12: Database mode isolation
*For any* settings, `cloud_sql_iam` mode produces an engine whose URL carries no host, user or password, and a connector failure raises without a second connection attempt through `DATABASE_URL`. In `url` mode, any Cloud SQL setting makes validation fail.
**Validates: Requirements 3.5, 3.6, 17.1, 17.2, 17.3**
### Property 13: Rate currency
*For any* model rate, a deployment check passes for that model only if the rate has not expired and its location equals the provider location for the model's route.
**Validates: Requirements 5.3, 28.1**
## Error Handling
| Condition | Response or effect | Raised in |
|---|---|---|
| A deployment check fails in `staging` or `production` | `RuntimeError("Deployment configuration refused: …")` at import; the container exits | `deployment.require_deployment_settings` |
| Settings do not validate | `ValidationError` at `get_settings()`; the CLI prints only setting names | `config.Settings`; `deployment.main` |
| `RECOURSE_COMPONENT` or `PORT` is invalid | `ValueError`; the container exits | `server.server_command` |
| `ENVIRONMENT` is not one of the three | `ValidationError` | `config.Settings` |
| `llm_provider=mock` in `production` | `RuntimeError("mock LLM provider is not permitted in production")` | `llm/factory.py` |
| An application error | Problem body with the error status | `Problem` and `_problem_handler` |
| An unhandled exception before the response starts | 500 `internal_error`, generic message, correlation ID | `telemetry.RequestEvents` |
| An unhandled exception after the response starts | The response is interrupted; `ResponseInterrupted` has the correlation ID and no cause | `telemetry.RequestEvents` |
| A framework error (404, 405, 422) | `{"detail": …}`, not the Problem body | FastAPI default |
| `/readyz` cannot reach the database | The exception becomes a 500 `internal_error` | `health.readyz`, `RequestEvents` |
| A non-operator calls the capability route | 404 `not_found` | `api.capabilities.capabilities` |
| A worker call is not from an allowed invoker | 401 or 403 | `workers.auth` (owned by `durable-runtime`) |
| Dispatch is not configured and the sweep runs | 503 `dispatch_not_configured`, so the scheduler job fails visibly | `workers.service.reconcile` |
| The database connector fails in IAM mode | The exception reaches the caller; no fallback | `DatabaseRuntime._connect_cloud_sql` |
| A frontend build holds a `pk_test_` key | `deploy-release.sh` exits 1 before publishing | `deploy-release.sh` |
## Testing Strategy
### Existing tests mapped to requirements
| Requirement | Tests |
|---|---|
| 1 Environments | `test_deployment.py::test_development_or_incomplete_configuration_cannot_start[environment-development-ENVIRONMENT]` (checks the function only); `test_smoke.py::test_config_defaults_match_locked_decisions` |
| 2 Fail-closed default | none |
| 3 Settings | `test_database_runtime.py::test_invalid_iam_configuration_is_refused` (17 cases); `test_deployment.py::test_validation_does_not_disclose_secret_values`; `test_smoke.py::test_config_defaults_match_locked_decisions`. No test of the worker-limit validator. |
| 4 Secrets | `test_deployment.py::test_validation_does_not_disclose_secret_values`; `test_provider_privacy.py` (SDK logs); `check_runtime_image.py` (no `.env` in the image). No test of the Secret Manager reference or of a tracked-secret scan. |
| 5 Deployment checks | `test_deployment.py` (about 45 parametrised cases: `test_complete_configuration_is_not_live_verification`, `test_development_or_incomplete_configuration_cannot_start`, `test_vertex_model_calls_may_use_global_by_owner_decision_d39`, `test_bedrock_role_is_optional_but_must_be_a_role_arn`, `test_malformed_bedrock_role_is_refused`, `test_default_local_database_is_not_a_deployment_target`, `test_clerk_requires_exact_https_origins`, `test_model_rates_must_match_region_and_stay_current`, `test_private_worker_configuration_is_required`) |
| 6 Startup refusal | `test_deployment.py::test_production_apps_hide_docs_and_refuse_unconfigured_startup` (both factories); `check_runtime_image.py` (container refuses `WORKER_DISPATCH_MODE=none`) |
| 7 Test paths closed | `test_deployment.py` (secrets, mock, `local_http`, `none`); `test_auth.py`; `test_worker_service.py` (`dispatch_capability` is `refused` in production) |
| 8 Capability report | `test_worker_service.py::test_capability_report_states_configuration_not_live_access`, `::test_capability_endpoint_is_operator_only`; `test_reply_scope.py::test_capability_report_states_substantive_responses_are_gated`; `test_documents_api.py::test_capability_report_documents_blocked` |
| 9 Report completeness | none |
| 10 Startup log | none |
| 11 Health | `test_smoke.py::test_app_builds_and_registers_health_routes` (registration only); `check_runtime_image.py` (200 on the API, 404 on the worker). No test of `/readyz` failing. |
| 12 Error body | `test_operational_events.py::test_problem_body_header_and_failure_event_share_the_same_id`, `::test_unhandled_error_returns_private_safe_response_without_traceback`. No test of a framework 404, 405 or 422. |
| 13 Headers | `test_response_headers.py` (8 statuses, streaming); `check_runtime_image.py`; Hosting headers: none |
| 14 Docs routes | `test_deployment.py::test_production_apps_hide_docs_and_refuse_unconfigured_startup` (production only) |
| 15 Events | `test_operational_events.py` (12 tests); `test_provider_privacy.py::test_library_payload_logs_are_suppressed_while_application_events_remain_available`, `::test_database_engines_hide_bind_parameters`, `::test_database_driver_error_content_does_not_escape_the_http_boundary`; `check_runtime_image.py` (private probe not in logs) |
| 16 Tracebacks | `test_operational_events.py::test_unhandled_error_returns_private_safe_response_without_traceback` (checks that none is returned); no test of a scrubbed frame list |
| 17 Database | `test_database_runtime.py` (about 25 tests, including a real local PostgreSQL through both dialects) |
| 18 Image | `test_server.py` (9 tests); `check_runtime_image.py` |
| 19 Cloud Run services | `test_deployment.py::test_deployed_services_share_rates_that_match_their_model_locations` reads both service files. No other test reads them. |
| 20 Queue and scheduler | none (prose only) |
| 21 Regions | `test_deployment.py` (region cases); no test of the AWS policy files |
| 22 Hosting | none; `deploy-release.sh` checks the published site |
| 23 CI | the workflow is its own check; `test_spec_plan.py` covers the plan script |
| 24 Evidence | none |
| 25 Live evidence | none |
| 26 Real application | none |
| 27 Repository | `check_spec_package.py` (protected files); no `.gitignore` test |
| 28 Rate expiry | `test_deployment.py::test_model_rates_must_match_region_and_stay_current` |
| 29 to 34 | none |
### Coverage gaps to close
- A test that the app refuses to start with `K_SERVICE` set and `ENVIRONMENT` unset or `development`.
- A test that every service file sets `ENVIRONMENT`, and a check that the image default is `production`.
- A test that `/docs`, `/redoc` and `/openapi.json` are 404 in `staging`.
- A test that a framework 404, 405 and 422 return the Problem body without the input.
- A test that the startup capability lines are written at the default `LOG_LEVEL`.
- A test that a scrubbed traceback holds no marker from a message, an argument or a local variable.
- A test that `_check_worker_limits` accepts and refuses the right orderings.
- A test that `/readyz` fails with a Problem body and no database text.
- A test that the two AWS policy files stay within the stated actions and resources.
- A test that `api-service.yaml` and `worker-service.yaml` set `minScale`, ingress and timeout as Requirement 19 says.
- A secret scan in CI (task 11.2). The task-graph step is `roadmap` task 2.1.
### Correctness properties
The properties are in the top-level "Correctness Properties" section above. Properties 1, 2, 4, 5, 10, 11 and 13 can run as table-driven or Hypothesis tests without a database.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Line numbers are at HEAD `d4ea196`. I read code and files. I ran no deploy, no cloud call and no live check. I ran `pytest --collect-only` and two local `TestClient` probes.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1, 1.3, 1.4, 1.5 | Built | `config.py:32` `Literal[...]`; `deployment.py:109`; `config.py` `get_settings` is `lru_cache` | none |
| 1.2 | Built | No demo value; `main.py` has no demo route (D34) | none |
| 2.1 to 2.4, 2.7 | Built (2026-11-12, task 1.1) | `Dockerfile` runtime stage sets `ENVIRONMENT=production`; `deployment.require_deployment_settings` refuses `development` when `K_SERVICE` or `K_REVISION` is set; `test_cloud_run_refuses_to_start_as_development`, `test_local_development_still_builds_without_cloud_run_variables`, `test_runtime_image_defaults_to_production_and_service_files_set_environment`; `scripts/check_runtime_image.py` asserts the image default (not run in this change: needs a built image) | `config.py` still defaults to `development` for local runs and tests (Requirement 2.4). |
| 2.5, 2.6 | Partial | Both service files set `staging` (test reads them); `backend/README.md` and `infra/cloud-run/README.md` describe `-e ENVIRONMENT=development` | none beyond task 1.2 remainder |
| 3.1 to 3.4, 3.8, 3.9, 3.10 | Built | `config.py:24` to `:176`; `documents/settings.py`; `.env.example` | No test of ranges in general. |
| 3.5, 3.6 | Built | `config.py:181` `_check_database_connection`; `test_invalid_iam_configuration_is_refused` | none |
| 3.7 | Built | `config.py:207` `_check_worker_limits` | No test of the validator. |
| 4.1 to 4.5 | Built | `api-service.yaml` `secretKeyRef`; `config.py` `SecretStr`; `.gitignore`; `.dockerignore`; `git ls-files` shows only `.env.example` files | The Secret Manager grant is prose only (Req 20.9). |
| 4.6, 4.7 | Built | `deployment.py:57`; `test_validation_does_not_disclose_secret_values` | none |
| 4.8, 4.9 | Built | `deploy-release.sh` (`pk_test_` grep); frontend reads only `VITE_CLERK_PUBLISHABLE_KEY` | The `pk_test_` guard exists only in the release script, not in CI (CI uses a `pk_test_` placeholder on purpose). |
| 5.1 to 5.6, 5.8 | Built | `deployment.py:39` to `:106`; `test_deployment.py` | none |
| 5.7 | Built | `deployment.py` does not read `DocumentSettings` or the Open Alvary key | A staging deploy with `DOCUMENTS_STORAGE_BACKEND=none` passes the check and reports `blocked`. This is intended: a blocked capability is reported, not refused. |
| 6.1, 6.2, 6.3, 6.4, 6.5 | Built | `main.py:40`; `workers/service.py:211`; `deployment.py:117`; `test_production_apps_hide_docs_and_refuse_unconfigured_startup`; `check_runtime_image.py` | Audit 3 left the wiring unverified. It is wired. |
| 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.8 | Built | `llm/factory.py:21`; `core/auth.py:55`; `workers/auth.py:64`; `workers/dispatch.py:96`, `:227`; `documents/interfaces.py:93`; `deployment.py:57`, `:72` | In `staging` the mock provider, test token and `local_http` are refused by the deployment check and not by their own code. That relies on Requirement 2. |
| 7.7 | Built | No canned reply on a production path found; the demo routes were removed (D34) | Not proved by a test. |
| 8.1 to 8.3, 8.8 | Built | `api/capabilities.py:18`; `capabilities.py:160`; `test_capability_endpoint_is_operator_only` | none |
| 8.4 to 8.7, 8.9 to 8.11 | Built | `capabilities.py:44`, `:56`, `:85`; `test_documents_api.py:145`; `test_reply_scope.py:162` | none |
| 9.1, 9.2 | Not built | `capabilities.py:160` lists seven entries and no corpus entry | `legal-research` asks for `disabled_by_flag`, `not_configured`, `ready`. Task 6. |
| 9.3 | Not built | `models.task_budget` lists missing roles only after a rate expires | Add expiry date and days left. Task 6. |
| 9.4, 9.5 | Not built | No `autonomous_release` or `notifications` entry | Task 6. SES code does not exist. |
| 9.6 | Built | `capabilities.py:172` `limits` | A zero limit is shown as 0. |
| 9.7 | Partial | `log_capabilities` skips non-model details | Task 3. |
| 10.1 | Partial | `capabilities.py:207` `log_capabilities` calls `log.info` on `recourse.capabilities` | Nothing configures that logger. The root logger defaults to WARNING, so the lines do not appear. Importing `app.main` locally prints nothing. Task 3. |
| 10.2, 10.4 | Not built | same | Task 3. |
| 10.3 | Built | The lines carry the state, model ID, region and detail only | none |
| 11.1, 11.2 | Built | `api/health.py:10`, `:16` | none |
| 11.3 | Partial | `readyz` raises; `RequestEvents` returns 500 `internal_error` with a correlation ID | Open question 5 (503). |
| 11.4 | Built | `workers/service.py` has no health route; `check_runtime_image.py` asserts 404 | none |
| 11.5 | Built | The two responses are fixed strings | none |
| 11.6 | Built | `firebase.json` rewrites `/healthz`, `/readyz` | none |
| 12.1 to 12.4, 12.6, 12.7 | Built | `problem.py:15`; `main.py:52`; `workers/service.py:217`; `telemetry.py:113`; `test_problem_body_header_and_failure_event_share_the_same_id` | The status is not in the body; it is the HTTP status. The consent spec's older text names a `status` and `detail` field; the body has neither. |
| 12.5 | Not built | Local probe at HEAD: `GET /nope` gives 404 `{"detail":"Not Found"}`, `POST /healthz` gives 405 `{"detail":"Method Not Allowed"}`; no `RequestValidationError` handler | Task 4. Open question 4. FastAPI's 422 detail lists the rejected input. |
| 13.1 to 13.4 | Built | `response_headers.py:18`; `telemetry.py:101`; `test_response_headers.py` | The 500 built in `RequestEvents` sets the two headers itself (`telemetry.py:116`). |
| 13.5 | Built | `firebase.json` headers | No test; `deploy-release.sh` checks only status codes. |
| 14.1 | Built (2026-11-12) | `main.create_app` serves docs only when `environment == "development"`; `test_api_docs_are_served_only_in_development`; `deploy-api.sh` expects 404 | Open question 3 decided. Task 5.1 done; Hosting and post-deploy checks remain with task 5. |
| 14.2, 14.4 | Built | `workers/service.py:214` sets all three to `None`; `firebase.json` has no `/docs` rewrite | none |
| 14.3 | Built | same | none |
| 14.5 | Built | `deploy-api.sh` `check "docs page (expect 404)"` | It would fail for `staging` until Task 5 is done. |
| 15.1 to 15.6, 15.9, 15.10, 15.12 | Built | `telemetry.py:28` to `:136`; `test_operational_events.py`; `test_provider_privacy.py` | none |
| 15.7 | Built | `server.py:24` `--error-logfile -`; no `--access-logfile` | none |
| 15.8 | Built | `db/runtime.py` `hide_parameters=True`; `test_database_engines_hide_bind_parameters` | none |
| 15.11 | Built | `README.md` "Operational events" says so | A rule in prose; nothing enforces it. |
| 16.1 to 16.6 | Built in code (2026-11-12, tasks 7.1 to 7.3); grouping unverified | `telemetry.scrubbed_frames`, `error_fingerprint`, `error_report_fields`; used by `RequestEvents` and `record_failure` (worker paths call `record_failure`); format is a JSON log entry with `@type` ReportedErrorEvent, `serviceContext` and a Python-style `message` with a type-only last line ([formatting guide](https://cloud.google.com/error-reporting/docs/formatting-error-messages)); tests in `test_operational_events.py` | Task 7.4: confirm grouping in staging. The worker's own except blocks in `workers/service.py` were not changed; they already call `record_failure`. |
| 17.1 to 17.6 | Built | `db/runtime.py:19` to `:70`; `test_database_runtime.py` | none |
| 17.7 | Built | `Dockerfile` has no migration step; README says migrations run separately | none |
| 17.8 | Partial | `documents-setup.md`: the migrator owns the schema; the API and worker get DML by default privileges | Prose only; no check of an actual grant. Live evidence (Req 25). |
| 17.9 | Partial | `documents-setup.md` records the migration job on `068c0f31…`; both service files use `3ec7fe0c…` | Open question 15. |
| 18.1 to 18.4 | Built | `Dockerfile`; `.dockerignore`; `check_runtime_image.py:93` | none |
| 18.5, 18.6 | Built | `server.py:8` to `:25`; `test_server.py` | none |
| 18.7 | Built | `ci.yml` `runtime-image` job | The check needs Docker, so it runs in CI only. |
| 18.8 | Built | Both service files use `@sha256:3ec7fe0c…` | none |
| 19.1 to 19.4 | Built | `api-service.yaml`, `worker-service.yaml` | No test reads them for scaling or ingress. The 2026-11-10 record in `documents-setup.md` says the worker was deployed. |
| 19.5, 19.6 | Built | `api-service.yaml` annotation `invoker-iam-disabled`; worker lacks it | none |
| 19.7 | Built | Both files set `ENVIRONMENT` explicitly (as `staging`) | none |
| 19.8 | Built | `deploy-api.sh`, `deploy-release.sh` pass `--project` and `--region` | none |
| 19.9 | Partial | `documents-setup.md` records digests by date | No release record format. |
| 20.1, 20.2 | Partial | Queue and scheduler commands are in `README.md` sections 2 and 3; `documents-setup.md` says both exist | Prose only. Task 9. |
| 20.3 to 20.8 | Partial | `README.md` section 4; `documents-setup.md` | Prose only. No check that no other principal holds `run.invoker`. Live evidence (Req 25). |
| 20.9 | Not built | Only the two service files, two scripts and two AWS policies are files | Task 9. Open question 6. |
| 20.10 | Built | `workers/service.py:262` raises 503 `dispatch_not_configured` | none |
| 21.1 to 21.3, 21.5, 21.6, 21.9 | Built | `deployment.py:48` to `:56`; `infra/aws/*.json`; service files use `eu.anthropic.*` | The AWS policy files have no test. Live federation is unverified. |
| 21.4 | Built | `stack.md`; model calls go through LiteLLM (`durable-runtime` owns it) | none |
| 21.7 | Built | Steering says `eu-north-1` for AWS and Vertex `global` for model calls (commit 4a88c95; D50, Open question 14 decided 2026-11-12) | none |
| 21.8 | Partial | D39 says the privacy notice must say it; no notice exists | Task 13. |
| 22.1 to 22.4, 22.7 | Built | `firebase.json`; `deploy-release.sh` | The custom domain `recourse.alvary.ai` has no DNS record (`documents-setup.md`). |
| 22.5 | Built | `deploy-release.sh` `pk_test_` guard | none |
| 22.6 | Built | README states the 202 flow; no synchronous model path was found in the earlier review | A latency check is a live check (Req 25). |
| 23.1, 23.2, 23.3, 23.5, 23.6, 23.7, 23.8, 23.9 | Built | `ci.yml` | none |
| 23.4 | Partial | `ci.yml` `spec` runs `check_spec_package.py` only | The task-graph step is `roadmap` task 2.1 (conflict C21). |
| 23.10 | Not built | `ci.yml` uses `actions/checkout@v4`, `actions/setup-node@v4`, `astral-sh/setup-uv@v3` | Task 11.3. Open question 12. |
| 23.11 | Not built | `ci.yml` `frontend` job runs typecheck, `npm test` and build only; `frontend/e2e` holds `accessibility.spec.ts`, `keyboard.spec.ts`, `feedback.spec.ts`, `visual.spec.ts` and a screenshots folder | Task 11.4. Requested by `personal-agent` task 10.7. |
| 24.1 to 24.3, 24.5, 24.6, 24.7 | Built | `backend/evidence/*.json` carry `deployed: false`, `cloud_deployed: false` and similar markers | Not uniform across files. |
| 24.4 | Built | I read the first fields of each file and did not scan every line | Not a secret scan. Task 11 adds one. |
| 24.8 | Built | Files are dated; none replaces another | none |
| 25.1 to 25.4 | Not built | No file records a 10.11 check | `README.md` section 6 lists the checks and says NOT RUN. `documents-setup.md` records some dated outcomes that are not in the evidence format. Task 12. The gate itself is roadmap. |
| 25.5 | Built | `capabilities.py:19` | none |
| 25.6 | Built (other spec) | `roadmap` | none |
| 25.7 | Built | `capabilities.py` has no pass-fail state | none |
| 26.1, 26.2, 26.3 | Built | No demo code; `Dockerfile` serves both components; CI builds the real code | Isolation is `matters-and-memory` and `identity-and-organisations`. |
| 26.4 | Built | Capability states `not_configured`, `blocked` | none |
| 26.5 | Partial | `documents-setup.md` lists digests | No record per evaluation or recording. Task 9. |
| 26.6 | Built (other spec) | `roadmap` | none |
| 27.1 | Built | `.gitignore` has a "Do NOT add .kiro" note and no `.kiro` entry | none |
| 27.2 | Built | `LICENSE` is MIT | none |
| 27.3 to 27.5 | Built | `git ls-files` shows only `backend/.env.example` and `frontend/.env.example`; `.gitignore` | none |
| 27.6 | Not built | No such CI step | Task 11. |
| 28.1 | Built (other spec) | `usage-budgets` | none |
| 28.2 | Not built | See 9.3 | Task 6. |
| 28.3, 28.4 | Not built | The README says rates expire; no procedure and no warning | Task 8. Open question 8 of `usage-budgets`. |
| 28.5 | Built | `test_deployed_services_share_rates_that_match_their_model_locations` | none |
| 28.6 | Partial | `backend/README.md` says not to apply the local file to deployed services; the file prices Gemini for `europe-west1` | none |
| 29.1 to 29.3 | Not built | No class is defined | Task 13. Open question 8. |
| 29.4 | Built (other spec) | `documents/service.py:285` `purge_originals`; reconcile `purged_originals` | `private-documents`. |
| 29.5 | Partial | `documents-setup.md` states the 7-day soft delete; Cloud SQL backups are "on" | No backup window is stated. Task 13. |
| 29.6 | Not built | `matters-and-memory` | Task 13. |
| 29.7 | Not built | No restore test | Task 13. |
| 29.8, 29.9 | Not built | `api/documents.py:174` deletes one document; no export route | `matters-and-memory`. Task 13. |
| 30.1, 30.2, 30.4 | Not built | `docs/06` D38, D39 give pieces | Task 13. |
| 30.3 | Built | `legal-research` owns the query minimiser | none |
| 30.5 | Built | OCR is not configured; capability `ocr` is `blocked` | none |
| 30.6 | Built | No training code exists | Not proved by a test. |
| 30.7 | Built | `llm/privacy.py` (`private_sdk`); `test_provider_privacy.py` | none |
| 31.1 to 31.6 | Not built | None exist | Task 13. |
| 32.1 to 32.4 | Blocked | `verifications.reviewer` holds a raw auth subject; no audit table | Task 15 (blocked: open question 10). |
| 32.5, 32.6 | Built (other spec) | `professional-presence` | none |
| 33.1 to 33.5 | Blocked | `README.md` says alerts and retention "still require configuration" | Task 16 (blocked: open question 9). |
| 34.1 to 34.5 | Not built | `.kiro/hooks/README.md` lists planned hooks and says no application source exists; no hook file exists | Task 14. Open question 13. |
### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.
1. `get_settings` and `get_document_settings` are cached. A test that changes the environment must clear the cache.
2. `main.py` and `workers/service.py` build `app` at import time, so importing either module runs the deployment check and registers the routes. `test_smoke.py` relies on that.
3. `/readyz` uses the module-level engine, which the app does not close until shutdown.
4. `RequestEvents` is the outermost middleware (added last), so its 500 body and headers replace those of any inner failure.
5. The README header of `infra/cloud-run/README.md` still says "No Recourse cloud resource has been created or changed during this review", while `documents-setup.md` and the service files record created and deployed resources.
6. The README environment table says `VERTEX_LOCATION` is `europe-west1`; the service files use `global` (D39).
7. `operator_subjects` and the worker URL are in tracked service files.
8. The deployed `OPERATOR_SUBJECTS` is a single Clerk user ID.
9. Cloud Run has no startup or liveness probe configured in either service file. The default TCP probe applies.
10. `gunicorn --workers 1` means one process per container; concurrency comes from `containerConcurrency` (40 API, 4 worker).
## Differences from the old spec
1. **One old requirement, many.** The old R08 is a four-line list of operations. This spec splits it into 34 requirements, because the code and infrastructure files hold much more than the old text names.
2. **R08.1 is shared.** The old R08.1 (reporting, suspension, support access) is held by `professional-presence`. This spec keeps only the operator record (Requirement 32).
3. **R08.2 is two parts.** Public sources separate from private indexes belongs to `private-documents` and `legal-research`. This spec keeps the retention and deletion part (Requirement 29).
4. **R08.3 and R08.5.** The pilot gates and the task order are `roadmap`. This spec keeps the evidence format and the honest report (Requirements 24, 25).
5. **R08.4 is split.** Fixture isolation inside a feature stays with that feature. The deployment-wide rule is Requirement 7.
6. **R08.6.** The old text says "task 1.4 verifies compatibility/access". The code verifies configuration only; live access is Requirement 25.
7. **R15 is split.** Deployment integrity is Requirements 26 and 27 and the evidence rules. The recording (15.6, task 10.6) and the usage write-up (15.5, tasks 1.7) are `roadmap`. Requirement 34 keeps only the hooks and the honest-record rule.
8. **Region.** Steering and the old design say AWS `us-east-1`. D37 says `eu-north-1`; D39 adds EU geo profiles and Vertex `global`. The code follows D37 and D39. The requirement states the code and lists the steering as drift (Requirement 21.7).
9. **Environment default.** The old spec has no rule about the default environment. The reviews found the fail-open default. This spec states the rule and the code as a gap (Requirement 2).
10. **Docs routes.** The old spec says nothing. The code hides them only in `production`; the live service is `staging`. The requirement says every deployed environment (Requirement 14).
11. **Error body.** The consent spec's endpoint table gives the problem shape as `{status, code, detail, retryable}`. The code gives `{code, message, retryable, correlation_id}`, and the status is the HTTP status. This spec states the code (Requirement 12). The consent spec's text has since been corrected to the code's shape (roadmap conflict C17, resolved).
12. **Task status.** The old `tasks.md` marks 1.4 done and 1.5 open. Task 1.4's config and capability parts are built. Task 1.5 (deployment, CI, logging) is partly built; this spec's `tasks.md` lists only what remains.
13. **Task 10.11.** The old task is one line. This spec states the evidence format and the check list (Requirement 25) and leaves the gate to `roadmap`.
14. **Startup check wiring.** Audit 3 left it unverified. It is wired and tested.
15. **Out of scope here.** Worker authentication and dispatch behaviour (`durable-runtime`), budget accounting (`usage-budgets`), the Open Alvary adapter (`legal-research`), the document pipeline (`private-documents`), Clerk token checks (`identity-and-organisations`), and profile reports, suspension and support access (`professional-presence`).
