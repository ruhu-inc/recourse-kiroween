# Agent platform: app review, callable agents, evaluation and staff admin (draft)

Status: draft, 1 December 2026. Written from a read of the backend, frontend,
infrastructure, specs and documents 11, 13 and 15, and from a read of Alvary
(`/Users/ijidailassa/projects/alvary`). Nothing here is built or scheduled.
Recommendations that change the package (a new spec, a new decision in
document 06) are marked **proposed** and need the owner's approval.

## 1. Summary

The specifications for agents are already thorough. Documents 11, 13 and 15
set out authority, work orders, gates, release thresholds and per-country
enablement better than most legal AI products do. The weakness is
underneath: the code cannot yet prove which pipeline produced an output, cannot
run an agent's work by itself, and gives one operator account all the power.

- **The runtime is strong.** Fenced leases, guarded step commits, an
  idempotent outbox, budget reserved before every model call, and release
  decisions made by validators rather than by the model. Keep all of it.
- **Legal agents are built as records, not as agents.** About 8,700 lines of
  M8–M10 service, model and API code exist (bulk review, web research,
  negotiation and filing included), but no worker runs a work order. A firm
  member posts the work product by hand, and it is stamped `ai_prepared=True`.
  The README and steering still say legal agents are "design only".
- **Evaluation is not bound to code.** The capability hash is computed from
  label strings such as `"prompts-v1"`, so editing a prompt changes nothing.
  Evaluation evidence is typed in by an operator and never checked against a
  stored run. The deployed-pipeline check exists but production never passes
  it a value.
- **Staff power is one boolean.** `OPERATOR_SUBJECTS` names one Clerk subject.
  That person can verify lawyers, approve categories and suspend agents, with
  no second person, no step-up and no append-only record. The operator console
  ships inside every user's bundle.
- **There is one environment.** Production traffic runs with
  `ENVIRONMENT=staging` on the production domain and Clerk instance. There is
  nowhere to qualify an agent release before people see it.

Alvary's lesson is the same in both directions: it built 17 agents, durable
queues and plan approval, then measured 1 of 15 tasks passing; and its
evaluation evidence was bound to versions only in commit messages. Recourse
should build the evaluation store and the staff release path **before** it
builds more agents.

## 2. Review of the app

### What is built

| Area | State |
|---|---|
| Durable runtime (jobs, leases, step ledger, outbox, reconcile) | Built and well tested |
| Model budget (reserve, settle, uncertain, repair, dispute) | Built; about 4,500 lines across 11 modules |
| Personal agent chat | Built. Two-node graph with a hard-coded prompt; it never cites law itself (`agents/conversation.py:47` passes `has_sources=False`) |
| Research run (the built-in legal worker) | Built. Plan, coverage, Open Alvary retrieval, currentness, `legal-assessment-2`, validators that override the model's outcome |
| Professional agent | Built. One model call answering from the firm's FAQs and services; does not call research; release decided by `services/release_gate.py` |
| Advisory category lifecycle | Built. Typed evidence, two approvers, hash-bound approvals, immutable receipts (`services/advisory_category.py`) |
| Legal agents M8–M10 | Records, routes and screens built; **no runner**; work product posted by people |
| Harvey LAB benchmark | Built as a CLI with its own prompts; does not exercise the production pipeline (`benchmarks/harvey_lab/runner.py:37, 261`) |
| Specialist agents and subscriptions (document 15) | Spec only |
| Operator console | Built inside the user app; works by pasting IDs; can suspend capabilities but not enable them |

### Findings, in priority order

**Fix before any agent is released to anyone.**

1. **Capability and pipeline hashes are labels.** `compute_capability_hash`
   (`services/legal_agents.py:178`) hashes strings like `"prompts-v1"`, set
   at `:318–331`. Prompts are inline constants in seven modules
   (`personal_agent.py`, `professional_agent.py`, `research/planning.py`,
   `research/assessing.py`, `extraction.py`, `translation_work.py`,
   `billing.py`). `expected_pipeline_hash` is never passed in production
   (`professional_agent.py:566`), so `deployed_pipeline_hash_mismatch` cannot
   fire. Document 13's rule "a changed version is exact-reviewed" cannot be
   enforced today.
