# Recourse backend
FastAPI service + durable workers for the multi-agent legal network.
## Local setup
```sh
# 1. Start local Postgres + pgvector
docker compose -f ../infra/docker-compose.yml up -d
# 2. Install dependencies (uv)
uv sync --extra dev
# 3. Run smoke tests (no DB needed)
uv run pytest tests/test_smoke.py
# 4. Apply migrations
uv run alembic upgrade head
# 5. Run the API (the frontend dev proxy expects it on 8099)
uv run uvicorn app.main:app --reload --port 8099
# 6. Process queued jobs, either:
#    a) one-shot, development only (claims up to N queued jobs and exits):
uv run python -m app.workers.run --max-jobs 10
#    b) or run the worker service locally and let the API wake it per job:
#       set WORKER_DISPATCH_MODE=local_http, WORKER_SERVICE_URL=http://127.0.0.1:8098,
#       WORKER_TASKS_SERVICE_ACCOUNT=dev-dispatcher@local,
#       WORKER_INVOKER_SERVICE_ACCOUNTS=dev-dispatcher@local,
#       WORKER_DEV_AUTH_SECRET=<any local value> for BOTH processes, then:
uv run uvicorn app.workers.service:app --port 8098
```
Peer requests to professional agents are processed by the worker, not inside
the HTTP request. `POST /v1/agent-network/messages` returns `202` with a
`job_id` and a `dispatch_state` (`dispatched`, `pending_retry`,
`not_configured`); poll `GET /v1/agent-network/jobs/{job_id}` for the outcome.
With no dispatcher configured the job stays queued and the response says
`not_configured`; nothing pretends the work was started.

### Current workspace local browser test

The local browser setup signs in with Firebase Auth. The ignored
`frontend/.env.development.local` holds the four `VITE_FIREBASE_*` settings
(`VITE_FIREBASE_API_KEY`, `VITE_FIREBASE_AUTH_DOMAIN`, `VITE_FIREBASE_PROJECT_ID`
and the optional `VITE_FIREBASE_APP_ID`); see the table in the top-level README.
The ignored `backend/.env.local` sets `FIREBASE_PROJECT_ID` to the same project,
and selects the exact `http://localhost:5174` origin, real LiteLLM routing, local
worker authentication and an isolated database. API test-token authentication
and release flags stay off. No server-side Firebase secret is required: ID
tokens are verified against Google's public keys.

Restart the web dev server after any dependency change, or it serves a blank
page ("504 Outdated Optimize Dep"). After pulling, run `.venv/bin/alembic upgrade
head`: in development the API refuses to start while the database is behind the
latest migration, and names the command that fixes it.

The `recourse-local-postgres` container has its own `recourse-local-pgdata`
volume and listens only on `127.0.0.1:55433`, with database `recourse_local`.
It does not use the unrelated database on port 5433. Existing migrations were
applied through `06efc72a51bd`. Restart the local processes with:

```sh
# From backend, in separate terminals:
.venv/bin/uvicorn app.main:app --env-file .env.local --host 127.0.0.1 --port 8099
.venv/bin/uvicorn app.workers.service:app --env-file .env.local --host 127.0.0.1 --port 8098
# From frontend:
npm run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

Use `http://localhost:5174` in the browser. Local sign-in rendering, health,
database readiness and unauthenticated rejection do not prove a signed-in
session, model access, current regional rates or a complete agent workflow.
Model-backed chat remains gated until its real access/budget configuration is
verified; no mock responses or invented rate ceilings are substituted.

### Regional model budgets and jurisdiction confirmation

`config/model-budget-rates.eu.json` records reviewed, expiring admission upper
bounds for the configured European routes. Google rates use standard non-global
pricing; Haiku 5.5 includes its higher long-context tier. Cache discounts do not
reduce these ceilings. The review and exact AWS pricing SKUs
are in `evidence/model-budget-prices-2026-11-06.json`. The file is the dated
record of that local review and is not loaded automatically. Its entries expire
on 2026-11-13; renewing them needs a fresh price review, not a later date.

Do not apply this file to the deployed services. They take their rates from the
`MODEL_BUDGET_RATES` value in `infra/cloud-run/api-service.yaml` and
`worker-service.yaml` (owner-approved 2026-11-10, valid until 2027-02-08), where
Gemini is priced for the Vertex `global` endpoint under D39. This file still
prices it for `europe-west1`, so admission would refuse the primary model for a
location mismatch. `tests/test_deployment.py` checks that both service files
carry the same rates and that each configured model's rate matches its location.
After 2027-02-08 every model call is refused until reviewed rates are deployed.

Live checks found an additional access constraint: the selected Haiku/Sonnet
5.5 routes cannot currently supply exact input counts in Stockholm. AWS's
[Haiku model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html)
lists token counting through Mantle, with that model's Mantle availability only
in GovCloud; the Stockholm endpoint returned 404. Exact counting with Haiku 4.5
in Stockholm succeeded. No estimate, global/US route or mock bypass was enabled. A subsequent
local Gemini-only configuration was attempted after the owner refreshed Google
application credentials. The real count check exposed a missing `google-genai`
dependency, now explicitly declared and locked. The refreshed credentials still
received 403 for selected-project access, and the regional model count returned
404; those results do not establish that the model itself is unavailable in
Belgium. The owner then requested AWS models covered by the actual credit grant.
The billing console subsequently confirmed that both active management-account
Activate grants include `AmazonBedrockFoundationModels`, and credit sharing is
activated for the selected development account. This verifies eligible service
coverage and sharing settings, not the application of credits to a future invoice.

Local roles now select `bedrock/eu.anthropic.claude-haiku-4-5-20251001-v1:0`.
Its reviewed regional on-demand rates are $1.10 input / $5.50 output per million
tokens. The real extraction-count check found that the installed Bedrock adapter
does not separate system-role messages despite its `messages_format` parameter.
The application now passes leading system instructions as separate system blocks,
preserving schema instructions and refusing unsupported mid-conversation system
messages. A real schema-plus-system count succeeds with this correction.

Generation is still blocked: a synthetic request returned `ThrottlingException`
with "Too many tokens per day". The applied Stockholm cross-region request/token
quotas for Haiku 4.5 and Sonnet 4.6, and Haiku 5.5 token quota, are zero.
Credits do not grant model quota. The synthetic conversation is paused; no
automatic quota request or billing setting change was made. Production model
defaults remain unchanged, and real dialogue acceptance remains pending AWS quota.

On 7 November, the owner requested Gemini for temporary local testing while the
AWS request is pending and refreshed the existing Google application credentials.
The earlier project diagnostic 403 was caused by a disabled Resource Manager API,
now enabled in the selected project. Project, prediction and service-use
permissions were subsequently verified. Gemini 3.8 is unavailable at the Belgium
endpoint; its model card lists global and US/EU multi-region availability.

All three **local** roles now select `vertex_ai/gemini-3.8-flash` at the documented
EU-only endpoint (`aiplatform.eu.rep.googleapis.com`, location `eu`). Deployment
defaults and checks still require Belgium; this local test configuration is not
a production deployment configuration. Local rates are separately recorded in
`config/model-budget-rates.local-gemini.eu.json`: $0.825 input / $4.125 output per
million tokens under current non-global introductory pricing, reviewed on
7 November and expiring on 13 November. Credits and cache discounts do not reduce
the admission ceilings. Exact provider counts passed for every local role.

The first live conversation exposed an SDK import side effect: Gemini's context
caching helper registers global `cache` callback markers even with request
caching disabled. Private SDK initialization now checks for ambient integrations,
loads that helper, and removes only its expected orphan markers while real
shared caches remain absent. Unexpected hooks and pre-existing cache markers
still fail closed. Fresh-interpreter, consecutive-call and refusal regressions
cover the behavior; the focused provider/privacy/jurisdiction suite passes
71 tests, along with Ruff and strict mypy for 128 source files.

The signed-in browser test used a clearly labelled synthetic matter and real
Gemini replies. The agent asked for jurisdiction, the proposed location remained
unconfirmed, rejection left routing unset, and explicit approval saved the
corrected jurisdiction across a page reload. No professional contact or legal
release was authorized. The scoped results and remaining limitations are in
`evidence/local-gemini-checks-2026-11-07.json`; they do not replace full-suite,
deployment or legal-quality acceptance.

Jurisdiction remains an extracted candidate until the owner confirms it in the
conversation. Confirmation atomically sets the matter's jurisdiction; rejecting
it leaves the routing field unset. A competing candidate cannot replace a
confirmed jurisdiction. Corrections use the existing version check and
transactional invalidations, updating the fact and matter together. The model
is instructed to ask about the relevant country/state instead of inferring
governing law from residence or language. The manual jurisdiction entry gate
has been replaced by a confirmation card, with later corrections in Matter
facts. No legal category or corpus is activated by this workflow.

## Database and container deployment prerequisites

Local development uses `DATABASE_CONNECTION_MODE=url` and psycopg. Cloud SQL
uses `DATABASE_CONNECTION_MODE=cloud_sql_iam`, with `CLOUD_SQL_INSTANCE`,
`CLOUD_SQL_DATABASE` and `CLOUD_SQL_IAM_USER`; no database password is passed.
For service accounts, the PostgreSQL username omits `.gserviceaccount.com`.
IAM mode uses the Cloud SQL Python Connector and native asyncpg with lazy
refresh, and never falls back to `DATABASE_URL`. The API, worker and Alembic
share this adapter; each service closes its pool and connector on shutdown.
Configuration, ADC, IAM DB users, SQL grants and VPC connectivity are separate
requirements. Private IP is the default. See
[the deployment guide](../infra/cloud-run/README.md) for the required settings
and permission boundaries.

Build the shared Linux image from the repository root with
`docker build --platform linux/amd64 -t recourse-backend:local-review backend`.
`RECOURSE_COMPONENT=api` (default) or `worker` selects the ASGI app; `PORT`
defaults to 8080. The image runs as UID 10001 with locked runtime dependencies,
packaged Alembic migrations, and no local credentials or development tooling.
Run migrations separately as `alembic upgrade head` under a controlled DDL
identity, never during API/worker startup. Use the same reviewed image digest
for the services and migration job.

**Alert on an out-of-date database.** At startup the API and worker compare the
database's Alembic revision with the image's. In development a mismatch stops
the process. In deployed environments the process keeps running (the migration
job may run just after a new revision starts) and writes one JSON log line with
`"event": "database_schema_out_of_date"` and `"severity": "ERROR"`, plus
`environment`, `applied_revisions` and `expected_revisions`. Signed-in requests
can fail until the migration job runs, so set a log-based alert on that event
name, for example the Cloud Logging filter
`jsonPayload.event="database_schema_out_of_date" AND severity>=ERROR`, routed
to whoever runs releases. The event name is stable
(`app/db/schema_check.py`, `OUT_OF_DATE_EVENT`); rename it only together with
the alert. Creating the alert is an infrastructure step outside this repository.

Local image checks cover non-root startup, both app entry points, packaged
migrations and unauthenticated request rejection. Adapter checks use an
isolated local PostgreSQL database; their synthetic connector is **not** proof
of Cloud SQL IAM access. Upgrade, downgrade and re-upgrade through the asyncpg
adapter passed with no model/migration drift. Cloud targets, real connections,
private worker IAM, provider credentials and task 10.11 smoke evidence remain unverified.
Task 1.5 is not complete.

