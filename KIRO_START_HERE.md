# Start implementation from this complete package
**Expected handoff: 0.9.0.** Open this `recourse` folder as the Kiro project root. It must contain `docs/`, `.kiro/`, `scripts/` and `manifest.json` together. Copying only some spec folders omits the roadmap, the cross-spec dependencies and the checks. The combined Markdown file is a reading edition, not the implementation workspace.
Run from this folder:
```sh
python3 scripts/check_spec_package.py --expected-version 0.9.0
```
The script resolves paths relative to its own location, prints the actual root and version, and checks the package inventory, SHA-256 hashes, schema and region consistency, the combined reading edition, and (by running `scripts/sync_implementation_plan.py --check`) every spec's task graph and the roadmap plan. From another working directory use the script's absolute path in this folder. For a transferred package, use the script's path in the extracted folder. A failure must report the resolved root and the exact missing or changed paths. Recover the complete expected package before starting; do not silently remove features or recreate contracts from guesses. If tools cannot run, report that limitation instead of claiming the files do not exist.
## Where the specification lives
All paths are relative to this project root. There are seventeen specs under `.kiro/specs/`: the roadmap, thirteen P0 feature specs, and three drafted specs that are not scheduled (`legal-agents`, `billing` and `mobile-app`). Each has `requirements.md`, `design.md` and `tasks.md`; each `tasks.md` ends with a `## Task Dependency Graph` JSON block of waves.
| Input | Path | Purpose |
|---|---|---|
| Roadmap spec | [.kiro/specs/roadmap/](.kiro/specs/roadmap/) | Start here. Milestones M0–M7, cross-spec dependencies, release gates, the open-question index, and the "Old spec trace" that maps every old R01–R38 criterion and old task to a new home (no item is MISSING) |
| Plan | [.kiro/specs/roadmap/implementation-plan.json](.kiro/specs/roadmap/implementation-plan.json) | Machine-checkable plan: each spec's folder, cross-spec edges and milestones M0–M7 with their exit items |
| Plan validator | [scripts/sync_implementation_plan.py](scripts/sync_implementation_plan.py) | `--check` validates every spec's tasks and graph, and the roadmap plan |
| Feature specs | `identity-and-organisations`, `matters-and-memory`, `personal-agent`, `consent-and-agent-network`, `professional-presence`, `professional-agent-builder`, `professional-agent-runtime`, `screening-and-consultation`, `durable-runtime`, `usage-budgets`, `legal-research`, `private-documents`, `operations` | Product behaviour, one folder each under `.kiro/specs/` |
| Unscheduled specs | `legal-agents`, `billing`, `mobile-app` | Drafted under D51 and D52. No milestone M0–M7 feeds on their tasks, so none is ready work until the owner schedules them (roadmap Requirement 20, questions RM6, RM7 and RM8). Work on `mobile-app` started by owner direction and runs beside P0 without any P0 dependency |
| Steering | [.kiro/steering/](.kiro/steering/) | Product, trust, stack, package-integrity and open-source reference constraints |
| Documents 01–08, 12, 13 | [docs/](docs/) | Foundation, architecture and protocol background; document 12 is industry research; document 13 is the post-P0 legal-agent design (not built) |
| Document 06 | [docs/06-research-and-decisions.md](docs/06-research-and-decisions.md) | The decision log. A decision that changes the stack is recorded here |
| Documents 09, 10, 11, 14 | [docs/](docs/) | Superseded background. Their requirements and design now live in the feature specs, which win where they differ; each document has a banner naming the specs |
Read documents 01–08 and all steering files as well. Steering rules apply to every spec.
## Decisions that hold
- **Schema:** `legal-assessment-2` is canonical. Earlier v1 is migration history only.
- **Region:** GCP `europe-west1` (Belgium); AWS Bedrock/SES `eu-north-1` (Stockholm), per D37's superseding decision. Credentialed model invocation and inference-profile routing checks remain required; catalogue availability does not prove access or EU-only processing. Steering, code and the deployment check all use `eu-north-1` for AWS (Bedrock, SES) with EU inference profiles (`bedrock/eu.anthropic.*`), and Vertex `global` for model calls only, per D37, D39 and D50 (`operations` Open question 14, decided 2026-11-12).
- **Real app recording:** build one actual application and record its deployed workflows. No demo implementation, mock adapters, canned outputs or recording-only bypasses. Labelled sample client matters are allowed through ordinary permissions. Published agents belong to consenting verified professionals; integrations and workflow results are real.
- **Scope:** preserve every old requirement R01–R28 and every P0 task, now spread over the feature specs and traced in the roadmap. M2 integrates the actual durable network; M4 requires full features and live integration checks. Milestone order is fixed: M0 → M1 → M2 → M3 → M4 → M6 supervised-pilot entry → M7 authorised category activation → M5 final recording and submission. Pilot and release work never waits for the video.
- **Legal agents and billing:** document 13, R29–R38 and milestones M8–M10 are the drafted `legal-agents` spec; billing (old task 11.5) is the drafted `billing` spec (D51). Neither is built, enabled or scheduled, no P0 task or M0–M7 milestone depends on them, and none of their tasks starts until the owner schedules the spec.
- **Mobile apps:** native iOS and Android apps in `mobile/` (React Native and Expo, D52) are the drafted `mobile-app` spec. They are a second client of the same API and rules; the web app stays the primary P0 surface, and no P0 task or M0–M7 milestone depends on them.
Pick ready work from a spec's own Task Dependency Graph and the roadmap's cross-spec dependencies (`.kiro/specs/roadmap/design.md`). Nothing in this package marks implementation, legal evaluation or live activation complete.
## Maintaining the handoff
The manifest is a snapshot inventory, not a digital signature or a ban on editing. Application files created during implementation are outside this documentation inventory. After an intentional specification change, review the source changes, then run:
```sh
python3 scripts/sync_implementation_plan.py --check
python3 scripts/refresh_spec_manifest.py --rebuild-reading
python3 scripts/check_spec_package.py --expected-version 0.9.0
```
`--rebuild-reading` regenerates `Recourse-Platform-Foundation.md` from its sources (the text before the first source marker is kept as written); the script then records the manifest. There is no HTML reading edition: the one in version 0.8.0 had no generator in the repository and was removed. Do not refresh the manifest to hide missing files or an unexplained mismatch. A new handoff version must be updated consistently in the manifest, the plan's `package_version`, this guide, the CI `spec` job, steering and the reading edition. Preserve real test evidence separately: package validation checks specification integrity, not application correctness.
