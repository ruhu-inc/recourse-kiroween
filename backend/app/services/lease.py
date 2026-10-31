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

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Lease:
    task_id: str
    fencing_token: int
    state_revision: int


class LeaseUnavailableError(RuntimeError):
    """The task is cancelled, terminal, or otherwise not leasable."""


_TERMINAL = ("succeeded", "failed", "cancelled", "expired")


async def acquire_lease(session: AsyncSession, task_id: str) -> Lease:
    """Acquire (or steal) the lease by bumping the fencing token.

    Returns the new token and the current state revision the worker must use as
    its expected_state_revision on the next guarded step.
    """
    # ANY(:terminal) with a bound array — no string interpolation of values.
    row = (
        await session.execute(
            text(
                "UPDATE durable_tasks "
                "SET lease_fencing_token = lease_fencing_token + 1 "
                "WHERE id = :tid "
                "  AND cancel_requested = false "
                "  AND state <> ALL(:terminal) "
                "RETURNING lease_fencing_token, state_revision"
            ),
            {"tid": task_id, "terminal": list(_TERMINAL)},
        )
    ).first()
    await session.commit()
    if row is None:
        raise LeaseUnavailableError(f"task {task_id} is not leasable")
    return Lease(task_id=task_id, fencing_token=row[0], state_revision=row[1])


async def request_cancel(session: AsyncSession, task_id: str) -> None:
    """Owner-scoped cancellation (R22 / docs/08 §8).

    Control authority is independent of any mandate. Sets the cancel flag; the
    guarded step and dispatch both check it and refuse to proceed.
    """
    await session.execute(
        text("UPDATE durable_tasks SET cancel_requested = true WHERE id = :tid"),
        {"tid": task_id},
    )
    await session.commit()
