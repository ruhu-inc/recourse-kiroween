# How Kiro was used

> **Living document.** This is the running record of how Kiro was used to build this project, maintained from the start of development rather than reconstructed at submission. It is structured around the Kiroween judging questions. Each section has a **Status** (planned / in progress / done), a factual log of what actually happened with dates, and concrete artefacts (file paths, commit refs, screenshots to capture). Do not claim a feature was used until it actually was. Entries marked _TODO_ are not yet true.

**Project:** Recourse — a multi-agent legal network
**Category:** Frankenstein (conditional — confirm at submission)
**Last updated:** 2026-10-31

---

## Summary (fill in near submission)

_A 3–5 sentence plain-language summary of how Kiro shaped the build. Write this last, from the logged evidence below._

---

## 1. Kiro surfaces used (IDE, CLI, Web, Crew)

**Status:** in progress

| Surface | Used? | What for | Notes |
|---|---|---|---|
| Kiro IDE | Yes | Spec authoring, steering, codegen, review | Primary surface |
| Kiro CLI | _TODO_ | | |
| Kiro Web | _TODO_ | | |
| Kiro Crew | _TODO_ | | |

**Log:**
- 2026-10-31 — Used the IDE to author the full spec package (requirements, design, tasks), five steering files (including the opensrc reference map). Spec-driven workflow drove document generation and format validation.

_If you try more than one surface, record here how they differed in practice — not in theory._

---

## 2. Custom agents

**Status:** in progress

**Log:**
- 2026-10-31 — Used Kiro's spec workflow sub-agents (requirements-first workflow) to generate and format-fix the requirements, design and tasks documents. These are built-in workflow agents, not custom-authored agents.
- _TODO_ — If any custom agents are created (e.g. a legal-citation validator agent, a tenant-isolation review agent), record: which Kiro app, what it did, and the measurable impact on the build.

Which Kiro app did you run them in? _TODO_
Impact on the build: _TODO_

---

## 3. Agent hooks

**Status:** planned — directory exists, no active hooks yet

**Planned hooks** (see `.kiro/hooks/README.md`):
- **PostFileSave** on `*.py`/`*.ts` — citation integrity check (no fabricated citation IDs, no implicit default jurisdiction, coverage field can return "unsupported")
- **PostTaskExec** — run tenant-isolation and consent-mutation tests after a spec task completes
- **PreToolUse** on write ops — verify no hardcoded credentials and no raw SQL without parameterisation
- **SessionStart** — remind Kiro to consult `.opensrc/` reference patterns for the current layer

**Log:**
- 2026-10-31 — Created `.kiro/hooks/` with a planned-hook inventory. No hooks are active yet because no application source exists.
- _TODO_ — As each hook is created, record: the exact trigger, the workflow it automated, and a concrete example of a problem it caught or time it saved. Capture a screenshot of a hook firing.

Which specific workflows were automated: _TODO_
How the hooks improved the process: _TODO_

---

## 4. Spec-driven development

**Status:** done (spec), in progress (implementation)

**How the spec is structured:**
- `requirements.md` — 28 requirements (R01–R28) in EARS format, each traceable to acceptance criteria
- `design.md` — architecture, 20 critical invariants, concrete implementation patterns (checkpoint contract, memory write contract, structured output contract, worker loop) grounded in real reference-library code
- `tasks.md` — 92 P0 tasks across 11 groups, with a machine-readable dependency graph and M0–M7 milestone exits
- `implementation-plan.json` — canonical prerequisite/milestone model, validated by `scripts/sync_implementation_plan.py`

**Log:**
- 2026-10-31 — Built the full spec iteratively with Kiro. Ran `validate_spec_format` repeatedly; delegated every format fix to the spec sub-agents rather than hand-editing. Used `scripts/check_spec_package.py` as a preflight that validates package integrity, the dependency graph (acyclic, complete, gate-checked), and schema/region consistency.
- 2026-10-31 — A fresh external review found P1 implementation bugs (wrong `AsyncPostgresSaver` signature, Cloud Run Jobs vs Services confusion, incomplete response schema, missing transaction boundary). Fixed all by delegating to the design sub-agent with the exact reference-library evidence. This is a concrete example of spec review catching errors before any code was written.

