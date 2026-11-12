---
inclusion: always
---

# Complete specification handoff

Before the initial review/implementation handoff, read KIRO_START_HERE.md and run `python3 scripts/check_spec_package.py --expected-version 0.9.0` from the recourse root. The script also works by absolute path from any directory. Record the resolved root, version and actual results; do not claim it ran if tool access is unavailable.

Read the roadmap spec (.kiro/specs/roadmap/) and the thirteen feature specs under .kiro/specs/, each with requirements.md, design.md and tasks.md. Documents 09, 10, 11 and 14 are superseded background: their requirements and design now live in the specs, and the specs win where they differ. The canonical plan is .kiro/specs/roadmap/implementation-plan.json (specs, cross-spec dependencies, milestones M0–M7) together with each spec's Task Dependency Graph; its validator is scripts/sync_implementation_plan.py. Missing files mean the copy is incomplete or the root is wrong; report exact paths and recover the complete package. Do not drop any old requirement (R01–R38, mapped in the roadmap's "Old spec trace", which must say "MISSING: none") or reconstruct contracts from summaries. docs/13-legal-agents-and-professional-coordination.md, R29–R38 and milestones M8–M10 are required files and requirements of the package but are post-P0 backlog and describe nothing implemented.

Canonical LegalAssessment is legal-assessment-2. GCP region is europe-west1. R15 requires a recording of the real application with actual integrations and ordinary permissions, not a separate demo implementation. Sample client data uses enforced tenant/matter boundaries; published professional agents require real verification and consent. M4 needs live checks; M5 recording follows M7 activation. Preserve every P0 task and approval gate. No P0 task or M0–M7 milestone may depend on the legal-agent backlog (M8–M10).

Package hashes detect snapshot drift; intentional reviewed edits are allowed. Follow the start guide to rebuild the combined reading edition (refresh_spec_manifest.py --rebuild-reading) and refresh the inventory after source changes. A passing package check is not implementation, evaluation or activation evidence.