### Prerelease configuration and browser routing
The runtime image sets `ENVIRONMENT=production`, so a service file that omits it
is checked as production. A process with `K_SERVICE` or `K_REVISION` set (Cloud
Run) and `ENVIRONMENT=development` refuses to start. To run the image locally as
development, pass `-e ENVIRONMENT=development` (and leave `K_SERVICE` unset).
Unhandled request and worker failures log scrubbed frames (relative path,
function, line), a fingerprint and a Cloud Error Reporting `ReportedErrorEvent`
record; exception messages, arguments, locals and source text are never logged.

The staging and production app factories refuse local database mode, development
tokens/dispatchers, mock providers, incomplete Clerk or worker settings, missing
current regional model rates, and enabled corpus/handoff/autonomous flags.
These checks cover the current prerelease deployment; the later activation
tasks must implement and verify the actual release controls before changing
that boundary. No jurisdiction is hardcoded or required by this configuration
check. Run it separately, without contacting providers:

```sh
uv run python -m app.core.deployment --component api
uv run python -m app.core.deployment --component worker
```

The JSON output contains requirements and configuration status, never secret
values. `configuration_accepted` is not live access, private Cloud Run IAM or
release approval. Development remains available for isolated tests and local
work; it is not a deployment configuration.

The root `firebase.json` serves `frontend/dist`, forwards `/v1` requests to
`recourse-api` in `europe-west1`, and keeps SPA navigation on the frontend. It
does not forward worker paths. The browser continues to use same-origin
requests with a Clerk bearer token. API responses, including errors and 404s,
carry `Cache-Control: no-store, private`; the client also requests `no-store`.
API docs/schema routes (`/docs`, `/redoc`, `/openapi.json`) are served only when `ENVIRONMENT=development`; staging and production return 404. Fingerprinted frontend assets
can be cached, while the HTML shell is not stored.

CI builds and locally checks the Linux image after backend, frontend and spec
checks pass. To run that check from the repository root:

```sh
python3 scripts/check_runtime_image.py --image recourse-backend:local-review
```

It uses synthetic action-free configuration without provider credentials.
It proves neither actual Clerk sign-in nor cloud IAM/connectivity. Inquiry
model work now runs in the durable worker rather than the Hosting request;
real admission latency, provider behavior and deployed recovery remain live
readiness checks.

## Acceptance status and dependencies

The canonical checklist distinguishes accepted tasks (`[x]`) from work in
progress (`[-]`). The dependency audit returned 16 implementation items to
in-progress because their deployment or integration prerequisites are unfinished.
Their source code and local test evidence remain in this document. Identity,
inquiry, persistent agents/tasks, candidate facts, professional setup, mandates,
review/takeover and connections are locally implemented; this is not integrated
acceptance of their full dependency chains.

Public contract verification (1.3), deployment preparation (1.5) and the local
repository (1.6) are in progress. No GitHub remote is configured. GitHub/GCP/AWS/
Clerk deployment targets remain deferred, and no live deployment, professional
verification, legal-quality evaluation, pilot or category release is inferred
from the tests. Every P0 task and release gate remains in the plan.

## Submission rule review (task 10.5, in progress)

The 6 November review is recorded in
`evidence/kiroween-rules-review-2026-11-06.json`, with direct official source
links and current repository observations. Frankenstein remains conditional
on the completed integration. The event's offered Kiro development credits
are distinct from the infrastructure funding proposed in D19. The owner reports
AWS Activate for Startups as the infrastructure credit source. This resolves
provenance, but the programme name does not establish an eligibility exemption
or disqualification under the support clause. Grant terms and any organizer
clarification remain unverified. The review includes a proposed clarification
question; no message has been sent and no new technical deployment gate is added.

The dated working disclosure in `docs/SUBMISSION-DISCLOSURE.md` is preserved.
It needs final reconciliation under task 10.4: some implementation descriptions
predate the current LangGraph workflow, local runtime image and setup guides.
Confirm imported-work/reference rights and outside assistance, and base tool-use
claims on actual execution evidence. Neither a commit-author name nor an
uncommitted change proves which development tool performed the work.

The dependency review confirms that only 1.2 and 1.4 are accepted. The next
ready items are 1.1, 1.3, 1.5, 1.6 and 10.5. Actual service checks/deployment
need the already-requested corpus connection and confirmed deployment/GitHub
targets. Evaluated configurations still need source rights and qualified review;
this does not limit the product to a fixed jurisdiction. All 90 remaining P0
items retain their prerequisites and release gates; locally implemented work
is not represented as absent or as fully accepted.

## Open Alvary contract verification (task 1.3, in progress)

Run the read-only verifier from the repository root:

```sh
python3 scripts/check_open_alvary_contract.py --metadata-only --output /private/tmp/recourse-alvary-public.json
```

The real deployed public schema is at
`https://api.open.alvary.ai/api/v1/openapi.json`; the unprefixed `/openapi.json`
returns 404. On 5 November 2026, the schema advertised API version 1.0.0 and 31
paths, including the required retrieval, anchor, currentness and coverage routes.
The public quota-policy endpoint returned 200. A separate no-credential `/key`
probe returned 401 with a problem-JSON body. The sanitized public snapshots are
in `evidence/open-alvary-public-metadata-2026-11-05.json`.

This verifies public metadata and an unauthenticated rejection, not the selected
account, corpus access, legal-source coverage, currentness, rights or legal
quality. The checker labels its limited metadata result and keeps research,
legal-quality and release flags false.
Metadata-only mode never reads or sends a credential. An authenticated metadata
check requires an owner-selected downstream connection or server-side secret;
service-management credentials are not substituted for a corpus-read credential.
Inject the credential into the selected environment variable, then run:

```sh
python3 scripts/check_open_alvary_contract.py --credential-env OPEN_ALVARY_API_KEY --output /private/tmp/recourse-alvary-auth-metadata.json
```

Do not put credentials in command arguments or URLs. The verifier requires
HTTPS, refuses redirects, bounds response sizes, accepts standard JSON/problem
media types and never falls back to anonymous access. Reports omit keys, names
and raw organisation/entitlement identifiers; hashes and reported coverage counts
do not grant research or release authority. Credentialed checks inspect `/key`
and `/coverage` metadata only, with no legal-text or research queries. The real
adapter, substantive source checks and legal evaluations remain separate P0 work.

## Operational events (task 1.5, in progress)

Both application factories install bounded JSON request events. `X-Request-ID`
is generated by the server for each request; inbound IDs are not trusted or
echoed. Ordinary problem responses use that same correlation ID. Events record
UTC time, severity, component, method, the matched route template, status,
duration and completion/failure state. Unmatched paths are labelled `unmatched`.
They do not copy request/response bodies, headers, query strings, raw resource
IDs, exception messages or tracebacks. Worker/dispatch failures carry the same
request context, a bounded exception class and a SHA-256 record identifier.
Operators can hash a known job ID to locate its events without placing private
identifiers in the general log. Dispatch error state stores the exception class
rather than a provider's arbitrary error body.

An unexpected HTTP failure before headers produces a generic private 500 with
the correlation ID. A failed stream is interrupted instead of being presented
as a complete response; its replacement exception omits the original cause.
Cancellation is not converted to a successful response. Request contexts are
reset independently even across concurrent requests. These operational events
do not replace the database authority, budget, review or application-step
receipts, and they confer no release authority.

This is application-level preparation, not deployed observability acceptance.
Cloud-managed request logs, third-party SDK logging/tracing, log-reader IAM,
retention, exclusions, alerts and restricted investigation traces still require
configuration and verification against the selected deployment. Do not enable
verbose provider or SQL payload logging for private matters. No cloud logging
policy or retention approval is inferred from local event tests.

Private model calls apply a separate SDK policy before provider token counting
and every generation attempt. They refuse ambient synchronous/asynchronous
callbacks, call rules, prior callback registrations, breadcrumb/logger functions,
cold-storage hooks and shared SDK response caching. Integrations are not silently
removed; the configuration must be corrected before a private payload reaches
the SDK. Each generation carries explicit no-log, no-cache and empty callback
options. SDK message/error payload logging is disabled, including on structured
retries. These process-wide restrictions are not restored to unsafe defaults
when one concurrent request ends. Application-owned, permission-checked paid
result reuse remains separate from SDK caching.

Known SDK, HTTP, cloud-client and SQL logger namespaces are silenced before
request work and rechecked at the provider boundary. Bounded application events
remain available. Both database connection modes also hide SQL bind parameters;
this does not redact a database driver's own error text. The HTTP boundary
omits that text and the original traceback. Managed database logs, native client
output and arbitrary external instrumentation still need deployment inspection
and approved access/retention. Do not install unreviewed tracing or payload
logging into the private runtime.

Unsafe model configuration stops a professional task in `waiting_for_user` or a
private conversation task in `failed`, through the existing guarded negative
step ledger. Detection during planning reaches neither the counter nor the
generator; a changed configuration is checked again before generation. The
completed failed job is not repeatedly retried. The task-bound provider preserves
this error category.
Existing reservations and uncertain provider work are not automatically refunded
or treated as proof of no execution.

## Durable private conversations

`POST /v1/inquiries/{id}/messages` requires `message` and a stable
`client_request_id`. It atomically saves the user's turn, a bounded private
task, an immutable conversation request and a processing job, then returns
`202` with their IDs and state. It does not call a model in the API request.
An identical retry returns that same request/job; changed text under the same
ID or a second request while one is active returns `409`. A dispatch failure
leaves the saved request queued for recovery.

`GET /v1/inquiries/{id}/requests` discovers the latest 20 requests after a
reopen. `GET /v1/inquiries/{id}/requests/{request_id}` returns one request and
its reply after completion. Both are matter-owner scoped; the peer-network
job endpoint does not expose private conversation jobs. Clients using the old
synchronous message contract must send a request ID and follow the new status
contract. The frontend does this, polling while work is queued/running and
stopping on settlement, pause or navigation. A lost acceptance response keeps
the same retry ID. Closing the view does not cancel work; explicit owner
pause/resume/cancel uses the ordinary task-control endpoints.

The worker runs an extraction-to-preparation LangGraph workflow through the
task-bound provider. It reserves task/platform/user resources before inference,
preserves usage across output rollback, validates candidate quote spans against
the originating message, and commits candidates, the reply and completion under
the current task and job fences. Each private task authorises only that response: zero
peer-message budget, zero delegation depth, no recipients and no disclosure
mandate. Responses remain preparation help, without legal authority or invented
citations. Scope is user supplied; opening a matter does not select a topic.

The request binds the matter, current fact versions/states, prior bounded
dialogue and exact input. Fact mutations and timeline ordering serialize through
the matter lock. Changed context, stop/expiry or a replaced worker prevents an
old output from committing. Known completed model artifacts can be reused on
restart; a prior uncertain/reserved call cannot be repeated merely because the
lease changed. Operational reconciliation does not restart a task or manufacture
an answer. Only an explicit no-execution attestation can remove that particular
unknown-execution barrier, with all current authority checks still required.

Private job claims acquire the task and job leases together. Successful replies
use the application-step ledger: current authority, context and accounted model
receipts are checked before the task revision guard allows output writes. The
authority receipt, output references, memory candidates, reply and job completion
commit in one transaction. Authority snapshots contain identifiers, versions,
hashes and usage metadata; they do not copy conversation text or grant legal
approval. Exact replay returns the recorded output without calling the writer.

