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

# 4. Run the API
uv run uvicorn app.main:app --reload
```

Stack is locked in `.kiro/steering/stack.md`: Python/FastAPI, Cloud SQL
(PostgreSQL + pgvector), LangGraph durable checkpoints, LiteLLM routing,
GCP `europe-west1`. Do not introduce alternatives without a decision record.
