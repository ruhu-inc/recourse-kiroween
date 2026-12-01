# Cloud Run deployment guide (tasks 1.4 and 1.5)

**Status (2026-12-01): staging deployed; live readiness partly verified.**
The owner selected GCP project `recourse-513902` (display name `recourse`),
region `europe-west1`, application domain `getrecourse.tech` (moved from
`recourse.alvary.ai` on 2026-11-24), GitHub remote
`https://github.com/ruhu-inc/recourse.git`, and local AWS profile `recourse`
(account `008582146518`, `eu-north-1`).
See [documents-setup.md](documents-setup.md) for provisioned resource inventory
(initial staging rollout on 2026-11-10 and 2026-11-11) and
`backend/evidence/gate-*-2026-11-20.json` / `gate-4.2-open-alvary-adapter-2026-11-25.json`
for dated gate records:

- **Deployed & verified**: `recourse-api` (`recourse-api-00003-l82`), private
  `recourse-worker` with ClamAV 1.4 sidecar (`recourse-worker-00003-84t`), Cloud SQL
  `recourse-pg` and migration job `recourse-migrate` (`recourse-migrate-gzksw`),
  Cloud Tasks queue `recourse-jobs`, Cloud Scheduler `recourse-reconcile`
  (`POST /tasks/reconcile` returning `200` every minute), private GCS bucket
  `gs://recourse-private-documents-recourse-513902`, and Firebase Hosting
  (`sites/recourse-513902/releases/1795210411815000`). Live `/readyz` (`200`,
  since moved to `/health` and `/ready` in `8a43823`), `/v1/coverage` (`200`),
  `/v1/my-agent` (`401` unauthenticated), `/docs` (`404`), private worker refusal
  (`404`), Vertex AI `gemini-3.8-flash` on `global` (`200`; currently configured
  for primary, bulk and fallback roles while Bedrock is blocked), Clerk JWKS
  (`200`), Open Alvary authenticated contract check (`gate-4.1-open-alvary-2026-11-20.json`),
  and Open Alvary read-only live adapter check across `ng` and `rw`
  (`gate-4.2-open-alvary-adapter-2026-11-25.json`) are recorded in `backend/evidence/`.
- **Still open / blocked**: AWS Bedrock Anthropic models in `eu-north-1`
  (`008582146518`) remain blocked by an account-level `0.0` quota hold
  (`PermissionDeniedError` / `RateLimitError`, `gate-5.1-bedrock-eu-north-1-2026-11-20.json`);
  the move to `getrecourse.tech` needs its Firebase Hosting, Clerk and Google
  sign-in records (see "Application domain" below); signed-in Clerk browser
  session, end-to-end Cloud Tasks wake/restart recovery, live ClamAV upload/EICAR
  scan check, SES production access, and `RM1`/`RM2` pilot/corpus approvals
  remain open.
Do not use the active CLI project as an implicit deployment target.

The stack is fixed by D20, D24, D30, D35 and D37 in
`docs/06-research-and-decisions.md`. All GCP resources are in `europe-west1`.
AWS Bedrock and SES use `eu-north-1` (Stockholm), superseding the earlier
US-region default under D37. The commands below use shell
variables, with the owner-selected project passed explicitly:

```sh
export PROJECT=recourse-513902
export REGION=europe-west1
export AWS_PROFILE=recourse
export AWS_REGION=eu-north-1
export QUEUE=recourse-jobs
export API_SA=recourse-api@$PROJECT.iam.gserviceaccount.com           # API runtime identity
export WORKER_SA=recourse-worker@$PROJECT.iam.gserviceaccount.com     # worker runtime identity
export TASKS_SA=recourse-tasks-invoker@$PROJECT.iam.gserviceaccount.com   # OIDC identity on Cloud Tasks wakes
export SCHED_SA=recourse-scheduler@$PROJECT.iam.gserviceaccount.com      # OIDC identity on reconcile calls
```

The local AWS profile assumes the existing Alvary development role through
`default`; it contains no copied access keys and is not a deployed service
identity. `alvary-dev` also defaults to Stockholm. Export `AWS_PROFILE` in the
process that runs the local app or CLI; the backend dotenv settings do not
configure the SDK's credential chain. Deployed runtime identity still needs
separate configuration. Changing a profile's region does not migrate resources.

