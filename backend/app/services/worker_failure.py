"""Restricted negative completion: no model calls, memory writes or delivery grants."""
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import ConversationRequest
from app.models.durable import DurableTask, ModelCall, ProcessingJob
from app.models.identity import AgentIdentity
from app.models.network import AgentMandate, AgentMessage, NetworkThread
from app.services import task_projection, task_service
from app.services.durable_step import (
    AuthorityProof,
    BudgetExhaustedError,
    StaleLeaseError,
    StepRequest,
    commit_failure,
    hash_payload,
    step_commit_id,
)

if TYPE_CHECKING:
    from app.workers.processor import Claim

# Private jobs end their own task as failed; peer work waits for the user instead.
PRIVATE_KINDS = ("personal_conversation", "professional_builder", "translation",
                 "document_work")


async def _origin(
    session: AsyncSession, job: ProcessingJob,
) -> tuple[str | None, str | None]:
    if job.kind == "delegation_followup":
        from app.models.delegation_runtime import DelegationFollowup
        scheduled = await session.get(DelegationFollowup, job.delegation_followup_id)
        origin = await session.get(AgentMessage, scheduled.origin_message_id) if scheduled else None
        return (origin.task_id, origin.payload_hash) if origin else (None, None)
    if job.kind == "professional_builder":
        from app.models.builder import BuilderGeneration
        builder_request = (await session.get(BuilderGeneration, job.builder_generation_id,
                                            populate_existing=True)
                           if job.builder_generation_id else None)
        return (
            (builder_request.task_id, builder_request.context_hash)
            if builder_request
            else (None, None)
        )
    if job.kind == "personal_conversation":
        request = (await session.get(ConversationRequest, job.conversation_request_id,
                                    populate_existing=True)
                   if job.conversation_request_id else None)
        return (request.task_id, request.context_hash) if request else (None, None)
    if job.kind == "translation":
        from app.services import translation_work
        return await translation_work.origin(session, job)
    if job.kind == "document_work":
        from app.documents import work
        return await work.origin(session, job)
    message = (await session.get(AgentMessage, job.message_id, populate_existing=True)
               if job.message_id else None)
    return (message.task_id, message.payload_hash) if message else (None, None)


def result_hash(req: StepRequest, reason: str) -> str:
    return hash_payload({"schema": "worker-failure-result-v1", "task_id": req.task_id,
                         "job_id": req.job_id, "input_hash": req.input_hash,
                         "next_state": req.next_state, "reason": reason})


async def record(
    session: AsyncSession, claim: "Claim", *, reason: str,
) -> dict[str, str | None]:
    from app.workers import processor

    # Discard candidate outputs from the rejected work before starting the
    # diagnostic transaction. It cannot commit a caller's staged application data.
    await session.rollback()
    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    if job is None:
        raise processor.StaleJobLeaseError("failed job no longer exists")
    task_id, context_hash = await _origin(session, job)
    detail = reason[:512] or "Processing could not complete"
    if task_id is None:
        # Legacy jobs without any task have no task authority to reconstruct.
        # Close only their fenced job row; never invent a task/step or output.
        outcome: dict[str, str | None] = {"outcome": "failed", "reason": detail}
        await processor._complete(session, claim, state="failed", outcome=outcome, error=detail)
        return outcome
    return await _record_bound(session, claim, job, task_id, context_hash, detail)


async def _record_bound(
    session: AsyncSession, claim: "Claim", job: ProcessingJob,
    task_id: str, context_hash: str | None, detail: str,
) -> dict[str, str | None]:
    from app.workers import processor

    if job.task_fencing_token is None or job.task_state_revision is None or not context_hash:
        raise processor.StaleJobLeaseError("failure has no proven task/job binding")
    req = StepRequest(
        task_id=task_id,
        step_id="worker.failure:" + job.id,
        fencing_token=job.task_fencing_token,
        expected_state_revision=job.task_state_revision,
        input_hash=context_hash,
        next_state=(
            "failed"
            if job.kind in PRIVATE_KINDS
            else "waiting_for_user"
        ),
        job_id=job.id,
        job_lease_token=claim.lease_token,
    )
    req = replace(req, result_hash=result_hash(req, detail))
    try:
        committed = await commit_failure(session, req, reason=detail)
    except (StaleLeaseError, BudgetExhaustedError) as exc:
        raise processor.StaleJobLeaseError(str(exc)) from exc
    assert committed.snapshot is not None
    await task_projection.recover_job(session, claim.job_id)
    return dict(committed.snapshot["outcome"])