- 2026-10-31 — M0 scaffold built from the spec in Kiro (Spec mode + Autopilot): backend (FastAPI + uv, pinned deps incl. LangGraph 1.1, langgraph-checkpoint-postgres, LiteLLM, pgvector), local Postgres+pgvector via Docker Compose, config enforcing the locked decisions (europe-west1, Gemini 3.8 Flash, integrations off). Smoke tests pass; ruff clean; verified real DB round-trip (pgvector enabled, async engine SELECT 1). Two build errors surfaced and fixed during verification: cryptography source-build (pinned to a wheel version) and SQLAlchemy async needing greenlet (sqlalchemy[asyncio]).

**Spec-driven vs vibe coding — what to compare (fill in from experience):**
- Where the spec caught a design error before code: _partially true already — see the P1 review fixes above; add code-stage examples as they occur_
- Where vibe coding was faster for a small, local change: _TODO_
- Net effect on rework: _TODO_

---

- 2026-10-31 — M2 end-to-end network proof assembled and passing (`test_m2_network_proof.py`): one personal agent + two independently-owned firm agents (distinct principals/owners), bounded mandate with no payment authority, authenticated purpose-bound requests to both firms, Firm A automated-under-policy reply vs Firm B lawyer-review gate, clarification answered within mandate, worker restart mid-wait with no duplicate outreach, review gate still pending after restart, confirmed facts persist, amount correction supersedes the old value, and Firm A cannot see Firm B's thread. This is the docs/07 §15 acceptance scenario (steps 1-9) in a single test. 22 tests pass.

- 2026-10-31 — HTTP API + Clerk auth layer built. FastAPI routes for coverage, inquiry create/summary, fact add, and fact correction (PATCH) sit on top of the proven services. Auth derives the principal server-side from a verified bearer token (Clerk JWKS in production, signed dev token in development so the API is testable without a live Clerk tenant; fails closed in production if JWKS is unset). RFC-9457-style problem responses carry code/message/retryable/correlation_id. 5 API tests exercise the full HTTP stack via an ASGI client against the test DB, including 401 on missing auth, 404 (not 403) on cross-user access to avoid enumeration, and 409 on stale-fact correction. 27 tests total.

- 2026-10-31 — Network + durable-task HTTP endpoints added (docs/08 section 7 routes): GET /v1/my-agent (provisions the personal agent), POST /v1/mandates + revoke, POST/GET /v1/agent-tasks, POST /v1/agent-tasks/{id}/cancel, GET /v1/agent-network/threads/{id}. Authority is owner-scoped end to end: you can only mandate an agent you own, only see/cancel tasks you own, and only view a thread where you own a participant. Cancellation uses owner control authority regardless of mandate state. The proven M2 network is now drivable over HTTP. 5 new API tests; 32 tests total.

- 2026-10-31 — Peer-message send over HTTP completed: POST /v1/agent-network/threads and POST /v1/agent-network/messages. The sender is an agent the authenticated caller owns; mandate bounds are enforced at the HTTP boundary (403 mandate_violation on a disclosure outside scope). An end-to-end test drives the full two-firm exchange entirely over the API - mandate grant, thread open, authenticated sends to both firms, HTTP-level dedup, out-of-mandate refusal, and firm isolation. The M2 network is now fully drivable over HTTP with no live credentials. 33 tests total.