Graph state is ephemeral and ambient tracing is explicitly disabled for private
input. A separate transaction projects committed step references into task
progress. A repeated job wake or the authenticated reconcile sweep repairs a
missing projection without running another model or advancing task state.
Inconsistent snapshots require reconciliation; a newer task revision is never
overwritten. This progress projection is not an execution grant or a general
LangGraph continuation/checkpointer.

Private extraction now has its own guarded application step before response
generation. The step atomically stores a private candidate artifact, authority
receipt, trusted `respond` continuation and next model-call sequence, and advances
the task/job revision together while retaining the active leases. Exact quotes
and structured results are checked against the accounted extraction receipts.
No facts, reply, confirmation, disclosure or outward action are created by this
intermediate step; candidates enter the fact store only with the final response.

After a crash, recovery validates the request, artifact, stage/authority hashes,
source receipts and call position before resuming at the response node. It does
not depend on a successful graph projection. Current context, authority, lease
and budget checks still apply to inference and final commit. A corrupted artifact
or changed source is held for reconciliation, and an uncertain response attempt
cannot be repeated under a new call identity. Previously queued work with known
extraction and response receipts can reuse both without a second model spend.
The new migration invents no checkpoints for existing responses and refuses a
downgrade that would discard saved extraction evidence.

Task 3.8 remains incomplete: general graph continuations and external-effect
dispatch/reconciliation still need integration. The review-backed human control
path below does not complete the broader consultation and screening workflows.
These local checks do not establish deployed readiness or
legal coverage. Migrations preserve legacy unknown metadata without inventing
authority receipts and refuse to downgrade away recorded conversations,
step authority, task/job bindings or progress projections.

## Professional result commits

Professional inbound jobs also acquire their task and job leases together. Two
workers cannot own the same task step; parallel branches need separate child
tasks and still share their ancestor resource limits. Model admission checks
both persisted lease bindings, expiry and task revision. A failed job claim
rolls back its tentative task lease instead of consuming a worker attempt.

The professional prepares buffered text without staging a reply, review or
timeline event. At commit, the worker locks current authority, including the
professional profile, configuration and verification rows. It rechecks the
exact request payload, matter revision, published configuration content hash,
verification and gate decision. A change during generation prevents output.
The generated draft must match an accounted model result; unsettled or unknown
model outcomes cannot authorise a reply. Prohibited requests can record a
decline without inference.

After the task revision guard succeeds, the result, exact review or reply,
timeline event, authority receipt and job completion commit together. Snapshots
contain output references and authority metadata rather than a copy of the
draft. Review results leave the task waiting for a lawyer; other results wait
for the user. A completed job does not declare the whole coordination task
finished. Committed progress uses the same projection recovery as private
replies, without regenerating text or spending again.

This integrates the existing service-information/review path, not the full
advisory, screening or external dispatch workflows.
Those still require their respective policy, legal coverage and release work;
the autonomous release flag remains off by default.

## Exact human review decisions

Approval, rejection and approval-time invalidation use a task-scoped application
step. The decision acquires its task lease inside the same transaction, then
checks the expected revision before staging a reply, timeline event, decision
state and authority receipt. Rollback also removes that tentative lease. A live
worker lease is not stolen; paused, cancelled and expired tasks cannot release
a reviewed reply.

New reviews save their generation-time configuration/input hashes and resolved
scope. Approval rechecks exact draft content, routing, the original payload,
matter context, published configuration and verification under current locks.
Content invariants also apply to human-required mode: empty output, forbidden
promises and unresolved citation IDs cannot be approved through this endpoint.
Stale or edited content produces a denied invalidation receipt and no message.
The reviewer agent must be active; organisational review permission is refreshed
and locked before committing. Human approval does not override client consent.

The authority receipt records the actual professional agent and deciding user,
membership/verification metadata and exact content/dependency hashes. Progress
snapshots hold references rather than copying the draft. An identical decision
retry by the same authorised actor returns its existing result without a second
message or model call. A conflicting decision/content/actor cannot reuse it.
Projection recovery can reconstruct committed human progress after a crash.

Migration leaves legacy generation bindings unknown. Task-bound legacy reviews
need fresh preparation before approval; taskless reviews cannot acquire an
invented task grant. Downgrade refuses to discard recorded bindings or decision
links. These controls cover the current exact-response review path, not edited
artifact versioning, screening, full legal assessment or live
professional validation.

## Human conversation control

An authorised professional can open an existing client conversation in the console,
take control, send a human-authored reply and explicitly return it to the
assistant with an approved summary. This changes only that conversation; it
does not pause the client's private assistant, alter another firm's task lease
or widen disclosure permissions. The message view and client timeline identify
the actual human author separately from an automated or human-reviewed reply.
Conversation entry does not require a machine draft or review record. The list
contains only identifiers for conversations addressed to agents the caller may
currently review for; content is read through the source-permission checks.
Use `GET /v1/professional-conversations` to discover threads, then `GET`/`POST`
`/v1/professional-conversations/{thread_id}` to read or explicitly control one.
The existing review-specific conversation endpoints remain supported.

Each command binds a stable operation ID, the current control revision and a
hash of the displayed exchange. New messages or control changes make an old
command stale. A conversation lock serialises message appends with the final
control check. The writer rechecks current professional review permission,
source routing and, for replies or return, client consent and the current
published configuration and verification. Paused or revoked source permission
hides message content and holds those positive actions. Restricting automation
does not require renewed client permission.
History access is checked against each message's originating request, so a new
permission cannot reveal older messages whose permission has been withdrawn.

Control commands commit through the guarded application-step ledger using a
separate zero-budget administrative task. That task has no mandate, parent or
model/conversation request and grants no inference or peer-dispatch authority.
Its receipt binds the actor, source request, action, exact text hash and
conversation version. Failed transactions roll back the control change and
reply together; an identical retry recovers the recorded result without sending
again. Migration creates no inferred control or approved-summary records for
existing threads, and refuses to discard recorded control evidence on downgrade.
Controls started before any review retain a null review link. They have a
distinct control-operation binding in the guarded step, not a fabricated review
or approval. Older review-backed operation intents and receipts keep their
original format and remain replayable. Downgrade also refuses to manufacture a
review link for these newer controls.

Automated professional preparation, model admission and outbound staging check
the hold. A model response arriving after takeover cannot release a reply or a
new review; already incurred usage remains recorded. A takeover followed by a
return during inference also invalidates that earlier prepared context. Returning
control includes the human-approved summary as attributed context, not verified
legal authority or new permissions. It does not resend old drafts or restart
held jobs automatically.
New requests received during takeover are committed as waiting for the human,
without generating a draft, making a model call or opening another review.
An already paid, settled result caught by takeover can also commit this bounded
waiting state without sending its text or failing the human response path.

Controller reassignment, screened substantive intake,
consultation workflows and independently reviewed human-control acceptance
scenarios remain work under their original P0 tasks. The local synthetic tests
are not professional validation or permission to enter a real-user pilot.
Conversation discovery and held-conversation lists are currently capped at 100
entries each; pagination remains product/operations work.

The review inbox independently rechecks source permission and current preparation
bindings before returning a draft. Revocation, expiry, pause, required re-consent
or stale preparation returns metadata with null text and content hash instead.
Reading the inbox does not decide or invalidate the review. The console disables
approval for held content and guards stale callbacks; rejection remains a
separate server-checked action and can stop reviews with revoked source grants.
Model admission, professional result commits and exact review also recheck the
received request's current named recipient and message type against its mandate,
thread and task branch. Narrowing either permission prevents new model work and
blocks an already generated result from being released; recorded usage remains.

## Professional connections

The professional console supports colleague discovery, explicit invitations,
recipient acceptance or decline, and blocking before or after an invitation.
Individual owners may act for their professional profile. Firm staff need the
explicit `connect` permission; a `review`, `edit` or `publish` assignment alone
does not grant networking authority. Every read, mutation and retry rechecks the
current assignment. Sending and accepting require both profiles to remain
published, active and verified; malformed legacy expiry strings do not count as
current verification. Operator input now requires a calendar date in YYYY-MM-DD
form, and the same current-verification check protects professional replies.

An invitation is not acceptance, and simultaneous opposing invitations cannot
accept each other implicitly. Only the invited profile may accept or decline.
A declined invitation cannot be repeatedly sent by its original requester; the
professional who declined may initiate a new invitation requiring an explicit
response. Either participant can independently block the relationship. Blocking
stops further connection requests, remains recorded, and is not an external
message retraction. There is no automatic unblocking or repeated invitation loop.

Connections carry only professional relationship metadata. The request schema
rejects client narratives, names, matter IDs, document packages and other extra
fields. Acceptance creates no task, mandate, peer message, memory permission or
client-record grant. A connected professional still cannot enumerate the peer's
intake or inspect an owner's private inquiry. Discovery returns only currently
eligible public profiles, omits blocked pairs, and shows an unavailable label
rather than new private profile text when a previous colleague becomes unavailable.
Matter referrals and notifications outside the app remain their separately scoped
P1 work; a connection is not representation or an engagement.

Commands bind the actual acting user/profile, peer, action, displayed revision
and stable client operation ID. Pair uniqueness, ordered profile locks and an
INSERT/UPDATE RETURNING guard precede the immutable authority/result receipt.
Interrupted writes roll back the relationship and command together; an identical
retry returns the same command receipt with current relationship status. A
changed intent, stale revision, revoked role or damaged receipt cannot repeat
the action. This is professional identity control, not a task execution or legal
release grant. Networking cannot commit unrelated staged private edits.

`GET /v1/connections/profiles` lists identities the caller can network for.
`GET /v1/connections/discover?profile_id=...` searches colleagues; `q`, `after`
and `limit` give bounded search pages. `GET /v1/connections?profile_id=...` lists
relationship pages using a participant-scoped `before` cursor. Page size defaults
to 25 and is capped at 50. `POST /v1/connections` requests or preemptively blocks a
relationship; `POST /v1/connections/{id}/respond` accepts, declines or blocks.
Both require an operation ID, acting profile and expected revision. Successful
invitations are capped per profile and UTC day by `CONNECTION_REQUESTS_PER_DAY`
(default 20). Exact retries, responses and restricting blocks do not consume
another invitation allowance. The UI preserves an ambiguous command for exact
retry, refreshes after a definitive conflict and ignores late data from another
selected professional profile.

Local persistence, concurrency, permission, API privacy, migration-retention and
UI regression evidence is in `tests/test_connections.py`,
`tests/test_connections_api.py`, `tests/test_connection_migration.py` and the
frontend's `tests/connections-panel.test.mjs`. This completes the implementation
and local privacy checks for tasks 9.1/9.2; it does not supply deployment, legal
evaluation, pilot, retention-policy or authorised activation evidence.

## Failure and denial commits

Known private/professional failures and final claimed retry failures now use
the same task revision and live task/job lease guards as successful results.
The restricted failure operation can only set the task's failure/waiting state,
stop reason and failed job, and write the diagnostic step/receipt. It accepts no
application callback, memory writes, message charge or outbox action. It discards
staged candidate outputs before starting its transaction.

Its `AuthorityDecision` records `deny`, with only `record_failure` as a permitted
effect. Revoked disclosure permission or a suspended agent can therefore stop
work without authorising a new reply. Private tasks become failed; peer tasks
wait for the user. Usage receipts and uncertain reservations remain accounted
separately: a failure never refunds them or retries inference. Paused, cancelled,
expired or replaced task/job leases cannot be overridden by this operation.

