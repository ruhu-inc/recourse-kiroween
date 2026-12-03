# Recourse

> A multi-agent legal network where persistent personal legal agents and independently owned lawyer or firm agents converse with people and with each other — researching law, explaining findings, providing source-grounded advice and pursuing authorised goals across sessions through durable tasks and controlled long-term memory. The specification also defines a third type, legal agents that belong to each lawyer or firm and do the legal work for that firm's professional agent (M8–M10); its records, APIs, work plans and UI are scaffolded in code without an autonomous worker runner yet.

**Kiroween 2026 submission** · Category: Frankenstein (proposed, confirm at submission) · Staging deployed; release, evaluation and pilot gates pending · [Disclosure](docs/SUBMISSION-DISCLOSURE.md)

---

## What this is

People seeking legal help often don't know where to start, which jurisdiction applies, or how to prepare. Lawyers receive incomplete, decontextualised inquiries and spend time on repeat intake. This platform connects them through a network of AI agents that remember, coordinate and hand off — transparently, with source citations and user consent at every step.

The core is not a chatbot with a directory. It's a network: a user's personal agent can hold a legal conversation across multiple sessions, remember confirmed facts with provenance, grant a bounded mandate to contact two independent professional agents, and resume work after the browser closes and a worker restarts — without losing state or sending duplicate requests.

## Key capabilities (P0 first build)

This list defines the P0 scope. The P0 core is built and deployed to staging on Cloud Run and Firebase Hosting (see [`infra/cloud-run/README.md`](infra/cloud-run/README.md) and `backend/evidence/gate-*.json`), while live Clerk sign-in, end-to-end worker restart recovery, evaluation datasets, pilot approvals and release gates remain open. See the [backend implementation and verification notes](backend/README.md)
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

Unscheduled post-P0 specs (`legal-agents`, `billing`). Legal-agent records, APIs, work plans and UI scaffolding (M8–M10) are built in code without an autonomous legal-agent worker runner yet; billing core models, APIs and a provider adapter seam are built without a live payment processor and remain off by default. Neither is evaluated or enabled for live release; see [document 13](docs/13-legal-agents-and-professional-coordination.md).

- **Legal agents that belong to the firm** — each lawyer or firm has its own autonomous work agents for legal research, document and contract review, summaries, comparison, drafting and citation checks; the platform supplies and runs the capability, and the firm owns the agents, their memory of its matters and their work
- **Professional agents as the firm's representatives** — the only agents that engage users, the firm's people and other agents; they decide what work is needed, hand it to the firm's legal agents as a typed work order and serve the result
- **Built in, not migrated** — in P0 the same worker role is the existing research and document pipeline, so owners never migrate an agent; every verified, published professional agent gets its legal agents on the same durable task tree, with the firm's own budget and pause, steer and cancel controls
- **No new authority, no bypass, one approval** — a legal agent works only inside the authority the professional agent already holds for that matter; its output reaches a client only through the existing gates, and the lawyer approves the exact reply once, beside the work it came from
- **Phased catalogue** — tracked-change export with the first six task types; then bulk review and open-web research; then negotiation and filing, where the legal agent prepares and the professional agent or a person is the only one who speaks to the other side or the court

## Tech stack

TypeScript · React · Python FastAPI · PostgreSQL · object storage · managed auth · durable task workers

See [`docs/04-architecture-and-data.md`](docs/04-architecture-and-data.md) for the full architecture.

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
Staging services are deployed and partial live checks (Vertex AI primary model, Open Alvary read-only adapter, private worker reconcile and GCS posture) are recorded in `backend/evidence/gate-*.json`; live Clerk sign-in, end-to-end Cloud Tasks wake/restart recovery, Bedrock access, frozen evaluation datasets, pilot approvals and release approval remain pending. The docs and `.kiro` directory preserve the
complete specification and Kiro usage record.

## Start implementation in Kiro

Begin with [KIRO_START_HERE.md](KIRO_START_HERE.md) and run `python3 scripts/check_spec_package.py --expected-version 0.9.0`. This verifies the complete versioned handoff, including the seventeen specs, the docs and hidden `.kiro` files. Open `recourse` as the project root. Start with the [roadmap spec](.kiro/specs/roadmap/) (milestones M0–M7, release gates, cross-spec dependencies and the old-spec trace), then read the feature spec you are working in (each has `requirements.md`, `design.md` and `tasks.md`) and the stack steering. The canonical [plan](.kiro/specs/roadmap/implementation-plan.json) preserves all P0 scope and separates fixture development from live release authority.

