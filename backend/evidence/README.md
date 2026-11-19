# Operational and Gate Evidence Format

This directory stores dated JSON evidence records for Recourse (`operations` Requirement 24 & 25.1; `roadmap` task 1.1).

## Immutability Rule

- Every new check writes a **new dated file**.
- A new check **never overwrites** an earlier evidence file.
- A `live` or `deployed` evidence file **never overwrites** a `local` file.
- A `local` or `synthetic` record is never live readiness evidence.
- A missing resource is a failure (`outcome: "fail"`) and is never marked `pass`.

## Base Format (`recourse-evidence-v1`)

Owned by `operations` (task 12.1) and validated by `scripts/validate_evidence.py` and `app.core.evidence.BaseEvidenceRecord`:

```json
{
  "schema": "recourse-evidence-v1",
  "date": "2026-11-19",
  "scope": "short description of what was checked",
  "boundaries": {
    "deployed": false,
    "live_access_verified": false
  },
  "kind": "local",
  "check": "named_check_id",
  "command": "exact command executed",
  "resource_id": "exact resource or model id returned by provider",
  "region": "europe-west1",
  "outcome": "pass",
  "error_class": null,
  "redactions": [
    "bearer tokens removed",
    "no client names, party names or matter text logged"
  ],
  "commit": "git-sha",
  "image_digest": "sha256:..."
}
```

Required invariants:
- `kind`: one of `local`, `synthetic`, `deployed`, `live`.
- `outcome`: one of `pass`, `fail`, `blocked`, `not_run`.
- `fail` and `blocked` outcomes must include a non-empty `error_class`.
- `commit` or `source_sha256` must be present.
- `redactions` must list what was removed; no secret, token, private matter or client name may appear.
- For price reviews, include `rate_review` (`source`, `reviewed_on`, `valid_until`, `loaded_automatically: false`).

## Roadmap Gate Extension (`recourse-gate-evidence-v1`)

Extends `recourse-evidence-v1` (never a second base format). Files are named `gate-<requirement>-<item>-<date>.json` in `backend/evidence/`:
- `schema`: `"recourse-gate-evidence-v1"`
- `gate`: roadmap requirement and item (for example `"5.1 vertex_primary"`)
- `kind`: `local | deployed | live | review | approval | pilot`
- `build`: `{"git_sha": "...", "image_digest": "..."}`
- `checked_at`: ISO-8601 UTC timestamp
- `checked_by`: person or tool
- `outcome`: `pass | fail | blocked | not_run`
- `stale_if`: list of bound inputs whose change marks the record stale
- Optional `datasets`, `artifacts`.

## Approval Record Extension (`recourse-approval-v1`)

Extends `recourse-evidence-v1` for signed governance acts (`pilot_entry`, `pilot_completion`, `category_activation`, `recording_release`):
- `schema`: `"recourse-approval-v1"`
- `kind`: `"approval"`
- `type`: `pilot_entry | pilot_completion | category_activation | recording_release`
- `approval_scope`: category and version, jurisdiction, source set, professionals, user count
- `inputs`: list of `{"record_id": "...", "sha256": "..."}` bound at approval time
- `approvers`: list of `{"name": "...", "capacity": "..."}`
- `valid_until`: ISO date (`YYYY-MM-DD`)
- `supersedes`: previous approval record id, if any.

## Validating a File

```bash
python3 scripts/validate_evidence.py backend/evidence/<file>.json
```