The bounded reconcile sweep closes exhausted jobs through the same negative
ledger. It acquires a fresh diagnostic lease and commits that claim together
with the failed step, or rolls both back. The internal `closing` state exists
only within this transaction and is rejected by model admission and ordinary
result commits. A live task lease cannot be stolen. Legacy taskless jobs close
only their job row; missing history is not converted into authority evidence.

Negative progress projections require the exact diagnostic schema and reject
outward actions or artifact fields, even when their hashes are consistent.
Repeated wakes recover a committed failure without generation. Invalid progress
stays marked for reconciliation, and the worker refreshes job state after any
projection rollback. These controls do not reconcile uncertain external delivery
or approve legal output.

## Durable worker (D20, D30, D35)
The `processing_jobs` table is the durable work queue; committed application
steps govern result progress. Cloud Tasks is only the wake trigger, and a
reconcile sweep recovers missed wakes:

1. The API commits the request and its job in one transaction, then dispatches
   a wake (`app/workers/dispatch.py`). The wake carries only the job id and is
   named `job-<job_id>-<dispatch_seq>`, so a retried dispatch is deduplicated
   by Cloud Tasks. A dispatch failure is recorded on the job
   (`dispatch_attempts`, `dispatch_error`, `dispatched_at` stays NULL) and never
   fails the user's committed request.
2. The private worker service (`app/workers/service.py`, a separate ASGI app)
   receives `POST /tasks/process-job`, authenticates the invoker
   (`app/workers/auth.py`), claims that job with a fenced lease and runs one
   step within the 240 s application budget. 2xx: processed, already completed,
   attempts exhausted, unknown job, or leased by another live worker. 503:
   transient failure; the lease is released so the Cloud Tasks retry reclaims
   the job. A stale worker's completion is fenced out and rolls back.
3. `POST /tasks/reconcile` (Cloud Scheduler) re-dispatches jobs that were never
   dispatched, whose confirmed wake went stale
   (`WORKER_REDISPATCH_AFTER_SECONDS`) or whose lease expired, and fails jobs
   whose attempts are exhausted. It is bounded by
   `WORKER_RECONCILE_BATCH_LIMIT` per call. There is no polling loop.

`Wake.schedule_time` and `CloudTasksDispatcher` support scheduled delivery, but
general timer wakes for durable tasks (task 3.4) remain separate work. Confirmed
professional follow-ups and review deadlines are queued by the reconciliation
sweep described in the professional-builder section below.

### Worker invocation authentication
Every worker request needs a Google OIDC ID token with the configured audience
(`WORKER_OIDC_AUDIENCE`, default `WORKER_SERVICE_URL`) and an email listed in
`WORKER_INVOKER_SERVICE_ACCOUNTS`; anything else is 401/403.

- An intact Google signature is verified in the app with `google-auth`.
- A private Cloud Run service (invoker IAM check on) verifies the signature and
  the `roles/run.invoker` binding itself and forwards the token with its
  signature replaced by `SIGNATURE_REMOVED_BY_GOOGLE`, so the container cannot
  re-verify it. Such tokens are accepted only with
  `WORKER_TRUST_CLOUD_RUN_IAM=true`, which you set only on the private worker
  service; audience, issuer, expiry and the email allowlist are still checked.
  This forwarding behaviour comes from Google's IAP-on-Cloud-Run documentation
  and community reports, and has not been observed on this project yet. Confirm
  it in the 10.11 smoke test.
- `WORKER_DEV_AUTH_SECRET` (HS256) is for local development and automated
  tests only and is refused in production, as is the `local_http` dispatcher.

### Configuration and capability checks
`GET /v1/operator/capabilities` (operators only; 404 for anyone else) and the
startup log of both services report each capability as configured or not
configured: Clerk, the primary/bulk/fallback model ID and region, Cloud Tasks
dispatch, worker OIDC and the database. The report never contains secret
values, and it marks every live check `not_verified`. A configured model name
is not evidence that the model exists in that region or that the account can
call it. Deployment and the credentialed checks are described in
[`../infra/cloud-run/README.md`](../infra/cloud-run/README.md).
Stack is locked in `.kiro/steering/stack.md`: Python/FastAPI, Cloud SQL
(PostgreSQL + pgvector), LangGraph durable checkpoints, LiteLLM routing,
GCP `europe-west1`. Do not introduce alternatives without a decision record.

## Authentication
The API never trusts a client-supplied user id. Every request must carry a
`Authorization: Bearer <token>` header, and every token's signature is verified
server-side (`app/core/auth.py`). There is no unsigned or "development" token
path: with nothing configured, every request fails with an explicit
`authentication is not configured` error.

Two verifiers, chosen by the token's algorithm header:

- **Clerk session tokens (RS256)** — the only path used by any deployed
  environment. Verified against Clerk's JWKS with issuer, expiry, not-before,
  and (when configured) authorised-party (`azp`) checks.
- **HS256 test tokens** — automated tests only. Accepted only when
  `TEST_AUTH_SECRET` is set *and* `ENVIRONMENT` is not `production`. This path
  is refused in production regardless of the secret.

Configure the Clerk verifier with these environment variables (see
`.env.example`):

| Variable | Purpose |
| --- | --- |
| `CLERK_JWKS_URL` | Clerk JWKS endpoint (`.../.well-known/jwks.json`). |
| `CLERK_ISSUER` | Expected token issuer (`iss`). |
| `CLERK_AUTHORIZED_PARTIES` | Comma-separated allowed `azp` origins. Empty skips the check. |
| `OPERATOR_SUBJECTS` | Comma-separated auth subjects granted operator authority (server-side only; never self-grantable). |

`TEST_AUTH_SECRET` enables the HS256 test path and **must never be set in any
deployment** (staging or production). Leave it empty outside automated tests so
a dev server without Clerk fails closed. CI sets a clearly test-only value with
`ENVIRONMENT=development`.

The frontend sends a real Clerk session token (see `frontend/.env.example`,
`VITE_CLERK_PUBLISHABLE_KEY`); with no key configured the frontend shows an
explicit "Authentication is not configured" screen and issues no requests.

## Task owner controls (task 3.6, in progress)

`POST /v1/agent-tasks/{id}/pause`, `/resume` and `/cancel` are owner-scoped.
Pause preserves the preceding state and fences outstanding worker claims;
resume rechecks agent status and existing disclosure permissions before restoring
queued jobs and dispatching new wakes. Controls propagate through child tasks;
resuming a parent preserves children paused independently. Cancel works after mandate revocation,
stops pending jobs/outbox actions and invalidates pending task-bound reviews.
An action already marked dispatching stays in reconciliation, not a resend queue.

Each confirmed mandate creates one coordination task. Outreach that omits a
task ID still uses that task; opening another thread does not reset its budget.
Message reservations and guarded application steps charge every ancestor in the
same transaction. Child allowances cannot enlarge the parent's message or hop
limits; recipient branches remain inside the confirmed disclosure permission,
with repeated recipients in the ancestry rejected. These are client-owned
coordination branches, not authority to execute another firm's private agent.

A zero remaining delegation depth stops the affected parent without creating
a child. A repeated recipient stops only the affected branch, preserving other
branches and their unused capacity. Invalid requests for a larger child grant
are refused without stopping a parent that still has depth available. Stops are
persisted after rollback and recheck the actual depth/cycle condition.
Current mandate message bounds are checked before reserving any task capacity.

`POST /v1/agent-tasks` accepts an optional parent, recipient, hop allowance and
timezone-aware deadline. New tasks default to a seven-day lifetime, configurable
with `TASK_DEFAULT_LIFETIME_SECONDS`. Children cannot outlive their ancestors.
The worker checks deadlines before generation and again before staging results;
leases, step commits and review approval also check the task ancestry. The
authenticated reconciliation sweep expires overdue tasks even when wake
dispatch is unavailable. A limit stop survives rollback of the rejected action
and records its reason without committing that action's other writes. Legacy
unbound task rows with no deadline retain that value until bound to a mandate.
Rejected sends and controls report `409 task_limit` for a newly reached limit,
or `409 task_state` once the task is already stopped.

Messages bind their task to the conversation's initiating agent and matter.
A professional reply inherits the originating request's task. Replies arriving
while paused have `held_for_resume` receipts; replies after cancellation or a
terminal state (including lifetime expiry) have `archived_late` receipts and
cannot restart processing.
Cancelled or paused tasks cannot acquire a new lease or commit new steps.
These controls do not retract a request already delivered or abort a provider
call already in flight; stale outputs are fenced out before release.

Model capacity held by other in-flight calls puts professional work into a
recorded waiting state without token counting, generation, queue retry loops or
refunding reservations. A UTC admission-day change is a separate retryable
condition, still bounded by the worker's maximum attempts. Controlled resource
errors retain their classification through provider counting. A new model call
requires positive input and at least one output token; known zero/one-token
remainders stop the affected task before asking the provider to count. Cached
paid-result reuse remains a separate path with its existing permission checks.

Task 3.6 is still in progress: owner-controlled daily model and sender-message
limits are implemented below, while aggregate tool limits, their delegation-policy
integration and full runtime budget acceptance remain unfinished. The operator reconstruction,
repair and dispute-review paths below do not replace live provider evidence or
the production operating procedures. The task-control UI
is tracked separately in task 7.7.
Professional onward-delegation and its separate authority checks remain task 7.3.
The general action-dispatch reconciler and graph continuation work remain 3.8;
these controls do not claim that work or any live deployment is complete.

## Timed leases and step replay guards

There are two lease boundaries. Processing jobs use the worker lease already
described above. Model-call admission now requires that lease to be unexpired,
and rechecks it after waiting for shared allowance locks. Guarded job completion
and failure release also require an unexpired lease. Job claims and recovery
sweeps use database time. A late paid response still settles its usage receipt;
its application reply/review cannot commit under an expired worker lease.

The task-level `acquire_lease` helper now records an expiry using database time,
bounded by `WORKER_LEASE_SECONDS` and ancestor task deadlines. A live lease
cannot be stolen. Use a short, clean lease-only transaction; staged application
output is rejected rather than committed by lease acquisition. Waiting/terminal
step states release the task lease, and owner stop/resume controls clear it while
advancing the fencing token. Legacy tokens without an expiry are not execution
grants and require a fresh acquisition.

`commit_step` compares token, expected revision, executable state, cancellation,
task ancestry/deadlines, timed lease and current mandate/agent authority for
bound tasks. Its `UPDATE RETURNING` guard precedes budget, ledger and action
writes. A rejected step rolls back the caller's transaction, including pending
or previously flushed application output. A budget stop is recorded separately
after rollback so it survives the rejected action.

Step IDs are local to their task. A full intent hash binds the inputs, resulting
state, message cost and exact action type/payload/key. Lease/revision changes
may recover the original committed step, but cannot change its intent. Exact
replay discards newly staged output and does not revive stopped work. New outbox
actions reference the committing ledger row; reusing their identity from another
step/task is a conflict. Missing or changed recorded actions require investigation
instead of regeneration. Legacy rows retain unknown intent hashes/action links;
migration does not infer approval or a live lease. A downgrade that would collapse
distinct task-local step IDs is refused without rewriting their history.

