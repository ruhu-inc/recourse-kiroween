# Recourse

> A multi-agent legal network where persistent personal legal agents and independently owned lawyer or firm agents converse with people and with each other — researching law, explaining findings, providing source-grounded advice and pursuing authorised goals across sessions through durable tasks and controlled long-term memory. The specification also defines a third type, legal agents that belong to each lawyer or firm and do the legal work for that firm's professional agent (M8–M10); its records, APIs, work plans and UI are scaffolded in code without an autonomous worker runner yet.

**Kiroween 2026 submission** · Category: Frankenstein · Staging deployed; release, evaluation and pilot gates pending · [Disclosure](SUBMISSION-DISCLOSURE.md)

---

## Design documents

The product, architecture and protocol design documents (`docs/01` to `docs/15`, the design
system and the combined reading edition) are private to Ruhu, Inc. and are not in this
repository. References to `docs/NN` in code comments and specs point to them. Each feature's
requirements, design and tasks are public in [`.kiro/specs/`](.kiro/specs/).
`scripts/check_spec_package.py` verifies the full private package, so here it reports the
withheld files as missing; `scripts/sync_implementation_plan.py --check` runs as normal.

## What this is

People seeking legal help often don't know where to start, which jurisdiction applies, or how to prepare. Lawyers receive incomplete, decontextualised inquiries and spend time on repeat intake. This platform connects them through a network of AI agents that remember, coordinate and hand off — transparently, with source citations and user consent at every step.

The core is not a chatbot with a directory. It's a network: a user's personal agent can hold a legal conversation across multiple sessions, remember confirmed facts with provenance, grant a bounded mandate to contact two independent professional agents, and resume work after the browser closes and a worker restarts — without losing state or sending duplicate requests.

## Key capabilities (P0 first build)

This list defines the P0 scope. The P0 core is built and deployed to staging on Cloud Run and Firebase Hosting (see [`infra/cloud-run/README.md`](infra/cloud-run/README.md) and `backend/evidence/gate-*.json`), while a full signed-in browser check on staging, end-to-end worker restart recovery, evaluation datasets, pilot approvals and release gates remain open. See the [backend implementation and verification notes](backend/README.md)
for current behavior and limits, and the [roadmap](.kiro/specs/roadmap/design.md) (milestones, gates and
cross-spec dependencies) for the remaining integration and release gates.

- **Persistent personal legal agent** — stable identity across sessions, matter-scoped memory, source-grounded research and explanation, scoped advisory responses
- **Almost-autonomous professional agents** — lawyer or firm agents that complete eligible workflows under versioned delegation policies, with explicit human decisions for exceptions
- **Create your agent through conversation** — describe desired work, answer focused questions, simulate behaviour, refine through chat and explicitly publish without writing code or prompts
- **Authenticated agent-to-agent network** — typed peer messages, named-recipient mandates, attributed replies and inline clarification without per-packet approvals
- **Controlled long-term memory** — provenance-preserving facts, user correction and forgetting, cross-session recall, cross-matter isolation
- **Durable long-running tasks** — checkpoints, worker-restart recovery, pause/resume/cancel, wait without continuous model generation
- **Source-linked guidance** — retrieval filtered to permitted corpus, claim-level citations, coverage gaps returned honestly
- **Legal research and contract advice** — private PDF/DOCX/page-image review, clause-level evidence, actual Open Alvary retrieval/currentness contracts, fact-specific assessments and opinion drafts with clear release rules
- **Consent-first sharing** — immutable share packages, recipient + payload-hash bound approval, idempotent delivery

## Specified after P0: legal agents (milestones M8–M10) and billing

Unscheduled post-P0 specs (`legal-agents`, `billing`). Legal-agent records, APIs, work plans and UI scaffolding (M8–M10) are built in code without an autonomous legal-agent worker runner yet; billing core models, APIs and a provider adapter seam are built without a live payment processor and remain off by default. Neither is evaluated or enabled for live release; see document 13.

- **Legal agents that belong to the firm** — each lawyer or firm has its own autonomous work agents for legal research, document and contract review, summaries, comparison, drafting and citation checks; the platform supplies and runs the capability, and the firm owns the agents, their memory of its matters and their work
- **Professional agents as the firm's representatives** — the only agents that engage users, the firm's people and other agents; they decide what work is needed, hand it to the firm's legal agents as a typed work order and serve the result
- **Built in, not migrated** — in P0 the same worker role is the existing research and document pipeline, so owners never migrate an agent; every verified, published professional agent gets its legal agents on the same durable task tree, with the firm's own budget and pause, steer and cancel controls
- **No new authority, no bypass, one approval** — a legal agent works only inside the authority the professional agent already holds for that matter; its output reaches a client only through the existing gates, and the lawyer approves the exact reply once, beside the work it came from
- **Phased catalogue** — tracked-change export with the first six task types; then bulk review and open-web research; then negotiation and filing, where the legal agent prepares and the professional agent or a person is the only one who speaks to the other side or the court

