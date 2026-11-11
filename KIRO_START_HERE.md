# Start implementation from this complete package

**Expected handoff: 0.8.0 · 11 November 2026.** Open this `recourse` folder as the Kiro project root. It must contain `docs/`, `.kiro/`, `scripts/` and `manifest.json` together. Copying only the three spec files omits required contracts and the dependency model. The combined HTML is a reading edition, not the implementation workspace.

Run from this folder:

```sh
python3 scripts/check_spec_package.py --expected-version 0.8.0
```

The script resolves paths relative to its own location, prints the actual root/version and checks the package inventory, SHA-256 hashes, schema/region consistency, and prerequisite/milestone graph. From any working directory in the current workspace, the equivalent command is:

```sh
python3 /Users/ijidailassa/projects/recourse/recourse/scripts/check_spec_package.py --expected-version 0.8.0
```

For a transferred package, use the script's path in the extracted folder. A failure must report the resolved root and exact missing or changed paths. Recover the complete expected package before starting; do not silently remove features or recreate contracts from guesses. If tools cannot run, report that limitation instead of claiming the files do not exist.

## Canonical inputs

All paths below are relative to this project root.

| Input | Path | Purpose |
|---|---|---|
| Requirements | [.kiro/specs/public-platform/requirements.md](.kiro/specs/public-platform/requirements.md) | All R01–R28 remain P0 requirements; R29–R38 are post-P0 legal-agent requirements (M8–M10) |
| Design | [.kiro/specs/public-platform/design.md](.kiro/specs/public-platform/design.md) | Architecture and implementation contracts |
| Tasks | [.kiro/specs/public-platform/tasks.md](.kiro/specs/public-platform/tasks.md) | Task descriptions and generated dependency/milestone view |
| Plan | [.kiro/specs/public-platform/implementation-plan.json](.kiro/specs/public-platform/implementation-plan.json) | Canonical task prerequisites, M0–M7 exits and post-P0 M8–M10 |
| Plan validator | [scripts/sync_implementation_plan.py](scripts/sync_implementation_plan.py) | Validates the graph; generates the tables |
| Document 09 | [docs/09-professional-autonomy-and-agent-builder.md](docs/09-professional-autonomy-and-agent-builder.md) | Delegation, conversational creation, complete workflow |
| Document 10 | [docs/10-legal-research-advice-and-documents.md](docs/10-legal-research-advice-and-documents.md) | Open Alvary integration, private documents, research and advice |
| Document 11 | [docs/11-build-readiness-and-enforcement.md](docs/11-build-readiness-and-enforcement.md) | R22–R28 enforcement, category admission, screening, selected readings, builder tests, added sources and evaluation |
| Document 12 | [docs/12-industry-lessons-and-model-improvement.md](docs/12-industry-lessons-and-model-improvement.md) | Industry research; training and personalization remain proposals |
| Document 13 | [docs/13-legal-agents-and-professional-coordination.md](docs/13-legal-agents-and-professional-coordination.md) | Post-P0 legal agents: three agent types, work-order handoff, inherited authority, firm-owned legal agents and memory, release through existing gates with one approval, budgets, human control, phased catalogue, LA01–LA42; not implemented |
| Stack | [.kiro/steering/stack.md](.kiro/steering/stack.md) | Selected infrastructure and capability-verification tasks |

Read documents 01–08 and all steering files as well; the table resolves the specific missing-file claims, not an abbreviated specification.

## Resolution of the Kiro review

Documents 09–11, the JSON plan and the sync script were present in the inspected local 0.6.1 package. Its design already named `legal-assessment-2` and `europe-west1`. We cannot establish which copy the other review inspected. Use this versioned package to resolve that discrepancy; there is no scope-down decision.

- **Schema:** `legal-assessment-2` is canonical. Earlier v1 is migration history only.
- **Region:** GCP `europe-west1` (Belgium); AWS Bedrock/SES `eu-north-1` (Stockholm), per D37's superseding decision. Credentialed model invocation and inference-profile routing checks remain required; catalogue availability does not prove access or EU-only processing.
- **Real app recording:** build one actual application and record its deployed workflows. No demo implementation, mock adapters, canned outputs or recording-only bypasses. Labelled sample client matters are allowed through ordinary permissions. Published agents belong to consenting verified professionals; integrations and workflow results are real.
- **Scope:** preserve every R01–R28 requirement, all 92 P0 tasks and six deferred tasks. M2 integrates the actual durable network; M4 requires full features and live integration checks. Preserve milestone IDs: M4 → M6 supervised-pilot entry → M7 authorised category activation → M5 final recording/submission. Pilot/release work never waits for the video.

- **Legal agents (0.7.0 to 0.8.0):** document 13, R29–R38, group 12 and M8–M10 add legal agents after P0. Each lawyer or firm owns its legal agents and the platform supplies the capability; professional agents represent the firm. In P0 the same worker role is the built-in legal worker (the document 10 pipeline), so there is no migration and no P0 criterion, task or gate changes. The catalogue is phased: six task types and tracked-change export (M8), bulk review and open-web research (M9), negotiation and filing through the professional agent (M10). They change no P0 requirement, task dependency or gate, are not part of the recording, and are not built or enabled. Do not start group 12 ahead of P0 work unless the owner reprioritises.

Start task 1.2, then select tasks whose prerequisites have actual completion evidence. Nothing in this package marks implementation, legal evaluation or live activation complete.

## Maintaining the handoff

The manifest is a snapshot inventory, not a digital signature or a ban on editing. Application files created during implementation are outside this documentation inventory. After an intentional specification change, review the source changes, update the combined reading editions, and run:

```sh
python3 scripts/sync_implementation_plan.py --check
python3 scripts/refresh_spec_manifest.py
python3 scripts/check_spec_package.py --expected-version 0.8.0
```

Do not refresh the manifest to hide missing files or an unexplained mismatch. A new handoff version must be updated consistently in the manifest, plan metadata, guide, execution instructions, steering and reading editions. Preserve real test evidence separately: package validation checks specification integrity, not application correctness.