From this project root, run `python3 scripts/sync_implementation_plan.py --check`. It validates every spec's task list and dependency graph and the roadmap plan (specs, cross-spec edges, milestone order); it does not run application or legal-quality tests.

Pick ready tasks from the feature specs' dependency graphs and the roadmap. Build the real application throughout: M2 integrates the durable agent network, M4 completes full P0 integration with live source/model/identity checks, M6/M7 govern pilot and autonomous activation, and M5 records that evaluated real application afterward. No separate demo implementation or mock runtime outcomes. Keep test doubles in automated tests and action-free builder simulations. Do not remove P0 features to make a milestone pass. Legal agents (M8–M10) and billing are drafted, unscheduled specs (`legal-agents`, `billing`); their records, APIs and UI scaffolding exist in code (without an autonomous legal-agent runner or live payment processor), and no P0 task depends on them.

## Project structure

```
.kiro/
  specs/                   ← 17 Kiro specs (16 feature specs + roadmap); roadmap/ holds the plan
  steering/                ← Product and trust constraints for Kiro
  hooks/                   ← Planned Kiro hooks (not yet active)
docs/
  01-product-specification.md
  02-experience-and-workflows.md
  03-agents-and-trust.md
  04-architecture-and-data.md
  05-delivery-and-validation.md
  06-research-and-decisions.md
  07-agent-network-memory-and-runtime.md
  08-agent-protocol-and-runtime-contracts.md
  09-professional-autonomy-and-agent-builder.md
  10-legal-research-advice-and-documents.md
  11-build-readiness-and-enforcement.md
  12-industry-lessons-and-model-improvement.md
  13-legal-agents-and-professional-coordination.md
  14-agent-handles.md
  15-specialist-agents-and-subscriptions.md
```

## Reading order

1. [`docs/01-product-specification.md`](docs/01-product-specification.md) — strategy, users, scope, functional requirements
2. [`docs/02-experience-and-workflows.md`](docs/02-experience-and-workflows.md) — screens, journeys, copy, states
3. [`docs/03-agents-and-trust.md`](docs/03-agents-and-trust.md) — agent contracts, authority, citations, evaluation
4. [`docs/04-architecture-and-data.md`](docs/04-architecture-and-data.md) — services, entities, permissions, APIs
5. [`docs/05-delivery-and-validation.md`](docs/05-delivery-and-validation.md) — delivery sequence, launch gates, metrics
6. [`docs/06-research-and-decisions.md`](docs/06-research-and-decisions.md) — competitive evidence, decisions, open questions
7. [`docs/07-agent-network-memory-and-runtime.md`](docs/07-agent-network-memory-and-runtime.md) — multi-agent model, memory, mandates, execution
8. [`docs/08-agent-protocol-and-runtime-contracts.md`](docs/08-agent-protocol-and-runtime-contracts.md) — message, identity, task, API contracts
9. [`docs/09-professional-autonomy-and-agent-builder.md`](docs/09-professional-autonomy-and-agent-builder.md) — delegation policies, conversational creation, complete professional workflow and acceptance scenarios
10. [`docs/10-legal-research-advice-and-documents.md`](docs/10-legal-research-advice-and-documents.md) — actual Open Alvary integration, private documents/contracts, research/advice workflow, dual citations and answer/clarification/review decisions

11. [`docs/11-build-readiness-and-enforcement.md`](docs/11-build-readiness-and-enforcement.md) — fenced runtime commits, advisory admission, conflict screening, selected readings, builder coverage, lawyer-added sources and omission-sensitive gates

12. [`docs/12-industry-lessons-and-model-improvement.md`](docs/12-industry-lessons-and-model-improvement.md) — sourced industry lessons, research diagnostics, proposed playbooks/preferences and fine-tuning decision/data rules

13. [`docs/13-legal-agents-and-professional-coordination.md`](docs/13-legal-agents-and-professional-coordination.md) — post-P0 legal agents: three agent types, work-order handoff, inherited authority, serving output through existing gates, budgets, human control and acceptance scenarios

Version 0.8.0 applies three owner-approved changes to the legal-agent design (D47–D49). Legal agents belong to each lawyer or firm, with firm-owned memory, on a platform-supplied capability. The handoff is built in from P0 — the existing pipeline is the built-in legal worker — so no owner migrates an agent and evaluation evidence carries forward with an unchanged pipeline. The lawyer approves the exact client reply once; there is no separate work-product sign-off. This rewrites P0 wording without changing any P0 criterion, task or gate. Design only.

