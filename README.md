# Recourse

> A multi-agent legal network where persistent personal legal agents and independently owned lawyer or firm agents converse with people and with each other — researching law, explaining findings, providing source-grounded advice and pursuing authorised goals across sessions through durable tasks and controlled long-term memory.

**Kiroween 2026 submission** · Category: Frankenstein (proposed, confirm at submission) · Demo and live deployment pending · [Disclosure](docs/SUBMISSION-DISCLOSURE.md)

---

## What this is

People seeking legal help often don't know where to start, which jurisdiction applies, or how to prepare. Lawyers receive incomplete, decontextualised inquiries and spend time on repeat intake. This platform connects them through a network of AI agents that remember, coordinate and hand off — transparently, with source citations and user consent at every step.

The core is not a chatbot with a directory. It's a network: a user's personal agent can hold a legal conversation across multiple sessions, remember confirmed facts with provenance, grant a bounded mandate to contact two independent professional agents, and resume work after the browser closes and a worker restarts — without losing state or sending duplicate requests.

## Key capabilities (P0 first build)

This list defines the P0 scope; it is not a claim that every capability is
implemented or deployed. See the [backend implementation and verification notes](backend/README.md)
for current behavior and limits, and the [task checklist](.kiro/specs/public-platform/tasks.md)
for the remaining integration and release gates.

- **Persistent personal legal agent** — stable identity across sessions, matter-scoped memory, source-grounded research and explanation, scoped advisory responses
- **Almost-autonomous professional agents** — lawyer or firm agents that complete eligible workflows under versioned delegation policies, with explicit human decisions for exceptions
- **Create your agent through conversation** — describe desired work, answer focused questions, simulate behaviour, refine through chat and explicitly publish without writing code or prompts
- **Authenticated agent-to-agent network** — typed peer messages, named-recipient mandates, attributed replies and inline clarification without per-packet approvals
- **Controlled long-term memory** — provenance-preserving facts, user correction and forgetting, cross-session recall, cross-matter isolation
- **Durable long-running tasks** — checkpoints, worker-restart recovery, pause/resume/cancel, wait without continuous model generation
- **Source-linked guidance** — retrieval filtered to permitted corpus, claim-level citations, coverage gaps returned honestly
- **Legal research and contract advice** — private PDF/DOCX/page-image review, clause-level evidence, actual Open Alvary retrieval/currentness contracts, fact-specific assessments and opinion drafts with clear release rules
- **Consent-first sharing** — immutable share packages, recipient + payload-hash bound approval, idempotent delivery

## Tech stack

TypeScript · React · Python FastAPI · PostgreSQL · object storage · managed auth · durable task workers

See [`docs/04-architecture-and-data.md`](docs/04-architecture-and-data.md) for the full architecture.

## How to run

