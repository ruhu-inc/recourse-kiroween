# Hooks

This directory holds Kiro agent hooks committed alongside the application source:

- [post-file-save-citation-integrity.kiro.hook](post-file-save-citation-integrity.kiro.hook) — **PostFileSave** citation integrity check on Python/TS files (no fabricated citation IDs, no implicit default jurisdiction)
- [post-task-exec-tenant-isolation.kiro.hook](post-task-exec-tenant-isolation.kiro.hook) — **PostTaskExec** tenant isolation and consent mutation tests after task completion
- [pre-tool-use-security-patterns.kiro.hook](pre-tool-use-security-patterns.kiro.hook) — **PreToolUse** security pattern check on write operations (no hardcoded credentials, no unparameterised SQL)
- [session-start-opensrc-references.kiro.hook](session-start-opensrc-references.kiro.hook) — **SessionStart** reminder to check `.opensrc/` reference patterns for the current implementation layer