The 2026-11-06 read-only check listed the configured Anthropic model IDs in
Stockholm, with `INFERENCE_PROFILE` support. This does not prove invocation
access or an EU-only inference route. Select and verify the actual inference
profile and destination regions before sending private data. SES reported
`ProductionAccessEnabled=false` and `SendingEnabled=true`; no mail was sent.

## 1. Services

| Service | Image entry point | Access | Scaling | Timeout |
| --- | --- | --- | --- | --- |
| `recourse-api` | `python -m app.server`, `RECOURSE_COMPONENT=api` | Public entry; application routes require Clerk (health routes are public) | `--min-instances=1` | 300 s |
| `recourse-worker` | `python -m app.server`, `RECOURSE_COMPONENT=worker` | **Private**: `--no-allow-unauthenticated` | `--min-instances=0` | `--timeout=300` |

Build from the repository root with
`docker build --platform linux/amd64 -t <reviewed-image-tag> backend`.
The multi-stage image installs `uv.lock` without development dependencies and
runs as UID 10001. Its allowlisted build context excludes `.env`, test files,
local cloud credentials and Git metadata. It does not run migrations on web
startup. Record the resolved image digest before any deployment; use that same
digest for API, worker and a separately invoked migration job.

Live legal research (`LIVE_LEGAL_CORPUS_ENABLED`) is on in both service files.
Open Alvary publishes only reviewed texts, so it needs only the
`open-alvary-api-key` secret. Images built before commit `9315db3` refuse to
start with it on: build and pin a new image with `build-release-image.sh`
before running `deploy-release.sh`.

```sh
gcloud run deploy recourse-api --region=$REGION --service-account=$API_SA \
  --min-instances=1 --timeout=300 --allow-unauthenticated --image=<image-digest> \
  --set-env-vars=RECOURSE_COMPONENT=api

gcloud run deploy recourse-worker --region=$REGION --service-account=$WORKER_SA \
  --min-instances=0 --timeout=300 --no-allow-unauthenticated --image=<image-digest> \
  --set-env-vars=RECOURSE_COMPONENT=worker
```

These are service-shape examples, not complete deployment commands. Supply
the environment, identities, IAM bindings and connectivity described below
before invoking them. Always pass the confirmed `--project` explicitly.

The worker has no unauthenticated path and no health route. Consider
`--ingress=internal` for it. Google lists Cloud Tasks and Cloud Scheduler
among sources treated as internal for services in the same project; confirm
this before relying on it.

### Environment (both services unless noted)

| Variable | Value |
| --- | --- |
| `ENVIRONMENT` | `staging` or `production`; set explicitly in every service file (the image default is `production`, and `development` is refused on Cloud Run) |
| `GCP_PROJECT_ID` | `$PROJECT` |
| `DATABASE_CONNECTION_MODE` | `cloud_sql_iam` (no fallback to `DATABASE_URL`) |
| `CLOUD_SQL_INSTANCE` | `$PROJECT:europe-west1:<instance>` |
| `CLOUD_SQL_DATABASE` | provisioned PostgreSQL database name |
| `CLOUD_SQL_IAM_USER` | runtime IAM DB username; service-account email without `.gserviceaccount.com` |
| `CLOUD_SQL_IP_TYPE` | `private`; requires VPC access to the instance, or explicitly selected `public` |
| `DATABASE_POOL_SIZE` / `DATABASE_MAX_OVERFLOW` | 5 / 5 initially; size against total API/worker instance concurrency and Cloud SQL limits |
| `VERTEX_LOCATION` / `AWS_REGION` | `global` (D39, Vertex model calls) / `eu-north-1` |
| `PRIMARY_MODEL`, `BULK_MODEL`, `FALLBACK_MODEL` | from the stack steering, unless 10.11 shows a different ID is required (see section 6) |
| `MODEL_BUDGET_RATES` | JSON ceiling table per model; current owner-approved rates expire `2027-02-08`. To renew: review provider pricing pages, update `MODEL_BUDGET_RATES` in both `api-service.yaml` and `worker-service.yaml` with `source`, review date, and `valid_until` at most 90 days out, run `python -m app.core.deployment --component api` and `--component worker`, and redeploy both services |
| `CLERK_JWKS_URL`, `CLERK_ISSUER`, `CLERK_AUTHORIZED_PARTIES` | API only |
| `WORKER_DISPATCH_MODE` | `cloud_tasks` |
| `CLOUD_TASKS_LOCATION` / `CLOUD_TASKS_QUEUE` | `europe-west1` / `$QUEUE` |
| `WORKER_SERVICE_URL` | the worker's `run.app` URL |
| `WORKER_OIDC_AUDIENCE` | the worker URL (or leave empty to default to it) |
| `WORKER_TASKS_SERVICE_ACCOUNT` | `$TASKS_SA` |
| `WORKER_INVOKER_SERVICE_ACCOUNTS` | worker only: `$TASKS_SA,$SCHED_SA` |
| `WORKER_TRUST_CLOUD_RUN_IAM` | worker only: `true`, valid only because the service is private with the invoker IAM check on |
| `TEST_AUTH_SECRET`, `WORKER_DEV_AUTH_SECRET` | **never set** in a deployment |