Version 0.7.1 records the owner's decision that legal agents should also do bulk review, tracked-change export, open-web research, negotiation and filing, phased rather than all at once. It revises D44, adds D46, FR45–FR46 / R37–R38, LA25–LA36, tasks 12.11–12.17 and milestones M9 and M10, and states the authority, review and safety conditions each capability needs. Work product still reaches a client only through the existing gates. Design only; P0 is unchanged.

Version 0.7.0 specifies legal agents as a third agent type and recasts professional agents as communicators and coordinators. It adds document 13, FR37–FR44 / R29–R36, LA01–LA24, decisions D40–D45, task group 12 and milestone M8. Legal agents are platform-operated, callable only by verified, published professional agents, bounded by the authority that agent already holds, and their output reaches a client only through the existing gates. This is design: no legal agent is built or enabled. P0 scope, R01–R28, all 92 P0 tasks, their dependencies and M0–M7 are unchanged; M8 follows P0.

Version 0.6.2 adds a complete Kiro handoff, root-independent preflight and SHA-256 inventory. It requires the real application and records it after live integration checks and authorised category activation. Labelled sample client data uses normal permissions; no separate demo implementation or account is required. All P0 scope and existing approval gates remain; dependencies now enforce real integration before acceptance and activation before the recording.

Version 0.6.1 records industry research and model-improvement guidance. P0 scope, task dependencies, release gates and the selected stack remain unchanged; training and new personalization features are proposals only.

Version 0.6 reconciles worker Services and the Belgium region, separates development tuning from frozen release tests, and replaces stage lists with explicit prerequisites and M0–M7 milestones. All P0 scope remains required.

Version 0.5 closed seven critical-review gaps, adds FR30–FR36 / R22–R28 and B01–B28, and specifies independently reviewed category fixtures. It upgrades the assessment contract to version 2. Implementation and live activation remain outstanding.

Version 0.4 added the inspected Open Alvary integration and complete legal research/document-to-opinion workflow. Private document review is core P0, with citations to both uploaded clauses and the law. It builds on version 0.3's conversational agent builder and delegation policies. These are design requirements; the application and acceptance scenarios remain to be implemented, and live corpus coverage remains an activation gate. The combined Markdown and HTML reading editions are generated snapshots of the editable documents and Kiro specifications.

## Kiro usage

This project is built using [Kiro](https://kiro.dev) spec-driven development. The `.kiro/` directory is committed and visible as required by Kiroween 2026 rules.

**Spec:** The [per-feature specs](.kiro/specs/) (start with the [roadmap](.kiro/specs/roadmap/)) drive implementation. Requirements, design decisions and task breakdowns were authored collaboratively with Kiro and are updated as the build progresses.

**Steering:** [`product.md`](.kiro/steering/product.md) preserves product scope; [`trust-and-implementation.md`](.kiro/steering/trust-and-implementation.md) enforces security, consent, memory and durable execution; [`stack.md`](.kiro/steering/stack.md) records the selected stack; [`package-integrity.md`](.kiro/steering/package-integrity.md) verifies the handoff. [`opensrc-references.md`](.kiro/steering/opensrc-references.md) supplies implementation references when applicable.

**Hooks:** Hook definitions are planned for citation integrity, tenant-isolation tests and security pattern checks. See [`.kiro/hooks/`](.kiro/hooks/) for the planned hook inventory. Hooks will be created as each development phase begins — the directory exists but no hooks are active yet.

The running Kiro usage record is [KIRO_USAGE.md](KIRO_USAGE.md); the final write-up will be drawn from it. Pre-existing services and work, open-source dependencies and outside contributions are disclosed in [docs/SUBMISSION-DISCLOSURE.md](docs/SUBMISSION-DISCLOSURE.md).

## Product boundaries

- **Open Alvary** (`open.alvary.ai`) — public legal data foundation used as a retrieval source. Source access, rights and covered jurisdictions are confirmed before any public legal answer depends on it.
- **This platform** — the public-facing persistent agent network. No production integration is assumed without a confirmed contract.

## Disclaimer

This is a design foundation and work-in-progress build. It does not claim to provide legal advice, represent lawyers or guarantee source coverage. Demo and fixture content is clearly labelled. Real professional participation requires verified consent.

## License

[MIT](LICENSE) — © 2026 Ijidai Lassa
