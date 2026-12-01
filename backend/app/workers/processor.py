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
3. Task-bound jobs acquire both task and job leases. The professional agent
   prepares text without output writes. The step transaction rechecks current
   authority and requires a guarded task UPDATE RETURNING before staging its
   reply/review, timeline event, authority receipt and job completion. A stale
   guard rolls everything back. Paid model usage remains separately accounted.
4. Duplicate outputs are also blocked by unique keys (reply client_message_id,
   review originating_message_id) as a second line of defence.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.budget import ResourceBudgetUnavailable
from app.core.config import get_settings
from app.llm.base import ModelBudgetBusy, ModelBudgetUnavailable, ModelProvider
from app.llm.task_provider import TaskModelProvider
from app.models.conversation import ConversationRequest
from app.models.durable import ProcessingJob
from app.models.identity import AgentIdentity
from app.models.network import AgentMessage, NetworkThread
from app.services import model_budget
from app.services import professional_agent as pa
from app.services import task_service as task_svc
from app.services.durable_step import StepAuthorityError
from app.services.inbox import CONTROL_TYPES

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
    if (recipient is None or recipient.agent_type not in ("lawyer", "firm")
            or message.message_type in CONTROL_TYPES):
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
    now = now or await task_svc.database_time(session)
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


# The deadlines are cast: asyncpg (production) sends parameters untyped, and
# LEAST of two untyped values is text, which cannot be compared with a time.
TASK_LEASE_SQL = (
    "UPDATE durable_tasks SET lease_fencing_token = lease_fencing_token + 1, "
    " lease_expires_at = LEAST(CAST(:deadline AS timestamptz), CAST(:expires AS timestamptz)) "
    "WHERE id = :id AND state_revision = :revision AND cancel_requested = false "
    " AND budget_wait_id IS NULL "
    " AND (lease_expires_at IS NULL OR lease_expires_at <= clock_timestamp()) "
    " AND LEAST(CAST(:deadline AS timestamptz), CAST(:expires AS timestamptz)) > clock_timestamp() "
    "RETURNING lease_fencing_token, state_revision, lease_expires_at"
)


async def claim_job(
    session: AsyncSession, job_id: str, *, now: datetime | None = None
) -> Claim | None:
    """Claim a specific job if runnable (used by tests and targeted wake-ups)."""
    now = now or await task_svc.database_time(session)
    return await _take_lease(session, job_id, now)


async def task_lease_held(session: AsyncSession, job_id: str) -> bool:
    """True while this queued job only waits for a sibling's live task lease.

    Jobs for one task run one at a time: requests sent to several professionals
    under one permission share a task, so the second wake usually arrives while
    the first job still holds the lease. That wake must be retried, not dropped.
    A stopped, cancelled or budget-waiting task is not "busy": its jobs are woken
    again by whatever resumes it."""
    row = (await session.execute(text(
        "SELECT 1 FROM processing_jobs j "
        " LEFT JOIN conversation_requests r ON j.conversation_request_id = r.id "
        " LEFT JOIN agent_messages m ON j.message_id = m.id "
        " LEFT JOIN builder_generations b ON j.builder_generation_id = b.id "
        " LEFT JOIN delegation_followups d ON j.delegation_followup_id = d.id "
        " LEFT JOIN agent_messages f ON d.origin_message_id = f.id "
        " LEFT JOIN translations tr ON j.translation_id = tr.id "
        " JOIN durable_tasks t "
        "   ON t.id = COALESCE(r.task_id, m.task_id, b.task_id, f.task_id, tr.task_id) "
        "WHERE j.id = :id AND j.state = 'queued' AND j.attempts < :max "
        "  AND t.cancel_requested = false AND t.budget_wait_id IS NULL "
        "  AND t.lease_expires_at > clock_timestamp()"
    ), {"id": job_id, "max": MAX_ATTEMPTS})).first()
    await session.rollback()
    return row is not None