2. **Evaluation evidence is self-asserted.** `_normalise_evaluation_evidence`
   (`services/advisory_category.py:127–200`) accepts operator-supplied
   `dataset_hash`, `run_hash` and `gate_results{passed}` without resolving them
   to a stored run. Alvary's review found the same flaw (its A1: a stub
   `passed: True` and request-supplied hashes).
3. **Work product can be posted by a person and labelled AI work.**
   `POST /v1/legal-work-orders/{id}/complete` (`api/legal_agents.py:422`) takes
   the body, evidence, validation results and self-reported token and cost
   figures from any firm member with review, edit or publish permission. The
   body is not validated against `legal-assessment-2`. Either restrict this
   route to the runner's service identity, or label hand-posted work
   `human_authored`.
4. **Verification has no state machine.** `decide_verification`
   (`services/professional_service.py:507`) flips any record to verified or
   rejected with no state check, reason, history or default expiry. Because
   category approval counts verified lawyers, one operator can verify two
   accounts and satisfy `MIN_APPROVERS=2`. The approver roster is counted but
   not enforced at approval, and `required_function` is never checked
   (`advisory_category.py:370, 448–490, 599–650`).
5. **Cross-tenant read of admission decisions.**
   `GET /v1/operator/advice-admissions/{id}` (`api/advisory.py:298`) is open to
   any verified lawyer through `_operator_or_approver`, and returns predicates,
   per-issue routing and authority for other people's matters. The ID is hard
   to guess, but access should be scoped to the category's approvers or to staff.
6. **Two model paths skip the budget ledger.** Grounded research
   (`api/grounded_research.py:168`) and `execute_web_research`
   (`services/legal_agents_phases.py:1766`) call Gemini in the API process,
   outside `TaskModelProvider`, allowances and `ModelCall`. Every metered,
   paid agent must spend through the ledger.
7. **One environment.** `infra/cloud-run/api-service.yaml:36, 60–63`.
   `deploy-release.sh` also builds the frontend from the working tree with
   `vite build` (no `tsc`, no clean-tree check), so uncommitted work can ship.

**Status of 1–7 (branch `fix/agent-release-blockers`, 1 December 2026, not merged).**

- 1: done. `app/research/pipeline_identity.py` hashes the configured models,
  the prompt texts and the source of the validator, retrieval, extraction and
  orchestration modules. Professional admission passes it as
  `expected_pipeline_hash`. Legal-agent capabilities are registered from it,
  and enabling or admitting work on a version that is not the deployed code is
  refused (`capability_not_deployed`). Staff read the current hash at
  `GET /v1/operator/pipeline-identity`.
- 2: interim. New table `evaluation_runs`. Runs are recorded only from a
  results file with `python -m app.services.evaluation_runs`, on the deployed
  pipeline. The server checks each case (two different reviewers) and computes
  the run hash and the section 7 gates. Activation needs the evidence to name a
  stored passing run with identical gates, and the deployed pipeline. The case
  results still come from that file; the evaluation store in section 4
  replaces it.
- 3: done. Work posted through the API is labelled human-authored, and the
  person's token and cost figures are dropped. Only the future runner passes
  `prepared_by=PREPARED_BY_AGENT`.
- 4: done, except for a second person. Verification is now
  pending → verified | rejected, then verified → revoked, with an append-only
  `verification_decisions` history, a reason for each rejection and
  revocation, a default one-year expiry, and no decisions on the operator's own
  profile or firm. Approvals now need the approver on the category roster with
  the right review function and still verified at the transition. The operator
  making a transition cannot also count as an approver. One operator can still
  verify two lawyers; only a second staff member (section 5) closes that.
