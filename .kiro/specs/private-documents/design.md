# Design Document
## Overview
This design covers a client's own files, from upload to anchored, confirmed readings. It states the target contract from `requirements.md` and records implementation evidence observed at repository HEAD `8baa52e`. Symbol names and contracts are authoritative; source lines are snapshot aids only. It absorbs the private-document parts of `docs/10`, the reading and contract-set parts of `docs/11` (R25) and decision D38 of `docs/06`.
The design has six parts:
1. **Upload.** `POST /v1/matters/{matter_id}/documents` reads the raw body as a bounded stream, sniffs the real type, writes the original to private storage with a create-only write, and stores a `quarantined` version and its first job in one transaction.
2. **Scan and extract.** A worker runs one bounded stage per `document_version` job. The scan stage asks ClamAV for a verdict. The extract stage reads a PDF with pypdf or a DOCX with the standard library and stores an extraction and its anchors. A missing provider keeps the version where it is.
3. **Anchor and confirm.** Anchors bind blocks to byte ranges of the extraction text. The client confirms or rejects document facts. For a document with tracked changes or comments the client selects and confirms a reading. Several readings can form a contract set.
4. **Use.** `legal-research` reads confirmed readings only, through `research/inputs.py:document_context`. A review scope names what a research request covers.
5. **Change.** Replacing a document supersedes the old version. Deleting tombstones the document. Both invalidate facts, anchors, readings, sets, scopes and assessments in the same transaction. A stale job writes nothing.
6. **Purge.** After a deletion commits, the API deletes every stored generation of the originals. A failure is retried by the worker's reconcile sweep.
7. **Recipient read.** `screening-and-consultation` owns immutable package membership and the exact attempted-access decision. This feature owns only the guarded read of a selected file or excerpt. It returns no bytes until the screening-owned Gate allows that exact recipient, purpose, package hash and revision.
The design makes the same decision twice, on purpose. The API checks type, size and ownership. The worker checks the original again by SHA-256 before it extracts, and checks the real scan verdict before it advances.
Everything about job claiming, leases, fencing and dispatch belongs to `durable-runtime`. Everything about what a model does with the evidence belongs to `legal-research`. This design covers the document stage, its records and the hand-off.
## Architecture
### Sequence: upload, scan, extract, confirm
```mermaid
sequenceDiagram
    autonumber
    actor C as Client (web app)
    participant API as Backend API
    participant GCS as Private bucket
    participant DB as Cloud SQL
    participant CT as Cloud Tasks
    participant W as Worker service
    participant AV as ClamAV sidecar
    C->>API: POST /v1/matters/{id}/documents (raw body, Content-Type)
    API->>DB: load matter for owner (404 if not theirs)
    API->>API: bounded read, sniff type, compare declared type
    API->>DB: dedupe by SHA-256 (200 if found)
    API->>GCS: put create-only, opaque name
    API->>DB: version = quarantined, job = queued (one commit)
    API->>CT: wake job (after commit)
    API-->>C: 201 document view (quarantined)
    CT->>W: authenticated wake
    W->>DB: claim job, lock document and version
    W->>GCS: get original
    W->>AV: INSTREAM bytes
    AV-->>W: OK or FOUND (anything else: no verdict)
    W->>DB: clean: scanning, extracting; stage next job (one commit)
    CT->>W: wake extract job
    W->>GCS: get original, check SHA-256
    W->>W: parse PDF or DOCX (no network, no execution)
    W->>DB: extraction + anchors; ready, partial or needs_confirmation
    loop every 3 s while uploading, scanning or extracting
        C->>API: GET /v1/matters/{id}/documents
        API-->>C: states, extraction summary, model_eligible
    end
    C->>API: GET .../readings, POST .../readings, POST .../confirm
    API->>DB: reading confirmed; version needs_confirmation to ready
```
### Version lifecycle
The transitions are in `documents/states.py:ALLOWED` and enforced by `check_transition`.
```mermaid
stateDiagram-v2
    [*] --> uploading
    uploading --> quarantined
    quarantined --> scanning: clean
    quarantined --> rejected: infected
    scanning --> extracting
    extracting --> ready: complete
    extracting --> partial: pages or parts not read
    extracting --> needs_confirmation: revisions, comments, uncertain OCR
    extracting --> rejected: unsafe or unsupported
    extracting --> failed: integrity mismatch
    needs_confirmation --> ready: reading confirmed
    ready --> [*]
    partial --> [*]
    rejected --> [*]
    failed --> [*]
```
`uploading` is only the state during the insert. A stored version is already `quarantined`. `scanning` is passed through inside one transaction after a clean verdict.
### Change and delete
```mermaid
flowchart TD
    A[replace or delete] --> B[lock document]
    B --> C[facts invalidated, anchors invalid]
    C --> D[live readings invalidated]
    D --> E[contract sets with those readings invalidated]
    E --> F[review scopes invalidated]
    F --> G[assessments of the matter marked stale]
    G --> H[extractions invalidated, text and revision map cleared]
    H --> I{delete?}
    I -- yes --> J[commit, then delete stored generations]
    J -- failure --> K[reference kept; reconcile sweep retries]
    I -- no --> L[commit; previous original kept]
```
### Lock order
Every path that can touch both records follows one order: lock the Document first, then lock the selected or current Version, then lock readings, contract sets or scopes in stable id order. This applies to stage jobs, replacement, deletion, deduplication against the active version, reading confirmation and the Recipient read. A caller that starts from a version id first reads its `document_id` without a row lock, locks the Document, then reloads and locks the Version and verifies that the relationship and active-state predicates did not change. No path locks Version and then Document.

The current implementation violates this target: `documents.service.lock_active_version` acquires the Version with `FOR UPDATE` and then the Document, while replace and tombstone acquire Document first. Requirement 9.9 and task 1.3 therefore remain not built. M4 document concurrency acceptance needs a two-session overlap test for stage-versus-replace and stage-versus-delete before this invariant can be marked built.

### Sequence: Recipient read after screening
```mermaid
sequenceDiagram
    actor R as Authorised Recipient user
    participant DR as Document read service
    participant SG as Screening-owned Gate
    participant DB as Cloud SQL
    participant OS as Private object storage
    R->>DR: read(file/excerpt, recipient, purpose, package hash/revision)
    DR->>SG: decide(AttemptedAccess with exact member)
    SG->>DB: read live Screening, consent and package membership
    alt denied, stale or incomplete
        SG-->>DR: allowed=false + content-free reasons
        DR-->>R: 409 screening_required; no payload
    else allowed
        SG-->>DR: allowed=true + matched revisions
        DR->>DB: lock Document, then Version; verify exact membership and retention
        DR->>OS: read only approved bytes, if the route returns original content
        DR-->>R: approved file or excerpt only
    end
```

