"""Private worker service (D30, D35): a separate ASGI app from the API.

Deploy as its own Cloud Run Service in europe-west1 with no unauthenticated
access, min-instances=0 and a 300 s request timeout:
``gunicorn app.workers.service:app -k uvicorn.workers.UvicornWorker``.

Endpoints (both require an authenticated invoker; see app/workers/auth.py):
- ``POST /tasks/process-job`` {"job_id"}: Cloud Tasks wake for one job. Claims
  that job with a fenced lease, runs one bounded step within the application
  step budget (P0: 240 s) and commits through the guarded completion.
  2xx: processed, already completed, unknown job, attempts exhausted, or leased
  by another live worker (no duplicate work). 503: transient failure, the lease
  is released so the Cloud Tasks retry reclaims the job.
- ``POST /tasks/reconcile``: Cloud Scheduler sweep re-dispatching missed or
  expired wakes, bounded per call. 503 if dispatch is not configured.

Durable state lives in Cloud SQL; the request ends after the step commits. A
request timeout is not treated as cancellation of an in-flight effect: the
step's database writes are uncommitted until the guarded completion succeeds.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from functools import lru_cache
from typing import Any

from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.deployment import require_deployment_settings
from app.core.problem import Problem
from app.core.response_headers import PrivateResponseHeaders
from app.core.telemetry import RequestEvents, exception_name, record_failure
from app.db.lifecycle import database_lifespan
from app.db.session import get_session
from app.llm.base import ModelBudgetBusy, ModelProvider
from app.llm.factory import get_provider
from app.models.durable import ProcessingJob
from app.services import outbox_dispatch, task_projection, task_service
from app.workers import dispatch as dispatch_svc
from app.workers import processor
from app.workers.auth import (
    Invoker,
    InvokerAuthError,
    InvokerAuthUnavailableError,
    InvokerVerifier,
)


class ProcessJobRequest(BaseModel):
    job_id: str = Field(min_length=1, max_length=64)


class ProcessOutboxRequest(BaseModel):
    event_id: str = Field(min_length=1, max_length=64)


class ReconcileRequest(BaseModel):
    limit: int | None = Field(default=None, ge=1, le=500)


@lru_cache
def get_outbox_registry() -> outbox_dispatch.DestinationRegistry:
    return outbox_dispatch.DestinationRegistry()


@lru_cache
def get_invoker_verifier() -> InvokerVerifier:
    return InvokerVerifier(get_settings())


async def require_invoker(
    authorization: str | None = Header(default=None),
    verifier: InvokerVerifier = Depends(get_invoker_verifier),
) -> Invoker:
    try:
        return await verifier.verify(authorization)
    except InvokerAuthError as exc:
        code = "forbidden" if exc.status_code == 403 else "unauthorized"
        raise Problem(exc.status_code, code, exc.reason) from exc
    except InvokerAuthUnavailableError as exc:
        raise Problem(503, "auth_unavailable", str(exc), retryable=True) from exc


def _ok(result: str, job: ProcessingJob | None = None, **extra: object) -> JSONResponse:
    body: dict[str, object] = {"result": result}
    if job is not None:
        body.update(job_id=job.id, state=job.state)
    body.update(extra)
    return JSONResponse(status_code=200, content=body)


async def process_job_request(
    session: AsyncSession, provider: ModelProvider, settings: Settings, job_id: str
) -> JSONResponse:
    job = await session.get(ProcessingJob, job_id)
    if job is None:
        # Jobs commit before their wake is dispatched, so a retry cannot help.
        return _ok("unknown_job", job_id=job_id)
    if job.state in ("done", "failed"):
        await task_projection.recover_job(session, job_id)
        await session.refresh(job)
        return _ok("already_completed", job)
    if job.state in ("paused", "cancelled"):
        return _ok(job.state, job)
    claim = await processor.claim_job(session, job_id)
    if claim is None:
        await session.refresh(job)
        if job.state in ("paused", "cancelled"):
            return _ok(job.state, job)
        if job.state in ("done", "failed"):
            return _ok("already_completed", job)
        if job.attempts >= processor.MAX_ATTEMPTS:
            return _ok("attempts_exhausted", job)
        if job.state == "queued":
            if await processor.task_lease_held(session, job_id):
                # Another job of the same task is running. A 2xx would drop this
                # wake and leave the job to the slow reconcile sweep, so ask the
                # queue to deliver it again. 409, not 429/503: this is ordinary
                # ordering, and those two also make Cloud Tasks slow the queue.
                return JSONResponse(status_code=409, content={
                    "result": "task_busy", "job_id": job_id, "state": "queued",
                    "retryable": True})
            # The holder may have finished between the two reads.
            claim = await processor.claim_job(session, job_id)
    if claim is None:
        await session.refresh(job)
        return _ok("leased_elsewhere", job)
    try:
        outcome = await asyncio.wait_for(
            processor.process(session, provider, claim),
            timeout=settings.worker_step_budget_seconds,
        )
    except processor.StaleJobLeaseError:
        # Our outputs rolled back; another worker holds the newer lease.
        return _ok("superseded", job_id=job_id)
    except Exception as exc:  # noqa: BLE001 - transient: release and let Cloud Tasks retry
        error = exception_name(exc)
        if isinstance(exc, TimeoutError):
            error = "step budget exceeded"
        record_failure("worker_step", exc, record_id=job_id)
        busy = isinstance(exc, ModelBudgetBusy) and exc.retryable
        try:
            # A cancelled step may leave this session mid-statement: never reuse it.
            async with async_sessionmaker(session.bind, expire_on_commit=False)() as fresh:
                state = await processor.release_after_failure(
                    fresh, claim, error=error, refund_attempt=busy)
        except Exception as release_error:  # noqa: BLE001 - reconcile re-wakes the job
            record_failure("worker_release", release_error, record_id=job_id)
            state = "running"
        if state == "failed":
            return _ok("attempts_exhausted", job_id=job_id, state="failed")
        if state is None:
            return _ok("superseded", job_id=job_id)
        return JSONResponse(
            status_code=503,
            content={"result": "retry", "job_id": job_id, "retryable": True, "error": error},
        )
    if outcome.get("outcome") == "blocked":
        # A document stage whose provider is unavailable: the job is back in
        # `queued` (attempt refunded); only the reconcile sweep wakes it again.
        return _ok("waiting", job_id=job_id, state="queued", reason=outcome.get("reason"))
    return _ok("processed", job_id=job_id, state="done" if outcome.get("outcome") != "failed"
               else "failed", outcome=outcome.get("outcome"))


async def deliver_held_request_outbox(
    session: AsyncSession,
    *,
    event_id: str,
) -> dict[str, Any]:
    """Process one `held_request_release` outbox row inside the caller's transaction.

    Marks the outbox row delivered (or cancelled if terminal/gate closed) and
    returns any newly created `job_id` so the caller can commit and wake it.
    """
    from sqlalchemy import select

    from app.models.durable import OutboxEvent
    from app.services import held_requests

    event = (
        await session.execute(
            select(OutboxEvent)
            .where(OutboxEvent.id == event_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if event is None:
        return {"outcome": "unknown_event", "event_id": event_id}
    if event.status in ("delivered", "cancelled", "failed", "paused"):
        return {"outcome": "already_completed", "status": event.status, "event_id": event_id}
    try:
        payload = json.loads(event.payload or "{}")
    except (TypeError, ValueError):
        event.status = "cancelled"
        event.last_error = "invalid_payload"
        await session.flush()
        return {"outcome": "cancelled", "reason": "invalid_payload", "event_id": event_id}
    held_request_id = payload.get("held_request_id") if isinstance(payload, dict) else None
    if not isinstance(held_request_id, str) or not held_request_id:
        event.status = "cancelled"
        event.last_error = "missing_held_request_id"
        await session.flush()
        return {"outcome": "cancelled", "reason": "missing_held_request_id", "event_id": event_id}

    try:
        msg, created = await held_requests.release_held_request(
            session, held_request_id=held_request_id
        )
    except held_requests.HeldRequestTerminalError as exc:
        event.status = "cancelled"
        event.last_error = str(exc)[:500]
        await session.flush()
        return {
            "outcome": "cancelled",
            "held_request_id": held_request_id,
            "reason": "terminal",
        }
    except held_requests.HeldRequestGateClosedError as exc:
        event.status = "cancelled"
        event.last_error = str(exc)[:500]
        await session.flush()
        return {
            "outcome": "gate_closed",
            "held_request_id": held_request_id,
            "reason": "gate_closed",
        }
    except held_requests.HeldRequestError as exc:
        event.status = "cancelled"
        event.last_error = str(exc)[:500]
        await session.flush()
        return {
            "outcome": "cancelled",
            "held_request_id": held_request_id,
            "reason": "not_found",
        }

    event.status = "delivered"
    await session.flush()
    job_id = await session.scalar(
        select(ProcessingJob.id)
        .where(ProcessingJob.message_id == msg.id)
        .order_by(ProcessingJob.created_at.desc(), ProcessingJob.id.desc())
        .limit(1)
    )
    return {
        "outcome": "released" if created else "already_released",
        "held_request_id": held_request_id,
        "message_id": msg.id,
        "job_id": job_id,
        "created": created,
    }


async def process_outbox_request(
    session: AsyncSession,
    registry: outbox_dispatch.DestinationRegistry,
    settings: Settings,
    event_id: str,
    dispatcher: dispatch_svc.WorkerDispatcher | None = None,
) -> JSONResponse:
    from app.models.durable import OutboxEvent
    from app.services import consultations, held_requests

    event = await session.get(OutboxEvent, event_id, populate_existing=True)
    if event is not None and event.type == held_requests.OUTBOX_TYPE_HELD_RELEASE:
        try:
            outcome = await asyncio.wait_for(
                deliver_held_request_outbox(session, event_id=event_id),
                timeout=settings.worker_step_budget_seconds,
            )
            await session.commit()
        except TimeoutError:
            await session.rollback()
            record_failure(
                "outbox_dispatch_timeout",
                TimeoutError("step budget exceeded"),
                record_id=event_id,
            )
            return JSONResponse(
                status_code=503,
                content={
                    "result": "retry",
                    "event_id": event_id,
                    "retryable": True,
                    "error": "step budget exceeded",
                },
            )
        job_id = outcome.get("job_id")
        if isinstance(job_id, str) and job_id:
            outcome["dispatch_outcome"] = await dispatch_svc.dispatch_job(
                session, dispatcher, job_id
            )
        return JSONResponse(
            status_code=200,
            content={
                "result": outcome.get("outcome", "released"),
                "event_id": event_id,
                **outcome,
            },
        )
    if event is not None and event.type == consultations.OUTBOX_TYPE_CONSULTATION_DELIVER:
        try:
            outcome = await asyncio.wait_for(
                consultations.deliver_consultation_via_outbox(
                    session, outbox_event_id=event_id
                ),
                timeout=settings.worker_step_budget_seconds,
            )
            await session.commit()
        except TimeoutError:
            await session.rollback()
            record_failure(
                "outbox_dispatch_timeout",
                TimeoutError("step budget exceeded"),
                record_id=event_id,
            )
            return JSONResponse(
                status_code=503,
                content={
                    "result": "retry",
                    "event_id": event_id,
                    "retryable": True,
                    "error": "step budget exceeded",
                },
            )
        return JSONResponse(
            status_code=200,
            content={
                "result": outcome.get("outcome", "delivered"),
                "event_id": event_id,
                **outcome,
            },
        )
    try:
        res = await asyncio.wait_for(
            outbox_dispatch.process_outbox_event(session, event_id, registry),
            timeout=settings.worker_step_budget_seconds,
        )
    except TimeoutError:
        record_failure("outbox_dispatch_timeout", TimeoutError("step budget exceeded"),
                       record_id=event_id)
        return JSONResponse(
            status_code=503,
            content={"result": "retry", "event_id": event_id, "retryable": True,
                     "error": "step budget exceeded"},
        )
    except outbox_dispatch.OutboxConflictError as exc:
        record_failure("outbox_conflict", exc, record_id=event_id)
        return JSONResponse(
            status_code=200,
            content={"result": "conflict", "event_id": event_id, "error": str(exc)},
        )
    body: dict[str, object] = {"result": res.outcome, "event_id": res.event_id}
    if res.status is not None:
        body["status"] = res.status
    if res.dispatch_identity is not None:
        body["dispatch_identity"] = res.dispatch_identity
    if res.reason is not None:
        body["reason"] = res.reason
    if res.outcome == "retry_pending":
        return JSONResponse(status_code=503, content={**body, "retryable": True})
    return JSONResponse(status_code=200, content=body)


async def _enqueue_followups(session: AsyncSession, limit: int) -> list[Any]:
    from app.services.delegation_followup import enqueue_due
    return list(await enqueue_due(session, limit=limit))


async def _reconcile_held_requests(session: AsyncSession, limit: int) -> Any:
    from app.services import held_requests

    report = await held_requests.reconcile_held_requests(session, limit=limit)
    await session.commit()
    return report


async def _reconcile_held_request_releases(
    session: AsyncSession,
    limit: int,
    *,
    dispatcher: dispatch_svc.WorkerDispatcher | None,
) -> dict[str, int]:
    from sqlalchemy import select

    from app.models.durable import OutboxEvent
    from app.services import held_requests

    pending_ids = (
        await session.execute(
            select(OutboxEvent.id)
            .where(
                OutboxEvent.type == held_requests.OUTBOX_TYPE_HELD_RELEASE,
                OutboxEvent.status == "pending",
            )
            .order_by(OutboxEvent.created_at, OutboxEvent.id)
            .limit(limit)
        )
    ).scalars().all()
    released = 0
    already_released = 0
    cancelled = 0
    gate_closed = 0
    job_ids: list[str] = []
    for eid in pending_ids:
        res = await deliver_held_request_outbox(session, event_id=eid)
        outcome = res.get("outcome")
        if outcome == "released":
            released += 1
        elif outcome == "already_released":
            already_released += 1
        elif outcome == "gate_closed":
            gate_closed += 1
        elif outcome == "cancelled":
            cancelled += 1
        job_id = res.get("job_id")
        if isinstance(job_id, str) and job_id:
            job_ids.append(job_id)
    await session.commit()
    jobs_dispatched = 0
    if dispatcher is not None:
        for job_id in job_ids:
            wake_res = await dispatch_svc.dispatch_job(session, dispatcher, job_id)
            if wake_res in ("dispatched", "duplicate"):
                jobs_dispatched += 1
    return {
        "examined": len(pending_ids),
        "released": released,
        "already_released": already_released,
        "cancelled": cancelled,
        "gate_closed": gate_closed,
        "jobs_dispatched": jobs_dispatched,
    }


async def _expire_overdue_unpaid_invoices(session: AsyncSession, _limit: int) -> int:
    from app.services import billing

    expired_ids = await billing.expire_overdue_unpaid_invoices(session)
    await session.commit()
    return len(expired_ids)


async def _expire_overdue_quotes(session: AsyncSession, _limit: int) -> int:
    from app.services import billing

    expired_ids = await billing.expire_overdue_quotes(session)
    await session.commit()
    return len(expired_ids)


async def _reconcile_matter_deletions(session: AsyncSession, limit: int) -> dict[str, int]:
    from sqlalchemy import select

    from app.documents import jobs as document_jobs
    from app.models.matter_lifecycle import MatterDeletionRequest
    from app.services import matter_lifecycle

    rows = (
        await session.execute(
            select(MatterDeletionRequest.matter_id)
            .where(MatterDeletionRequest.state == "pending")
            .order_by(MatterDeletionRequest.committed_at, MatterDeletionRequest.id)
            .limit(limit)
        )
    ).scalars().all()
    matter_ids = list(dict.fromkeys(rows))
    if not matter_ids:
        return {"examined": 0, "completed": 0, "pending": 0}
    storage = document_jobs.build_providers().storage
    completed = 0
    pending = 0
    for mid in matter_ids:
        req = await matter_lifecycle.reconcile_matter_deletion(
            session, storage, inquiry_id=mid
        )
        if req.state == "completed":
            completed += 1
        else:
            pending += 1
    return {"examined": len(matter_ids), "completed": completed, "pending": pending}


async def _reconcile_consultation_deliveries(session: AsyncSession, limit: int) -> dict[str, int]:
    from sqlalchemy import select

    from app.models.durable import OutboxEvent
    from app.services import consultations

    expired = await consultations.expire_due_consultations(session, limit=limit)
    pending_ids = (
        await session.execute(
            select(OutboxEvent.id)
            .where(
                OutboxEvent.type == consultations.OUTBOX_TYPE_CONSULTATION_DELIVER,
                OutboxEvent.status == "pending",
            )
            .order_by(OutboxEvent.created_at)
            .limit(limit)
        )
    ).scalars().all()
    delivered = 0
    cancelled = 0
    for eid in pending_ids:
        res = await consultations.deliver_consultation_via_outbox(session, outbox_event_id=eid)
        if res.get("outcome") == "delivered":
            delivered += 1
        elif res.get("outcome") == "cancelled":
            cancelled += 1
    await session.commit()
    return {"expired": expired, "delivered": delivered, "cancelled": cancelled}
async def isolated_pass(
    session: AsyncSession, name: str, errors: dict[str, str],
    run: Callable[[AsyncSession, int], Awaitable[Any]], limit: int,
) -> Any:
    """Run one reconcile pass; on failure roll back, record it and return None so
    the later passes and the dispatch sweep still run."""
    try:
        return await run(session, limit)
    except Exception as exc:  # noqa: BLE001 - recorded; the dispatch sweep must still run
        await session.rollback()
        record_failure("worker_step", exc, record_id=name)
        errors[name] = exception_name(exc)
        return None
async def research_reconcile(
    session: AsyncSession, settings: Settings, *, limit: int,
) -> dict[str, object]:
    """Gradual-publication sweep, bounded and failure-isolated: resume expired
    research waits, re-run evidence-gap plans whose jurisdiction coverage changed
    and consume the Open Alvary change feed. New jobs are dispatched by the sweep
    that follows. A failure here never blocks the rest of the reconcile."""
    from app.research import adapter, changes
    from app.research import service as research_service

    report: dict[str, object] = {
        "resumed": 0,
        "rechecked": 0,
        "changes": None,
        "held_reviews": None,
        "error": None,
    }
    try:
        now = await task_service.database_time(session)
        report["resumed"] = len(await research_service.resume_due(session, now=now, limit=limit))
        handle = adapter.get_handle()
        if handle.client is not None:
            async with handle.client as client:
                report["rechecked"] = len(await research_service.recheck_gap_plans(
                    session, client, limit=limit))
                feed = await changes.consume_changes(
                    session, client, settings=settings,
                    now=await task_service.database_time(session))
                report["changes"] = {
                    "events": feed.events, "stale": feed.stale, "withdrawn": feed.withdrawn,
                    "assessments_marked": feed.assessments_marked,
                    "bootstrapped": feed.bootstrapped}
        import importlib
        import importlib.util

        if importlib.util.find_spec("app.research.reconcile") is not None:
            research_reconcile_mod = importlib.import_module("app.research.reconcile")
            reconcile_fn = getattr(research_reconcile_mod, "reconcile_held_reviews", None)
            if reconcile_fn is not None:
                report["held_reviews"] = await reconcile_fn(
                    session, now=await task_service.database_time(session), limit=limit
                )
    except Exception as exc:  # noqa: BLE001 - recorded; the dispatch sweep must still run
        await session.rollback()
        record_failure("worker_step", exc, record_id="research_reconcile")
        report["error"] = exception_name(exc)
    return report


async def purge_deleted_originals(session: AsyncSession, *, limit: int) -> int | None:
    """Retry deleting the stored originals of deleted documents. Bounded and
    failure-isolated: returns None when it could not run, and never blocks the
    dispatch sweep that follows."""
    from app.documents import jobs as document_jobs
    from app.documents import service as document_service

    try:
        return await document_service.purge_originals(
            session, document_jobs.build_providers().storage, limit=limit)
    except Exception as exc:  # noqa: BLE001 - recorded; the dispatch sweep must still run
        await session.rollback()
        record_failure("worker_step", exc, record_id="purge_deleted_originals")
        return None


def create_worker_app() -> FastAPI:
    settings = get_settings()
    require_deployment_settings(settings, "worker")
    app = FastAPI(title="Recourse durable worker", version="0.1.0", docs_url=None,
                  redoc_url=None, openapi_url=None, lifespan=database_lifespan)
    app.add_middleware(PrivateResponseHeaders)
    app.add_middleware(RequestEvents, component="worker", level=settings.log_level)

    @app.exception_handler(Problem)
    async def _problem_handler(_: Request, exc: Problem) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.detail)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/tasks/process-job")
    async def process_job(
        body: ProcessJobRequest,
        _invoker: Invoker = Depends(require_invoker),
        session: AsyncSession = Depends(get_session),
        provider: ModelProvider = Depends(get_provider),
        settings: Settings = Depends(get_settings),
        x_cloudtasks_queuename: str | None = Header(default=None),
        x_cloudtasks_taskname: str | None = Header(default=None),
    ) -> JSONResponse:
        # Authentication is the OIDC token above; these Cloud Tasks headers are
        # never trusted alone. When present they must name the configured queue
        # and a wake for THIS job (design: validate the expected producer).
        if (x_cloudtasks_queuename is not None and settings.cloud_tasks_queue
                and x_cloudtasks_queuename != settings.cloud_tasks_queue):
            raise Problem(403, "forbidden", "wake came from an unexpected queue")
        if (x_cloudtasks_taskname is not None
                and not x_cloudtasks_taskname.startswith(f"job-{body.job_id}-")):
            raise Problem(403, "forbidden", "wake name does not match the job")
        return await process_job_request(session, provider, settings, body.job_id)

    @app.post("/tasks/process-outbox")
    async def process_outbox(
        body: ProcessOutboxRequest,
        _invoker: Invoker = Depends(require_invoker),
        session: AsyncSession = Depends(get_session),
        registry: outbox_dispatch.DestinationRegistry = Depends(get_outbox_registry),
        settings: Settings = Depends(get_settings),
        dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
        x_cloudtasks_queuename: str | None = Header(default=None),
        x_cloudtasks_taskname: str | None = Header(default=None),
    ) -> JSONResponse:
        if (x_cloudtasks_queuename is not None and settings.cloud_tasks_queue
                and x_cloudtasks_queuename != settings.cloud_tasks_queue):
            raise Problem(403, "forbidden", "wake came from an unexpected queue")
        if (x_cloudtasks_taskname is not None
                and not x_cloudtasks_taskname.startswith(f"outbox-{body.event_id}-")):
            raise Problem(403, "forbidden", "wake name does not match the outbox event")
        return await process_outbox_request(
            session, registry, settings, body.event_id, dispatcher=dispatcher
        )

    @app.post("/tasks/reconcile")
    async def reconcile(
        body: ReconcileRequest | None = None,
        _invoker: Invoker = Depends(require_invoker),
        session: AsyncSession = Depends(get_session),
        settings: Settings = Depends(get_settings),
        dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
        registry: outbox_dispatch.DestinationRegistry = Depends(get_outbox_registry),
    ) -> JSONResponse:
        limit = (body.limit if body else None) or settings.worker_reconcile_batch_limit
        sweep_errors: dict[str, str] = {}
        from app.services import firm_domains, guest_chat, screening

        # Core durable task, projection, outbox, and held-request passes run FIRST so
        # slow external passes (DNS, Open Alvary, GCS) can never starve recovery.
        projected_steps = await task_projection.reconcile(
            session, limit=limit,
        )
        outbox_rec = await isolated_pass(
            session, "outbox_reconcile", sweep_errors,
            lambda s, n: outbox_dispatch.reconcile_outbox_rows(s, registry, limit=n), limit)
        held_reconcile = await isolated_pass(
            session, "reconcile_held_requests", sweep_errors,
            _reconcile_held_requests, limit)
        held_release_rec = await isolated_pass(
            session, "held_request_releases", sweep_errors,
            lambda s, n: _reconcile_held_request_releases(s, n, dispatcher=dispatcher), limit)
        scheduled_jobs = await isolated_pass(
            session, "delegation_followup", sweep_errors, _enqueue_followups, limit)
        expired_tasks = await isolated_pass(
            session, "expire_due_tasks", sweep_errors,
            lambda s, n: task_service.expire_due_tasks(s, limit=n), limit)
        expired_screenings = await isolated_pass(
            session, "expire_due_screenings", sweep_errors,
            lambda s, n: screening.expire_due(s, limit=n), limit)
        consultation_rec = await isolated_pass(
            session, "consultation_deliveries", sweep_errors,
            _reconcile_consultation_deliveries, limit)
        # Before the matter deletion pass, so it finishes any guest matter
        # deletion left pending in the same run.
        guest_retention = await isolated_pass(
            session, "guest_retention", sweep_errors,
            lambda s, n: guest_chat.reconcile_expired_guests(s, limit=n), limit)
        # Slower external/maintenance passes run after core recovery.
        expired_invoices = await isolated_pass(
            session, "expire_overdue_unpaid_invoices", sweep_errors,
            _expire_overdue_unpaid_invoices, limit)
        expired_quotes = await isolated_pass(
            session, "expire_overdue_quotes", sweep_errors,
            _expire_overdue_quotes, limit)
        domain_checks = await isolated_pass(
            session, "domain_recheck", sweep_errors,
            lambda s, n: firm_domains.recheck_due(s, limit=n), limit)
        research_report = await research_reconcile(
            session, settings, limit=limit)
        purged_originals = await purge_deleted_originals(
            session, limit=limit)
        matter_deletions = await isolated_pass(
            session, "reconcile_matter_deletions", sweep_errors,
            _reconcile_matter_deletions, limit)
        if dispatcher is None:
            cap = dispatch_svc.dispatch_capability(settings)
            raise Problem(503, "dispatch_not_configured", cap.detail)
        report = await dispatch_svc.reconcile(
            session, dispatcher, settings=settings, max_attempts=processor.MAX_ATTEMPTS,
            limit=body.limit if body else None,
        )
        outbox_wakes = await dispatch_svc.reconcile_outbox_wakes(
            session, dispatcher, settings=settings, limit=body.limit if body else None,
        )
        return JSONResponse(status_code=200, content={
            "examined": report.examined, "dispatched": report.dispatched,
            "duplicates": report.duplicates, "failed": report.failed,
            "exhausted": report.exhausted,
            "expired_tasks": expired_tasks,
            "expired_screenings": expired_screenings,
            "held_requests": (
                {
                    "examined": held_reconcile.examined,
                    "intents_emitted": held_reconcile.intents_emitted,
                    "terminated": held_reconcile.terminated,
                }
                if held_reconcile is not None
                else None
            ),
            "held_request_releases": held_release_rec,
            "domain_checks": domain_checks,
            "expired_invoices": expired_invoices,
            "expired_quotes": expired_quotes,
            "projected_steps": projected_steps,
            "scheduled_jobs": len(scheduled_jobs) if scheduled_jobs is not None else None,
            "sweep_errors": sweep_errors,
            "research": research_report,
            "purged_originals": purged_originals,
            "matter_deletions": matter_deletions,
            "guest_retention": guest_retention,
            "consultations": consultation_rec,
            "outbox": {
                "reconciled": (
                    {
                        "examined": outbox_rec.examined,
                        "delivered": outbox_rec.delivered,
                        "retried": outbox_rec.retried,
                        "blocked": outbox_rec.blocked,
                        "failed": outbox_rec.failed,
                        "operational_resolution": outbox_rec.operational_resolution,
                        "pending_reconciliation": outbox_rec.pending_reconciliation,
                    }
                    if outbox_rec is not None
                    else None
                ),
                "examined": outbox_wakes.examined,
                "dispatched": outbox_wakes.dispatched,
                "duplicates": outbox_wakes.duplicates,
                "failed": outbox_wakes.failed,
            },
        })

    from app.core.capabilities import log_capabilities

    log_capabilities(settings, component="worker")
    return app


app = create_worker_app()
