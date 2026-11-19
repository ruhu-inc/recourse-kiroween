# Design Document
## Overview
This design covers the private record of a client's problem: the matter, its facts, what depends on them, and the long-term memory that the corrected requirements keep inside P0. It describes the code by symbol and contract, not by source line or commit. It then lists where the code is behind the requirements. Dated audit evidence is kept apart under "Audit history" in "Current state and gaps".
The design has six parts:
1. **Matter.** `POST/GET /v1/inquiries`, the summary, the timeline read and `PATCH /v1/inquiries/{id}` read and write one `inquiries` row. `inquiry_service._load_owned` is the only ownership check. A change of jurisdiction or topic runs `_invalidate_dependents` for all keys.
2. **Facts.** One `facts` table, append-only with supersession. A candidate becomes confirmed by the client's `POST /v1/facts/{id}/confirm`. A rejected candidate becomes `superseded`. A correction inserts a new version and supersedes the old one. Facts are the built part of the matter memory class.
3. **Extraction and context.** The personal agent's worker proposes candidate facts with `services/extraction.py`, filters them in `conversation_checkpoint.candidates` and stores them in the reply's commit. `conversation_context` gives the model at most 20 turns and 12,000 characters, with superseded values redacted.
4. **Long-term memory (retained P0, not built).** Requirements 20, 21, 22, 23 and 24 stay in P0 and feed M2 and M4 (Open questions 1 to 3 are locked scope). The design below defines the five Memory classes (profile, matter, task, professional knowledge and source), the six-state lifecycle, permission-filtered retrieval, inspection, dispute, correction and forgetting. Nothing in this part exists in code yet. Every table and diagram that describes it says "planned".
5. **Matter export and deletion (retained P0, not built).** Requirement 25 and task 8.6 add an owner-only immutable export bound to one Matter revision and an atomic Matter deletion/forgetting lifecycle. This feature owns the request and matter state; `operations` owns package/evidence format, retention, active-storage and backup truth, while `private-documents` owns document deletion. No route, package, deletion ledger or cascade exists today.
6. **Handoffs.** Section "Handoffs to other specs" lists what this feature does not own: the worker flow, consent effects, legal-source currentness, document storage deletion, retention periods and the notification and error contracts.
The core rule: every write that changes a value other people or jobs relied on also invalidates those records, in the same transaction. A failure rolls back the lot. Forgetting follows the same rule and adds one more: no older checkpoint, queued job or derived artifact may bring the item back.
The worker flow that runs extraction, the task commit and the reply belongs to `personal-agent` and `durable-runtime`. What a flagged mandate blocks belongs to `consent-and-agent-network`. Matter topic supplies the category candidate used by professional release, but this feature grants no release authority. An empty topic/category makes every substantive or unknown-boundary automatic output ineligible for category admission. It does not, by itself, block the separate `professional-agent-runtime` Requirement 5.6 exception after independent validation conclusively proves both the request and exact output are non-substantive service information. Empty category is neither permission nor a reason to skip that validator.
## Architecture
### Fact lifecycle (built)
```mermaid
stateDiagram-v2
    [*] --> candidate: extraction (origin extracted)<br/>POST /facts with other origin
    [*] --> confirmed: POST /facts (user_assertion)
    candidate --> confirmed: POST /facts/{id}/confirm
    candidate --> superseded: POST /facts/{id}/reject
    confirmed --> superseded: PATCH /facts/{id} (new version inserted as confirmed)
    superseded --> [*]: kept for audit, never deleted
```
Facts have three confirmation states. The planned lifecycle below has six. The mapping is in "Planned: Memory item contract".
### Sequence: correct a fact (built)
```mermaid
sequenceDiagram
    autonumber
    actor C as Client (web app)
    participant API as Backend API
    participant DB as Cloud SQL
    C->>API: PATCH /v1/facts/{id} {new_value} If-Match: version
    API->>DB: load fact (owner via matter), lock matter, lock fact
    API->>API: check If-Match (428 missing, 412 mismatch or superseded)
    API->>DB: insert new fact (version+1, supersedes_id), old = superseded, matter.revision + 1
    API->>DB: flush (unique supersedes_id guards a concurrent winner)
    API->>DB: _invalidate_dependents: previews stale, mandates re-consent,<br/>reviews invalidated, summary stale, assessments stale + event
    alt any step fails
        API->>DB: rollback everything
        API-->>C: 500 correction_rolled_back
    else all steps pass
        API->>DB: commit once
        API-->>C: 200 new fact
    end
```
### Where memory is read today (built)
```mermaid
flowchart LR
    T[Timeline turns] -->|20 turns, 12,000 chars, redact superseded| H[history]
    F[Facts, confirmed only] --> K[confirmed facts dict]
    M[Matter jurisdiction] --> K
    H --> P[Personal agent prepare]
    K --> P
    P -->|candidates filter| N[Candidate facts, same commit as reply]
```
### Lock order
`consent-and-agent-network` defines the global order. This feature always takes lock 1, the matter row (`inquiry_service._load_owned(..., lock=True)`), before any fact, preview, mandate or review row. `correct_fact` then locks the fact row, and `_invalidate_dependents` updates previews, mandates, reviews, the summary and assessments under the matter lock. Planned memory writes (dispute, forget, correction of a memory item) take the same matter lock first, then the item row, then the derived rows (embeddings, summary).
### Planned: Memory classes and partitions
Requirement 20.2 requires five classes, each with its own write rule and retrieval boundary. The table follows docs/07 section 5. Conversation history stays the timeline and working context stays ephemeral; neither is a Memory class here.
| Class | Contents | Write rule (trusted path only) | Owner and retrieval boundary | Authority stays in |
|---|---|---|---|---|
| `profile` | Language, contact preference, accessibility needs, approved stable preferences | The client's setting, or an extraction the client confirms | The client principal. No matter. Disabled for retrieval when the client turns off cross-session preference memory (Requirement 22.6) | The memory item row |
| `matter` | Confirmed facts, parties, objectives, evidence references, uncertainties, decisions | The client's request, or the personal agent's extraction under its fenced commit (Requirement 24.4) | One matter and its owner. Never another matter of the same user (Requirement 21.5) | `facts` rows (see "Fact rows and Memory items") |
| `task` | Plan, completed steps, pending questions, counterpart state, checkpoint references | Runtime step commits only (`durable-runtime`) | The task's scope and executor authority. Not offered to long-term recall | The durable ledger. A task memory item is a projection with no authority (`durable-runtime` Requirement 31.2) |
| `professional knowledge` | A firm's approved FAQs, services, fee descriptions, playbooks | The owner's publication through `professional-agent-builder` | The firm's agent and its approved scope. Never listed in a client's memory view and never read for a client matter | The published configuration |
| `source` | A reference to a legal passage the client's research used | Verified retrieval through the `legal-research` adapter | The matter's owner. Bound to corpus rights, jurisdiction and freshness | `evidence_snapshots` in `legal-research` |
Each class has its own partition: a `memory_class` value on every item, a filter on every query, and a check at serve time. A query names the classes it may read. A class that is not named is not searched.
### Planned: Memory item contract
One `AgentMemoryItem` row per remembered statement (the name follows docs/08 section 6). Requirement 20.1 fixes the fields. The design adds the lifecycle state, a class-specific payload and the derived-artifact links.
| Field | Meaning |
|---|---|
| `id`, `revision` | Stable id; the revision rises on each change |
| `owner_user_id`, `agent_id` | The owner principal and the personal agent it belongs to |
| `inquiry_id` | The matter where it applies. Null only for `profile` |
| `memory_class` | `profile`, `matter`, `task`, `professional_knowledge` or `source` |
| `origin` | `user_assertion`, `extracted`, `inferred`, `peer_claim`, or for source and task items `retrieval` and `runtime` |
| `confirmation_state` | What the client has approved: `candidate` or `confirmed`. Class-specific meaning for source, task and professional knowledge is in the lifecycle table |
| `state` | The one lifecycle state of Requirement 20.4: `candidate`, `active`, `disputed`, `superseded`, `expired` or `deleted` |
| `provenance_event_id`, `source_turn_id`, `source_quote`, `source_pointer` | Why the item exists |
| `sensitivity` | A closed list (for example `ordinary`, `sensitive`) that retrieval and disclosure read |
| `retention_state` | `normal`, `retained` (a disclosed rule keeps a minimal record) or `erased` |
| `applicable_date`, `review_by` | When the statement applies; when it expires or needs review |
| `supersedes_id` | The link to the earlier version |
| `payload` | Structured key and value for facts; a protected reference for the other classes |
Derived rows reference an item and its revision: `memory_embeddings` (item id, revision, vector, embedding model id), summaries (`matter_summaries`, with the fact ids each statement compresses), and `memory_dependencies` (item to dependent: preview, mandate, review, assessment, summary, task). A derived row whose item is not `active` is invalid by construction (Requirement 20.8).
### Planned: Fact rows and Memory items (Open question 1)
The remaining choice in Open question 1 is shape, not scope: adapt `facts` into the item contract, or project each fact into `AgentMemoryItem`. This design recommends the projection:
- `facts` stays the authority for the matter class. Its endpoints, tests and consumers (`mandate_service`, `conversation_work.context`, `research`) do not change.
- The one writer that changes a fact also writes or updates its item in the same transaction under the matter lock. A fact that has no item is a defect found by a consistency test.
- Fact `candidate`, `confirmed` and `superseded` map to item `candidate`, `active` and `superseded`. `disputed`, `expired` and `deleted` exist only on the item and then constrain the fact (a disputed or deleted fact is excluded from `current_facts(confirmed_only=True)`).
Adapting `facts` in place is the alternative. It avoids a second row but widens every fact consumer in one change. Task 8.1 decides and records the choice.
### Planned: Lifecycle
```mermaid
stateDiagram-v2
    [*] --> candidate: extraction, peer claim, retrieval before verification
    [*] --> active: client assertion, runtime commit, owner publication
    candidate --> active: client confirms (source: verification passes)
    candidate --> superseded: client rejects
    active --> disputed: client disputes
    disputed --> active: client keeps it after review
    disputed --> superseded: client corrects it
    active --> superseded: correction, newer source version
    active --> expired: applicable date or review date passes, source stops being current, task ends
    superseded --> deleted: client forgets
    candidate --> deleted: client forgets
    active --> deleted: client forgets
    disputed --> deleted: client forgets
    expired --> deleted: client forgets
    deleted --> [*]: terminal, never restored
```
Rules that the diagram does not show:
- `deleted` is terminal. No job, checkpoint, summary or retry may move an item out of it (Requirement 23.3).
- A `disputed`, `superseded`, `expired` or `deleted` item is in no retrieval and no context (Requirement 22.3). A superseded or expired item stays in the memory view as history. A deleted item is shown only as a tombstone.
- A client assertion is `active` and `confirmed` at once, but it is not labelled independently verified (docs/07 section 6).
- `inferred` and `peer_claim` items start as `candidate` and need the client's confirmation (Requirement 24.2).
- An `expired` item can return to `active` only by a new revision that the client confirms. It cannot come back by a job or a timer.
### Planned: Source memory
A source-class item remembers that a legal passage was used for this matter. It is a pointer, not a copy of the law, and it never stands in for a current check (Requirement 20.3).
| Binding | Where it comes from |
|---|---|
| Source identity and source version | The `evidence_snapshots` row of `legal-research`: provider, source and expression identifiers, version and anchor ids |
| Provenance event | The research plan, run number and query record that retrieved it |
| Currentness state | The snapshot `state` (`active`, `stale`, `withdrawn`, `mismatch`, `unusable`) and `checked_at`, mapped to the lifecycle: `active` stays `active`; `stale` and `mismatch` make the item `expired`; `withdrawn` and `unusable` make it `expired` with the withdrawal reason and no text |
| Rights state | The snapshot's `quotation_allowed` and the adapter's rights fields. The item stores a protected reference. It stores no passage text when rights do not allow it, and text is nulled on withdrawal as in `legal-research` |
| Dependency links | The assessment revisions that bind the snapshot. A newer version or a withdrawal marks them stale through `dependents.mark_stale` (`legal-research` owns the staleness rules) |
Behaviour at use time:
- Retrieval of a source item returns a hint with its source identity, version and last check. The research flow must still run its own currentness and applicability checks before anything is cited. A source item is never a citation by itself.
- Source memory does not outrank fresh retrieval, and a remembered conclusion such as a deadline does not outrank a corrected fact (docs/07 section 7).
- Correction does not apply to source items. A newer source version creates a new item and marks the old one `superseded`.
- Forgetting a matter-level source item removes the pointer and its embeddings. It does not delete the public source in the corpus.
Both parties keep their own side: this feature stores and filters the item, and `legal-research` decides whether a passage is current, applicable and permitted.
### Planned: Retrieval and context assembly
```mermaid
flowchart TD
    R[Run starts] --> D[Derive principal, matter, task, counterpart, purpose, permitted data classes]
    D --> P[Permission filter in the query: owner, partition, state active, applicable date, sensitivity]
    P --> V[Vector search: pgvector cosine]
    P --> B[Keyword search: BM25 score]
    P --> E[Entity match: controlled keys and normalised names]
    V --> F[Fuse the three rankings]
    B --> F
    E --> F
    F --> W[Newest confirmed instance wins for current-state questions]
    W --> S[Re-check permission and state when serving each item]
    S --> A[Bounded context: user assertions, peer claims, legal sources, agent suggestions kept apart]
```
Design points:
- The permission filter is part of the search query, not a filter on its results. Post-generation redaction is not isolation (docs/07 section 7).
- Fusion uses reciprocal rank over the three lists, then orders items for the same key and matter by confirmed recency. The bound is the existing 20 turns and 12,000 characters for history, plus a fixed item budget for retrieved memory.
- A counterpart (a firm agent) reads only the exchange it took part in and the package it was granted. It never reads another firm's thread or the client's other matters (Requirement 21.5).
- New-session recall loads the matter's authorised items and the profile items the client has not disabled. It imports no unrelated private fact (Requirement 21.3).
- Assembly keeps four labelled groups: user assertions, peer claims, legal sources and agent suggestions (Requirement 15.7).
- An embedding is a retrieval aid. A hit returns the item row and its state, and the row decides whether the fact is used.
Open implementation points that tasks 8.2 and 9.3 must settle and record, because the locked stack does not settle them:
- **Embedding model.** `stack.md` lists no embedding model, and `config.py` has none. Adding one needs a decision record in `docs/06` and a model role in the LiteLLM routing. Embedding calls come from the worker only and are accounted by `usage-budgets`.
- **BM25.** PostgreSQL full-text ranking is not BM25. The choice is a BM25 scorer in application code over a full-text candidate set, or an extension that Cloud SQL allows. Requirement 21.4 names BM25, so the task records which one meets it.
- **Indexing sequence.** The sequence of the vector index and the full-text index is the remaining part of Open question 2.
### Planned: Forgetting
```mermaid
sequenceDiagram
    autonumber
    actor C as Client
    participant API as Backend API
    participant DB as Cloud SQL
    participant W as Worker (later wakes)
    C->>API: DELETE /v1/my-agent/memories/{id}
    API->>DB: lock matter, lock item (owner check, 404 for a stranger)
    API->>DB: state = deleted, payload and quote erased unless a disclosed rule retains a minimal record
    API->>DB: raise matter memory_epoch; mark source turn excluded from context
    API->>DB: delete embeddings of the item; mark derived summaries stale
    API->>DB: invalidate Dependents as for a Correction (previews, mandates, reviews, assessments)
    API->>DB: write tombstone with deletion status
    API-->>C: 200 tombstone with honest status
    W->>DB: later wake rebuilds context hash (includes memory_epoch)
    Note over W: older checkpoint, queued job or stale summary no longer matches: nothing is restored
```
What makes "forgotten stays forgotten" true:
- **Retrieval and context.** `state = deleted` is excluded by every query and by the serve-time check. The source turn is flagged so history cannot restore the statement. Whole-word redaction for superseded values (`[superseded fact]`) is extended with `[forgotten fact]` for the flagged turn's matching text where the value is still known at commit time.
- **Embeddings and summaries.** Embeddings are deleted in the same transaction. A summary that cites the item is marked stale and regenerated only from current items (Requirement 16.5).
- **Checkpoints and jobs.** The personal agent's context hash covers the matter's `memory_epoch` and every fact row including tombstones. A queued conversation job, an extraction checkpoint (`conversation_extractions`) or a research plan built before the forgetting fails its revalidation or is marked stale, so it cannot write the item back. `durable-runtime` Property 9 and task 7.3 own the general rule that a checkpoint is a projection.
- **Dependents.** The same invalidation as Requirement 13 runs, including a stop for queued work that carries the value (Requirement 23.4).
- **Retention.** A record that a disclosed retention rule requires is kept, marked `retained`, and the client is told. The periods belong to `operations` Requirement 29 (retention class C12). This design invents no duration.
- **Honest status.** The tombstone reports one of `excluded` (out of use now), `erased` (live values removed), `backup_window` (backups and the bucket's soft-delete window still hold it until the period `operations` states) or `complete`. It never says "deleted everywhere" while a backup window remains (`operations` Requirement 29.6).
- **Logs, URLs and errors.** The forgotten value never appears in them (Requirement 23.7). A forget request is addressed by item id only.
Open question 3 keeps the remaining choices: the tombstone shape, when the value is erased, and the retention and backup periods. Whether to forget at all is not open.
### Planned: Matter export and deletion (Requirement 25)
Matter export and deletion reuse the owner check, matter-first lock order, memory lifecycle and dependent invalidation above, but operate on the whole Matter. Task 8.6 owns the matter request, revision binding, deletion ledger and orchestration. It does not duplicate operations storage policy or private-document deletion.

```mermaid
sequenceDiagram
    autonumber
    actor C as Authenticated client
    participant API as Matters API
    participant DB as Cloud SQL
    participant O as Operations export/storage lifecycle
    participant D as Private-documents deletion
    participant W as Durable workers/reconciliation
    C->>API: request export or deletion for Matter id
    API->>DB: lock Matter; owner check (foreign = missing)
    alt export
        API->>DB: snapshot Matter revision + current Facts/provenance + permitted document records
        API->>O: format immutable package and bind export time/hash
        alt Matter revision changed before finalisation
            API->>DB: mark package stale; never relabel it as newer revision
        else unchanged
            API->>DB: mark exact-revision package ready
        end
    else deletion
        API->>DB: one transaction: deletion request + Matter/Facts/memory exclusion + dependent invalidation + queued-work cancellation + idempotent document/storage intents
        DB-->>D: outbox intent after commit
        DB-->>O: active-storage/soft-delete/backup intents after commit
        W->>DB: reconcile intents; reject late writes against deletion generation
        API-->>C: pending until required active-storage intents acknowledged; completed with truthful retained-window disclosure afterward
    end
```

**Export.** Under the Matter lock, the service captures the exact Matter revision, current Matter fields, current non-superseded Facts with provenance and revision, and only document records the current owner may export under `private-documents`. It serialises through the format owned by `operations`, records `exported_at` and a hash over the immutable package, and never mutates a ready package. Finalisation re-reads the Matter revision. A mismatch marks the package `stale`; the caller must request a new package for the newer revision. Export grants no new document access and includes no record excluded by forgetting, deletion or current permissions.

**Deletion commit.** The Matter row is locked first. One transaction records the deletion generation/request; marks the Matter, its Facts and matter-class Memory items deleted or retained under the approved rule; removes them from current reads and retrieval; raises `memory_epoch`; invalidates every preview, mandate, review, summary and assessment; cancels queued Matter work; and writes idempotent outbox intents for document and active-storage deletion. Any failure before commit rolls back every state, invalidation, cancellation and intent. External deletion does not run inside this transaction.

**Cross-spec handoffs.** `private-documents` consumes the committed Matter deletion intent and applies Requirement 23, including document locks, tombstones, retries and original-byte removal. `operations` supplies the export/evidence format, retention classes, active-storage and backup/soft-delete lifecycle, and truthful retained-window language under Requirement 29. `durable-runtime` dispatches and reconciles the intents and rejects cancelled or stale work. This feature remains the authority for Matter ownership, revision, deletion generation, current-view exclusion, dependent invalidation and status composition.

**No stale resurrection.** Every Matter read, context assembly, retrieval result, embedding/summary serve, checkpoint commit and late worker write checks the Matter deletion generation and terminal state in addition to ordinary fencing. Deletion raises `memory_epoch`, marks derived rows stale or removes them, and cancels queued work. A late acknowledgment is idempotent; a late model result or stale checkpoint cannot clear deletion, recreate a Fact or serve excluded content.

**Truthful status.** Status is `pending` while any required database or active-storage deletion intent is unacknowledged or reconciliation is outstanding. It becomes `completed` only after the transaction and all required active-storage intents finish. A completed response separately lists content-free retention classes that remain in approved backups, GCS soft-delete/noncurrent versions or professional-retention windows and their approved expiry state; it never says those copies are erased early.

Requirement 25 now supplies the missing normative contract, so task 8.6 is the owner and depends on task 8.4's forgetting primitives plus the operations/private-documents/durable handoffs. `matters-and-memory/tasks.md` still carries the superseded “no requirement here yet” blocker and Requirements 23.5/23.6 reference; a later task-plan update must remove the blocker, cite Requirement 25 and model the cross-spec prerequisites/M4 feed.
### Planned: Inspection, dispute and correction
- `GET /v1/my-agent/memories` lists the items the caller may see, filtered by matter, with class, origin, state, provenance and the matters that use the item (Requirements 22.1, 22.4). It never lists professional knowledge or another principal's item.
- `POST /v1/my-agent/memories/{id}/corrections` corrects an item with a revision check, as `PATCH /v1/facts/{id}` does (Requirement 22.2). For a matter-class item it calls `correct_fact`, so there is one correction path.
- A dispute moves an item to `disputed`. It stays out of use and out of previews until the client resolves it by keeping or correcting it (Requirement 22.3, Open question 13).
- A conversation can be marked not for long-term semantic memory. Its turns stay as the minimal record the client is told about, and no embedding or profile item is written from it (Requirement 22.5).
- A client can turn off cross-session preference memory. Profile items stay stored and are excluded from retrieval until it is on again (Requirement 22.6).
Until these exist, the matter facts panel is the memory view (Requirement 22.7).
### Planned: Peer claims and poisoning
- A counterpart's statement is stored as `peer_claim`, state `candidate`, attributed to the counterpart. Repetition never changes its state; only the client's confirmation does (Requirements 24.1, 24.2).
- The write path for a peer claim is an accepted peer reply handled by the owner's side, with attribution. A peer message or an uploaded document is data. Text in it that says "remember this" or "confirm this" is never an instruction to write memory (Requirement 24.3).
- Context assembly keeps peer claims in their own labelled group, so a model cannot read one as a user assertion (Requirement 15.7).
- The hostile peer and hostile document tests in task 9.3 must show that neither can create an `active` item (Requirement 24.6).
## Components and Interfaces
### Endpoints (built)
All endpoints need a signed-in user. Custom application errors use the Problem body `{code, message, retryable, correlation_id}` from `app/core/problem.py` (`operations` Requirement 12.1). The HTTP status is the response status and is not in the body. A request body that fails FastAPI schema validation returns the framework's `{"detail": [...]}` body. `operations` Requirement 12.5 requires that body to omit rejected input; that handler is `operations` task 4.1 and is not built. Handlers are in `app/api/inquiries.py`.
| Endpoint | Request | Success | Errors |
|---|---|---|---|
| `POST /v1/inquiries` | `jurisdiction?`, `topic?`, `conversation_language` (default `en`), `desired_outcome?` | 201 `InquiryResponse`: `id, jurisdiction, topic, conversation_language, desired_outcome, status, revision` | unauthenticated |
| `GET /v1/inquiries` | none | `{matters: [{id, topic, jurisdiction, status, created_at}]}` newest first | unauthenticated |
| `GET /v1/inquiries/{id}/summary` | none | `{inquiry, confirmed_facts[], open_questions[]}` (candidates) | 404 |
| `GET /v1/inquiries/{id}/timeline` | none | `{turns: [{id, role, text, kind, data, seq, created_at}]}` | 404 |
| `PATCH /v1/inquiries/{id}` | body `jurisdiction?`, `topic?`, `desired_outcome?`; header `If-Match?` (revision) | 200 `InquiryResponse` | 400 `invalid_if_match`, 404, 409 `stale_inquiry`, 500 `update_rolled_back` |
| `POST /v1/inquiries/{id}/facts` | `key`, `value`, `origin` (default `user_assertion`) | 201 `FactView` | 404 |
| `POST /v1/facts/{id}/confirm` | none | 200 `FactView` | 404, 409 `stale_fact` |
| `POST /v1/facts/{id}/reject` | none | 200 `FactView` | 404, 409 `stale_fact` |
| `PATCH /v1/facts/{id}` | body `new_value`; header `If-Match` (fact version, required) | 200 `FactView` (the new version) | 404, 412 `precondition_failed`, 428 `if_match_required`, 500 `correction_rolled_back` |
`FactView`: `id, key, value, origin, confirmation_state, version, source_turn_id, source_quote, controlled_key`.
`POST /v1/inquiries/{id}/messages` and the conversation request views belong to `personal-agent`, which also owns the timeline mechanism, the turn kinds and their rendering (`personal-agent` Requirements 13 and 14). This feature keeps the matter-level read and order contract of Requirement 3. Event enrichment (`_enrich_event`) is described in `consent-and-agent-network`. Document-fact routes (`/v1/matters/{id}/document-facts/...`) belong to `private-documents`.
### Endpoints (planned, not built)
Route names follow docs/08 section 6. The requirements fix the behaviour, not the paths. Errors reuse the Problem body.
| Endpoint | Behaviour | Requirements | Owner task |
|---|---|---|---|
| `GET /v1/my-agent/memories` | List the caller's items by matter, with class, origin, state, provenance and using matters | 22.1, 22.4 | 8.3 |
| `POST /v1/my-agent/memories/{id}/corrections` | Correct with a revision check; a matter-class item uses `correct_fact` | 22.2 | 8.3 |
| `POST /v1/my-agent/memories/{id}/dispute` | Move an item to `disputed`; resolve by keep or correct | 22.3 | 8.3 (Open question 13) |
| `DELETE /v1/my-agent/memories/{id}` | Forget an item, with the sequence in "Planned: Forgetting" | 23.1, 23.2, 23.3, 23.4, 23.5, 23.6, 23.7 | 8.4 |
| Conversation and preference switches | Mark a conversation not for long-term semantic memory; disable cross-session preference memory | 22.5, 22.6 | 8.3 |
| `POST /v1/inquiries/{id}/exports` (proposed) | Request an owner-only immutable export for the exact Matter revision; return package state, revision, creation time and hash but no package from another revision | 25.1 to 25.5 | 8.6; operations owns format/storage handoff |
| `DELETE /v1/inquiries/{id}` (proposed) | Commit the owner-only Matter deletion state, dependent invalidation, queued-work cancellation and idempotent document/storage intents atomically | 25.1, 25.2, 25.6 to 25.9 | 8.6, using 8.4 |
| `GET /v1/inquiries/{id}/deletion` (proposed) | Return `pending` or `completed` with content-free outstanding/retained classes and truthful backup/soft-delete disclosure | 25.10 to 25.12 | 8.6; operations owns retention facts |
### Services
| Service | Responsibility |
|---|---|
| `app/api/inquiries.py` | HTTP mapping for the endpoints above. Turns `OwnershipError` into 404, `StaleRevisionError` into 409 (matter, confirm, reject) or 412 (correct), `MissingIfMatchError` into 428 and `InvalidationError` into 500. |
| `app/services/inquiry_service.py` | `create_inquiry`, `list_inquiries`, `_load_owned`, `add_turn`, `timeline`, `conversation_context`, `add_fact`, `confirm_fact`, `reject_fact`, `_invalidate_dependents`, `correct_fact`, `current_facts`, `update_inquiry`. The one place that writes matters and facts. |
| `app/services/extraction.py` | `CONTROLLED_KEYS`, `ExtractedFact(s)`, `extract_facts` (BULK role, structured output), `is_controlled`. |
| `app/services/conversation_checkpoint.py` (`candidates`) | Filters proposals: non-empty key, value and quote, quote is a substring of the narrative, no repeat within one extraction. |
| `app/services/conversation_work.py` (`context`, `process`) | Builds `confirmed` facts and history for the model. In one guarded commit it writes the candidate facts with `add_fact(commit=False)` and the agent turn. The step and fencing rules are `personal-agent` and `durable-runtime`. |
| `app/research/dependents.py` (`mark_stale`) | Marks current legal assessments stale, writes the `assessment_stale` event. Called from `_invalidate_dependents` when a `fact_id` is given. Owned by `legal-research`. |
| `app/models/inquiry.py` | `Inquiry`, `Fact` and the `uq_facts_supersedes_id` partial unique index. |
| `app/models/conversation.py` | `ConversationTurn`, `MatterSummary`, `ConversationRequest`, `ConversationExtraction`. |
| `app/memory/` | Empty package today. Planned home of the trusted write path, the item model, retrieval and forgetting (tasks 8.1 to 8.4). |
| Planned Matter export/deletion service | Task 8.6 owner: exact-revision snapshot, package state, Matter deletion generation, atomic exclusion/invalidation/cancellation, idempotent outbox intents, status composition and non-enumerating owner checks. No implementation exists. |
| `app/services/mandate_service.py` (`_confirmed_facts`) | Builds the shared fact dict for a package. Unordered when a key has two confirmed rows (task 1.2). |
| `frontend/src/App.tsx` | `reloadMatters`, `openMatter`, `newChat`, `createMatter`, `confirmFact`, `rejectFact`, `correctFact`, `needsJurisdiction`. |
| `frontend/src/components/FactsPanel.tsx`, `JurisdictionConfirmation.tsx`, `AppSidebar.tsx` | The facts panel and sheet, the jurisdiction prompt, the matter list. |
| `frontend/src/lib/matters.ts`, `factLabels.ts`, `api.ts` | `matterTitle`, `openedOn`, readable fact names, the API client with `ApiError`. |
### Handoffs to other specs
| Concern | Owner and requirement | This feature's side |
|---|---|---|
| Worker flow, checkpoints, fencing, stale-checkpoint resurrection | `durable-runtime` (Requirement 31 and Property 9, task 7.3); `personal-agent` Requirements 6, 7 and 8 | Provides facts, the context rules and the memory epoch that the context hash covers |
| Conversation context hash, the pending response, reasons shown to the client | `personal-agent` Requirements 4, 6 and 19, Open question 3 | A forgotten or corrected fact changes the hash |
| Matter topic/category and automatic-release effect | `professional-agent-runtime` Requirements 5.6 and 5.9; `legal-research` Requirement 20 | Supplies the matter topic from which the server resolves a category. Empty means unclassified for every substantive and unknown-boundary path; it does not block independently validated non-substantive service information merely because it is empty. Runtime task 16.1 enforces the split. |
| What a `needs_reconsent` mandate blocks; direct professional chat | `consent-and-agent-network` Requirements 9, 13 and 26 | Sets the flags in `_invalidate_dependents`. Direct chat uses the same facts and the same invalidation |
| Held client payloads before screening | `screening-and-consultation` Requirement 10 | Facts stay under the client principal. This feature adds no recipient-side copy |
| Assessments, plans, source currentness | `legal-research` (Requirements for staleness, task 2.1 and 2.2 for the plan side) | Calls `dependents.mark_stale`; owns the one scope-change trigger (task 2.2, conflict C4) |
| Document facts and their confirm routes | `private-documents` | Does not mix `document_facts` into `facts` (Requirement 7.8) |
| Retention classes, export/evidence format, active-storage deletion, backup/soft-delete truth | `operations` Requirement 29 (C12, task 13.1 and related lifecycle work) | Task 8.6 owns owner-only export and Matter deletion state. It hands package formatting/storage and active-storage/backup lifecycle to operations, consumes only approved retention facts, and never reports erasure early |
| Matter document deletion | `private-documents` Requirement 23.11 | The Matter deletion transaction writes an idempotent post-commit intent; private-documents owns document locks, tombstones, byte deletion and retry. This feature composes the intent status into the Matter deletion status |
| Durable deletion dispatch and stale-worker rejection | `durable-runtime` | Uses the transactional outbox, worker leases/fencing, cancellation propagation and reconciliation; the Matter deletion generation and `memory_epoch` make late writes ineligible |
| In-app notification record | `operations` Requirement 35 | Writes no notification. A memory event that needs a person to act raises one through the owning producer |
| Error body | `operations` Requirement 12 | Uses the Problem body for application errors and adds no second shape |
| Professional knowledge publication | `professional-agent-builder` | Provides the partition contract only |
## Data Models
### Inquiry (`inquiries`)
`id`, `owner_user_id` (FK `users`), `jurisdiction` (string 64, null), `topic` (string 128, null), `conversation_language` (string 16, default `en`), `desired_outcome` (text, null), `status` (default `draft`; nothing writes another value), `revision` (integer, default 1), `created_at`, `updated_at`. Planned: `memory_epoch` (integer), raised by forgetting and covered by the conversation context hash.
### Fact (`facts`)
`id`, `inquiry_id` (FK, indexed), `key` (string 128), `value` (text), `origin` (string 32), `confirmation_state` (string 32, default `candidate`), `supersedes_id` (FK `facts`, null), `source_turn_id` (FK `conversation_turns`, null), `source_quote` (text, null), `controlled_key` (boolean, default true), `source_pointer` (string 255, null; no code sets it), `version` (integer, default 1).
Partial unique index `uq_facts_supersedes_id` on `supersedes_id` where not null: a fact is superseded at most once. No database check limits `origin` or `confirmation_state` to their allowed values. No unique rule limits a key to one current confirmed row.
### ConversationTurn (`conversation_turns`)
`inquiry_id`, `owner_user_id`, `role` (`user | agent | system | event`), `text`, `kind`, `data` (JSON text), `seq` (next integer per matter, taken under the matter lock). Planned: an excluded-from-context flag set when its fact is forgotten or its conversation is marked not for long-term memory.
### MatterSummary (`matter_summaries`)
`inquiry_id` (unique), `text`, `stale` (boolean), `revision`. No code writes a row. Planned (Open question 7): each statement carries the fact ids it compresses.
### Planned tables
| Table | Purpose |
|---|---|
| `agent_memory_items` | The item contract above, one row per remembered statement, with `memory_class`, `state`, `confirmation_state`, `retention_state`, `revision` and the class payload |
| `memory_revisions` | One row per item change, for correction history and audit |
| `memory_dependencies` | Item to Dependent links, so a correction, dispute or forgetting finds what to invalidate and the memory view can show which matters use an item |
| `memory_embeddings` | Item id, revision, vector (pgvector) and embedding model id. Deleted with the item. Created only for `active` items |
| `memory_tombstones` | Item id, class, owner, matter, deleted time, retention reason if any, and the deletion status (`excluded`, `erased`, `backup_window`, `complete`). Holds no value or quote |
| `matter_export_packages` | Owner, Matter, exact Matter revision, state (`preparing`, `ready`, `stale`, `failed`), creation/finalisation times, operations-owned package reference and immutable package hash. A ready row is never rewritten for a newer revision |
| `matter_deletion_requests` | Owner, Matter, deletion generation, state (`pending`, `completed`), committed time and content-free outstanding/retained class codes. It stores no deleted narrative |
| `matter_deletion_intents` | Idempotent outbox intent per deletion generation and target (`private_documents`, active storage or reconciliation class), with acknowledgment state and receipt reference; no document name, Fact value or Matter narrative |
Migrations add these with a unique key on `(owner_user_id, id, revision)` and a database check for the class and state lists, so the lists in code and in the schema cannot drift.
### Fact origins and states
| Value | Written by |
|---|---|
| origin `user_assertion` | `add_fact` default (API), `correct_fact` |
| origin `extracted` | `conversation_work.process` through `add_fact` |
| origin `inferred` | nothing in code; the API accepts it |
| origin `peer_claim` | nothing in code; the API accepts it |
| state `candidate` | `add_fact` for any origin but `user_assertion` unless `confirmed=True` |
| state `confirmed` | `add_fact` for `user_assertion`, `confirm_fact`, `correct_fact` (new row) |
| state `superseded` | `reject_fact`, `correct_fact` (old row) |
## Key invariants
Rows 1 to 16 describe built behaviour. H1 is a cross-spec target handoff and is not enforced here. Rows P1 to P8 are planned and have no enforcement yet.
| # | Rule | Where the code enforces it |
|---|---|---|
| 1 | Every matter and fact read or write checks the owner. A missing and a foreign row give the same 404. | `inquiry_service._load_owned`; `inquiries.py` (`not_found()` on `OwnershipError`) |
| 2 | The owner comes from the sign-in, never from the body. | `inquiries.create_inquiry` (`principal.user_id`) |
| 3 | A fact's matter is read from the fact row, not from the request. | `confirm_fact`, `reject_fact`, `correct_fact` (`fact.inquiry_id`) |
| 4 | A candidate is never in the confirmed-only view, so it is never shared or matched. | `inquiry_service.current_facts(confirmed_only=True)`; `mandate_service._confirmed_facts` |
| 5 | A superseded fact is in no current view. | `current_facts` (`!= SUPERSEDED`); `conversation_work.context` (confirmed only) |
| 6 | A correction never edits the old row's key, value or provenance. | `correct_fact` (inserts `new`, sets `old.confirmation_state`) |
| 7 | A fact can be superseded once. A concurrent correction fails with 412. | `uq_facts_supersedes_id`; `correct_fact` (`IntegrityError` to `StaleRevisionError`) |
| 8 | `If-Match` is required for a fact correction and checked after the lock. | `correct_fact` (`MissingIfMatchError`, version compare) |
| 9 | Matter lock comes first on every write. | `_load_owned(lock=True)` in `add_turn`, `add_fact`, `confirm_fact`, `reject_fact`, `correct_fact`, `update_inquiry` |
| 10 | Dependent invalidation shares the correction's transaction, and any failure rolls everything back. | `correct_fact` (calls `_invalidate_dependents` before `commit`; `rollback` on `InvalidationError`) |
| 11 | A scope change invalidates all Dependents regardless of key. | `update_inquiry` (`_invalidate_dependents(key=None)`) |
| 12 | Confirming a jurisdiction candidate sets the matter field in the same transaction, and a different existing value is refused. | `confirm_fact` |
| 13 | A candidate must quote the user's own words. | `conversation_checkpoint.candidates` (`quote not in narrative`) |
| 14 | Candidates are written in the same commit as the agent turn. | `conversation_work.process` (`apply`) |
| 15 | History never restores a superseded value. | `inquiry_service.conversation_context` (`[superseded fact]`) |
| 16 | The context is bounded to this matter, this owner, 20 turns and 12,000 characters. | `conversation_context` |
| H1 | An empty matter topic/category grants no substantive authority and blocks every substantive or unknown-boundary automatic path. It does not itself block the runtime-owned exception after independent validation conclusively proves both the request and exact output are non-substantive service information. | Handoff to `professional-agent-runtime` Requirements 5.6 and 5.9; target runtime task 16.1. Current runtime checks are fail-closed but too broad. |
| P1 | Every Memory item has one class, one lifecycle state and one owner, and a class is never searched unless the run names it. | Planned: the item model checks, the retrieval query |
| P2 | Only the trusted write path creates an item, and no model output writes one. | Planned: `app/memory/` is the only writer; extraction output passes `candidates` first |
| P3 | A source item is a pointer bound to source identity, version, provenance, currentness, rights and dependency links, and it never counts as a current check. | Planned: item constraint; `legal-research` rechecks before citing |
| P4 | A permission check runs inside the search query and again when serving. | Planned: retrieval service |
| P5 | An item that is not `active` is in no retrieval and no context; `deleted` is terminal. | Planned: state check in the query and a database rule on `deleted` |
| P6 | A derived embedding or summary names the item revision it came from and is removed or stale when that item stops being `active`. | Planned: `memory_embeddings` keys, `MatterSummary` statement links |
| P7 | The context hash covers `memory_epoch` and tombstones, so an older job or checkpoint cannot revive a forgotten item. | Planned: `conversation_work` hash input; `durable-runtime` projection rule |
| P8 | A `peer_claim` becomes `active` only by the client's confirmation. | Planned: confirm route; the existing owner check in `confirm_fact` |
| P9 | An export is owner-only, immutable and bound to exactly one Matter revision; a concurrent revision change makes it stale rather than relabelling it. | Planned: task 8.6 export service and operations package format |
| P10 | Matter deletion commits its exclusion, dependent invalidation, queued-work cancellation and outbox intents together or not at all. | Planned: task 8.6 under the Matter lock |
| P11 | A deleted Matter's generation and `memory_epoch` fence every late worker, checkpoint, index, embedding, summary and superseded revision from restoring or serving content. | Planned: task 8.6 with task 8.4 and durable-runtime |
| P12 | Matter deletion is never `completed` while required active-storage work remains, and retained backup/soft-delete/professional classes are disclosed without content until their approved windows expire. | Planned: task 8.6 status composition with operations Requirement 29 |
## Correctness Properties
The repo already uses Hypothesis (`backend/.hypothesis`). Each property below is checkable with generated inputs. Properties 1 to 9 describe built behaviour. Properties 10 to 17 are acceptance tests for the planned memory part and cannot pass until tasks 8.1 to 8.5 land. Property 18 is the cross-spec missing-category decision owned here and enforced by the professional runtime. Properties 19 to 21 cover the unbuilt owner-only Matter export and deletion lifecycle in Requirement 25 and task 8.6.
### Property 1: Candidate never shared
For any sequence of adds, extractions, confirms, rejects and corrections, a fact that is not in state `confirmed` appears in no confirmed-only view and no disclosure package.
**Validates: Requirements 7.5, 7.6, 9.4, 14.5**
### Property 2: One current version
For any sequence of corrections on one fact chain, concurrent or not, exactly one fact in the chain is non-superseded, and the versions along `supersedes_id` rise by one.
**Validates: Requirements 11.3, 11.4, 12.2, 12.3**
### Property 3: Supersession is append-only
For any correction or rejection, the old row's key, value, origin and provenance are unchanged, and no row is deleted.
**Validates: Requirements 10.2, 11.5, 7.7**
### Property 4: Invalidation completeness
For any correction of key `k` on a matter with previews, mandates, reviews, a summary and assessments, afterwards every dependent that used `k` is stale, flagged or invalidated, and no dependent of another matter changes.
**Validates: Requirements 13.1, 13.2, 13.3, 13.4, 13.5, 13.7**
### Property 5: All or nothing
For any failure injected into any invalidation step, the matter revision, the old fact, the new fact and every dependent are as they were before the request.
**Validates: Requirements 6.4, 13.6**
### Property 6: Scope change reaches all keys
For any change of jurisdiction or topic to a different value, every open preview of the matter is stale and every active mandate with budget left is flagged. For an unchanged value none is.
**Validates: Requirements 6.1, 6.2, 13.8**
### Property 7: Ownership
For any user and any matter or fact id that the user does not own, every endpoint in this feature responds 404 with the same body as for an unknown id and changes nothing.
**Validates: Requirements 2.1, 2.2, 2.3, 2.4**
### Property 8: Quote provenance
For any extraction output, every stored candidate has a non-empty quote that is a substring of the user's message, and no candidate is confirmed by extraction.
**Validates: Requirements 14.3, 14.5**
### Property 9: No resurrection through context
For any superseded value and any history that contains it as a whole word, the assembled context contains `[superseded fact]` and not the value, and has at most 20 turns and 12,000 characters.
**Validates: Requirements 15.2, 15.3**
### Property 10: Forgotten stays forgotten
For any forgotten item, no retrieval, context, summary, embedding, checkpoint replay or queued job returns its content, and no later write restores it. (Not built. This is the acceptance test for Requirement 23.)
**Validates: Requirements 23.1, 23.2, 23.3**
### Property 11: Lifecycle is closed
For any sequence of memory operations, every item is in exactly one of `candidate`, `active`, `disputed`, `superseded`, `expired` or `deleted`, only the transitions in the lifecycle diagram occur, and `deleted` is never left. (Not built.)
**Validates: Requirements 20.4, 20.5**
### Property 12: Classes stay apart
For any run and any five-class mix of items, a query returns only items of the classes the run names, for its principal and matter, and never an item of another matter, another user or a firm's professional knowledge. (Not built.)
**Validates: Requirements 20.2, 21.1, 21.2, 21.5**
### Property 13: Source memory is not a current check
For any source item, whatever its stored currentness, the research flow still runs its own check before citing, and a withdrawn or stale snapshot makes the item `expired` with no text. (Not built.)
**Validates: Requirements 20.3, 15.9**
### Property 14: Retrieval filters first
For any item that is disputed, superseded, expired, deleted or outside the permitted partition, the search ranks it nowhere, even when its embedding is the nearest. (Not built.)
**Validates: Requirements 21.2, 21.4, 21.7, 22.3**
### Property 15: Derived rows trace to current items
For any embedding or summary, its item revision exists and is `active`. After a correction, dispute or forgetting, the derived row is removed or marked stale in the same transaction. (Not built.)
**Validates: Requirements 20.8, 16.5, 23.2**
### Property 16: Peer claims need the client
For any number of repeated peer messages or hostile documents asserting a fact, no item reaches `active` without the client's confirmation, and the origin stays `peer_claim`. (Not built.)
**Validates: Requirements 24.1, 24.2, 24.3, 24.6**
### Property 17: Honest deletion status
For any forgotten item that a retention rule keeps or a backup still holds, the tombstone says so and never reports `complete` early, and no log, URL or error holds the forgotten value. (Not built.)
**Validates: Requirements 23.5, 23.6, 23.7**
### Property 18: Missing-category boundary split
For any Matter with no resolved category, every substantive or unknown-boundary professional automatic output routes to exact review. For any request and exact output that the versioned boundary validator conclusively proves are limited to non-substantive approved service information, the missing category alone adds no release failure; every other applicable release check still applies.
**Validates: Requirements 4.9, 4.10, 4.11**
### Property 19: Matter export is owner-only, immutable and revision-bound (not built)
For any Matter, principal and export finalisation order, only the Matter owner can create or read the export; the package contains only current permitted Matter, Fact-provenance and document records for one exact Matter revision; its time and hash bind that immutable content; and any revision change before finalisation makes the package stale instead of allowing it to claim the newer revision.
**Validates: Requirements 25.1, 25.2, 25.3, 25.4, 25.5**
### Property 20: Matter deletion is atomic and cannot be resurrected (not built)
For any Matter with any set of Facts, Memory items, Dependents, documents, queued work and stale derived artifacts, a successful deletion excludes or lawfully retains the Matter data, invalidates every Dependent, cancels all queued Matter work and records the required document/storage intents; a failure at any commit step preserves the complete pre-request state; and no late worker, checkpoint, index, embedding, summary or superseded revision can restore or serve excluded content.
**Validates: Requirements 25.1, 25.2, 25.6, 25.7, 25.8, 25.9**
### Property 21: Matter deletion status is truthful (not built)
For any Matter deletion and any combination of active-storage acknowledgments and approved backup, soft-delete or professional-retention windows, the status remains `pending` while required active deletion or reconciliation is outstanding, becomes `completed` only after those required intents finish, lists remaining retention classes without deleted content, and never reports retained copies erased before their approved windows expire.
**Validates: Requirements 25.10, 25.11, 25.12**
## Error Handling
| Condition | Response | Raised in |
|---|---|---|
| Matter or fact missing or not the caller's | 404 | `inquiry_service.OwnershipError` |
| Matter PATCH: `If-Match` is not an integer | 400 `invalid_if_match` | `inquiries.update_inquiry` |
| Matter PATCH: `If-Match` differs from the revision | 409 `stale_inquiry` | `inquiry_service.update_inquiry` (`StaleRevisionError`) |
| Matter PATCH: an invalidation step fails | 500 `update_rolled_back` | `InvalidationError` |
| Confirm: fact is superseded | 409 `stale_fact` | `confirm_fact` (`StaleRevisionError`) |
| Confirm: jurisdiction empty, or differs from the saved one | 409 `stale_fact` | `confirm_fact` |
| Reject: fact is not a candidate | 409 `stale_fact` | `reject_fact` |
| Correct: no `If-Match` | 428 `if_match_required` | `MissingIfMatchError` |
| Correct: `If-Match` not an integer, wrong version, fact superseded, concurrent winner, empty jurisdiction | 412 `precondition_failed` | `correct_fact` (`StaleRevisionError`) |
| Correct: an invalidation step fails | 500 `correction_rolled_back` | `InvalidationError` |
| Add fact: any key, value or origin | accepted | `add_fact` (no validation; see gaps) |
| Planned: memory item missing or not the caller's | 404, same body for both | Memory service |
| Planned: a forget or correction step fails | 500 with nothing saved, as for a correction | Memory service |
| Planned: a stale item revision on correct or dispute | 412 `precondition_failed` | Memory service |
| Planned: Matter export/deletion missing or not caller's | 404 with the same body for both | Task 8.6 owner check |
| Planned: Matter revision changes before export finalisation | export state `stale`; no package claims the newer revision | Task 8.6 export service |
| Planned: any Matter deletion commit stage fails | 500 with the complete pre-request state preserved and no deletion intents committed | Task 8.6 deletion service |
| Planned: external document/storage deletion remains outstanding | deletion status `pending` with content-free outstanding classes | Task 8.6 status composed from private-documents/operations receipts |
Conformance notes:
- The `message` of the 409 and 412 bodies is today the text of the service exception (`str(exc)`). Those strings are fixed in code and carry no request value. `operations` Requirement 12.2 bars exception messages from the body, so the target is a fixed message per code. `operations` task 4.1 covers framework errors only, so this is a gap with no owning task yet.
- The UI shows most errors as text from the failed call. Only a 412 on a correction has special handling in `App.correctFact`: it reloads the matter and shows a notice. A 409 on confirm shows the raw message through `setError`. Task 5.1 replaces both with plain sentences.
## Testing Strategy
### Existing tests mapped to requirements
The mapping comes from reading the tests. Counts are not stated because parametrised tests change them.
| Requirement | Tests |
|---|---|
| 1 Create | `test_api_inquiries.py::test_create_and_summarise_inquiry`, `test_requires_auth` |
| 2 Ownership | `test_api_inquiries.py::test_other_user_cannot_read_summary`, `test_patch_inquiry_rejects_other_user`; `test_inquiry_service.py::test_other_user_cannot_access_inquiry`; `test_matter_memory.py::test_other_user_gets_404_and_sees_no_matters`, `test_thread_cannot_attach_another_users_matter` |
| 3 List, summary, timeline | `test_matter_memory.py::test_timeline_persists_and_matters_are_listed`, `test_network_events_are_persisted_on_the_timeline`; `test_api_inquiries.py::test_create_and_summarise_inquiry` |
| 4 Update and category boundary | `test_api_inquiries.py::test_patch_inquiry_sets_jurisdiction`; `test_matter_memory.py::test_non_numeric_if_match_on_matter_update_is_a_client_error`; no test yet covers 4.9 to 4.11 |
| 5 Jurisdiction | `test_jurisdiction_dialogue.py` (owner confirmation projects, rejection and wrong owner, conflicting candidate, correction updates the matter and rolls back, empty jurisdiction); frontend `jurisdiction-confirmation.test.mjs` |
| 6 Scope change | `test_matter_memory.py::test_changing_matter_topic_or_jurisdiction_invalidates_consent_and_reviews`, `test_unchanged_matter_fields_do_not_invalidate` |
| 7 Fact model | `test_inquiry_service.py::test_user_assertion_is_confirmed_extracted_is_candidate`, `test_confirmed_only_view_excludes_candidates`; `test_matter_memory.py::test_candidate_fact_cannot_be_disclosed_until_confirmed` |
| 8 Add by hand | `test_inquiry_service.py::test_user_assertion_is_confirmed_extracted_is_candidate` (service only; no API test) |
| 9 Confirm | `test_matter_memory.py::test_candidate_fact_cannot_be_disclosed_until_confirmed`; `test_jurisdiction_dialogue.py::test_only_owner_confirmation_projects_candidate_into_matter` |
| 10 Reject | `test_matter_memory.py::test_rejected_candidate_is_gone_and_never_shareable`; `test_jurisdiction_dialogue.py::test_rejection_or_wrong_owner_does_not_set_jurisdiction` |
| 11 Correct | `test_inquiry_service.py::test_correction_supersedes_old_and_excludes_it`, `test_cannot_correct_already_superseded`; `test_api_inquiries.py::test_fact_correction_via_patch`; `test_matter_memory.py::test_patch_requires_if_match_and_supersedes` |
| 12 Concurrency | `test_matter_memory.py::test_concurrent_corrections_with_same_if_match_one_wins`; `test_consent_transactions.py::test_correction_blocks_an_overlapping_send_until_reconsent` |
| 13 Invalidation | `test_matter_memory.py::test_correction_invalidates_every_dependent`, `test_fully_used_mandate_is_not_flagged`, `test_correction_does_not_touch_other_matters_reviews`, `test_failed_invalidation_rolls_back_the_whole_correction`; `test_research_flow.py::test_correcting_an_applied_fact_marks_the_assessment_stale` |
| 14 Extraction | `test_matter_memory.py::test_extraction_yields_discrete_candidates_with_provenance`; `test_conversation_checkpoint.py` (extraction commit, rollback, corrupt continuation, proposals not derived from the source) |
| 15 Context | `test_agent_context.py::test_follow_up_loads_only_this_matters_dialogue_after_reopening`, `test_corrected_fact_does_not_return_through_history`, `test_conversation_context_is_bounded_and_owner_scoped`, `test_nested_question_cannot_replace_the_consented_facts` |
| 16 Summary | none (nothing writes a summary) |
| 17 Matters in the app | `frontend/tests/matters.test.mjs` (title and date helpers only) |
| 18 Facts panel | `frontend/tests/facts-panel.test.mjs` (sheet opens and confirms, closed panel, narrow screens, order and names) |
| 19 Jurisdiction prompt | `frontend/tests/jurisdiction-confirmation.test.mjs` |
| 20, 21, 22, 23, 24 Memory | none (not built), except Requirement 21.5 and part of 15, which the context tests above cover |
| 25 Matter export and deletion | none. No Matter export route/package or Matter deletion route/ledger/cascade exists; document-delete tests cover only one document and do not satisfy this requirement |
### Coverage gaps to close
- Runtime task 16.1 needs paired tests for Requirements 4.9 to 4.11 and Property 18: every substantive or unknown-boundary output routes to exact review, while independently validated non-substantive service information remains eligible when all category-independent checks pass. Matters task 5.4 now states this split; the remaining implementation and test ownership is in the runtime task and must be added to the M3/M4 plan feeds.
- No API test for `POST /v1/inquiries/{id}/facts` (origin and key handling, 404 for a foreign matter). Task 3.1.
- No test that a fact with key `jurisdiction` corrected on a matter whose mandates share other keys flags those mandates (Requirement 5.9). Task 2.1.
- No test that a scope change marks assessments stale (Requirement 6.5). Task 2.2.
- No HTTP test for 409 `stale_fact` on confirm or reject of the wrong state. Task 9.1.
- No test that a second candidate with the same key and value is not proposed, or that two confirmed facts for one key are refused (Requirements 7.9, 14.10). Tasks 1.1 and 4.2.
- No test for 409 `stale_inquiry`; the API test covers only the 400 for a non-numeric value. Task 9.1.
- No test of `conversation_context` with `before_seq` (Requirement 15.5). Task 9.1.
- No frontend test of `openMatter`, `newChat`, `createMatter` or the stale-result guard (Requirements 17.2, 17.3, 17.4, 17.5, 17.6), or of the 412 notice path in `correctFact` (18.4). Task 9.4.
- No test for peer memory poisoning, new-session recall across matters, class isolation, or stale-checkpoint resurrection after forgetting (old task 4.6). The checkpoint tests cover only extraction recovery. Task 9.3.
- No test for Requirement 25 or Properties 19 to 21: owner/non-owner non-enumeration, exact-revision immutable export, stale finalisation, atomic deletion rollback, complete dependent invalidation and queued-work cancellation, idempotent private-document/operations intents, stale-worker resurrection attempts, or truthful pending/completed/retained-window status. Task 8.6 owns the Matter tests; `private-documents` and `operations` supply integration fixtures and receipts; `durable-runtime` supplies outbox/fencing tests.
- The memory scenarios of the roadmap (new-session recall, corrections, stale-source invalidation, forgetting across summaries and embeddings, cross-matter isolation, peer poisoning) are written by roadmap task 3.4 and run by roadmap task 5.5. This spec supplies the behaviour and its own tests.
### Correctness properties
The properties are in the top-level "Correctness Properties" section. Task 9.2 covers properties 1 to 9. Properties 10 to 17 belong to tasks 8.1 to 8.5 and 9.3, and task 9.2 needs extending when those land. Property 18 is implemented and tested through `professional-agent-runtime` tasks 14.3 and 16.1; those tasks need to be explicit M3/M4 feeds. Task 8.6 owns the example, integration, concurrency/failure-injection and generated-input tests for Properties 19 to 21, with cross-spec test support from operations, private-documents and durable-runtime.
## Current state and gaps
Status values: **Built** (code does it), **Partial** (code does part of it), **Not built**, **Blocked** (cannot proceed until an open question is answered). A **Not built** memory row is retained P0 scope, not a deferral. The Evidence column names symbols and tests, not source lines.
| Req | Status | Evidence | Gap and owner task |
|---|---|---|---|
| 1.1, 1.2, 1.3, 1.4, 1.6, 1.7 | Built | `inquiries.create_inquiry`; `inquiry_service.create_inquiry`; `test_create_and_summarise_inquiry` | none |
| 1.5 | Built | two columns on `Inquiry`; `UpdateInquiryRequest` has no language | none |
| 2.1, 2.2, 2.3, 2.4, 2.5 | Built | `inquiry_service._load_owned`; each handler maps `OwnershipError` to `not_found()`; `test_other_user_cannot_read_summary` | none |
| 3.1, 3.2, 3.3, 3.7 | Built | `inquiries` list and summary handlers; `inquiry_service.list_inquiries`, `current_facts` | none |
| 3.4, 3.5 | Built | `inquiry_service._next_seq`, `add_turn` (locks the matter) | Order is `(created_at, seq)`; see `personal-agent` Open question 6 |
| 3.6 | Built | `inquiries._enrich_event` | Rules in `consent-and-agent-network` and `personal-agent` |
| 4.1, 4.2, 4.3, 4.4, 4.6, 4.7 | Built | `inquiry_service.update_inquiry`; the PATCH handler | none |
| 4.5 | Built | `update_inquiry` skips the check when `expected_revision` is None | The app does not send `If-Match`. Task 3.4 (Open question 6) |
| 4.8 | Built | `correct_fact` (`inquiry.revision += 1`) | none |
| 4.9 | Built | `network.send_peer_message` resolves category from `matter.topic` and stores none when topic is absent | This is classification only and grants no release authority. |
| 4.10 | Partial | Current runtime empty-category checks fail closed before full boundary classification | Substantive output is blocked, but unknown and service-information paths are not split by the required versioned validator. Runtime tasks 14.3 and 16.1. |
| 4.11 | Not built | no versioned request/exact-output boundary validator exists | Runtime tasks 14.3 and 16.1 must prove the conclusive service-information exception. |
| 5.1, 5.2, 5.4, 5.5, 5.6 | Built | `confirm_fact`, `correct_fact`; `test_jurisdiction_dialogue.py` | none |
| 5.3 | Built | `confirm_fact`: the revision bump is guarded by `inquiry.jurisdiction != value` | none |
| 5.7 | Built | `network.send_peer_message`, `mandate_service.build_package` read the matter | none |
| 5.8 | Partial | The extraction prompt says residence or language alone does not identify governing law; nothing enforces it | Prompt only |
| 5.9 | Partial | `correct_fact` for key `jurisdiction` runs `_invalidate_dependents(key="jurisdiction")`. A preview or mandate that does not list that key is not flagged. The rebuilt hash still refuses a stale grant | Task 2.1 |
| 5.10 | Not built | `update_inquiry` writes the matter field only | Task 2.4 (Open question 8) |
| 6.1, 6.2, 6.3, 6.4 | Built | `update_inquiry` (`scope_changed`, `_invalidate_dependents(key=None)`, `update_rolled_back`); `test_changing_matter_topic_or_jurisdiction_invalidates_consent_and_reviews`, `test_unchanged_matter_fields_do_not_invalidate` | none |
| 6.5, 6.6 | Not built | `update_inquiry` calls `_invalidate_dependents` with no `fact_id`, so `dependents.mark_stale` is skipped | Task 2.2 (Open question 9; the plan side is `legal-research` tasks 2.1 and 2.2) |
| 7.1, 7.3, 7.4, 7.6 | Built | `models/inquiry.py:Fact`; `inquiry_service._initial_state`, `current_facts` | none |
| 7.2 | Partial | Constants in `inquiry_service`; no schema, no database check | Task 3.1 |
| 7.5, 7.7 | Built | `current_facts`; `reject_fact`; `correct_fact` keep rows | none |
| 7.8 | Built | document facts use `DocumentFact` in `documents/service.py` | none |
| 7.9 | Blocked | no check anywhere; `_confirmed_facts` has no ordering | Tasks 1.1, 1.2 (Open question 4) |
| 7.10 | Partial | `origin` is stored and returned; the app shows no origin label | Task 5.2 |
| 8.1, 8.2, 8.3 | Built | the add-fact handler; `inquiry_service.add_fact` | none |
| 8.4, 8.5 | Not built | `AddFactRequest.origin` is a free string; `FactInput.controlled_key` defaults true | Task 3.1 |
| 8.6 | Blocked | Open question 4 | Task 1.1 |
| 8.7 | Not built | `api.addFact` exists and is unused | Task 3.2 (Open question 10) |
| 9.1, 9.2, 9.3, 9.6 | Built | `inquiry_service.confirm_fact` | none |
| 9.4 | Built | the route needs the owner; the worker writes only `add_fact` candidates | none |
| 9.5 | Built | see 5.2, 5.3, 5.4, 5.5 | none |
| 9.7 | Built | no precondition | Open question 6 |
| 10.1, 10.2, 10.3 | Built | `inquiry_service.reject_fact`; `test_rejected_candidate_is_gone_and_never_shareable` | none |
| 10.4 | Partial | extraction does not compare with earlier facts, so a rejected value is proposed again on each message that restates it | Task 4.2 |
| 10.5 | Built | no precondition | Open question 6 |
| 11.1, 11.2, 11.3, 11.4, 11.5, 11.7, 11.8, 11.9 | Built | `inquiry_service.correct_fact`; `test_patch_requires_if_match_and_supersedes` | none |
| 11.6 | Partial | lineage is by `supersedes_id`; the new row has no turn, quote or pointer | Task 3.3 |
| 12.1, 12.2, 12.3, 12.4, 12.5 | Built | `uq_facts_supersedes_id`; `correct_fact` re-reads the fact under lock; `test_concurrent_corrections_with_same_if_match_one_wins` | none |
| 13.1, 13.2, 13.3, 13.4, 13.6, 13.7, 13.8 | Built | `inquiry_service._invalidate_dependents`; `test_correction_invalidates_every_dependent`, `test_failed_invalidation_rolls_back_the_whole_correction` | none |
| 13.5 | Built | `dependents.mark_stale`; `test_correcting_an_applied_fact_marks_the_assessment_stale` | covers only assessments that applied the Fact |
| 13.9 | Built | the effect is checked in `consent-and-agent-network` | none |
| 13.10 | Partial | A queued job under a flagged mandate fails at its next wake. Nothing else is stopped at correction time | Task 2.3 |
| 13.11 | Built | `confirm_fact`, `reject_fact` do not call `_invalidate_dependents` | none |
| 14.1 | Built | `extraction.extract_facts` (`ModelRole.BULK`) | none |
| 14.2 | Partial | The prompt prefers the controlled keys; the code does not reject a catch-all key | Prompt only |
| 14.3, 14.4 | Built | `conversation_checkpoint.candidates` | Task 4.1 adds direct unit tests |
| 14.5, 14.6 | Built | `conversation_work.process` (`add_fact(commit=False)` inside the guarded commit) | none |
| 14.7 | Built | empty result stores no candidate; `test_extraction_yields_discrete_candidates_with_provenance` | none |
| 14.8 | Partial | prompt rule only; the candidate path is enforced | Prompt only |
| 14.9 | Built | `llm/factory.py` refuses the mock in production | none |
| 14.10 | Not built | `candidates` compares only inside one extraction | Task 4.2 |
| 14.11 | Built | handed to `personal-agent` | none |
| 15.1, 15.2, 15.4, 15.8 | Built | `inquiry_service.conversation_context` | none |
| 15.3 | Built | `test_corrected_fact_does_not_return_through_history` | none |
| 15.5 | Built | `before_seq` parameter | no test; task 9.1 |
| 15.6 | Built | `conversation_work.context` | none |
| 15.7 | Not built | the context has user text, agent text and confirmed facts only | Task 8.5 |
| 15.9 | Built | context is text; authority is re-checked at the worker | none |
| 16.1, 16.2 | Built | `models/conversation.py:MatterSummary`; `_invalidate_dependents` marks it stale | none |
| 16.3, 16.4, 16.5 | Not built | nothing creates, reads or shows a summary, so these rules have nothing to hold on yet | Task 6.1 (Open question 7) |
| 17.1, 17.2 | Built | `AppSidebar.tsx`; `App.openMatter`, `reloadMatters` | none |
| 17.3, 17.4, 17.5 | Built | `App.newChat`, `App.createMatter` | no test; task 9.4 |
| 17.6 | Built | `selectedMatter` ref guards in `refreshMatter`, `confirmFact`, `send` | no test; task 9.4 |
| 17.7, 17.8 | Not built | no screen for language, topic or outcome; `api.setInquiryJurisdiction` is unused | Task 5.4 (Open questions 5, 11). Task 5.4 now preserves the Requirements 4.9 to 4.11 split; runtime tasks 14.3 and 16.1 own release enforcement. |
| 18.1, 18.2, 18.8, 18.9 | Built | `FactsPanel.tsx`; `facts-panel.test.mjs` | none |
| 18.3, 18.4, 18.5, 18.6, 18.7 | Built | `App.confirmFact`, `rejectFact`, `correctFact` | no test of the 412 path; task 9.4 |
| 18.10 | Built | `error` prop in `FactsPanel` | none |
| 18.11 | Partial | `confirmFact` and `rejectFact` call `setError(String(e))`, so the Client sees the raw message | Task 5.1 |
| 19.1, 19.2, 19.3, 19.4, 19.5, 19.6 | Built | `JurisdictionConfirmation.tsx`; `jurisdiction-confirmation.test.mjs` | none |
| 19.7 | Not built | with no candidate, the Client cannot state a jurisdiction in the app | Task 5.3 (Open question 8) |
| 20.1 | Not built | `facts` has no class, sensitivity, retention state, applicable date or lifecycle state | Task 8.1 |
| 20.2 | Not built | one class exists in practice (matter facts); `app/memory/__init__.py` is empty | Task 8.1 |
| 20.3 | Not built | no source class. The nearest existing records are the `evidence_snapshots` rows of `legal-research`, which hold source identity, version, currentness and rights | Task 8.1 |
| 20.4 | Not built | facts have `candidate`, `confirmed` and `superseded`; no `disputed`, `expired` or `deleted` | Task 8.1 |
| 20.5 | Partial | the only writers are `add_fact` callers and the model never writes a row; the API accepts any origin | Task 3.1 |
| 20.6, 20.7 | Built | facts are plain rows; no reasoning is stored | none |
| 20.8 | Built | no derived store exists except `MatterSummary`, which no code writes; no embeddings exist | Keep the rule when tasks 6.1 and 8.2 land |
| 21.1, 21.2, 21.4, 21.6, 21.7 | Not built | no embeddings; pgvector is installed but unused; no retrieval service | Task 8.2 (Open question 2 chooses the shape only) |
| 21.3 | Partial | reopening a matter loads its turns and facts. No recall from other matters or profile | Task 8.2 |
| 21.5 | Built | context is matter-scoped; `test_follow_up_loads_only_this_matters_dialogue_after_reopening` | none |
| 21.8 | Partial | tests cover owner scope, bounded context and correction through history; none for poisoning, class isolation or resurrection after forgetting | Task 9.3 |
| 22.1, 22.2, 22.3, 22.4, 22.5, 22.6 | Not built | no `my-agent/memories` routes; only the facts panel | Task 8.3 (Open question 13 for dispute) |
| 22.7 | Built | `FactsPanel` | none |
| 23.1, 23.2, 23.3, 23.4, 23.5, 23.6, 23.7 | Not built | no delete route, service or UI. Reject keeps the row as `superseded`, so a superseded value still sits in `facts` | Task 8.4. Retained P0 (Open question 3 chooses mechanics only) |
| 24.1, 24.2 | Partial | `peer_claim` exists as an origin; nothing writes it | Task 8.5 |
| 24.3, 24.4 | Partial | only extraction and the owner's API write facts; the API accepts any origin | Task 3.1 |
| 24.5 | Built | the panel shows the quote of a candidate | none |
| 24.6 | Not built | no hostile peer or document test | Task 9.3 |
| 25.1 to 25.12 | Not built | No Matter export endpoint/package, deletion endpoint/ledger, whole-Matter invalidation/cancellation transaction or status API exists. The document service can delete one document, but no Matter delete invokes it. | Task 8.6 owns the owner-only revisioned export and Matter deletion lifecycle, using task 8.4 and handing document deletion to `private-documents` Requirement 23 and retention/storage truth to `operations` Requirement 29. The task file still needs its stale blocker and Requirement 23 reference updated to Requirement 25. |
### Plan and task status
- Matters task 5.4 now states the Requirements 4.9 to 4.11 split correctly: empty category blocks substantive category admission and routes substantive or unknown-boundary output to exact review, while a conclusively validated non-substantive service-information request and exact output may continue through the runtime-owned path. Runtime tasks 14.3 and 16.1 still need implementation and need to be explicit M3/M4 feeds in the canonical plan.
- The canonical plan feeds `matters:8.1` to `matters:8.5` and `matters:9.3` to M2 and to M4, `matters:2.2` and `matters:5` to M4, `matters:5.4` to M7 and `matters:9.1` to M1, as the roadmap's milestone rows require.
- Tasks 8.1 to 8.5 carry no block label: Open questions 1, 2, 3 and 13 are locked scope with only implementation choices left.
- Task 8.1 names the source binding of Requirement 20.3 and the lifecycle states.
- Task 8.6 now has its owning contract in Requirement 25 and owns owner-only revisioned Matter export plus the Matter deletion/forgetting lifecycle. The roadmap design feeds it to M4. Because this change is design-only, `matters-and-memory/tasks.md` and the canonical machine plan still require follow-up to remove the stale “no requirement here yet” blocker, cite Requirement 25, add the operations/private-documents/durable prerequisites and include `matters:8.6` in M4.
### Observed behaviours not stated as requirements
These are true of the code and not worth a criterion today. Each could cause a problem later.
1. `update_inquiry` raises the revision on every call, also when no value changed (`test_unchanged_matter_fields_do_not_invalidate` checks only that nothing is invalidated).
2. `correct_fact` also works on a candidate. The candidate is superseded and a confirmed `user_assertion` takes its place. This is a way to confirm with an edited value, and it is not shown in the UI (the panel offers Correct only on confirmed facts).
3. A correction does not copy `source_turn_id` or `source_quote` to the new row.
4. `Fact.source_pointer` is never set by app code.
5. `create_inquiry` commits one row and writes no timeline entry. `conversation_language` is a free string up to 16 characters and `jurisdiction` up to 64, with no schema length check.
6. `GET /v1/inquiries/{id}/summary` reads the inquiry again after `current_facts`. It is the same ownership check twice.
7. The Matter's `status` stays `draft`.
8. The 409 and 412 messages are service exception text (see "Error Handling").
### Audit history
- First drafted from the code on 2026-11-12, when the symbols below were first mapped to requirements. Exact source lines recorded then are not kept, because they drift.
- Re-read against the working tree on 2026-11-13: `inquiry_service`, `inquiries.py`, `conversation_work`, `extraction`, `models/inquiry.py`, `models/conversation.py` and `FactsPanel.tsx` were unchanged by the commits since the first audit that touched other areas. Test names in this design were checked against the collected test ids on that date. The memory part (Requirements 20, 21, 22, 23 and 24) was not re-audited because no code exists for it.
- No application test suite was run for this update. The statements above come from reading code and from test collection.
## Differences from the old spec
1. **One table, not classes, today.** The old R11.1 and task 4.1 describe profile, matter, task and professional-knowledge partitions with sensitivity, retention and applicable date, and steering adds the source class. The code has one `facts` table per matter. Requirements 20 and 21 keep the old rule and add the source class and the full lifecycle, and "Planned" above shows how. All five classes are retained P0.
2. **Supersede, not delete.** The old R11.4 and task 4.4 require forgetting. The code never deletes. A reject keeps the row as `superseded`. Requirement 10 states reject as it is, and Requirement 23 keeps forgetting as a separate, retained P0 requirement with its own design.
3. **Dispute is retained.** Task 4.4 names a dispute control, and Requirement 22.3 keeps it. The code has none. Open question 13 asks only how a client resolves a dispute.
4. **Retrieval is retained.** The old design describes pgvector, BM25 and entity matching. The code passes the matter's last turns and all confirmed facts to the model. Requirement 21 keeps the design and Open question 2 chooses the indexing sequence only.
5. **Where invalidation lives.** The old task 4.5 tracks dependency invalidation for "summaries, embeddings, drafts and queued actions". The code does it with direct updates in `_invalidate_dependents`, not a dependency table. The planned `memory_dependencies` table gives memory items the table that the old task describes. Queued actions are stopped at their next wake by `consent-and-agent-network` and `durable-runtime`.
6. **Scope change.** The old R02.3 says a jurisdiction change invalidates derived applicability and requires a new retrieval. The code invalidates consent records and reviews, and does not mark assessments stale. Requirement 6.5 and 6.6 require the old rule, and the code is the gap.
7. **Revision checks.** The old R02.2 says only "increment the record revision". This spec states the actual checks: optional `If-Match` on the matter, required on a fact correction, none on confirm and reject.
8. **Reject and confirm are criteria.** The old spec has no criterion for either. Requirements 9 and 10 state them, from the code.
9. **Matter list and resume.** The old spec has no criterion for them, only task 2.2's "resume behaviour". Requirements 3 and 17 state them.
10. **Out of scope here.** The old R09.1 and R09.2 (persistent agent, scoped advice), R09.4 (direct chat with a professional), the extraction checkpoint (task 3.8), R22 (fenced commits) and the memory-heavy "My agent" views of task 7.7 belong to `personal-agent`, `consent-and-agent-network`, `durable-runtime` and `professional-agent-runtime`. This spec keeps the memory and matter parts.
