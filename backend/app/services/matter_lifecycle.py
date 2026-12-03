"""Owner-only revisioned Matter export and atomic Matter deletion/forgetting.

Implements matters-and-memory Requirement 25 and task 8.6:
- Exact-revision immutable export packages bound to Matter revision, export
  time and SHA-256 package hash, using the operations export format and
  private-documents metadata rules.
- Atomic whole-Matter deletion under the Matter lock: excludes Matter, Facts
  and turns from current views and retrieval; raises memory_epoch and
  deletion_generation; invalidates every Dependent; cancels queued/running work;
  tombstones Matter documents (Document lock before Version lock); and writes
  idempotent post-commit deletion intents and outbox events.
- Any failure before commit rolls back every state, invalidation, cancellation
  and intent.
- Post-commit reconciliation removes active-storage document originals and
  transitions deletion status from `pending` to `completed` only once all
  required active-storage intents are acknowledged, while truthfully disclosing
  retained backup/soft-delete/audit windows without exposing deleted content.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.documents import service as doc_service
from app.documents.interfaces import ObjectStorage
from app.models.conversation import ConversationTurn, MatterSummary
from app.models.documents import (
    ExtractionVersion,
    PrivateDocument,
    PrivateDocumentVersion,
)
from app.models.durable import DurableTask, OutboxEvent, ProcessingJob
from app.models.inquiry import Fact
from app.models.matter_lifecycle import (
    EXPORT_FORMAT_VERSION,
    MatterDeletionIntent,
    MatterDeletionRequest,
    MatterExportPackage,
)
from app.models.memory import AgentMemoryItem, MemoryEmbedding
from app.models.network import AgentMandate, HumanReview, MandatePreview, NetworkThread
from app.models.research import LegalAssessmentRevision, ResearchPlan
from app.services import inquiry_service, task_service, translation_work

RETENTION_CLASS_INQUIRIES = "submitted_inquiries"
RETENTION_CLASS_DOCUMENTS = "documents_and_extractions"
RETENTION_CLASS_MEMORY = "matter_work_memory"

_RESEARCH_TERMINAL_STATES = frozenset({"completed", "failed", "cancelled", "stale"})


class MatterExportStaleError(RuntimeError):
    """Matter changed before export finalisation; package was marked stale."""

    def __init__(
        self,
        package: MatterExportPackage,
        message: str = "Matter changed before export finalised",
    ):
        super().__init__(message)
        self.package = package


class MatterDeletionError(RuntimeError):
    """Atomic Matter deletion failed and was rolled back."""


def _canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _default_retained_windows() -> list[dict[str, Any]]:
    """Content-free disclosures for approved backup/soft-delete/retention windows."""
    return [
        {
            "retention_class": "backups",
            "window_kind": "cloud_sql_backups",
            "erased": False,
            "expiry_state": "retained_until_backup_window_expires",
            "disclosure": (
                "Database backups retain point-in-time snapshots until the approved "
                "Cloud SQL backup retention window expires."
            ),
        },
        {
            "retention_class": "documents_and_extractions",
            "window_kind": "gcs_soft_delete_and_noncurrent_versions",
            "erased": False,
            "expiry_state": "retained_until_soft_delete_window_expires",
            "disclosure": (
                "Object storage retains soft-deleted and noncurrent versions until "
                "the approved 7-day bucket soft-delete window expires."
            ),
        },
        {
            "retention_class": "consent_and_authority_receipts",
            "window_kind": "retained_audit_receipts",
            "erased": False,
            "expiry_state": "retained_under_disclosed_policy",
            "disclosure": (
                "Minimal content-free consent, authority and operational audit "
                "receipts remain under the disclosed retention policy."
            ),
        },
    ]


# --- Owner-only revisioned Matter export ------------------------------------


async def _snapshot_permitted_documents(
    session: AsyncSession, *, owner_user_id: str, matter_id: str
) -> list[dict[str, Any]]:
    """Capture only active, owner-owned document metadata permitted under private-documents."""
    docs = list(
        (
            await session.execute(
                select(PrivateDocument)
                .where(
                    PrivateDocument.owner_user_id == owner_user_id,
                    PrivateDocument.matter_id == matter_id,
                    PrivateDocument.state == "active",
                )
                .order_by(PrivateDocument.created_at, PrivateDocument.id)
            )
        )
        .scalars()
        .all()
    )
    records: list[dict[str, Any]] = []
    for doc in docs:
        versions = list(
            (
                await session.execute(
                    select(PrivateDocumentVersion)
                    .where(
                        PrivateDocumentVersion.document_id == doc.id,
                        PrivateDocumentVersion.owner_user_id == owner_user_id,
                        PrivateDocumentVersion.matter_id == matter_id,
                        PrivateDocumentVersion.superseded.is_(False),
                        PrivateDocumentVersion.retention_state == "retained",
                    )
                    .order_by(PrivateDocumentVersion.created_at, PrivateDocumentVersion.id)
                )
            )
            .scalars()
            .all()
        )
        version_ids = [v.id for v in versions]
        exts: dict[str, ExtractionVersion] = {}
        if version_ids:
            ext_rows = (
                await session.execute(
                    select(ExtractionVersion)
                    .where(
                        ExtractionVersion.document_version_id.in_(version_ids),
                        ExtractionVersion.status != "invalidated",
                    )
                    .order_by(ExtractionVersion.created_at, ExtractionVersion.id)
                )
            ).scalars().all()
            exts = {e.document_version_id: e for e in ext_rows}
        # Metadata only per private-documents Requirement 4: never storage_ref,
        # never original bytes, never client filenames.
        records.append(
            {
                "id": doc.id,
                "matter_id": doc.matter_id,
                "state": doc.state,
                "revision": doc.revision,
                "versions": [
                    doc_service.version_summary(v, exts.get(v.id)) for v in versions
                ],
            }
        )
    return records


async def begin_matter_export(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str
) -> tuple[MatterExportPackage, dict[str, Any]]:
    """Lock the Matter, capture an exact-revision snapshot and stage a preparing package."""
    matter = await inquiry_service._load_owned(
        session, inquiry_id, owner_user_id, lock=True
    )
    facts = list(
        (
            await session.execute(
                select(Fact)
                .where(
                    Fact.inquiry_id == matter.id,
                    Fact.confirmation_state != inquiry_service.SUPERSEDED,
                    Fact.retention_state == "normal",
                )
                .order_by(Fact.created_at, Fact.id)
            )
        )
        .scalars()
        .all()
    )
    documents = await _snapshot_permitted_documents(
        session, owner_user_id=owner_user_id, matter_id=matter.id
    )
    snapshot: dict[str, Any] = {
        "matter": {
            "id": matter.id,
            "jurisdiction": matter.jurisdiction,
            "topic": matter.topic,
            "conversation_language": matter.conversation_language,
            "desired_outcome": matter.desired_outcome,
            "status": matter.status,
            "revision": matter.revision,
            "memory_epoch": matter.memory_epoch,
            "created_at": matter.created_at.isoformat() if matter.created_at else None,
            "updated_at": matter.updated_at.isoformat() if matter.updated_at else None,
        },
        "facts": [
            {
                "id": f.id,
                "key": f.key,
                "value": f.value,
                "origin": f.origin,
                "confirmation_state": f.confirmation_state,
                "version": f.version,
                "supersedes_id": f.supersedes_id,
                "source_turn_id": f.source_turn_id,
                "source_quote": f.source_quote,
                "source_pointer": f.source_pointer,
                "controlled_key": f.controlled_key,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in facts
        ],
        "documents": documents,
    }
    pkg = MatterExportPackage(
        owner_user_id=owner_user_id,
        matter_id=matter.id,
        matter_revision=matter.revision,
        state="preparing",
        format_version=EXPORT_FORMAT_VERSION,
    )
    session.add(pkg)
    await session.commit()
    return pkg, snapshot


async def finalise_matter_export(
    session: AsyncSession,
    *,
    export_id: str,
    owner_user_id: str,
    snapshot: dict[str, Any],
) -> MatterExportPackage:
    """Re-verify exact Matter revision under lock and seal or mark stale."""
    pkg = (
        await session.execute(
            select(MatterExportPackage)
            .where(
                MatterExportPackage.id == export_id,
                MatterExportPackage.owner_user_id == owner_user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if pkg is None:
        raise inquiry_service.OwnershipError("export package not accessible")
    if pkg.state == "ready":
        # Ready packages are immutable and never rewritten for another revision.
        return pkg
    matter = await inquiry_service._load_owned(
        session, pkg.matter_id, owner_user_id, lock=True, include_deleted=True
    )
    if matter.deletion_generation > 0 or matter.revision != pkg.matter_revision:
        pkg.state = "stale"
        pkg.stale_reason = (
            "matter_deleted" if matter.deletion_generation > 0 else "matter_revision_changed"
        )
        pkg.exported_at = None
        pkg.package_hash = None
        pkg.package_reference = None
        pkg.package_payload = None
        await session.commit()
        return pkg

    now = datetime.now(UTC)
    envelope = {
        "format_version": pkg.format_version,
        "matter_revision": pkg.matter_revision,
        "exported_at": now.isoformat(),
        **snapshot,
    }
    canonical = _canonical_json(envelope)
    digest = _sha256_hex(canonical)
    pkg.state = "ready"
    pkg.exported_at = now
    pkg.package_hash = digest
    pkg.package_reference = (
        f"matter-export:{matter.id}:rev-{pkg.matter_revision}:{digest[:16]}"
    )
    pkg.package_payload = canonical
    pkg.stale_reason = None
    await session.commit()
    return pkg


async def create_matter_export(
    session: AsyncSession,
    *,
    inquiry_id: str,
    owner_user_id: str,
    before_finalise: Callable[[MatterExportPackage], Awaitable[None]] | None = None,
) -> MatterExportPackage:
    """Create and finalise an immutable exact-revision Matter export package."""
    pkg, snapshot = await begin_matter_export(
        session, inquiry_id=inquiry_id, owner_user_id=owner_user_id
    )
    if before_finalise is not None:
        await before_finalise(pkg)
    return await finalise_matter_export(
        session, export_id=pkg.id, owner_user_id=owner_user_id, snapshot=snapshot
    )


async def list_matter_exports(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str
) -> list[MatterExportPackage]:
    """List export packages for an active owned Matter, newest first."""
    await inquiry_service._load_owned(session, inquiry_id, owner_user_id)
    rows = (
        await session.execute(
            select(MatterExportPackage)
            .where(
                MatterExportPackage.matter_id == inquiry_id,
                MatterExportPackage.owner_user_id == owner_user_id,
            )
            .order_by(MatterExportPackage.created_at.desc(), MatterExportPackage.id.desc())
        )
    ).scalars().all()
    return list(rows)


async def get_matter_export(
    session: AsyncSession, *, inquiry_id: str, export_id: str, owner_user_id: str
) -> MatterExportPackage:
    """Return one owner-scoped export package for a Matter."""
    await inquiry_service._load_owned(
        session, inquiry_id, owner_user_id, include_deleted=False
    )
    pkg = (
        await session.execute(
            select(MatterExportPackage).where(
                MatterExportPackage.id == export_id,
                MatterExportPackage.matter_id == inquiry_id,
                MatterExportPackage.owner_user_id == owner_user_id,
            )
        )
    ).scalar_one_or_none()
    if pkg is None:
        raise inquiry_service.OwnershipError("export package not accessible")
    return pkg


# --- Atomic Matter deletion / forgetting ------------------------------------


async def _invalidate_all_dependents_for_deletion(
    session: AsyncSession, *, inquiry_id: str, now: datetime
) -> None:
    """Invalidate every preview, mandate, review, summary and assessment for the Matter."""
    # 1. Open previews -> stale
    await session.execute(
        update(MandatePreview)
        .where(
            MandatePreview.matter_id == inquiry_id,
            MandatePreview.state == "open",
        )
        .values(state="stale")
        .execution_options(synchronize_session=False)
    )

    # 2. Active mandates -> revoked + needs_reconsent
    await session.execute(
        update(AgentMandate)
        .where(
            AgentMandate.matter_id == inquiry_id,
            AgentMandate.state == "active",
        )
        .values(state="revoked", needs_reconsent=True)
        .execution_options(synchronize_session=False)
    )

    # 3. Pending human reviews bound to this Matter's threads or tasks -> invalidated
    thread_ids = select(NetworkThread.id).where(NetworkThread.matter_id == inquiry_id)
    task_ids = select(DurableTask.id).where(DurableTask.matter_id == inquiry_id)
    await session.execute(
        update(HumanReview)
        .where(
            HumanReview.state == "pending",
            or_(
                HumanReview.thread_id.in_(thread_ids),
                HumanReview.task_id.in_(task_ids),
            ),
        )
        .values(state="invalidated")
        .execution_options(synchronize_session=False)
    )

    # 4. Derived summary -> stale and cleared so it can never revive deleted content
    await session.execute(
        update(MatterSummary)
        .where(MatterSummary.inquiry_id == inquiry_id)
        .values(stale=True, text="")
        .execution_options(synchronize_session=False)
    )

    # 5. Current legal assessments -> stale; non-terminal research plans -> cancelled
    await session.execute(
        update(LegalAssessmentRevision)
        .where(
            LegalAssessmentRevision.matter_id == inquiry_id,
            LegalAssessmentRevision.state == "current",
        )
        .values(
            state="stale",
            stale_report={
                "marked_at": now.isoformat(),
                "reason": "matter_deleted",
            },
        )
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        update(ResearchPlan)
        .where(
            ResearchPlan.matter_id == inquiry_id,
            ResearchPlan.state.notin_(_RESEARCH_TERMINAL_STATES),
        )
        .values(state="cancelled", outcome_reason="matter_deleted")
        .execution_options(synchronize_session=False)
    )


async def _cancel_queued_work_for_matter(
    session: AsyncSession, *, inquiry_id: str
) -> None:
    """Cancel every non-terminal task, job and outbox event for the Matter."""
    tasks = list(
        (
            await session.execute(
                select(DurableTask)
                .where(DurableTask.matter_id == inquiry_id)
                .order_by(DurableTask.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    for task in tasks:
        if task.state not in task_service.TERMINAL:
            task.state = "cancelled"
            task.budget_wait_id = None
            task.cancel_requested = True
            task.paused_from_state = None
            task.paused_by_task_id = None
            task.stop_reason = "Matter deleted by owner"
            task.state_revision += 1
            task.lease_fencing_token += 1
            task.lease_expires_at = None
        await task_service._stop_effects(session, task, paused=False)

    # Cancel any queued/running/paused document_version jobs for this Matter.
    doc_version_ids = select(PrivateDocumentVersion.id).where(
        PrivateDocumentVersion.matter_id == inquiry_id
    )
    doc_jobs = list(
        (
            await session.execute(
                select(ProcessingJob)
                .where(
                    ProcessingJob.kind == "document_version",
                    ProcessingJob.document_version_id.in_(doc_version_ids),
                    ProcessingJob.state.in_(("queued", "running", "paused")),
                )
                .order_by(ProcessingJob.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    for job in doc_jobs:
        job.state = "cancelled"
        job.lease_token += 1
        job.lease_expires_at = None
        job.outcome = json.dumps({"outcome": "cancelled", "reason": "matter_deleted"})


async def _tombstone_matter_documents(
    session: AsyncSession, *, owner_user_id: str, inquiry_id: str
) -> list[str]:
    """Tombstone all active documents of the Matter in deterministic lock order."""
    doc_ids = list(
        (
            await session.execute(
                select(PrivateDocument.id)
                .where(
                    PrivateDocument.owner_user_id == owner_user_id,
                    PrivateDocument.matter_id == inquiry_id,
                    PrivateDocument.state == "active",
                )
                .order_by(PrivateDocument.id)
            )
        )
        .scalars()
        .all()
    )
    for doc_id in doc_ids:
        await doc_service.tombstone_document(
            session,
            owner_user_id=owner_user_id,
            matter_id=inquiry_id,
            document_id=doc_id,
        )
    return doc_ids


async def _count_unpurged_originals(session: AsyncSession, *, inquiry_id: str) -> int:
    count = (
        await session.execute(
            select(func.count(PrivateDocumentVersion.id)).where(
                PrivateDocumentVersion.matter_id == inquiry_id,
                PrivateDocumentVersion.retention_state == "tombstoned",
                PrivateDocumentVersion.storage_ref.is_not(None),
            )
        )
    ).scalar_one()
    return int(count)


async def delete_matter(
    session: AsyncSession,
    *,
    inquiry_id: str,
    owner_user_id: str,
    _inject_failure: Callable[[str], None] | None = None,
) -> MatterDeletionRequest:
    """Atomically commit Matter deletion, invalidations, cancellations and intents.

    Acquires the Matter lock first. Any failure before commit rolls back every
    state change, invalidation, cancellation and intent.
    """
    inquiry = await inquiry_service._load_owned(
        session, inquiry_id, owner_user_id, lock=True, include_deleted=True
    )
    if inquiry.deletion_generation > 0:
        existing = (
            await session.execute(
                select(MatterDeletionRequest)
                .where(
                    MatterDeletionRequest.matter_id == inquiry.id,
                    MatterDeletionRequest.owner_user_id == owner_user_id,
                )
                .order_by(MatterDeletionRequest.deletion_generation.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing

    now = datetime.now(UTC)
    try:
        # 1. Mark Matter deleted and bump generation, memory_epoch and revision.
        inquiry.deletion_generation += 1
        inquiry.memory_epoch += 1
        inquiry.revision += 1
        inquiry.status = "deleted"
        inquiry.deleted_at = now
        inquiry.title = None
        generation = inquiry.deletion_generation

        # 2. Mark all Facts deleted and exclude them from current views/retrieval.
        await session.execute(
            update(Fact)
            .where(Fact.inquiry_id == inquiry.id)
            .values(
                retention_state="deleted",
                deleted_at=now,
                confirmation_state=inquiry_service.SUPERSEDED,
            )
            .execution_options(synchronize_session=False)
        )

        # 2b. Delete and erase the Matter's memory items and their embeddings
        # (Requirement 25.6); the facts above are only their source rows.
        item_ids = select(AgentMemoryItem.id).where(AgentMemoryItem.inquiry_id == inquiry.id)
        await session.execute(
            delete(MemoryEmbedding)
            .where(MemoryEmbedding.item_id.in_(item_ids))
            .execution_options(synchronize_session=False)
        )
        await session.execute(
            update(AgentMemoryItem)
            .where(AgentMemoryItem.inquiry_id == inquiry.id, AgentMemoryItem.state != "deleted")
            .values(state="deleted", retention_state="erased", value=None, payload=None,
                    source_quote=None, revision=AgentMemoryItem.revision + 1)
            .execution_options(synchronize_session=False)
        )

        # 3. Exclude all timeline turns from context assembly.
        await session.execute(
            update(ConversationTurn)
            .where(ConversationTurn.inquiry_id == inquiry.id)
            .values(excluded_from_context=True)
            .execution_options(synchronize_session=False)
        )

        # 4. Mark any in-flight preparing export packages stale.
        await session.execute(
            update(MatterExportPackage)
            .where(
                MatterExportPackage.matter_id == inquiry.id,
                MatterExportPackage.state == "preparing",
            )
            .values(state="stale", stale_reason="matter_deleted")
            .execution_options(synchronize_session=False)
        )

        # 5. Invalidate every Dependent of the Matter.
        if _inject_failure is not None:
            _inject_failure("invalidate_dependents")
        await _invalidate_all_dependents_for_deletion(
            session, inquiry_id=inquiry.id, now=now
        )

        # 6. Cancel all queued/running/paused work for the Matter.
        if _inject_failure is not None:
            _inject_failure("cancel_queued_work")
        await _cancel_queued_work_for_matter(session, inquiry_id=inquiry.id)

        # 6b. Delete the Matter's translations: a cache deleted with its original
        # (multilingual Requirement 11.8), after their jobs were cancelled above.
        await translation_work.erase_for_matter(session, inquiry.id)
        # The same for answers and key facts read from the Matter's documents.
        from app.documents import work as document_work

        await document_work.erase_for_matter(session, inquiry.id)

        # 7. Tombstone Matter documents under Document-first lock order (no storage I/O here).
        if _inject_failure is not None:
            _inject_failure("tombstone_documents")
        await _tombstone_matter_documents(
            session, owner_user_id=owner_user_id, inquiry_id=inquiry.id
        )

        # 8. Record content-free deletion request, idempotent intents and outbox events.
        pending_originals = await _count_unpurged_originals(
            session, inquiry_id=inquiry.id
        )
        has_pending_storage = pending_originals > 0
        outstanding = [RETENTION_CLASS_DOCUMENTS] if has_pending_storage else []
        req = MatterDeletionRequest(
            owner_user_id=owner_user_id,
            matter_id=inquiry.id,
            deletion_generation=generation,
            state="pending" if has_pending_storage else "completed",
            committed_at=now,
            completed_at=None if has_pending_storage else now,
            outstanding_retention_classes=outstanding,
            retained_windows=_default_retained_windows(),
        )
        session.add(req)
        await session.flush()

        db_intent = MatterDeletionIntent(
            deletion_request_id=req.id,
            owner_user_id=owner_user_id,
            matter_id=inquiry.id,
            deletion_generation=generation,
            target="primary_database",
            retention_class=RETENTION_CLASS_INQUIRIES,
            idempotency_key=f"matter-delete:{inquiry.id}:gen-{generation}:primary_database",
            status="acknowledged",
            receipt_reference=f"db-commit:{inquiry.id}:gen-{generation}",
            acknowledged_at=now,
        )
        session.add(db_intent)

        if has_pending_storage:
            idem_key = f"matter-delete:{inquiry.id}:gen-{generation}:private_documents"
            doc_intent = MatterDeletionIntent(
                deletion_request_id=req.id,
                owner_user_id=owner_user_id,
                matter_id=inquiry.id,
                deletion_generation=generation,
                target="private_documents",
                retention_class=RETENTION_CLASS_DOCUMENTS,
                idempotency_key=idem_key,
                status="pending",
            )
            session.add(doc_intent)
            await session.flush()

            outbox_payload = _canonical_json(
                {
                    "matter_id": inquiry.id,
                    "deletion_request_id": req.id,
                    "deletion_generation": generation,
                    "intent_id": doc_intent.id,
                    "target": "private_documents",
                    "retention_class": RETENTION_CLASS_DOCUMENTS,
                    "pending_originals": pending_originals,
                }
            )
            session.add(
                OutboxEvent(
                    task_id=None,
                    step_commit_id=None,
                    type="matter.deletion.private_documents",
                    payload=outbox_payload,
                    idempotency_key=idem_key,
                    payload_hash=_sha256_hex(outbox_payload),
                    status="pending",
                )
            )

        if _inject_failure is not None:
            _inject_failure("before_commit")
        await session.commit()
        return req
    except inquiry_service.OwnershipError:
        await session.rollback()
        raise
    except Exception as exc:  # noqa: BLE001 — any failure rolls back the whole deletion
        await session.rollback()
        raise MatterDeletionError(
            f"matter deletion rolled back ({exc.__class__.__name__})"
        ) from exc


async def reconcile_matter_deletion(
    session: AsyncSession,
    storage: ObjectStorage | None,
    *,
    inquiry_id: str,
    owner_user_id: str | None = None,
) -> MatterDeletionRequest:
    """Execute post-commit active-storage document deletion and update status truthfully."""
    stmt = select(MatterDeletionRequest).where(
        MatterDeletionRequest.matter_id == inquiry_id
    )
    if owner_user_id is not None:
        stmt = stmt.where(MatterDeletionRequest.owner_user_id == owner_user_id)
    req = (
        await session.execute(
            stmt.order_by(MatterDeletionRequest.deletion_generation.desc()).limit(1)
        )
    ).scalar_one_or_none()
    if req is None:
        raise inquiry_service.OwnershipError("matter deletion not accessible")

    # Purge tombstoned originals for this Matter (commits its own progress).
    if storage is not None:
        while True:
            purged = await doc_service.purge_originals(
                session, storage, matter_id=inquiry_id, limit=50
            )
            if purged == 0:
                break

    # Re-lock the deletion request and its intents to compose truthful status.
    locked_req = (
        await session.execute(
            select(MatterDeletionRequest)
            .where(MatterDeletionRequest.id == req.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    intents = list(
        (
            await session.execute(
                select(MatterDeletionIntent)
                .where(MatterDeletionIntent.deletion_request_id == locked_req.id)
                .order_by(MatterDeletionIntent.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    remaining_originals = await _count_unpurged_originals(
        session, inquiry_id=inquiry_id
    )
    now = datetime.now(UTC)
    for intent in intents:
        if intent.target != "private_documents" or intent.status == "acknowledged":
            continue
        if remaining_originals == 0:
            intent.status = "acknowledged"
            intent.acknowledged_at = now
            intent.last_error_code = None
            intent.receipt_reference = (
                f"purged:{inquiry_id}:gen-{locked_req.deletion_generation}"
            )
            outbox = (
                await session.execute(
                    select(OutboxEvent)
                    .where(OutboxEvent.idempotency_key == intent.idempotency_key)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if outbox is not None:
                outbox.status = "delivered"
        else:
            intent.attempts += 1
            intent.last_error_code = (
                "storage_not_configured"
                if storage is None
                else "storage_delete_pending"
            )

    outstanding = sorted(
        {i.retention_class for i in intents if i.status != "acknowledged"}
    )
    locked_req.outstanding_retention_classes = outstanding
    if not outstanding:
        locked_req.state = "completed"
        if locked_req.completed_at is None:
            locked_req.completed_at = now
    else:
        locked_req.state = "pending"
        locked_req.completed_at = None
    await session.commit()
    return locked_req


async def get_matter_deletion(
    session: AsyncSession, *, inquiry_id: str, owner_user_id: str
) -> tuple[MatterDeletionRequest, list[MatterDeletionIntent]]:
    """Load the owner's Matter deletion status and its content-free intents."""
    await inquiry_service._load_owned(
        session, inquiry_id, owner_user_id, include_deleted=True
    )
    req = (
        await session.execute(
            select(MatterDeletionRequest)
            .where(
                MatterDeletionRequest.matter_id == inquiry_id,
                MatterDeletionRequest.owner_user_id == owner_user_id,
            )
            .order_by(MatterDeletionRequest.deletion_generation.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if req is None:
        raise inquiry_service.OwnershipError("matter deletion not accessible")
    intents = list(
        (
            await session.execute(
                select(MatterDeletionIntent)
                .where(MatterDeletionIntent.deletion_request_id == req.id)
                .order_by(MatterDeletionIntent.created_at, MatterDeletionIntent.id)
            )
        )
        .scalars()
        .all()
    )
    return req, intents
