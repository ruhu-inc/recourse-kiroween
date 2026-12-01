# What Alvary Teaches About Good Legal Agents

Draft, 1 December 2026. Nothing here is built or scheduled.

This is a review of Alvary (`/Users/ijidailassa/projects/alvary`), covering both its specs (about 600 documents) and its code. It was done by four reviewers, one per area:

- legal reasoning and retrieval;
- the quality loop;
- lawyers' workflow;
- agent design and competitive research.

It adds to `agent-platform.md` section 6 and doesn't repeat it. That section already covers test-set discipline, prompt hashes, dual judges, staff permissions and the cost ledger.

**Scope decision (owner, 2026-12-01).** Recourse is not Alvary. Alvary serves large organisations and law firms, and Recourse should not rebuild that. So these are out of scope:
- topic and firm playbooks;
- precedent banks and knowledge libraries;
- table review across many documents;
- firm-side matter files;
- the Word and Outlook add-ins;
- ethical walls inside a firm;
- the enterprise audit export.

Recourse's agents work case by case, from what the person asks and supplies. The Tier 1 and Tier 2 lessons, which are about answer quality and safety, still apply. In Tier 3, only items that serve individuals and small practices stay in view: the live run view (18) and guided intake (20).

Each finding says whether it is **built** in Alvary or **spec-only** there, and what Recourse has today. The Recourse claims marked "checked" were confirmed in the code.

## The Headline

Alvary measured why its agents failed:

- **8 of 15 benchmark tasks failed because analysis was left out**, not because retrieval was poor;
- **4 failed because a deliverable the user asked for was never produced** (`docs/specs/agent-legal-quality-graduation.md`).

Its faithfulness runs found that the main source of unsupported claims was the model's own interpretation, not invented statutes. Its best full benchmark run passed 1 of 15 tasks.

So the things that make legal agents good are mostly checks around the model:

- did it answer everything that was asked;
- does each source actually support its claim;
- did it read the whole document;
- did it get a chance to fix what failed.

Recourse is strong on provenance and gates, and weak on exactly these.

## Tier 1: Make the Answers Correct

| # | What | Alvary | Recourse today |
|---|---|---|---|
| 1 | **Finish only when everything asked for is covered.** Build a checklist from the request. Every item ends as covered, `not_found` or `not_applicable`. Every named deliverable must exist. A usable but incomplete run ends as "completed with issues". | Built (`request_coverage.py`, `agent_completion_requirements.py`) | Partial. The model chooses its own issues (`research/planning.py`), and coverage is measured only against those. Required issue families per topic (doc 10) aren't built. |
| 2 | **Check that each cited source actually supports its claim.** One model call per batch of up to 20 claims, judged against the anchor text. A source that doesn't support its claim triggers a retry, and then the claim is dropped or degraded. An unclear answer is never upgraded to "verified". | Built (`verifier/claim_support.py`, `agent-verifier-contract.md`) | Missing (checked). `claim_support` exists only as a check name, and any policy requiring it is refused. Docs 10 and 15 already require it. |
| 3 | **Send validator failures back to the model, with a limit.** Two repair rounds with specific feedback, then abstain or degrade. Quote matching tolerates whitespace and ellipses. | Built (`agent_core/self_correction.py`) | Missing (checked). The assessment is drafted once, and failing findings are deleted. Quotes must match byte for byte (`validators.py:109`), so a curly apostrophe turns a valid finding into an evidence gap. |
| 4 | **Read the whole document, and show whole clauses.** Track which pages were read; don't finish until every source has been read. Give the model a clause's heading and every paragraph under it. | Built (`read_document` tool, `clause_units.py`) | Missing (checked). Research keeps the first 40 passages of a document at 1,500 bytes each, and records nothing about what it skipped (`research/inputs.py:30`). Liability, governing law and schedules near the end of a contract can be lost. |
| 5 | **Fix Open Alvary's data gaps** (same company): review the 110 regional-membership rows, add multilingual dense retrieval and a reranker, and review the court registers. | Spec (`open-alvary-gap-brief.md`) | Affected (partly checked). Only sources marked binding can support a claim (`validators.py:127`). Per the gap brief, regional law (OHADA, ECOWAS, SADC) and most case law come back "unknown" today, so they can never support a claim. English queries don't find French OHADA text. |
| 6 | **Follow amendments, treatment and contrary authority.** A repeal or overruling that hasn't been verified marks the source "contested", never silently historical. Look for exceptions, not only the first usable source. | Mixed. Treatment links are built; contrary-authority search is spec-only. | Missing (checked). Nothing calls Open Alvary's relationships, and retrieval stops at the first usable result. |
| 7 | **Keep verdicts apart from the explanation.** Positions (preferred, fallback, red line) go in fields, not prose. Don't name a statute that isn't in the evidence given. Alvary's measured faithfulness rose from 0.666 to 0.860. | Built | Partial. `claim_kind` helps, but there are no verdict or position fields. |
| 8 | **Check statutes named in free text** against the corpus after the run. Count a citation as invented only when the corpus holds that instrument; otherwise mark it "unverifiable". If the check doesn't complete, hold the output. | Spec-only | Partial. Structured citations are checked; prose isn't. |
| 9 | **Language authority.** An unofficial translation can't support a rule as if it were the authoritative text. | Plumbing only | Missing. The field is modelled (`open_alvary/models.py:94`) and ignored. |

## Tier 2: Make the Agents Improve and Stay Safe