Private replies and professional results now use these guards with authority
receipts and recoverable progress projections as described above. This does not complete
task 3.8: runtime-wide authority revision/evidence/memory checks, general graph
checkpoint recovery and fenced external-action dispatch/reconciliation remain
unfinished. The local tests do not establish deployed Cloud Run, provider
delivery or legal-release readiness.

## Model token and cost budgets

Every worker-generated professional draft requires a task-bound model provider.
The confirmed mandate preview includes `max_model_calls`, `max_tokens` and
`max_cost_usd_nanos`; all participate in its content hash and are copied to its
coordination task. Child tasks cannot enlarge these limits. The frontend shows
the limits before confirmation and refuses confirmation when they are missing.

Call limits count admission attempts, including uncertain calls and calls later
attested as `no_execution`; they are not a count of verified provider executions.
Task counts are derived from `ModelCall` receipts for the task and its descendants;
daily counts use the immutable original quota links. The existing ancestry/quota
locks serialize concurrent admissions before either count can be overdrawn.
Settlement, retrying an operation and accounting repair cannot refund an attempt.
An already accounted artifact can still be reused without another admission.
The default for new task/preview limits is 100 calls, configurable through
`TASK_DEFAULT_MAX_MODEL_CALLS`. Counts are checked before provider counting and
again before paid admission. Task exhaustion stops the affected subtree; daily
exhaustion leaves work waiting without a manual cancellation.

Older grants/tasks retain `null` call limits instead of acquiring a fabricated
approval. A legacy task without an explicit count remains subject to the
configured server task guard and current daily limits. An older open preview
without this field requires a new preview before grant. New private requests
record their task's count bound; they do not gain peer authority. The preview
API also returns its exact server-bound question alongside the hashed limits.

`TaskModelProvider` uses a separate database transaction for each reservation
and usage receipt. It checks the current task ancestry and processing lease,
including the current disclosure permission before counting, generation and
release (and again for review approval),
then reserves input tokens plus a bounded output allowance against every
ancestor. It reduces the output cap to fit remaining capacity. Permanently
insufficient capacity expires the affected subtree; capacity held by other
calls produces a distinct busy outcome and does not cancel those calls.

Model admission performs a conditional database `UPDATE RETURNING` before quota
initialization or reservation writes, then repeats it after acquiring shared
capacity. The guard binds the task/job fencing tokens and expected revision,
executable state, database-time lease/lifetime deadlines, rate validity and UTC
allocation day. A failed guard rolls back the whole accounting transaction.
Unrelated pending application edits are refused rather than flushed or committed.
The guard updates bookkeeping only; it neither advances the workflow revision
nor renews either lease.

Each new call records an immutable `ModelAdmission` snapshot in the reservation
transaction: exact call/rate/input identity, task ancestry, original owner and
origin, timed guard, quota allocation and applicable owner-policy references.
Admission timestamps use UTC so a rate expiry supplied with another offset
remains the same evidence after a database round trip or worker restart.
It grants only the reserved model execution, never legal release. Cached result
reuse, private extraction/response commits and professional review staging verify
this evidence alongside their current authority checks. Missing or altered proof
holds the output; it never erases known usage or releases an uncertain reservation.
Historic calls without admission evidence can still be accounted or reconciled,
but do not acquire output authority through migration or a payment record.
Migration `d3bcf49728ea` invents no historic guard and refuses evidence-losing
downgrades. General application-step/dispatch authority integration and live
runtime acceptance remain unfinished; this separate admission receipt does not
complete task 3.8 or 6.7.

Usage settlement survives application rollback, worker replacement, pause and
cancellation. A completed artifact can be reused after restart only for the
same job, call position, model and hashed input; normal authority/release gates
still apply. Unknown provider outcomes retain their entire reservation, and
missing usage is never recorded as zero. A provider overrun is recorded and
stops the tree without releasing its output. Truncated results retain their
usage and private draft but are not sent as complete replies. Structured task
generation includes its schema in the counted prompt, validates with Pydantic
and permits at most three separately reserved attempts on the same model.

