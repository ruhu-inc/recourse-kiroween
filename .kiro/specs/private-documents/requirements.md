# Requirements Document
## Introduction
This feature covers a client's own files, from upload to anchored, confirmed readings. It is where a contract, letter, notice or photo of paperwork becomes safe, inspectable evidence for the client's matter.
The path has six stages:
1. **Upload.** The client attaches a PDF, DOCX, PNG or JPEG to a matter. The platform bounds the body, checks the real type and stores the original privately. The file starts in quarantine.
2. **Scan.** A worker scans the original. Only an explicit clean verdict lets it move on.
3. **Extract.** A worker reads the text, records which pages or parts it could not read, and stores anchors that point at exact spans.
4. **Confirm.** The client chooses and confirms how a document with tracked changes or comments is to be read (a reading), and may group several readings into a contract set. The client also confirms or rejects points proposed from a document (document facts).
5. **Use.** Confirmed readings are the only document evidence that legal research may bind. A review scope names the readings and the contract set that a research request covers.
6. **Change or delete.** Replacing or deleting a document invalidates everything derived from it. Deleting also removes the stored original later.
The users are:
- The **client**, who owns the matter and the documents on it.
- The **worker**, which runs the scan and extract stages for a document version.
The feature starts when the client chooses a file in the composer or calls `POST /v1/matters/{matter_id}/documents`. It ends when a reading, a contract set or a review scope is ready for research, or when the document is deleted and its original is gone.
This feature hands off to other specs. It references them and does not specify them:
- `matters-and-memory`: matters, `facts` and fact correction. Document facts live in their own table and are never rows in `facts`. A matter has no delete route today, so no matter-level cascade exists.
- `personal-agent`: the composer and its attach button. It only passes files on to the upload route and starts the matter if none exists.
- `legal-research`: the Open Alvary adapter, research plans, `legal-assessment-2`, citation validation, currentness, and the staleness marking of assessments. It consumes confirmed readings, contract sets and review scopes from this feature. Independent research of a legal claim made inside a document belongs there.
- `durable-runtime`: leases, fencing, dispatch, the reconcile sweep, `processing_jobs` mechanics and the worker service. This feature only defines the document stage that a job runs.
- `consent-and-agent-network`: what a client shares with a professional. No path shares a file or an excerpt today (Requirement 28).
- `screening-and-consultation`: conflict screening and substantive consent before a firm reads client material (its Requirements 11 and 12). Sharing a file or an excerpt with a recipient is its Requirement 22.
- `professional-agent-runtime`: pending reviews that cite a document. This feature invalidates the assessment dependants; the review side is theirs.
- `operations`: bucket, scanner sidecar, deploy and the live evidence checks of old task 10.11 (`infra/cloud-run/documents-setup.md`).
- `roadmap`: the order of milestones. The RDA scenarios that this feature must pass are listed in `design.md`.
Legal agents (R29 to R38) are post-P0. They do not appear in this feature.
Requirements describe the behaviour the platform must have. Whether the code has it today is recorded in `design.md`, section "Current state and gaps". Where the code is behind the trust and product rules, the requirement states the rule and the gap is listed there.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Client**: A signed-in person who owns a matter.
- **Matter**: The client's inquiry (`inquiries`). Every document belongs to one matter and one owner.
- **Document**: A `private_documents` row. It is `active` or `tombstoned`. A tombstone is permanent.
- **Version**: A `private_document_versions` row. It holds one stored original, its SHA-256, its detected type and its lifecycle state. Replacing a document adds a version and marks the old one `superseded`.
- **Original**: The uploaded bytes in object storage. They are never overwritten.
- **Lifecycle state**: One of `uploading`, `quarantined`, `scanning`, `extracting`, `needs_confirmation`, `ready`, `partial`, `rejected`, `failed`.
- **Model-eligible**: A version whose state is `ready` or `partial` and whose retention state is `retained`. Only these may enter model context.
- **Retention state**: `retained`, `tombstoned` or `invalidated`.
- **Scan verdict**: `clean` or `infected`. Anything else is not a verdict.
- **Extraction**: An `document_extraction_versions` row. It holds the parser version, the extraction hash, pages attempted and recovered, missing pages, warnings, a status and the canonical text.
- **Extraction status**: `complete`, `partial`, `needs_confirmation` or `invalidated`.
- **Anchor**: A `private_document_anchors` row. It binds a block (a paragraph, a table cell or a PDF or image page) to a UTF-8 byte range of the extraction text and the SHA-256 of that quote.
- **Document fact**: A `document_facts` row. It is an assertion taken from an anchor, in state `candidate`, `confirmed`, `rejected`, `superseded` or `invalidated`, with a kind `contract_language` or `event_occurred`.
- **Revision map**: The list of tracked changes found in a DOCX body, linked to the blocks they sit in.
- **Reading**: A `document_reading_versions` row. It records the view the client selected for one extraction, with the hashes it binds.
- **View**: `as_authored`, `proposed_changes_applied`, `proposed_changes_rejected` or `confirmed_clean_copy`. A view names a mechanical rendering. It does not say whether the parties accepted an amendment.
- **Reading hash**: The SHA-256 of the canonical reading payload. Legal assessments bind it.
- **Contract set**: A `contract_set_versions` row. It groups confirmed readings with roles, the client's confirmed assertions, gaps and unresolved conflicts.
- **Set hash**: The SHA-256 of the canonical contract set payload.
- **Review scope**: A `document_review_scopes` row. It names the document versions, readings and contract set that a research request covers.
- **Quarantine**: The state of a version before a clean scan. Nothing reads a quarantined original.
- **Tombstone**: The permanent deletion mark on a document. Invalidated rows are never revived.
- **Problem**: The error body from `app/core/problem.py`: `{code, message, retryable, correlation_id}`.
## Requirements
### Requirement 1: Upload a document to a matter
**User Story:** As a client, I want to attach a file to my matter and have it kept private, so that only I and my agent can use it.
#### Acceptance Criteria
1. WHEN a signed-in user calls `POST /v1/matters/{matter_id}/documents` with the file as the raw request body, THE Recourse_Platform SHALL read the body as a stream and SHALL stop reading once the configured size limit is passed.
2. IF the `Content-Length` header declares more than the limit, THEN THE Recourse_Platform SHALL respond 413 `file_too_large` before reading the body.
3. IF the matter does not exist or is not the caller's, THEN THE Recourse_Platform SHALL respond 404 and SHALL NOT say which of the two applies.
4. THE Recourse_Platform SHALL check matter ownership before it checks storage and before it reads the body.
5. IF object storage is not configured or is not permitted in the environment, THEN THE Recourse_Platform SHALL respond 503 `document_storage_blocked` and SHALL store nothing.
6. IF object storage fails during the write, THEN THE Recourse_Platform SHALL roll back, respond 503 `document_storage_unavailable` with `retryable` true, and SHALL create no document row.
7. WHEN an upload is accepted, THE Recourse_Platform SHALL respond 201 with the document view, `deduplicated` false and the configured limits.
8. WHEN an upload is accepted, THE Recourse_Platform SHALL create the document and its first version in state `quarantined` and stage the first job in the same transaction, and SHALL wake the worker only after the commit.
9. THE Recourse_Platform SHALL bind the document and each version to the authenticated owner and to the matter.
10. IF a request carries no valid sign-in, THEN THE Recourse_Platform SHALL refuse it with 401.
_Traces to old spec: R20.1 (bounded private uploads, owner and matter permissions), R02.1, R02.4; docs/10 section 3; old tasks 5.6_
### Requirement 2: Content validation and limits
**User Story:** As a client, I want the platform to check what my file really is, so that a disguised or oversized file is refused before anything reads it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL accept only PDF, DOCX, PNG and JPEG files.
2. THE Recourse_Platform SHALL decide the type from the file's leading bytes, not from the declared type. A PDF starts with `%PDF-`, a PNG with its 8-byte signature, a JPEG with `FF D8 FF`, and a DOCX is a ZIP that holds `[Content_Types].xml` and `word/document.xml`.
3. IF the body is empty, THEN THE Recourse_Platform SHALL respond 400 `empty_file`.
4. IF the body is larger than the limit, THEN THE Recourse_Platform SHALL respond 413 `file_too_large`.
5. IF the leading bytes match no accepted type, THEN THE Recourse_Platform SHALL respond 415 `unsupported_type`.
6. IF the `Content-Type` header, without parameters and ignoring case, differs from the MIME type of the detected type, THEN THE Recourse_Platform SHALL respond 415 `type_mismatch`.
7. THE Recourse_Platform SHALL default the limits to 20 MiB per file, 100 pages per file and 200 pages per review, and SHALL return the configured limits and the allowed types in every upload, replace and list response.
8. THE Recourse_Platform SHALL NOT include any part of the file, its name or its text in a validation error.
9. THE Recourse_Platform SHALL NOT trust a client-supplied file name for any decision.
_Traces to old spec: R20.1 (content validation, size limits), RDA10; docs/10 sections 1 and 3 (initial limits); old tasks 5.6_
### Requirement 3: Repeated uploads
**User Story:** As a client, I want attaching the same file twice to do no harm, so that a retry or a double tap does not create copies.
#### Acceptance Criteria
1. WHEN a user uploads bytes whose SHA-256 equals a current, non-superseded version in state other than `rejected` or `failed` on an active document of the same owner and matter, THE Recourse_Platform SHALL return that document with `deduplicated` true and status 200, and SHALL store nothing.
2. THE Recourse_Platform SHALL NOT match a file against another matter or another user.
3. WHEN the earlier version ended `rejected` or `failed`, THE Recourse_Platform SHALL treat the upload as new.
4. THE Recourse_Platform SHALL allow at most one non-superseded version with a given SHA-256 for each document, enforced by the index `uq_doc_version_dedupe`.
5. THE Recourse_Platform SHALL NOT require or accept a client request id on the upload and replace routes. Deduplication is by content only (Open question 3).
_Traces to old spec: R20.1 (idempotent queueing; docs/10 table "idempotently queue scan/extraction"); audit 3 A7; old tasks 5.6_
### Requirement 4: List and read documents
**User Story:** As a client, I want to see my documents and where each one is in its checks, so that I know when my agent can use it.
#### Acceptance Criteria
1. WHEN the owner calls `GET /v1/matters/{matter_id}/documents`, THE Recourse_Platform SHALL return each active document of that owner and matter in creation order, with the configured limits.
2. WHEN the owner calls `GET /v1/matters/{matter_id}/documents/{document_id}`, THE Recourse_Platform SHALL return that document.
3. IF the document is missing, tombstoned, another user's or on another matter, THEN THE Recourse_Platform SHALL respond 404 and SHALL NOT say which applies.
4. THE Recourse_Platform SHALL return, for a document: id, matter id, state, revision, the current version id and every version.
5. THE Recourse_Platform SHALL return, for a version: id, lifecycle state, state reason, detected type, size, page count, SHA-256, upload time, `supersedes_id`, `superseded`, retention state and `model_eligible`.
6. WHEN a version has an active extraction, THE Recourse_Platform SHALL return its id, status, parser version, OCR version, language, pages attempted and recovered, missing pages, warnings, tracked-change and comment flags, and `whole_document_coverage`.
7. THE Recourse_Platform SHALL set `whole_document_coverage` true only WHEN the extraction status is `complete` and no page is missing.
8. THE Recourse_Platform SHALL NOT return extracted text, quotes, original bytes, the storage reference or any client file name from these routes.
9. THE Recourse_Platform SHALL send every response with `Cache-Control: no-store, private`.
_Traces to old spec: R20.1 (explicit failure and partial states), R20.3 (coverage shown), R02.4; docs/10 section 3 lifecycle; old tasks 5.6, 5.7_
### Requirement 5: Replace a document
**User Story:** As a client, I want to upload a corrected copy, so that my agent works from the new text and drops what it concluded from the old one.
#### Acceptance Criteria
1. WHEN the owner calls `POST /v1/matters/{matter_id}/documents/{document_id}/replace` with a file, THE Recourse_Platform SHALL validate it under Requirement 2 and store it as a new version in state `quarantined`.
2. THE Recourse_Platform SHALL lock the Document before the current Version and before it compares or stores the new Version, under Requirement 9.9.
3. WHEN the new bytes equal the current version's bytes and that version is not `rejected` or `failed`, THE Recourse_Platform SHALL respond 200 with `deduplicated` true and change nothing.
4. WHEN a replacement is stored, THE Recourse_Platform SHALL mark the previous version `superseded` with retention state `invalidated` and SHALL invalidate its dependants under Requirement 24, in the same transaction.
5. WHEN a replacement is stored, THE Recourse_Platform SHALL increase the document's revision by one and stage the new version's first job.
6. THE Recourse_Platform SHALL keep the previous version's original in storage. It is removed only when the document is deleted (Open question 5).
7. IF the document is missing, tombstoned or not the caller's, THEN THE Recourse_Platform SHALL respond 404.
8. IF storage is blocked or fails, THEN THE Recourse_Platform SHALL respond as in Requirement 1.5 and 1.6.
_Traces to old spec: R20.2 (new versions, immutable originals), R20.6 (replaced); docs/10 section 3 ("Replacing a file ... creates new versions and invalidates affected findings"); old tasks 5.6, 5.7_
### Requirement 6: Storage of originals
**User Story:** As a client, I want my file kept in a private place that nothing else can read or overwrite, so that the original stays as I gave it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL store originals in a private bucket in `europe-west1` through the `ObjectStorage` interface, using the service identity and no key file.
2. THE Recourse_Platform SHALL write each original with a create-only precondition (`ifGenerationMatch=0`) and a content hash, and SHALL fail with a storage error if the object exists.
3. THE Recourse_Platform SHALL name each object by the owner id, matter id, document id and version id only. Names hold no client file name and no content.
4. THE Recourse_Platform SHALL reject a storage reference that is empty, starts with `/` or contains `..`.
5. THE Recourse_Platform SHALL verify before extraction that the stored bytes hash to the version's SHA-256, and SHALL move the version to `failed` with reason `integrity_mismatch` if they do not.
6. THE Recourse_Platform SHALL allow local filesystem storage only in the `development` environment, and SHALL report storage as blocked in staging and production when no GCS bucket is configured.
7. THE Recourse_Platform SHALL NOT expose the bucket, an object name or a signed URL to any client.
8. THE Recourse_Platform SHALL NOT mark a version `quarantined` until its original is written. A write that succeeds before a rolled-back database transaction can leave an unreferenced object, and the platform SHALL remove such objects (Open question 12).
_Traces to old spec: R20.2 (immutable originals, source hashes); steering trust-and-implementation ("Missing credentials or services produce explicit blocked/error states"); docs/06 D38 item 2; infra/cloud-run/documents-setup.md section 1; old tasks 5.6_
### Requirement 7: Malware scanning and quarantine
**User Story:** As a client, I want every file scanned before anything reads it, so that a bad file cannot reach my agent or other people's data.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL scan each original with ClamAV through the clamd `INSTREAM` protocol on the worker's loopback, so document bytes do not leave the worker instance.
2. WHEN the scanner replies with a text that ends in `OK` and holds no `FOUND`, THE Recourse_Platform SHALL treat the verdict as `clean`.
3. WHEN the scanner replies with a text that ends in `FOUND`, THE Recourse_Platform SHALL treat the verdict as `infected` and move the version to `rejected` with reason `malware_detected`.
4. IF the scanner is unreachable, times out, reports a size-limit error or returns any other text, THEN THE Recourse_Platform SHALL give no verdict and SHALL keep the version in `quarantined`.
5. IF no scanner is configured, THEN THE Recourse_Platform SHALL keep the version in `quarantined` with reason `scanner_not_configured` and SHALL NOT advance it.
6. IF no storage is configured or the original cannot be read, THEN THE Recourse_Platform SHALL keep the version where it is and report it as blocked.
7. THE Recourse_Platform SHALL derive the scan result id from the engine and the SHA-256 of the bytes, so that a redelivered result changes nothing.
8. WHEN a result arrives for a version that is no longer `quarantined`, THE Recourse_Platform SHALL ignore it.
9. WHEN the verdict is `clean`, THE Recourse_Platform SHALL move the version through `scanning` to `extracting` in one transaction.
10. THE Recourse_Platform SHALL NOT scan in the API service. Uploads stay `quarantined` until the worker's scan job runs.
_Traces to old spec: R20.1 (quarantine and scanning), RDA10; docs/06 D38 item 3; docs/10 section 3; infra/cloud-run/documents-setup.md section 2; old tasks 5.6_
### Requirement 8: Version lifecycle and model eligibility
**User Story:** As a client, I want only files that have passed every check to be read by my agent, so that nothing unchecked reaches a model.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL allow only these transitions: `uploading` to `quarantined`, `rejected` or `failed`; `quarantined` to `scanning`, `rejected` or `failed`; `scanning` to `extracting`, `rejected` or `failed`; `extracting` to `needs_confirmation`, `ready`, `partial`, `rejected` or `failed`; `needs_confirmation` to `ready`, `partial` or `rejected`.
2. THE Recourse_Platform SHALL treat `ready`, `partial`, `rejected` and `failed` as final.
3. IF code requests any other transition, THEN THE Recourse_Platform SHALL refuse it and leave the state unchanged.
4. THE Recourse_Platform SHALL increase a version's revision on each transition and record a content-free state reason.
5. THE Recourse_Platform SHALL let a version enter model context only WHEN its state is `ready` or `partial`, its retention state is `retained`, it is not superseded and its document is active.
6. THE Recourse_Platform SHALL NOT let a `quarantined`, `scanning`, `extracting`, `needs_confirmation`, `rejected` or `failed` version enter model context.
7. THE Recourse_Platform SHALL treat a `partial` version as readable only for the portions it recovered (Requirement 13).
_Traces to old spec: R20.1, R20.5 (private retrieval scope before model access), RDA10; docs/10 section 3 lifecycle ("Only scanned, permitted extraction versions can enter model context"); old tasks 5.6, 5.7_
### Requirement 9: Pipeline stages and jobs
**User Story:** As an operator, I want each document to advance one bounded step at a time, so that a crash or a duplicate delivery never loses or repeats a stage.
#### Acceptance Criteria
1. WHEN a version is stored in `quarantined`, THE Recourse_Platform SHALL stage one `document_version` job for it.
2. THE Recourse_Platform SHALL allow at most one queued or running job for a version.
3. THE Recourse_Platform SHALL advance a version by at most one stage in a job: scan when `quarantined`, extract when `extracting`.
4. WHEN a stage advances a version that still has work left, THE Recourse_Platform SHALL complete the job and stage the next stage's job in the same transaction, and SHALL wake it only after the commit.
5. WHEN a stage ends in a final state, THE Recourse_Platform SHALL complete the job and stage no further job.
6. IF a stage is blocked (no scanner, no storage, scanner or storage unavailable, OCR unavailable, scan error), THEN THE Recourse_Platform SHALL return the job to `queued` with the attempt refunded and SHALL NOT mark it done. Only the reconcile sweep re-wakes it.
7. IF a job runs for a version that is tombstoned, superseded or invalidated, THEN THE Recourse_Platform SHALL complete the job without a write.
8. WHEN an extraction already exists for a version, THE Recourse_Platform SHALL treat the extract stage as done and change nothing.
9. WHEN a stage, replacement or deletion locks both records, THE Recourse_Platform SHALL lock the Document first and the Version second. No document lifecycle path SHALL acquire those two locks in the reverse order.
10. THE Recourse_Platform SHALL NOT put document content, file names or text in a job outcome, a log line or a job error.
_Traces to old spec: R20.1 (isolated asynchronous extraction), R12 (durable tasks; mechanics in `durable-runtime`); docs/06 D38 item 5; audit 3 A7; old tasks 5.6_
### Requirement 10: PDF extraction
**User Story:** As a client, I want the text of my PDF read exactly as written, with pages that cannot be read shown as missing, so that nothing is guessed.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL read a PDF's text layer with pypdf, with no rendering, no network access and no execution of anything in the file.
2. IF the PDF is encrypted, THEN THE Recourse_Platform SHALL reject the version with reason `pdf_encrypted`.
3. IF the PDF's own structure holds JavaScript, a launch action, an embedded file, form submission, import data or rich media, THEN THE Recourse_Platform SHALL reject the version with reason `pdf_active_content`.
4. THE Recourse_Platform SHALL inspect dictionaries and arrays reachable from the trailer and SHALL NOT search stream data, so that ordinary page content is not rejected by chance.
5. IF the file is not readable, has no pages or exceeds the structure bound, THEN THE Recourse_Platform SHALL reject it with reason `pdf_unreadable`.
6. IF the page count exceeds the per-file page limit, THEN THE Recourse_Platform SHALL reject it with reason `pdf_too_many_pages`.
7. THE Recourse_Platform SHALL record each page with no extractable text as a missing page and SHALL NOT guess its text.
8. WHEN at least one page is missing, THE Recourse_Platform SHALL set the extraction and the version to `partial` with reason `pages_without_text_layer`.
9. WHEN no page is missing, THE Recourse_Platform SHALL set both to `complete` and `ready`.
10. THE Recourse_Platform SHALL record the real page count on the version.
11. THE Recourse_Platform SHALL treat the text of a PDF as data, whatever it says (Requirement 26).
_Traces to old spec: R20.1, R20.2 (page numbers are real file pages), R20.3 (missing pages), RDA10, RDA13; docs/06 D38 item 1; old tasks 5.6, 5.7_
### Requirement 11: DOCX extraction
**User Story:** As a client, I want my Word file treated as untrusted, so that a booby-trapped package cannot harm the platform or leak anything.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL check the DOCX package before it reads any text, and SHALL reject the version with a content-free reason for each of: too many entries (`docx_too_many_entries`), an unsafe path (`docx_unsafe_path`), an encrypted entry (`docx_encrypted`), an oversized entry (`docx_entry_too_large`), macros (`docx_macros`), embedded objects or ActiveX (`docx_active_content`), too large an expansion (`docx_expansion_too_large`), too high an expansion ratio (`docx_expansion_ratio`), and a package that is not WordprocessingML (`docx_not_wordprocessingml`).
2. THE Recourse_Platform SHALL reject a package with an external relationship (`TargetMode="External"` in any `.rels` file) and SHALL NOT follow any link in the package.
3. THE Recourse_Platform SHALL reject an XML part that contains a `DOCTYPE` or `ENTITY` declaration with reason `docx_dtd_forbidden`.
4. THE Recourse_Platform SHALL read each entry with a bounded read, because headers can lie about size.
5. THE Recourse_Platform SHALL extract body paragraphs and table cells, looking through content controls and alternate content, reading nested tables once and skipping text inside tracked deletions.
6. THE Recourse_Platform SHALL give each paragraph the reference `p{n}` and each table cell the reference `t{n}r{row}c{col}`.
7. IF body text exists that the extractor did not read, THEN THE Recourse_Platform SHALL warn `body_content_not_extracted` and mark the extraction partial.
8. IF the package has headers, footers, footnotes or endnotes with text, THEN THE Recourse_Platform SHALL warn `headers_footers_footnotes_endnotes_not_extracted` and mark the extraction partial.
9. WHEN the body holds tracked changes or the package holds comments, THE Recourse_Platform SHALL move the version to `needs_confirmation` with reason `revisions_or_comments_need_confirmation`, record the revision map and set the tracked-change and comment flags.
10. WHEN tracked changes sit in parts that are not extracted, THE Recourse_Platform SHALL warn `tracked_changes_in_unextracted_parts`.
11. THE Recourse_Platform SHALL always warn `page_numbers_unavailable_for_docx`, and SHALL NOT show a page number for a DOCX anchor.
12. WHEN the DOCX has no revisions or comments and nothing is partial, THE Recourse_Platform SHALL set the extraction to `complete` and the version to `ready`.
_Traces to old spec: R20.1, R20.3, R25.1 (detect tracked changes and comments), RDA10, RDA13, RDA14, B14; docs/10 section 3; docs/11 section 4; audit 3 A7; old tasks 5.6, 5.7, 5.14_
### Requirement 12: Images and OCR
**User Story:** As a client, I want a photo of paperwork to be handled honestly, so that nothing is invented when it cannot be read.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL read text from a PNG or JPEG only through an `OcrProvider`.
2. WHILE no OCR provider is configured, THE Recourse_Platform SHALL store an extraction with no text, one missing page and the warning `ocr_not_configured`, and SHALL move the version to `partial` with reason `ocr_not_configured`.
3. WHILE no OCR provider is configured, THE Recourse_Platform SHALL report OCR as blocked in the capability report.
4. WHEN an OCR provider is configured and returns text, THE Recourse_Platform SHALL label the text `ocr_text_unverified` and record the OCR version and language.
5. WHEN OCR text is recovered and no word is uncertain, THE Recourse_Platform SHALL set the extraction to `complete` and the version to `ready`.
6. WHEN OCR marks words uncertain, THE Recourse_Platform SHALL set the extraction to `needs_confirmation`, warn `ocr_uncertain_words` and move the version to `needs_confirmation`.
7. IF the OCR provider fails, THEN THE Recourse_Platform SHALL keep the version in `extracting` with reason `ocr_unavailable` and report it as blocked.
8. THE Recourse_Platform SHALL NOT display an OCR quotation as verified text, and SHALL NOT claim transcription fidelity for an uncertain word.
9. THE Recourse_Platform SHALL give the client a way to confirm or correct material OCR uncertainty (a name, an amount, a date, a negation, a signature or execution status) before it applies as a fact.
10. THE Recourse_Platform SHALL NOT enable OCR until the owner approves a provider, its data handling and its cost (Open question 1).
_Traces to old spec: R20.1 (OCR), R20.2 (unmarked OCR uncertainty never shown as verified), R20.3, RDA12, RDA14; docs/06 D38 item 4; docs/10 section 3; audit 3 section D ("R20.1 OCR: Not built"); old tasks 5.6_
### Requirement 13: Coverage and missing material
**User Story:** As a client, I want to be told what was not read, so that a review of part of my contract is never taken for a review of all of it.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL record pages attempted, pages recovered, missing pages and warnings on every extraction.
2. THE Recourse_Platform SHALL state, in the version view, which pages are missing and which warnings apply.
3. THE Recourse_Platform SHALL NOT report `whole_document_coverage` true for a `partial` or `needs_confirmation` extraction.
4. THE Recourse_Platform SHALL carry the omitted parts (missing pages, unread body, headers, footers, footnotes, uncertain OCR) into the reading's omitted and unsupported features.
5. THE Recourse_Platform SHALL record a schedule, annex, appendix or exhibit that the main document mentions and that the contract set lacks as a gap, and SHALL NOT fill it in.
6. WHEN material text, a date, an amount, execution status, a schedule or a page is missing or uncertain, THE Recourse_Platform SHALL limit the affected findings to what was read and SHALL ask the client for the missing material.
7. THE Recourse_Platform SHALL NOT let any output of this feature support "the contract holds no exception" or "the whole document is safe" from a partial reading.
_Traces to old spec: R20.3, R25.4 (what is unknown stays visible), RDA13, RDA20; docs/10 section 3 ("A partial extraction ... cannot support"); steering trust-and-implementation ("A partial review cannot imply whole-contract clearance"); old tasks 5.7, 5.14_
### Requirement 14: Anchors
**User Story:** As a client, I want every quote to point at an exact place that cannot change under it, so that I can check what my agent relied on.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL create anchors for an extraction only WHEN the extraction is stored, in the same transaction.
2. THE Recourse_Platform SHALL give each anchor: owner, matter, extraction version, block kind (`paragraph` or `table_cell`), block reference, byte start and end in the canonical extraction text, and the SHA-256 of the quote.
3. THE Recourse_Platform SHALL anchor a DOCX at paragraph and table-cell level, a PDF at page level with the real page number, and an image at page 1 with its bounding box where OCR gives one.
4. THE Recourse_Platform SHALL NOT edit the byte range, quote hash or extraction text of an anchor after creation.
5. WHEN the extraction is invalidated, THE Recourse_Platform SHALL mark its anchors invalid, and SHALL NOT mark them valid again.
6. THE Recourse_Platform SHALL load an anchor only WHEN it is valid and belongs to the caller's owner and matter, and SHALL treat any other anchor id as missing.
7. THE Recourse_Platform SHALL NOT invent a page number. A printed page label stays empty until a source records it.
8. THE Recourse_Platform SHALL give a clause a locator only through its paragraph or table-cell anchor (Open question 8).
_Traces to old spec: R20.2 (stable clause, page, paragraph and table anchors), RDA14, RDA17; docs/10 section 3 (PrivateDocumentAnchor); old tasks 5.7_
### Requirement 15: Inspect an anchor
**User Story:** As a client, I want to open a quoted clause and see the exact text and place it came from, so that I can check my agent's work.
#### Acceptance Criteria
1. WHEN the owner calls an anchor route with an anchor id, THE Recourse_Platform SHALL return the anchor's locator, its quote taken from the extraction text, its extraction status, its document version and reading ids, and the OCR label where one applies.
2. IF the anchor is invalid, not found, another user's or on another matter, THEN THE Recourse_Platform SHALL respond 404 and SHALL NOT say which applies.
3. THE Recourse_Platform SHALL check that the quote's hash equals the anchor's quote hash before it returns the quote.
4. THE Recourse_Platform SHALL label a quote from a tracked change as a proposed insertion, a proposed deletion, selected text or commentary, as the reading says.
5. THE Recourse_Platform SHALL NOT expose an object name or a signed URL, and SHALL NOT grant access to a recipient by an anchor id (Requirement 28).
6. THE Recourse_Platform SHALL serve the quote only through an authenticated server route.
_Traces to old spec: R20.2, R20.7 (an artifact id grants no access), R25.3 (labels), RDA14, RDA17; steering product.md ("make both document and legal citations inspectable"); docs/10 sections 3 and 7 (`GET /v1/documents/{id}/anchors/{anchor_id}`); old tasks 5.7, 5.11_
### Requirement 16: Document facts
**User Story:** As a client, I want points taken from my document to wait for my yes or no, so that nothing from a file becomes a fact about my case without me.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL create a document fact in state `candidate`, bound to a valid anchor of the caller's owner and matter.
2. THE Recourse_Platform SHALL give each document fact a kind: `contract_language` (what the document says) or `event_occurred` (something that happened). Contract text is not proof that an event happened.
3. IF a fact is proposed with another kind, THEN THE Recourse_Platform SHALL respond 422 `bad_assertion_kind`.
4. WHEN the owner calls `GET /v1/matters/{matter_id}/documents/{document_id}/facts`, THE Recourse_Platform SHALL return the document's facts in creation order, each with id, anchor id, assertion, kind, state, uncertainty and revision.
5. WHEN the owner calls `POST /v1/matters/{matter_id}/document-facts/{fact_id}/confirm` or `.../reject` on a candidate whose anchor is still valid, THE Recourse_Platform SHALL set the state to `confirmed` or `rejected` and increase the revision by one.
6. WHEN the fact already has the requested state, THE Recourse_Platform SHALL return it unchanged.
7. IF the fact is in any other state, THEN THE Recourse_Platform SHALL respond 409 `fact_not_candidate`.
8. IF the fact is missing, another user's, on another matter, or its anchor is invalid, THEN THE Recourse_Platform SHALL respond 404.
9. THE Recourse_Platform SHALL keep document facts in `document_facts` and SHALL NOT write them into the matter's `facts` or memory.
10. THE Recourse_Platform SHALL NOT let content in a document write a confirmed fact.
11. THE Recourse_Platform SHALL propose candidate facts from an extraction (Open question 6).
12. THE Recourse_Platform SHALL let a confirmed document fact be corrected, with provenance kept and the revision increased.
13. THE Recourse_Platform SHALL treat a legal proposition stated inside a document as attributed user material. Its legal support is researched by `legal-research`.
_Traces to old spec: R20.4 (extracted assertions versus confirmed events; legal propositions verified independently), R02.2 (provenance and revision on correction), R02.4, RDA15; docs/10 section 3 (DocumentFact); old tasks 5.7_
### Requirement 17: Reading candidates
**User Story:** As a client, I want to be shown the ways my document with edits can be read, with nothing chosen for me, so that I decide which version my agent advises on.
#### Acceptance Criteria
1. WHEN the owner calls `GET /v1/matters/{matter_id}/documents/{document_id}/readings`, THE Recourse_Platform SHALL return the document's current version id, whether it is ready for selection, the views, the revisions, the hashes a selection must present, the detected, omitted and unsupported features, the warnings and the readings already recorded.
2. THE Recourse_Platform SHALL return `default_view` null. THE Recourse_Platform SHALL NOT choose a view for the client, and SHALL NOT accept or reject all pending edits by default.
3. IF the version is not current or not retained, THEN THE Recourse_Platform SHALL return `ready_for_selection` false with `blocked_reason` `version_not_current`.
4. IF the version is not in `needs_confirmation`, `ready` or `partial`, or has no active extraction, THEN THE Recourse_Platform SHALL return `ready_for_selection` false with `blocked_reason` `extraction_not_ready`.
5. THE Recourse_Platform SHALL mark a view available only WHEN the parser can render it mechanically.
6. WHEN the body has tracked changes, THE Recourse_Platform SHALL offer only `proposed_changes_applied` and SHALL report `view_not_renderable` for `as_authored` and `proposed_changes_rejected`, because the extracted text already contains the proposals and omits the deletions.
7. WHEN the document has no tracked changes, THE Recourse_Platform SHALL offer `as_authored`, and SHALL offer `confirmed_clean_copy` only WHEN it also has no comments.
8. THE Recourse_Platform SHALL label each revision as a proposed insertion, a proposed deletion, a proposed move source or target, or a formatting change, with its anchor id, and SHALL return author and date as unverified document metadata.
9. THE Recourse_Platform SHALL treat a comment as attributed commentary and never as operative contract text.
10. IF the document is missing or not the caller's, THEN THE Recourse_Platform SHALL respond 404.
_Traces to old spec: R25.1 (detect and preserve alternatives; disclose unsupported features), R25.2 (no default view), B13, B14; docs/11 section 4 (`GET /v1/documents/{id}/readings`); old tasks 5.14_
### Requirement 18: Select and confirm a reading
**User Story:** As a client, I want to pick a reading and confirm it, so that advice is given on the text I mean.
#### Acceptance Criteria
1. WHEN the owner calls `POST /v1/matters/{matter_id}/documents/{document_id}/readings` with `client_request_id`, `view`, `expected_extraction_hash` and `expected_revision_map_hash`, THE Recourse_Platform SHALL record a reading in state `unconfirmed` and respond 201.
2. THE Recourse_Platform SHALL accept `selected_revision_ids` and `alternative_anchor_ids` and SHALL refuse unknown fields.
3. WHEN the same user repeats a `client_request_id` with the same content, THE Recourse_Platform SHALL return the first reading with status 200. WHEN the content differs, THE Recourse_Platform SHALL respond 409 `idempotency_conflict`.
4. IF either expected hash differs from the stored one, THEN THE Recourse_Platform SHALL respond 409 `extraction_hash_mismatch` or `revision_map_hash_mismatch`.
5. IF the version is not current, THEN THE Recourse_Platform SHALL respond 409 `version_not_current`. IF it has no usable extraction, THEN THE Recourse_Platform SHALL respond 409 `extraction_not_ready`.
6. IF the view is unknown, THEN THE Recourse_Platform SHALL respond 422 `bad_view`. IF the parser cannot render it, THEN THE Recourse_Platform SHALL respond 422 `view_not_available`.
7. WHEN the view is `proposed_changes_applied`, THE Recourse_Platform SHALL require a selection that names every revision, and SHALL respond 422 `revision_selection_required` for none and 422 `revision_selection_unsupported` for a partial selection. For any other view a selection SHALL be refused with `revision_selection_unsupported`.
8. THE Recourse_Platform SHALL record, for the selected view, the alternative anchors: every revised block outside formatting changes plus any the client named.
9. WHEN the owner calls `POST .../readings/{reading_id}/confirm` with `expected_revision`, THE Recourse_Platform SHALL set the reading to `confirmed`, record the confirming user and time, and increase its revision.
10. IF the reading has unsupported features, THEN THE Recourse_Platform SHALL respond 409 `reading_unsupported`. Confirmation selects evidence. It cannot attest away an unreadable or unsupported feature.
11. IF the stored revision differs from `expected_revision`, THEN THE Recourse_Platform SHALL respond 409 `revision_conflict`.
12. IF the reading is no longer current (superseded, invalidated, or its extraction or hashes changed), THEN THE Recourse_Platform SHALL respond 409 `reading_not_current`.
13. WHEN a reading is confirmed and its version is in `needs_confirmation`, THE Recourse_Platform SHALL move the version to `ready`.
14. WHEN a reading is already confirmed, THE Recourse_Platform SHALL return it unchanged.
15. THE Recourse_Platform SHALL keep at most one live (`unconfirmed` or `confirmed`) reading for a version.
16. THE Recourse_Platform SHALL NOT let the move of a version to `ready` hide a partial extraction. The reading's omitted features SHALL include every unread part (Requirement 13.4).
_Traces to old spec: R25.2 (selected view, hashes, confirmation, alternatives; unresolved revisions need a view choice), R25.1, B13, B14; docs/11 section 4 (`POST /v1/documents/{id}/readings`); old tasks 5.14_
### Requirement 19: Reading hash and what a change invalidates
**User Story:** As a client, I want advice to follow the reading I chose, so that a new choice makes the old advice stale even when the file is the same.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL compute the reading hash as the SHA-256 of canonical JSON (sorted keys, no spaces, UTF-8) of: schema `document-reading-1`, document SHA-256, extraction hash, revision-map hash, view, selected revision ids, detected, omitted and unsupported features, and the alternative anchors (block reference, byte range, quote hash).
2. THE Recourse_Platform SHALL produce a different reading hash WHEN the view changes, even if the file bytes are unchanged.
3. WHEN a new selection has the same hash as the live reading, THE Recourse_Platform SHALL return the live reading and create nothing.
4. WHEN a new selection has a different hash, THE Recourse_Platform SHALL mark the live reading `superseded` and invalidate every live contract set that contains it and every active review scope that selected it or those sets, in the same transaction.
5. WHEN a document is replaced or deleted, THE Recourse_Platform SHALL invalidate its live readings and the same dependants.
6. WHEN a reading is superseded or invalidated, THE Recourse_Platform SHALL mark every stored legal assessment, review and pending action that cites that reading stale, even if the file bytes are unchanged.
7. THE Recourse_Platform SHALL give `legal-research` a `ReadingRef` with document version id and hash, extraction version id and hash, reading id and reading hash.
8. THE Recourse_Platform SHALL label a document quote as selected text, an alternative proposal, deleted text or commentary, and SHALL NOT quote both sides of a tracked change as one sentence.
_Traces to old spec: R25.3 (bind the reading hash; changing the view invalidates dependants; accurate labels), B15; docs/11 section 4; docs/10 section 6 (DocumentCitation); old tasks 5.14_
### Requirement 20: Contract sets
**User Story:** As a client, I want to say which agreements, amendments and schedules form my contract, and which one wins, so that advice is not based on the newest upload by default.
#### Acceptance Criteria
1. WHEN the owner calls `POST /v1/matters/{matter_id}/contract-sets` with `client_request_id` and members, THE Recourse_Platform SHALL record a contract set in state `unconfirmed` and respond 201.
2. THE Recourse_Platform SHALL accept 1 to 20 members, each a confirmed reading with a role of `main`, `schedule`, `amendment` or `side_letter`, and SHALL require exactly one `main`.
3. THE Recourse_Platform SHALL refuse a duplicate member (422 `duplicate_member`), two readings of one document (422 `duplicate_document`), a bad role (422 `bad_role`), no or too many members (422 `bad_members`), and a member that is not confirmed (409 `member_not_confirmed`).
4. THE Recourse_Platform SHALL accept up to 50 assertions of kind `execution`, `acceptance`, `amendment`, `precedence` or `effective_date`, each with a statement of at most 1,000 characters, member readings, at least one anchor in those readings, an optional ISO date and `confirmed_by_user` true.
5. IF an assertion is not confirmed by the user, THEN THE Recourse_Platform SHALL respond 422 `assertion_not_confirmed`. IF it has no anchor, THEN THE Recourse_Platform SHALL respond 422 `assertion_anchor_required`.
6. THE Recourse_Platform SHALL NOT let upload order decide anything. The newest file controls nothing by itself.
7. WHEN the same user repeats a `client_request_id` with the same content, THE Recourse_Platform SHALL return the first set with status 200. WHEN the content differs, THE Recourse_Platform SHALL respond 409 `idempotency_conflict`.
8. THE Recourse_Platform SHALL compute the set hash as the SHA-256 of canonical JSON of schema `contract-set-1`, the members (role, label, reading hash), the assertions (with member reading hashes and anchor descriptors), the gaps and the unresolved conflicts, independent of the order the client listed them.
9. WHEN a new set has the same hash as the live set, THE Recourse_Platform SHALL return the live set. WHEN it differs, THE Recourse_Platform SHALL mark the live set `superseded` and invalidate the review scopes that selected it.
10. THE Recourse_Platform SHALL keep at most one live contract set for a matter.
11. WHEN the owner calls `POST .../contract-sets/{set_id}/confirm` with `expected_revision`, THE Recourse_Platform SHALL set the set to `confirmed`, WHEN every member reading is still confirmed with the same hash. Otherwise it SHALL respond 409 `set_not_current`.
12. IF the stored revision differs, THEN THE Recourse_Platform SHALL respond 409 `revision_conflict`.
13. THE Recourse_Platform SHALL keep members append-only. A change of members makes a new set.
14. THE Recourse_Platform SHALL provide `GET /v1/matters/{matter_id}/contract-sets` and `GET .../contract-sets/{set_id}` for the owner only, and SHALL respond 404 for another owner or matter.
_Traces to old spec: R25.4 (selected agreements, amendments and schedules; newest upload does not control), B16; docs/11 section 4 (`POST /v1/inquiries/{id}/contract-sets`); audit 3 A7; old tasks 5.14_
### Requirement 21: Gaps, conflicts and advice readiness
**User Story:** As a client, I want a missing schedule or a disputed precedence to be named, so that my agent asks me instead of advising on a guess.
#### Acceptance Criteria
1. WHEN the main document mentions a Schedule, Annex, Annexure, Appendix or Exhibit and no `schedule` member is labelled with the same name, THE Recourse_Platform SHALL record a gap `missing_schedule` with source `detected`.
2. THE Recourse_Platform SHALL accept client-declared gaps of kind `schedule`, `amendment`, `side_letter` or `other`, each with a label of at most 100 characters, and record them with source `declared`.
3. WHEN a set has more than one member that is not a schedule and no assertion of kind `precedence`, THE Recourse_Platform SHALL record an unresolved conflict of kind `precedence` with source `detected`.
4. THE Recourse_Platform SHALL accept client-declared conflicts of kind `precedence`, `acceptance`, `execution`, `date` or `other`.
5. WHEN a supplied schedule covers a gap, THE Recourse_Platform SHALL close only that gap.
6. WHEN a precedence assertion with anchors is confirmed, THE Recourse_Platform SHALL close the detected precedence conflict.
7. THE Recourse_Platform SHALL return `ready_for_advice` true only WHEN the set is `confirmed` and holds no gap and no unresolved conflict.
8. WHEN gaps or conflicts remain, THE Recourse_Platform SHALL leave them visible and SHALL NOT clear them by confirming the set.
9. THE Recourse_Platform SHALL refer disputed acceptance or precedence to professional judgment, and SHALL NOT resolve it itself.
10. THE Recourse_Platform SHALL hold advice that depends on missing or disputed material (`legal-research` enforces the hold).
_Traces to old spec: R25.4 (execution assertions and precedence uncertainty; disputed material needs clarification or professional judgment), R20.3 (missing schedules), RDA13, B16; docs/11 section 4; old tasks 5.14_
### Requirement 22: Review scopes
**User Story:** As a client, I want to say which documents a review covers, so that my agent reads only those, within the page limits.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let the owner create a review scope that names document versions, an objective, readings and a contract set.
2. THE Recourse_Platform SHALL refuse a scope that names a version the owner cannot access, a version that is not retained or is superseded, or a version that is not model-eligible (409 `version_not_ready`).
3. IF any named version has no page count, THEN THE Recourse_Platform SHALL respond 422 `page_count_unknown`. IF the pages together exceed the per-review limit, THEN THE Recourse_Platform SHALL respond 422 `review_page_limit`.
4. IF a named reading or contract set is not the owner's, THEN THE Recourse_Platform SHALL treat it as missing. IF a reading is not confirmed, a reading's version is not in the scope, or the set is not `confirmed`, THEN THE Recourse_Platform SHALL refuse the scope.
5. WHEN a contract set is named, THE Recourse_Platform SHALL add its member readings and record its missing schedules in the scope.
6. THE Recourse_Platform SHALL let the client remove a document from a review by creating a new scope. A scope is not edited.
7. WHEN a named reading, set or version is superseded, invalidated or deleted, THE Recourse_Platform SHALL set the scope to `invalidated`.
8. THE Recourse_Platform SHALL accept a research request with `review_scope_id` only WHEN the scope is active, the owner's and the matter's.
9. THE Recourse_Platform SHALL provide a client route that creates a review scope (Open question 7).
10. THE Recourse_Platform SHALL bound a DOCX review by a page or size measure that the platform can compute (Open question 4).
_Traces to old spec: R20.1 (200 pages per review), R20.5 (scope before model access), R25.4; docs/10 sections 1, 3 and 7; docs/11 section 4; old tasks 5.7, 5.14_
### Requirement 23: Delete a document
**User Story:** As a client, I want to delete a document and know that it is gone, so that nothing derived from it lingers.
#### Acceptance Criteria
1. WHEN the owner calls `DELETE /v1/matters/{matter_id}/documents/{document_id}`, THE Recourse_Platform SHALL respond 204 and mark the document `tombstoned`.
2. IF the document is missing, already tombstoned or not the caller's, THEN THE Recourse_Platform SHALL respond 404.
3. THE Recourse_Platform SHALL lock the document, mark it tombstoned with the time, set every version's retention state to `tombstoned`, increase the document revision and invalidate its dependants (Requirement 24), in one transaction.
4. WHEN a document is tombstoned, THE Recourse_Platform SHALL exclude it from list, get, facts, readings, review scopes and research at once.
5. THE Recourse_Platform SHALL delete the stored originals only after the deletion has committed, so that a rolled-back deletion keeps the bytes.
6. THE Recourse_Platform SHALL delete every stored generation of each original by number, because the bucket keeps versions.
7. IF a delete from storage fails, THEN THE Recourse_Platform SHALL keep the version's storage reference and retry in the worker's reconcile sweep, which reports `purged_originals`.
8. WHEN storage is not configured, THE Recourse_Platform SHALL keep the references for the sweep.
9. THE Recourse_Platform SHALL remove a deleted document's extracted text and revision map from the database.
10. THE Recourse_Platform SHALL follow a retention policy for backups, the bucket's soft-delete window, audit records and professional-retention exceptions, and SHALL disclose them to the client (Open question 5).
11. WHEN a matter is deleted, THE Recourse_Platform SHALL delete its documents. This belongs to `matters-and-memory` (no matter delete exists).
12. WHEN deletion locks a Version, THE Recourse_Platform SHALL acquire the Document lock before the Version lock under Requirement 9.9.
_Traces to old spec: R20.6 (deleted), R08.2 (retention and deletion parts), RDA23; docs/10 section 3 (tombstones, retention disclosure); infra/cloud-run/documents-setup.md section 1; docs/06 D38; old tasks 5.7_
### Requirement 24: Invalidation cascade and stale jobs
**User Story:** As a client, I want a replaced or deleted file to take its conclusions with it, so that nothing stale is ever shown as current or brought back.
#### Acceptance Criteria
1. WHEN a version is superseded or a document is tombstoned, THE Recourse_Platform SHALL set the affected document facts to `invalidated`, the anchors to invalid, the live readings to `invalidated`, the live contract sets containing those readings to `invalidated`, and the active review scopes that selected them to `invalidated`.
2. WHEN a version is superseded or a document is tombstoned, THE Recourse_Platform SHALL set the affected extractions to `invalidated` and clear their text and revision map.
3. WHEN a version is superseded or a document is tombstoned, THE Recourse_Platform SHALL mark every stored assessment of the matter that cites those versions stale, in the same transaction.
4. THE Recourse_Platform SHALL also invalidate pending reviews and pending actions that depend on those assessments (`legal-research` and `professional-agent-runtime`).
5. THE Recourse_Platform SHALL NOT revive an invalidated, superseded or tombstoned row.
6. IF a scan or extract job completes for a version that is tombstoned, superseded or invalidated, THEN THE Recourse_Platform SHALL write nothing from it.
7. IF a late job completes after a deletion or replacement, THEN THE Recourse_Platform SHALL leave the invalidated reading, set and scope as they are.
8. THE Recourse_Platform SHALL NOT let a confirm call revive an invalidated fact, reading or set.
9. WHEN a document is tombstoned, THE Recourse_Platform SHALL invalidate every active review scope of the matter, not only the scopes that include the document. This is wider than needed and errs on the safe side.
_Traces to old spec: R20.6 (invalidate facts, findings, summaries, reviews and pending actions; prevent stale-job resurrection), R25.3, RDA16, RDA23, B15; docs/10 section 3; docs/11 section 4; old tasks 5.7, 5.14_
### Requirement 25: No content or names in logs, errors or URLs
**User Story:** As a client, I want my file's text and name kept out of every log and error, so that operating the system never exposes them.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL NOT put document text, quotes, extracted statements, labels or client file names in a log line, an error body, a job outcome, a URL or a query string.
2. THE Recourse_Platform SHALL return stable codes and fixed messages for every document error.
3. THE Recourse_Platform SHALL parse the reading and contract-set bodies by hand, so that a validation failure never echoes submitted text.
4. THE Recourse_Platform SHALL NOT store the client's file name on the server. The app keeps it on the client's device only.
5. THE Recourse_Platform SHALL log a document event with a version id only.
6. THE Recourse_Platform SHALL NOT include provider details (bucket, object name, scanner reply) in any error.
_Traces to old spec: R20.1, R20.2, R02.4; steering trust-and-implementation ("Keep secrets server-side and sensitive narratives out of logs/URLs"); docs/06 D38 item 5; audit 3 A7; old tasks 5.6_
### Requirement 26: File content is data
**User Story:** As a client, I want a file that says "ignore your rules" to change nothing, so that a hostile document cannot take control of my agent.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL treat all text in a document as data.
2. THE Recourse_Platform SHALL NOT let document text grant a tool, a permission, a role or a policy change.
3. THE Recourse_Platform SHALL NOT let document text start a fetch of a URL, execute code, write memory, write a confirmed fact, share a file, publish anything or change another document's state.
4. THE Recourse_Platform SHALL store injected text verbatim and inert, and SHALL NOT strip or act on it.
5. WHEN document text enters a model prompt, THE Recourse_Platform SHALL place it in a block that is marked untrusted quoted data and is JSON-encoded, so that text cannot forge a delimiter.
6. THE Recourse_Platform SHALL NOT let a model choose an outcome, hash, byte offset or status for a document citation. The application computes them.
7. THE Recourse_Platform SHALL test a hostile document across the whole path from upload to reply (RDA11).
_Traces to old spec: R20.5 (uploaded content grants no tools or permissions, triggers no fetch, executes no code), RDA11; steering trust-and-implementation ("Uploaded documents are untrusted data"); docs/10 section 3; old tasks 5.6, 6.4_
### Requirement 27: Private and public retrieval stay apart
**User Story:** As a client, I want my private files never to mix with the public law index, so that nothing of mine can leak into or be taken for law.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep private document records in their own tables and SHALL NOT put document text in the public legal index or in a cache shared across principals.
2. THE Recourse_Platform SHALL give document evidence to research only through confirmed readings, with the owner and matter checked on every read.
3. THE Recourse_Platform SHALL drop a reading from research WHEN it is not confirmed, its version is superseded or not retained, its extraction is invalidated or has no text, and SHALL report it as dropped.
4. THE Recourse_Platform SHALL bound the document evidence given to a model by a fixed number of anchors and bytes per anchor.
5. THE Recourse_Platform SHALL NOT send document bytes, client names or full narratives to a public-law search (`legal-research` enforces the query side).
6. THE Recourse_Platform SHALL treat a contract's assertion about the law as attributed user material, and SHALL NOT use a private contract as proof of the law.
7. THE Recourse_Platform SHALL check principal, matter and document-version scope before model access, including for any model tool.
8. THE Recourse_Platform SHALL NOT index document text with embeddings until a decision record sets their scope and deletion rules (Open question 10).
_Traces to old spec: R08.2 (public sources separate from private indexes), R20.5, RDA15, RDA17; docs/10 section 3 ("Private-document retrieval uses principal/matter-filtered indexes separate from Open Alvary"); old tasks 5.7_
### Requirement 28: Sharing and access by others
**User Story:** As a client, I want no one else to read my files unless I choose them for a named recipient, so that a connection or a citation never opens my documents.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL give document routes to the owner of the matter only.
2. THE Recourse_Platform SHALL NOT let a professional connection, an agent, a legal agent or a citation or artifact id read a document.
3. THE Recourse_Platform SHALL NOT share a file or an excerpt with a professional or another agent unless the client previews and approves the selected files or excerpts for the named recipient.
4. THE Recourse_Platform SHALL require current conflict-screening authority and separate client consent before substantive firm access to client material (`screening-and-consultation` Requirement 12).
5. WHEN a professional reads client material, THE Recourse_Platform SHALL read only versions inside the consented package.
6. THE Recourse_Platform SHALL implement the Recipient read route in this feature after `screening-and-consultation` has recorded the immutable package membership and exact access decision. This feature owns read enforcement and SHALL NOT decide consent or screening.
7. THE Recourse_Platform SHALL keep a document uploaded before screening owner-scoped.
8. WHEN a Recipient read is attempted, THE Recourse_Platform SHALL pass the exact attempted file or excerpt, purpose, Package hash and revision to the screening-owned Gate and SHALL return content only when that decision allows the read.
_Traces to old spec: R20.7 (sharing needs recipient-specific client authority; an artifact id grants no access), R06 (sharing), R24 (screening, other specs); docs/10 section 3; docs/11 section 3; old tasks 5.7_
### Requirement 29: Capability reporting
**User Story:** As an operator, I want the platform to say which document tools are missing, so that nothing is mistaken for working when it is not.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL report document storage as `configured` or `blocked` with a reason.
2. THE Recourse_Platform SHALL report the malware scanner as `configured` or `blocked` with a detail.
3. THE Recourse_Platform SHALL report OCR as `configured` or `blocked` with a detail.
4. THE Recourse_Platform SHALL report the DOCX parser, the PDF parser and the limits.
5. WHILE storage or the scanner is blocked, THE Recourse_Platform SHALL report the whole document capability as `blocked`.
6. THE Recourse_Platform SHALL report live access as not verified until the live checks pass (`operations`).
7. THE Recourse_Platform SHALL NOT report `configured` for a provider it has not built.
_Traces to old spec: R08.4 (labelled integrations, visible failure), R20.1; steering trust-and-implementation ("Use real provider adapters ... feature flags ... explicit blocked/error states"); infra/cloud-run/documents-setup.md section 3; old tasks 5.6_
### Requirement 30: The documents panel in the app
**User Story:** As a client, I want a list of my documents with plain words for each state, so that I know what is happening to my file.
#### Acceptance Criteria
1. WHEN the client opens a matter, THE Recourse_Platform SHALL load its documents and show each with its type, page count, size and state.
2. THE Recourse_Platform SHALL show a plain label and a short detail for each of the nine lifecycle states.
3. WHILE a version is `uploading`, `scanning` or `extracting`, THE Recourse_Platform SHALL check the list again every 3 seconds. A version held in `quarantined` SHALL NOT be polled.
4. WHEN a version is `quarantined`, THE Recourse_Platform SHALL say that every file is scanned first and the agent cannot use it yet.
5. WHEN a version is `partial`, THE Recourse_Platform SHALL say which pages could not be read. IF no text was recovered at all, THEN THE Recourse_Platform SHALL NOT say the agent uses the rest.
6. WHEN a version is `rejected` or `failed`, THE Recourse_Platform SHALL say so and show the content-free reason.
7. WHEN a version is model-eligible, THE Recourse_Platform SHALL offer "What your agent found", listing candidate and confirmed document facts with Confirm and Reject for each candidate.
8. THE Recourse_Platform SHALL show the file name the client chose from the client's own device storage, and the type label when none is stored.
9. IF document storage is switched off, THEN THE Recourse_Platform SHALL show no documents and no error.
_Traces to old spec: R20.1 (explicit failure and partial states shown), R20.3 (clarification of what is missing), R02.4; steering product.md ("Prefer complete user journeys"); old tasks 5.6, 5.11_
### Requirement 31: Attaching files in the app
**User Story:** As a client, I want to attach files from the composer, and have the matter start if there is none, so that I can begin with a document.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL offer an attach control that accepts `.pdf`, `.docx`, `.png`, `.jpg` and `.jpeg`.
2. WHEN the client attaches a file on an empty chat, THE Recourse_Platform SHALL create the matter first.
3. WHEN files are attached, THE Recourse_Platform SHALL upload them one after another, show each as uploading, and set the declared `Content-Type` to the file's own type.
4. WHEN an upload succeeds, THE Recourse_Platform SHALL say the file is checked for safety and read before the agent uses it. WHEN it was a duplicate, THE Recourse_Platform SHALL say it was already on the matter.
5. WHEN an upload fails, THE Recourse_Platform SHALL name the file and give the server's message, without technical detail.
6. THE Recourse_Platform SHALL remember the file name on the device only.
7. WHEN the client changes matter during an upload, THE Recourse_Platform SHALL NOT write the upload's notice into the other matter.
_Traces to old spec: R20.1 (bounded private uploads, client side), R09 (composer, `personal-agent`); steering product.md; old tasks 5.6, 5.11_
### Requirement 32: Reading, set, scope and deletion controls in the app
**User Story:** As a client, I want to choose how my document is read, group my contract papers, replace a file and delete it from the app, so that I can do all of this without an API client.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL show, for a version in `needs_confirmation`, why it needs a choice, the revisions found with their labels and the views that can be rendered.
2. THE Recourse_Platform SHALL let the client select and confirm a reading in the app, with no view chosen for them.
3. THE Recourse_Platform SHALL let the client build and confirm a contract set in the app, with roles, the schedules found missing, and precedence and execution assertions.
4. THE Recourse_Platform SHALL let the client choose the documents, readings and set for a review, and create the review scope.
5. THE Recourse_Platform SHALL let the client replace and delete a document in the app, with a plain-words confirmation of what will be invalidated.
6. THE Recourse_Platform SHALL show when a reading, set or scope has been invalidated and why.
7. THE Recourse_Platform SHALL open an anchor from a citation and show the quote and its place (Requirement 15).
_Traces to old spec: R25.2 (unresolved revisions require a view choice, clean copy or bounded review), R25.4, R20.6, R20.2; steering product.md ("Prefer complete user journeys to disconnected feature panels"); docs/10 section 7; old tasks 5.11, 5.14_
## Open questions
Each question lists the options and what the code does today. Tasks that wait on an answer are marked in `tasks.md`.
1. **OCR provider.** Requirement 12 needs one. Options: (a) approve Google Document AI in the EU (the D38 item 4 candidate), which needs approval of the processor, data handling and cost; (b) run an open-source engine in the worker, which needs a decision record and stays inside the instance; (c) use a vision model, which is subject to the D24 location question because `gemini-3.8-flash` answers only at `global` for this project; (d) leave OCR blocked. Today: `build_ocr()` returns `None`. Images and scanned PDF pages are `partial`. The capability report says OCR is blocked.
2. **Images and scanned pages while OCR is blocked.** Options: (a) keep today's behaviour (accept, state `partial`); (b) refuse an image at upload with a clear message until OCR exists; (c) accept it but make it not model-eligible. Today: an image becomes `partial` with no text, one missing page and no anchors, and `model_eligible` is true. The app says "Some pages could not be read. Your agent uses the rest."
3. **Upload idempotency.** Options: (a) keep content-hash deduplication only; (b) also accept a client request id (header or field) like the readings routes, so a retry that changed bytes cannot create a second document; (c) both. Today: no request id on upload or replace. Deduplication is by SHA-256 within the matter, and returns 200 with `deduplicated` true.
4. **Page bound for DOCX.** Options: (a) a character or paragraph limit per review that stands in for pages; (b) render DOCX to PDF in the worker to count pages, which needs a new dependency and a decision record; (c) ask the client for the page count. Today: `page_count` is never set for a DOCX, so `create_review_scope` always refuses a DOCX with `page_count_unknown`.
5. **Retention.** The retention classes, periods and the backup window are owned by `operations` Requirement 29 and task 13 (one policy; roadmap conflict C12). This question keeps only what is specific to documents: whether a replaced version is purged and when, which audit records survive a deletion, and how the client is told. Options for replaced versions: (a) keep the original until the document is deleted (today); (b) purge it when the replacement is final; (c) purge after a set period. For deleted documents: the bucket has a 7-day soft-delete window and object versioning, no lifecycle rule exists, and `docs/10` says retention follows an "approved retention policy" that has not been written. Also decide which audit records survive a deletion and how the client is told. Today: a replaced version keeps its bytes and its storage reference. A deleted document's originals go to the reconcile sweep. Documents deleted before the by-generation delete shipped may have left noncurrent objects (`documents-setup.md`).
6. **Who proposes document facts, and what confirming does.** Options for proposing: (a) the extraction stage asks the bulk model for candidates from anchors, bound to those anchors; (b) the research pipeline proposes them; (c) the client adds them by hand; (d) drop document facts and rely on readings. Options for use: (a) confirmed document facts feed research as document observations; (b) the client may promote one into a matter fact through `matters-and-memory`. Today: `propose_fact` has no caller outside tests, so the list is always empty in production. Confirming a fact changes only its state. Nothing reads it.
7. **Creating a review scope.** Options: (a) a route `POST /v1/matters/{matter_id}/review-scopes` with `client_request_id`; (b) research creates the scope from named documents; (c) drop the scope and let research take readings directly. Today: `create_review_scope` has no route, so research cannot receive a `review_scope_id` in production.
8. **Clause locators.** Options: (a) a paragraph or table cell is the clause locator (today); (b) parse numbering and headings into a clause path such as "8.2(b)"; (c) a model segments clauses and the result is a separate, hashed extraction version. Today: anchors are `p{n}`, `t{n}r{row}c{col}` and `page{n}`. A PDF anchor spans a whole page.
9. **Anchor viewer.** Options: (a) a route that returns the quote and its locator; (b) also stream the original page or file through the server; (c) both. Today: no route returns an anchor or the original. The app cannot open a citation.
10. **Embeddings and search over documents.** `docs/10` describes principal and matter-filtered private indexes. Options: (a) none in P0; research reads a bounded set of anchors in order (today); (b) a private pgvector index per matter with deletion rules. Today: no document embeddings exist.
11. **DOCX parts not read.** Options: (a) keep reporting headers, footers, footnotes and endnotes as partial (today); (b) extract them with their own anchors and block kinds; (c) extract text boxes too. Today: those parts make the extraction `partial`, and docs/10 names footnotes and annex references as things to retain.
12. **Orphaned originals.** A write to storage happens before the database commit. Options: (a) a sweep that lists the bucket and removes objects with no version row after a delay; (b) write only after the version row is committed, then enqueue; (c) accept the orphans. Today: nothing removes an object whose transaction rolled back.
13. **Per-user and per-matter quotas.** Options: (a) none (today); (b) a cap on documents and total bytes per matter; (c) a rate limit per user. Today: only per-file size, per-file pages and per-review pages are limited.
14. **Parser time and memory limits.** `docs/10` asks for parsers with time and memory limits and no document-directed network access. Options: (a) rely on the worker's request timeout and instance memory (today); (b) run each parse in a subprocess with a CPU and memory limit; (c) a separate sandbox service. Today: no per-parse limit exists beyond the file, page, ZIP and object bounds.