async def _take_lease(session: AsyncSession, job_id: str, now: datetime) -> Claim | None:
    task_token = task_revision = None
    no_deadline = False
    job = await session.get(ProcessingJob, job_id, populate_existing=True)
    task_id = None
    if job is not None and job.kind == "delegation_followup":
        from app.models.delegation_runtime import DelegationFollowup
        scheduled = await session.get(DelegationFollowup, job.delegation_followup_id)
        scheduled_origin = (
            await session.get(AgentMessage, scheduled.origin_message_id) if scheduled else None
        )
        task_id = scheduled_origin.task_id if scheduled_origin else None
    elif job is not None and job.kind == "professional_builder":
        from app.models.builder import BuilderGeneration
        builder_request = await session.get(BuilderGeneration, job.builder_generation_id)
        task_id = builder_request.task_id if builder_request else None
    elif job is not None and job.kind == "personal_conversation":
        request = await session.get(ConversationRequest, job.conversation_request_id)
        if request is None:
            await session.rollback()
            return None
        task_id = request.task_id
    elif job is not None and job.kind == "translation":
        from app.models.translation import Translation
        translation = (await session.get(Translation, job.translation_id)
                       if job.translation_id else None)
        if translation is None or translation.task_id is None:
            await session.rollback()
            return None
        task_id = translation.task_id
    elif job is not None and job.message_id:
        origin = await session.get(AgentMessage, job.message_id)
        task_id = origin.task_id if origin else None
    if task_id is not None:
        try:
            chain = await task_svc.validate_task(session, task_id, lock=True)
        except task_svc.TaskLimitError as exc:
            await session.rollback()
            await task_svc.stop_for_limit(session, exc)
            return None
        except task_svc.TaskStateError:
            await session.rollback()
            return None
        now = await task_svc.database_time(session)
        deadlines = [t.expires_at for t in chain if t.expires_at is not None]
        # A chain with no deadline never expires on its own. Take a normal short
        # lease, then close the job as failed below (Requirement 17.4).
        no_deadline = not deadlines
        deadline = min(deadlines) if deadlines else now + timedelta(seconds=lease_seconds())
        held = (await session.execute(text(TASK_LEASE_SQL), {
            "id": task_id, "revision": chain[-1].state_revision,
            "deadline": deadline, "expires": now + timedelta(seconds=lease_seconds()),
        })).first()
        if held is None:
            await session.rollback()
            return None
        task_token, task_revision = held[0], held[1]
        expires = held[2]
    else:
        expires = now + timedelta(seconds=lease_seconds())
    row = (
        await session.execute(
            text(
                "UPDATE processing_jobs SET state = 'running', "
                "  lease_token = lease_token + 1, attempts = attempts + 1, "
                "  task_fencing_token = :task_token, task_state_revision = :task_revision, "
                "  lease_expires_at = :exp, updated_at = :now "
                "WHERE id = :id AND attempts < :max "
                "  AND (state = 'queued' OR (state = 'running' AND lease_expires_at < :now)) "
                "RETURNING lease_token"
            ),
            {"id": job_id, "now": now, "exp": expires, "max": MAX_ATTEMPTS,
             "task_token": task_token, "task_revision": task_revision},
        )
    ).first()
    if row is None:
        await session.rollback()
        return None
    await session.commit()
    claim = Claim(job_id=job_id, lease_token=row[0])
    if no_deadline:
        from app.services import worker_failure
        try:
            await worker_failure.record(
                session, claim,
                reason="needs renewed permission: this task has no deadline")
        except StaleJobLeaseError:
            await session.rollback()
        return None
    return claim


async def _complete(
    session: AsyncSession, claim: Claim, *, state: str,
    outcome: dict[str, str | None] | None, error: str | None,
) -> None:
    await stage_completion(session, claim, state=state, outcome=outcome, error=error)
    await _release_task_lease(session, claim)
    await session.commit()


