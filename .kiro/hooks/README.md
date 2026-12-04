# Hooks

This directory holds Kiro agent hooks committed alongside the application source:

- [post-file-save-citation-integrity.kiro.hook](post-file-save-citation-integrity.kiro.hook) — **PostFileSave** citation integrity check on Python/TS files (no fabricated citation IDs, no implicit default jurisdiction)
- [post-task-exec-tenant-isolation.kiro.hook](post-task-exec-tenant-isolation.kiro.hook) — **PostTaskExec** tenant isolation and consent mutation tests after task completion
- [pre-tool-use-security-patterns.kiro.hook](pre-tool-use-security-patterns.kiro.hook) — **PreToolUse** security pattern check on write operations (no hardcoded credentials, no unparameterised SQL)
- [session-start-opensrc-references.kiro.hook](session-start-opensrc-references.kiro.hook) — **SessionStart** reminder to check `.opensrc/` reference patterns for the current implementation layer
- [post-file-save-matter-access-guard.kiro.hook](post-file-save-matter-access-guard.kiro.hook) — **PostFileSave** on backend routes and services: checks every matter-scoped function against `.kiro/steering/matter-access.md` (added 2026-12-04 after the lawyer-source access bug)
- [post-file-save-decision-guard.kiro.hook](post-file-save-decision-guard.kiro.hook) — **PostFileSave** on stack-defining files (auth, config, service files, dependencies): requires a recorded decision in docs/06 before a stack change stands (added 2026-12-04 after Clerk was replaced with no decision)
- [post-file-save-spec-manifest.kiro.hook](post-file-save-spec-manifest.kiro.hook) — **PostFileSave** on numbered docs and the README: runs the spec package check, so CI's spec job doesn't fail later (added 2026-12-04)
