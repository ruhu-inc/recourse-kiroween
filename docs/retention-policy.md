# Recourse Data Retention Policy (Provisional)

> **Status:** Provisional — pending owner and legal counsel approval (`operations` Requirement 29, task 13.1). No fixed retention durations are invented prior to owner approval, and no automated bucket lifecycle deletion rule is enabled until approved.

This document is the single retention-class policy referenced by `matters-and-memory`, `private-documents`, `screening-and-consultation`, `professional-presence`, and `operations` (canonical code registry: `backend/app/core/retention.py`).

## Retention Classes

| Class | Keep period | Deletion trigger | Legal / professional exception |
|---|---|---|---|
| `abandoned_drafts` | Provisional (pending owner & counsel approval) | Client deletion or approved inactivity expiry | None unless converted into a submitted inquiry or active matter |
| `submitted_inquiries` | Provisional (pending owner & counsel approval) | Client whole-matter deletion request or approved expiry | Content-free deletion tombstone and disclosed professional retention obligations |
| `documents_and_extractions` | Provisional (pending owner & counsel approval) | Client document or matter deletion (every stored generation purged after commit, retried on reconcile sweep) | GCS 7-day soft-delete window and database backups until window expiry |
| `consent_and_authority_receipts` | Provisional (pending owner & counsel approval) | Approved expiry after matter/mandate closure | Retained as content-free audit proof of grant, refusal or revocation |
| `audit_and_operational_logs` | Provisional (pending owner & counsel approval) | Approved log-sink retention expiry | Content-free operational and operator-action records for security and audit |
| `professional_records` | Provisional (pending owner & counsel approval) | Practice/profile closure after approved period | Regulatory, indemnity and professional-conduct retention obligations |
| `matter_work_memory` | Provisional (pending owner & counsel approval) | Client forgetting request, supersession or matter deletion | Content-free tombstone prevents stale resurrection; backup window applies |
| `backups` | Provisional (pending owner & counsel approval) | Rolling expiry of Cloud SQL backups and GCS 7-day soft-delete | Deleted active data remains in encrypted backups until backup expiry; restore test required before claiming verified |

## Backup Windows and Honest Deletion Disclosure

- **Cloud SQL backups:** Deleted records disappear from active tables immediately on commit, but remain inside rolling encrypted backups until the configured backup window expires. Backups are not claimed verified until a scratch-instance restore is executed and recorded as evidence.
- **Google Cloud Storage (Private Documents):** Active object deletion purges every stored generation by number after the database deletion commits (with reconcile-sweep retries on transient failure). The bucket retains a **7-day soft-delete window** before final storage reclamation.
- **Profile vs Private-Record Deletion:** Account/profile deletion is kept separate from private matter and document deletion.