async def stage_completion(
    session: AsyncSession, claim: Claim, *, state: str,
    outcome: dict[str, str | None] | None, error: str | None,
) -> None:
    """Stage the job fence in its caller's application transaction; no commit."""
    done = (
        await session.execute(
            text(
                "UPDATE processing_jobs SET state = :state, outcome = :outcome, "
                "  error = :error, lease_expires_at = NULL, updated_at = now() "
                "WHERE id = :id AND lease_token = :tok "
                "  AND (state = 'running' OR (state = 'closing' AND :state = 'failed')) "
                "  AND lease_expires_at > clock_timestamp() "
                "RETURNING id"
            ),
            {"state": state, "outcome": json.dumps(outcome) if outcome else None,
             "error": error, "id": claim.job_id, "tok": claim.lease_token},
        )
    ).first()
    if done is None:
        await session.rollback()
        raise StaleJobLeaseError(f"lease {claim.lease_token} on {claim.job_id} superseded")


async def _release_task_lease(session: AsyncSession, claim: Claim) -> None:
    await session.execute(
        text(
            "UPDATE durable_tasks SET lease_expires_at = NULL "
            "WHERE id IN (SELECT COALESCE(r.task_id, m.task_id, b.task_id, f.task_id, tr.task_id) "
            "FROM processing_jobs j "
            " LEFT JOIN conversation_requests r ON j.conversation_request_id = r.id "
            " LEFT JOIN agent_messages m ON j.message_id = m.id "
            " LEFT JOIN builder_generations b ON j.builder_generation_id = b.id "
            " LEFT JOIN delegation_followups d ON j.delegation_followup_id = d.id "
            " LEFT JOIN agent_messages f ON d.origin_message_id = f.id "
            " LEFT JOIN translations tr ON j.translation_id = tr.id "
            " WHERE j.id = :id AND j.lease_token = :token "
            " AND j.task_fencing_token = durable_tasks.lease_fencing_token)",
        ),
        {"id": claim.job_id, "token": claim.lease_token},
    )


