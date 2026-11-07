"""Worker lease acquisition with monotonic fencing tokens (R12, R22).

A worker must hold a current lease to act on a task. Acquiring a lease bumps the
fencing token monotonically; any previously-held token is now stale and its
guarded step commits will fail closed (see services/durable_step).

This is what makes restart recovery safe: when a replacement worker picks up a
task, it acquires a fresh higher token. If the original worker wakes late and
tries to commit under its old token, the guarded UPDATE affects zero rows.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services import task_service
from app.services.task_service import EXECUTABLE


@dataclass(frozen=True)
class Lease:
    task_id: str
    fencing_token: int
    state_revision: int
    expires_at: datetime


class LeaseUnavailableError(RuntimeError):
    """The task is cancelled, terminal, or otherwise not leasable."""


async def acquire_lease(session: AsyncSession, task_id: str) -> Lease:
    """Acquire an absent/expired lease; never take over a live worker.

    Returns the new token and the current state revision the worker must use as
    its expected_state_revision on the next guarded step. Use a short lease-only
    transaction; application output belongs in commit_step, never this commit.
    """
    if session.new or session.deleted or any(session.is_modified(row) for row in session.dirty):
        await session.rollback()
        raise LeaseUnavailableError("lease acquisition requires a clean transaction")
    try:
        with session.no_autoflush:
            chain = await task_service.validate_task(session, task_id, lock=True)
            if chain[0].mandate_id:
                await task_service.validate_task(session, task_id, lock=True, permissions=True)
        deadlines = [row.expires_at for row in chain if row.expires_at is not None]
    except task_service.TaskLimitError as exc:
        await session.rollback()
        await task_service.stop_for_limit(session, exc)
        raise LeaseUnavailableError(str(exc)) from exc
    except (task_service.TaskStateError, task_service.TaskOwnershipError) as exc:
        await session.rollback()
        raise LeaseUnavailableError(str(exc)) from exc
    lease = await _claim(session, task_id, deadlines)
    await session.commit()
    return lease


async def stage_lease(
    session: AsyncSession, task_id: str, *, permissions: bool,
) -> Lease:
    """Acquire a timed lease inside the caller's guarded application transaction."""
    if session.new or session.deleted or any(session.is_modified(row) for row in session.dirty):
        raise LeaseUnavailableError("lease acquisition requires a clean transaction")
    chain = await task_service.validate_task(
        session, task_id, lock=True, permissions=permissions,
    )
    deadlines = [row.expires_at for row in chain if row.expires_at is not None]
    return await _claim(session, task_id, deadlines)


async def _claim(
    session: AsyncSession, task_id: str, deadlines: list[datetime],
) -> Lease:
    # Bound state array: unknown or stopped states never acquire a lease.
    row = (
        await session.execute(
            text(
                "UPDATE durable_tasks "
                "SET lease_fencing_token = lease_fencing_token + 1, "
                " lease_expires_at = LEAST(:deadline, clock_timestamp() + "
                " make_interval(secs => :seconds)) "
                "WHERE id = :tid "
                "  AND cancel_requested = false "
                "  AND budget_wait_id IS NULL "
                "  AND state = ANY(:executable) "
                "  AND (lease_expires_at IS NULL OR lease_expires_at <= clock_timestamp()) "
                "  AND LEAST(:deadline, clock_timestamp() + "
                "      make_interval(secs => :seconds)) > clock_timestamp() "
                "RETURNING lease_fencing_token, state_revision, lease_expires_at"
            ).execution_options(autoflush=False),
            {"tid": task_id, "executable": sorted(EXECUTABLE),
             "deadline": min(deadlines) if deadlines else None,
             "seconds": get_settings().worker_lease_seconds},
        )
    ).first()
    if row is None:
        await session.rollback()
        raise LeaseUnavailableError(f"task {task_id} is not leasable")
    return Lease(task_id=task_id, fencing_token=row[0], state_revision=row[1], expires_at=row[2])


async def request_cancel(session: AsyncSession, task_id: str) -> None:
    """Owner-scoped cancellation (R22 / docs/08 §8).

    Control authority is independent of any mandate. Sets the cancel flag; the
    guarded step and dispatch both check it and refuse to proceed.
    """
    from app.services import task_service

    task = await task_service.load_task(session, task_id)
    await task_service.cancel(session, task_id=task_id, owner_user_id=task.owner_user_id)