- 2026-10-31 — React + Vite frontend scaffolded, designed around the Grok Bot philosophy (researched from x.ai's 'Designing Grok Bot for a world of persistent agents'): the UI is organised around the persistent agent and the matter, not disposable chat sessions; agent state shows as PRESENCE (an avatar whose mode maps from our durable-task states idle/thinking/working/waiting/blocked/done); and conversation, system events and review gates share ONE heterogeneous timeline. Typed API client mirrors the backend's dev-auth path so the UI runs without a live Clerk tenant. Typecheck clean, production build succeeds (48KB gzipped). Mobile-first CSS stacks at 360px per the accessibility NFR.

- 2026-10-31 — Model-agnostic LLM layer built (D21, steering: 'all model calls go through LiteLLM, never call provider SDKs directly'). A ModelProvider protocol is the only surface business logic depends on; LiteLLMProvider routes any model via config string (Gemini/Claude/100+ providers), and a deterministic MockProvider enables full offline/test runs. A factory selects by config and REFUSES the mock in production (fail-closed). Callers express intent by role (primary/bulk/fallback), not vendor model names. First consumer: the personal-agent 'explain' service reasons through the provider without fabricating legal authority when no sources are supplied. 5 tests, all via the mock — no credentials needed. 38 tests total.

- 2026-10-31 — Agent reasoning wired end to end: POST /v1/inquiries/{id}/messages runs the personal agent through the model-agnostic provider (ownership-checked, records the message as a confirmed fact, returns the reasoned reply with is_legal_authority=false pre-corpus). The frontend 'send' now calls it, shows the real agent response in the heterogeneous timeline, and renders an honesty note when the reply is preparation help rather than legal authority. Full chain UI -> API -> agent -> provider -> UI, swappable mock/live by config. 39 backend tests; frontend typechecks and builds.

- 2026-10-31 — Multi-agent network journey surfaced in the UI. A 'Contact professional agents' action runs the real flow over HTTP: seed two clearly-labelled independent demonstration firm agents (R15, dev/demo-only endpoint), approve a bounded mandate (named recipients, topic+jurisdiction only, no payment authority), open a thread to each firm, and send authenticated mandate-bounded service queries. Each step renders in the one heterogeneous timeline (Grok Bot pattern) as a system event, a 'You approved' review entry, or an agent message, with the agent presence shifting thinking->working->waiting. This makes the demo show the actual multi-agent product, not a single chatbot. 40 backend tests; frontend builds.

- 2026-10-31 — Firm-reply + review-gate loop completed (docs/07 §15 steps 4-7). A dev/demo endpoint lets a firm agent reply in-thread: Firm A returns an attributed automated-under-policy result; Firm B opens a HumanReview gate bound to the exact content hash (R14) rather than sending a substantive answer. The UI renders both distinctly in the one timeline - Firm A's reply carries an 'automated under policy' provenance tag, Firm B's shows as a held review gate - and the personal agent summarises that it will not treat the unreviewed answer as advice. This makes the UI show the core distinction the product promises: automated service info vs lawyer-reviewed advice. 41 backend tests; frontend builds.

- 2026-10-31 — Course correction (recorded as decision D34): earlier steps introduced demonstration-only shortcuts (a /v1/demo/firms seed and a /v1/demo/firm-reply with hardcoded reply text, plus canned strings in the UI). This contradicted the spec's D33 directive to build one real application with no canned outputs. The demo endpoints, their tests and the canned frontend flow were removed; the decision log, steering and preflight were updated. The mock LLM provider is kept only as a config-gated test double. Recording this honestly rather than hiding it — the submission write-up must reflect how the build actually went.

- 2026-10-31 — Real professional side begun (replacing the removed demo scaffolding): LawyerProfile, Verification and immutable versioned AgentConfiguration models + a professional_service enforcing the real R04/R05/R16 rules — config is immutable once published (editing creates a new version), publication requires the authorised owner AND valid verification (fails closed otherwise), and publishing supersedes the prior published version. The delegation policy stores per-capability action modes (automatic/prepare_only/human_required/prohibited). 5 tests; 44 total.

- 2026-10-31 — Real professional-agent operation built (R09/R16), the genuine replacement for the deleted canned demo reply. Professional HTTP endpoints: POST /v1/profiles, /profiles/{id}/verification, /agents/{profile}/versions, /agents/configs/{id}/publish. The professional_agent service consults the agent's PUBLISHED configuration and the delegation policy's action mode per request type: automatic -> generates a scoped reply from approved services/FAQs THROUGH the model provider (attributed automated_under_policy); human_required/prepare_only -> opens an exact-response review gate (R14); prohibited -> declines; out-of-scope jurisdiction escalates; unknown mode fails closed to review. Replies are generated, never scripted. 5 operation tests + endpoints. 49 tests total.

- 2026-10-31 — Connected the two real agent sides over the network. network_dispatch routes an inbound peer message to the RECIPIENT professional agent, which handles it under its own server-resolved published configuration (not anything in the message). A personal agent's service_query now produces a genuinely generated firm reply (automatic) or a real review gate (human_required) end to end through agent reasoning. Non-professional recipients are rejected. 3 dispatch tests; 52 total.

- 2026-10-31 — Human review approval flow completed (R14). review_service binds approval to the EXACT reviewed content hash: a lawyer approving the held draft sends it as an attributed 'human_reviewed' message; editing the text changes the hash and invalidates the review (a fresh one is required) - approval never applies to unseen text; only the professional who owns the reviewing agent may decide; rejection sends nothing; double-approval is blocked. The held draft is persisted on the gate so it can be sent verbatim on approval. 5 tests; 57 total.

- 2026-10-31 — Review inbox/decision HTTP endpoints + the professional console UI. GET /v1/reviews/inbox (owner-scoped pending reviews), POST /v1/reviews/{id}/approve (409 review_state on edited content), /reject. The frontend now has a real professional console: create a verified profile, configure approved services + action modes, publish the agent (the config the firm agent actually reasons over), and work a review inbox approving or rejecting held responses. A mode toggle switches between the user agent and the professional console. No canned behaviour — the published config drives real agent operation. 3 review API tests; 60 total.

- 2026-10-31 — The two real UI sides are now connected through real dispatch. GET /v1/agent-registry discovers professional agents that have a PUBLISHED configuration. POST /v1/agent-network/messages now triggers network_dispatch on delivery: a query to a published firm agent is handled under that firm's own policy, returning a DispatchResult (answered under policy / review_opened / declined). The user-side 'Contact professional agents' flow discovers real registry agents (no seeded demos), grants a mandate, sends real queries, and shows the automated reply or the held-for-review state. A firm with no published config correctly cannot be contacted. The e2e test was updated to publish firm configs and force the mock provider; it also confirmed the real LiteLLM/Gemini path fires when the mock is not forced. 60 tests; frontend builds.

- 2026-10-31 — Applied current LLM best practices to the provider after the live Gemini path surfaced a real deprecation warning. (1) Gemini 3+ ignores and is deprecating temperature/top_p/top_k (future HTTP 400), so the LiteLLM provider now withholds sampling params for Gemini-3 models and still sends them for models that honour them (Claude/GPT). (2) Structured output uses a bounded retry to the SAME model with the Pydantic validator as arbiter - a second 'repair' model is a recognised anti-pattern and is not used. Both verified by tests with no network call. 62 tests total.

- 2026-10-31 — Semantic review found 9 P1 trust-control gaps (self-verification, mandate bypass, review mis-routing, wrong professional-agent identity, request path bypassing the durable runtime, fabricated frontend auth, label-driven automatic answers, misleading user exchange, incomplete persistence). The key lesson: the passing test suite set up privileged state directly and never exercised the broken real paths. Fixing in the reviewer's order, authority first. Fix 1 (self-verification): verification is now operator-only — owners submit evidence (pending); a configured platform-operator allowlist decides; is_verified honours expiry; publication is blocked without current operator verification. The exact reproduced exploit (owner self-verifies then publishes) now fails 409. Frontend updated to submit evidence and wait for operator verification. 68 tests.
- 2026-11-03 — P1 fix 6/9 (fabricated frontend auth) completed by a delegated Kiro sub-agent. The real finding: the frontend minted a fake HS256 "dev token" (unverified `.dev` signature) from a localStorage subject, and the backend had a matching dev path, so any browser could assume any subject. Fix, no fake-token path anywhere: backend `app/core/auth.py` verifies every token server-side — Clerk RS256 against JWKS with issuer/expiry/azp checks, or an HS256 test token accepted only when `TEST_AUTH_SECRET` is set and `ENVIRONMENT` != production; with nothing configured every request fails "authentication is not configured". Frontend now uses the official Clerk React SDK (`@clerk/react@6.18.4`; the package was renamed from `@clerk/clerk-react`, which tops out at v5): `main.tsx` wraps the app in `ClerkProvider` when `VITE_CLERK_PUBLISHABLE_KEY` is set and otherwise renders an explicit "Authentication is not configured" screen; `AuthGate` shows Clerk sign-in when signed out and registers a token provider that `src/lib/api.ts` uses to send a real `Authorization: Bearer <token>` (no token -> the request is refused client-side, never sent unauthenticated). Removed `devToken`/`currentSubject`/the subject key. CI already carried a test-only `TEST_AUTH_SECRET` with `ENVIRONMENT=development`, `LLM_PROVIDER=mock`. Verification (actual): backend `uv run pytest -q` 99 passed; `uv run ruff check app tests` all checks passed; frontend `npm run typecheck` clean, `npm run build` ok (104 modules, 176.67 kB / 54.95 kB gzip). The `lint` script's eslint binary is not installed and CI does not run it, so lint was not executed on the frontend.
- 2026-11-03 — P1 fix 7/9 (automatic professional answers were not really gated) completed by a delegated Kiro sub-agent. Real finding: a professional agent released an automatic answer based on inbound message type + the config's `action_modes` text, with only a jurisdiction check and no activation gate, escalation evaluation or output validation. Fix: a single application-code release gate `app/services/release_gate.py` (pure function, no model, no timeouts) now decides release. Automatic (no-review) release happens only when ALL hold: (a) scope — jurisdiction AND practice-area/category in the published config's allowed scope and the action mode for the request type is `automatic` (unlisted type fails closed to review; message type alone never grants automatic); (b) structured escalation triggers (new `escalation_triggers` JSON, evaluated in code, not by the model) do not fire against the request or the draft; (c) the activation flag `autonomous_release_enabled` (already in `app/core/config.py`, default OFF) is on — off routes everything substantive to human review per steering gates 6.13/10.7/10.15; (d) output validation passes (non-empty draft, no promise of representation / guaranteed outcome / invented fee, every `[[src:ID]]`/`[[fact:ID]]` citation resolves to an ID the agent was given). `prohibited` is decided first and always wins; `prepare_only`/`human_required` never auto-release. `professional_agent.handle_request` buffers the draft and calls the gate; it reads the flag from settings, never from the model. Publication coverage (docs/11 §5): added `content_hash` on `AgentConfiguration` (hash over substantive fields) and a new `AgentCoverageRecord`; `simulate_configuration` runs the SAME gate code action-free (no provider call, no delivery, no state writes) over derived positive/negative scenarios and persists a coverage record bound to the exact content hash; `publish_configuration` refuses (`coverage_required`) unless a passing record matches the current hash, so any config edit (new hash) invalidates prior coverage. New endpoint `POST /v1/agents/configs/{id}/simulate`; publish surfaces `coverage_required`. Alembic migration `1da2a17045dc` adds the column (server_default '') and table; verified upgrade/downgrade/upgrade on a throwaway DB. Frontend `ProfessionalConsole` now simulates before publish and shows the real simulation result / refusal reason; `api.ts` gained `simulateConfig` + `CoverageRecord`. Assumption (stricter per task): with a category-scoped config and no resolved request category, the gate fails closed to review — a category/practice-area hint must be supplied in the request body, never inferred from message type. Verification (actual): backend `uv run pytest -q` 112 passed (was 99; added gate, coverage, prohibited-never-sent, flag-off, out-of-scope, escalation-hit, invalid-output, publish-without/with-stale/with-matching-coverage tests through API + worker paths); `uv run ruff check app tests` all checks passed; frontend `npm run typecheck` clean, `npm run build` ok (104 modules, 176.67 kB / 54.95 kB gzip). Frontend eslint binary still not installed, so lint not run. Remaining builder work (NOT done, honest): this is the minimal real coverage enforcement, not the full conversational builder — requirement-to-rule-to-test mapping, the owner-visible coverage matrix UI, `RequirementAssertion`/`AgentSimulationRun` with model/prompt/validator/extraction version binding, the separate versioned content-boundary validator over request AND output, and platform `AdvisoryCategoryVersion` activation (6.13/10.15) remain for the builder/category tasks (docs/09 §6, docs/11 §2 and §5, B06/B17–B20).
- 2026-11-04 — P1 fix 8/9 (user-to-professional contact was not a real consented journey) completed by a delegated Kiro sub-agent. Real findings in the old flow: the frontend picked recipients with `agents.slice(0, 2)` (hardcoded, not user-selected); it granted a mandate with a hardcoded `shareable_fact_keys` of `["topic","jurisdiction"]` and no preview of what would be shared or its values; it never showed the real reply — a review-opened job rendered the canned string "Prepared a substantive answer, held for a lawyer to review..." and an answered job showed no text at all; `MatterTimeline` checked `provenance === "automated_policy"` while the backend writes `automated_under_policy`; and nothing identified a professional reply as AI or named its owner. Fix (real, end to end): new `app/services/mandate_service.py` builds a disclosure package from live state and binds it to a canonical hash — recipients resolved from the verified registry only (unpublished/unverified refused), jurisdiction taken from the matter record (missing -> refused), and ONLY confirmed facts resolvable (a requested candidate/unknown key is refused). `POST /v1/mandates/preview` returns the package + `preview_hash` (recipient name/type/owner/verification/jurisdictions/practice areas, purpose, message type, max messages, the chosen fact keys AND their current confirmed values). `POST /v1/mandates` now takes ONLY a `preview_hash`, recomputes the package from live state, and refuses with 409 if it drifted (fact corrected, recipient lost verification/publication) — the granted mandate's recipients and shareable keys equal exactly the preview; previews are single-use. `MandatePreview` model + Alembic migration `5667a7678b9d` (new table, index on preview_hash; no backfill needed). `GET /v1/agent-network/jobs/{id}` now returns the REAL reply text + provenance (`automated_under_policy` / `human_reviewed`), the responding agent's display name and type, the owner display name, an honest `waiting_for_review` flag while a review is open, and the reviewer's display name after approval — readable only by the requesting principal (404 to any other user, verified by test). Added `PATCH /v1/inquiries/{id}` + `update_inquiry` so the UI can set the matter jurisdiction server-side (the send path takes jurisdiction from the matter and 422s a professional request when the matter has none). Frontend rewrite: `App.tsx` now does registry discovery -> user recipient selection -> `DisclosurePreview` (facts opt-in, nothing pre-ticked) -> explicit confirm -> re-preview with the exact selection -> grant by hash -> send -> show the real reply/waiting/declined/failed state; `MatterTimeline` peer bubbles show "AI agent for <owner>" and a correct provenance label; removed the canned text and the `automated_policy` mismatch; a jurisdiction gate blocks sending until the matter has one. Carry-over from fix 7: `release_gate.py` docstrings claimed output validation checks "required advisory-scope present" but `_output_valid` does not — there is no advisory-scope field in the config/ReleaseContext contract, so I corrected the module docstring (and the `professional_agent.py` line) to state the checks actually enforced (non-empty text, no forbidden promise, cited IDs resolve) rather than implement a check against a field that does not exist; chose honesty over overclaiming. Verification (actual): backend `uv run pytest -q` 125 passed (was 112; new tests cover registry-only verified recipient, preview->grant matching hash, stale preview after fact correction and after recipient de-verification, candidate fact refused, jurisdiction-from-matter + missing refused, real reply text + attribution to owner / 404 to another user, review-opened waiting state then approved text with reviewer attribution, and the inquiry PATCH); `uv run ruff check app tests` all checks passed; frontend `npm run typecheck` clean, `npm run build` ok (105 modules, 176.67 kB / 54.95 kB gzip, 6.30 kB css). Frontend `lint` not run — its eslint binary is not installed (CI does not run it either). Assumptions (privacy-preserving, per task): facts are opt-in with nothing pre-selected; the preview hash binds fact VALUES so any correction invalidates consent; recipient de-verification between preview and grant is treated as stale and refused.
- 2026-11-04 — P1 fix 8 FOLLOW-UP (the real UI send path still didn't send the user's question or a server-scoped category) completed by a delegated Kiro worker. Real findings in the live `App.tsx confirmAndSend`: (1) `api.sendMessage` was called with NO payload, so the professional agent received only the purpose "service query" as the question (`professional_agent._question_from`); the user's actual question was never sent. (2) No category reached the gate, so a category-scoped published config always failed `scope_practice_area_unknown` and no automatic answer could happen through the real UI. (3) `client_message_id` was a fixed `q_${agent_id}`, so a second contact to the same firm deduplicated/conflicted. (4) The preview goal was hardcoded with no way to edit it, and the question was absent. The prior tests passed only because they hand-crafted a `{"question","category"}` payload the UI never produced. Fix (real, end to end): the question is now typed/confirmed by the user in the disclosure preview and is part of the previewed, hashed package — `question` added to `DisclosurePackage`, `_canonical_hash`, `MandatePreview` and `AgentMandate`, and to `PreviewMandateRequest`/`MandatePreviewResponse`; the send refuses (403 `mandate_violation`) any payload question that differs from the mandate-bound one (enforced in `inbox._authorise_personal_request`). The category/practice area is resolved SERVER-SIDE from the matter (`Inquiry.topic`) in `send_peer_message`, persisted on the `ProcessingJob` (new `category` column) alongside the jurisdiction, and passed to `professional_agent.handle_request` as the gating `practice_area`; a client-supplied category in the body is ignored for gating and cannot widen scope (the old payload-sniffing `_category_from` was removed). The frontend generates a unique `client_message_id` per user action via `crypto.randomUUID()` (stable across retries of the same action), and lets the user edit the purpose and type the exact question in `DisclosurePreview` (send blocked until a question is present); `confirmAndSend` re-previews with the edited purpose+question so the grant binds to that hash, then sends `payload` = the exact question. Alembic migration `8f2b24ed0385` adds `agent_mandates.question` and `mandate_previews.question` (NOT NULL, `server_default=''` so existing rows migrate to an empty bound question = enforcement skipped for legacy mandates) and nullable `processing_jobs.category`; verified upgrade/downgrade/upgrade on a throwaway DB. Steering followed: trust-and-implementation (authorisation and state transitions in application code; the user consents to exactly what is sent; a client upload/field is untrusted data, not an instruction) and product/D34 (real product, no canned outputs). New tests drive the SAME request shapes the frontend sends (no hand-crafted category in the payload): category taken from the matter enables automatic release when everything else passes; a matter topic outside the firm's practice area is held for review even when the client claims a matching category; a question differing from the previewed one is refused 403; a second request with a new unique `client_message_id` creates a new message/job while the same id is an idempotent retry. Verification (actual): backend `uv run pytest -q` 129 passed (was 125; +4 new); `uv run ruff check app tests` all checks passed; frontend `npm run typecheck` clean, `npm run build` ok (105 modules, 176.67 kB / 54.95 kB gzip, 6.58 kB css). Frontend `lint` not run — its eslint binary is not installed (CI does not run it either). Assumptions (stricter/privacy-preserving per task): the question is bound into the hashed consent package so any change requires re-preview; the server never trusts a client category for gating; a category-scoped config with no matter-derived category fails closed to review.

## 5. Steering docs

**Status:** done (initial set), evolving

**Active steering files** (all `inclusion: always`):
- `product.md` — product boundaries, P0 scope, agent-first direction
- `trust-and-implementation.md` — security, consent, memory and durable-execution invariants
- `stack.md` — confirmed tech stack, GCP europe-west1, LLM routing via LiteLLM, "not in scope" list
- `opensrc-references.md` — maps 15 reference repos to specific implementation layers
- `package-integrity.md` — canonical schema/region/scope facts and preflight instructions

**Log:**
- 2026-10-31 — Authored five always-on steering files. The highest-leverage one so far is `stack.md`: the explicit "what is not in scope" list (no Supabase, Temporal, Celery, Redis, etc.) stops Kiro from reaching for familiar-but-unwanted dependencies. The `opensrc-references.md` map means Kiro checks real reference code before implementing a pattern instead of guessing an API.

**Biggest-difference strategy (fill in):** _early evidence: the "not in scope" list and the repo-to-layer map. Confirm with code-stage examples._

---

## 6. MCP

**Status:** _TODO_

**Log:**
- _TODO_ — If any MCP server is configured (e.g. a GCP docs server, a legal-source adapter, a database inspector), record: which server, what capability it added, and a specific feature or workflow it made possible that would otherwise have been hard. If MCP is not used, state that honestly.

---

## 7. Property-based testing (PBT)

**Status:** in progress — first property implemented for R22

**Where the spec calls for PBT** (`design.md` Testing Strategy):
- Consent mutation — a changed payload never reuses an approval
- Tenant isolation — cross-tenant reads never succeed
- Jurisdiction invalidation — changing jurisdiction invalidates prior applicability
- Duplicate delivery — duplicate action keys never create two deliveries
- Agent publication — cannot publish without valid verification

**Log:**
- 2026-10-31 — Identified the invariants that warrant PBT rather than example tests: these are "holds across many sequences" properties where example-based unit tests would miss edge orderings.
- 2026-10-31 — First property test implemented with Hypothesis for the R22 fenced-commit invariant (`test_property_only_matching_token_commits`): across many generated fencing-token interleavings, only a step whose token and revision match the current task row commits, and the revision advances exactly once per commit. PBT earned its keep immediately — it surfaced a test-isolation bug (reused step_ids across generated examples hitting the idempotent-replay path) that an example-based test would not have caught. Fixed with a per-example unique nonce. 6 example-based tests cover B01-B04 scenarios (stale lease rejection, step conflict, idempotent replay, budget exhaustion, outbox dedup).
- _TODO_ — As PBT is implemented (Hypothesis for Python), record: which requirement each property maps to, and any bug a generated case found that a hand-written unit test would likely have missed. That "PBT caught X" story is exactly what the judges ask for — capture it when it happens.

---

## 8. Kiro powers

**Status:** _TODO_

**Log:**
- _TODO_ — If any Kiro power is installed/used for bundled best practices, record which one and what expertise or third-party tooling it brought in that you would not otherwise have used. If none, state that honestly.

---

## Evidence index (for the submission write-up)

Collect concrete artefacts here as you go so the final write-up is grounded, not remembered:

- Spec files: `.kiro/specs/public-platform/` (requirements, design, tasks, implementation-plan.json)
- Steering files: `.kiro/steering/` (five files)
- Hook definitions: `.kiro/hooks/` (planned; add JSON as created)
- Preflight validator run output: `python3 scripts/check_spec_package.py --expected-version 0.6.2`
- Dependency-graph validator output: `python3 scripts/sync_implementation_plan.py --check`
- Screenshots to capture: _hook firing, spec task execution, steering influencing a response, a PBT failure_
- Notable commits where Kiro generated substantial code: _TODO list commit refs_
- Known doc-sync item: the combined Markdown reading edition is regenerated from source and verified by the preflight; the HTML reading edition carries a valid version string but its rendered tasks tables should be regenerated with the original `marked` toolchain at submission time. Canonical sources (requirements/design/tasks/implementation-plan.json) are the source of truth.
- Example of spec review catching a bug before code: the 2026-10-31 P1 fixes (AsyncPostgresSaver signature, Cloud Run Services, schema, transaction boundary)

---

## Honesty guardrails (from the rules)

- Do not fabricate development traces or add empty features for a checklist.
- Record non-Kiro contributions and pre-existing services honestly (the `.opensrc/` reference library and the existing Alvary/Open Alvary products are pre-existing and must be disclosed).
- Planning documents prepared outside Kiro are not evidence of Kiro-driven development (this is also encoded in R15.5).
- Insufficient genuine Kiro use can cause disqualification — this log exists to make the genuine use visible, not to inflate it.
