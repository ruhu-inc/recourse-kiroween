"""Durable processing of inbound peer requests (R12, R22).

The database is the queue (D20: PostgreSQL-backed workers):
1. The API stages the inbound message AND its ProcessingJob in ONE transaction.
   A crash after the response is returned cannot lose the work. A retried send
   returns the existing message and creates no second job (unique per message).
2. After commit the API dispatches a wake (Cloud Tasks HTTP task, D35) naming
   the job. The private worker service (app/workers/service.py) claims THAT job
   and bumps a monotonic lease_token (fencing). Expired leases are reclaimable,
   so a crashed worker's job is resumed by another; the reconcile sweep
   (app/workers/dispatch.py) re-wakes jobs whose dispatch was missed or whose
   lease expired. `claim_next`/`run_once` remain for automated tests and the
   one-shot development runner only.
3. The worker runs the professional agent, which STAGES its outputs (reply
   message or review gate) without committing, then performs a guarded
   completion: UPDATE ... WHERE lease_token = :mine AND state = 'running'.
   If that affects no row the worker was replaced — everything rolls back.
   Outputs and completion therefore commit atomically, exactly once.
4. Duplicate outputs are also blocked by unique keys (reply client_message_id,
   review originating_message_id) as a second line of defence.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.llm.base import ModelProvider
from app.models.durable import ProcessingJob
from app.models.identity import AgentIdentity
from app.models.network import AgentMessage, NetworkThread
from app.services import professional_agent as pa

MAX_ATTEMPTS = 3


def lease_seconds() -> int:
    """Lease length from config (P0: 300 s). It outlasts the 240 s application
    step budget and the worker request timeout, so a live step is never taken
    over by a second worker."""
    return get_settings().worker_lease_seconds


class StaleJobLeaseError(RuntimeError):
    """This worker's lease was superseded; its work was rolled back."""


@dataclass(frozen=True)
class Claim:
    job_id: str
    lease_token: int


