# Implementation Plan
## Overview
This list holds only work that remains. Everything the code already does (see "Current state and gaps" in `design.md`) has no task here. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
## Tasks
- [ ] 1. One current confirmed fact per key
  - [ ] 1.1 Enforce the chosen rule for duplicate keys (blocked: open question 4)
    - Apply the answer in `confirm_fact`, `add_fact` and `extraction`: supersede the old fact as a correction, refuse with 409, or allow declared repeatable keys. If a candidate supersedes a confirmed fact, call `_invalidate_dependents` in the same transaction.
    - Add a partial unique index or a check inside the matter lock, so two concurrent confirms cannot both win.
    - _Requirements: 7.9, 8.6_
    - _Old task: 4.2, 4.5_
  - [ ] 1.2 Make the shared value deterministic until 1.1 lands
    - In `mandate_service._confirmed_facts` (`app/services/mandate_service.py:147`), pick the newest confirmed fact for a key (order by `created_at`, then `version`) instead of an unordered dict. Add a test with two confirmed facts for one key.
    - _Requirements: 7.9_
    - _Old task: 4.2_
- [ ] 2. Scope change reaches every dependent
  - [ ] 2.1 Treat a corrected `jurisdiction` fact as a scope change
    - In `correct_fact` (`app/services/inquiry_service.py:384`), when `old.key == "jurisdiction"`, call `_invalidate_dependents` with `key=None` (all previews, all mandates with budget, all pending reviews) and keep `fact_id` so assessments that applied the fact are marked stale.
    - Add a test: a mandate that shares only `amount` is flagged `needs_reconsent` after the jurisdiction is corrected.
    - _Requirements: 5.9, 13.8_
    - _Old task: 2.2, 5.4_
  - [ ] 2.2 Mark assessments stale on a jurisdiction or topic change (blocked: open question 9)
    - This task owns the one `DependencyEvent` change for a scope change (decided in the roadmap's conflict C4): the new kind in `app/legal/assessment/freshness.py`, built in `update_inquiry`, with `dependents.mark_stale` called inside the same transaction. `legal-research` tasks 2.1 and 2.2 add the plan side (stale plans, the jurisdiction comparison at run and recheck) and add no second event kind. Check that the research flow retrieves sources again before it produces new guidance.
    - Add a test in `test_research_flow.py` style: change the jurisdiction, assert the assessment is `stale` and the `assessment_stale` event exists.
    - _Requirements: 6.5, 6.6_
    - _Old task: 2.2, 5.4_
  - [ ] 2.3 Name the owner of queued work that carries a corrected value
    - Today a queued job under a mandate flagged `needs_reconsent` fails at its next wake. Write a test in `test_consent_transactions.py` that a job queued before the correction fails with outcome `failed` and sends nothing. Record in `durable-runtime` that task steps and unsent actions are stopped at their wake, not at correction time.
    - _Requirements: 13.10_
    - _Old task: 4.5_
  - [ ] 2.4 Keep the jurisdiction fact and the matter field in step (blocked: open question 8)
    - When `PATCH /v1/inquiries/{id}` changes the jurisdiction, supersede any confirmed `jurisdiction` fact with a new confirmed fact, or refuse the PATCH and tell the caller to correct the fact. Decide whether an empty value may clear the jurisdiction.
    - _Requirements: 5.10, 6.3_
    - _Old task: 2.2_
- [ ] 3. Fact writes
  - [ ] 3.1 Validate the manual-fact route
    - In `AddFactRequest` (`app/api/schemas.py`), allow only `origin = "user_assertion"` (422 otherwise) and bound `key` and `value` lengths. In `add_fact`, set `controlled_key` from `extraction.is_controlled(key)` for API writes, not the default `true`.
    - Add API tests: 201 for a client fact, 422 for `peer_claim`, 404 for a foreign matter, `controlled_key` false for an unknown key.
    - _Requirements: 8.4, 8.5, 20.5, 24.3, 24.4_
    - _Old task: 4.2_
  - [ ] 3.2 Add an "add a fact" form to the app (blocked: open question 10)
    - Use `api.addFact` from the facts panel for a controlled key list and free text. Show the fact as confirmed with origin "You".
    - _Requirements: 8.7_
    - _Old task: 4.4_
  - [ ] 3.3 Keep provenance on a corrected fact
    - In `correct_fact`, copy `source_turn_id`, `source_quote` and `source_pointer` from the old row to the new one when present, or return the original provenance through `supersedes_id` in `FactView`. Keep the new origin `user_assertion`. Add a test.
    - _Requirements: 11.6_
    - _Old task: 2.2_
  - [ ] 3.4 Require the revision check on matter updates (blocked: open question 6)
    - Apply the answer: make `If-Match` required on `PATCH /v1/inquiries/{id}` (428 `if_match_required`), send the revision from the app, and add a test for 409 `stale_inquiry`. Check every caller of `update_inquiry` and `setInquiryJurisdiction` first.
    - _Requirements: 4.5_
    - _Old task: 2.2_
- [ ] 4. Extraction
  - [ ] 4.1 Unit-test the candidate filter
    - Test `conversation_checkpoint.candidates` directly: empty key, empty value, empty quote, a quote that is not in the narrative, a repeat inside one extraction, whitespace trimming.
    - _Requirements: 14.3, 14.4_
    - _Old task: 4.2_
  - [ ] 4.2 Do not propose what the matter already holds
    - In the extraction commit (`conversation_work.process`), load current facts under the matter lock and drop a proposal whose key and value equal a current candidate or confirmed fact. A rejected (superseded) fact with the same value may be proposed again; the Client can reject it again.
    - Add a test: restating a confirmed amount creates no candidate.
    - _Requirements: 14.10, 10.4_
    - _Old task: 4.2_
- [ ] 5. Matter screens
  - [ ] 5.1 Plain error text for fact refusals
    - In `App.confirmFact`, `rejectFact` and `correctFact`, map 409 `stale_fact` and 412 to short sentences ("This fact changed. The latest is shown.", "A jurisdiction is already confirmed. Correct that fact instead."). Show them in `factNotice`, not through `setError(String(e))`.
    - _Requirements: 18.11_
    - _Old task: 7.7_
  - [ ] 5.2 Show a fact's origin
    - In `FactsPanel.tsx`, add a small label per fact: "You said", "Suggested from your message", or the origin name for `inferred` and `peer_claim`. Update `factLabels.ts` and `facts-panel.test.mjs`.
    - _Requirements: 7.10, 24.5_
    - _Old task: 7.7_
  - [ ] 5.3 Let the Client state a jurisdiction when none is proposed (blocked: open question 8)
    - Add a field to `JurisdictionConfirmation` that calls `api.setInquiryJurisdiction` (or adds a user fact), validated per the answer.
    - _Requirements: 19.7_
    - _Old task: 2.4_
  - [ ] 5.4 Topic, desired outcome and language controls (blocked: open question 5 for the control, 11 for language)
    - Open question 5 is decided in part (2026-11-12): a missing topic produces no category and is unclassified. An empty category blocks every substantive automatic release; substantive and unknown-boundary output routes to exact review. Category absence does not itself validate anything. A separately and conclusively validated non-substantive service-information request and exact output may use the exception implemented by `professional-agent-runtime` tasks 14.3 and 16.1.
    - Still open: whether the Personal_Agent proposes the topic for the Client to confirm, or the Client selects it in the matter header. Apply that answer, and the answer to Open question 11 for language.
    - Name the matter by the topic in the sidebar once set.
    - _Requirements: 17.7, 17.8_
    - _Old task: 2.4_
- [ ] 6. Matter summary (blocked: open question 7)
  - [ ] 6.1 Build the summary or remove it
    - Apply the answer. If built: generate from current confirmed facts, store each statement with its fact ids, regenerate when `stale`, never show while stale. If removed: delete `MatterSummary`, step 4 of `_invalidate_dependents` and the export, with a migration.
    - _Requirements: 16.3, 16.4, 16.5_
    - _Old task: 4.5_
- [ ] 7. Matter status (blocked: open question 12)
  - [ ] 7.1 Define the matter states or drop the field
    - Apply the answer. `Inquiry.status` is `draft` for every matter today.
    - _Requirements: 3.1_
    - _Old task: 2.2_
- [ ] 8. Long-term memory (retained P0 scope; the open questions choose implementation shape only)
  - [ ] 8.1 Memory item contract and partitions
    - All five memory classes are P0; facts-only is not an option. Open question 1 chooses only whether Fact rows are adapted into the common Memory-item contract or projected into it, and the build sequence.
    - Add the memory class, sensitivity, retention state, applicable date and the lifecycle states (`candidate`, `confirmed`, `superseded`, `disputed`, `expired`, `deleted`). Keep matter facts as the matter class. Put the trusted write path in `app/memory/`. Add the model, migration and a read-only inspection service.
    - Bind every source-class item to a source identity, source version, provenance event, currentness state, rights state and dependency links (the nearest existing records are the `evidence_snapshots` rows of `legal-research`). Source memory never substitutes for a current legal-source check.
    - _Requirements: 20.1, 20.2, 20.3, 20.4, 20.5_
    - _Old task: 4.1_
  - [ ] 8.2 Permission-filtered retrieval
    - Build context assembly: principal, matter, task, counterpart, purpose, permitted classes. Cross-session retrieval is P0: fuse pgvector cosine, keyword (BM25) and entity matching for the P0 memory classes. Open question 2 chooses only the exact indexing and rollout sequence. Check permission before the search and before serving.
    - _Requirements: 21.1, 21.2, 21.3, 21.4, 21.6, 21.7_
    - _Old task: 4.3_
  - [ ] 8.3 Memory inspection, correction and dispute routes
    - Add `GET /v1/my-agent/memories` (owner and matter filter) and `POST /v1/my-agent/memories/{id}/corrections` per docs/08. Add a Memory view in the app.
    - Inspection, correction and dispute are P0. Add the dispute action and the `disputed` state; Open question 13 chooses only how a dispute behaves (kept out of use and out of previews, or handled as a correction request).
    - _Requirements: 22.1, 22.2, 22.3, 22.4, 22.5, 22.6_
    - _Old task: 4.4_
  - [ ] 8.4 Forgetting
    - Forgetting is P0. Exclude the item, its embeddings and its derived summaries. Invalidate dependents as for a correction. Make an older checkpoint, a queued job and a stale summary unable to restore it. Keep a record a disclosed retention rule requires, mark it retained and say so. Show an honest completion status, including backup expiry. Expose no forgotten content in logs, URLs or errors.
    - Open question 3 chooses only the tombstone representation and the timing of value erasure; the retention and backup periods are `operations` Requirement 29 (task 13.1), which this task applies and does not write.
    - _Requirements: 23.1, 23.2, 23.3, 23.4, 23.5, 23.6, 23.7_
    - _Old task: 4.4_
  - [ ] 8.5 Peer claims and source separation in context
    - Add a write path for `peer_claim` candidates from an accepted peer reply, with attribution, and separate user assertions, peer claims, legal sources and agent suggestions in `conversation_work.context`.
    - _Requirements: 15.7, 24.1, 24.2_
    - _Old task: 4.2_
  - [ ] 8.6 Matter-level deletion and export
    - Add owner-only Matter export and deletion routes with indistinguishable 404 responses for a missing or foreign Matter. Build an immutable export package from the exact current Matter revision, current Facts with provenance and revisions, and permitted document records. Bind the package to the Matter revision, export time and package hash; if the Matter changes before finalisation, mark the package stale and never claim it represents the newer revision.
    - Implement Matter deletion on task 8.4's forgetting path in one transaction: mark the Matter, Facts and matter-class Memory items deleted or retained under the approved policy; exclude them from current views and retrieval; invalidate every Dependent; cancel queued work for the Matter; and roll back all deletion, invalidation and cancellation changes if any part fails.
    - After commit, hand document deletion and retryable active-storage cleanup to `private-documents` Requirement 23, and apply the retention, soft-delete and backup rules from `operations` Requirement 29. Report `pending` while required primary-storage deletion or reconciliation remains, then `completed` only after the transaction and required active-storage intents finish, while truthfully disclosing approved backup, soft-delete and professional-retention windows without exposing deleted content.
    - Add tests for owner-only export and deletion, indistinguishable 404s, exact-revision/package-hash export binding, export staleness after a revision change, atomic rollback on failed invalidation or queued cancellation, complete Dependent invalidation, queued-work cancellation, document/storage handoffs, truthful `pending` and `completed` states, and no resurrection through a stale checkpoint, late worker, retrieval index, embedding, derived summary or superseded Memory revision.
    - Needs: 8.4; `durable-runtime` 7.1, 7.2 and 7.3; `private-documents` 1.3, 7.1, 10.5 and 10.6; `operations` 12.1, 13.1 and 13.2.
    - _Requirements: 25.1, 25.2, 25.3, 25.4, 25.5, 25.6, 25.7, 25.8, 25.9, 25.10, 25.11, 25.12_
- [ ] 9. Tests
  - [ ] 9.1 Add API and service tests for the gaps
    - Cover: 409 `stale_fact` on confirm of a superseded fact and reject of a confirmed fact; 409 `stale_inquiry`; a mismatched jurisdiction candidate (409); `conversation_context` with `before_seq`; `GET /summary` leaves out superseded facts.
    - _Requirements: 3.3, 4.3, 5.4, 9.2, 10.3, 15.5_
    - _Old task: 2.3_
  - [ ] 9.2 Add property tests
    - Add Hypothesis tests for properties 1 to 9 in `design.md`: candidates never shared, one current version, append-only supersession, invalidation completeness, all-or-nothing under injected failure, scope change reaches all keys, ownership, quote provenance, no resurrection through context.
    - _Requirements: 6.1, 6.2, 6.4, 7.5, 7.6, 11.3, 11.4, 12.2, 13.1, 13.2, 13.3, 13.5, 13.6, 14.3, 15.3_
    - _Old task: 4.6, 5.4_
  - [ ] 9.3 Add memory safety tests
    - Test that a hostile document or peer message cannot create a confirmed fact; that a new session reopening a matter recalls only that matter's facts; that two matters of one user stay separate; that a superseded or rejected value does not return through history, a stale summary or an older checkpoint. Extend to forgetting when task 8.4 lands.
    - _Requirements: 21.5, 21.8, 24.3, 24.6_
    - _Old task: 4.6_
  - [ ] 9.4 Add frontend tests
    - Cover `openMatter`, `newChat` and `createMatter` (no matter is created until the first message), the late-result guard on matter switch, the 412 notice and reload in `correctFact`, and the error text from task 5.1.
    - _Requirements: 17.2, 17.3, 17.4, 17.5, 17.6, 18.4, 18.11_
    - _Old task: 2.3, 2.4_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task IDs (the `_Old task:` lines) refer to the retired `public-platform` spec.
- Old task 2.4 is split: the matter list and private summary are Requirements 3 and 17; sign-in entry and coverage notices belong to `identity-and-organisations` and `personal-agent`.
- Old task 3.8 (extraction checkpoint) and the "My agent" and "Active work" views of 7.7 belong to `personal-agent` and `durable-runtime`.
- Document-derived facts (`document_facts`) belong to `private-documents`. Task 1.1 must not break their confirm path.
- Tasks 8.1 to 8.5 are retained P0 scope and are not blocked: Open questions 1, 2, 3 and 13 choose implementation shape only. They feed M2 and M4 in the roadmap plan.
- Task 8.6 implements Requirement 25's owner-only exact-revision export and atomic Matter deletion. It depends on the forgetting path plus the durable cancellation/fencing, private-document deletion/retention, and operations evidence/retention tasks named on the task.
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
        "2.1",
        "2.2",
        "2.3",
        "2.4",
        "3.1",
        "3.3",
        "3.4",
        "4.1",
        "5.1",
        "5.2",
        "6.1",
        "7.1",
        "8.1",
        "9.1"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "3.2",
        "4.2",
        "5.3",
        "5.4",
        "8.2",
        "8.3",
        "8.4",
        "8.5",
        "9.4"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "9.2",
        "9.3",
        "8.6"
      ]
    }
  ]
}
```
