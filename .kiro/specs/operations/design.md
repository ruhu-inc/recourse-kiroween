# Design Document
## Overview
This design covers how the platform is configured, checked, reported on, observed and deployed. It describes the code and infrastructure files by symbol and contract, not by source line or commit, then lists where they are behind the corrected requirements. Dated audit snapshots are kept apart under "Audit history" in "Current state and gaps".
The design has six parts:
1. **Configure.** `Settings` in `app/core/config.py` loads environment variables once (`get_settings` is cached). `ENVIRONMENT` is `development`, `staging` or `production`. The default is `development` for local runs and tests only. The runtime image sets `production`, and `require_deployment_settings` refuses `development` on Cloud Run (Requirement 2).
2. **Check and refuse.** `deployment_errors(settings, component)` in `app/core/deployment.py` lists failed checks as safe messages. `require_deployment_settings` raises `RuntimeError` in `staging` and `production`. `create_app()` (`app/main.py`) and `create_worker_app()` (`app/workers/service.py`) call it before they build the app. `python -m app.core.deployment` prints the same result as JSON.
3. **Report.** `capability_report(settings)` in `app/core/capabilities.py` builds one JSON report from settings and local state. `GET /v1/operator/capabilities` serves it to operators. `log_capabilities` writes it to the startup log, but not visibly yet (gap, task 3.1).
4. **Observe.** `RequestEvents` (`app/core/telemetry.py`) writes one JSON line per request and turns an unhandled error into a generic 500. `PrivateResponseHeaders` sets `no-store, private`. `Problem` (`app/core/problem.py`) is the body for custom application errors; FastAPI request-schema validation keeps the framework `{detail: [...]}` body with rejected input removed (Requirement 12, decided in Open question 4). `/health` and `/ready` are in `app/api/health.py`. In-app notifications (Requirement 35) are this feature's one notification record; none exists in code yet.
5. **Deploy.** One image (`backend/Dockerfile`) runs both components through `app/server.py`. Two Cloud Run service files, a Cloud Tasks queue, a Cloud Scheduler job, Secret Manager, Firebase Hosting and AWS federation make up the deployment. The API persists requests and dispatches authenticated worker wakes; only the private worker calls models, through LiteLLM (Requirement 21.4, 21.6). CI builds and checks the image and the specification package.
6. **Prove and retain.** Evidence files in `backend/evidence/` record local and synthetic checks. This feature owns the base evidence format (Requirements 24 and 25.1); the roadmap extends it for gates and owns the gates. Live readiness evidence (old task 10.11) is not recorded yet. The data lifecycle (retention classes, backups, provider handling, incidents) is mostly not written.
The code has one rule that runs through all six parts: configured is not live. Every report says `live_access: not_verified` until a credentialed check is recorded.
This feature does not own the behaviour of the worker, the budgets, the research adapter or the document pipeline. It owns the settings, the services, the deployment identities and the evidence around them. The table "Ownership of shared rules" in "Architecture" says which spec owns each rule that more than one spec touches.
## Architecture
### Deployment topology
```mermaid
flowchart LR
    U[Client browser] -->|HTTPS| FH[Firebase Hosting<br/>site recourse-513902]
    FH -->|/v1/**, /health, /ready rewrite| API[Cloud Run recourse-api<br/>min 1, timeout 300 s<br/>public, Clerk-guarded]
    FH -->|everything else| STATIC[frontend/dist]
    API -->|Cloud SQL connector, IAM auth| SQL[(Cloud SQL recourse-pg<br/>europe-west1<br/>includes notification records)]
    API -->|create task, OIDC as tasks-invoker| CT[Cloud Tasks queue recourse-jobs]
    CT -->|POST /tasks/process-job, OIDC| W[Cloud Run recourse-worker<br/>min 0, timeout 300 s<br/>ingress internal, IAM invoker]
    CS[Cloud Scheduler recourse-reconcile<br/>every minute] -->|POST /tasks/reconcile, OIDC| W
    W --- CLAM[ClamAV sidecar :3310]
    W -->|Cloud SQL connector| SQL
    API --> GCS[(GCS private documents bucket)]
    W --> GCS
    W -->|LiteLLM, model calls only| VX[Vertex AI global<br/>gemini-3.8-flash]
    W -->|LiteLLM, ID token to STS, role recourse-bedrock| BR[Bedrock eu-north-1<br/>eu.anthropic.* profiles]
    W -->|HTTPS, key from Secret Manager| OA[Open Alvary API]
    MJ[Cloud Run job recourse-migrate<br/>alembic upgrade head] --> SQL
```
The API has no edge to Vertex AI or Bedrock. It persists a request and a job in one transaction, then dispatches an authenticated wake to the worker (`durable-runtime` Requirement 21). Only the worker service account may assume the AWS role and call Vertex AI (Requirement 21.6, 21.7). The repository records two gaps against this picture: `api-service.yaml` still sets `AWS_ROLE_ARN`, and `infra/aws/bedrock-trust-policy.json` still lists two service-account subjects (see "Current state and gaps", rows 21.6 and 21.7).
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
No transaction or row lock belongs to this feature. When notifications exist, the notification row is written inside the transaction of the event that needs attention (Requirement 35.1) and adds no lock to the order that `durable-runtime` defines. The database runtime only builds pools. The one ordering rule is the shutdown order: pool first, then connector (`DatabaseRuntime.close`).
### Ownership of shared rules
Each rule has one owner. The other specs point to it and keep only their own side (D50, C1 to C22). This table lists the rules this design touches.
| Rule | Owner and requirement | The other side |
|---|---|---|
| Only the worker calls models; every call goes through LiteLLM | Behaviour in code: `durable-runtime` 26.4, 26.13, 26.14. Identities, permissions and topology: `operations` 21.4, 21.6, 21.7 | `durable-runtime` does not describe AWS or Cloud Run identities. This design does not describe the provider interface |
| Region and provider routes (Vertex `global` for model calls, AWS `eu-north-1` with EU profiles) | Deployment check and files: `operations` 5.2, 21.1, 21.2, 21.3, 21.10. Route in code: `durable-runtime` 26.7, 26.8, 26.9 | One statement of D39; neither spec restates the other's check |
| Direct-provider SDK snippets in external references | `operations` 21.8 (steering text), `durable-runtime` 26.14 (application code) | They are non-normative patterns and authorise nothing |
| LangGraph and `AsyncPostgresSaver` | `durable-runtime` 31 and its Open question 2. Steering handoff S5 in the roadmap | This design only records that the API and worker deployment is unchanged by either decision |
| Error body | `operations` 12 (Problem body, and the framework validation exception) | `durable-runtime`, `professional-agent-runtime` 36 and every endpoint spec reuse it and add no second shape. Worker job answers (`{result, ...}`) are not errors and stay with `durable-runtime` |
| In-app notification record | `operations` 35, 9.5, 25.9 | `screening-and-consultation` 6 and 13 and the other producers create the events; `personal-agent` shows the notices. None defines a second notification table |
| Evidence format and honest report | `operations` 24, 25.1 and task 12.1 | `roadmap` task 1.1 extends it (`recourse-gate-evidence-v1`) and owns the gates (Requirement 5, task 4.2). `durable-runtime` task 8 and `legal-research` task 10 write files in this format |
| Reviewer identity in operator records | `operations` 32.4, Open question 10 | `professional-presence` stores a private stable internal reviewer id; `identity-and-organisations` resolves the safe display name |
| Retention classes | `operations` 29 (C12) | `private-documents`, `matters-and-memory`, `professional-presence` apply it |
| Task-graph step of CI | `roadmap` task 2.1 (C21) | `operations` 23.4 defers to it |
## Components and Interfaces
### Endpoints
| Endpoint | Auth | Success | Errors |
|---|---|---|---|
| `GET /health` (API) | none | 200 `{"status": "ok"}` | none |
| `GET /ready` (API) | none | 200 `{"status": "ready"}` after `SELECT 1` | database failure: 500 `internal_error` |
| `GET /v1/operator/capabilities` | signed-in operator | 200 capability report | 401 no sign-in; 404 not an operator |
| `POST /tasks/process-job`, `POST /tasks/reconcile` (worker) | OIDC invoker | see `durable-runtime` | 401, 403, 503 |
The health paths end in `h` and `y`, not `z`: Cloud Run reserves some paths ending in `z`, and on 2026-12-01 the live service answered `/healthz` with Google's own 404 before the request reached the API. Google's Cloud Run known-issues page recommends avoiding every path that ends in `z`, so `/readyz` became `/ready` too.
The worker has no health route. The API serves docs routes (`/docs`, `/redoc`, `/openapi.json`) only in `development` (Requirement 14.1).
Proposed, not built: `GET /v1/notifications` (the signed-in principal's notices, newest first, with `after_id` and `limit`) and `POST /v1/notifications/{id}/read`. Both return only the caller's notices and answer 404 for an object the caller may not see (Requirement 35.4, 35.5). Route names are a proposal for the owning task; the requirements fix the behaviour, not the paths.
The error contract has two shapes, chosen by where the failure happens (Requirement 12, Open question 4 decided 2026-11-12):
- **Problem body** for every custom application or domain error, for an unknown route (404), an unsupported method (405), an application validation failure and an unhandled exception: `{code, message, retryable, correlation_id}`. The status is the HTTP status and is not in the body. `Problem` (an `HTTPException` subclass) carries it in `detail`, and the handler in each app factory returns `detail` as the body (`_problem_handler`). The unhandled-error 500 built by `RequestEvents` has the same four fields. None of them echoes request input.
- **Framework validation body** `{detail: [...]}` only when FastAPI request-schema validation fails before application handling (422). A `RequestValidationError` handler keeps that shape and removes rejected input values, `ctx` and any private narrative from every entry; each entry keeps only the location, a fixed message and the error type.
The same split applies on the API and the worker (Requirement 12.8). Other specs that answer 422 `invalid_request` from inside a handler are application validation and use the Problem body.
Built today: only the Problem handler, for `Problem` and for the unhandled 500. An unknown route still returns 404 `{"detail": "Not Found"}`, a wrong method 405 `{"detail": "Method Not Allowed"}`, and a schema failure FastAPI's default 422 body, which lists the rejected input. No handler exists for Starlette's `HTTPException` or for `RequestValidationError`. The closing work is task 4.1.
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
| `app/api/health.py` | `/health`, `/ready`. |
| Planned, not built: notification model, service and route | One durable, content-free notification record, its deduplicated writer and the principal-scoped list route (Requirement 35). Proposed names `app/models/notification.py`, `app/services/notifications.py`, `app/api/notifications.py`; the owning task chooses the final names. |
| Planned, not built: validation handlers | A Starlette `HTTPException` handler and a `RequestValidationError` handler in both app factories (Requirement 12.5, 12.6). |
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
| `.github/workflows/ci.yml` | Four CI jobs. The `spec` job runs the package check, the plan check and the roadmap check. |
| `scripts/check_runtime_image.py` | Local checks of the built image. |
| `scripts/check_spec_package.py`, `sync_implementation_plan.py`, `check_roadmap.py`, `refresh_spec_manifest.py` | Package integrity, the task graphs and the roadmap trace, question index, edges, milestones and evidence files. CI runs the first three. The task-graph step belongs to `roadmap` task 2.1 (C21). |
| `backend/evidence/*.json` | Dated evidence files in the format of Requirement 24. `check_roadmap.py` validates the files that the roadmap and this design cite. |
### Infrastructure as the repository records it
| Resource | Defined in | Notes |
|---|---|---|
| `recourse-api` | `api-service.yaml` | `minScale` 1, `maxScale` 5, 1 CPU, 1 GiB, concurrency 40, timeout 300, `ingress: all`, `invoker-iam-disabled`, `ENVIRONMENT=staging`, image by digest. It sets `AWS_ROLE_ARN` today, which Requirement 21.6 says it should not need (gap) |
| `recourse-worker` | `worker-service.yaml` | `minScale` 0, `maxScale` 5, 1 CPU, 1 GiB, concurrency 4, timeout 300, `ingress: internal`, ClamAV sidecar (1 CPU, 3 GiB) pinned by digest, `ENVIRONMENT=staging` |
| Cloud Tasks queue `recourse-jobs` | `README.md` section 2 (command only) | 10 attempts, backoff 10 to 300 s, 4 doublings |
| Scheduler job `recourse-reconcile` | `README.md` section 3 (command only) | Every minute, OIDC as the scheduler account |
| Service accounts, IAM bindings | `README.md` section 4 and `documents-setup.md` (prose) | Five accounts |
| Cloud SQL `recourse-pg` | `documents-setup.md` (prose, dated 2026-11-10) | PostgreSQL 16, `db-g1-small`, IAM auth, backups on, deletion protection on, public IP with no authorised networks |
| Migration job `recourse-migrate` | `documents-setup.md` (prose) | Ran `alembic upgrade head` on image `068c0f31…` |
| Document bucket | `documents-setup.md` (commands) | Uniform access, public access prevention, versioning, 7-day soft delete |
| Secrets `open-alvary-api-key`, `recourse-pg-postgres-password` | `documents-setup.md` (prose) | The second has no runtime reader |
| AWS role `recourse-bedrock` | `infra/aws/*.json` | Trust: Google ID token, audience `recourse-aws-bedrock`, two service-account IDs (target: the worker only, Requirement 21.7). Permissions: invoke and count tokens on two EU profiles |
| Hosting site `recourse-513902` | `firebase.json` | Rewrites and headers |
### CI jobs
| Job | Steps | What it gates |
|---|---|---|
| `backend` | `uv sync --locked --extra dev`; ruff; mypy; `alembic upgrade head`; `alembic check`; `pytest -q` against a pgvector service. Env: `ENVIRONMENT=development`, `LLM_PROVIDER=mock`, `TEST_AUTH_SECRET` (test-only) | Code quality, migrations without drift, the full test suite |
| `frontend` | `npm ci`; typecheck; tests; build with a placeholder Clerk key | The UI compiles and its unit tests pass. Playwright specs are not run (Requirement 23.11). |
| `spec` | `check_spec_package.py --expected-version 0.9.0`, then `sync_implementation_plan.py --check`, then `check_roadmap.py` | Package integrity, then the per-spec task graphs and the roadmap plan, then the roadmap trace, question index, edges, milestones and the evidence files it cites. `backend/tests/test_spec_plan.py` also covers the scripts inside `pytest`. A passing run is not implementation, evaluation or activation evidence. |
| `runtime-image` | Needs the three above; builds the image; runs `check_runtime_image.py` | The image is non-root, has no `.env` or tests, applies the SDK privacy rules, refuses an unconfigured production start, hides docs and logs no private probe |
The workflow has `permissions: contents: read`. Actions are pinned by tag, not by commit (task 11.3).
## Data Models
### Settings groups
`Settings` is a pydantic settings model read from the environment. Choices are `Literal` types: `ENVIRONMENT` is `development`, `staging` or `production`; `DATABASE_CONNECTION_MODE` is `url` or `cloud_sql_iam`; `WORKER_DISPATCH_MODE` is `none`, `cloud_tasks` or `local_http`. Numeric settings carry `ge` and `le` bounds. Secrets are `SecretStr` or empty strings by default, and this document records no values.
| Group | Settings (env name) | Notes |
|---|---|---|
| Environment | `ENVIRONMENT`, `LOG_LEVEL` | Default `development`, `INFO`. |
| Database | `DATABASE_URL`, `DATABASE_CONNECTION_MODE`, `CLOUD_SQL_INSTANCE`, `CLOUD_SQL_DATABASE`, `CLOUD_SQL_IAM_USER`, `CLOUD_SQL_IP_TYPE`, `DATABASE_CONNECT_TIMEOUT_SECONDS`, `DATABASE_POOL_SIZE`, `DATABASE_MAX_OVERFLOW`, `DATABASE_POOL_TIMEOUT_SECONDS` | `_check_database_connection` validates the two modes. Defaults: mode `url`, IP type `private`, connect timeout 30 s, pool size 5, overflow 5, pool timeout 30 s. |
| GCP | `GCP_PROJECT_ID`, `GCP_REGION` | Region default `europe-west1`. |
| Models | `LLM_PROVIDER`, `PRIMARY_MODEL`, `BULK_MODEL`, `FALLBACK_MODEL`, `VERTEX_PROJECT`, `VERTEX_LOCATION`, `AWS_REGION`, `AWS_ROLE_ARN`, `AWS_WEB_IDENTITY_AUDIENCE`, `MODEL_BUDGET_RATES` | Defaults in code: LiteLLM, the three stack model strings, `VERTEX_LOCATION=europe-west1` (gap: D39 and Requirement 5.2 select `global` for `vertex_ai/gemini-3.8-flash`; both service files already set `global`), `eu-north-1`. The API reads these settings for the deployment check and the budget display, not to call a model. |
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
There is no entry for the legal corpus, the rate expiry date, autonomous release or notifications. Requirement 9 adds them (tasks 6.1 to 6.3):
- `legal_corpus`: `state` (`disabled_by_flag`, `not_configured` or `ready`), the base URL host, whether a key is present, `live_access`.
- `models.task_budget`: for each role the `valid_until` date and the days left.
- `autonomous_release`: the flag state and the sentence that automatic substantive release is off until activation.
- `notifications.in_app`: `configured`, `blocked` or `available` (Requirement 9.5, 35). `notifications.email`: `not_built` until an SES sender, outbox dispatch, receipt reconciliation, safe payload and live check exist. Neither entry says that delivery works.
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
No file records a task 12.2 or 12.3 check. Three name the GCP project ID. The files predate the base format below and are not rewritten (Requirement 24.8).
### Evidence record base format
This feature owns the base format; `roadmap` extends it and does not define a second one (D50, C22). Task 12.1 writes it in `backend/evidence/README.md` and adds a validator in `scripts/`. A new check is a new dated file and never replaces an earlier one (Requirement 24.8).
| Field | Meaning |
|---|---|
| `schema` | A format name. The base name is chosen by task 12.1. The roadmap's `recourse-gate-evidence-v1` adds `gate`, `kind`, `outcome` values and `stale_if` on top of these fields |
| `date`, `scope`, `boundaries` | When it was recorded, what it checked, and what it does not claim (for example `deployed: false`, `live_access_verified: false`) |
| `kind` | `local`, `synthetic`, `deployed` or `live`. A `local` or `synthetic` record is never live readiness evidence (Requirement 24.3) |
| `check`, `command` | The named check and the exact command that ran it |
| `resource_id`, `region` | The exact resource or model ID the provider returned, and the region (Requirement 25.1) |
| `outcome`, `error_class` | `pass`, `fail`, `blocked` or `not_run`; a failed or blocked check carries its error class. A missing resource is a failure and is never marked passed (Requirement 25.7) |
| `redactions` | What was removed. No secret, token, private matter or client name appears (Requirement 24.4) |
| `commit` or `source_sha256`, `image_digest` | The code and the image the record describes (Requirement 24.5, 26.5) |
| `rate_review` | For a price review only: source, date and expiry, and the statement that it is not loaded automatically (Requirement 24.6) |
`live_access` stays `not_verified` in every report until a `live` record with outcome `pass` exists for that check (Requirement 25.5). The notification smoke record (Requirement 25.9) lists its five observations as separate checks. It states that email is `blocked` and that no email evidence exists.
### Notification record (planned, not built)
Requirement 35 fixes the content. The table is a design proposal for the owning task.
| Field | Meaning |
|---|---|
| `id`, `created_at`, `read_at` | Identity and times (Requirement 35.2) |
| `principal_id` | The authorised recipient principal. A notice is never addressed to a name |
| `type` | A closed list of safe types: screening requested, exact consent requested, request held, review needed, consultation update |
| `object_type`, `object_id` | The protected object. The id alone is stored |
| `status_code` | A safe code, never prose |
| `dedup_key` | Unique. It is derived from the event, so a retried event finds the same row (Requirement 35.6) |
The record holds no party name, client name, matter narrative, fact value, document name, quote, draft or package content (Requirement 35.3). A list call reads the principal's rows, then resolves a safe display label from current authorised records for each protected object. A row whose object the caller may no longer see is omitted, and the response does not say it exists (Requirement 35.4, 35.5). When authority is withdrawn, access stops at once and only a content-free audit row remains (Requirement 35.7).
Creation is in the same transaction as the event (Requirement 35.1). That transaction is the producer's guarded step or request, so a rolled-back event leaves no notice. The outbox path of `durable-runtime` Requirement 13 is for external effects, and its dispatcher is not built. An in-app notice is a database write and does not need it. Email is a separate capability and does need it.
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | In `staging` and `production`, an app is not built when any deployment check fails. | `deployment.require_deployment_settings`, called by `main.create_app` and `workers.service.create_worker_app`; `test_production_apps_hide_docs_and_refuse_unconfigured_startup` |
| 2 | A deployment check message names a setting and never a value. | `deployment.deployment_errors`; `test_validation_does_not_disclose_secret_values` |
| 3 | The deployment check output says `live_access: not_verified` and `release_approved: false`. | `deployment.main` |
| 4 | The capability report never holds a secret and never claims live access. | `capabilities.capability_report` (`NOT_VERIFIED`); `test_capability_report_states_configuration_not_live_access` |
| 5 | The capability route is 404 for a non-operator. | `api.capabilities.capabilities`; `test_capability_endpoint_is_operator_only` |
| 6 | The test-token path and the worker development token are off in `production` whatever the secret. | `core.auth.test_auth_enabled`; `workers.auth.dev_auth_enabled` |
| 7 | The mock provider and the `local_http` dispatcher are refused in `production`. | `llm.factory.build_provider`; `workers.dispatch.dispatch_capability` and `get_dispatcher` |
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
| 21 | No API router or injected dependency reaches a model provider; only the worker builds one. | Today by construction: `get_provider` is imported only by `workers.service` and `workers.run`. The test is `durable-runtime` task 4.5 (Requirement 26.13). The deployment side (no AWS role on the API, trust limited to the worker) is Requirement 21.6, 21.7 and is not yet enforced |
| 22 | A custom application error is a Problem body; a request-schema validation failure is the framework body with rejected input removed; no error body holds request input. | Problem: `problem.Problem`, `_problem_handler`, `telemetry.RequestEvents`. The validation handlers are not built (task 4.1) |
| 23 | A notification holds only type, principal, protected object id, safe status code, times and a deduplication key, and is visible only to a principal who is authorised for the object now. | Not built. Proposed owners: the notification service and its list route (Requirement 35; task 17) |
| 24 | A local or synthetic evidence record is never read as live readiness evidence, and a missing resource is never recorded as passed. | Not built beyond the existing files' own boundary flags. Task 12.1 adds the validator; `check_roadmap.check_evidence` reads the cited files |
## Correctness Properties
The repo uses Hypothesis (`backend/.hypothesis`). Each property below is checkable with generated or table-driven inputs. Every `Validates` line lists existing requirement IDs as a comma-separated list. The owning task for the tests is task 2.6 unless a property says otherwise.
### Property 1: Deployment check completeness
*For any* settings object that differs from a known-good deployment configuration in exactly one checked field, `deployment_errors` returns at least one message that names that field, and no message contains the field's value. A `VERTEX_LOCATION` other than `global` for `vertex_ai/gemini-3.8-flash` is one such field. A legal corpus, handoff or autonomous release flag that is on without a matching current receipt is another.
**Validates: Requirements 4.7, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6**
### Property 2: Startup refusal
*For any* settings with `environment` in `staging` or `production` and a non-empty `deployment_errors`, building either app raises `RuntimeError` and returns no app. *For any* valid deployment settings, building the app succeeds.
**Validates: Requirements 6.1, 6.2**
### Property 3: Fail-closed environment
*For any* process environment that contains `K_SERVICE` or `K_REVISION` and resolves to `development`, startup is refused. *For any* environment without `ENVIRONMENT` in the image, the resolved environment is not `development`.
**Validates: Requirements 2.1, 2.2, 2.3**
### Property 4: Test paths closed in a deployment
*For any* deployed settings, the test-token path, the worker development token, the mock provider and the `local_http` dispatcher are unavailable, whatever secret values are present.
**Validates: Requirements 4.6, 7.1, 7.2, 7.3, 7.4**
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
### Property 9: Two error shapes, chosen by origin
*For any* request that ends in a custom application error, an unknown route, an unsupported method or an unhandled exception, the body has exactly the keys `code`, `message`, `retryable` and `correlation_id`, the body ID equals the `X-Request-ID` header, and the body holds no request input. *For any* request whose schema validation fails before application handling, the body has exactly the key `detail`, a list whose entries carry no rejected input value, `ctx` or private narrative. No other body shape is returned, on the API or the worker.
**Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.8, 13.4**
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
**Validates: Requirements 5.4, 28.1**
### Property 14: The API has no model path
*For any* API router and any dependency it injects, no provider object (`LiteLLMProvider`, `TaskModelProvider` or the output of `get_provider`) is reachable. *For any* AWS trust policy file, the permitted subjects are the worker service account only, the audience is `recourse-aws-bedrock`, and the permission policy allows only the invoke, stream and count-tokens actions on the two EU profiles. Owning tasks: `durable-runtime` task 4.5 for the router half, task 2.4 for the policy half.
**Validates: Requirements 21.4, 21.5, 21.6, 21.7**
### Property 15: Notification privacy, authority and deduplication
*For any* event that needs a person to act, retrying it any number of times leaves exactly one notification for that deduplication key, and a rolled-back event leaves none. *For any* stored notification, its fields are only type, principal, protected object id, safe status code, times and the key, with no value copied from a party, matter, fact, document, quote, draft or package. *For any* caller, a list returns only that caller's notifications for objects the caller is authorised for at that moment, omits the others without revealing them, and returns nothing for an object once authority is withdrawn. The owning task is task 17.
**Validates: Requirements 9.5, 25.9, 35.1, 35.2, 35.3, 35.4, 35.5, 35.6, 35.7**
### Property 16: Evidence never overstates
*For any* evidence record whose kind is local or synthetic, no capability report entry and no gate counts it as live access. *For any* check whose resource is missing, the record's outcome is not `pass`. *For any* new check, an earlier file is unchanged. Owning tasks: 12.1 for the validator and `roadmap` task 1.1 for the gate extension.
**Validates: Requirements 24.2, 24.3, 24.7, 24.8, 25.1, 25.5, 25.7**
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
| An unknown route (404) or an unsupported method (405) | Problem body, no path echoed | Not built: the framework default `{"detail": …}` is returned today (task 4.1) |
| Request-schema validation fails (422) | Framework body `{detail: [...]}` with rejected input values, `ctx` and private narrative removed | Not built: the framework default lists the rejected input today (task 4.1) |
| An application validation failure inside a handler | Problem body (for example 422 `invalid_request`), no input echoed | The owning feature's handler, through `Problem` |
| A notification event is retried | The same deduplication key; at most one notification | Not built (proposed notification service) |
| A caller lists a notification for an object it may not see, or whose authority was withdrawn | The notification is omitted; no existence signal | Not built (proposed notification service) |
| A model call is attempted from the API process | Not reachable: no router builds a provider | `workers.service` and `workers.run` are the only callers of `get_provider`; test is `durable-runtime` task 4.5 |
| `VERTEX_LOCATION` is not `global` for `vertex_ai/gemini-3.8-flash` in a deployment | Deployment check message naming `VERTEX_LOCATION` | Not built: the check accepts `europe-west1` or `global` today (task 18) |
| `/ready` cannot reach the database | The exception becomes a 500 `internal_error` | `health.ready`, `RequestEvents` |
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
| 2 Fail-closed default | `test_deployment.py::test_cloud_run_refuses_to_start_as_development`, `::test_runtime_image_defaults_to_production_and_service_files_set_environment`; the image check and the service-file test remain task 1.2 |
| 3 Settings | `test_database_runtime.py::test_invalid_iam_configuration_is_refused` (parametrised); `test_deployment.py::test_validation_does_not_disclose_secret_values`; `test_smoke.py::test_config_defaults_match_locked_decisions`. No test of the worker-limit validator. |
| 4 Secrets | `test_deployment.py::test_validation_does_not_disclose_secret_values`; `test_provider_privacy.py` (SDK logs); `check_runtime_image.py` (no `.env` in the image). No test of the Secret Manager reference or of a tracked-secret scan. |
| 5 Deployment checks | `test_deployment.py` (parametrised: `test_complete_configuration_is_not_live_verification`, `test_development_or_incomplete_configuration_cannot_start`, `test_vertex_model_calls_may_use_global_by_owner_decision_d39`, `test_bedrock_role_is_optional_but_must_be_a_role_arn`, `test_malformed_bedrock_role_is_refused`, `test_default_local_database_is_not_a_deployment_target`, `test_clerk_requires_exact_https_origins`, `test_model_rates_must_match_region_and_stay_current`, `test_private_worker_configuration_is_required`). `test_vertex_model_calls_may_use_global_by_owner_decision_d39` still allows `europe-west1`; it must change with Requirement 5.2 (task 18). No test of the gated-flag rule in 5.3. |
| 6 Startup refusal | `test_deployment.py::test_production_apps_hide_docs_and_refuse_unconfigured_startup` (both factories); `check_runtime_image.py` (container refuses `WORKER_DISPATCH_MODE=none`) |
| 7 Test paths closed | `test_deployment.py` (secrets, mock, `local_http`, `none`); `test_auth.py`; `test_worker_service.py` (`dispatch_capability` is `refused` in production) |
| 8 Capability report | `test_worker_service.py::test_capability_report_states_configuration_not_live_access`, `::test_capability_endpoint_is_operator_only`; `test_reply_scope.py::test_capability_report_states_substantive_responses_are_gated`; `test_documents_api.py::test_capability_report_documents_blocked` |
| 9 Report completeness | none (tasks 6.1 to 6.4; the notifications entry follows task 17) |
| 10 Startup log | none |
| 11 Health | `test_smoke.py::test_app_builds_and_registers_health_routes` (registration only); `check_runtime_image.py` (200 on the API, 404 on the worker). No test of `/ready` failing. |
| 12 Error body | `test_operational_events.py::test_problem_body_header_and_failure_event_share_the_same_id`, `::test_unhandled_error_returns_private_safe_response_without_traceback`. No test of an unknown route, a wrong method or a schema-validation 422 on either component (task 4.1). |
| 13 Headers | `test_response_headers.py` (8 statuses, streaming); `check_runtime_image.py`; Hosting headers: none |
| 14 Docs routes | `test_deployment.py::test_production_apps_hide_docs_and_refuse_unconfigured_startup`, `::test_api_docs_are_served_only_in_development` |
| 15 Events | `test_operational_events.py`; `test_provider_privacy.py::test_library_payload_logs_are_suppressed_while_application_events_remain_available`, `::test_database_engines_hide_bind_parameters`, `::test_database_driver_error_content_does_not_escape_the_http_boundary`; `check_runtime_image.py` (private probe not in logs) |
| 16 Tracebacks | `test_operational_events.py::test_scrubbed_traceback_holds_frames_and_no_private_value`, `::test_equal_failures_share_a_fingerprint_and_different_ones_do_not`; grouping in Error Reporting is task 7.4 |
| 17 Database | `test_database_runtime.py` (including a real local PostgreSQL through both dialects) |
| 18 Image | `test_server.py`; `check_runtime_image.py` |
| 19 Cloud Run services | `test_deployment.py::test_deployed_services_share_rates_that_match_their_model_locations` reads both service files. No other test reads them. |
| 20 Queue and scheduler | none (prose only) |
| 21 Regions and providers | `test_deployment.py` (region cases); no test of the AWS policy files (task 2.4), of the worker-only trust subject, or that the API service file lacks `AWS_ROLE_ARN` (task 18); `durable-runtime` task 4.5 owns the API-never-calls-a-model test |
| 22 Hosting | none; `deploy-release.sh` checks the published site |
| 23 CI | the workflow is its own check; `test_spec_plan.py` covers the plan and roadmap scripts |
| 24 Evidence | `check_roadmap.py` checks the files the roadmap and this design cite (date, scope, limits); no base-format validator yet (task 12.1) |
| 25 Live evidence | none (tasks 12.2 and 12.3; the notification smoke check of 25.9 follows task 17) |
| 26 Real application | none |
| 27 Repository | `check_spec_package.py` (protected files); no `.gitignore` test |
| 28 Rate expiry | `test_deployment.py::test_model_rates_must_match_region_and_stay_current` |
| 29 to 34 | none |
| 35 In-app notifications | none; no notification code exists (task 17) |
### Coverage gaps to close
- A test that the app refuses to start with `K_SERVICE` set and `ENVIRONMENT` unset or `development`.
- A test that every service file sets `ENVIRONMENT`, and a check that the image default is `production`.
- A test that `/docs`, `/redoc` and `/openapi.json` are 404 in `staging`.
- A test that an unknown route and a wrong method return the Problem body, and that a schema-validation 422 returns the `{detail: [...]}` body with no rejected input, `ctx` or private narrative, on the API and the worker (task 4.1).
- A test that the startup capability lines are written at the default `LOG_LEVEL`.
- A test that a scrubbed traceback holds no marker from a message, an argument or a local variable.
- A test that `_check_worker_limits` accepts and refuses the right orderings.
- A test that `/ready` fails with a Problem body and no database text.
- A test that the two AWS policy files stay within the stated actions and resources, and that the trust policy names only the worker (task 2.4 and task 18).
- A test that the deployment check refuses `VERTEX_LOCATION` other than `global` for `vertex_ai/gemini-3.8-flash` and that the code default matches (task 18).
- A test that no API router or injected dependency reaches a model provider (`durable-runtime` task 4.5).
- Notification tests: one notification per retried event, rollback leaves none, no private content stored, principal-scoped list, omission without an existence signal, access stops on withdrawal (task 17).
- A validator test for the evidence base format and for the rule that a local record is never live (task 12.1).
- A test that `api-service.yaml` and `worker-service.yaml` set `minScale`, ingress and timeout as Requirement 19 says.
- A secret scan in CI (task 11.2). The task-graph step is `roadmap` task 2.1.
### Correctness properties
The properties are in the top-level "Correctness Properties" section above. Properties 1, 2, 4, 5, 10, 11 and 13 can run as table-driven or Hypothesis tests without a database (task 2.6). Properties 9 and 14 follow tasks 4.1, 2.4 and `durable-runtime` 4.5. Property 15 follows task 17 and needs a database. Property 16 follows task 12.1.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). References are to symbols, files, tests and contracts, never source lines, so they stay true when code moves. I read code and files in the working tree after D50 (2026-11-12). I ran no deploy, no cloud call and no live check. Tasks 17 (in-app notifications) and 18 (model path isolation) were added to `tasks.md` for the corrected requirements (see "Tasks added for the corrected requirements").
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1, 1.3, 1.4, 1.5 | Built | `Settings.environment` is a `Literal`; `deployment.require_deployment_settings`; `get_settings` is cached | none |
| 1.2 | Built | No demo value; `main.create_app` has no demo route (D34) | none |
| 2.1 to 2.4, 2.7 | Built (task 1.1) | Runtime stage of `Dockerfile` sets `ENVIRONMENT=production`; `require_deployment_settings` refuses `development` when `K_SERVICE` or `K_REVISION` is set; `test_cloud_run_refuses_to_start_as_development`, `test_local_development_still_builds_without_cloud_run_variables`, `test_runtime_image_defaults_to_production_and_service_files_set_environment`; `scripts/check_runtime_image.py` asserts the image default but needs a built image | `Settings` still defaults to `development` for local runs and tests, as Requirement 2.4 states |
| 2.5, 2.6 | Partial | Both service files set `staging` (a test reads them); `backend/README.md` and `infra/cloud-run/README.md` describe `-e ENVIRONMENT=development` | Task 1.2 remainder |
| 3.1 to 3.4, 3.8, 3.9, 3.10 | Built | `Settings`; `documents/settings.py`; `backend/.env.example` | No test of ranges in general |
| 3.5, 3.6 | Built | `Settings._check_database_connection`; `test_invalid_iam_configuration_is_refused` | none |
| 3.7 | Built | `Settings._check_worker_limits`; `test_worker_service.py::test_worker_limits_are_validated` | Task 2.1 adds the table-driven ordering test |
| 4.1 to 4.5 | Built | `api-service.yaml` `secretKeyRef`; `SecretStr`; `.gitignore`; `.dockerignore`; `git ls-files` shows only `.env.example` files | The Secret Manager grant is prose only (Requirement 20.9) |
| 4.6, 4.7 | Built | `deployment_errors`; `test_validation_does_not_disclose_secret_values` | none |
| 4.8, 4.9 | Built | `deploy-release.sh` (`pk_test_` guard); the frontend reads only `VITE_CLERK_PUBLISHABLE_KEY` | The guard is in the release script, not in CI (CI uses a `pk_test_` placeholder on purpose) |
| 5.1, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9 | Built | `deployment_errors`, `_https_url`; `test_deployment.py` | none |
| 5.2 | Partial | `deployment_errors` checks regions, the AWS region, test secrets, LiteLLM, Cloud Tasks and the Open Alvary URL | `VERTEX_LOCATION` is accepted as `europe-west1` or `global`; the requirement says `global` for `vertex_ai/gemini-3.8-flash`. `Settings.vertex_location` also defaults to `europe-west1` (the service files set `global`). Task 18 |
| 5.3 | Built (stricter than the requirement) | `deployment_errors` requires the legal corpus, handoff and autonomous release flags off | No operational receipt mechanism exists, so the "MAY accept with a matching receipt" branch is unused. Acceptance needs the receipt owner (`legal-research` activation, task 6) |
| 5.8 (detail) | Built | `deployment_errors` does not read `DocumentSettings` or the Open Alvary key | A staging deploy with `DOCUMENTS_STORAGE_BACKEND=none` passes the check and reports `blocked`. This is intended |
| 6.1 to 6.5 | Built | `create_app`, `create_worker_app` call `require_deployment_settings`; `test_production_apps_hide_docs_and_refuse_unconfigured_startup`; `check_runtime_image.py` | none |
| 7.1 to 7.6, 7.8 | Built | `llm.factory.build_provider`; `core.auth.test_auth_enabled`; `workers.auth.dev_auth_enabled`; `workers.dispatch.dispatch_capability` and `get_dispatcher`; `documents.interfaces.storage_status`; `deployment_errors` | In `staging` the mock provider, test token and `local_http` are refused by the deployment check and not by their own code. That relies on Requirement 2 |
| 7.7 | Built | No canned reply on a production path found; the demo routes were removed (D34) | Not proved by a test |
| 8.1 to 8.3, 8.8 | Built | `api/capabilities.py`; `capability_report`; `test_capability_endpoint_is_operator_only` | none |
| 8.4 to 8.7, 8.9 to 8.11 | Built | `capability_report`, `document_capability`, `substantive_responses`; `test_documents_api.py::test_capability_report_documents_blocked`; `test_reply_scope.py::test_capability_report_states_substantive_responses_are_gated` | none |
| 9.1, 9.2 | Not built | `capability_report` lists seven entries and no corpus entry | `legal-research` asks for `disabled_by_flag`, `not_configured`, `ready`. Task 6.1 |
| 9.3 | Not built | `models.task_budget` lists missing roles only after a rate expires | Task 6.2 |
| 9.4 | Not built | No `autonomous_release` entry | Task 6.3 |
| 9.5 | Not built | No `notifications` entry; no in-app notification and no SES code exist | Task 6.3 adds `notifications.in_app` and `notifications.email`; the in-app state follows task 17 |
| 9.6 | Built | `capability_report` `limits` | A zero limit is shown as 0 |
| 9.7 | Partial | `log_capabilities` skips non-model details | Task 3.1 |
| 10.1, 10.2, 10.4 | Partial | `log_capabilities` calls `log.info` on the `recourse.capabilities` logger | Nothing configures that logger. The root logger defaults to WARNING, so the lines do not appear. Task 3.1 |
| 10.3 | Built | The lines carry the state, model ID, region and detail only | none |
| 11.1, 11.2 | Built | `api/health.py` | none |
| 11.3 | Partial | `ready` raises; `RequestEvents` returns 500 `internal_error` with a correlation ID | Open question 5 (503), task 4.2 |
| 11.4 | Built | The worker has no health route; `check_runtime_image.py` asserts 404 | none |
| 11.5 | Built | The two responses are fixed strings | none |
| 11.6 | Built | `firebase.json` rewrites `/health`, `/ready` | none |
| 12.1 to 12.4, 12.7 | Built | `Problem`; `_problem_handler` in both app factories; `RequestEvents`; `test_problem_body_header_and_failure_event_share_the_same_id` | The status is not in the body; it is the HTTP status |
| 12.5, 12.6, 12.8 | Not built | An unknown route returns the framework 404 `{"detail": "Not Found"}`, a wrong method the framework 405, and a schema failure the framework 422 with rejected input; no `RequestValidationError` or Starlette `HTTPException` handler exists in either factory | Task 4.1 (Open question 4 is decided, so the task is not blocked): unknown route and method become the Problem body; the 422 keeps `{detail: [...]}` with rejected input, `ctx` and narrative removed. Tests on both components |
| 13.1 to 13.4 | Built | `PrivateResponseHeaders`; `RequestEvents`; `test_response_headers.py` | The 500 built in `RequestEvents` sets the two headers itself |
| 13.5 | Built | `firebase.json` headers | No test; `deploy-release.sh` checks only status codes |
| 14.1 | Built | `create_app` serves docs only when `environment == "development"`; `test_api_docs_are_served_only_in_development`; `deploy-api.sh` expects 404 | The post-deploy 404 check on the live API runs with the next release (Requirement 25) |
| 14.2 to 14.4 | Built | `create_worker_app` sets all three to `None`; `firebase.json` has no `/docs` rewrite | none |
| 14.5 | Built | `deploy-api.sh` `check "docs page (expect 404)"` | none |
| 15.1 to 15.6, 15.9, 15.10, 15.12 | Built | `telemetry.py`; `test_operational_events.py`; `test_provider_privacy.py` | none |
| 15.7 | Built | `server.py` `--error-logfile -`; no `--access-logfile` | none |
| 15.8 | Built | `db/runtime.py` `hide_parameters=True`; `test_database_engines_hide_bind_parameters` | none |
| 15.11 | Built | `backend/README.md` "Operational events" says so | A rule in prose; nothing enforces it |
| 16.1 to 16.6 | Built in code (tasks 7.1 to 7.3); grouping unverified | `telemetry.scrubbed_frames`, `error_fingerprint`, `error_report_fields`, used by `RequestEvents` and `record_failure`; the event is a JSON log entry with `@type` ReportedErrorEvent and `serviceContext`; `test_scrubbed_traceback_holds_frames_and_no_private_value`, `test_equal_failures_share_a_fingerprint_and_different_ones_do_not` | Task 7.4: confirm grouping in staging (the Google formatting guide is the reference) |
| 17.1 to 17.6 | Built | `db/runtime.py`; `test_database_runtime.py` | none |
| 17.7 | Built | `Dockerfile` has no migration step; the README says migrations run separately | none |
| 17.8 | Partial | `documents-setup.md`: the migrator owns the schema; the API and worker get DML by default privileges | Prose only; no check of an actual grant. Live evidence (Requirement 25) |
| 17.9 | Partial | `documents-setup.md` records the migration job on an earlier digest than the services | Open question 15, task 9.4 |
| 18.1 to 18.4 | Built | `Dockerfile`; `.dockerignore`; `check_runtime_image.py` | none |
| 18.5, 18.6 | Built | `server.server_command`; `test_server.py` | none |
| 18.7 | Built | `ci.yml` `runtime-image` job | The check needs Docker, so it runs in CI only |
| 18.8 | Built | Both service files pin the app image by `@sha256:` | none |
| 19.1 to 19.4 | Built | `api-service.yaml`, `worker-service.yaml` | No test reads them for scaling or ingress (task 2.3) |
| 19.5, 19.6 | Built | `api-service.yaml` annotation `invoker-iam-disabled`; the worker lacks it | none |
| 19.7 | Built | Both files set `ENVIRONMENT` explicitly (as `staging`) | none |
| 19.8 | Built | `deploy-api.sh`, `deploy-release.sh` pass `--project` and `--region` | none |
| 19.9 | Partial | `documents-setup.md` records digests by date | No release record format (task 9.2) |
| 20.1, 20.2 | Partial | Queue and scheduler commands are in `README.md` sections 2 and 3 | Prose only. Task 9.1 |
| 20.3 to 20.8 | Partial | `README.md` section 4; `documents-setup.md` | Prose only. No check that no other principal holds `run.invoker`. Live evidence (Requirement 25) |
| 20.9 | Not built | Only the two service files, two scripts and two AWS policies are files | Task 9.1. Open question 6 |
| 20.10 | Built | `workers.service.reconcile` raises 503 `dispatch_not_configured` | none |
| 21.1, 21.3, 21.9, 21.10 | Built | `deployment_errors` region checks; both service files use `eu.anthropic.*` strings and `global` for Vertex; `infra/aws/*.json` | Live federation is unverified |
| 21.2 | Partial | Both service files set `VERTEX_LOCATION=global` | Code default and deployment check still allow `europe-west1` (row 5.2) |
| 21.4 | Built (code) | Only `workers.service` and `workers.run` import `get_provider`; `TaskModelProvider` wraps `LiteLLMProvider` | The test is `durable-runtime` task 4.5; no application code calls a provider SDK directly |
| 21.5 | Built (files) | `infra/aws/bedrock-invoke-policy.json` | No test of the policy file (task 2.4) |
| 21.6 | Partial | The API has no model path in code | `api-service.yaml` sets `AWS_ROLE_ARN`, and the API service account is in the AWS trust. Remove both after the check in the next row. Task 18 |
| 21.7 | Not built | `infra/aws/bedrock-trust-policy.json` lists two subjects (the API and the worker) | Reduce to the worker's subject and confirm in a live federation check. Task 18, then Requirement 25 evidence |
| 21.8 | Built | `stack.md` states `eu-north-1`, EU profiles and Vertex `global` for model calls (D50); `opensrc-references.md` labels the `vertex:` identifier and `generate_content` pattern as external reference patterns and states the LiteLLM-only adaptation (task 18.3) | None for the wording; M4 evidence still follows the package checks |
| 21.9 | Partial | D39 says the privacy notice must say it; no notice exists | Task 13.4 |
| 22.1 to 22.4, 22.7 | Built | `firebase.json`; `deploy-release.sh` | The custom domain `recourse.alvary.ai` has no DNS record (`documents-setup.md`) |
| 22.5 | Built | `deploy-release.sh` `pk_test_` guard | none |
| 22.6 | Built | README states the 202 flow; no synchronous model path was found | A latency check is a live check (Requirement 25) |
| 23.1 to 23.3, 23.5 to 23.9 | Built | `ci.yml` | none |
| 23.4 | Built (CI steps) | `ci.yml` `spec` runs `check_spec_package.py`, `sync_implementation_plan.py --check` and `check_roadmap.py` as separate steps | The step and its test port are `roadmap` task 2.1, which is still open (C21). This spec adds no second step |
| 23.10 | Not built | `ci.yml` pins `actions/checkout`, `actions/setup-node` and `astral-sh/setup-uv` by tag | Task 11.3. Open question 12 |
| 23.11 | Not built | `frontend` job runs typecheck, `npm test` and build only; `frontend/e2e` holds the accessibility, keyboard, feedback and visual specs | Task 11.4. Requested by `personal-agent` task 10.7 |
| 24.1 to 24.3, 24.5, 24.6, 24.7 | Built | `backend/evidence/*.json` carry `deployed: false`, `cloud_deployed: false` and similar markers; `check_roadmap.py` checks date, scope and limits of cited files | Not uniform across files; task 12.1 adds the base format |
| 24.4 | Partial | I read the first fields of each file and did not scan every line | Not a secret scan. Task 11.2 adds one |
| 24.8 | Built | Files are dated; none replaces another | none |
| 25.1 to 25.4 | Not built | No file records a live check | `README.md` section 6 lists the checks and says NOT RUN. `documents-setup.md` records dated outcomes that are not in the evidence format. Tasks 12.1 to 12.3. The gate is `roadmap` |
| 25.5, 25.7 | Built | `capability_report` uses `NOT_VERIFIED`; no pass-fail state exists | none |
| 25.6 | Built (other spec) | `roadmap` | none |
| 25.8 | Not built | The shared checks and the files from `durable-runtime` task 8 and `legal-research` task 10 do not exist | Format: task 12.1. Runners: those specs. Collector: `roadmap` task 4.2 |
| 25.9 | Not built | No notification exists to smoke-check | Task 17. The smoke record is part of M4 evidence |
| 26.1 to 26.4 | Built | No demo code; `Dockerfile` serves both components; CI builds the real code; capability states `not_configured` and `blocked` | Isolation is `matters-and-memory` and `identity-and-organisations` |
| 26.5 | Partial | `documents-setup.md` lists digests | No record per evaluation or recording. Task 9.2 |
| 26.6 | Built (other spec) | `roadmap` | none |
| 27.1 | Built | `.gitignore` has a "Do NOT add .kiro" note and no `.kiro` entry | none |
| 27.2 | Built | `LICENSE` is MIT | none |
| 27.3 to 27.5 | Built | `git ls-files` shows only `backend/.env.example` and `frontend/.env.example`; `.gitignore` | none |
| 27.6 | Not built | No such CI step | Task 11.2 |
| 28.1 | Built (other spec) | `usage-budgets` | none |
| 28.2 | Not built | See 9.3 | Task 6.2 |
| 28.3, 28.4 | Not built | The README says rates expire; no procedure and no warning | Tasks 8.1 and 8.2. `usage-budgets` Open question 8 |
| 28.5 | Built | `test_deployed_services_share_rates_that_match_their_model_locations` | none |
| 28.6 | Partial | `backend/README.md` says not to apply the local file to deployed services | none |
| 29.1 to 29.3 | Not built | No class is defined | Task 13.1. Open question 8 |
| 29.4 | Built (other spec) | `private-documents` purges originals and the reconcile sweep retries | none |
| 29.5 | Partial | `documents-setup.md` states the 7-day soft delete; Cloud SQL backups are "on" | No backup window is stated. Task 13.2 |
| 29.6, 29.7 | Not built | No honest-completion text; no restore test | Task 13.2 |
| 29.8, 29.9 | Not built | One document delete route exists; no export route | `matters-and-memory`. Task 13.4 |
| 30.1, 30.2, 30.4 | Not built | D38 and D39 give pieces | Tasks 13.3 and 13.4 |
| 30.3 | Built | `legal-research` owns the query minimiser | none |
| 30.5 | Built | OCR is not configured; capability `ocr` is `blocked` | none |
| 30.6 | Built | No training code exists | Not proved by a test |
| 30.7 | Built | `llm/privacy.py` (`private_sdk`); `test_provider_privacy.py` | none |
| 31.1 to 31.6 | Not built | None exist | Task 13.5 |
| 32.1 to 32.4 | Blocked | `verifications.reviewer` holds a raw auth subject; no audit table | Task 15.1 (blocked: Open question 10). The decided shape is a private stable internal reviewer id and a safe display name; `professional-presence` Requirements 5 and 6 carry the verification side |
| 32.5, 32.6 | Built (other spec) | `professional-presence` | none |
| 33.1 to 33.5 | Blocked | `README.md` says alerts and retention "still require configuration" | Task 16.1 (blocked: Open question 9) |
| 34.1 to 34.5 | Not built | `.kiro/hooks/README.md` lists planned hooks and says no application source exists; no hook file exists | Tasks 14.1 and 14.2. Open question 13 |
| 35.1 to 35.8 | Not built | No notification model, service, route or test exists in code. `screening-and-consultation` task 4.5 and the other producers wait for it | Task 17: the record, the deduplicated writer in the producer's transaction, the principal-scoped list, the withdrawal rule, the capability entry (with task 6.3) and the Requirement 25.9 smoke record |
### Tasks added for the corrected requirements
The corrected requirements needed work that had no entry in `tasks.md`. It now has one:
- **Task 17, in-app notifications** (Requirements 9.5, 25.9, 35): table and migration (17.1), deduplicated writer and the tests for Property 15 (17.2), list and read routes with the withdrawal rule and the capability entry (17.3), and the smoke record (17.4). It follows the producers' events (`screening-and-consultation` tasks 3, 4.5 and 5) and `operations` task 12.1.
- **Task 18, model path isolation** (Requirements 5.2, 21.2, 21.4, 21.6, 21.7, 21.8): the deployment check and the code default require `global` for `vertex_ai/gemini-3.8-flash` and `test_vertex_model_calls_may_use_global_by_owner_decision_d39` changes with them (18.1); `AWS_ROLE_ARN` leaves `api-service.yaml` and the API subject leaves the trust policy (18.2); the steering wording is recorded for handoff S5 (18.3).
- **Task 4.1** is no longer blocked and states the decided shape (row 12.5).
- **Task 6.3** reports `notifications.in_app` and `notifications.email` (row 9.5).

