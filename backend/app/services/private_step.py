"""Current authority evidence for committing one private preparation response."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import ConversationRequest
from app.models.durable import ModelCall, ProcessingJob
from app.models.inquiry import Fact
from app.services import model_admission, task_service
from app.services.durable_step import AuthorityProof


async def authorize(
    session: AsyncSession, *, task_id: str, job_id: str, input_hash: str,
    result_hash: str, reply_hash: str, reply_model: str,
) -> AuthorityProof:
    chain = await task_service.validate_task(session, task_id, lock=True, permissions=True)
    task = chain[-1]
    job = await session.get(ProcessingJob, job_id)
    request = (await session.get(ConversationRequest, job.conversation_request_id)
               if job and job.conversation_request_id else None)
    if (request is None or request.task_id != task_id or request.context_hash != input_hash
            or task.mandate_id is not None or task.max_messages != 0
            or task.max_hop_depth != 0):
        raise task_service.TaskPermissionError("private step is not bound to its accepted request")
    receipts = list((await session.execute(select(ModelCall).where(
        ModelCall.job_id == job_id, ModelCall.task_id == task_id,
    ).order_by(ModelCall.created_at, ModelCall.id))).scalars())
    # A call the provider rejected before executing was released and holds nothing.
    receipts = [r for r in receipts if r.state != "no_execution"]

    def finished(r: ModelCall) -> bool:
        # The reply itself may have stopped at its output cap: what it wrote is
        # kept and marked as cut short. Every other call must finish normally.
        return r.finish_reason == "stop" or (
            r.finish_reason == "length" and r.model == reply_model
            and r.result_hash == reply_hash)

    if not receipts or any(
        r.state != "settled" or not finished(r) or r.result_hash is None
        or r.allowance_status != "bound" for r in receipts
    ):
        raise task_service.TaskPermissionError(
            "model outcomes require reconciliation before output",
        )
    for receipt in receipts:
        try:
            await model_admission.validate(session, receipt)
        except model_admission.AdmissionEvidenceError as exc:
            raise task_service.TaskPermissionError(str(exc)) from exc
    if (task.tokens_used + task.tokens_reserved > task.max_tokens
            or task.cost_accounted_usd_nanos + task.cost_reserved_usd_nanos
            > task.max_cost_usd_nanos):
        raise task_service.TaskPermissionError("accounted model work exceeds the task allowance")
    source = next((r for r in receipts
                   if r.model == reply_model and r.result_hash == reply_hash), None)
    if source is None:
        raise task_service.TaskPermissionError("response is not bound to an accounted model result")
    facts = (await session.execute(select(Fact.id, Fact.version, Fact.confirmation_state).where(
        Fact.inquiry_id == request.inquiry_id,
    ).order_by(Fact.id))).all()
    return AuthorityProof(
        action_type="private_preparation_commit", decision="allow",
        reason_codes=("owner_request", "context_current", "no_peer_authority", "not_legal_release"),
        snapshot={
            "schema": "private-preparation-authority-v1",
            "task_id": task.id, "owner_user_id": task.owner_user_id,
            "actor_agent_id": task.agent_id, "matter_id": task.matter_id,
            "request_id": request.id, "input_hash": request.input_hash,
            "context_hash": request.context_hash,
            "result_hash": result_hash, "reply_source_receipt_id": source.id,
            "state_revision": task.state_revision, "fencing_token": task.lease_fencing_token,
            "checked_at": (await task_service.database_time(session)).isoformat(),
            "fact_revisions": [list(f) for f in facts],
            "model_receipts": [{"id": r.id, "model": r.model, "result_hash": r.result_hash,
                                "tokens": r.accounted_tokens,
                                "cost_upper_usd_nanos": r.accounted_cost_usd_nanos}
                               for r in receipts],
            "budget": {"max_tokens": task.max_tokens, "used_tokens": task.tokens_used,
                       "max_cost_usd_nanos": task.max_cost_usd_nanos,
                       "accounted_cost_usd_nanos": task.cost_accounted_usd_nanos},
        },
    )