## Tech stack

TypeScript · React · Python FastAPI · PostgreSQL · object storage · managed auth · durable task workers

See `docs/04-architecture-and-data.md` for the full architecture.

## How to run

Start with the [backend setup](backend/README.md#local-setup), which starts local
PostgreSQL/pgvector, installs the locked Python dependencies, applies migrations
and runs the API on port 8099. In a second terminal, install the frontend with
`npm ci` in `frontend`, configure its `.env` from `.env.example`, then run
`npm run dev`. Vite serves the UI on port 5173 and proxies API requests locally.

Sign-in uses Firebase Auth; missing authentication fails closed. Set these
before the first run:

| Where | Setting | Value |
|---|---|---|
| `backend/.env` | `FIREBASE_PROJECT_ID` | The Firebase project ID (for example `recourse-513902`). The API checks every ID token's issuer and audience against it. |
| `frontend/.env` (or `.env.development.local`) | `VITE_FIREBASE_API_KEY` | The web app's API key, from Firebase console → Project settings → Your apps. |
| | `VITE_FIREBASE_AUTH_DOMAIN` | `<project-id>.firebaseapp.com` |
| | `VITE_FIREBASE_PROJECT_ID` | The same project ID as the API's. |
| | `VITE_FIREBASE_APP_ID` | The web app's app ID (optional). |

In the Firebase console, enable the Email/Password and Google sign-in providers
and add `localhost` to the authorised domains. Provider credentials and current
approved regional model rates are separate requirements. Mock providers and test
tokens belong only to isolated development/tests, not staging or production.

Two things that catch people out locally:

- **Restart the web dev server after any dependency change** (`npm ci`,
  `npm install`, or pulling a branch that changes `frontend/package.json`).
  Vite's pre-bundled dependencies go stale and the running server serves a blank
  page ("504 Outdated Optimize Dep") until it is stopped and started again. If a
  restart isn't enough, delete `frontend/node_modules/.vite` and start it again.
- **Run `alembic upgrade head` after pulling** (`cd backend && .venv/bin/alembic
  upgrade head`). In development the API refuses to start when the database is
  not at the latest migration and says so, rather than failing every signed-in
  request. Deployed environments keep running and write a structured ERROR
  event, `database_schema_out_of_date`; set a log-based alert on that event
  (see "Database and container deployment prerequisites" in
  [backend/README.md](backend/README.md)).

Choose **For lawyers** to open individual or firm onboarding and the saved
conversational agent builder. Approve a private AI request allowance, describe a
workflow, and confirm its proposed interpretation. Supported components compile
into bounded delegation policies; unresolved requirements block publication. Run
the action-free simulation, then review the exact version before publication.
Assigned reviews, deadlines, quiet-hour reminders and original/current permission
ceilings are enforced at runtime. Firm team management separates editing,
publication and response review; professional verification and client permissions
remain separate gates. See the [builder implementation and limits](backend/README.md#professional-builder-and-firm-onboarding-7-november-2026).

The [deployment guide](infra/cloud-run/README.md) covers the shared Linux image,
Cloud SQL IAM connection, private worker with ClamAV sidecar and Firebase Hosting configuration.
Staging services are deployed and partial live checks (Vertex AI primary model, Open Alvary read-only adapter, private worker reconcile and GCS posture) are recorded in `backend/evidence/gate-*.json`; a full signed-in browser check, end-to-end Cloud Tasks wake/restart recovery, Bedrock access, frozen evaluation datasets, pilot approvals and release approval remain pending. The docs and `.kiro` directory preserve the
complete specification and Kiro usage record.

## Start implementation in Kiro

Begin with [KIRO_START_HERE.md](KIRO_START_HERE.md) and run `python3 scripts/check_spec_package.py --expected-version 0.9.0`. This verifies the complete versioned handoff, including the seventeen specs, the docs and hidden `.kiro` files. Open `recourse` as the project root. Start with the [roadmap spec](.kiro/specs/roadmap/) (milestones M0–M7, release gates, cross-spec dependencies and the old-spec trace), then read the feature spec you are working in (each has `requirements.md`, `design.md` and `tasks.md`) and the stack steering. The canonical [plan](.kiro/specs/roadmap/implementation-plan.json) preserves all P0 scope and separates fixture development from live release authority.

From this project root, run `python3 scripts/sync_implementation_plan.py --check`. It validates every spec's task list and dependency graph and the roadmap plan (specs, cross-spec edges, milestone order); it does not run application or legal-quality tests.

Pick ready tasks from the feature specs' dependency graphs and the roadmap. Build the real application throughout: M2 integrates the durable agent network, M4 completes full P0 integration with live source/model/identity checks, M6/M7 govern pilot and autonomous activation, and M5 records that evaluated real application afterward. No separate demo implementation or mock runtime outcomes. Keep test doubles in automated tests and action-free builder simulations. Do not remove P0 features to make a milestone pass. Legal agents (M8–M10) and billing are drafted, unscheduled specs (`legal-agents`, `billing`); their records, APIs and UI scaffolding exist in code (without an autonomous legal-agent runner or live payment processor), and no P0 task depends on them.

## Project structure

```
.kiro/
  specs/      17 Kiro specs (16 features and the roadmap)
  steering/   Eight steering files: product, trust, stack, access and release rules
  hooks/      Seven Kiro agent hooks
  agents/     Three custom Kiro agents
  powers/     The recourse-legal-research power
  settings/   MCP servers (Open Alvary, Firebase, Playwright)
backend/      FastAPI API, durable workers, tests
frontend/     React web app
mobile/       React Native and Expo app (in development)
packages/     Code and design tokens shared by web and mobile
infra/        Cloud Run deployment
kiro-runs/    Transcripts of Kiro custom agent and Kiro Crew runs
```

## Kiro usage

Recourse is built with [Kiro](https://kiro.dev), spec first, using Kiro IDE, Kiro CLI and Kiro Crew. The `.kiro/` directory is committed and visible as required by the Kiroween 2026 rules. An app this size (a web client, a mobile client, an API, background workers and 17 feature areas) needed more than one Kiro tool, so each has its own job.

| Kiro product | What it does here |
|---|---|
| **Specs** | [17 specs](.kiro/specs/) (16 features and the [roadmap](.kiro/specs/roadmap/)): 622 tasks in 92 waves, requirements in EARS form. `scripts/sync_implementation_plan.py --check` validates every task graph and CI runs it. |
| **Steering** | [Eight files](.kiro/steering/). Five always apply: [product](.kiro/steering/product.md), [trust rules](.kiro/steering/trust-and-implementation.md), [stack](.kiro/steering/stack.md), [reference patterns](.kiro/steering/opensrc-references.md) and [package facts](.kiro/steering/package-integrity.md). Two load by file match: [matter access](.kiro/steering/matter-access.md) for backend code and [frontend conventions](.kiro/steering/frontend-conventions.md) for web and mobile. One is manual: the [release checklist](.kiro/steering/release.md). |
| **Hooks** | [Seven hooks](.kiro/hooks/). On save: citation integrity, matter access, a stack-decision guard and the spec package check. After each spec task: tenant-isolation and consent tests. Before tool use: a check for hard-coded secrets and unsafe SQL. At session start: reference patterns. |
| **Custom agents** | [Three](.kiro/agents/), run in Kiro CLI: `access-reviewer`, `legal-research-checker` and `release-checker`. Transcripts are in [kiro-runs/](kiro-runs/). |
| **MCP** | [Three servers](.kiro/settings/mcp.json): Open Alvary (the law catalogue the app itself queries), Firebase and Playwright. |
| **Property-based testing** | Hypothesis properties for fenced task commits and for who may withdraw a lawyer-added source. |
| **Powers** | [`recourse-legal-research`](.kiro/powers/recourse-legal-research/): the Open Alvary MCP server, research rules and a citation-checking skill. |
| **Kiro Crew** | A delegated worker fixed four review findings; a scheduled nightly build taught us what not to schedule. |
| **Kiro memory** | Settled product decisions, scoped to this repository. |

Kiro was the main coding agent. We used all 9,000 Kiro credits we had (the 4,000 provided for Kiroween 2026 and the 5,000 a month of our Kiro Pro Max plan). When they ran out we carried on with another coding tool we subscribe to, working from the same Kiro specs and steering, and returned to Kiro when the subscription renewed. [KIRO_USAGE.md](KIRO_USAGE.md) is the dated log and marks each such session. Pre-existing services and work, open-source dependencies and outside contributions are disclosed in [SUBMISSION-DISCLOSURE.md](SUBMISSION-DISCLOSURE.md).

## Product boundaries

- **Open Alvary** (`open.alvary.ai`) — public legal data foundation used as a retrieval source. Source access, rights and covered jurisdictions are confirmed before any public legal answer depends on it.
- **This platform** — the public-facing persistent agent network. No production integration is assumed without a confirmed contract.

## Disclaimer

This is a design foundation and work-in-progress build. It does not claim to provide legal advice, represent lawyers or guarantee source coverage. Demo and fixture content is clearly labelled. Real professional participation requires verified consent.

## License

[MIT](LICENSE) — © 2026 Ruhu, Inc.
