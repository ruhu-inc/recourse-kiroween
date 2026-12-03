"""Durable jobs for document versions (one bounded pipeline stage per job).

A version is queued as a `document_version` ProcessingJob on upload and replace.
Each job advances at most one stage (scan, then extract). When a stage advances a
version that still has work left, the job completes and the next stage is
enqueued in the same transaction, so a crash never loses or double-runs a stage.

Outcomes:
- advanced + more work -> job done, next stage job staged (dispatch after commit)
- advanced + terminal  -> job done; a clean, readable version gets its default
  (as uploaded) reading and a key-facts job (dispatch after commit)
- stale                -> job done quietly (tombstoned/superseded/invalidated)
- noop / rejected / failed -> job done; nothing further to do
- blocked              -> job returns to `queued` with the attempt refunded. It is
  never marked done, and it does not retry on its own: only the reconcile sweep
  re-wakes it after the redispatch interval.

Services flush(); the caller (processor) commits. No log line or outcome carries
document content, filenames or text.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.documents import pipeline, service, states
from app.documents.interfaces import (
    MalwareScanner,
    ObjectStorage,
    OcrProvider,
    build_ocr,
    build_scanner,
    build_storage,
)
from app.documents.settings import DocumentSettings, get_document_settings
from app.models.documents import PrivateDocumentVersion
from app.models.durable import ProcessingJob

if TYPE_CHECKING:
    from app.workers.processor import Claim

KIND = "document_version"
_ACTIVE = ("queued", "running")
_NEEDS_JOB = frozenset({states.QUARANTINED, states.EXTRACTING})


@dataclass(frozen=True)
class Providers:
    settings: DocumentSettings
    storage: ObjectStorage | None
    scanner: MalwareScanner | None
    ocr: OcrProvider | None


def build_providers() -> Providers:
    """Providers from configuration; tests replace this function with doubles."""
    doc_settings = get_document_settings()
    return Providers(
        settings=doc_settings,
        storage=build_storage(doc_settings, get_settings().environment),
        scanner=build_scanner(doc_settings),
        ocr=build_ocr(),
    )


async def active_job(session: AsyncSession, version_id: str) -> ProcessingJob | None:
    return (await session.execute(
        select(ProcessingJob).where(
            ProcessingJob.kind == KIND,
            ProcessingJob.document_version_id == version_id,
            ProcessingJob.state.in_(_ACTIVE),
        ))).scalar_one_or_none()


async def enqueue_version_job(session: AsyncSession, version_id: str) -> ProcessingJob | None:
    """Stage the next-stage job for a version (flush only; caller commits).

    Idempotent: at most one queued/running job exists per version. Returns None
    when the version needs no further processing."""
    version = await session.get(PrivateDocumentVersion, version_id, populate_existing=True)
    if version is None or version.state not in _NEEDS_JOB or version.superseded \
            or version.retention_state != "retained":
        return None
    existing = await active_job(session, version_id)
    if existing is not None:
        return existing
    try:
        async with session.begin_nested():
            job = ProcessingJob(kind=KIND, document_version_id=version_id)
            session.add(job)
            await session.flush()
    except IntegrityError:
        return await active_job(session, version_id)
    return job


async def pending_dispatch_job_id(session: AsyncSession, version_id: str) -> str | None:
    """The queued, not yet dispatched job for a version (for post-commit dispatch)."""
    job = await active_job(session, version_id)
    if job is None or job.state != "queued" or job.dispatched_at is not None:
        return None
    return job.id


async def process(session: AsyncSession, claim: Claim) -> dict[str, str | None]:
    """Run one claimed document job. Imports are local: the processor imports us."""
    from app.workers import processor

    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    if job is None or job.document_version_id is None:
        raise processor.StaleJobLeaseError(f"job {claim.job_id} no longer exists")
    providers = build_providers()
    result = await pipeline.process_version(
        session, job.document_version_id, settings=providers.settings,
        storage=providers.storage, scanner=providers.scanner, ocr=providers.ocr)

    outcome = result.outcome
    reason = result.reason
    blocked = outcome == "blocked"
    version = await session.get(PrivateDocumentVersion, job.document_version_id,
                                populate_existing=True)
    if outcome == "advanced" and version is not None and version.state == states.QUARANTINED:
        # A scanner error leaves the version quarantined: wait, never loop.
        blocked, reason = True, reason or "scan_error"
    if blocked:
        await processor.release_after_failure(
            session, claim, error=f"blocked:{reason or 'unavailable'}", refund_attempt=True)
        return {"outcome": "blocked", "reason": reason, "state": version.state if version else None}

    summary: dict[str, str | None] = {
        "outcome": outcome, "reason": reason, "state": version.state if version else None}
    await processor.stage_completion(session, claim, state="done", outcome=summary, error=None)
    if (outcome == "advanced" and version is not None
            and version.state in states.MODEL_ELIGIBLE):
        # Scanned and read: a clean upload is relied on as uploaded, and its
        # key facts are read out as suggestions for the person to confirm.
        from app.documents import readings, work
        from app.services import task_service

        await readings.ensure_default_reading(session, version)
        try:
            # Best effort: a document is usable without its key facts, and the
            # person can ask for them again from the review screen.
            async with session.begin_nested():
                key_facts = await work.enqueue_key_facts(session, version)
        except (task_service.TaskOwnershipError, task_service.TaskStateError,
                service.DocumentNotFound):
            key_facts = None
        if key_facts is not None:
            summary["work_job_id"] = key_facts.id
    if outcome == "advanced" and version is not None and version.state in _NEEDS_JOB:
        nxt = await enqueue_version_job(session, version.id)
        if nxt is not None:
            summary["next_job_id"] = nxt.id
    await session.commit()
    return summary
