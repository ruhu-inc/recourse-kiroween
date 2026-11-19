"""Commit a professional result under its task/job leases and current authority."""
import hashlib
from dataclasses import asdict
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.durable import ModelCall, ProcessingJob
from app.models.network import AgentMessage
from app.models.professional import Verification
from app.services import professional_agent as professional
from app.services import task_projection, task_service
from app.services.durable_step import (
    AuthorityProof,
    BudgetExhaustedError,
    StaleLeaseError,
    StepAuthorityError,
    StepRequest,
    commit_step,
    hash_payload,
    step_commit_id,
)
from app.services.release_gate import ROUTE_TO_REVIEW

if TYPE_CHECKING:
    from app.workers.processor import Claim


async def commit_result(
    session: AsyncSession, claim: "Claim", prepared: professional.PreparedReply,
) -> dict[str, str | None]:
    from app.workers import processor

    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    message = await session.get(AgentMessage, job.message_id) if job and job.message_id else None
    if (job is None or message is None or message.task_id is None
            or job.task_fencing_token is None or job.task_state_revision is None):
        raise processor.StaleJobLeaseError("professional worker has no proven task binding")
    task_id, message_id = message.task_id, message.id
    token, revision = job.task_fencing_token, job.task_state_revision
    jurisdiction, category = job.jurisdiction, job.category
    digest = hash_payload({"schema": "professional-result-v1", **asdict(prepared)})
    step_id = "professional.result:" + message_id
    commit_id = step_commit_id(task_id, step_id)
    # Reads used for preparation must not carry application objects/locks into
    # the guarded transaction. Model usage is already accounted independently.
    await session.rollback()

    async def authorize() -> AuthorityProof:
        chain = await task_service.validate_task(session, task_id, lock=True, permissions=True)
        task = chain[-1]
        current = await session.get(AgentMessage, message_id, populate_existing=True)
        current_job = await session.get(ProcessingJob, claim.job_id)
        if (current is None or current.task_id != task.id or current_job is None
                or current_job.message_id != message_id or current_job.jurisdiction != jurisdiction
                or current_job.category != category):
            raise task_service.TaskPermissionError("professional job input changed")
        await task_service.validate_peer_request(session, current)
        config = await professional.validate_prepared(
            session, current, prepared, jurisdiction, category,
        )
        verifications = list((await session.execute(select(Verification).where(
            Verification.profile_id == config.profile_id,
        ).order_by(Verification.id))).scalars())
        receipts = list((await session.execute(select(ModelCall).where(
            ModelCall.job_id == claim.job_id, ModelCall.task_id == task.id,
        ).order_by(ModelCall.created_at, ModelCall.id))).scalars())
        # A call the provider rejected before executing was released and holds nothing.
        receipts = [r for r in receipts if r.state != "no_execution"]
        if any(r.state != "settled" or r.finish_reason != "stop" or not r.result_hash
               or r.allowance_status != "bound" for r in receipts):
            raise task_service.TaskPermissionError("model outcomes require reconciliation")
        from app.services import model_admission

        for receipt in receipts:
            try:
                await model_admission.validate(session, receipt)
            except model_admission.AdmissionEvidenceError as exc:
                raise task_service.TaskPermissionError(str(exc)) from exc
        source = next((r for r in receipts if prepared.draft is not None
                       and r.model == prepared.model
                       and r.result_hash == hashlib.sha256(prepared.draft.encode()).hexdigest()),
                      None)
        if prepared.draft is not None and source is None:
            raise task_service.TaskPermissionError("draft has no accounted model result")
        if (task.tokens_used + task.tokens_reserved > task.max_tokens
                or task.cost_accounted_usd_nanos + task.cost_reserved_usd_nanos
                > task.max_cost_usd_nanos):
            raise task_service.TaskPermissionError("model work exceeds the task allowance")
        return AuthorityProof(
            "professional_result_commit", "allow", ("current_configuration", "task_permission"),
            {"schema": "professional-result-authority-v1", "task_id": task.id,
             "owner_user_id": task.owner_user_id, "actor_agent_id": task.agent_id,
             "professional_agent_id": current.recipient_agent_id,
             "matter_id": task.matter_id, "message_id": current.id,
             "message_hash": current.payload_hash, "context_hash": prepared.input_hash,
             "result_hash": digest, "configuration_id": config.id,
             "configuration_version": config.version, "profile_id": config.profile_id,
             "configuration_hash": prepared.configuration_hash,
             "verification_records": [{"id": v.id, "state": v.state,
                                       "checked_at": v.checked_at, "expires_at": v.expires_at}
                                      for v in verifications],
             "delegation": (await professional.delegation_binding(session, current, config)
                            if config.policy_revision else None),
             "gate": asdict(prepared.decision),
             "boundary": (
                 prepared.decision.boundary.binding()
                 if prepared.decision.boundary is not None
                 else None
             ),
             "human_control_revision": prepared.human_control_revision,
             "reply_source_receipt_id": source.id if source else None,
             "model_receipt_ids": [r.id for r in receipts],
             "state_revision": task.state_revision, "fencing_token": task.lease_fencing_token,
             "checked_at": (await task_service.database_time(session)).isoformat()},
        )

    async def apply() -> dict[str, object]:
        current = await session.get(AgentMessage, message_id)
        assert current is not None
        reply = await professional.apply_prepared(session, inbound=current, prepared=prepared)
        outcome: dict[str, str | None] = {
            "outcome": reply.outcome, "provenance": reply.provenance,
            "reply_message_id": reply.message_id, "review_id": reply.review_id,
            "private_draft_id": reply.private_draft_id,
            "step_commit_id": commit_id,
        }
        await processor._record_outcome_turn(session, inbound=current, reply=reply)
        await processor.stage_completion(session, claim, state="done", outcome=outcome, error=None)
        return {"schema": "professional-result-commit-v1", "result_hash": digest,
                "message_id": message_id, "outcome": outcome}

    try:
        committed = await commit_step(session, StepRequest(
            task_id=task_id, step_id=step_id, fencing_token=token,
            expected_state_revision=revision, input_hash=prepared.input_hash,
            next_state=("waiting_for_lawyer" if prepared.decision.decision == ROUTE_TO_REVIEW
                        else "waiting_for_user"),
            job_id=claim.job_id, job_lease_token=claim.lease_token, result_hash=digest,
        ), authorize=authorize, apply=apply)
    except StepAuthorityError:
        raise
    except (StaleLeaseError, BudgetExhaustedError) as exc:
        raise processor.StaleJobLeaseError(str(exc)) from exc
    assert committed.snapshot is not None
    await task_projection.recover_job(session, claim.job_id)
    return dict(committed.snapshot["outcome"])
