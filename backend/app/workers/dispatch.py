"""Wake dispatch for durable processing jobs (D20, D30, D35).

The ``processing_jobs`` row is the source of truth. The API commits the request
and its job in one transaction, THEN dispatches a wake naming that job id. The
wake only tells the private worker service which job to claim; the worker
re-reads everything from the database under a fenced lease.

Outbox semantics:
- A wake is named ``job-<job_id>-<dispatch_seq>``. Retrying an unconfirmed wake
  reuses the name, so Cloud Tasks deduplicates a dispatch that was created but
  whose acknowledgement was lost (``AlreadyExists`` counts as dispatched).
- ``dispatched_at`` is set only when the wake is confirmed created (guarded on
  ``dispatch_seq``). A failure records ``dispatch_error`` and leaves the job
  queued; it never fails or rolls back the user's committed request.
- ``reconcile`` (called by Cloud Scheduler via the worker service) re-dispatches
  jobs that were never dispatched, whose confirmed wake went stale, or whose
  lease expired. It bumps ``dispatch_seq`` when a confirmed wake is superseded,
  so the replacement wake gets a fresh name. It is bounded per call.

Dispatchers:
- ``CloudTasksDispatcher``: HTTP task on the configured europe-west1 queue with
  an OIDC token for the configured service account and audience, a dispatch
  deadline (P0: 360 s) and optional ``schedule_time`` for later timer wakes.
- ``LocalHttpDispatcher``: development only; POSTs to a locally running worker
  and waits for it. Refused in production.
- No dispatcher configured: ``get_dispatcher`` returns None, jobs stay queued
  and the capability report states "worker dispatch is not configured".
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Literal, Protocol

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.telemetry import exception_name, record_failure
from app.services.task_service import database_time
from app.workers.auth import dev_auth_enabled, mint_dev_invoker_token

PROCESS_JOB_PATH = "/tasks/process-job"
PROCESS_OUTBOX_PATH = "/tasks/process-outbox"
RECONCILE_PATH = "/tasks/reconcile"
NOT_CONFIGURED = "worker dispatch is not configured"

DispatchStatus = Literal["created", "duplicate"]


class DispatchError(RuntimeError):
    """The wake could not be dispatched (retry later via reconcile)."""


@dataclass(frozen=True)
class Wake:
    job_id: str
    seq: int
    schedule_time: datetime | None = None

    @property
    def name(self) -> str:
        return f"job-{self.job_id}-{self.seq}"

    @property
    def path(self) -> str:
        return PROCESS_JOB_PATH

    def body(self) -> bytes:
        # Only the job id travels; the worker reads everything else from the DB.
        return json.dumps({"job_id": self.job_id}).encode()


@dataclass(frozen=True)
class OutboxWake:
    event_id: str
    seq: int
    schedule_time: datetime | None = None

    @property
    def name(self) -> str:
        return f"outbox-{self.event_id}-{self.seq}"

    @property
    def path(self) -> str:
        return PROCESS_OUTBOX_PATH

    def body(self) -> bytes:
        # Only the outbox event id travels; the worker re-reads & rechecks DB state.
        return json.dumps({"event_id": self.event_id}).encode()


class WorkerDispatcher(Protocol):
    mode: str

    async def dispatch(self, wake: Wake | OutboxWake) -> DispatchStatus: ...


@dataclass(frozen=True)
class DispatchCapability:
    state: Literal["configured", "not_configured", "refused"]
    mode: str
    detail: str
    missing: tuple[str, ...] = ()


def dispatch_capability(settings: Settings) -> DispatchCapability:
    mode = settings.worker_dispatch_mode
    if mode == "none":
        return DispatchCapability("not_configured", mode, NOT_CONFIGURED,
                                  ("WORKER_DISPATCH_MODE",))
    missing: list[str] = []
    if not settings.worker_service_url:
        missing.append("WORKER_SERVICE_URL")
    if not settings.worker_tasks_service_account:
        missing.append("WORKER_TASKS_SERVICE_ACCOUNT")
    if mode == "local_http":
        if settings.environment == "production":
            return DispatchCapability("refused", mode,
                                      "the development dispatcher is refused in production")
        if not dev_auth_enabled(settings):
            missing.append("WORKER_DEV_AUTH_SECRET")
    else:  # cloud_tasks
        if not settings.effective_cloud_tasks_project:
            missing.append("CLOUD_TASKS_PROJECT or GCP_PROJECT_ID")
        if not settings.cloud_tasks_location:
            missing.append("CLOUD_TASKS_LOCATION")
        if not settings.cloud_tasks_queue:
            missing.append("CLOUD_TASKS_QUEUE")
        if not settings.effective_worker_audience:
            missing.append("WORKER_OIDC_AUDIENCE or WORKER_SERVICE_URL")
    if missing:
        return DispatchCapability("not_configured", mode,
                                  f"{NOT_CONFIGURED}: missing " + ", ".join(missing),
                                  tuple(missing))
    if mode == "cloud_tasks":
        detail = (f"Cloud Tasks queue {settings.cloud_tasks_queue} in "
                  f"{settings.cloud_tasks_location}; live access not verified")
    else:
        detail = "local development worker over HTTP"
    return DispatchCapability("configured", mode, detail)


class CloudTasksDispatcher:
    """Creates authenticated Cloud Tasks HTTP tasks targeting the worker."""

    mode = "cloud_tasks"

    def __init__(self, settings: Settings, *, client: Any = None) -> None:
        self._settings = settings
        self._client = client
        self.queue_path = (
            f"projects/{settings.effective_cloud_tasks_project}/locations/"
            f"{settings.cloud_tasks_location}/queues/{settings.cloud_tasks_queue}"
        )

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import tasks_v2

            self._client = tasks_v2.CloudTasksAsyncClient()
        return self._client

    def build_task(self, wake: Wake | OutboxWake) -> Any:
        from google.cloud import tasks_v2
        from google.protobuf import duration_pb2, timestamp_pb2

        s = self._settings
        target_path = getattr(wake, "path", PROCESS_JOB_PATH)
        task = tasks_v2.Task(
            name=f"{self.queue_path}/tasks/{wake.name}",
            http_request=tasks_v2.HttpRequest(
                http_method=tasks_v2.HttpMethod.POST,
                url=s.worker_service_url.rstrip("/") + target_path,
                headers={"Content-Type": "application/json"},
                body=wake.body(),
                oidc_token=tasks_v2.OidcToken(
                    service_account_email=s.worker_tasks_service_account,
                    audience=s.effective_worker_audience,
                ),
            ),
            dispatch_deadline=duration_pb2.Duration(
                seconds=s.cloud_tasks_dispatch_deadline_seconds
            ),
        )
        if wake.schedule_time is not None:
            ts = timestamp_pb2.Timestamp()
            ts.FromDatetime(wake.schedule_time.astimezone(UTC))
            task.schedule_time = ts
        return task

    async def dispatch(self, wake: Wake | OutboxWake) -> DispatchStatus:
        from google.api_core import exceptions as gexc

        task = self.build_task(wake)
        try:
            await self._get_client().create_task(
                parent=self.queue_path, task=task,
                timeout=self._settings.worker_dispatch_timeout_seconds,
            )
        except gexc.AlreadyExists:
            return "duplicate"  # this wake name already exists: deduplicated
        except gexc.GoogleAPIError as exc:
            raise DispatchError(f"Cloud Tasks create_task failed: {exc.__class__.__name__}") \
                from exc
        return "created"


class LocalHttpDispatcher:
    """DEVELOPMENT ONLY. POSTs the wake to a locally running worker service and
    waits for it to finish (unlike Cloud Tasks, the caller blocks while the
    worker processes the job). Refused in production. Cannot schedule future
    wakes; a future ``schedule_time`` is an error, never silently sent now."""

    mode = "local_http"

    def __init__(self, settings: Settings, *, transport: Any = None) -> None:
        if settings.environment == "production":
            raise RuntimeError("the development worker dispatcher is refused in production")
        self._settings = settings
        self._transport = transport

    async def dispatch(self, wake: Wake | OutboxWake) -> DispatchStatus:
        import httpx

        if wake.schedule_time is not None and wake.schedule_time > datetime.now(UTC):
            raise DispatchError("the local development dispatcher cannot schedule future wakes")
        s = self._settings
        token = mint_dev_invoker_token(s)
        target_path = getattr(wake, "path", PROCESS_JOB_PATH)
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=s.worker_request_timeout_seconds
            ) as client:
                resp = await client.post(
                    s.worker_service_url.rstrip("/") + target_path,
                    content=wake.body(),
                    headers={"Authorization": f"Bearer {token}",
                             "Content-Type": "application/json"},
                )
        except httpx.HTTPError as exc:
            raise DispatchError(f"local worker unreachable: {exc.__class__.__name__}") from exc
        if resp.status_code // 100 != 2:
            raise DispatchError(f"local worker answered {resp.status_code}")
        return "created"


def build_dispatcher(settings: Settings) -> WorkerDispatcher | None:
    """Return the configured dispatcher, or None when dispatch is not
    configured. Raises if the development dispatcher is selected in production."""
    if settings.worker_dispatch_mode == "local_http" and settings.environment == "production":
        raise RuntimeError("the development worker dispatcher is refused in production")
    cap = dispatch_capability(settings)
    if cap.state != "configured":
        return None
    if settings.worker_dispatch_mode == "cloud_tasks":
        return CloudTasksDispatcher(settings)
    return LocalHttpDispatcher(settings)


@lru_cache
def get_dispatcher() -> WorkerDispatcher | None:
    return build_dispatcher(get_settings())


DispatchOutcome = Literal[
    "dispatched", "duplicate", "already_dispatched", "not_needed", "not_configured", "failed"
]


async def dispatch_job(
    session: AsyncSession,
    dispatcher: WorkerDispatcher | None,
    job_id: str,
    *,
    schedule_time: datetime | None = None,
) -> DispatchOutcome:
    """Dispatch the current wake for an already COMMITTED job. Never raises: a
    failure is recorded on the job, which stays queued for reconcile."""
    if dispatcher is None:
        return "not_configured"
    try:
        row = (await session.execute(
            text("SELECT dispatch_seq, state, dispatched_at FROM processing_jobs WHERE id = :id"),
            {"id": job_id},
        )).first()
        # End the read transaction before the network call. commit (not
        # rollback) so the caller's loaded objects are not expired.
        await session.commit()
    except Exception as exc:  # noqa: BLE001 - never fail the caller's committed request
        record_failure("dispatch_lookup", exc, record_id=job_id)
        return "failed"
    if row is None or row.state not in ("queued", "running"):
        return "not_needed"
    if row.dispatched_at is not None:
        return "already_dispatched"
    wake = Wake(job_id=job_id, seq=row.dispatch_seq, schedule_time=schedule_time)
    try:
        status = await dispatcher.dispatch(wake)
    except Exception as exc:  # noqa: BLE001 - recorded, recovered by reconcile
        record_failure("dispatch_send", exc, record_id=job_id)
        await _record_dispatch(session, wake, error=exception_name(exc))
        return "failed"
    await _record_dispatch(session, wake, error=None)
    return "dispatched" if status == "created" else "duplicate"


async def _record_dispatch(session: AsyncSession, wake: Wake, *, error: str | None) -> None:
    try:
        await session.execute(
            text(
                "UPDATE processing_jobs SET dispatch_attempts = dispatch_attempts + 1, "
                "  dispatched_at = CASE WHEN :ok THEN now() ELSE dispatched_at END, "
                "  dispatch_error = :err "
                "WHERE id = :id AND dispatch_seq = :seq"
            ),
            {"ok": error is None, "err": error, "id": wake.job_id, "seq": wake.seq},
        )
        await session.commit()
    except Exception as exc:  # noqa: BLE001 - an unrecorded success is re-sent under the same name
        record_failure("dispatch_record", exc, record_id=wake.job_id)
        try:
            await session.rollback()
        except Exception as rollback_error:  # noqa: BLE001 -- committed job is recovered later
            record_failure("dispatch_rollback", rollback_error, record_id=wake.job_id)


@dataclass
class ReconcileReport:
    examined: int = 0
    dispatched: int = 0
    duplicates: int = 0
    failed: int = 0
    exhausted: int = 0
    job_ids: list[str] = field(default_factory=list)


async def reconcile(
    session: AsyncSession,
    dispatcher: WorkerDispatcher,
    *,
    settings: Settings,
    max_attempts: int,
    limit: int | None = None,
    now: datetime | None = None,
) -> ReconcileReport:
    """One bounded recovery sweep (replaces the old polling loop)."""
    now = now or await database_time(session)
    limit = limit or settings.worker_reconcile_batch_limit
    stale_before = now - timedelta(seconds=settings.worker_redispatch_after_seconds)
    report = ReconcileReport()

    # Exhaustion closes task-bound work through its negative step ledger. No
    # model call or outward effect is repeated to produce a failure status.
    from app.services.worker_failure import reconcile_exhausted

    exhausted: list[str] = list((await session.execute(text(
        "SELECT id FROM processing_jobs WHERE attempts>=:max AND (state='queued' "
        " OR (state='running' AND lease_expires_at<clock_timestamp())) "
        "ORDER BY created_at, id LIMIT :limit",
    ), {"max": max_attempts, "limit": limit})).scalars())
    await session.commit()
    for job_id in exhausted:
        report.exhausted += await reconcile_exhausted(session, job_id, max_attempts=max_attempts)

    rows = (await session.execute(
        text(
            "SELECT id, dispatched_at FROM processing_jobs "
            "WHERE attempts < :max AND ("
            "  (state = 'queued' AND (dispatched_at IS NULL OR dispatched_at < :stale)) "
            "  OR (state = 'running' AND lease_expires_at < :now AND (dispatched_at IS NULL "
            "      OR dispatched_at < lease_expires_at OR dispatched_at < :stale))) "
            "ORDER BY created_at LIMIT :limit FOR UPDATE SKIP LOCKED"
        ),
        {"max": max_attempts, "stale": stale_before, "now": now, "limit": limit},
    )).all()
    superseded = [r.id for r in rows if r.dispatched_at is not None]
    if superseded:
        # A confirmed wake that went stale or whose lease expired is replaced
        # by a new wake name; an unconfirmed wake keeps its name (dedupe).
        await session.execute(
            text(
                "UPDATE processing_jobs SET dispatch_seq = dispatch_seq + 1, "
                "  dispatched_at = NULL WHERE id IN :ids"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": superseded},
        )
    await session.commit()

    report.examined = len(rows)
    for r in rows:
        outcome = await dispatch_job(session, dispatcher, r.id)
        report.job_ids.append(r.id)
        if outcome == "dispatched":
            report.dispatched += 1
        elif outcome in ("duplicate", "already_dispatched"):
            report.duplicates += 1
        elif outcome == "failed":
            report.failed += 1
    return report


async def dispatch_outbox(
    session: AsyncSession,
    dispatcher: WorkerDispatcher | None,
    event_id: str,
    *,
    schedule_time: datetime | None = None,
) -> DispatchOutcome:
    """Dispatch a wake for an already COMMITTED outbox row. Never raises: a
    failure is recorded on the row, which stays pending for reconcile."""
    if dispatcher is None:
        return "not_configured"
    try:
        row = (await session.execute(
            text(
                "SELECT dispatch_seq, status, dispatched_at "
                "FROM outbox_events WHERE id = :id"
            ),
            {"id": event_id},
        )).first()
        await session.commit()
    except Exception as exc:  # noqa: BLE001 - never fail the caller's committed step
        record_failure("outbox_dispatch_lookup", exc, record_id=event_id)
        return "failed"
    if row is None or row.status not in ("pending", "dispatching", "reconciliation_required"):
        return "not_needed"
    if row.dispatched_at is not None:
        return "already_dispatched"
    wake = OutboxWake(event_id=event_id, seq=row.dispatch_seq, schedule_time=schedule_time)
    try:
        status = await dispatcher.dispatch(wake)
    except Exception as exc:  # noqa: BLE001 - recorded, recovered by reconcile
        record_failure("outbox_dispatch_send", exc, record_id=event_id)
        await _record_outbox_dispatch(session, wake, error=exception_name(exc))
        return "failed"
    await _record_outbox_dispatch(session, wake, error=None)
    return "dispatched" if status == "created" else "duplicate"


async def _record_outbox_dispatch(
    session: AsyncSession, wake: OutboxWake, *, error: str | None,
) -> None:
    try:
        await session.execute(
            text(
                "UPDATE outbox_events SET dispatch_attempts = dispatch_attempts + 1, "
                "  dispatched_at = CASE WHEN :ok THEN now() ELSE dispatched_at END, "
                "  dispatch_error = :err "
                "WHERE id = :id AND dispatch_seq = :seq"
            ),
            {"ok": error is None, "err": error, "id": wake.event_id, "seq": wake.seq},
        )
        await session.commit()
    except Exception as exc:  # noqa: BLE001 - unrecorded success re-sends under same name
        record_failure("outbox_dispatch_record", exc, record_id=wake.event_id)
        try:
            await session.rollback()
        except Exception as rollback_error:  # noqa: BLE001 -- committed row is recovered later
            record_failure("outbox_dispatch_rollback", rollback_error, record_id=wake.event_id)


async def reconcile_outbox_wakes(
    session: AsyncSession,
    dispatcher: WorkerDispatcher,
    *,
    settings: Settings,
    limit: int | None = None,
    now: datetime | None = None,
) -> ReconcileReport:
    """Bounded wake re-dispatch for pending outbox rows whose wake was missed or went stale."""
    from app.services.outbox_dispatch import MAX_OUTBOX_ATTEMPTS

    now = now or await database_time(session)
    limit = limit or settings.worker_reconcile_batch_limit
    stale_before = now - timedelta(seconds=settings.worker_redispatch_after_seconds)
    report = ReconcileReport()

    rows = (await session.execute(
        text(
            "SELECT id, dispatched_at FROM outbox_events "
            "WHERE status = 'pending' AND attempts < :max "
            "  AND (dispatched_at IS NULL OR dispatched_at < :stale) "
            "ORDER BY created_at, id LIMIT :limit FOR UPDATE SKIP LOCKED"
        ),
        {"max": MAX_OUTBOX_ATTEMPTS, "stale": stale_before, "limit": limit},
    )).all()
    superseded = [r.id for r in rows if r.dispatched_at is not None]
    if superseded:
        await session.execute(
            text(
                "UPDATE outbox_events SET dispatch_seq = dispatch_seq + 1, "
                "  dispatched_at = NULL WHERE id IN :ids"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": superseded},
        )
    await session.commit()

    report.examined = len(rows)
    for r in rows:
        outcome = await dispatch_outbox(session, dispatcher, r.id)
        report.job_ids.append(r.id)
        if outcome == "dispatched":
            report.dispatched += 1
        elif outcome in ("duplicate", "already_dispatched"):
            report.duplicates += 1
        elif outcome == "failed":
            report.failed += 1
    return report