async def reconcile_exhausted(
    session: AsyncSession, job_id: str, *, max_attempts: int,
) -> bool:
    """Claim and close an expired exhausted job in one negative-only transaction.

    The internal 'closing' state is never committed: the step and failed job
    commit together, or the claim rolls back. Model admission and ordinary
    result commits reject that state. There is no fresh execution allowance.
    """
    from app.workers.processor import Claim, StaleJobLeaseError, lease_seconds

    job = await session.get(ProcessingJob, job_id, populate_existing=True)
    if job is None:
        await session.rollback()
        return False
    task_id, context_hash = await _origin(session, job)
    if task_id is None:
        # There is no task to advance or historical authority to reconstruct.
        closed = await session.scalar(text(
            "UPDATE processing_jobs SET state='failed', lease_expires_at=NULL, "
            " error='worker attempts exhausted', outcome=:outcome, updated_at=clock_timestamp() "
            "WHERE id=:id AND attempts>=:max AND (state='queued' OR "
            " (state='running' AND lease_expires_at<clock_timestamp())) RETURNING id",
        ), {"id": job_id, "max": max_attempts,
            "outcome": '{"outcome":"failed","reason":"processing did not complete after retries"}'})
        await session.commit()
        return closed is not None
    try:
        chain = await task_service.validate_task(session, task_id, lock=True)
    except task_service.TaskLimitError as exc:
        await session.rollback()
        await task_service.stop_for_limit(session, exc)
        return False
    except (task_service.TaskStateError, task_service.TaskOwnershipError):
        await session.rollback()
        return False
    now = await task_service.database_time(session)
    expires = now + timedelta(seconds=lease_seconds())
    deadlines = [t.expires_at for t in chain if t.expires_at is not None]
    if deadlines:
        expires = min(expires, *deadlines)
    held = (await session.execute(text(
        "UPDATE durable_tasks SET lease_fencing_token=lease_fencing_token+1, "
        " lease_expires_at=:expires WHERE id=:id AND state_revision=:revision "
        " AND budget_wait_id IS NULL "
        " AND (lease_expires_at IS NULL OR lease_expires_at<=clock_timestamp()) "
        " AND :expires>clock_timestamp() RETURNING lease_fencing_token, state_revision",
    ), {"id": task_id, "revision": chain[-1].state_revision, "expires": expires})).first()
    if held is None:
        await session.rollback()
        return False
    token = await session.scalar(text(
        "UPDATE processing_jobs SET state='closing', lease_token=lease_token+1, "
        " lease_expires_at=:expires, task_fencing_token=:fence, task_state_revision=:revision "
        "WHERE id=:id AND attempts>=:max AND (state='queued' OR "
        " (state='running' AND lease_expires_at<clock_timestamp())) RETURNING lease_token",
    ), {"id": job_id, "max": max_attempts, "expires": expires,
        "fence": held[0], "revision": held[1]})
    if token is None:
        await session.rollback()
        return False
    job = await session.get(ProcessingJob, job_id, populate_existing=True)
    assert job is not None
    try:
        await _record_bound(session, Claim(job_id, token), job, task_id, context_hash,
                            "processing did not complete after retries")
    except StaleJobLeaseError:
        await session.rollback()
        return False
    return True