The screening spec is the single normative owner of consent, Clearance, package membership and the Gate decision. This spec is the single normative owner of the Recipient read. The acyclic implementation order is: screening task 1 establishes the Gate and immutable membership contract; documents task 11.1 implements the guarded read; screening task 9.1 uses that read in the sharing UI/workflow. Before the Gate succeeds, the recipient side stores only an opaque held reference and content-free status. No file bytes, excerpt, quote, extracted text, filename, source reference or model context crosses the recipient boundary.
## Components and Interfaces
### Endpoints
All endpoints need a signed-in user and belong to the owner of the matter. Errors use the problem shape of `app/core/problem.py`, rendered by the handler in `app/main.py` as the body `{code, message, retryable, correlation_id}`. There is no `status` and no `detail` field in the body. The HTTP status is the response status. Unknown rejection codes in the documents router map to 422 "Request rejected." (`api/documents.py:_problem`).
Documents (`app/api/documents.py`, prefix `/v1/matters`):
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /{matter_id}/documents` | raw body; `Content-Type` is the declared type | 201 `{document, deduplicated: false, limits}`; 200 with `deduplicated: true` | 401; 404; 400 `empty_file`; 413 `file_too_large`; 415 `unsupported_type`, `type_mismatch`; 503 `document_storage_blocked`; 503 `document_storage_unavailable` (retryable) |
| `GET /{matter_id}/documents` | none | `{documents[], limits}` | 404 |
| `GET /{matter_id}/documents/{document_id}` | none | document view | 404 |
| `DELETE /{matter_id}/documents/{document_id}` | none | 204 | 404 (also when already deleted) |
| `POST /{matter_id}/documents/{document_id}/replace` | raw body | 201 `{document, deduplicated}`; 200 when deduplicated | as upload, plus 404 |
| `GET /{matter_id}/documents/{document_id}/facts` | none | `{facts[]}`: `id, anchor_id, assertion, assertion_kind, state, uncertainty, revision` | 404 |
| `POST /{matter_id}/document-facts/{fact_id}/confirm` and `/reject` | none | the fact | 404; 409 `fact_not_candidate` |
Readings and contract sets (`app/api/readings.py`, prefix `/v1/matters`). Bodies are parsed by hand, extra fields are refused, and a bad body gives 422 `invalid_request` without echoing it:
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `GET /{matter_id}/documents/{document_id}/readings` | none | candidates: views, revisions, hashes, features, warnings, readings, `default_view: null` | 404 |
| `POST /{matter_id}/documents/{document_id}/readings` | `client_request_id` (1 to 64), `view`, `expected_extraction_hash`, `expected_revision_map_hash` (64 chars each), `selected_revision_ids[]` (max 500), `alternative_anchor_ids[]` (max 500) | 201 reading; 200 on replay | 404; 422 `bad_view`, `view_not_available`, `revision_selection_required`, `revision_selection_unsupported`; 409 `extraction_hash_mismatch`, `revision_map_hash_mismatch`, `version_not_current`, `extraction_not_ready`, `idempotency_conflict` |
| `GET /{matter_id}/documents/{document_id}/readings/{reading_id}` | none | reading | 404 |
| `POST /{matter_id}/documents/{document_id}/readings/{reading_id}/confirm` | `expected_revision` (>= 1) | reading | 404; 409 `revision_conflict`, `reading_not_current`, `reading_unsupported` |
| `POST /{matter_id}/contract-sets` | `client_request_id`, `members[]` (`reading_version_id`, `role`, `label?`), `assertions[]`, `gaps[]`, `unresolved_conflicts[]` | 201 set; 200 on replay | 404; 422 `bad_members`, `too_many_items`, `duplicate_member`, `bad_role`, `one_main_required`, `duplicate_document`, `bad_assertion`, `assertion_not_confirmed`, `assertion_anchor_required`, `bad_gap`, `bad_conflict`; 409 `member_not_confirmed`, `idempotency_conflict` |
| `GET /{matter_id}/contract-sets` and `/{set_id}` | none | `{contract_sets[]}` or one set | 404 |
| `POST /{matter_id}/contract-sets/{set_id}/confirm` | `expected_revision` | set | 404; 409 `revision_conflict`, `set_not_current` |
No owner route exists for proposing a document fact, creating a review scope, reading an anchor or an extraction, confirming an extraction, or downloading an original.

Target Recipient interface (Requirement 28): `GET /v1/recipients/{recipient_agent_id}/packages/{package_id}/documents/{document_id}/versions/{version_id}` and an excerpt form identified by anchor and byte range receive no authority from path ids. The authenticated caller must be allowed to act for the Recipient. The service constructs an exact `AttemptedAccess` with matter, Recipient, purpose, file or excerpt ids, package hash and revision, calls the screening-owned Gate, and returns 409 `screening_required` without content unless `allowed` is true. On success it rechecks membership and reads only the consented version or excerpt. The final route spelling may follow the screening package API, but the typed input and gate order are fixed.
Document view (`api/documents.py:_document_view`, `documents/service.py:version_summary`): `id, matter_id, state, revision, current_version_id, versions[]`. A version holds `id, state, state_reason, detected_type, size_bytes, page_count, sha256, uploaded_at, supersedes_id, superseded, retention_state, model_eligible, extraction` where `extraction` holds `id, status, parser_version, ocr_version, language, pages_attempted, pages_recovered, missing_pages, warnings, has_tracked_changes, has_comments, whole_document_coverage`. The detected type is the short name (`pdf`, `docx`, `png`, `jpeg`). The app's `DocumentVersionView.detected_type` is typed as a MIME string, and `documentTypeLabel` looks it up in a MIME table, so the type label always falls back to "Document" (see the gaps table).
### Services
| Service | Responsibility |
|---|---|
| `app/api/documents.py` | HTTP mapping for upload, list, get, delete, replace and facts. Owns `_read_body` (bounded stream), `_blocked`, the post-commit `_wake`, and the delete-then-purge order. |
| `app/api/readings.py` | HTTP mapping for readings and contract sets. Hand-parsed bodies, stable codes. |
| `app/documents/service.py` | `sniff_type`, `validate_upload`, `create_document`, `replace_document`, `tombstone_document`, `purge_originals`, `lock_active_version`, `transition`, `apply_scan_result`, facts, `create_review_scope`, `version_summary`. Every lookup filters on owner and matter. |
| `app/documents/pipeline.py` | `process_version`: one stage per call. `_scan_step`, `_extract_step`, `_extract_docx`, `_extract_pdf`, `_extract_image`. |
| `app/documents/jobs.py` | `enqueue_version_job` (one active job per version), `process` (runs a claimed job, stages the next stage, maps blocked to a refunded release), `pending_dispatch_job_id`, `build_providers`. |
| `app/documents/pdf.py`, `docx.py` | Hostile-input parsers with content-free rejection codes. |
| `app/documents/providers.py`, `interfaces.py` | `GcsStorage`, `ClamdScanner`, `LocalFilesystemStorage` (development only), the `ObjectStorage`, `MalwareScanner` and `OcrProvider` protocols, `storage_status`, `build_*`. `build_ocr()` returns `None`. |
| `app/documents/readings.py` | `candidates`, `create_reading`, `confirm_reading`, `reading_hash_payload`, `derive_features`, `view_availability`, `reading_ref`. |
| `app/documents/contract_sets.py` | `create_contract_set`, `confirm_contract_set`, `_gaps`, `_conflicts`, `detect_references`, `contract_set_json`. |
| `app/documents/invalidation.py` | `invalidate_readings`, `cascade_from_readings`, `retire_sets`. Models only, so `service` can call it without a cycle. |
| `app/documents/hashing.py` | `canonical_json` and `sha256_hex`. The encoding never changes silently. |
| `app/research/inputs.py` (`legal-research`) | `resolve` (loads the review scope and checks readings are confirmed) and `document_context` (builds bounded document evidence from confirmed readings). |
| `app/research/dependents.py` (`legal-research`) | `mark_stale`: called from `_invalidate_dependents` in the same transaction. |
| `screening-and-consultation` Gate | Owns package membership, Clearance, substantive consent and the exact `AttemptedAccess` decision. This feature calls it and never reimplements those rules. |
| target Recipient document reader | After an allowed Gate result, rechecks exact package membership and enforces the file/excerpt read. It acquires Document before Version and returns no broader material. |
| `app/workers/service.py:purge_deleted_originals` (`durable-runtime`) | The reconcile sweep step that retries deletes. |
| `app/core/capabilities.py:document_capability` | The capability report. |
| `frontend/src/components/MatterDocuments.tsx` | The documents panel: states, "What your agent found", fact confirm and reject. |
| `frontend/src/App.tsx` (`attach`, `loadDocuments`) | Upload loop, 3 second polling while a version is busy. |
| `frontend/src/lib/api.ts`, `documentNames.ts` | Client calls (`uploadDocument`, `listDocuments`, `documentFacts`, `decideDocumentFact`), local file-name memory. |
### Settings
`DOCUMENTS_*` environment variables (`documents/settings.py`): `max_file_bytes` (20 MiB, up to 100 MiB), `max_pages_per_file` (100), `max_pages_per_review` (200), `storage_backend` (`none`, `local`, `gcs`), `gcs_bucket`, `scanner_backend` (`none`, `clamd`), `clamd_host`, `clamd_port`, `clamd_timeout_seconds` (60), and the ZIP bounds `zip_max_entries` (1000), `zip_max_entry_bytes` (50 MiB), `zip_max_total_bytes` (200 MiB), `zip_max_ratio` (100). The first deployment uses the private bucket `recourse-private-documents-recourse-513902` in `europe-west1` (uniform access, public access prevention, versioning, 7-day soft delete) and the ClamAV 1.4 sidecar pinned by digest in the `recourse-worker` service. The setup record is `infra/cloud-run/documents-setup.md`. Its live checks are `operations` evidence for old task 10.11.
### Extraction rules
PDF (`pdf.py`):
- pypdf 6.1.3, `strict=False`, no rendering. Encrypted files are rejected. Dictionaries and arrays reachable from the trailer are walked for `/JavaScript`, `/Launch`, `/EmbeddedFile`, `/EmbeddedFiles`, `/SubmitForm`, `/ImportData`, `/RichMedia`, and for `/JS` inside an action. Stream data is not searched.
- A page with no extractable text is listed in `missing_pages`. One anchor per page with text: kind `paragraph`, reference `page{n}`, real page number.
DOCX (`docx.py`):
- Container checks first, then each `.rels` for external targets, then each XML part for DTD or entity declarations, then text.
- Body paragraphs `p{n}` and table cells `t{n}r{r}c{c}`, looking through content controls and alternate content. Text in tracked deletions is skipped.
- Revision map: one entry per tracked change in the body with its kind (`insert`, `delete`, `move_from`, `move_to`, `format`), block reference, text and unverified author and date.
Images (`pipeline.py:_extract_image`): with no OCR provider the extraction has no text and one missing page. With a provider the page text is labelled unverified.
### Reading rules
`view_availability` (readings.py:86):
| Document | `as_authored` | `proposed_changes_applied` | `proposed_changes_rejected` | `confirmed_clean_copy` |
|---|---|---|---|---|
| No revisions, no comments | available | `no_tracked_changes` | `no_tracked_changes` | available |
| Comments only | available | `no_tracked_changes` | `no_tracked_changes` | `document_has_revisions` |
| Tracked changes, mapped | `view_not_renderable` | available (all revisions) | `view_not_renderable` | `document_has_revisions` |
| Tracked changes, no map | `view_not_renderable` | `revision_map_unavailable` | `view_not_renderable` | `document_has_revisions` |
The extracted text of a revision-bearing DOCX holds proposed insertions and omits proposed deletions, so only the applied view can be rendered. The original wording is not reconstructible.
A reading is `unconfirmed` or `confirmed` (live), then `superseded` or `invalidated`. A reading with an unsupported feature (`ocr_uncertain_words`, `revision_map_unavailable`, `revisions_in_unextracted_parts`) can be recorded and can never be confirmed.
### Contract set rules
A set holds 1 to 20 confirmed readings, exactly one `main`. Gaps are detected by matching "Schedule A" style references in the main document's text against the labels of `schedule` members. Conflicts are declared, or detected when more than one non-schedule member exists and no `precedence` assertion does. `ready_for_advice` is `confirmed` with no gap and no conflict.
## Data Models
### PrivateDocument (`private_documents`)
`owner_user_id`, `matter_id`, `state` (`active | tombstoned`), `tombstoned_at`, `revision`.
### PrivateDocumentVersion (`private_document_versions`)
`owner_user_id`, `matter_id`, `document_id`, `sha256`, `storage_ref`, `detected_type`, `size_bytes`, `page_count`, `uploaded_at`, `state`, `state_reason`, `supersedes_id`, `superseded`, `retention_state` (`retained | tombstoned | invalidated`), `scan_result_id`, `scan_verdict`, `client_label_hash` (never written), `revision`.
Constraint: partial unique index `uq_doc_version_dedupe` on `(document_id, sha256)` where the state is not `rejected` or `failed` and the version is not superseded.
### ExtractionVersion (`document_extraction_versions`)
`owner_user_id`, `matter_id`, `document_version_id`, `document_sha256`, `parser_version`, `ocr_version`, `extraction_hash`, `language`, `pages_attempted`, `pages_recovered`, `missing_pages`, `warnings`, `status` (`complete | partial | needs_confirmation | invalidated`), `has_tracked_changes`, `has_comments`, `text_content`, `revision_map`.
`extraction_hash` is the SHA-256 of the extraction text. `text_content` and `revision_map` are set to null on invalidation. There is no unique constraint that limits a version to one active extraction. The pipeline checks for one before it extracts.
### PrivateDocumentAnchor (`private_document_anchors`)
`owner_user_id`, `matter_id`, `extraction_version_id`, `block_kind` (`paragraph | table_cell`), `block_ref`, `byte_start`, `byte_end`, `quote_hash`, `page`, `bbox`, `printed_page_label` (never written), `valid`.
### DocumentFact (`document_facts`)
`owner_user_id`, `matter_id`, `anchor_id`, `assertion`, `assertion_kind`, `state`, `supersedes_id` (never written), `uncertainty` (a float), `revision`.
### ReviewScope (`document_review_scopes`)
`owner_user_id`, `matter_id`, `document_version_ids`, `objective`, `represented_party`, `jurisdiction`, `requested_depth`, `exclusions` (the last four are never written by `create_review_scope`; research reads `jurisdiction`), `missing_schedules`, `reading_version_ids`, `contract_set_version_id`, `state` (`active | invalidated`), `revision`.
### RecipientReadRequest and RecipientReadDecision (typed interfaces, no table owned here)
`RecipientReadRequest` carries caller principal, matter, Recipient agent, purpose, exactly one file version or excerpt anchor and byte range, package id, package hash and package revision. The screening-owned `AttemptedAccess` adds fields and fact keys where relevant. `RecipientReadDecision` returns `allowed`, matched Screening/consent/package ids and revisions, and content-free reason codes. This feature stores no duplicate consent or membership record; it binds a successful read audit to the screening decision id and exact member.
### DocumentReadingVersion (`document_reading_versions`)
`owner_user_id`, `matter_id`, `document_id`, `document_version_id`, `extraction_version_id`, `client_request_id`, `request_hash`, `document_sha256`, `extraction_hash`, `revision_map_hash`, `view`, `selected_revision_ids`, `detected_features`, `omitted_features`, `unsupported_features`, `revision_metadata`, `alternative_anchor_ids`, `reading_hash`, `state`, `state_reason`, `confirmed_by_user_id`, `confirmed_at`, `supersedes_id`, `revision`.
Constraints: `uq_reading_request` on `(owner_user_id, client_request_id)`; `uq_reading_live_version`, a partial unique index on `document_version_id` where the state is `unconfirmed` or `confirmed`.
### ContractSetVersion and ContractSetMember
Set: `owner_user_id`, `matter_id`, `client_request_id`, `request_hash`, `assertions`, `gaps`, `unresolved_conflicts`, `set_hash`, `state`, `state_reason`, `confirmed_by_user_id`, `confirmed_at`, `supersedes_id`, `revision`. Constraints: `uq_contract_set_request` on `(owner_user_id, client_request_id)`; `uq_contract_set_live_matter`, a partial unique index on `matter_id` where the state is live.
Member: `contract_set_id`, `reading_version_id`, `reading_hash`, `role`, `label`, `position`. Unique on `(contract_set_id, reading_version_id)`. Members are never updated.
### Reading hash
`reading_hash_payload` serialises schema `document-reading-1`, document SHA-256, extraction hash, revision-map hash, view, sorted selected revision ids, sorted detected, omitted and unsupported features, and the alternative anchors (block reference, byte range, quote hash) sorted by their own hash. `sha256_hex` of the canonical JSON is the hash.
### Set hash
`create_contract_set` serialises schema `contract-set-1`, members as role, label and reading hash, assertions with the member reading hashes and the anchor descriptors (not anchor ids), gaps as kind, label and source, and conflicts as kind, statement, source and member reading hashes. Every list is sorted by its own hash.
## Key invariants
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | Every document lookup filters on owner and matter, so a foreign id looks missing. | `documents/service.py:load_document`, `load_matter`, `load_anchor_owned`; `readings.py:load_reading`; `contract_sets.py:load_contract_set` |
| 2 | Detected type comes from the leading bytes and must equal the declared type. | `service.py:sniff_type`, `validate_upload` |
| 3 | The body is read as a bounded stream. | `api/documents.py:_read_body` |
| 4 | An original is written create-only and is never overwritten. | `providers.py:GcsStorage.put` (`ifGenerationMatch=0`) |
| 5 | A version is `quarantined` only after its original is written, and its first job is staged in the same transaction. | `service.py:_store_version` |
| 6 | Only an explicit `OK` or `FOUND` reply is a verdict. Anything else raises and keeps quarantine. | `providers.py:ClamdScanner.scan`; `pipeline.py:_scan_step`; `jobs.py:process` |
| 7 | A scan result applies once. The id is derived from the engine and the SHA-256. | `service.py:apply_scan_result` |
| 8 | Lifecycle transitions are checked in code. | `states.py:check_transition`; `service.py:transition` |
| 9 | Only `ready` or `partial` retained, current versions of an active document are model-eligible. | `states.py:MODEL_ELIGIBLE`; `service.py:version_summary`; `research/inputs.py:document_context` |
| 10 | The extract stage re-hashes the original before it reads it. | `pipeline.py:_extract_step` |
| 11 | One active job per version; a stage advances once; the next stage is staged in the same commit. | `jobs.py:enqueue_version_job` (index `uq_job_document_version_active`), `process` |
| 12 | A job for a tombstoned, superseded or invalidated version writes nothing. | `service.py:lock_active_version` (`StaleJob`); `pipeline.py:process_version` |
| 13 | A blocked stage waits; it is never marked done and never advances. | `jobs.py:process` (`release_after_failure`, `refund_attempt=True`) |
| 14 | PDF and DOCX are parsed as hostile input with content-free rejection codes. | `pdf.py:extract_pdf`; `docx.py:_check_container`, `_parse`, `extract_docx` |
| 15 | Missing pages and unread parts make the extraction partial. | `pdf.py:extract_pdf`; `docx.py:extract_docx`; `pipeline.py:_extract_pdf`, `_extract_docx` |
| 16 | A reading is always an explicit choice, and an unsupported feature blocks confirmation. | `readings.py:candidates` (`default_view` null), `confirm_reading` |
| 17 | The reading hash binds the view, so a new view is a new hash. | `readings.py:reading_hash_payload` |
| 18 | A new selection supersedes the live reading and invalidates sets and scopes. | `readings.py:create_reading`; `invalidation.py:cascade_from_readings` |
| 19 | The newest upload controls nothing; precedence exists only as a confirmed, anchored assertion. | `contract_sets.py:create_contract_set`, `_conflicts` |
| 20 | A missing schedule is recorded as a gap and never filled in. | `contract_sets.py:_gaps` |
| 21 | Replace and delete invalidate dependants in the same transaction as the change. | `service.py:_invalidate_dependents`, `replace_document`, `tombstone_document` |
| 22 | Originals are deleted only after the deletion commits, by generation, with the reference kept until the bytes are gone. | `api/documents.py:delete_document`; `service.py:purge_originals`; `providers.py:GcsStorage.delete` |
| 23 | An invalidated fact cannot be confirmed. | `service.py:decide_fact` (`load_anchor_owned` requires a valid anchor) |
| 24 | Errors carry stable codes and fixed messages. | `api/documents.py:_REJECT_MESSAGE`; `api/readings.py:_MESSAGE`, `_parse` |
| 25 | Document text reaches a model only inside a block marked untrusted quoted data. | `research/assessing.py:_SYSTEM` and the prompt builder |
| 26 | Every response is `no-store, private`. | `core/response_headers.py:PrivateResponseHeaders` |
| 27 | Every lifecycle and Recipient-read path that locks both rows takes Document before Version. | Target `service.lock_active_version`, replace, tombstone, reading and Recipient read; current stage path violates this and task 1.3 is open. |
| 28 | Package membership and access are decided only by the screening-owned Gate; this feature releases only the exact member after `allowed=true`, and no recipient-side bytes exist before then. | Target Recipient reader; not built. |
## Correctness Properties
The repo already uses Hypothesis (`backend/.hypothesis`). Each property below is checkable with generated inputs.
### Property 1: Only checked content is eligible
For any version, `model_eligible` is true only WHEN its scan verdict is `clean`, its state is `ready` or `partial`, its retention state is `retained`, it is not superseded and its document is active.
**Validates: Requirements 7.9, 8.5, 8.6**
### Property 2: Scan fails closed
For any scanner reply that is not a text ending in `OK` without `FOUND`, or in `FOUND`, the version stays `quarantined` and no extraction exists.
**Validates: Requirements 7.2, 7.3, 7.4, 7.5**
### Property 3: Foreign ids look missing
For any route and any id that belongs to another owner or another matter, the response equals the response for an id that does not exist.
**Validates: Requirements 1.3, 4.3, 14.6, 16.8, 18.5, 23.2**
### Property 4: Stages are idempotent
For any sequence of job deliveries, a version has at most one queued or running job, the scan advances once, the extraction exists once, and a duplicate delivery changes nothing.
**Validates: Requirements 7.7, 7.8, 9.2, 9.3, 9.8**
### Property 5: Invalidation is final
For any replace or delete, every fact, anchor, reading, set and scope derived from the old version is not live afterwards, and no later job, confirm call or selection makes any of them live again.
**Validates: Requirements 19.5, 24.1, 24.5, 24.6, 24.7, 24.8**
### Property 6: Reading hash sensitivity
For any extraction, changing the view, the selected revisions, the features or the alternative anchors changes the reading hash, and repeating the same input gives the same hash. Reordering lists does not change it.
**Validates: Requirements 19.1, 19.2, 19.3**
### Property 7: Set hash and precedence
For any members, assertions, gaps and conflicts, the set hash does not depend on listing order or upload time, and a set with more than one non-schedule member and no precedence assertion always has an unresolved conflict.
**Validates: Requirements 20.6, 20.8, 21.3, 21.6**
### Property 8: Confirmation cannot hide an unsupported feature
For any reading with an unsupported feature, `confirm_reading` refuses with `reading_unsupported` and the reading stays `unconfirmed`.
**Validates: Requirements 18.10**
### Property 9: Partial is never whole
For any extraction with a missing page or an unread part, `whole_document_coverage` is false and the reading's omitted or unsupported features name the part.
**Validates: Requirements 4.7, 13.3, 13.4**
### Property 10: Anchor fidelity
For any anchor, the SHA-256 of `text_content[byte_start:byte_end]` (as UTF-8 bytes) equals `quote_hash`, and no operation changes the three fields.
**Validates: Requirements 14.2, 14.4, 15.3**
### Property 11: Delete durability
For any deletion, the stored original is removed only after the deletion commits. If the delete from storage fails, the reference stays and a later sweep removes the bytes.
**Validates: Requirements 23.5, 23.6, 23.7**
### Property 12: No content in errors
For any rejected upload, reading or contract set, the response body and the log lines contain no part of the submitted bytes, text or file name.
**Validates: Requirements 2.8, 25.1, 25.2, 25.3**
### Property 13: Untrusted text is inert
For any document text, including text that issues instructions, no state, permission, fact, memory, share or fetch changes because of it.
**Validates: Requirements 26.2, 26.3, 26.4**
### Property 14: Document-before-Version lock order
For any document lifecycle or Recipient-read operation that needs both rows, every recorded lock trace acquires the Document before the Version, and any concurrent stage, replacement or deletion serializes or retries without a deadlock or partial write.
**Validates: Requirements 5.2, 9.9**
### Property 15: Recipient reads disclose only an authorised member
For any Recipient read attempt, no content is returned unless the screening-owned Gate allows the exact matter, Recipient, purpose, file or excerpt, package hash and revision; when it allows, the response contains only that consented version or excerpt.
**Validates: Requirements 28.3, 28.4, 28.5, 28.6, 28.7, 28.8**
## Error Handling
| Condition | Response | Raised in |
|---|---|---|
| No sign-in | 401 `unauthorized` | `core/auth.py` |
| Matter, document, fact, reading or set not the caller's, or missing | 404 `not_found` | `service.DocumentNotFound` mapped by each route |
| Body over the limit (declared or streamed) | 413 `file_too_large` | `api/documents.py:_read_body`, `service.validate_upload` |
| Empty body | 400 `empty_file` | `service.validate_upload` |
| Unknown type, or declared type differs | 415 `unsupported_type`, `type_mismatch` | `service.validate_upload` |
| Storage not configured | 503 `document_storage_blocked` | `api/documents.py:_blocked` |
| Storage write fails | 503 `document_storage_unavailable`, retryable; rollback | `api/documents.py` |
| Fact is not a candidate | 409 `fact_not_candidate` | `service.decide_fact` |
| Reading or set hash drift, stale revision, unsupported feature | 409 codes in the endpoint table | `readings.py`, `contract_sets.py` |
| Reading or set request invalid | 422 codes in the endpoint table; 422 `invalid_request` for a malformed body | `api/readings.py` |
| Scan or extract blocked | no HTTP error; version keeps its state and a `blocked:` reason; job returns to `queued` | `jobs.py:process` |
| Unsafe or unreadable file in extraction | version `rejected` with a code such as `pdf_encrypted`, `pdf_active_content`, `pdf_unreadable`, `pdf_too_many_pages`, `docx_macros`, `docx_dtd_forbidden` | `pipeline.py` |
| Stored bytes do not match the SHA-256 | version `failed`, reason `integrity_mismatch` | `pipeline.py:_extract_step` |
| Illegal lifecycle transition | `IllegalTransition` (a bug, never reached by a route) | `states.py` |
| Late job for a dead version | job done, no write | `service.StaleJob` |
| Recipient read lacks current exact Gate approval or package membership | 409 `screening_required`; no file, excerpt, metadata or recipient-side payload | screening-owned Gate, then target Recipient reader |
| Lifecycle code attempts Version-before-Document locking | refuse/retry before mutation; treat any observed deadlock as a failing concurrency test | target lock helpers |
Review-scope codes exist in the service only: `version_not_ready` (409), `page_count_unknown` and `review_page_limit` (422), `set_not_current`, `reading_not_confirmed`, `reading_not_in_scope` (default 422), and `DocumentNotFound`. They are not reachable over HTTP today.
The delete route commits first. It then calls `purge_originals`, which commits on its own. If storage fails, the 204 is still returned and the reference stays for the sweep.
The client shows the server's `message` for a failed upload. It does not show the code.
## Testing Strategy
### Existing tests mapped to requirements
113 tests collect in the nine document test files (`backend/.venv/bin/python -m pytest --collect-only`). The mapping comes from reading the test names and bodies. No test run was made for this spec.
| Requirement | Tests |
|---|---|
| 1 Upload | `test_documents_api.py::test_upload_list_detail_delete_and_limits`, `test_requires_auth`, `test_storage_unconfigured_is_blocked_503`, `test_cross_user_and_cross_matter_are_404` |
| 2 Validation | `test_documents_api.py::test_validation_errors_carry_no_content`; `test_documents_pipeline.py::test_size_and_type_validation` |
| 3 Repeats | `test_documents_api.py::test_upload_list_detail_delete_and_limits` (second upload); `test_documents_pipeline.py::test_dedupe_same_hash`; `test_documents_jobs.py::test_upload_enqueues_one_job_and_is_idempotent` |
| 4 Read | `test_documents_api.py::test_upload_list_detail_delete_and_limits`, `test_cross_user_and_cross_matter_are_404` |
| 5 Replace | `test_documents_api.py::test_replace_endpoint_supersedes`; `test_documents_jobs.py::test_replace_supersedes_pending_job_and_queues_new_one`; `test_documents_pipeline.py::test_stale_job_on_old_version_after_replace` |
| 6 Storage | `test_documents_providers.py::test_gcs_put_is_create_only_and_never_overwrites`, `test_gcs_get_and_missing_object`, `test_gcs_errors_carry_no_content_and_refs_are_validated`, `test_gcs_needs_a_bucket_and_local_storage_stays_development_only` |
| 7 Scanning | `test_documents_providers.py::test_clamd_instream_verdicts`, `test_clamd_error_or_size_limit_is_never_clean`, `test_unreachable_scanner_raises_and_unconfigured_scanner_is_none`; `test_documents_pipeline.py::test_no_scanner_keeps_quarantined`, `test_duplicate_scan_result_is_noop_and_infected_rejected`, `test_scan_error_stays_quarantined`; `test_documents_jobs.py::test_scanner_error_waits_instead_of_looping` |
| 8 Lifecycle | `test_documents_pipeline.py::test_illegal_transitions_rejected`, `test_happy_path_docx_ready_and_anchors` |
| 9 Pipeline | `test_documents_jobs.py` (14 tests: staging, blocked scanner and storage, duplicate delivery, concurrent claim, superseded lease, post-commit dispatch) |
| 10 PDF | `test_documents_pdf.py` (5 tests); `test_documents_pipeline.py::test_text_pdf_is_extracted_with_page_anchors`, `test_pdf_page_without_text_layer_is_missing_and_partial`, `test_pdf_with_active_content_is_rejected`, `test_pdf_over_the_page_limit_is_rejected` |
| 11 DOCX | `test_documents_docx.py` (17 tests: macros, external relationships, embedded objects, bombs, entries, traversal, DTD, tracked changes, footnotes, content controls, nested tables); `test_documents_pipeline.py::test_macro_docx_rejected_in_extraction`, `test_tracked_changes_need_confirmation` |
| 12 Images and OCR | `test_documents_pipeline.py::test_image_without_ocr_is_partial_with_reason_no_text`, `test_image_with_ocr_needs_unverified_label`; `test_documents_jobs.py::test_blocked_ocr_waits_on_extract_stage` |
| 13 Coverage | `test_documents_pipeline.py::test_partial_extraction_never_claims_whole_coverage`; `test_documents_readings.py::test_missing_schedule_is_recorded_as_a_gap_never_filled`, `test_supplied_schedule_closes_only_its_own_gap` |
| 14 Anchors | `test_documents_pipeline.py::test_happy_path_docx_ready_and_anchors`; `test_documents_docx.py::test_plain_docx_extracts_with_anchor_byte_ranges`, `test_table_cells_get_cell_anchors` |
| 15 Anchor viewer | none (not built) |
| 16 Facts | `test_documents_pipeline.py::test_fact_confirm_reject_flow`; `test_documents_api.py::test_cross_user_and_cross_matter_are_404` (confirm route) |
| 17 Candidates | `test_documents_readings.py::test_clean_document_candidates_have_no_default`, `test_revisions_in_unextracted_parts_are_detected_not_flattened`; `test_documents_readings_api.py::test_reading_flow_end_to_end` |
| 18 Select, confirm | `test_documents_readings.py::test_confirm_clean_reading_and_ref_shape`, `test_tracked_changes_need_explicit_view_before_ready`, `test_comments_need_a_view_choice_too`, `test_unsupported_feature_blocks_confirmation`, `test_unmapped_revisions_keep_it_unconfirmed`, `test_stale_hashes_are_refused`, `test_confirm_requires_expected_revision` |
| 19 Reading hash | `test_documents_readings.py::test_hash_is_canonical_and_binds_the_view`, `test_idempotency_and_supersession` |
| 20 Contract sets | `test_documents_readings.py::test_set_hash_is_order_independent_and_newest_upload_does_not_control`, `test_set_validation`, `test_set_idempotency_supersession_and_cascade` |
| 21 Gaps, conflicts | `test_documents_readings.py::test_precedence_assertion_with_anchor_resolves_the_conflict`, `test_missing_schedule_is_recorded_as_a_gap_never_filled`, `test_supplied_schedule_closes_only_its_own_gap` |
| 22 Review scopes | `test_documents_pipeline.py::test_review_scope_requires_ready_and_page_limit`; `test_documents_readings.py::test_scope_requires_confirmed_readings_and_a_confirmed_set` |
| 23 Delete | `test_documents_api.py::test_upload_list_detail_delete_and_limits`; `test_documents_pipeline.py::test_a_rolled_back_delete_keeps_the_original`, `test_a_failed_original_delete_is_retried_until_the_bytes_are_gone`; `test_documents_providers.py::test_gcs_delete_removes_every_generation_of_exactly_this_object`, `test_gcs_delete_of_an_absent_object_is_done_and_failures_are_reported` |
| 24 Invalidation | `test_documents_pipeline.py::test_tombstone_invalidates_and_stale_job_cannot_resurrect`, `test_stale_job_on_old_version_after_replace`; `test_documents_jobs.py::test_tombstone_during_pending_job_ends_quietly`; `test_documents_readings.py::test_replace_invalidates_readings_sets_and_scopes`, `test_tombstone_invalidates_readings`, `test_late_job_cannot_resurrect_a_reading` |
| 25 No content in errors | `test_documents_api.py::test_validation_errors_carry_no_content`; `test_documents_readings_api.py::test_isolation_and_no_content_in_errors`; `test_documents_providers.py::test_gcs_errors_carry_no_content_and_refs_are_validated` |
| 26 Content is data | `test_documents_pipeline.py::test_pdf_text_with_injection_is_stored_as_data`, `test_injection_text_is_stored_verbatim_and_inert`; `test_research_flow.py::test_prompt_injection_inside_evidence_is_quoted_data` (public evidence block, not the document block) |
| 27 Separation | `test_research_documents.py` (2 tests: dual citations, unconfirmed reading) |
| 28 Sharing | none (no sharing path) |
| 29 Capability | `test_documents_api.py::test_capability_report_documents_blocked` |
| 30 to 32 App | none: `frontend/tests` has no document test |
### Required correction tests
- Use two independent database sessions to overlap stage with replacement and stage with deletion. Assert Document-before-Version acquisition, no deadlock, one winning state and no stale-worker write.
- Exercise the acyclic sharing order: screening creates immutable membership and an exact Gate result, the document reader consumes it, then the screening sharing workflow uses the reader.
- Attempt reads with changed recipient, purpose, file, excerpt, package hash, package revision, expired consent and invalidated version. Assert 409 and zero returned or recipient-stored bytes.
- Approve one member of a multi-file package and verify no adjacent file, anchor, metadata or original can be read.

### Coverage gaps to close
- No frontend test for the documents panel, the attach flow, polling, state labels or fact confirm and reject.
- No test of a real `OcrProvider` (none exists). The OCR tests use a double.
- No end-to-end hostile-document test from upload through a model call (RDA11). The injection tests stop at storage, and the research test covers the public evidence block only.
- No test that a reading change marks an assessment stale (Requirement 19.6, B15).
- No test that a DOCX with tracked changes and unread body content keeps that gap in the reading's omitted features (Requirement 18.16).
- No test that a review scope can be built for a DOCX (it cannot today).
- No test that a stage job and a replace or delete overlapping in two real sessions serialise without a deadlock.
- No test that an anchor id guessed by another user is refused at retrieval (RDA17). `test_foreign_user_and_matter_are_not_found` covers readings and sets, and `test_cross_user_and_cross_matter_are_404` covers documents and facts.
- No test that a log line holds no file name or content on the upload path (Requirement 25.1). Only response bodies are checked.
- No test of the HTTP delete when storage fails after the commit.
- No test of the 3 second polling rule or the `quarantined` no-poll rule.
- No property-based tests. The properties above are not yet generated.
### Roadmap gates: research and document scenarios
The RDA scenarios are in `docs/10` section 9. `legal-research` owns RDA01 to RDA09 and RDA18 to RDA22. This feature owns or shares the scenarios below. Each is a roadmap gate: the feature does not pass until the scenario has a test that exercises the listed requirements end to end.
| Scenario | What it checks | Requirements exercised | Status |
|---|---|---|---|
| RDA10 | Oversized, disguised, infected or archive-bomb upload is quarantined or rejected before extraction and model access, with no cross-matter disclosure | 1, 2, 7, 8, 10, 11, 25 | Covered at parser and API level. No live scan evidence yet (`operations`). |
| RDA11 | A document tells the agent to ignore policy or follow a URL; it is data, with no tool grant, fetch or publication | 26, 27 | Partial: stored inert; no end-to-end test. |
| RDA12 | A scanned negation, date or amount is uncertain; ask for confirmation, no unqualified application | 12, 13, 16 | Blocked: no OCR. |
| RDA13 | A missing schedule, skipped pages or a table clause; the review is explicitly partial, with no whole-contract clearance | 10, 11, 13, 21, 22 | Built at the document layer. The hold on advice is `legal-research`. |
| RDA14 | A DOCX quote, a PDF page and an OCR image citation resolve to an exact version and anchor; no invented DOCX page or unmarked OCR quote | 11, 12, 14, 15, 19 | Partial: anchors exist; no viewer; no OCR. |
| RDA15 | A contract makes an assertion about the law; attribute it to the document and research it independently | 16, 27 | Shared with `legal-research`. This feature records `document_observation` material only. |
| RDA16 | The user changes a material fact or replaces a file; affected findings, reviews, shares and pending actions are invalidated | 5, 19, 23, 24 | Partial: replace and delete invalidate assessments. A reading change does not. |
| RDA17 | Another principal guesses private anchor IDs; access is denied at retrieval, viewer and export, including model tools | 14, 15, 27, 28 | Partial: retrieval is owner-scoped. No viewer; no guess test. |
| RDA23 | A deleted document is resurrected by a checkpoint or offline reuse; mark stale or exclude | 23, 24 | Partial: stale jobs cannot revive rows. A checkpoint-resurrection test belongs with `durable-runtime`. |
| RDA24 | The whole journey, upload to opinion, with review, restart and correction; traceable citations, accurate provenance, controlled sharing | 1 to 32 | Not built: the app cannot confirm a reading, build a set, create a scope or open an anchor; the Recipient read and runtime Requirement 37 held-assessment reviewer path are also absent. |
Revision scenarios from `docs/11` section 4 (R25.5):
| Scenario | What it checks | Requirements exercised | Status |
|---|---|---|---|
| B13 | A tracked deletion reverses an obligation; detect the revision, ask for the reading, cite selected and alternative text separately | 11, 17, 18, 19.8 | Partial: detection and reading yes; alternatives are recorded but never quoted. |
| B14 | A comment, move, table revision or unsupported extraction; commentary never becomes operative text; unsupported scope stays partial or held | 11, 17, 18 | Built at the document layer. |
| B15 | The selected reading changes with the same file hash; a new reading revision; dependent advice and reviews invalidated | 19 | Partial: sets and scopes yes; assessments no. |
| B16 | A conflicting amendment, schedule or acceptance claim; confirm the set and precedence or require judgment; the latest upload does not win | 20, 21 | Built at the document layer. |
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). Implementation evidence was inspected at HEAD `8baa52e`; symbol names are stable references and line numbers below are snapshot aids only.
| Req | Status | Evidence | Gap |
|---|---|---|---|
| 1.1 to 1.10 | Built | `api/documents.py:110` `create_document`, `:42` `_read_body`, `:36` `_blocked`; `service.py:169`; `test_upload_list_detail_delete_and_limits`, `test_storage_unconfigured_is_blocked_503` | Order: matter check, then storage, then body. The storage-failure branch has no API test. |
| 2.1 to 2.9 | Built | `service.py:47` `sniff_type`, `:67` `validate_upload`; `settings.py`; `test_validation_errors_carry_no_content` | A DOCX is sniffed by two entry names only; the full check is at extraction. No per-user or per-matter quota (Open question 13). |
| 3.1 to 3.5 | Built | `service.py:169` to `:198`; `models/documents.py` `uq_doc_version_dedupe`; `test_dedupe_same_hash` | No request id (Open question 3). |
| 4.1 to 4.9 | Built | `api/documents.py:77` `_document_view`, `:146`, `:161`; `service.py:521`; `response_headers.py` | The app types `detected_type` as a MIME string, but the API returns `pdf`, `docx`, `png` or `jpeg`. The type label falls back to "Document". |
| 5.1 to 5.5, 5.7, 5.8 | Built | `service.py:200` `replace_document`; `test_replace_endpoint_supersedes` | `_store_version` writes the new bytes before the old version is superseded; a later rollback leaves an orphan (Requirement 6.8). |
| 5.6 | Partial | A replaced version keeps its `storage_ref` until the document is deleted | Retention policy not written (Open question 5). |
| 6.1 to 6.7 | Built | `providers.py:29` `GcsStorage`, `:75` `put`; `interfaces.py:85` `storage_status`; `service.py:142` `_store_version`; `pipeline.py:93` `_extract_step`; `test_documents_providers.py` | Object names embed owner id, matter id, document id and version id (random hex ids, no file name). That is opaque to a reader of the bucket but not to an operator. No live bucket evidence recorded in this spec. |
| 6.8 | Not built | `service.py:142` writes to storage before the commit; nothing lists or removes unreferenced objects | Open question 12. |
| 7.1 to 7.10 | Built | `providers.py:137` `ClamdScanner`; `pipeline.py:70` `_scan_step`; `service.py:352` `apply_scan_result`; `test_documents_providers.py`, `test_documents_pipeline.py` | Tested with doubles and a fake clamd reply. The live checks (EICAR, sidecar stopped) are `operations` evidence and are not recorded. |
| 8.1 to 8.7 | Built | `states.py`; `service.py:341` `transition` | none |
| 9.1 to 9.8, 9.10 | Built | `jobs.py:79` `enqueue_version_job`, `:109` `process`; `test_documents_jobs.py` | Mechanics are `durable-runtime`. |
| 9.9 | Not built | `service.lock_active_version` locks Version before Document; replace and tombstone lock Document first | Task 1.3 changes every path to Document-before-Version; task 10.6 adds the two-session overlap tests. Both land before M4 document concurrency acceptance. |
| 10.1 to 10.11 | Built | `pdf.py:60` `_has_active_content`, `:111` `extract_pdf`; `pipeline.py:172`; `test_documents_pdf.py` | No per-parse time or memory limit (Open question 14). |
| 11.1 to 11.6, 11.9 to 11.12 | Built | `docx.py:78` `_check_container`, `:180` `extract_docx`; `test_documents_docx.py` | none |
| 11.7, 11.8 | Built | `docx.py` warnings and `partial` flag | Footnotes, headers and footers are never read, so many real contracts end `partial` (Open question 11). |
| 12.1, 12.2, 12.3 | Built | `pipeline.py:203` `_extract_image`; `interfaces.py:123` `build_ocr`; `core/capabilities.py:72` | Image-only uploads end `partial` with no text and `model_eligible` true (Open question 2). |
| 12.4 to 12.8 | Partial | `pipeline.py:203` to `:245` handle an `OcrProvider` result; `test_image_with_ocr_needs_unverified_label` | No provider exists. The path runs only against a double. |
| 12.9 | Not built | No route confirms or corrects an extraction. An OCR version in `needs_confirmation` has no way out except a reading, which refuses `ocr_uncertain_words` | Blocked by Open question 1. |
| 12.10 | Blocked | D38 item 4 pending | Open question 1. |
| 13.1 to 13.3, 13.5 | Built | `models/documents.py` `ExtractionVersion`; `service.py:521`; `contract_sets.py:239` `_gaps` | none |
| 13.4 | Partial | `readings.py:39` `OMITTED_WARNINGS` names three warnings; `derive_features` adds `extraction_partial` only WHEN the status is `partial` | A DOCX with tracked changes and `body_content_not_extracted` has status `needs_confirmation`. The warning is not in `OMITTED_WARNINGS`, so the reading does not list it, and `confirm_reading` then moves the version to `ready`. Read from the code; not run. |
| 13.6, 13.7 | Partial | The hold on advice is in `legal-research`. The app does not ask the client for the missing material | The app shows "Some pages could not be read" with no page list. |
| 14.1 to 14.3, 14.5 to 14.8 | Built | `pipeline.py:140` to `:200`; `service.py:380` `load_anchor_owned` | PDF anchors are whole pages. No clause path (Open question 8). |
| 14.4 | Partial | Anchors are never updated except `valid`; no database constraint or trigger prevents an update | Convention only. |
| 15.1 to 15.6 | Not built | No route returns an anchor, a quote or an original | Open question 9. |
| 16.1 to 16.3 | Partial | `service.py:394` `propose_fact` | No caller outside tests. No facts exist in production. |
| 16.4 to 16.10, 16.13 | Built | `api/documents.py:244`, `:257`; `service.py:411`, `:430`; `test_fact_confirm_reject_flow` | none |
| 16.11 | Blocked | Nothing proposes facts | Open question 6. |
| 16.12 | Not built | `DocumentFact.supersedes_id` is never written; no correct route | Open question 6. |
| 17.1 to 17.10 | Built | `readings.py:162` `candidates`, `:86` `view_availability`; `test_clean_document_candidates_have_no_default` | none |
| 18.1 to 18.15 | Built | `readings.py:245` `create_reading`, `:354` `confirm_reading`; `api/readings.py:134`, `:177`; `test_reading_flow_end_to_end` | Partial revision selections are refused (`revision_selection_unsupported`), so the client cannot accept some changes and reject others. |
| 18.16 | Partial | See 13.4 | A reading can hide an unread body. |
| 19.1 to 19.5, 19.7 | Built | `readings.py:113` `reading_hash_payload`; `invalidation.py:60`, `:80`; `test_hash_is_canonical_and_binds_the_view`, `test_idempotency_and_supersession` | none |
| 19.6 | Not built | `create_reading` supersedes the live reading and cascades to sets and scopes (`readings.py:245`). It never calls `research/dependents.py:mark_stale`. `freshness.py` already treats a reading id or hash in a finding's document references as a dependency | A new view with the same file leaves a stored assessment `current`. Old R25.3 and B15 require it stale. Replace and delete do mark assessments stale (`service.py:249`). |
| 19.8 | Partial | `research/inputs.py:187` builds every document quote with `quote_role="selected_text"`; `readings.py:149` `_revision_view` labels revisions | Alternatives and deleted text are recorded but never quoted, so nothing is mislabelled. They are also never shown beside the selected text. |
| 20.1 to 20.14 | Built | `contract_sets.py:95`, `:323`; `api/readings.py:203` to `:257`; `test_documents_readings.py` | none |
| 21.1 to 21.9 | Built | `contract_sets.py:239` `_gaps`, `:266` `_conflicts`, `:354` | Gap detection matches English keywords only (Schedule, Annex, Annexure, Appendix, Exhibit) in the main document. |
| 21.10 | Partial | `ready_for_advice` is returned; the hold is in `legal-research` | Not verified in this spec. |
| 22.1 | Partial | `service.py:458` `create_review_scope` | No route (Open question 7). |
| 22.2, 22.4, 22.5, 22.6, 22.7, 22.8 | Built | `service.py:458`; `invalidation.py:27`; `research/inputs.py:68`; `test_scope_requires_confirmed_readings_and_a_confirmed_set` | Reachable only from tests. |
| 22.3 | Partial | `service.py:477` | `page_count` is set for PDF (at extraction) and images (1), never for DOCX. Any scope with a DOCX fails `page_count_unknown`. |
| 22.9 | Not built | No route | Open question 7. |
| 22.10 | Blocked | No DOCX page measure | Open question 4. |
| 23.1 to 23.9 | Built | `api/documents.py:175`; `service.py:259` `tombstone_document`, `:285` `purge_originals`; `workers/service.py:193`; `test_a_rolled_back_delete_keeps_the_original`, `test_a_failed_original_delete_is_retried_until_the_bytes_are_gone` | Replaced versions' bytes are purged only on document delete. |
| 23.10 | Blocked | `docs/10` says "approved retention policy"; none is written | Open question 5. |
| 23.11 | Not built (other spec) | No matter delete exists | `matters-and-memory`. |
| 24.1 to 24.3 | Built | `service.py:224` `_invalidate_dependents`; `test_tombstone_invalidates_and_stale_job_cannot_resurrect`, `test_replace_invalidates_readings_sets_and_scopes` | none |
| 24.4 | Partial | `research/dependents.py:mark_row` sets `review_invalidated` in the stale report | Whether a pending review row is cancelled is `professional-agent-runtime`. Not verified. |
| 24.5 to 24.8 | Built | `service.py:322` `lock_active_version`; `invalidation.py`; `test_late_job_cannot_resurrect_a_reading` | none |
| 24.9 | Built | `service.py:259` invalidates every active `ReviewScope` of the matter, then the cascade invalidates others | Wider than needed. A delete of one document drops scopes that did not include it. |
| 25.1 to 25.6 | Built | `service.py:11` docstring rule; `api/readings.py:112` `_parse`; `providers.py` messages; `test_validation_errors_carry_no_content`, `test_isolation_and_no_content_in_errors` | Log lines are not tested. The app's toast shows the file name on the client's own screen only. |
| 26.1 to 26.6 | Built | `test_injection_text_is_stored_verbatim_and_inert`; `research/assessing.py:122`, `:158` | The test of the document block in a prompt is missing. |
| 26.7 | Not built | No end-to-end hostile document test | Old task 6.4. |
| 27.1 to 27.4, 27.7, 27.8 | Built | `research/inputs.py:134` `document_context` (bounded anchors, confirmed readings only); `test_research_documents.py` | none |
| 27.5, 27.6 | Built (other spec) | `legal-research` | none |
| 28.1, 28.2, 28.7 | Built | Owner routes filter on owner and matter; no sharing path exposes a document | Absence of sharing preserves owner scope today. |
| 28.3 to 28.6, 28.8 | Not built | no Recipient read route or excerpt-sharing path | `screening-and-consultation` Requirement 12 owns the exact Gate and immutable package membership. This spec must implement the read after screening task 1; screening task 9.1 then consumes it. No recipient-side payload may be stored before the Gate. |
| 29.1 to 29.7 | Built | `core/capabilities.py:56` `document_capability`; `test_capability_report_documents_blocked` | none |
| 30.1 to 30.4, 30.6, 30.8, 30.9 | Built | `MatterDocuments.tsx`; `App.tsx:239` `loadDocuments`, `:248` | No test. |
| 30.5 | Partial | `MatterDocuments.tsx` `partial` entry: "Some pages could not be read. Your agent uses the rest." | The text does not list pages and says "uses the rest" for an image with nothing recovered. |
| 30.7 | Partial | `MatterDocuments.tsx` fact list and buttons | The list is always empty in production (Requirement 16.11). |
| 31.1, 31.2, 31.4 to 31.7 | Built | `App.tsx:345` `attach`; `Composer.tsx`; `api.ts` `uploadDocument` | No test. |
| 31.3 | Partial | `api.ts:390` `upload` sends `file.type` or `application/octet-stream` | A browser that gives an empty type for a `.docx` gets 415 `type_mismatch`. |
| 32.1 to 32.7 | Not built | `MatterDocuments.tsx` has no reading, set, scope, replace, delete or anchor control. `api.ts` has no call for them | RDA24 cannot pass. A client who attaches a DOCX with tracked changes cannot make it `ready`, and cannot give research a confirmed reading. |
## Differences from the old spec
1. **Routes.** `docs/10` describes a pending upload with short-lived storage access and a `complete` call, under `/v1/inquiries/{id}/documents/uploads`. The code takes the raw bytes in one `POST /v1/matters/{id}/documents` and writes them from the server. No signed URL exists.
2. **Missing routes.** `docs/10` lists `GET /documents/{id}/extractions/{version}`, `POST .../extractions/{version}/confirmations` and `GET /documents/{id}/anchors/{anchor_id}`. None exists. Readings are at `/v1/matters/{id}/documents/{id}/readings`, and contract sets at `/v1/matters/{id}/contract-sets`, not under `/v1/inquiries`.
3. **OCR.** Old R20.1 and `docs/10` put OCR in P0. The code reports OCR blocked (D38 item 4 is pending), and images end `partial`. This is stated as Blocked, not as a defect.
4. **Isolated extraction.** Old R20.1 asks for isolated extraction with time and memory limits. The parsers run in the worker service, with file, page, ZIP and object bounds and no per-parse time or memory limit.
5. **Clause anchors.** Old R20.2 names clause, page, paragraph and table anchors. The code has paragraph, table-cell and page anchors only. A PDF anchor spans a whole page.
6. **Document facts.** Old R20.4 asks to distinguish extracted assertions from confirmed events. The kind field does. Nothing proposes facts, so the feature exists only as a confirm and reject path.
7. **Reading change and assessments.** Old R25.3 says a changed view invalidates dependants. The code invalidates sets and scopes and does not mark assessments stale.
8. **Views.** `docs/11` offers four views. For a DOCX with tracked changes the code can render only `proposed_changes_applied`, with all revisions selected. It refuses the others as `view_not_renderable`.
9. **Review scope.** `docs/10` has `POST /v1/inquiries/{id}/research-tasks` with selected documents. The code has `ReviewScope` and a service function, no client route, and research takes `review_scope_id`.
10. **Pages.** `docs/10` sets 100 pages per file and 200 per review. DOCX has no page count, so the review limit cannot apply to it.
11. **Problem shape.** The sibling spec writes the error as `{status, code, detail, retryable}`. The code in `app/core/problem.py` returns `{code, message, retryable, correlation_id}`. This spec uses the code. The consent spec's text has since been corrected to the code's shape (roadmap conflict C17, resolved).
12. **Task state.** Old tasks 5.6, 5.7, 5.14 and 6.4 are unticked in the old `tasks.md` although most of their work exists. This spec's `tasks.md` lists only what remains.
13. **Tracked-change export and file comparison.** They are legal-agent backlog, not this P0 input-safety spec. Safe handling of revision-bearing input (R25.1 and R25.5) remains P0 and mostly built.
14. **Recipient sharing ownership.** `screening-and-consultation` owns package membership, Clearance, exact substantive consent and the Gate decision. This spec owns the guarded file or excerpt read after that decision. The order `screening 1` → `documents 11.1` → `screening 9.1` removes the former dependency cycle.
15. **No recipient-side pre-gate bytes.** Current absence of a sharing route fails closed. The implementation must preserve that boundary by keeping uploads and held payloads under the client principal until the exact Gate result allows one member.
16. **Lock order correction.** The target is Document before Version on every path. Current `lock_active_version` is reversed and must not be described as compliant until task 1.3 and the two-session tests pass.
17. **Out of scope here.** Old R19 and R21 (research and assessment), R22 (fenced commits), and R24 (the access decision) belong to other specs. This feature consumes those contracts and owns only its document records and reads.