Production counting uses the installed LiteLLM provider adapter with the exact
model, project and region used for inference. Local estimates and different-model
counts are refused. LiteLLM's public SDK counting helper may fall back to local
estimates, as described in its [token counting documentation](https://docs.litellm.ai/docs/count_tokens).
Inference explicitly disables SDK retries; worker retries acquire their own
reservations. The native counter interface is checked against the locked
LiteLLM version by adapter tests; live credentials, counter support, request
framing and usage/rate reconciliation remain task 10.11 checks.

Configure `MODEL_BUDGET_RATES` as a JSON object keyed by each exact model ID.
Each entry must supply `location`, integer `input_usd_nanos_per_token` and
`output_usd_nanos_per_token`, a pricing `source`, and a timezone-aware
`valid_until`. Rates must be current upper bounds covering the route's token
pricing tiers; missing, expired or wrong-region rates make task generation
explicitly unavailable. No provider prices are invented or enabled by default.
One USD is 1,000,000,000 nanos. `cost_accounted_usd_nanos` is reported usage at
that approved ceiling, not a provider invoice or a customer payment.

Starting defaults are 100 admitted calls, 200,000 tokens and USD 1 per task,
with at most 1,536 output tokens per call; configuration can change these
defaults before confirmation.
`tokens_used` / `cost_accounted_usd_nanos` distinguish settled usage from
`tokens_reserved` / `cost_reserved_usd_nanos`, which include uncertain calls.
Model receipts store assistant drafts and hashes, not prompts, raw responses or
hidden reasoning. Test-provider receipts are explicitly labelled `test_fixture`
and do not establish production spend or live readiness. Private conversation
extraction and replies use durable tasks and the same reservation/settlement
path; they charge the platform and requesting user's daily allowances without
adding a professional scope. This work does not authorise a payment or activate
legal advice.

## Shared daily model allowances

Worker model calls also reserve capacity across separate task trees. Every call
uses the platform allowance, the initiating user's allowance and the receiving
professional's user or organisation allowance for professional execution. Private
conversation calls use only the platform and initiating user. Scope IDs come from authoritative
database records; a user holding both roles is counted once. These are operator
resource guardrails, separate from the task's approved budget and any future
owner-confirmed policy limits on delegation, messages or tools.

The `MODEL_{PLATFORM,USER,ORGANISATION}_DAILY_MAX_*` settings define admitted-call,
token and USD-nano ceilings. Starting defaults are 10,000 calls / 10 million tokens /
USD 50 for the platform, 2,000 calls / 2 million tokens / USD 10 per user and
5,000 calls / 5 million tokens / USD 25 per organisation.
They do not establish provider prices, customer charges or legal-service quotes.
The configured ceilings are shown in the capability report; tenant usage and
remaining balances are not exposed there.

Reservations lock the shared rows in a stable order and count outstanding usage
before admitting another call. Each receipt binds to its original owners and
UTC admission day. Settlement after midnight or a change in agent ownership
updates those original allowances, not the new day's or new owner's balances.
Unknown provider outcomes retain capacity. Settling a receipt twice does not
charge it twice, and replaying an already recorded artifact consumes no new
allowance. Lower configuration ceilings latch for that day; a stale or more
permissive process cannot raise the stored ceilings. New days use the then
configured limits.

Daily exhaustion leaves the task waiting for the user rather than expiring its
mandate. Capacity held by outstanding calls reports a busy outcome. A fresh
request may proceed when capacity becomes available; automatic timer wakes are
still task 3.4 work. Migration preserves old receipts without guessing historic
ownership. Unassigned current-day or unsettled receipts block new generation
until reconciled; older settled receipts do not consume a new day's allowance.
Missing or altered allocation links retain reservations and record the known
usage for reconciliation. Their historical allocation still needs separate
investigation; the routine operator workflow below never guesses it.

## Owner-controlled daily model limits

`GET /v1/model-budget` shows the authenticated user's policy, configured platform
ceiling, effective UTC-day limit, settled usage and outstanding reservations.
`PUT /v1/model-budget` saves `client_operation_id`, `expected_revision`,
`max_tokens`, `max_cost_usd_nanos` and optional `max_model_calls`. Revision zero
means no owner instruction has been recorded; it does not invent an approval. Saved revisions remain
available through `GET /v1/model-budget/versions?after_revision=0&limit=25`.

The matching `/v1/organisations/{id}/model-budget` endpoints require an active
organisation and active membership with explicit `manage_budget` permission.
An admin role or operator flag alone grants no access. Each write records the
authenticated actor, checked authority and exact instruction with hashes.
Expected revisions prevent lost updates; an exact operation retry returns its
original saved instruction alongside the current policy. Conflicting reuse of
an operation ID is refused. Views contain aggregate resource metadata without
client matter IDs, prompts or model replies, and use private no-store headers.
The current quota row is read under a shared lock so admitted-call counts and
token/cost balances describe the same committed accounting state. Views include
`model_calls_admitted` and `model_calls_available`, labelled as admission attempts.

An explicit call limit uses version 2 policy/admission snapshots. Existing
version 1 instructions and their hashes/idempotent replies are preserved with
no invented count approval. Omitting or clearing the optional owner count leaves
the platform guard effective; it does not enlarge a task's original grant.

These owner limits constrain actual model admissions across matters and agents.
Limits may be lowered or raised within platform ceilings without changing a
task's existing grant. Platform daily ceilings still latch downward independently;
raising an owner limit cannot relax them. Zero tokens or zero calls stops new
inference before provider counting. Admission rechecks policy after counting and records the exact
owner-policy revision used. Scope locks serialize first-time policy creation and
updates with admission; no database lock is held over an external provider call.

Already admitted calls retain their reservations and settle against their
original day and scopes after a limit change. Lowering a limit never refunds
paid usage or aborts an in-flight call. Reusing an already accounted result does
not reserve new spend. Exhaustion leaves work waiting rather than requiring
manual cancellation; automatic wakes remain task 3.4 work. These controls grant
neither execution nor payment authority and do not publish a delegation policy.
Migration `c2abe38617d9` creates no historical owner approvals and refuses to
discard recorded instructions or admission references on downgrade.
Migration `e4cda50839fb` leaves historical count grants unknown, indexes original
quota links for count queries and refuses to discard any recorded count limits.

## Sender-owned daily message limits

`GET /v1/message-budget` shows the authenticated user's effective UTC-day limit,
admitted-message count and accounting state. `PUT /v1/message-budget` records
`client_operation_id`, `expected_revision` and `max_messages`; saved instructions
are available through `/v1/message-budget/versions?after_revision=0&limit=25`.
The matching `/v1/organisations/{id}/message-budget` routes require active
membership with explicit `manage_budget` permission. Operator status or a role
name alone does not grant access. Responses use private no-store headers and
exclude message content, thread IDs and matters.

Every new ordinary outbound message charges both the platform and its actual
sender's user or organisation. Limits apply across agents, matters and threads,
including professional replies and human-authored responses. A reply does not
charge the receiving client's outgoing-message grant or invent a professional
delegation policy. Existing task and mandate bounds still apply separately.
`MESSAGE_{PLATFORM,USER,ORGANISATION}_DAILY_MAX_MESSAGES` set the configured
ceilings. Frozen day ceilings can narrow but cannot increase that day, including
when a rejected send rolls back. Owner instructions may change within those
ceilings without expanding a task or mandate's existing authority.

Admission locks and rechecks sender identity, owner, revision, UTC day and the
applicable task deadline. A conditional database update must succeed before the
message is staged. The message, inbox receipt, quota allocations and hash-bound
admission evidence commit atomically with associated task or review changes.
Exact retries do not charge again; competing sends cannot both consume the last
slot. Failed sends roll back their task and mandate charges. Direct HTTP sends
report `429 message_budget`; automatic professional work waits for the user
without manual cancellation, and an exhausted human review stays pending.
Takeover and rejection remain available. Cancellation is exempt only as a
minimal server-built `cancel` purpose with an empty payload, so the control
cannot carry unrestricted content around a zero budget.

Migration `f5deb61940ac` creates no historical ownership assertions, usage charges
or owner approvals, and refuses to discard recorded budget evidence. At the
first enforcement transaction, a committed identity-only snapshot distinguishes
already-existing messages from later admissions. Historical usage is not
guessed from the sender's current owner or host timestamps. A later ordinary
message without a valid admission is held for investigation, even if its host
timestamp is backdated; new sends stop and the budget view reports incomplete
accounting. Missing or corrupt admission evidence also prevents an exact retry
from presenting newer delivery as verified. An operator reconstruction/repair
workflow for these message-accounting gaps is not implemented yet.

For a future deployment, stop and drain older message writers before upgrading
and starting the new runtime. Mixed versions can append unaccounted messages
after the enforcement snapshot and correctly hold further sends. Do not delete
the snapshot or admissions to clear a hold. The reported counts cover recorded
admissions, not reconstructed pre-enforcement usage.

These are resource controls, not disclosure, execution, payment or legal-release
approval. Broader tool budgets, published delegation-policy enforcement, the
budget-management UI, operational procedures and full runtime acceptance remain
open under tasks 3.6, 3.8, 6.7 and 7.7. Personal-task stops and explicit resume
are described below; this does not complete broader runtime budget acceptance.

## Persistent message-budget waits

A personal send rejected for insufficient daily capacity rolls back its message,
task/mandate charges and other application writes. A separate transaction locks
the original task ancestry and sender, rechecks current capacity, and records a
conditional task stop. Changed task revisions, fencing tokens, ownership or
bindings cannot be overwritten by an older failed attempt. If the owner has
already raised the limit, or the UTC day has changed, the obsolete capacity
failure does not create a new wait.

The affected task and executable descendants enter `waiting_for_user` with a
`budget_wait_id`, their original states and a bounded reason. A hash-bound
`TaskBudgetWait` records the actual stop, checked capacity and hashes of the
original task bindings, without duplicating private goals. The marker is checked
by task validation, worker lease/claim SQL,
model admission and guarded application commits; an ordinary pre-existing
`waiting_for_user` state is not silently reclassified. Jobs are held and old
worker tokens are fenced. Independently paused branches stay paused, late peer
replies are held, and in-flight dispatch stays marked for reconciliation.
Already admitted model usage remains accounted even if its output is withheld.

Owners can discover their tasks with
`GET /v1/agent-tasks?mandate_id={id}&limit=25&after_id={cursor}`, inspect
`GET /v1/agent-tasks/{id}`, and explicitly request
`POST /v1/agent-tasks/{id}/resume`. Lists are bounded, owner-filtered and private;
another owner's mandate filter reveals no tasks. Raising an owner limit alone
does not resume stopped work. Resume verifies the wait evidence, original task
bindings, current owner/agent, mandate permission, lifetime and current UTC-day
capacity. Continued exhaustion returns `429 message_budget`. A final conditional
database guard must succeed before a hash-bound `TaskBudgetResume` is recorded
and the marker is cleared. No task allowance or usage counter is reset, and no
new model, payment, disclosure or legal authority is granted.

Resume restores the prior task state and already accepted paused work, keeps
cancelled/expired branches stopped and leaves uncertain delivery unresolved.
It does not send the rejected HTTP request automatically; that unsent command
must be retried after resume. Cancellation remains available without capacity
or an active mandate and retains historical stop evidence. Failed stop effects
roll back the stop receipt and task changes while retaining restrictive quota
clamps. Migration `06efc72a51bd` invents no historical stops or resumes and refuses
to discard recorded wait/resume evidence on downgrade. The task-management UI,
general action recovery and published delegation-policy integration remain open.
Older API/worker revisions must be drained before enabling the new runtime;
they cannot be assumed to understand this new wait marker.

## Operator usage reconciliation

Operators configured in `OPERATOR_SUBJECTS` can inspect unresolved resource
accounting through `GET /v1/operator/model-usage` and
`GET /v1/operator/model-usage/{call_id}`. The list is bounded and paginated with
`limit` and `after_id`. The detail includes a receipt snapshot hash and current
worker lease state. These endpoints exclude prompts, model answers and private
document/conversation content; operator authority does not grant client-content
browsing. Non-operators receive 404.

`POST /v1/operator/model-usage/{call_id}/resolve` requires the current
`expected_snapshot`, an `evidence_reference` identifying a restricted operational
evidence record, its `evidence_sha256`, and one explicit outcome:

| Outcome | Accounting decision |
| --- | --- |
| `reported_usage` | Attest to final input/output token counts supported by the referenced evidence, using the receipt's original approved rates. Both integer counts are required. |
| `no_execution` | Attest that the referenced evidence establishes the request did not execute; release only that call's reservation. A timeout alone is insufficient evidence. |
| `retain_ceiling` | Conservatively account the full reserved token/cost ceiling when final usage cannot be established. This is not a claim about actual provider usage. |

Evidence is reviewed by the operator outside this endpoint. The application
records an **operator attestation**, not automated provider verification, a
provider invoice or a customer payment. Evidence references are opaque locators;
the API never fetches a submitted URL. Do not put raw logs, credentials or client
content in the reference. Credentialed provider usage/receipt verification and
the production operating procedures remain tasks 10.11 and 9.4.

The workflow refuses a changed snapshot, a live worker lease, missing original
allocation links, inconsistent reservation counters or a decision contradicting
known provider usage. It settles the original task ancestry, owner scopes and
UTC admission day under locks. It records the authenticated operator, snapshot,
evidence identity/hash and exact accounting decision. An exact retry by that
operator returns the same record; changing a completed decision is refused.

Reconciliation never caches an answer, approves a review, restarts a task or
grants delivery authority. A still-pending job is fenced and failed when its
uncertainty is closed. Paused, cancelled and expired tasks retain their controls.
Late results cannot be released through the reconciled call. Late usage is
recorded in a deduplicated metadata journal at
`GET /v1/operator/model-usage/{call_id}/observations`, with the same pagination.
Extra observed usage is charged once against the original allocation; lower
reports do not refund an attestation. Unknown late usage retains at least the
original reservation ceiling. An overrun expires the task tree.

`GET /v1/operator/model-usage/{call_id}/allocation` inspects a previously
unallocated receipt's metadata, worker state, existing links and a separate
allocation snapshot. `POST` to that path requires its `expected_snapshot`,
`evidence_reference` and `evidence_sha256`. For a professional call it also
requires an explicitly attested `historical_professional_scope`, in the form
`user:<id>` or `organisation:<id>`. The operator must establish that historical
accountability from the referenced evidence. Current professional ownership is
not inferred as the earlier owner. Private calls accept no professional scope;
the recorded owner request supplies their accountability.

Reconstruction only accepts previously unallocated receipts with no scope hash,
links or recorded binding error. It preserves the original UTC admission day,
adds the known accounted amounts or full outstanding reservation to every
required shared scope, and retains narrower existing quota caps. It does not
decrease counters or change task allowances. A live worker, changed snapshot,
inconsistent amounts or damaged allocation is refused. The transaction records
the operator, evidence, scope IDs/hash and exact charges atomically; concurrent
identical retries return one immutable record without charging twice. An overrun
stops the task tree. Pending work is fenced and failed, so binding repair cannot
release a cached answer or restart work. A separate, evidence-bound usage
resolution is still required to close unknown execution. Upgrades invent no
historical attestations, and downgrades refuse to discard recorded repairs.

`POST /v1/operator/model-usage/{call_id}/repair-preview` accepts an
`original_scopes` list. The scopes must include the recorded task owner and
platform, match the receipt's saved scope hash on its original UTC admission day,
and resolve to existing allowance rows. Existing links must be a subset of those
proven original links. No current professional owner is substituted. The preview
is read-only and returns a snapshot hash, existing/proposed balances and metadata
fingerprints of the supporting receipts; it excludes model answers and prompts.

`POST /v1/operator/model-usage/{call_id}/repair` requires those scopes, the exact
`expected_snapshot`, a stable `client_operation_id`, and the restricted evidence
reference/fingerprint. Under task, job, receipt and quota locks it restores
missing proven links and raises task/shared balances to at least their saved
ledger totals. Streaming reads include other calls and task descendants, so
repairing one call cannot erase another call's reservation. Higher balances are
preserved, and quota/task limits stay unchanged. Ordinary usage resolution also
checks those ledger balances before releasing capacity.

An unresolved repaired call retains a `disputed` allocation hold until a separate
evidence-bound usage resolution. A known overrun stops the task tree; pause and
cancellation remain effective. Pending jobs are fenced and failed without an
answer release. Each repair stores exact before/after metadata and hashes in the
same transaction. Exact retries return one immutable receipt; new damage needs
a fresh preview and operation. `GET /v1/operator/model-usage/{call_id}/repairs`
provides bounded history with `limit`/`after_id`. The migration invents no repairs
and refuses to discard recorded evidence on downgrade.

Conflicting late evidence sets `usage_disputed` and blocks fresh paid generation
pending operational investigation, including across UTC day boundaries.

`GET /v1/operator/model-usage/{call_id}/dispute` provides a read-only review
snapshot with the original decision, observation count/fingerprint, previous
follow-up and current task/shared balances. `POST` to that path requires the
exact `expected_snapshot`, a stable `client_operation_id`, restricted evidence
reference/fingerprint and either `reported_usage` with both token counts or
`retain_ceiling` without counts. These are operator attestations to externally
reviewed evidence, not automated provider/invoice verification. Evidence URLs
are never fetched by the application.

A review appends a versioned decision and preserves the original resolution and
every late-usage observation. It retains at least all previously accounted
tokens/cost; a lower report cannot refund them. A conservative closure retains
at least the original ceiling and does not assert actual usage. Extra reviewed
usage is charged to the original task/scopes/day, with their original rates.
The transaction refuses stale snapshots, live workers, missing allocation proof
or under-backed ledger balances. Known overruns expire the task tree, owner
pause/cancellation remain effective, and pending jobs cannot restart or release
an answer.

An identical retry returns the same decision without another charge. The POST
response separately reports current usage/allocation state, so an old retry
cannot conceal a newly reopened hold. Accepted duplicate reports do not reopen
the reviewed dispute or charge again, including an acknowledged overrun. New
contradictory reports or usage beyond reviewed coverage reopen the hold and
retain additional usage. A corrupt decision cannot discard a new paid report;
the charge is retained and the allocation returns to dispute. A follow-up also
prevents an old `no_execution` decision from permitting another attempt at the
same paid call. No decision grants model, disclosure or legal-release authority.

`GET /v1/operator/model-usage/{call_id}/dispute-history` pages immutable follow-ups
by `after_revision` and `limit`. Upgrades invent no reviews and leave existing
disputes open; downgrade refuses to discard recorded follow-ups.

Unprovable hashes, missing original allowance rows, unexpected extra links,
inconsistent supporting receipts, downward counter corrections and corrupt
review records still require investigation. These paths
cannot clear such gaps by assertion. Task 3.6 remains in progress; broader
dispatch/budget acceptance and production operating evidence remain open.

Latest local verification on 6 November 2026: all 892 backend tests pass.
The 29 new cases cover private SDK guards and controlled worker stops. Ruff
and strict mypy (128 application files) pass. The Linux runtime image passes
packaging, installed-SDK privacy restrictions/unsafe-callback refusal, API/worker
startup and authentication, private cache headers, bounded events and
unconfigured-production refusal. Specification 0.6.2 checks pass and all 11
protected Kiro evidence hashes remain unchanged.

The focused 96-test run includes the installed SDK's synthetic success/failure
pipeline, callback/cache/breadcrumb refusal, per-attempt and concurrent-call
restrictions, real local PostgreSQL error handling and both durable failure
paths. A regression exposed the private conversation handler retrying a privacy
configuration error; it now records the controlled failed step. Professional
tasks wait for user action and private tasks fail, without a new model call or
repeated processing of the completed failed job. Existing usage/uncertain
reservations remain retained.

The source snapshot stayed unchanged during the full run. Exact image ID,
source/test-log hashes and remaining gates are recorded in
`evidence/local-verification-2026-11-06-provider-privacy.json`. Local logs are
`/private/tmp/recourse-provider-privacy-full-suite.log` and
`/private/tmp/recourse-provider-privacy-image-check.log`. There are two dependency
warnings: the existing LangChain serializer warning and the SDK's Pydantic
ReadOnly TypedDict warning. Neither is a failing check.

No schema or frontend source changed; migration head remains `06efc72a51bd`.
Changes are uncommitted, deployment targets are deferred and authenticated corpus
access still needs the owner-selected connection. These local results do not
verify cloud/provider access, managed logs, legal quality, pilot or release
approval. All P0 requirements remain in the dependency plan.

Earlier local verification on 6 November 2026: all 863 backend tests pass,
including 12 operational-event regressions. Ruff and strict mypy (127
application files) pass. The final Linux image passes API/worker startup,
authentication rejection, private cache headers, disabled docs, bounded request
events, packaging and unconfigured-production refusal. The source snapshot,
exact image ID, test-log hashes and remaining gates are recorded in
`evidence/local-verification-2026-11-06.json`.

Operational regressions cover route-template redaction, unknown paths, matching
problem/header IDs, concurrent context isolation, safe unhandled failures,
interrupted streams, cancellation, non-HTTP passthrough, exception-class bounds
and dispatch recording/rollback failures. The targeted API/worker checks also
pass (71 tests). No schema or frontend source changed in this increment;
migration head remains `06efc72a51bd`. Specification 0.6.2 checks and all 11
protected Kiro evidence hashes pass unchanged. The only full-suite warning is
the existing LangChain serializer deprecation warning.

Logs are `/private/tmp/recourse-operational-events-full-suite.log` and
`/private/tmp/recourse-operational-events-image-check.log` on the development
machine. Changes are uncommitted. Deployment targets remain deferred, and
authenticated corpus access still needs the owner-selected downstream
connection. Neither these results nor the public metadata probe establish
live deployment, legal quality, pilot completion or release approval.

Earlier local verification on 5 November 2026: the full backend run passes 850
tests. This includes 13 runtime-budget regressions and the initial 16 read-only
contract-checker cases. A subsequent problem-JSON compatibility fix in the
standalone verifier passes all 17 verifier cases separately; application source
was unchanged after the full run. Ruff (application, tests and verifier) and
strict mypy (126 application files) pass. The rebuilt Linux image passes its
package, API/worker startup, authentication and unconfigured-production checks.
No database schema changed in this increment; migration head remains
`06efc72a51bd`, whose isolated upgrade/downgrade/re-upgrade and ORM drift checks
are recorded below. Frontend source was unchanged in this increment.

The new runtime cases cover held model capacity without repeated provider calls,
bounded UTC-boundary retries, token exhaustion before counting, zero priced
allowance, exhausted delegation depth, recipient cycles, affected-subtree stops
and narrowed mandate message permissions before charging. The real deployed
Open Alvary public schema/quota metadata and unauthenticated rejection are
recorded above and in the portable evidence file. Authenticated corpus access,
source rights/currentness, legal quality and release approval remain unverified.
The dependency audit also corrects checklist acceptance without removing any P0
scope or local implementation evidence. Specification 0.6.2 checks and all 11
protected Kiro hashes pass unchanged.

Local logs are `/private/tmp/recourse-runtime-contract-full-suite.log`,
`/private/tmp/recourse-alvary-contract-check-final.log` and
`/private/tmp/recourse-runtime-contract-image-check.log`. These results establish
local implementation behaviour only; deployment targets remain deferred and the
owner-selected corpus-read credential is still needed for authenticated checks.

Earlier local verification on 5 November 2026: 821 backend tests pass, including
19 new budget-wait and migration regressions. Ruff and strict mypy (126
application files) pass. The isolated migration upgrade/downgrade/re-upgrade
through `06efc72a51bd` has no ORM drift, and the final Linux image passes its
API/worker startup, authentication, package-content and production-refusal checks.
The 0.6.2 specification checks pass, and all 11 protected Kiro evidence hashes
remain unchanged. Frontend source was unchanged in this increment.

New coverage verifies fresh-session waits and explicit resume, unchanged grants
and counts, cascading stops without replacing independent owner pauses, fenced
jobs and held late replies, uncertain dispatch, retained usage from a model
finishing after the stop, permission revocation, cancellation, corrupt wait/task
bindings, stale failure observations, increased capacity before stop, atomic
failure handling, failed SQL guards, live database owner/day/lifetime checks,
private owner-filtered task discovery and authenticated resume. Upgrade creates
no historical stop/resume authority; downgrade cannot discard recorded evidence.
Wait receipts keep task-binding hashes instead of duplicating private goals.
Evidence logs are `/private/tmp/recourse-budget-wait-verified-suite.log`,
`/private/tmp/recourse-budget-wait-migration-drift.log` and
`/private/tmp/recourse-budget-wait-image-check-verified.log` on the development
machine. These prove local implementation behaviour, not live deployment,
provider access, legal quality, pilot completion or release approval. Task 3.6
remains in progress: broader tool/resource budgets, policy integration,
operational acceptance and task-management UI remain unfinished.

Earlier local verification on 5 November 2026: 802 backend tests pass, including
35 new sender-message budget and migration regressions. Ruff and strict mypy
(124 application files) pass. Isolated migration upgrade/downgrade/re-upgrade
through `f5deb61940ac` reports no ORM drift. The rebuilt Linux image passes
non-root and package-content checks, API/worker startup, authentication rejection,
private cache headers, disabled docs and unconfigured-production refusal.
Specification checks pass for 0.6.2, and all 11 protected Kiro evidence hashes
are unchanged. Frontend source was not changed in this increment; its earlier
21-test/typecheck/build evidence is recorded below.

The new regressions cover sender-owned quotas across matters and professional
agents, concurrent last-slot admission, exact retries, owner instruction history,
organisation permission revocation, platform cap reductions, atomic rollback,
first/final sender guards, backdated unaccounted messages, missing/corrupt receipts,
automatic professional-worker waits, pending human reviews, retained human
takeover, canonical cancellation and private authenticated APIs. A full-suite
failure exposed an older test reusing expired ORM objects after a rejected send;
the test now preserves request values across rollback without weakening either
authority assertion. The subsequent full run passes all 802 tests. Evidence logs
are `/private/tmp/recourse-message-budgets-verified-suite.log`,
`/private/tmp/recourse-message-budgets-migration-drift.log` and
`/private/tmp/recourse-message-budgets-image-check.log` on the development machine.
These are local implementation checks, not live deployment, legal-quality,
pilot or release evidence. That run predated the personal sender wait/resume
controls described above.

Earlier local verification on 5 November 2026: 767 backend tests, 21 frontend tests,
Ruff, strict mypy (119 application files), frontend type checking, the
unconfigured-auth build and the full UI build using CI's test-only Clerk
placeholder pass. Migration
upgrade/downgrade/re-upgrade in an isolated test schema through migration
`e4cda50839fb` reports no model drift, and both
specification checks pass for 0.6.2. The rebuilt Linux image passes API/worker
startup, authentication rejection, cache-header and prerelease refusal checks.
This is local implementation evidence, not authenticated provider, deployment,
invoice, legal-quality, pilot or release evidence.

That run adds 23 call-limit and migration regressions plus one frontend
consent regression. They verify hash-bound limits, exact task grants, stale and
legacy preview refusal, child bounds, unknown legacy grants under server
guardrails, zero task/daily limits before counting, automatic task stops,
cached result reuse without another admission, sibling/organization sharing,
concurrent platform admissions, owner changes during counting, unchanged task
grants after owner increases, frozen daily ceilings, non-refundable admission
counts after `no_execution`, preserved v1 hashes/retries and migration safety.
Expanded HTTP tests verify preview/task propagation, strict inputs and the exact
server-bound question. Frontend consent refuses a missing count limit while
preserving explicit zero. Evidence logs are
`/private/tmp/recourse-call-limits-full-suite.log`,
`/private/tmp/recourse-call-limits-migration-drift.log` and
`/private/tmp/recourse-call-limits-image-check.log` on the development machine.
These checks use synthetic model usage and do not prove provider access,
deployment, legal quality or release readiness. At that point, message/tool aggregates,
published-policy integration and broader runtime acceptance remain open.

The earlier backend run added 47 conditional-admission and migration regressions.
They cover first/final guard rejection after task/job fencing or revision
changes, lease/lifetime/rate/day boundaries, unchanged workflow revision and
lease, complete rollback, unrelated application edits, exact admission identity,
missing or consistently rehashed corrupt evidence, owner-policy binding integrity,
private output and professional review withholding, retained known/unknown usage,
and fresh-session reuse with positive and negative rate-expiry offsets. The
cross-day accounting test uses a coherent prior-day ledger fixture with the
real database clock, rather than a Python-only clock override. Migrations
preserve historical calls without inventing admission authority and refuse to
discard recorded proof. Evidence logs are
`/private/tmp/recourse-model-admission-verified-suite.log`,
`/private/tmp/recourse-model-admission-migration-drift.log` and
`/private/tmp/recourse-model-admission-image-check-final.log` on the development
machine. These are local synthetic execution tests, not live provider or
legal-quality evidence. Broader aggregate budgets, operational procedures and
general dispatch/policy integration remain open.

The earlier backend run added 30 owner-budget and migration regressions. They
cover UTC aggregate views, exact and concurrent writes, competing revisions,
first-policy and existing-policy admission races, organization permissions and
revocation, cross-matter and cross-agent limits, unchanged task grants and
frozen platform ceilings, cost-limited output, outstanding reservations,
already-accounted result reuse, pre-count refusal, policy changes during
counting, automatic budget waits, corrupt evidence, rollback and API privacy.
Migration tests verify that upgrades invent no owner approvals and downgrades
cannot discard instructions or admission references. Evidence logs are
`/private/tmp/recourse-owner-budget-full-suite.log`,
`/private/tmp/recourse-owner-budget-migration-drift.log` and
`/private/tmp/recourse-owner-budget-image-check.log` on the development machine;
these are local checks with synthetic model usage, not live spend verification.

The earlier backend run added 27 dispute-follow-up and migration regressions.
They cover original-decision/observation preservation, accepted duplicate
reports, reviewed overruns, newly reopened conflicts, conservative unknown-usage
closure, lower reports without refunds, source/decision integrity, operator-only
metadata access, atomic rollback, owner controls and exact/concurrent retries.
The API regression verifies that retrying an earlier decision reports the
current reopened hold, and a fault-injected old queue wake cannot reuse an
overturned `no_execution` retry permission. Migrations preserve existing disputes
and refuse to discard recorded follow-ups and their original-decision references.
These are synthetic accounting tests, not actual provider adjudication or invoice
evidence.

The earlier 31 accounting-repair and migration regressions cover
read-only previews, exact original-scope proof, streaming ledger
balances, preserved higher counters, multi-call reservation backing, held
uncertainty, pause/cancellation, exact/concurrent retries, new-damage history,
rollback, operator-only access and metadata privacy. The overrun regression
also verifies that balance updates are flushed before expiry reloads task rows;
all writes still roll back together if the repair transaction fails. A consistently
rehashed execution claim is not accepted as a repair receipt. Ordinary usage
resolution cannot free another call's under-backed reservation.

The earlier 33 historical allocation and migration regressions cover
operator-only metadata access, explicit historical accountability,
original-day charges, unchanged task budgets, narrower shared caps, exact and
concurrent retries, settlement races, separate usage resolution, cancellation,
overrun stops and full transaction rollback. No historical operator evidence or
production financial decision is asserted by these synthetic tests.

The earlier 26 extraction-checkpoint and migration regressions cover
staged-write rollback, post-commit projection failure, fresh-session
continuation with or without projection repair, structured retries, legacy paid
receipt reuse, corrupt artifacts/authority/model provenance, pause/resume,
cancellation, changed context and uncertain response outcomes. Existing final
response-ledger tests now verify both application stages. Frontend checks above
remain the earlier verification of the unchanged frontend; no new frontend
execution is claimed for this backend-only change. All eleven protected Kiro
usage/disclosure/steering/plan evidence hashes remain unchanged. Task 3.8 stays
in progress; this private continuation does not complete general orchestration
or external dispatch.

The LangGraph import emits one upstream pending-deprecation warning about an
unused default cache serializer. This workflow configures neither a graph cache
nor a checkpointer; the warning has not been suppressed.

One focused pre-review HTTP run returned an unexpected 401 after earlier calls
with the same signed test token succeeded. Its original assertion did not retain
the problem body, and a focused rerun passed. The assertion now captures that
body for diagnosis; the cause remains unverified. Authentication behaviour was
not weakened to obtain a passing run. Live Clerk smoke tests remain task 10.11.

The runtime audit also corrected checklist tasks 6.6 and 6.7 from complete to
in progress. Published configurations currently provide versioned action modes
and a basic release gate. Immutable delegation/workflow proposals are implemented
as described below. Operative policy publication, enforcement of source/fact
conditions and owner-approved aggregate limits, and persistent authority receipts
for protected operations still need implementation and acceptance evidence. The
existing configuration and gate tests do not prove those broader requirements
are complete.

## Delegation and workflow proposals

`POST /v1/agents/configs/{config_id}/delegation` saves an immutable structured
proposal for a draft configuration. The request contains `expected_revision`,
an `operation_id`, a `workflow` and a `policy`. The contract is defined in
`app/services/delegation_contract.py`; its OpenAPI schema lists every required
field. No model call or external action occurs when saving it.

The policy records scope, versioned category/playbook/source references, stable
action rules and four action modes, tools and recipient constraints, required
facts/checks, disclosure fields/data classes, review routing, effective/review/
expiry times and explicit operational limits. Those limits include active tasks,
per-task and daily aggregate messages, model calls, tokens, tools and USD nanos,
lifetime, hops, retries, follow-up delays, quiet hours and mandatory stops.
The workflow records goals, completion criteria, entry, steps, rule references
and transitions. Identifiers must resolve within the proposal, all steps must be
reachable and able to complete, and rules cannot overlap by request type.

Limits have no inferred owner-approved defaults. Private data requires client
authority; required facts cannot sit outside the permitted field set. Scope must
fit the professional's profile and configuration. A named reviewer must hold
current review permission. An omitted reviewer/retention reference and unverified
requirement provenance remain explicit pending choices. Saving source references
does not verify rights, currentness, category activation or legal coverage.

Owners of individual agents can save their drafts. Firm editors need current
`edit` permission in the active owning organisation; `publish` alone allows
inspection but not editing, and membership alone grants neither. The server
binds owner, actor, agent, configuration identity/base hash and revision. The
client cannot supply owner or approval metadata. Profile/configuration locks
serialize revision allocation and publication. Reusing an operation with changed
content is a conflict; an exact retry returns the existing immutable version.

`GET /v1/agents/configs/{config_id}/delegation` returns the selected proposal;
`?version=N` inspects a prior revision. Responses include policy/workflow hashes,
selection/binding validity, unverified rules and pending checks. A new revision
preserves history and invalidates earlier configuration simulation coverage.
Changed configuration content makes old bindings stale; failed snapshot integrity
checks are refused. Editing a published configuration requires a new version.

Directly saved snapshots remain **unconfirmed draft proposals**, with
`runtime_enforced: false`. They cannot activate tools, grant client consent,
establish professional authority or alter running tasks. Only the builder's
confirmed requirements, independent component coverage and exact professional
publication path can activate a supported policy. The inspection endpoint reports
`runtime_enforced: true` for a published policy with matching runtime/simulation
bindings, or a hold reason if its dependencies changed. This reports policy
enforcement, not legal coverage or permission for every action. The earlier
action-mode simulation cannot satisfy those gates. Legacy configurations remain
preserved without fabricating a policy or approval. The broader task 6.6 retains
its separate source, document, screening and live acceptance requirements.

### Professional builder and firm onboarding (7 November 2026)

The professional console provides a persistent configuration conversation for
individual lawyers and firm-owned agents. Owners describe approved services,
intake questions and availability, choose response modes, and confirm review
keywords. Each answer first creates a visible proposal. Confirmation records the
actor and source revision; it does not publish. An action-free simulation creates
a new configuration version, and publication is a separate explicit action bound
to the tested draft hash and revision. Reloading resumes the saved conversation.
Revising a published agent leaves the live version unchanged until publication.

Firm onboarding creates an organisation and a distinct firm agent. Its founder
receives draft, publication and team-management permissions; response review is a
separate explicit grant. Team managers can add existing Recourse users by their
member ID, change exact permissions, or deactivate members. Colleagues sign in
first and share their member ID directly; no invitation email is sent. Optimistic
membership revisions reject stale changes, and the last active team manager
cannot be removed. Configuration permission does not grant client-matter access.
Editors can draft and simulate, publishers can inspect and publish, and reviewers
remain subject to the existing matter and response-access checks. Firm
publication requires at least one active member with response-review permission.
Professional verification still requires an operator; no sample evidence or
self-verification is created during onboarding.

Endpoints:

- `GET/POST /v1/professional/firms`
- `GET /v1/professional/firms/{organisation_id}/members`
- `PUT /v1/professional/firms/{organisation_id}/members/{user_id}`
- `GET/POST /v1/professional/profiles/{profile_id}/builder`

The same builder now accepts free-form workflow descriptions through a private,
budgeted AI generation task. Before each request, the owner approves a token,
model-call and dollar allowance. Private structured proposals have a separate
4,096-token response ceiling; the approved total-token and cost allowances still
bound every call. Other chat response ceilings are unchanged. Exact provider
counting, platform/owner daily
limits, settled usage receipts, leases and fenced commits apply. A proposal cannot
publish, contact a client or change confirmed choices. An immediate generation ID
supports status, cancellation and reload; committed jobs can be recovered if a
wake is lost. No client matter or private learner/client memory is included in the
builder prompt. The current practice configuration and authorised reviewer roster
are scoped to the selected profile.

A proposal shows before/after configuration, workflow steps, action modes,
reviewers, permitted fields, resource ceilings, dates, and exact owner quotes.
Explicit confirmation stores requirements and their source. Unsupported,
unresolved or stale requirements remain visible and block simulation/publication;
withdrawing one is a separate recorded owner action. Guided field controls remain
available. Nullable unused policy fields do not create a delegation policy.

Confirmed supported components compile into immutable policy and workflow
versions. Server-authored, action-free simulations map each requirement to positive
and boundary assertions, including scopes, private fields, expiry, workflow
transitions, resource limits and reviewer deadlines. Publication binds the exact
configuration, policy, workflow, requirement state, code dependencies and model
routes. A changed dependency requires fresh simulation and publication. These are
component and release-gate checks, not an independent legal-quality evaluation.

Advanced runtime enforcement intersects the task's original delegation ceiling
with current restrictions; a later policy cannot expand an existing task. Checks
run before paid work and before delivery. They cover active-task capacity,
per-task and UTC-day message/model/token/tool/cost limits, lifetime, hop/retry
bounds, required/permitted/excluded fact fields, recipients and workflow cursor.
Tool accounting includes catalogue context reads, opened reviews and sent replies.
Structured consented facts are used instead of an unscoped handoff summary.
Assigned review uses current permissions, an authorised backup when the primary
is unavailable, an exact artifact and a deadline. Timeout never approves a reply.
`prepare_only` cannot be turned into transmission through response approval.

Nonterminal workflows can schedule explicitly approved bounded follow-ups using
the fixed `request_open_v1` enquiry template. The worker reconciliation sweep
queues due reminders and review timeouts. Reminders make no model call, respect
IANA quiet hours (including overnight/DST boundaries), recheck client authority,
stop after a new client reply/cancellation or changed restrictions, consume message
budgets and commit once under the task/job fences. They cannot add tools, advance
a workflow without a new authorised request, or rearm an unlimited sequence.

Additional endpoints:

- `POST /v1/professional/profiles/{profile_id}/builder/generations`
- `GET /v1/professional/profiles/{profile_id}/builder/generations/{generation_id}`
- `POST /v1/professional/profiles/{profile_id}/builder/generations/{generation_id}/cancel`

Supported runtime components are catalogue replies, preparation of intake and
consultation information, and exact professional review. A graph may branch or
loop only through fresh authorised inbound requests and the same resource/lifetime
ceilings. Signing, filing, payments, accepting representation and clearing conflicts
remain prohibited. Calendar/external integrations, arbitrary tools and unactivated
source/category/playbook adapters remain unavailable; requesting them cannot
silently create authority. Professional identity verification, live corpus rights,
legal coverage and platform release gates remain separate requirements. This does
not complete the broader document 09/11 private-document, screening, source or live
pilot work. Intake-operation permission remains reserved.


Validation for this extension is recorded in
[`evidence/local-workflow-generation-checks-2026-11-07.json`](evidence/local-workflow-generation-checks-2026-11-07.json):
241 final affected backend cases, 27 supplemental policy/inspection cases, 40 UI
cases, production frontend build, strict typing, lint, schema round-trip/drift and
specification integrity checks pass. The real local Gemini run generated a full
structured workflow, which was explicitly confirmed and simulated. A deliberately
insufficient allowance stopped before inference. Synthetic profiles remain
unverified and unpublished. The evidence distinguishes the initial full-suite
diagnostic from the final passing affected runs and preserves the 11 protected
Kiro evidence hashes.