async def authorize(
    session: AsyncSession, req: StepRequest, chain: list[DurableTask], reason: str,
) -> AuthorityProof:
    job = await session.get(ProcessingJob, req.job_id)
    assert job is not None
    origin_task, context_hash = await _origin(session, job)
    expected_state = (
        "failed"
        if job.kind in PRIVATE_KINDS
        else "waiting_for_user"
    )
    if (origin_task != req.task_id or context_hash != req.input_hash
            or req.next_state != expected_state or req.result_hash != result_hash(req, reason)):
        raise StaleLeaseError("diagnostic input differs from the originating job")
    task, root = chain[-1], chain[0]
    mandate = (await session.get(AgentMandate, root.mandate_id, populate_existing=True)
               if root.mandate_id else None)
    actor = await session.get(AgentIdentity, task.agent_id, populate_existing=True)
    usage = (await session.execute(select(ModelCall.id, ModelCall.state,
        ModelCall.allowance_status).where(ModelCall.job_id == job.id).order_by(ModelCall.id))).all()
    return AuthorityProof(
        "worker_failure_record", "deny", ("output_not_authorised", "diagnostic_only"),
        {"schema": "worker-failure-authority-v1", "permitted_effects": ["record_failure"],
         "task_id": task.id, "owner_user_id": task.owner_user_id,
         "actor_agent_id": task.agent_id, "context_hash": req.input_hash,
         "result_hash": req.result_hash, "reason_hash": hash_payload(reason),
         "next_state": req.next_state, "state_revision": task.state_revision,
         "fencing_token": task.lease_fencing_token,
         "agent_status": actor.status if actor else "missing",
         "mandate_id": root.mandate_id, "mandate_state": mandate.state if mandate else None,
         "mandate_needs_reconsent": mandate.needs_reconsent if mandate else None,
         "usage_states": [list(row) for row in usage],
         "checked_at": (await task_service.database_time(session)).isoformat()},
    )


# Plain wording shown to the client. The raw reason can carry exception text or
# fact values, so only a code and one of these fixed sentences reach the timeline.
_REASONS = (
    ("no deadline", "no_deadline", "it needs renewed permission"),
    ("renewed permission", "permission_renewal", "it needs renewed permission"),
    ("did not complete after retries", "retries_exhausted", "processing did not complete"),
)
def client_reason(reason: str) -> tuple[str, str]:
    low = reason.lower()
    for needle, code, plain in _REASONS:
        if needle in low:
            return code, plain
    return "processing_failed", "processing did not complete"
async def _stage_failed_event(
    session: AsyncSession, job: ProcessingJob, reason: str,
) -> None:
    """Stage (no commit) a `failed` timeline event with the failure commit, so a
    fenced-out worker leaves none. Inbound-request jobs on a matter only."""
    if job.kind in ("delegation_followup", *PRIVATE_KINDS):
        return
    message = await session.get(AgentMessage, job.message_id) if job.message_id else None
    thread = await session.get(NetworkThread, message.thread_id) if message else None
    if message is None or thread is None or not thread.matter_id:
        return
    initiator = await session.get(AgentIdentity, thread.initiator_agent_id)
    if initiator is None or not initiator.owner_user_id:
        return
    code, plain = client_reason(reason)
    from app.services import inquiry_service
    await inquiry_service.add_turn(
        session, inquiry_id=thread.matter_id, owner_user_id=initiator.owner_user_id,
        role="event", kind="failed", text="",
        data={"recipient_agent_id": message.recipient_agent_id,
              "reason_code": code, "reason": plain},
        commit=False,
    )
async def apply(
    session: AsyncSession, req: StepRequest, task: DurableTask, reason: str,
) -> dict[str, Any]:
    from app.workers.processor import Claim, stage_completion

    assert req.job_id is not None and req.job_lease_token is not None
    task.stop_reason = reason
    job = await session.get(ProcessingJob, req.job_id)
    if job and job.kind == "delegation_followup":
        from app.models.delegation_runtime import DelegationFollowup
        scheduled = await session.get(DelegationFollowup, job.delegation_followup_id)
        if scheduled:
            scheduled.state, scheduled.stop_reason = "stopped", reason[:255]
    if job and job.kind == "translation":
        from app.services import translation_work
        await translation_work.stage_failure(session, job, req.task_id, reason)
    if job and job.kind == "document_work":
        from app.documents import work
        await work.stage_failure(session, job, req.task_id, reason)
    outcome: dict[str, str | None] = {
        "outcome": "failed", "reason": reason,
        "step_commit_id": step_commit_id(req.task_id, req.step_id),
    }
    await stage_completion(session, Claim(req.job_id, req.job_lease_token), state="failed",
                           outcome=outcome, error=reason)
    if job is not None:
        await _stage_failed_event(session, job, reason)
    return {"schema": "worker-failure-commit-v1", "result_hash": req.result_hash,
            "outcome": outcome}