- 5: done. Admission decisions are readable by staff, or by a currently
  verified approver on that category's roster.
- 6: guarded. Deployments refuse `WEB_GROUNDING_ENABLED` (it is off in
  production today). Metering grounding means making it a task-bound job; that
  belongs with the job-kind registry (finding 8).
- 7: partly done. `deploy-release.sh` refuses a dirty tree and runs `tsc -b`.
  A separate staging project is still an owner decision.

**Fix before building agent runners.**

8. **Adding a job kind touches about 17 files.** `ProcessingJob` has one
   nullable foreign key per kind, a growing check constraint, duplicated SQL
   joins and if/elif dispatch (`models/durable.py:460–495`,
   `workers/processor.py:147, 285, 394–430`). The translation work shows the
   cost. A job-kind registry should come before any work-order runner.
9. **No tool calling.** The provider protocol has no tools
   (`llm/base.py:83–116`); `allowed_tools` on task types are labels. That is
   fine for fixed-procedure agents (section 3), but it should be a deliberate
   choice.
10. **Three lifecycles for one idea.** Advisory categories use
    `draft → approved_for_pilot → active → suspended/retired`; legal task types
    use `draft/evaluated/enabled/suspended`; document 15 adds `pilot`. They
    should be one release lifecycle.
11. **Permission parsing in at least eight places, with different meanings.**
    `legal_agents._can_act_for_owner_principal` (`:270–293`) does not check the
    organisation is active, unlike `authority.can_act_for_agent`; principal keys
    disagree (`org:` vs `organisation:`).

**Housekeeping.**

12. Documents say legal agents are design-only while phase 2 and phase 3 screens
    ship. Either put M9/M10 behind a flag that is off in production, or update
    the README and steering.
13. Large files: `LegalAgentsPhasesPanel.tsx` 3,916 lines, `BillingConsolePanel.tsx`
    2,893, `OperatorConsole.tsx` 2,783, `billing.py` 3,795. No URL routing in
    `App.tsx`, so no run, matter or case can be linked.
14. Thin tests where the code is large: legal agents about 5,800 lines with 16
    tests; billing 3,795 lines with 17; `release_gate` 6.
15. No Content-Security-Policy or `frame-ancestors` on hosting, so consent and
    approval screens can be framed (`firebase.json`). Secrets read at `latest`.
16. Smaller: the translation cache is keyed per owner, not per matter
    (`models/translation.py:20`); pgvector `store_embedding` has no callers;
    `ModelRole.FALLBACK` and `langgraph-checkpoint-postgres` are unused.

## 3. Callable agents

### One capability, several callers

People, lawyers and firms should call the **same** agents. What differs is who
instructs, who owns the result, who pays and who is accountable. Documents 13
and 15 already say this ("same capability, not a second pipeline"); the design
below makes it the core of the build.

| Caller | Instructs through | Owns the result | Pays from | Accountable | Release to a client |
|---|---|---|---|---|---|
| Person (specialist agent, document 15) | Their personal agent, after approving a card | The person | Subscription allowance | Recourse | Direct to the person, under the advisory rules |
| Lawyer or firm (legal agent, document 13) | Their professional agent, or a member with `direct_legal_work` | The firm | Firm allowance | The firm | Only through the professional gates and exact review |
| Firm's own systems (later) | A scoped API or MCP token | The firm | Firm allowance | The firm | As for the firm |

Every call is a **work order** (document 13 section 5) with one added field,
`instructing_actor`: `personal_agent`, `professional_agent`, `firm_member` or,
later, `api_client`. Admission checks, in order: the caller may instruct; the
task type is enabled for this capability version, country and language; the
entitlement (subscription or firm allowance) covers it; inputs resolve under
current authority; budget is reserved. Refusals happen before any private read
or model call, and a refused, held or failed order uses no allowance.

**Proposed:** external API and MCP access for firms waits until at least two
agents are enabled. When it comes, follow Alvary's ADR-037: a few net-new
tools, hashed per-firm tokens with scopes and expiry, rate limits that fail
closed on paid paths, one audit event per call, and a frozen public citation
format.

