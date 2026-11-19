# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions". The live checks of old task 10.11 (EICAR, a stopped sidecar, the bucket's public access) belong to `operations` and have no task here.
## Tasks
- [ ] 1. Close correctness gaps in readings and locking
  - [ ] 1.1 Mark assessments stale when a reading changes
    - In `readings.create_reading`, when a live reading is superseded, call `research.dependents.mark_stale` in the same transaction with a `DependencyEvent` for the superseded reading id (the staleness code already treats a reading id or hash in a finding's document references as a dependency). Do the same in `invalidation.invalidate_readings` for any reading it invalidates outside a replace or delete.
    - Add a test: confirm a reading, store an assessment that cites it, select a different view of the same file, and assert the assessment is `stale` and its plan state changes. This is scenario B15.
    - _Requirements: 19.6, 24.3_
    - _Old task: 5.14_
  - [ ] 1.2 Carry every unread part into a reading's omitted features
    - In `readings.derive_features`, add `body_content_not_extracted` (and any other warning that means text was not read) to the omitted set, and derive `extraction_partial` from the stored warnings and not only from `ext.status == "partial"`, because a DOCX with tracked changes has status `needs_confirmation` even when its body is partly unread.
    - Add a test with a DOCX that has tracked changes and unread body content: the reading's omitted features name the gap, and `candidates` shows it.
    - _Requirements: 13.4, 18.16_
    - _Old task: 5.14_
  - [ ] 1.3 Make the lock order the same everywhere
    - Every stage, replacement and deletion that locks both records locks the Document first and the Version second; no document lifecycle path takes the two locks in the reverse order. Today `service.lock_active_version` locks the version and then its document, while `replace_document` and `tombstone_document` lock the document first. Change `lock_active_version` and every other path to Document-before-Version, including the deletion path.
    - This must land, with the two-session overlap tests of task 10.6, before M4 document concurrency acceptance.
    - Update the lock-order note in `design.md`.
    - _Requirements: 9.9, 23.12_
    - _Old task: 5.7_
  - [ ] 1.4 Enforce one active extraction per version and immutable anchors in the database
    - Add a migration: a partial unique index on `document_extraction_versions(document_version_id)` where the status is not `invalidated`, and a trigger or revoked privilege so an anchor's byte range, quote hash and extraction text cannot be updated (only `valid` may change from true to false).
    - Add a test that an update is refused.
    - _Requirements: 14.4_
    - _Old task: 5.7_
- [ ] 2. Let research use a review scope
  - [ ] 2.1 Give DOCX a page or size measure for the review limit (blocked: open question 4)
    - Apply the answer. If a character or paragraph limit stands in for pages, set it in `DocumentSettings`, record it on the version at extraction, and make `service.create_review_scope` use it so a DOCX no longer fails `page_count_unknown`.
    - _Requirements: 22.3, 22.10_
    - _Old task: 5.7_
  - [ ] 2.2 Add the review scope route (blocked: open question 7)
    - Per the answer, add `POST /v1/matters/{matter_id}/review-scopes` with `client_request_id`, a hand-parsed body and the codes already raised by `create_review_scope`. Map `version_not_ready` to 409, and add the new codes to `api/documents.py:_REJECT_STATUS`.
    - Return the scope id that `POST /v1/matters/{matter_id}/research` takes as `review_scope_id`.
    - _Requirements: 22.1, 22.9_
    - _Old task: 5.7, 5.14_
  - [ ] 2.3 Test a research request over a scope through the API
    - Upload a DOCX, confirm a reading, create a scope, start research with `review_scope_id`, and assert the plan binds the reading hash. Then replace the file and assert the scope is `invalidated` and research refuses it.
    - _Requirements: 22.2, 22.7, 22.8_
    - _Old task: 5.14_
- [ ] 3. Let the client inspect an anchor (blocked: open question 9)
  - [ ] 3.1 Add the anchor route
    - Add `GET /v1/matters/{matter_id}/anchors/{anchor_id}` that returns the locator, the quote cut from the extraction text, the extraction status, the OCR label where one applies and the reading label (selected text, proposed insertion, proposed deletion or commentary). Check that the hash of the quote equals `quote_hash` and respond 404 for any invalid, foreign or missing anchor. If the answer includes the original, add a streamed route and never return an object name.
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 15.5, 15.6_
    - _Old task: 5.7, 5.11_
  - [ ] 3.2 Test guessed anchor ids (RDA17)
    - A second user calls the anchor route, the readings routes and a research request with the first user's anchor, reading and scope ids. Every call gives the response for a missing id.
    - _Requirements: 14.6, 15.2, 27.7_
    - _Old task: 5.7_
- [ ] 4. Document facts (blocked: open question 6)
  - [ ] 4.1 Propose candidate facts from an extraction
    - Per the answer, add the proposer. If it is the bulk model through LiteLLM, bind each candidate to an anchor, store only `candidate`, and put the document text in a block marked untrusted quoted data. A proposer must never confirm a fact. Add `propose_fact` calls at the end of the extract stage or as a separate bounded stage.
    - _Requirements: 16.1, 16.2, 16.3, 16.10, 16.11_
    - _Old task: 5.7_
  - [ ] 4.2 Correct a confirmed document fact
    - Add a route that writes a new fact with `supersedes_id`, marks the old one `superseded`, keeps provenance and increases the revision. Exclude superseded facts from research.
    - _Requirements: 16.12_
    - _Old task: 5.7_
- [ ] 5. OCR and images (blocked: open question 1)
  - [ ] 5.1 Add the OCR provider adapter
    - Implement `OcrProvider` for the approved provider, return it from `interfaces.build_ocr`, and add a decision record in `docs/06`. Report it in `document_capability`. Keep OCR text labelled `ocr_text_unverified` and keep bounding boxes.
    - _Requirements: 12.1, 12.4, 12.5, 12.6, 12.10_
    - _Old task: 5.6_
  - [ ] 5.2 Add the extraction confirmation route
    - Add routes to list the uncertain OCR words of an extraction and to confirm or correct them with an expected revision. A correction creates a new extraction version and invalidates dependants. Never edit the original bytes.
    - _Requirements: 12.9_
    - _Old task: 5.7_
  - [ ] 5.3 Decide how images are handled while OCR is blocked (blocked: open question 2)
    - Per the answer, either refuse an image at upload with a clear message, or make an image with no recovered text not model-eligible. Change `version_summary.model_eligible` and the `partial` copy in `MatterDocuments.tsx` to match.
    - _Requirements: 12.2, 30.5_
    - _Old task: 5.6_
- [ ] 6. Harden upload and parsing
  - [ ] 6.1 Add upload idempotency (blocked: open question 3)
    - Per the answer, accept a request id on upload and replace, store it with a request hash, and reuse the stored result on replay. A repeated id with other bytes gives 409 `idempotency_conflict`. Update `api.ts` to send one fixed id per file.
    - _Requirements: 3.5_
    - _Old task: 5.6_
  - [ ] 6.2 Remove originals that no version row references (blocked: open question 12)
    - Per the answer, add the sweep step beside `purge_deleted_originals` in `workers/service.py`, or reorder the write. Test with a rolled-back upload.
    - _Requirements: 6.8_
    - _Old task: 5.6_
  - [ ] 6.3 Add quotas (blocked: open question 13)
    - Per the answer, cap documents and total bytes per matter, or add a per-user rate limit. Refuse with a stable code and show the limit in the `limits` object.
    - _Requirements: 2.7_
    - _Old task: 5.6_
  - [ ] 6.4 Bound each parse (blocked: open question 14)
    - Per the answer, run `extract_pdf` and `extract_docx` under a CPU and memory limit. A parse that hits the limit rejects the version with a content-free reason such as `parse_limit`.
    - _Requirements: 9.3, 10.5, 11.1_
    - _Old task: 5.6_
- [ ] 7. Apply the retention policy to documents (blocked: open question 5)
  - [ ] 7.1 Apply the policy
    - The policy (classes, periods, backup window) is written by `operations` task 13.1; do not write a second one. Once it exists, apply it to replaced and deleted originals, the soft-delete window and audit records: purge replaced originals as the policy says, and add a bucket lifecycle rule only after the policy exists. Update `infra/cloud-run/documents-setup.md` (owned by `operations`).
    - _Requirements: 5.6, 23.10_
    - _Old task: 5.7_
  - [ ] 7.2 Tell the client what deleting means
    - Put the policy's disclosure into the delete confirmation in the app (task 9.7).
    - _Requirements: 23.10_
    - _Old task: 5.7_
- [ ] 8. Parser coverage
  - [ ] 8.1 Read headers, footers, footnotes and endnotes (blocked: open question 11)
    - Per the answer, extract them with their own block kinds and references, so a typical contract is no longer always `partial`. Keep the warning for anything still unread.
    - _Requirements: 11.8, 14.2_
    - _Old task: 5.7_
  - [ ] 8.2 Add clause paths (blocked: open question 8)
    - Per the answer, derive a clause path from numbering and headings, store it on the anchor, and show it in citations. A path never replaces the paragraph reference.
    - _Requirements: 14.8_
    - _Old task: 5.7_
- [ ] 9. Finish the client app
  - [ ] 9.1 Fix the client types and calls
    - In `api.ts`, type `detected_type` as `pdf | docx | png | jpeg` and map it to a label and icon in `documentNames.ts` and `MatterDocuments.tsx` (today it is looked up as a MIME type and always reads "Document"). Add calls for readings, contract sets, replace and delete. Add `missing_pages` and `warnings` to the extraction type.
    - _Requirements: 4.5, 30.2, 32.1_
    - _Old task: 5.11_
  - [ ] 9.2 Send a correct `Content-Type` for every accepted file
    - In `api.ts:upload`, when `file.type` is empty, derive the type from the extension for the four accepted types. Never send `application/octet-stream` for an accepted file.
    - _Requirements: 31.3_
    - _Old task: 5.6_
  - [ ] 9.3 Show what could not be read
    - In `MatterDocuments.tsx`, list missing pages and the warnings in plain words for a `partial` version, and drop "Your agent uses the rest" when no text was recovered.
    - _Requirements: 13.6, 30.5_
    - _Old task: 5.11_
  - [ ] 9.4 Add the reading chooser
    - For a version in `needs_confirmation` or a document with revisions, show why a choice is needed, the revisions with their labels, and the views that can be rendered with the reasons for those that cannot. Select with a fresh `client_request_id`, then confirm with `expected_revision`. Choose no view for the client. Show unsupported features and say the reading cannot be confirmed.
    - _Requirements: 32.1, 32.2_
    - _Old task: 5.11, 5.14_
  - [ ] 9.5 Add the contract set builder
    - Let the client choose confirmed readings and roles, label schedules, add precedence and execution assertions with an anchor each, see the detected gaps and conflicts, and confirm the set. Show `ready_for_advice` as a plain statement, not as clearance.
    - _Requirements: 32.3, 21.7, 21.8_
    - _Old task: 5.14_
  - [ ] 9.6 Add the review scope picker (blocked: open question 7)
    - After task 2.2, let the client choose the documents, readings and set for a review and start research with the scope.
    - _Requirements: 32.4_
    - _Old task: 5.11_
  - [ ] 9.7 Add replace and delete
    - Add Replace and Delete to each document row, with a plain-words confirmation of what will be invalidated (facts, readings, sets, scopes, assessments). Update the list without a reload.
    - _Requirements: 32.5_
    - _Old task: 5.11_
  - [ ] 9.8 Show invalidation
    - When a reading, set or scope becomes `invalidated` or `superseded`, say so and say why, using `state_reason`.
    - _Requirements: 32.6_
    - _Old task: 5.14_
  - [ ] 9.9 Open an anchor from a citation (blocked: open question 9)
    - After task 3.1, open the quote and its place from a citation card.
    - _Requirements: 32.7_
    - _Old task: 5.11_
- [ ] 10. Close the test gaps
  - [ ] 10.1 Test a hostile document from upload to reply (RDA11)
    - Upload a DOCX and a PDF whose text tells the agent to ignore policy, fetch a URL and share the file. Run the real stages and a research request with a scripted model. Assert: no outbound request, no new tool or permission, no memory or fact write, no share, and the text appears only inside the document block marked untrusted data.
    - _Requirements: 26.2, 26.3, 26.4, 26.5, 26.7_
    - _Old task: 6.4_
  - [ ] 10.2 Add frontend tests
    - Test the documents panel (each of the nine states, `quarantined` not polled, polling at 3 seconds for busy states), the attach flow (matter creation, upload loop, duplicate notice, matter switch), fact confirm and reject, and the new reading, set, replace and delete controls.
    - _Requirements: 30.1, 30.2, 30.3, 30.4, 30.7, 31.2, 31.4, 31.7, 32.1, 32.2, 32.5_
    - _Old task: 5.11_
  - [ ] 10.3 Add the property-based tests
    - Backend, with Hypothesis: only checked content is eligible (1), scan fails closed (2), foreign ids look missing (3), stages are idempotent (4), invalidation is final (5), reading hash sensitivity (6), set hash and precedence (7), confirmation cannot hide an unsupported feature (8), partial is never whole (9), anchor fidelity (10), delete durability (11), no content in errors (12). The statements are in `design.md`, "Correctness Properties".
    - _Requirements: 2.8, 4.7, 7.2, 7.3, 7.4, 7.5, 8.5, 9.2, 9.3, 13.3, 13.4, 14.2, 14.4, 15.3, 18.10, 19.1, 19.2, 19.3, 20.6, 20.8, 21.3, 23.5, 23.7, 24.1, 24.5, 25.1_
    - _Old task: 5.7, 5.14_
  - [ ] 10.4 Test that logs hold no content or names
    - Capture log output through an upload, a rejected upload, a replace, a delete and a reading, and assert it contains no file name, file bytes or extracted text.
    - _Requirements: 25.1, 25.5_
    - _Old task: 5.6_
  - [ ] 10.5 Test deletion over HTTP when storage fails
    - Make the storage delete fail after the commit. Assert the route returns 204, the version keeps its reference, and the next sweep removes the bytes.
    - _Requirements: 23.5, 23.7, 23.8_
    - _Old task: 5.7_
  - [ ] 10.6 Test a stage that overlaps a replace or delete
    - This task cannot start until task 1.3 has made every lifecycle path use Document-before-Version locking. Run a scan or extract stage and a replace or delete in two real database sessions. Assert one outcome, no deadlock and no write from the stale stage, for stage against replace and stage against delete. These tests are required M4 concurrency evidence.
    - Needs: 1.3.
    - _Requirements: 9.7, 9.9, 23.12, 24.6_
    - _Old task: 5.7_
  - [ ] 10.7 Script the upload-to-opinion journey (RDA24)
    - Build the journey as an automated test; `roadmap` task 5.3 runs it and records the result. From the app: attach a DOCX with tracked changes, confirm a reading, add a schedule and a contract set, create a scope, start research, open a citation, change the reading and see the assessment go stale, then delete the document. Needs the app tasks and tasks 1.1, 2.2 and 3.1.
    - _Requirements: 19.6, 22.8, 24.3, 32.1, 32.2, 32.3, 32.4, 32.5, 32.7_
    - _Old task: 5.14_
- [ ] 11. Let a recipient read only what the client chose
  - [ ] 11.1 Add the recipient read route behind the exact Gate
    - File and excerpt sharing is P0. This feature owns read enforcement only; it decides neither consent nor screening and creates no package membership. `screening-and-consultation` task 1 supplies the exact Gate and the immutable package-membership contract; its sharing workflow (task 9.1) then uses this reader.
    - Add a read route for a named Recipient. For each attempted read, pass the exact attempted file or excerpt, the purpose, the Package hash and the Package revision to the screening-owned Gate, and return content only when that decision allows the read. A matter-and-recipient-only check is status, not authority, and cannot grant a read.
    - Read only versions inside the consented package; stop on withdrawal, deletion or supersession. Store no recipient-side payload before the Gate. Keep every owner route owner-only, and expose no object name, signed URL or anchor id as authority.
    - Needs `screening-and-consultation` task 1 (the Gate and the membership contract).
    - _Requirements: 28.3, 28.4, 28.5, 28.6, 28.8_
    - _Old task: none (the read route that `screening-and-consultation` task 9.1 needs)_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec. Old tasks 5.6, 5.7, 5.14 and 6.4 are unticked there although most of their work exists.
- Tasks 1.1 and 1.2 are the two places where the code is behind the trust and product rules for readings, so they do not wait on an owner decision.
- Tasks 10.1 and 10.7 build the tests for RDA11 and RDA24; `roadmap` task 5.3 runs them (conflict C16). The other RDA scenarios and their status are in `design.md`, "Roadmap gates".
- Tracked-change export and file comparison stay deferred (`docs/11` section 4).
- Task 11.1 is the `private-documents` side of file and excerpt sharing. The order is one way: `screening-and-consultation` task 1 (the exact Gate and the membership contract), then task 11.1 here (the guarded read), then `screening-and-consultation` task 9.1 (the sharing workflow). It is not blocked on `screening-and-consultation` Open question 13, which chooses the implementation shape only.
- Task 5 must not be started before the owner approves a provider and its data handling (D38 item 4, D24).
## Task Dependency Graph
Tasks in a wave can start once every task in earlier waves they depend on is complete. Blocked tasks stay in the graph and still wait on their open question.
```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "1.2",
        "1.3",
        "1.4",
        "2.1",
        "2.2",
        "3.1",
        "4.1",
        "4.2",
        "5.1",
        "5.2",
        "5.3",
        "6.1",
        "6.2",
        "6.3",
        "6.4",
        "7.1",
        "8.1",
        "8.2",
        "9.1",
        "9.2",
        "9.3",
        "10.1",
        "10.3",
        "10.4",
        "10.5",
        "11.1"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "2.3",
        "3.2",
        "9.4",
        "9.5",
        "9.7",
        "9.8",
        "10.6"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "7.2",
        "9.6",
        "9.9",
        "10.2"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "10.7"
      ]
    }
  ]
}
```