Start with the [backend setup](backend/README.md#local-setup), which starts local
PostgreSQL/pgvector, installs the locked Python dependencies, applies migrations
and runs the API on port 8099. In a second terminal, install the frontend with
`npm ci` in `frontend`, configure its `.env` from `.env.example`, then run
`npm run dev`. Vite serves the UI on port 5173 and proxies API requests locally.

Configure real Clerk backend settings and the matching frontend publishable key;
missing authentication fails closed. Provider credentials and current approved
regional model rates are separate requirements. Mock providers and test tokens
belong only to isolated development/tests, not staging or production.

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
Cloud SQL IAM connection, private worker and Firebase Hosting configuration.
Actual cloud deployment, authenticated integration checks, legal coverage and
release approval remain pending. The docs and `.kiro` directory preserve the
complete specification and Kiro usage record.

## Start implementation in Kiro

Begin with [KIRO_START_HERE.md](KIRO_START_HERE.md) and run `python3 scripts/check_spec_package.py --expected-version 0.6.2`. This verifies the complete versioned handoff, including documents 09–11 and hidden `.kiro` files. Open `recourse` as the project root. Read the [requirements](.kiro/specs/public-platform/requirements.md), [design](.kiro/specs/public-platform/design.md), [task prerequisites and milestones](.kiro/specs/public-platform/tasks.md), stack steering and documents 09–11. The canonical [implementation plan](.kiro/specs/public-platform/implementation-plan.json) preserves all P0 scope and separates fixture development from live release authority.

From this project root, run `python3 scripts/sync_implementation_plan.py --check`. After a reviewed dependency change, run the script without `--check` to regenerate the tables in tasks.md. It validates task coverage, acyclicity and milestone/release gates; it does not run application or legal-quality tests.

Start with 1.2, then its ready configuration/scope tasks. Build the real application throughout: M2 integrates the durable agent network, M4 completes full P0 integration with live source/model/identity checks, M6/M7 govern pilot and autonomous activation, and M5 records that evaluated real application afterward. No separate demo implementation or mock runtime outcomes. Keep test doubles in automated tests and action-free builder simulations. Do not remove P0 features to make a milestone pass.

## Project structure

```
.kiro/
  specs/public-platform/   ← Kiro spec (requirements, design, tasks)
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

Version 0.6.2 adds a complete Kiro handoff, root-independent preflight and SHA-256 inventory. It requires the real application and records it after live integration checks and authorised category activation. Labelled sample client data uses normal permissions; no separate demo implementation or account is required. All P0 scope and existing approval gates remain; dependencies now enforce real integration before acceptance and activation before the recording.

Version 0.6.1 records industry research and model-improvement guidance. P0 scope, task dependencies, release gates and the selected stack remain unchanged; training and new personalization features are proposals only.

Version 0.6 reconciles worker Services and the Belgium region, separates development tuning from frozen release tests, and replaces stage lists with explicit prerequisites and M0–M7 milestones. All P0 scope remains required.

Version 0.5 closed seven critical-review gaps, adds FR30–FR36 / R22–R28 and B01–B28, and specifies independently reviewed category fixtures. It upgrades the assessment contract to version 2. Implementation and live activation remain outstanding.

Version 0.4 added the inspected Open Alvary integration and complete legal research/document-to-opinion workflow. Private document review is core P0, with citations to both uploaded clauses and the law. It builds on version 0.3's conversational agent builder and delegation policies. These are design requirements; the application and acceptance scenarios remain to be implemented, and live corpus coverage remains an activation gate. The combined Markdown and HTML reading editions are generated snapshots of the editable documents and Kiro specifications.

## Kiro usage

This project is built using [Kiro](https://kiro.dev) spec-driven development. The `.kiro/` directory is committed and visible as required by Kiroween 2026 rules.

**Spec:** The [`public-platform` spec](.kiro/specs/public-platform/) drives implementation. Requirements, design decisions and task breakdowns were authored collaboratively with Kiro and are updated as the build progresses.

**Steering:** [`product.md`](.kiro/steering/product.md) preserves product scope; [`trust-and-implementation.md`](.kiro/steering/trust-and-implementation.md) enforces security, consent, memory and durable execution; [`stack.md`](.kiro/steering/stack.md) records the selected stack; [`package-integrity.md`](.kiro/steering/package-integrity.md) verifies the handoff. [`opensrc-references.md`](.kiro/steering/opensrc-references.md) supplies implementation references when applicable.

**Hooks:** Hook definitions are planned for citation integrity, tenant-isolation tests and security pattern checks. See [`.kiro/hooks/`](.kiro/hooks/) for the planned hook inventory. Hooks will be created as each development phase begins — the directory exists but no hooks are active yet.

The running Kiro usage record is [KIRO_USAGE.md](KIRO_USAGE.md); the final write-up will be drawn from it. Pre-existing services and work, open-source dependencies and outside contributions are disclosed in [docs/SUBMISSION-DISCLOSURE.md](docs/SUBMISSION-DISCLOSURE.md).

## Product boundaries

- **Open Alvary** (`open.alvary.ai`) — public legal data foundation used as a retrieval source. Source access, rights and covered jurisdictions are confirmed before any public legal answer depends on it.
- **Alvary** (`alvary.ai`) — existing professional workspace for research, drafting and firm workflows. This platform exposes a compatible intake handoff but does not rebuild billing, trust accounting or litigation tooling.
- **This platform** — the public-facing persistent agent network. No production integration with either product is assumed without a confirmed contract.

## Disclaimer

This is a design foundation and work-in-progress build. It does not claim to provide legal advice, represent lawyers or guarantee source coverage. Demo and fixture content is clearly labelled. Real professional participation requires verified consent.

## License

[MIT](LICENSE) — © 2026 Ijidai Lassa