### Audit history
Dated facts that earlier versions of this design held as current. They are kept here as history and are not claims about today.
- 2026-11-08 audit, before D50. A local probe showed framework 404 and 405 bodies in place of the Problem body, a fail-open `development` default, docs routes served in `staging`, no visible startup capability log, and steering text that named `us-east-1`. Tasks 1.1, 5.1 and 7.1 to 7.3 were then built (2026-11-12). The steering region text was changed under D50. The framework error shape was decided on 2026-11-12 (Open question 4). The first two items are closed; the remaining items are the rows above.
- 2026-11-12, D50. The per-feature specs replaced `public-platform`. CI gained the plan and roadmap checks. These are recorded in the roadmap and in `docs/06-research-and-decisions.md`.
### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.
1. `get_settings` and `get_document_settings` are cached. A test that changes the environment must clear the cache.
2. `main.py` and `workers/service.py` build `app` at import time, so importing either module runs the deployment check and registers the routes. `test_smoke.py` relies on that.
3. `/ready` uses the module-level engine, which the app does not close until shutdown.
4. `RequestEvents` is the outermost middleware (added last), so its 500 body and headers replace those of any inner failure.
5. The README header of `infra/cloud-run/README.md` still says "No Recourse cloud resource has been created or changed during this review", while `documents-setup.md` and the service files record created and deployed resources.
6. The README environment table says `VERTEX_LOCATION` is `europe-west1`; the service files use `global` (D39). Task 9.3 fixes the README row.
7. `operator_subjects` and the worker URL are in tracked service files.
8. The deployed `OPERATOR_SUBJECTS` is a single Clerk user ID.
9. Neither application container has a startup or liveness probe configured; the default TCP probe applies. Only the ClamAV sidecar has a startup probe.
10. `gunicorn --workers 1` means one process per container; concurrency comes from `containerConcurrency` (40 API, 4 worker).
11. The `get_provider` dependency appears only on the worker's reconcile route and in the development runner. No API route depends on it.
## Differences from the old spec
1. **One old requirement, many.** The old R08 is a four-line list of operations. This spec splits it into 35 requirements, because the code and infrastructure files hold much more than the old text names.
2. **R08.1 is shared.** The old R08.1 (reporting, suspension, support access) is held by `professional-presence`. This spec keeps only the operator record (Requirement 32).
3. **R08.2 is two parts.** Public sources separate from private indexes belongs to `private-documents` and `legal-research`. This spec keeps the retention and deletion part (Requirement 29).
4. **R08.3 and R08.5.** The pilot gates and the task order are `roadmap`. This spec keeps the evidence format and the honest report (Requirements 24, 25).
5. **R08.4 is split.** Fixture isolation inside a feature stays with that feature. The deployment-wide rule is Requirement 7.
6. **R08.6.** The old text says "task 1.4 verifies compatibility/access". The code verifies configuration only; live access is Requirement 25.
7. **R15 is split.** Deployment integrity is Requirements 26 and 27 and the evidence rules. The recording (15.6, task 10.6) and the usage write-up (15.5, tasks 1.7) are `roadmap`. Requirement 34 keeps only the hooks and the honest-record rule.
8. **Region and provider route.** The old design and the first steering text said AWS `us-east-1`. D37 moved AWS to `eu-north-1`; D39 added the EU geo inference profiles and Vertex `global` for model calls only; D50 updated the steering text. The requirement now says `global` for `vertex_ai/gemini-3.8-flash`, so the code default and the deployment check, which still allow `europe-west1`, are a gap (Requirements 5.2, 21.2). The steering text for provider examples is still to be aligned (Requirement 21.8).
9. **Environment default.** The old spec has no rule about the default environment. The reviews found the fail-open default. This spec states the rule (Requirement 2); the code now follows it (task 1.1).
10. **Docs routes.** The old spec says nothing. The code hid them only in `production`; the owner decided on 2026-11-12 that only `development` serves them (Requirement 14, task 5.1 done).
11. **Error body.** The consent spec's endpoint table once gave the problem shape as `{status, code, detail, retryable}`. The code gives `{code, message, retryable, correlation_id}`, with the status as the HTTP status (C17, resolved). The first version of Requirement 12 asked for the Problem body on every framework error. The decided contract (2026-11-12) is conditional: Problem for custom application errors, unknown routes, wrong methods and handler validation; the framework `{detail: [...]}` body, with rejected input removed, only for request-schema validation.
12. **Task status.** The old `tasks.md` marks 1.4 done and 1.5 open. Task 1.4's config and capability parts are built. Task 1.5 (deployment, CI, logging) is partly built; this spec's `tasks.md` lists only what remains.
13. **Task 10.11.** The old task is one line. This spec states the evidence format and the check list (Requirement 25) and leaves the gate to `roadmap`.
14. **Startup check wiring.** Audit 3 left it unverified. It is wired and tested.
15. **Out of scope here.** Worker authentication and dispatch behaviour (`durable-runtime`), budget accounting (`usage-budgets`), the Open Alvary adapter (`legal-research`), the document pipeline (`private-documents`), Clerk token checks (`identity-and-organisations`), and profile reports, suspension and support access (`professional-presence`).
16. **Model path.** An earlier topology drew the API calling Vertex AI and Bedrock. The corrected rule is that the API persists requests and dispatches worker wakes, and only the private worker calls models through LiteLLM. Application code already follows it; the API service file and the AWS trust policy still give the API a federation path (Requirements 21.4, 21.6, 21.7).
17. **Notifications.** The first version of Requirement 9.5 reported email as `not_built` and left M4's notification smoke check without an implementation. Requirement 35 now makes the durable in-app notification record this feature's, and email stays `not_built`. The record is not built.
18. **Evidence format ownership.** The roadmap had asked this spec to adopt the roadmap's format. The direction is now fixed: this spec owns the base format (Requirements 24, 25.1, task 12.1), and `roadmap` task 1.1 extends it after that task (C22).
19. **Counts and snapshots.** The roadmap requirements now say sixteen feature specs plus the roadmap, seventeen in total: the thirteen of D50, the drafted, unscheduled `legal-agents` and `billing` of D51, and the drafted `mobile-app` of D52. D50's wording in `docs/06` reads 13 per-feature specs and one roadmap spec, with a dated note pointing to D51. This design no longer pins a commit or source lines. Dated audit facts are in "Audit history".