### How an agent is built

Use a **fixed procedure**, with model judgement inside each step. Alvary's
contract review is three steps; its open-ended agents never qualified. A
fixed procedure is easier to evaluate, cheaper to run and easier for a lawyer to
trust.

Each agent is a folder in the repository, not rows typed into a database:

```
backend/app/capabilities/contract_review/
  manifest.yaml      # task type, inputs schema, steps, sources, output schema,
                     # validators, limits, handover rules, never-list, copy
  prompts/*.md       # every prompt as a file
  validators.py      # deterministic checks on the output
  evals/dev/         # development cases (tuning allowed)
  CARD.md            # the design standard filled in (below)
```

Frozen release cases do **not** live here (section 4).

A **capability registry** loads these folders at start-up and computes each
version's hash from the real content: prompt text, model ID and parameters,
validator source, retrieval configuration, extraction version and the step
list. This replaces `compute_capability_hash`'s labels, and the same hash is
written on every `ModelCall`, work product and assessment. Admission compares
the deployed hash with the enabled one on every call
(`expected_pipeline_hash`, wired at last).

The registry keeps **several versions** side by side. A change to a prompt
creates a new version that starts in `draft`; the previous enabled version
keeps serving until the new one qualifies. Without this, every prompt fix
would switch a person-facing agent off (people have no lawyer to exact-review
their output), or force a release without evidence.

A **job-kind registry** comes first (finding 8). Then one generic
`work_order` job kind runs any capability: each step commits through the
existing step ledger, every model call goes through `TaskModelProvider`, the
output is validated against its schema and validators, and a terminal check
holds output that is not backed by its evidence. The hand-posting route
becomes runner-only.

### The design standard

Before an agent is built, its `CARD.md` is reviewed. It must state:

1. **Purpose and never-list.** What it does, and what it must never do
   (document 15 section 3's "Never" column).
2. **Inputs.** Required and optional, and what happens when each is missing.
3. **Handover rules.** When it stops and offers a lawyer, in testable terms.
4. **Output.** Schema, and how every fact, quote and legal claim traces to
   evidence.
5. **Failure modes.** What a critical failure is for this agent, defined
   before any case is written.
6. **Limits.** Cost and time ceilings, clarification rounds.
7. **Words people see.** The card, progress, result and refusal copy, in plain
   words and Title Case labels.
8. **Evaluation plan.** Issue families, case mix, gates and who reviews.

A card that cannot say what a critical failure is, or when to hand over, is not
ready to build.

## 4. Evaluation and release

### What to store

Evaluation becomes first-class data in the database, not JSON in commits.

| Record | Holds |
|---|---|
| `EvalDataset` | Task type, country, language, split (`dev` or `frozen`), content hash, status |
| `EvalCase` | Input, expected issue set, critical-failure definitions, acceptable alternatives, forbidden outputs, traps; author, second checker, sign-off bound to the case's content hash |
| `EvalRun` | Capability version hash, dataset hash, model, judge models, trials, cost, started by, environment; predictions stored separately from scores |
| `EvalResult` | Per case and trial: deterministic checks, judge verdicts with reasons, critical failures |
| `GateDecision` | Computed by the server from an `EvalRun` against fixed thresholds; never typed in |
| `ExposureLog` | Every read of a frozen case, by whom and why |

Advisory-category evidence and enablement then **reference a `GateDecision`
ID**, and the server checks that the decision's capability hash equals the
version being enabled. Operator-typed hashes go away.

### How to score

- **Run the production pipeline**, through the real runner, against a real
  provider. Refuse to score if the provider is a stub, or if the number of
  model calls does not match the cases. Alvary's weekly gate graded a stub for
  months.
- **Deterministic detectors for critical failures**: misattributed citation,
  superseded-revision anchor, invented party, date or amount, forbidden phrase,
  missed mandatory handover, quote that does not match its source. "Zero
  critical failures" should never depend on a judge alone.
- **Claim-level faithfulness** with claim categories (Alvary's
  `faithfulness_scorer.py`). Its key result: traps all passed and anchors were
  perfect, yet 30% of claims were unsupported. Surface metrics hide this.
- **Two judges from different model families**, both must pass. Measure judge
  agreement with the qualified reviewers on a sample before relying on a
  judge-scored gate.
- **Three trials per case**; a critical failure in any trial fails the gate.
  Report spread, never just a mean.

### Keeping the frozen set honest

- Gates are the fixed thresholds of document 11 section 7 and document 15
  section 6, set before measuring. Never "10% below what we observed".
- Frozen cases live in a separate store that only the release runner can read
  in full; developers see aggregate results and failure categories, not cases.
  Every exposure is logged. A case that leaks to tuning moves to `dev` and is
  replaced.
- Every incident and every real-document bug adds an anonymised case.
- Countries and languages are scored separately; there is no average.
- Predictions are kept, so a scorer or gold-label fix re-scores old runs
  without new model calls.

### In CI

- A snapshot test freezes every capability's hash; any change fails until the
  version is bumped deliberately.
- A two-way ledger test: every capability has a dev suite; every suite belongs
  to a capability.
- Per pull request: dev suites with deterministic checks (cheap).
- Scheduled, not per pull request: frozen release runs, with a cost cap. Thirty
  cases, three trials and four agents per country costs real money (Alvary: about
  $6.50 and 20 minutes for one benchmark task and trial).

### One release lifecycle

**Proposed:** one lifecycle for advisory categories, legal task types and
specialist agents, recorded per capability version, task type, country and
language:

`draft → evaluated → pilot → enabled → suspended → retired`

| Step | Requires |
|---|---|
| `draft → evaluated` | A `GateDecision` that passed, on this exact hash, on the frozen set |
| `evaluated → pilot` | A recorded legal permissibility review for that country (document 15 section 4); a release manager and a second staff member approve |
| `pilot → enabled` | Pilot completed: the minimum number of reviewed outputs, every disagreement resolved and added to the set, any changed version re-gated; two approvers, neither the person who ran the evaluation |
| `enabled → suspended` | Any one operator, at once, with a reason; or automatically on a critical incident |
| `suspended → enabled` | An incident record closed with a regression case added and a new passing `GateDecision` |

During `pilot`, a qualified reviewer sees each output before the person or
client does. For specialist agents that is a Recourse reviewer queue in the
staff app; for firms it is the firm's own exact review.

After release: sample outputs for review each week; track corrections,
complaints and handovers; a critical incident suspends that agent in that
country.

## 5. Staff admin

### Separate the staff plane

- **Separate app, separate host.** A new Vite app (`admin/`, or a second
  entry) on its own Firebase Hosting site, with URL routing from day one.
  Remove `OperatorConsole` and `operatorApi.ts` from the public bundle.
- **Separate API group.** All staff routes under `/v1/staff/*` in one router
  with one dependency that checks a staff grant, so a new route cannot forget.
  Later, move it to its own Cloud Run service behind IAP.
- **Staff roles in the database**, replacing `OPERATOR_SUBJECTS`:

| Role | May |
|---|---|
| Staff owner | Grant and remove staff roles; never approves releases alone |
| Operator | Verification decisions, profile reports, suspensions, support access |
| Release manager | Propose and approve release steps; read evaluation results |
| Reviewer (qualified lawyer, may be external) | Write and check eval cases and review pilot outputs, only for their own countries and practice areas; nothing else |
| Finance | Rates, subscriptions, refunds, usage disputes |

- **Rules.** Maker and checker are different people for verification,
  release steps and rate changes; no self-approval. Step-up sign-in (recent
  MFA) for enable, unsuspend, role grants and support access. Every staff
  action and every content read writes an append-only `StaffAction` record.
  Suspension, verification and enablement keep history instead of overwriting
  fields.
- **No impersonation.** Support access is purpose-bound, time-limited and
  approved by the customer, who can see it (Alvary's
  `SupportAccessTransparency`; document 03 section 6).
- Start with these five roles. Alvary began with seven personas and collapsed
  them to three.

### Screens

| Screen | Job |
|---|---|
| Home | Queues: verifications waiting, pilot outputs waiting, incidents open, failed runs, uncertain model charges |
| Verifications | A queue with evidence, history, scope (countries, practice areas) and expiry; maker and checker |
| Agents and releases | A grid of capability version × country × language with state, latest gate result, pilot progress and actions |
| Evaluation | Datasets, runs, results per case and trial, failure categories, judge disagreement, cost |
| Reviewer workbench | Write a case, check someone else's case, review pilot outputs, record disagreements |
| Incidents | Open, link to suspension, regression case and re-enablement |
| Usage and rates | Model rates and expiry, spend by capability version, uncertain charges, disputes |
| Subscriptions | Plans, allowances, refunds (once document 15's billing is specified) |
| Support access | Requests, grants, expiry |
| Audit | Every staff action, searchable |

## 6. What to copy from Alvary, and what to avoid

| Copy | Avoid |
|---|---|
| Fixed procedures with typed inputs and outputs, and a terminal check that holds unsupported output | Open-ended agents before any of them passes an evaluation |
| Prompt registry with content hashes, a snapshot test and a two-way eval ledger (`services/ai/prompts/__init__.py`, `tests/test_prompt_eval_gating.py`) | An `eval-reviewed:` commit trailer as proof: it is the author's own word |
| Gold labels with forbidden outputs, pinned anchors, traps and `must_preserve` / `must_not_include` for drafts | One split used for both tuning and gating; Alvary reached perfect scores on its only set |
| Write-once benchmark manifest with every hash, dual judges, smoke runs that can never qualify | Evidence bound only in commit messages; `results.json` without hashes |
| Lawyer sign-off that fails closed if the case changed after sign-off | Gates set to match the latest baseline |
| A separate staff authorisation axis, step-up, customer-approved support access, suspend per version | Staff pages inside the customer app; a fail-open rate limiter on paid paths |
| One cost ledger row per model call, including calls inside tools | Specifying faster than building: 613 documents and repeated "doc-vs-code reconciliation" notes |

## 7. Order of work

1. **Close the holes** (findings 1–7): restrict or relabel work-product
   posting; verification state machine with history and expiry; scope the
   admission read; route grounding through the ledger; a real staging
   environment; deploy only from a clean, type-checked tree.
2. **Foundations:** job-kind registry; capability registry with real hashes
   and side-by-side versions; evaluation store and scorers; one release
   lifecycle; staff roles, `/v1/staff/*` and the admin app shell with
   verifications, agents and releases, and audit.
3. **First agent end to end: research, one country, English.** Write the card,
   commission 30+ frozen cases with two reviewers, build the runner, pass the
   gates, run the pilot through the reviewer workbench, enable. This proves the
   whole path once.
4. **Contract review** on the same path, then **drafting** and **timeline and
   bundle**.
5. **Firms' legal agents** get the runner (the same capabilities, firm
   caller). Keep M9/M10 phases behind a flag until each has its own gates.
6. **Subscriptions** (document 15 section 5), then external API/MCP access.

## 8. Decisions for the owner

1. Approve the single release lifecycle (section 4) and the capability
   registry in the repository (section 3), as a decision for document 06.
2. Whether to switch M9/M10 legal-agent screens off in production until
   their runners and gates exist, or to update the README and steering to say
   what is built.
3. The first country and language for the research agent, and who the two
   qualified reviewers are.
4. Whether reviewers are Recourse staff or contracted lawyers using the
   reviewer role.
5. Separate Clerk instance for staff, or the same instance with a staff
   organisation and required MFA.
6. The budget for scheduled frozen-set runs.