async def enqueue_for_message(
    session: AsyncSession,
    message: AgentMessage,
    jurisdiction: str | None,
    category: str | None = None,
) -> ProcessingJob | None:
    """Stage a job for a professional-recipient request (no commit).

    Returns the existing job on retry; None for non-professional recipients."""
    recipient = await session.get(AgentIdentity, message.recipient_agent_id)
    if recipient is None or recipient.agent_type not in ("lawyer", "firm"):
        return None
    existing = (
        await session.execute(select(ProcessingJob).where(ProcessingJob.message_id == message.id))
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    job = ProcessingJob(message_id=message.id, jurisdiction=jurisdiction, category=category)
    session.add(job)
    await session.flush()
    return job


async def claim_next(session: AsyncSession, *, now: datetime | None = None) -> Claim | None:
    """Claim the next runnable job (queued, or running with an expired lease)."""
    now = now or datetime.now(UTC)
    row = (
        await session.execute(
            text(
                "SELECT id FROM processing_jobs "
                "WHERE (state = 'queued' OR (state = 'running' AND lease_expires_at < :now)) "
                "  AND attempts < :max "
                "ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED"
            ),
            {"now": now, "max": MAX_ATTEMPTS},
        )
    ).first()
    if row is None:
        await session.rollback()
        return None
    return await _take_lease(session, row[0], now)


async def claim_job(
    session: AsyncSession, job_id: str, *, now: datetime | None = None
) -> Claim | None:
    """Claim a specific job if runnable (used by tests and targeted wake-ups)."""
    now = now or datetime.now(UTC)
    return await _take_lease(session, job_id, now)


async def _take_lease(session: AsyncSession, job_id: str, now: datetime) -> Claim | None:
    row = (
        await session.execute(
            text(
                "UPDATE processing_jobs SET state = 'running', "
                "  lease_token = lease_token + 1, attempts = attempts + 1, "
                "  lease_expires_at = :exp, updated_at = :now "
                "WHERE id = :id AND attempts < :max "
                "  AND (state = 'queued' OR (state = 'running' AND lease_expires_at < :now)) "
                "RETURNING lease_token"
            ),
            {"id": job_id, "now": now, "exp": now + timedelta(seconds=lease_seconds()),
             "max": MAX_ATTEMPTS},
        )
    ).first()
    await session.commit()
    if row is None:
        return None
    return Claim(job_id=job_id, lease_token=row[0])


async def _complete(
    session: AsyncSession, claim: Claim, *, state: str,
    outcome: dict[str, str | None] | None, error: str | None,
) -> None:
    done = (
        await session.execute(
            text(
                "UPDATE processing_jobs SET state = :state, outcome = :outcome, "
                "  error = :error, lease_expires_at = NULL, updated_at = now() "
                "WHERE id = :id AND lease_token = :tok AND state = 'running' "
                "RETURNING id"
            ),
            {"state": state, "outcome": json.dumps(outcome) if outcome else None,
             "error": error, "id": claim.job_id, "tok": claim.lease_token},
        )
    ).first()
    if done is None:
        await session.rollback()
        raise StaleJobLeaseError(f"lease {claim.lease_token} on {claim.job_id} superseded")
    await session.commit()


async def release_after_failure(session: AsyncSession, claim: Claim, *, error: str) -> str | None:
    """Fenced release after a transient failure (outputs already rolled back).

    Returns the new state: 'queued' (retryable; the next delivery reclaims it),
    'failed' (attempts exhausted; terminal), or None if this worker's lease was
    superseded (nothing changed). The job is never left holding a completed
    state for work that did not commit."""
    row = (
        await session.execute(
            text(
                "UPDATE processing_jobs SET "
                "  state = CASE WHEN attempts >= :max THEN 'failed' ELSE 'queued' END, "
                "  outcome = CASE WHEN attempts >= :max THEN :outcome ELSE outcome END, "
                "  lease_expires_at = NULL, error = :error, updated_at = now() "
                "WHERE id = :id AND lease_token = :tok AND state = 'running' "
                "RETURNING state"
            ),
            {"max": MAX_ATTEMPTS, "error": error, "id": claim.job_id, "tok": claim.lease_token,
             "outcome": json.dumps({"outcome": "failed",
                                    "reason": "processing did not complete after retries"})},
        )
    ).first()
    await session.commit()
    return row[0] if row else None


async def _record_outcome_turn(
    session: AsyncSession, *, inbound: AgentMessage, reply: pa.ProfessionalReply
) -> None:
    """Stage a timeline event turn (no commit) for the request outcome, so a
    reload shows reply/waiting/declined on the matter. Committed atomically with
    the fenced job completion; rolled back if the worker was fenced out.
    Owner-scoped to the matter owner (the initiator agent's owner)."""
    from app.services import inquiry_service as inquiry_svc

    thread = await session.get(NetworkThread, inbound.thread_id)
    if thread is None or not thread.matter_id:
        return
    initiator = await session.get(AgentIdentity, thread.initiator_agent_id)
    if initiator is None or not initiator.owner_user_id:
        return
    recipient = await session.get(AgentIdentity, inbound.recipient_agent_id)
    kind = {
        "answered": "reply",
        "review_opened": "waiting",
        "declined": "declined",
    }.get(reply.outcome, reply.outcome)
    data = {
        "outcome": reply.outcome,
        "provenance": reply.provenance,
        "recipient_agent_id": inbound.recipient_agent_id,
        "recipient_agent_type": recipient.agent_type if recipient else None,
        "reply_message_id": reply.message_id,
        "review_id": reply.review_id,
    }
    await inquiry_svc.add_turn(
        session, inquiry_id=thread.matter_id, owner_user_id=initiator.owner_user_id,
        role="event", kind=kind, text="", data=data, commit=False,
    )


async def process(
    session: AsyncSession, provider: ModelProvider, claim: Claim,
) -> dict[str, str | None]:
    """Run one claimed job; outputs and completion commit atomically."""
    job = await session.get(ProcessingJob, claim.job_id)
    if job is None:
        raise StaleJobLeaseError(f"job {claim.job_id} no longer exists")
    message = await session.get(AgentMessage, job.message_id)
    try:
        if message is None:
            raise pa.NoPublishedConfigError("originating message no longer exists")
        reply = await pa.handle_request(
            session, provider, inbound=message, jurisdiction=job.jurisdiction,
            category=job.category,
        )
    except pa.NoPublishedConfigError as exc:
        await session.rollback()
        outcome: dict[str, str | None] = {"outcome": "failed", "reason": str(exc)}
        await _complete(session, claim, state="failed", outcome=outcome, error=str(exc))
        return outcome
    outcome = {
        "outcome": reply.outcome, "provenance": reply.provenance,
        "reply_message_id": reply.message_id, "review_id": reply.review_id,
    }
    await _record_outcome_turn(session, inbound=message, reply=reply)
    await _complete(session, claim, state="done", outcome=outcome, error=None)
    return outcome


async def run_once(session: AsyncSession, provider: ModelProvider) -> dict[str, str | None] | None:
    """Claim and process one job. Returns its outcome, or None if idle.

    Automated tests and the one-shot development runner only; deployed workers
    are woken per job through the worker service."""
    claim = await claim_next(session)
    if claim is None:
        return None
    return await process(session, provider, claim)
