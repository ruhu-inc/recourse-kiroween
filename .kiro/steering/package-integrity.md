---
inclusion: always
---

# Complete specification handoff

Before the initial review/implementation handoff, read KIRO_START_HERE.md and run `python3 scripts/check_spec_package.py --expected-version 0.8.0` from the recourse root. The script also works by absolute path from any directory. Record the resolved root, version and actual results; do not claim it ran if tool access is unavailable.

Read docs/09-professional-autonomy-and-agent-builder.md, docs/10-legal-research-advice-and-documents.md and docs/11-build-readiness-and-enforcement.md together with the full public-platform spec. The canonical prerequisite model is .kiro/specs/public-platform/implementation-plan.json and its validator is scripts/sync_implementation_plan.py. Missing files mean the copy is incomplete or the root is wrong; report exact paths and recover the complete package. Do not drop R16–R28 or reconstruct contracts from summaries. Versions 0.7.0 to 0.8.0 add docs/13-legal-agents-and-professional-coordination.md, R29–R38 and post-P0 group 12 with milestones M8–M10; they are required files and requirements of the package but are not P0 scope and describe nothing implemented.

Canonical LegalAssessment is legal-assessment-2. GCP region is europe-west1. R15 requires a recording of the real application with actual integrations and ordinary permissions, not a separate demo implementation. Sample client data uses enforced tenant/matter boundaries; published professional agents require real verification and consent. M4 needs live checks; M5 recording follows M7 activation. Preserve every P0 task and approval gate. No P0 task or M0–M7 milestone may depend on group 12.

Package hashes detect snapshot drift; intentional reviewed edits are allowed. Follow the start guide to refresh reading editions and inventory after source changes. A passing package check is not implementation, evaluation or activation evidence.
