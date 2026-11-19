---
inclusion: always
---

# Open-source reference patterns

`.opensrc/` at the project root is a symlink to `/Users/ijidailassa/projects/jana-meta/.opensrc/`. Read the relevant repo before implementing any layer. Extract the pattern; do not copy verbatim.

## Agent state and checkpointing

**`.opensrc/repos/github.com/langchain-ai/langgraph/`**
- Use `libs/checkpoint-postgres/` (`AsyncPostgresSaver`) for durable task state on Cloud SQL.
- Psycopg3: `autocommit=True`, `row_factory=dict_row`. Call `.setup()` at worker startup. Set `LANGGRAPH_STRICT_MSGPACK=true`.
- Task lifecycle nodes: `queued → running → waiting_for_user → waiting_for_agent → waiting_for_lawyer → scheduled → paused → succeeded → failed → cancelled → expired`.
- Human-in-the-loop: use `interrupt()` at review nodes. Graph suspends; resumes when lawyer approves or takes over.
- Examples: `examples/multi_agent/` for supervisor pattern; `examples/human_in_the_loop/` for review gate.

**`.opensrc/repos/github.com/langchain-ai/deepagents/`**
- Use `create_deep_agent` as base for personal and professional agents.
- Provides: isolated context windows per sub-agent, pluggable memory store backends, HITL approve/edit/reject on tool calls.
- Override filesystem and memory backends with platform Cloud SQL implementations.

**`.opensrc/repos/github.com/openai/openai-agents-python/`**
- Agent card pattern: `instructions`, `tools[]`, `handoffs[]`, `guardrails[]`, `output_type`.
- Guardrails on both input (schema + sender auth) and output (citation IDs + scope).
- `Sessions` for cross-session conversation history on the personal agent.
- `src/` for handoff and guardrail implementation patterns.

**`.opensrc/repos/github.com/andrewyng/openworker/`**
- Worker loop: `rehydrate → validate_authority → execute_step → commit_checkpoint → dispatch_or_wait`.
- Budget exhaustion → `expired` state with reason, no manual cancel needed.
- `HumanEscalationRequired` → `waiting_for_lawyer` + `HumanReview` record.

## Memory

**`.opensrc/repos/github.com/mem0ai/mem0/`**
- Core: `mem0/memory/main.py`. April 2026 algorithm: single-pass ADD-only extraction.
- Corrections create new `MemoryItem` with `supersedes_id`; old version marked `superseded`, excluded from retrieval.
- Three-signal retrieval: pgvector cosine + BM25 + entity matching, fused scores.
- `MemoryItem` fields: `id`, `memory`, `agent_id`, `metadata` (matter_id, sensitivity, confirmation_state, provenance_event_id, applicable_date, supersedes_id).
- Memory classes: extend with `MATTER`, `PROFESSIONAL_KNOWLEDGE`, `SOURCE`.
- `candidate` state for unconfirmed extracted facts — not used as confirmed until user approves.

**`.opensrc/repos/github.com/langchain-ai/context_engineering/`**
- Context assembly: principal → matter → task → counterpart → purpose → permitted data classes filter chain.
- Read before implementing the bounded context assembly step.

**`.opensrc/repos/github.com/langchain-ai/support-memory-lab/`**
- Matter-scoped memory patterns and source-dependency tracking.

## Structured output and validation

**`.opensrc/repos/github.com/pydantic/pydantic-ai/`**
- Core: `pydantic_ai_slim/pydantic_ai/`. Key modules: `_output.py`, `output.py`.
- All LLM outputs are Pydantic `BaseModel`. Use `OutputSpec` / `ToolOutput` pattern.
- `OutputValidator` for post-schema domain validation (e.g. confirm citation IDs resolve).
- On schema failure → `ModelRetry` — framework retries automatically.
- Gemini integration (external reference pattern only): the upstream examples use a `vertex:` model string or pass `response_schema` to Vertex AI `generate_content()`. Recourse adaptation: all model calls go through the task-bound LiteLLM provider using `vertex_ai/gemini-3.8-flash`; no Recourse application code calls Vertex `generate_content()` or a provider SDK directly. Take the Pydantic schema, validator and retry patterns, not the provider call.
- `pydantic_evals/` for structured evaluation datasets.

## GCP and Vertex AI

**`.opensrc/repos/github.com/GoogleCloudPlatform/generative-ai/`**
- `agents/adk/` for Google Agent Development Kit patterns.
- Cloud Run deployment: `--min-instances=1` for API, `--min-instances=0` for workers.
- Cloud SQL connector: `cloud-sql-python-connector` with IAM auth.
- Cloud Tasks: authenticated task identity maps to an inbox wake ID; application steps/actions retain separate stable IDs/hashes and reconciliation receipts under document 11.
- Region: `europe-west1` for GCP resources under D24/D30; AWS Bedrock/SES use `eu-north-1` (D37); Vertex model calls may use `global` (D39).
- Vertex AI structured output (external reference pattern only): the upstream examples pass a Pydantic model as `response_schema`. Recourse requests structured output through the task-bound LiteLLM provider (`vertex_ai/gemini-3.8-flash`) and validates it with Pydantic; it does not call Vertex `generate_content()` directly.

## Evaluation

**`.opensrc/repos/github.com/google-research/harness2/`**
- `harness2/` module. Propose–Probe–Compose for development-only refinement; never tune the frozen release set.
- Case format: `{ "input", "expected_output", "metadata": { "jurisdiction", "topic", "case_type" } }`.
- Separate frozen legal release set: supported(20), missing_facts(10), unsupported_jurisdiction(10), hostile_privacy(10), handoff_failure(10). This is not the input to the refinement loop; document 11 adds independent category fixtures.
- Parallel execution for independent pairs; sequential for dependent.
- `pydantic_evals` (from pydantic-ai) for structured evaluation dataset storage and scoring.

## Voice (P1 — deferred until core demo passes)

**`.opensrc/repos/github.com/pipecat-ai/pipecat/`** — `transport → STT → LLM → TTS → transport` pipeline.
**`.opensrc/repos/github.com/pipecat-ai/smart-turn/`** — SmartTurn VAD, reduces false turn-end on legal terminology.
**`.opensrc/repos/github.com/huggingface/speech-to-speech/`** — Faster-Whisper streaming integration.
**`.opensrc/repos/github.com/OpenWhispr/openwhispr/`** — STT pipeline and confidence handling.

## Frontend agent views

**`.opensrc/repos/github.com/mastra-ai/mastra/`** — Agent activity views, memory inspection UI, task status components. Read before building My Agent, Active Work, Memory and Network Activity screens.

## Internal references (take precedence over external repos)

**`.opensrc/gbrain/`** and **`.opensrc/paperclip/`** — internal reference projects. Review conventions and prior decisions here before making architectural choices. Their patterns override external repo patterns where they conflict.

## Evaluation reference boundary

Harness refinement references apply only to development/tuning cases. They do not authorise tuning on the 60-case legal release set or document 11's frozen category contracts. Follow the design's split/exposure policy, keep related fixture families together, preserve failed cases as regressions and obtain fresh independently reviewed holdouts after exposure.