async def release_after_failure(
    session: AsyncSession, claim: Claim, *, error: str, refund_attempt: bool = False,
) -> str | None:
    """Fenced release after a transient failure (outputs already rolled back).

    Returns the new state: 'queued' (retryable; the next delivery reclaims it),
    'failed' (attempts exhausted; terminal), or None if this worker's lease was
    superseded (nothing changed). The job is never left holding a completed
    state for work that did not commit."""
    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    if refund_attempt:
        # Capacity held by other calls is a temporary wait, not a failed attempt.
        row = (await session.execute(text(
            "UPDATE processing_jobs SET state = 'queued', lease_expires_at = NULL, "
            "  attempts = GREATEST(attempts - 1, 0), error = :error, updated_at = now() "
            "WHERE id = :id AND lease_token = :tok AND state = 'running' "
            "  AND lease_expires_at > clock_timestamp() RETURNING state"
        ), {"error": error, "id": claim.job_id, "tok": claim.lease_token})).first()
        if row:
            await _release_task_lease(session, claim)
        await session.commit()
        return row[0] if row else None
    if job is not None and job.attempts >= MAX_ATTEMPTS and job.task_fencing_token is not None:
        from app.services.worker_failure import record

        try:
            await record(session, claim, reason="processing did not complete after retries")
        except StaleJobLeaseError:
            return None
        return "failed"
    row = (
        await session.execute(
            text(
                "UPDATE processing_jobs SET "
                "  state = CASE WHEN attempts >= :max THEN 'failed' ELSE 'queued' END, "
                "  outcome = CASE WHEN attempts >= :max THEN :outcome ELSE outcome END, "
                "  lease_expires_at = NULL, error = :error, updated_at = now() "
                "WHERE id = :id AND lease_token = :tok AND state = 'running' "
                "  AND lease_expires_at > clock_timestamp() "
                "RETURNING state"
            ),
            {"max": MAX_ATTEMPTS, "error": error, "id": claim.job_id, "tok": claim.lease_token,
             "outcome": json.dumps({"outcome": "failed",
                                    "reason": "processing did not complete after retries"})},
        )
    ).first()
    if row:
        await _release_task_lease(session, claim)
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
        "prepared_private": "prepared_private",
        "held_for_human": "waiting",
        "held_for_screening": "held_for_screening",
        "declined": (
            "held_for_screening"
            if "screening_required" in reply.failed_checks
            else "declined"
        ),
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
    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    if job is None:
        raise StaleJobLeaseError(f"job {claim.job_id} no longer exists")
    if job.kind == "document_version":
        from app.documents import jobs as document_jobs
        from app.workers import dispatch

        outcome = await document_jobs.process(session, claim)
        next_job_id = outcome.pop("next_job_id", None)
        if next_job_id:
            # The next stage is committed; wake it after commit (never in the transaction).
            await dispatch.dispatch_job(session, dispatch.get_dispatcher(), next_job_id)
        return outcome
    if job.kind == "delegation_followup":
        from app.services import delegation_followup
        return await delegation_followup.process(session, claim)
    if job.kind == "professional_builder":
        from app.services import builder_work
        return await builder_work.process(session, provider, claim)
    if job.kind == "personal_conversation":
        from app.services import conversation_work

        return await conversation_work.process(session, provider, claim)
    if job.kind == "translation":
        from app.services import translation_work

        return await translation_work.process(session, provider, claim)
    message = await session.get(AgentMessage, job.message_id) if job.message_id else None
    try:
        if message is not None and message.task_id:
            await task_svc.validate_task(session, message.task_id, permissions=True)
        if message is None:
            raise pa.NoPublishedConfigError("originating message no longer exists")
        if message.task_id is None:
            raise ModelBudgetUnavailable(
                "request has no budgeted task; renewed permission is needed",
            )
        execution_provider = provider
        if message.task_id:
            execution_provider = TaskModelProvider(
                provider, sessions=async_sessionmaker(session.bind, expire_on_commit=False),
                task_id=message.task_id, job_id=claim.job_id, lease_token=claim.lease_token,
            )
        prepared = await pa.prepare_request(
            session, execution_provider, inbound=message, jurisdiction=job.jurisdiction,
            category=job.category,
        )
        from app.services import professional_work

        return await professional_work.commit_result(session, claim, prepared)
    except task_svc.TaskLimitError as exc:
        await session.rollback()
        await task_svc.stop_for_limit(session, exc)
        raise StaleJobLeaseError(str(exc)) from exc
    except (ResourceBudgetUnavailable, task_svc.TaskPermissionError, StepAuthorityError) as exc:
        if isinstance(exc, ModelBudgetBusy) and exc.retryable:
            raise
        from app.services import message_budget, professional_work, thread_control
        from app.services.worker_failure import record

        if isinstance(exc, message_budget.MessageBudgetUnavailable):
            await message_budget.latch_failure(session, exc)

        # A takeover can commit while a paid model response is in flight. Keep
        # the accounted result held, without failing the client's ability to
        # receive a human response. This branch cannot call another model.
        if isinstance(exc.__cause__, thread_control.HumanControlActive) or isinstance(
            exc, thread_control.HumanControlActive,
        ):
            await session.rollback()
            current_job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
            current_message = (await session.get(AgentMessage, current_job.message_id)
                               if current_job and current_job.message_id else None)
            if current_message is not None and current_job is not None:
                try:
                    held = await pa.prepare_request(session, provider, inbound=current_message,
                        jurisdiction=current_job.jurisdiction, category=current_job.category,
                        require_human_control=True)
                    return await professional_work.commit_result(session, claim, held)
                except thread_control.ControlConflict as changed:
                    raise StaleJobLeaseError(str(changed)) from changed

        return await record(session, claim, reason=str(exc))
    except (task_svc.TaskStateError, model_budget.ModelLeaseError) as exc:
        await session.rollback()
        raise StaleJobLeaseError(str(exc)) from exc
    except pa.NoPublishedConfigError as exc:
        from app.services.worker_failure import record

        return await record(session, claim, reason=str(exc))


async def run_once(session: AsyncSession, provider: ModelProvider) -> dict[str, str | None] | None:
    """Claim and process one job. Returns its outcome, or None if idle.

    Automated tests and the one-shot development runner only; deployed workers
    are woken per job through the worker service."""
    claim = await claim_next(session)
    if claim is None:
        return None
    return await process(session, provider, claim)
