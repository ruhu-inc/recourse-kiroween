"""Fenced, atomic application step (R22, docs/11).

The single most safety-critical routine in the runtime. One transaction:
  1. Guarded UPDATE ... RETURNING on (state_revision, lease_fencing_token).
     If it affects zero rows, the lease is stale or the revision moved on —
     the whole step rolls back.
  2. Only after the guard succeeds: budget reservation, step-ledger insert,
     and outbox intent — all in the same transaction.

A stale worker can never commit after being replaced; a reused step_id with a
changed input_hash is rejected; an exhausted budget moves the task to a terminal
state without manual cancellation.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.durable import DurableTask


def hash_payload(obj: object) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


class StaleLeaseError(RuntimeError):
    """The worker's fencing token or expected revision no longer matches."""


class StepConflictError(RuntimeError):
    """A step_id was reused with a different input_hash."""


class BudgetExhaustedError(RuntimeError):
    """A budget dimension is exhausted; the task is moved to a terminal state."""


@dataclass(frozen=True)
class StepRequest:
    task_id: str
    step_id: str
    fencing_token: int
    expected_state_revision: int
    input_hash: str
    next_state: str
    # Optional outbox intent produced by this step.
    outbox_type: str | None = None
    outbox_payload: dict[str, Any] | None = None
    outbox_idempotency_key: str | None = None
    # Message-budget cost of this step (0 for internal steps).
    message_cost: int = 0


async def commit_step(session: AsyncSession, req: StepRequest) -> None:
    """Commit one application step atomically, or raise and roll back."""
    # Reject a reused step_id whose inputs changed (idempotent replay must match).
    existing = (
        await session.execute(
            text(
                "SELECT input_hash FROM application_step_commits "
                "WHERE step_id = :step_id"
            ),
            {"step_id": req.step_id},
        )
    ).first()
    if existing is not None:
        if existing[0] != req.input_hash:
            raise StepConflictError(f"step {req.step_id} reused with changed input")
        return  # idempotent replay of an already-committed step

    # Budget check before guard mutation.
    budget = (
        await session.execute(
            select(
                DurableTask.max_messages, DurableTask.messages_used, DurableTask.cancel_requested,
            ).where(DurableTask.id == req.task_id).execution_options(autoflush=False)
        )
    ).first()
    if budget is None:
        raise StaleLeaseError("task not found")
    max_messages, messages_used, cancel_requested = budget
    if cancel_requested:
        raise StaleLeaseError("task cancellation requested")
    if messages_used + req.message_cost > max_messages:
        # Fail closed: move to a terminal state, no further dispatch.
        await session.execute(
            text(
                "UPDATE durable_tasks SET state = 'expired', state_revision = state_revision + 1 "
                "WHERE id = :tid AND lease_fencing_token = :tok AND state_revision = :rev"
            ),
            {"tid": req.task_id, "tok": req.fencing_token, "rev": req.expected_state_revision},
        )
        # Commit the terminal state BEFORE raising: the caller will roll back its
        # own transaction on the exception, which must not resurrect the task.
        await session.commit()
        raise BudgetExhaustedError("message budget exhausted; task expired")

    # 1. Guarded UPDATE ... RETURNING. Zero rows => stale lease or moved revision.
    guarded = (
        await session.execute(
            text(
                "UPDATE durable_tasks "
                "SET state = :next_state, "
                "    state_revision = state_revision + 1, "
                "    messages_used = messages_used + :cost "
                "WHERE id = :tid "
                "  AND lease_fencing_token = :tok "
                "  AND state_revision = :rev "
                "  AND cancel_requested = false "
                "RETURNING state_revision"
            ),
            {
                "next_state": req.next_state,
                "cost": req.message_cost,
                "tid": req.task_id,
                "tok": req.fencing_token,
                "rev": req.expected_state_revision,
            },
        )
    ).first()
    if guarded is None:
        raise StaleLeaseError(
            f"guard failed for task {req.task_id} "
            f"(token={req.fencing_token}, rev={req.expected_state_revision})"
        )

    # 2. Ledger insert — authoritative record of this committed step.
    await session.execute(
        text(
            "INSERT INTO application_step_commits "
            "(id, task_id, step_id, fencing_token, input_hash, state_after, "
            "created_at, updated_at) "
            "VALUES (:id, :tid, :step_id, :tok, :ih, :state_after, now(), now())"
        ),
        {
            "id": hashlib.sha256(req.step_id.encode()).hexdigest()[:32],
            "tid": req.task_id,
            "step_id": req.step_id,
            "tok": req.fencing_token,
            "ih": req.input_hash,
            "state_after": req.next_state,
        },
    )

    # 3. Outbox intent (optional), deduplicated by idempotency_key.
    if req.outbox_type and req.outbox_idempotency_key:
        payload_json = json.dumps(req.outbox_payload or {}, sort_keys=True)
        await session.execute(
            text(
                "INSERT INTO outbox_events "
                "(id, task_id, type, payload, idempotency_key, payload_hash, "
                "status, attempts, created_at, updated_at) "
                "VALUES (:id, :tid, :type, :payload, :idem, :phash, 'pending', 0, now(), now()) "
                "ON CONFLICT (idempotency_key) DO NOTHING"
            ),
            {
                "id": hashlib.sha256(req.outbox_idempotency_key.encode()).hexdigest()[:32],
                "tid": req.task_id,
                "type": req.outbox_type,
                "payload": payload_json,
                "idem": req.outbox_idempotency_key,
                "phash": hash_payload(req.outbox_payload or {}),
            },
        )

    await session.commit()
