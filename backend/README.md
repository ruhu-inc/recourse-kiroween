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
