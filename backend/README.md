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

## Durable worker (D20, D30, D35)
The `processing_jobs` table is the source of truth. Cloud Tasks is only the
wake trigger, and a reconcile sweep recovers missed wakes:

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
timer wakes for durable tasks (task 3.4) are not implemented yet.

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
