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
# 5. Run the API (the frontend dev proxy expects it on 8099) and, in a
#    second terminal, the durable worker
uv run uvicorn app.main:app --reload --port 8099
uv run python -m app.workers.run
```
Peer requests to professional agents are processed by the worker, not inside
the HTTP request. `POST /v1/agent-network/messages` returns `202` with a
`job_id`; poll `GET /v1/agent-network/jobs/{job_id}` for the outcome.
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