| # | What | Alvary | Recourse today |
|---|---|---|---|
| 10 | **Lawyer decisions on each item:** accept, edit or reject each finding, with a fixed list of reasons; capture the difference between the AI draft and the lawyer's final version; turn rejections and edits into evaluation cases. | Capture built; nothing reads it yet. | Missing. A lawyer can only approve or reject a whole reply, editing cancels the review, and doc 13 rules out accepting work product. There's no positive signal and no reason captured. |
| 11 | **Quality monitoring after release, with thresholds:** override rate up 5 points week on week, verifier "blocked" rate up 3 points, schema compliance under 99%, or any cross-tenant leak. Any one triggers suspension. A weekly sample is graded by lawyers. | Spec-only | Missing. Alerts cover infrastructure only (operations Requirement 33). Docs say "monitor samples" with no numbers. |
| 12 | **Emergency stop and quarantine.** A switch that stops all new model work and sending; quarantine of outputs whose verification failed; a rollback restores the old version only as a candidate that must qualify again. | Built | Partial. Category suspension exists. The global stop (operations Requirement 31.4) has no code. |
| 13 | **Prompt-injection test cases** for legal content: injected instructions in documents and tool output, breaking out of the fence, leakage, and bypassing grounding. Rerun whenever the model changes. | Deterministic tests built; the live run is spec-only. | Partial. Untrusted text is wrapped as escaped JSON, with a few tests. There's no adversarial set. Recourse agents read documents from the other side and messages from other agents. |
| 14 | **A prompt hash and an output hash on every model call**, so a regression can be traced to a prompt change. | Built (`receipt_ledger.py`) | Partial. `ModelCall` stores an input hash only. |
| 15 | **Test cases from real matters**, with consent and anonymisation, plus regression comparisons by version. | Built, but not blocking | Partial. Simulations are specified; there's no source from past matters. |

## Tier 3: Make Lawyers Want to Use It

| # | What | Alvary | Recourse today |
|---|---|---|---|
| 16 | **Firm playbooks and clause positions.** Versioned, can be rolled back, drafted from the firm's own documents. Rule results: pass, fallback, issue, red flag, not found, ambiguous, not applicable. | Built | Missing. Only a list of references in the policy. |
| 17 | **Firm knowledge and precedent bank**, and **standing instructions** ("remember our position") for a matter or the whole firm. Recalled memory is shown, and treated as quoted data, never as instructions. | Built | Missing on the professional side. Personal agents have memory. |
| 18 | **A live run people can follow, inside the conversation:** the plan as the backbone, each step with its outcome ("Read Supplier Agreement · 37 clauses"), "empty" and "degraded" kept apart from "done", the deliverable shown inline, and model-reported progress labelled as such. | Built | Partial. The console lists stages; there's no in-chat account of a run for lawyers or people. |
| 19 | **Table review across many documents:** one row per document, one question per column, a source for each cell, flag, edit or lock a cell, and locked cells survive reruns. | Built | Partial. The per-document coverage ledger for bulk review is a good base. |
| 20 | **Guided intake before a run:** typed inputs, the server picks the next missing question, scope questions with option chips, and the jurisdiction is always asked. | Built | Partial. Typed work-order fields, but no intake flow. |
| 21 | **A firm-side matter file** (team, the firm's own documents, key dates), layered over the matter the client owns. | Built | Partial. The firm sees only what was shared. |
| 22 | **What approving a plan means.** It sets hard limits on tools, documents and outputs, but approves nothing that goes out. An empty set denies everything (Alvary's bug was that empty allowed everything). | Built, with holes | Partial. Legal-agents open question 8 is undecided; Alvary's answer fits option (b). |
| 23 | **Long drafting:** section by section from an outline, with defined terms carried through and a consistency sweep at the end. **Tracked changes on the original contract.** | Built | Missing, or partial (a new DOCX built from a list of changes). |

## Later

- several jurisdictions on one matter;
- ethical walls inside a firm;
- a Word add-in;
- a tamper-evident audit chain;
- model failover, which needs its own passing gate;
- steering a run while it works;
- a "next piece of work" suggestion;
- splitting a bundle of mixed documents.

## Do Not Copy

- **Open-ended, dynamically planned agents before any of them passes evaluation.** Recourse's fixed procedures are the right shape. Alvary's free loop took 5 calls, 133k tokens and 127 seconds for a simple lookup.
- **Fact checks as hard retry gates.** Alvary's benchmark dropped from 17/26 to 12/26 when it did this. Record them as signals.
- **Treating a verifier outage as a pass.** For consumers, an outage must hold the release.
- **Failover to a model that was never evaluated**, or an organisation setting that moves a qualified agent onto another model. Keep the hash bound to the model.
- **Stores with no reader, and scores that never block.** Build what consumes the data first.
- **Silent fallbacks.** A stub embedder returned 0 of 311 chunks without any error. Fail loudly on configuration errors.
- **Self-learning memory, success counts on catalogue cards, model-reported progress shown as fact,** and an "accept this run" step on top of exact-response review.
- **Specifying far ahead of building.** Alvary has about 600 documents and repeated notes reconciling them with the code.

## Also Found

**Recourse's own docs are behind its code.** Document 13 and `.kiro/specs/legal-agents/tasks.md` say legal agents aren't built. In fact, about 8,700 lines of their API, services and screens exist, including bulk review, web research, negotiation and filing. Today a lawyer posts the work product by hand (`agent-platform.md` finding 1).

## Suggested Order

1. **Tier 1, items 1 to 4,** on the research pipeline. That means coverage and finishing, claim support, repair rounds with tolerant quote matching, and reading whole documents and clauses.
2. **Item 5 in Open Alvary,** in parallel.
3. **Items 10 to 13:** decisions on each item with reasons, monitoring thresholds, the emergency stop, and the injection test set. Do these before any specialist agent leaves its pilot.
4. **Tier 3** as part of the firm-facing work. Start with playbooks (16) and the live run view (18).
