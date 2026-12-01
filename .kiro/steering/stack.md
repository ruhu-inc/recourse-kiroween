---
inclusion: always
---

# Confirmed implementation stack

Locked 2026-10-31; reconciled in version 0.6 by D30. Cloud Run Services are the selected worker deployment; earlier Jobs references are superseded. Do not introduce alternatives without a decision record in docs/06-research-and-decisions.md.

## Region

**GCP: europe-west1 (Belgium)** — all Cloud Run, Cloud SQL, GCS, Cloud Tasks and Vertex AI resources deploy here.
AWS: eu-north-1 (Stockholm) for Bedrock and SES (D37, D39). Vertex model calls may use the `global` location (D39); every other GCP resource stays in europe-west1.

## Services

| Layer | Choice | Platform |
|---|---|---|
| Frontend | React + Vite + TypeScript | Firebase Hosting (GCP) |
| Backend API | Python + FastAPI | Cloud Run — europe-west1 |
| Background workers | Python | Cloud Run Services — europe-west1 |
| Database | PostgreSQL + pgvector | Cloud SQL — europe-west1 |
| Document storage | Private object storage | GCS — europe-west1 |
| Task queue / inbox | Message queue | Cloud Tasks — europe-west1 |
| Primary LLM | Gemini 3.8 Flash | Vertex AI — `global` location for model calls only (D39; not available in europe-west1) |
| Bulk / extraction LLM | Claude Haiku 5.5 | AWS Bedrock — eu-north-1, EU inference profile (planned; not in use) |
| Fallback LLM | Claude Sonnet 5.5 | AWS Bedrock — eu-north-1, EU inference profile (planned; not in use) |
| Auth | Clerk | SaaS — free tier |
| Email | AWS SES | eu-north-1 (planned; not in use) |
| Speech STT (P1) | Faster-Whisper | Cloud Run — europe-west1 |
| Voice pipeline (P1) | Pipecat | Cloud Run — europe-west1 |

## LLM routing via LiteLLM

All model calls go through LiteLLM. Never call provider SDKs directly.

```python
# Agent reasoning, legal explanation, structured output
PRIMARY_MODEL   = "vertex_ai/gemini-3.8-flash"

# Memory summarisation, fact extraction, high-volume tagging
BULK_MODEL      = "bedrock/eu.anthropic.claude-haiku-5-5"

# Fallback for complex structured output
FALLBACK_MODEL  = "bedrock/eu.anthropic.claude-sonnet-5-5"
```

Source: D37 (Stockholm) and D39 (Vertex `global` for model calls, EU Bedrock `eu.` profiles; the two Claude models have no in-Region endpoint in eu-north-1). These strings are set by deployment env vars; the code defaults in `backend/app/core/config.py` use the same `eu.` profile strings.
No cloud credits are used. AWS Bedrock and SES are planned, not in use. Model strings live in config, never hardcoded in business logic.

## Agent framework

LangGraph for all agent state machines. State transitions, memory access and authorisation run in application code — never inside the model. Reference: .opensrc/repos/github.com/langchain-ai/langgraph/

## Memory

PostgreSQL + pgvector on Cloud SQL. Memory lifecycle reference: .opensrc/repos/github.com/mem0ai/mem0/
Classes: profile, matter, task, professional-knowledge, source. Each item requires owner, provenance, confirmation state and revision.

## Durable tasks

Use a dedicated private Cloud Run Service for bounded worker HTTP requests from Cloud Tasks, separate from the API service. Both deploy in europe-west1; the worker scales to zero with min-instances=0. Use authenticated OIDC requests and restricted invocation permissions. Durable waiting state, step commits, fencing, budgets and delivery receipts live in Cloud SQL; a human/peer wait ends the request after persisting its state and does not keep a process or model alive.

P0 operating targets: application step budget 240 seconds, Cloud Run worker request timeout 300 seconds and Cloud Tasks dispatch deadline 360 seconds. Leave time for committing/acknowledging; split extraction/research into bounded continuation steps before the application budget expires. These are selected starting limits to validate under task 3.7, not performance guarantees. Do not treat a request timeout as cancellation of an in-flight effect. Follow document 11 for guarded commits and reconciliation. Google documents authenticated task delivery to [Cloud Run Services](https://docs.cloud.google.com/run/docs/triggering/using-tasks) and a maximum 30-minute [HTTP-task dispatch deadline](https://docs.cloud.google.com/tasks/docs/creating-http-target-tasks); a larger Cloud Run timeout does not extend that deadline. Future indivisible batch jobs require a new decision; they are not the P0 task executor.

## Auth

Clerk signs people in. Firms, memberships and the eight permissions live only in the application's own tables; the API reads no Clerk organisation or role, and Clerk Organizations is off, so nobody is asked to create an organisation (D53). JWT validated server-side on every request.

## Voice (P1)

Do not implement until the core agent network passes its acceptance demo. Reference: .opensrc/repos/github.com/pipecat-ai/pipecat/ and .opensrc/repos/github.com/huggingface/speech-to-speech/

## What is not in scope

Do not introduce Supabase, Railway, Neon, Temporal, Celery, Redis, MongoDB, Pinecone, Weaviate, Qdrant, OpenAI Agents SDK as a framework, AutoGen, CrewAI, Firebase Auth, or any additional managed SaaS database without a recorded decision.