### Cloud SQL IAM connection and migrations

The API, worker and Alembic use the same connection factory. It uses the
Cloud SQL Python Connector with native `asyncpg`, automatic IAM auth and lazy
refresh in the running event loop. Pool cleanup precedes connector shutdown.
It does not accept a database password in IAM mode or silently try the local
URL if ADC, networking, IAM or database access fails. Configuration is checked
before use, including the selected project and `europe-west1` region.

Provision Cloud SQL with PostgreSQL IAM authentication enabled. Enable the
Cloud SQL Admin API and grant each connecting runtime identity
`roles/cloudsql.client` and `roles/cloudsql.instanceUser`, then create its IAM
database user and least-privilege SQL grants. IAM roles alone do not grant
table access. Private IP also needs VPC routing from each service and migration
job; the connector does not create that route. See the
[official connector documentation](https://github.com/GoogleCloudPlatform/cloud-sql-python-connector).

Apply migrations once, using the same image with command `alembic` and
arguments `upgrade head`, and a separately controlled migration identity with
the necessary DDL/extension privileges. Runtime API/worker identities should
not have migration privileges. Validate upgrade, readiness and a real query
under each runtime identity before serving users. Rolling compatibility,
backup/restore, private connectivity and permission denials still require
deployment evidence. Secrets for other providers come from Secret Manager,
not from build arguments, the image or this file.

## 2. Cloud Tasks queue

```sh
gcloud tasks queues create $QUEUE --location=$REGION \
  --max-attempts=10 --min-backoff=10s --max-backoff=300s --max-doublings=4
```

The application sets each task's dispatch deadline to 360 s
(`CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS`). Google caps HTTP-task deadlines at
30 minutes, and a longer Cloud Run timeout does not extend the deadline. The
task name is `job-<job_id>-<dispatch_seq>`, so a repeated dispatch of the same
wake returns `AlreadyExists`, which the app treats as already dispatched.
Retries are harmless because the worker claims each job under a fenced lease.
Jobs of one task run one at a time (requests sent to several professionals under
one permission share a task). A wake that arrives while a sibling job holds the
task lease is answered `409` with `result: task_busy`, so the queue delivers it
again with its normal backoff. That is expected ordering, not a failure, which
is why it is not a `429` or `503` (both also make Cloud Tasks slow the queue).
If the queue gives up, the reconcile sweep re-wakes the job.

## 3. Reconcile schedule (Cloud Scheduler)

```sh
gcloud scheduler jobs create http recourse-reconcile --location=$REGION \
  --schedule="* * * * *" --http-method=POST \
  --uri="<worker-url>/tasks/reconcile" \
  --headers=Content-Type=application/json --message-body='{}' \
  --oidc-service-account-email=$SCHED_SA --oidc-token-audience="<worker-url>"
```

Each call is bounded (`WORKER_RECONCILE_BATCH_LIMIT`, default 50). The sweep
returns 503 while dispatch is not configured, so a misconfiguration shows up
as a failing scheduler job and is not hidden.

## 4. IAM bindings (least privilege)

```sh
# Only the two invoker identities may call the private worker.
gcloud run services add-iam-policy-binding recourse-worker --region=$REGION \
  --member=serviceAccount:$TASKS_SA --role=roles/run.invoker
gcloud run services add-iam-policy-binding recourse-worker --region=$REGION \
  --member=serviceAccount:$SCHED_SA --role=roles/run.invoker

# The API (send path) and the worker (reconcile) enqueue wakes on this queue only.
for SA in $API_SA $WORKER_SA; do
  gcloud tasks queues add-iam-policy-binding $QUEUE --location=$REGION \
    --member=serviceAccount:$SA --role=roles/cloudtasks.enqueuer
  # Creating a task whose OIDC token is minted for TASKS_SA requires actAs on it.
  gcloud iam service-accounts add-iam-policy-binding $TASKS_SA \
    --member=serviceAccount:$SA --role=roles/iam.serviceAccountUser
done

# Cloud Scheduler creating OIDC tokens for SCHED_SA: grant the scheduler job's
# creator actAs on SCHED_SA. Check that the Cloud Tasks and Cloud Scheduler
# service agents hold their default service-agent roles (token creation).
```

No other principal should hold `roles/run.invoker` on the worker. The app
enforces the same allowlist independently through
`WORKER_INVOKER_SERVICE_ACCOUNTS`.

## 5. Firebase Hosting and configuration checks

The root `firebase.json` serves the actual Vite build and rewrites `/v1`,
`/health` and `/ready` to `recourse-api` in `europe-west1`. Other navigation
uses `index.html`. No worker URL is exposed through a Hosting rewrite. The
client's relative API URLs therefore stay same-origin, with Clerk bearer
authentication. The rewrites pin a Cloud Run revision to the Hosting release;
keep the service's revision and image digest in the deployment record.

Supply the actual Clerk publishable key when building `frontend`; the CI
placeholder compiles the UI but is not a deployable identity configuration.
The selected production instance uses `https://clerk.getrecourse.tech` as
issuer and its `/.well-known/jwks.json` endpoint for signature verification.
The local production build reads `VITE_CLERK_PUBLISHABLE_KEY` from the ignored
`frontend/.env.production.local`; this Vite app does not read the Next.js
`NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` variable. The API's local ignored dotenv
file permits `https://getrecourse.tech` (and `https://app.getrecourse.tech`, which
now only redirects) as authorised frontend origins.
These are public identity identifiers, not a server-side Clerk secret. Do not
use production credentials for localhost development; configure a separate
development-instance key and matching verifier settings for that environment.
Set `CLERK_AUTHORIZED_PARTIES` to the exact HTTPS Hosting/custom-domain origins
used by reviewers/users. Do not use wildcards or URL paths. Configure Clerk's
domain/redirect settings separately. Backend secrets never belong in Vite
environment variables. Run the prerelease checks in each service's intended
environment before deploying:

```sh
uv run python -m app.core.deployment --component api
uv run python -m app.core.deployment --component worker
```

The app factories also enforce these checks outside development. A pass is
configuration evidence only; it does not establish actual credentials, worker
privacy, model availability, source rights or release authority. Prerelease
corpus, handoff and autonomous flags must remain off.

After the actual app and identities pass the credentialed checks, publish
Hosting explicitly to the confirmed project with
`firebase deploy --project "$PROJECT" --only hosting` from the repository
root. No project alias is committed or inferred from the CLI's active project.
The local Hosting emulator has checked static navigation and cache behavior,
not the deployed Cloud Run rewrite or Clerk login.

Firebase Hosting has a
[60-second dynamic request limit](https://firebase.google.com/docs/hosting/cloud-run).
The inquiry endpoint now saves a request/job and returns `202`; extraction and
preparation run in the private worker. Verify admission latency, identity,
reopening, duplicate wakes, context changes and restart behavior on the actual
deployment before accepting the complete browser path. The worker's 300-second
Cloud Run request timeout does not extend Hosting's limit.

Private API responses, including permission-hiding 404s, use `no-store, private`
and docs/schema routes are disabled outside `development`. The frontend shell is not
stored; fingerprinted assets use immutable caching. See
[Firebase cache behavior](https://firebase.google.com/docs/hosting/manage-cache)
and [revision pinning](https://firebase.google.com/docs/hosting/full-config).
CI builds and exercises the local image with synthetic, action-free settings;
it never deploys, signs in, calls a model or supplies live credentials.

## Operational logging (deployed in staging; retention and alerts unverified)

The API and worker emit JSON request events with a generated `X-Request-ID`,
UTC timestamp/severity, component, method, matched route template, status,
duration and outcome. Worker/dispatch failures add bounded exception classes
and hashed record IDs. Headers, bodies, query strings, raw resource IDs and
exception messages are excluded from these events. Unknown routes are labelled
`unmatched`; inbound correlation headers are not trusted. Ordinary problem
responses carry the same ID as the request event.

This does not configure Cloud Logging. Before serving private matters, verify
managed request logs and third-party SDK output, apply least-privilege reader
access and approved retention/exclusions, and test alerts with synthetic
failures. Keep provider/SQL payload debugging off. General operational logs are
separate from restricted investigation traces and durable authority/review
receipts. Local checks cannot establish deployed log access, retention or
incident readiness.

The private provider refuses ambient LiteLLM callbacks, breadcrumbs, logger
functions, call rules, cold-storage hooks and shared response caches before
counting/generation. These cannot be enabled by changing `LOG_LEVEL`. Known
library payload-log namespaces are silenced; operators diagnose failures through
bounded application events and separately authorised restricted traces. SQL bind
parameters are hidden, but database-driver/server errors and native/external
instrumentation still require deployed verification. Do not add tracing agents
or SDK callback exporters without a reviewed private-data handling design.

## Application domain

The product is served at the root, as chat-first assistants usually are (the
home is the product and can be used before signing in):

| Host | Serves |
|---|---|
| `getrecourse.tech` | This app (Firebase Hosting site `recourse-513902`, with `/v1`, `/health`, `/ready` and `/@handle` rewritten to `recourse-api`). Marketing pages are added as static pages under paths on the same site (`/lawyers`, `/pricing`, `/privacy`, `/terms`, ...). |
| `www.getrecourse.tech`, `app.getrecourse.tech` | Redirect to `getrecourse.tech`. |
| `clerk.getrecourse.tech`, `accounts.getrecourse.tech`, `clkmail.` and two `_domainkey` records | Clerk production instance. |

The app moved from `recourse.alvary.ai` on 2026-11-24 (briefly at
`app.getrecourse.tech`, now a redirect). DNS for the domain is at Squarespace.
To set it up from scratch:

1. **Firebase Hosting.** On site `recourse-513902`, add custom domains
   `getrecourse.tech` (serving), and `www.getrecourse.tech` and
   `app.getrecourse.tech` (both redirecting to `getrecourse.tech`). Add the
   records Firebase lists in Squarespace (an `A` and a `hosting-site=` `TXT`
   record for the root; a `CNAME` for `www` and `app`).
2. **Clerk.** The production instance's domain is `getrecourse.tech` (same
   instance as before, so user IDs, including `OPERATOR_SUBJECTS`, are
   unchanged). Its `CNAME` records are listed in the dashboard. Set the home,
   after-sign-in and after-sign-up URLs to `https://getrecourse.tech`. The
   publishable key in `frontend/.env.production.local` encodes
   `clerk.getrecourse.tech`.
3. **Google sign-in.** The OAuth client used by Clerk has the redirect URI
   `https://clerk.getrecourse.tech/v1/oauth_callback`, and `getrecourse.tech` is
   an authorised domain on the consent screen.
4. **Deploy.** `CLERK_AUTHORIZED_PARTIES` in `api-service.yaml` lists
   `https://getrecourse.tech` and `https://app.getrecourse.tech`. Drop the
   second once nothing links to it. Run `deploy-release.sh`.

## Guest chat (prepared, off)

Visitors can chat before signing in once `GUEST_CHAT_ENABLED` is `"true"` in
both service files. The secret `guest-token-secret` (Secret Manager,
europe-west1, readable by the API and worker service accounts) signs guest
tokens. Unclaimed guest chats are erased by the reconcile sweep 24 hours after
they start. To switch it on:

1. Fill in every highlighted blank in `frontend/public/privacy-policy/index.html`
   and `frontend/public/terms-of-service/index.html`. `deploy-release.sh`
   refuses to release while any `<mark class="todo">` is left.
2. Release, then measure which X-Forwarded-For entry is the visitor. Turn on
   the diagnostic, send two requests (one through the site, one straight to the
   run.app address, each with a made-up first entry), read the log, and turn
   it off:

   ```sh
   gcloud run services update recourse-api --region=europe-west1 --update-env-vars=LOG_FORWARDED_SHAPE=true
   curl -s -X POST -H "X-Forwarded-For: 203.0.113.9" https://getrecourse.tech/v1/guest/sessions
   gcloud logging read 'jsonPayload.event="guest_session_forwarded_shape"' --freshness=10m
   gcloud run services update recourse-api --region=europe-west1 --remove-env-vars=LOG_FORWARDED_SHAPE
   ```

   The log shows each entry cut to its network. Count from the right to the
   entry that is your own network: that number is `TRUSTED_PROXY_HOPS`. If
   requests straight to run.app show a different count, restrict the API's
   ingress so visitors can only arrive through the site.
3. Set `TRUSTED_PROXY_HOPS` and `GUEST_CHAT_ENABLED: "true"` in both service
   files and release again.

## 6. Credentialed checks: task 10.11 evidence (PARTIALLY RUN — 2026-11-20/25)

Recorded so far in `backend/evidence/`:
- **Passed:** `gate-5.1-cloud-run-deploy-2026-11-20.json` (Cloud Run API/worker deploy, migrations, Hosting probes, private worker refusal), `gate-5.1-vertex-primary-2026-11-20.json` (Vertex AI `gemini-3.8-flash` on `global`), `gate-5.1-worker-reconcile-and-storage-2026-11-20.json` (Cloud Scheduler OIDC reconcile `200`, ClamAV sidecar started, Cloud Tasks queue `RUNNING`, private GCS bucket posture), `gate-4.1-open-alvary-2026-11-20.json` (Open Alvary authenticated contract), and `gate-4.2-open-alvary-adapter-2026-11-25.json` (read-only live Open Alvary adapter across `ng` and `rw`).
- **Blocked:** `gate-5.1-bedrock-eu-north-1-2026-11-20.json` (AWS Bedrock Anthropic models in `eu-north-1` blocked by `PermissionDeniedError` / `0.0` quota).
- **Still NOT RUN:** capability snapshot (step 1), live signed-in Clerk browser session (step 4), allowlist/forwarded-header check (step 5 partial), end-to-end Cloud Tasks client wake (step 6), live worker restart recovery (step 7), step-duration measurements (step 8), and live ClamAV upload/EICAR checks (`documents-setup.md` §3).

Run the remaining checks below and record the date, command, exact model or resource ID returned, region and outcome. A configured name,
a passing unit test or `GET /v1/operator/capabilities` is not evidence of live
access.

1. **Capability snapshot.** Call `GET /v1/operator/capabilities` as an
   operator on each service and keep the JSON. Every required capability
   should be `configured`; the report marks live access `not_verified`.
2. **Vertex AI primary model, `europe-west1`.** Make a bounded synthetic completion
   through the real LiteLLM path:
   ```sh
   uv run python -c "from app.llm.privacy import private_sdk; sdk = private_sdk(); print(sdk.completion(model='vertex_ai/gemini-3.8-flash', vertex_project='$PROJECT', vertex_location='europe-west1', messages=[{'role':'user','content':'ping'}], max_tokens=5, num_retries=0, **{'no-log': True, 'caching': False}).model)"
   ```
   Record whether the model ID resolves in `europe-west1` or only in another
   location such as `global`. If it is not served in `europe-west1`, stop and
   record a decision. Do not silently change the region (D24).
3. **Bedrock bulk and fallback models, `eu-north-1`.**
   `aws bedrock list-foundation-models --region eu-north-1 --by-provider anthropic`
   shows the model and whether it needs an inference profile. Then make a
   bounded LiteLLM call through `private_sdk()` with `max_tokens=5`,
   `aws_region_name='eu-north-1'`, no-log/no-cache options and `num_retries=0`
   for each model. Use synthetic `ping` content only for these access checks.
   If only a cross-region inference-profile ID works, record that ID and its
   routing scope as a decision before changing `BULK_MODEL` or
   `FALLBACK_MODEL`. Also confirm the account has model access enabled.
4. **Clerk.** Sign in through the deployed frontend and call `/v1/my-agent`
   with the real session token. Confirm that an expired token and a token
   with a wrong `azp` are both refused.
5. **Worker invocation.**
   - An unauthenticated `curl -X POST <worker-url>/tasks/process-job` is
     refused by Cloud Run.
   - A token for a principal outside the allowlist
     (`gcloud auth print-identity-token --audiences=<worker-url>`) is refused.
   - Log the form of the forwarded `Authorization` header (whether the
     signature is redacted) without logging the token. This confirms or
     refutes the `WORKER_TRUST_CLOUD_RUN_IAM` assumption.
6. **Cloud Tasks wake end to end.** Send one real request through the API.
   Confirm that the response has `dispatch_state=dispatched`, the queue shows
   `job-<id>-0`, the worker log shows the claim, and the job ends `done` with
   exactly one reply. Re-dispatching the same wake name returns
   `AlreadyExists`.
7. **Recovery.** Stop the worker mid-step (or make the model call fail) and
   confirm the Cloud Tasks retry or the reconcile sweep completes the job with
   one output. Then pause the queue, send a request, resume the queue, and
   confirm the sweep re-wakes the job.
8. **Limits.** Measure real step durations against the 240 s step budget, the
   300 s request timeout and the 360 s dispatch deadline (task 3.7).
