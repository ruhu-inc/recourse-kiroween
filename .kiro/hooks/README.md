# Hooks

This directory will contain Kiro agent hooks as implementation progresses.

Planned hooks (to be created using the Kiro hook UI or `createHook` tool):

- **PostFileSave** — citation integrity check on Python/TS files (check no fabricated citation IDs, no implicit default jurisdiction)
- **PostTaskExec** — run tenant isolation and consent mutation tests after task completion
- **PreToolUse** — verify write operations follow security patterns (no hardcoded credentials, no raw SQL without parameterisation)
- **SessionStart** — remind Kiro to read `.opensrc/` reference patterns for the current implementation layer

Hooks are not yet created because no application source exists yet. Create them as each development phase begins.
