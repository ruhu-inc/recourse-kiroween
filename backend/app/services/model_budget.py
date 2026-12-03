"""Atomic, durable reservations for task-bound model execution.

Use a separate session from application outputs: rollback, cancellation or a
stale worker must not erase a paid or uncertain model call. Lock ancestry before
the job and receipt. Unknown outcomes retain their entire reservation.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from datetime import UTC

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.base import CompletionPlan, ModelBudgetUnavailable, ModelResult
from app.llm.base import ModelBudgetBusy as ModelBudgetBusy
from app.models.conversation import ConversationRequest
from app.models.durable import (
    DurableTask,
    ModelAllowance,
    ModelCall,
    ModelCallAllowance,
    ModelUsageDisputeDecision,
    ModelUsageResolution,
    ProcessingJob,
)
from app.models.network import AgentMessage
from app.services import budget_policy, model_admission, model_call_limits, model_reconciliation
from app.services import model_allowance as allowances
from app.services import task_service as tasks

# Receipt state for a call the provider rejected before executing anything.
NO_EXECUTION = "no_execution"


class ModelLeaseError(RuntimeError):
    """The caller no longer holds this job's processing lease."""


@dataclass(frozen=True)
class Reservation:
    id: str
    plan: CompletionPlan


async def _authority(
    session: AsyncSession, *, task_id: str, job_id: str, lease_token: int,
) -> list[DurableTask]:
    chain = await tasks.validate_task(session, task_id, lock=True, permissions=True)
    job = (await session.execute(select(ProcessingJob).where(
        ProcessingJob.id == job_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if (job is None or job.state != "running" or job.lease_token != lease_token
            or job.lease_expires_at is None
            or job.lease_expires_at <= await tasks.database_time(session)):
        raise ModelLeaseError("model work no longer holds the processing lease")
    if job.kind == "professional_builder":
        from app.models.builder import BuilderGeneration
        request_builder = (await session.get(BuilderGeneration, job.builder_generation_id)
                           if job.builder_generation_id else None)
        bound = request_builder is not None and request_builder.task_id == task_id
    elif job.kind == "personal_conversation":
        request = (await session.get(ConversationRequest, job.conversation_request_id)
                   if job.conversation_request_id else None)
        bound = request is not None and request.task_id == task_id
    elif job.kind == "translation":
        from app.models.translation import Translation
        translation = (await session.get(Translation, job.translation_id)
                       if job.translation_id else None)
        bound = translation is not None and translation.task_id == task_id
    elif job.kind == "document_work":
        from app.models.documents import DocumentWork
        work_row = (await session.get(DocumentWork, job.document_work_id)
                    if job.document_work_id else None)
        bound = work_row is not None and work_row.task_id == task_id
    else:
        origin = await session.get(AgentMessage, job.message_id) if job.message_id else None
        bound = origin is not None and origin.task_id == task_id
        if origin is not None:
            from app.services.thread_control import require_agent

            await tasks.validate_peer_request(session, origin)
            await require_agent(session, origin.thread_id)
            from app.services.delegation_runtime import admission_check
            await admission_check(session, origin)
    task = chain[-1]
    if (job.task_fencing_token != task.lease_fencing_token
            or job.task_state_revision != task.state_revision
            or task.lease_expires_at is None
            or task.lease_expires_at <= await tasks.database_time(session)):
        raise ModelLeaseError("model work no longer holds the task lease or revision")
    if not bound:
        raise ModelLeaseError("model work is not bound to this task")
    return chain


async def cached_result(
    session: AsyncSession, *, task_id: str, job_id: str, lease_token: int,
    call_key: str, input_hash: str,
) -> ModelResult | None:
    try:
        with session.no_autoflush:
            model_admission.clean(session)
            return await _cached_result(
                session, task_id=task_id, job_id=job_id, lease_token=lease_token,
                call_key=call_key, input_hash=input_hash,
            )
    except model_admission.AdmissionGuardError as exc:
        await session.rollback()
        raise ModelLeaseError(str(exc)) from exc
    except BaseException:
        await session.rollback()
        raise


async def _cached_result(
    session: AsyncSession, *, task_id: str, job_id: str, lease_token: int,
    call_key: str, input_hash: str,
) -> ModelResult | None:
    chain = await _authority(session, task_id=task_id, job_id=job_id, lease_token=lease_token)
    # Only this task's receipts: a failed reply run again on request
    # (`conversation_work.rerun`) keeps its job under a new task, and the
    # earlier attempt's receipts stay with the earlier task (D10).
    receipts = (await session.execute(select(ModelCall).where(
        ModelCall.job_id == job_id, ModelCall.task_id == task_id,
        ModelCall.call_key == call_key,
    ).order_by(ModelCall.created_at.desc(), ModelCall.id))).scalars().all()
    for receipt in receipts:
        if receipt.lease_token == lease_token and receipt.input_hash != input_hash:
            raise ModelBudgetUnavailable("model call identity was reused with changed inputs")
        if receipt.state == NO_EXECUTION:
            continue  # Rejected before execution: reservation released; a retry may proceed.
        if receipt.state == "settled" and receipt.input_hash == input_hash:
            await model_admission.validate(session, receipt)
            if (receipt.result_text is None or receipt.result_hash != hashlib.sha256(
                    receipt.result_text.encode()).hexdigest()):
                raise ModelBudgetUnavailable("cached model artifact failed its integrity check")
            return ModelResult(
                text=receipt.result_text, model=receipt.model,
                input_tokens=receipt.actual_input_tokens,
                output_tokens=receipt.actual_output_tokens,
                usage_source=receipt.usage_source,
                finish_reason=receipt.finish_reason,
            )
        if receipt.state != "settled":
            if receipt.lease_token == lease_token and receipt.state == "reserved":
                raise ModelLeaseError("this model attempt is already running")
            if receipt.state == "reconciled":
                decision = (await session.execute(select(ModelUsageResolution.outcome).where(
                    ModelUsageResolution.call_id == receipt.id,
                ))).scalar_one_or_none()
                followup = await session.scalar(select(ModelUsageDisputeDecision.id).where(
                    ModelUsageDisputeDecision.call_id == receipt.id,
                ).limit(1))
                if decision == "no_execution" and followup is None:
                    continue
            # Replacing a worker does not establish that its remote request did
            # no work. Retained ceilings or reported usage do not recreate an
            # answer; they cannot authorise an automatic repeat of inference.
            raise ModelBudgetUnavailable(
                "prior model attempt has an unresolved or unavailable outcome",
            )
    await preflight_tasks(session, chain)
    await model_admission.guard(session, chain, job_id=job_id, lease_token=lease_token)
    rows, now = await allowances.lock_current(session, chain[0], job_id)
    try:
        owner_limits = await budget_policy.effective_limits(session, rows)
    except budget_policy.BudgetPolicyConflict as exc:
        raise ModelBudgetUnavailable(str(exc)) from exc
    gap = await allowances.legacy_gap(
        session, now, {row.scope_key for row in rows}, root_task_id=chain[0].id)
    error = allowances.preflight_error(
        rows, now, owner_limits=owner_limits, extra=gap.extra)
    try:
        await model_call_limits.check_daily(session, rows, now, owner_limits)
    except ModelBudgetUnavailable as exc:
        error = exc
    if gap:
        error = _gap_error(gap)
    await model_admission.guard(
        session, chain, job_id=job_id, lease_token=lease_token, period_time=now,
    )
    # This service uses an independent accounting session. Persist restrictive
    # quota snapshots even when they deny a fresh call, never application output.
    await session.commit()
    if error is not None:
        raise error
    return None


def _gap_error(gap: allowances.LegacyGap) -> ModelBudgetUnavailable:
    return ModelBudgetUnavailable(
        f"Task {gap.blocked_task_id} has earlier model usage that needs aggregate "
        "reconciliation by an operator before it can make more model calls; "
        "other tasks are not affected",
    )


async def preflight_tasks(session: AsyncSession, chain: list[DurableTask]) -> None:
    """Refuse impossible generations before asking a provider to count inputs."""
    await model_call_limits.check_tasks(session, chain)
    for task in chain:
        # Admission requires positive input and at least one output token.
        if task.max_tokens - task.tokens_used < 2:
            raise tasks.TaskLimitError(
                task.id, "Task model token budget exhausted", dimension="tokens", token_cost=2,
            )
        if task.max_tokens - task.tokens_used - task.tokens_reserved < 2:
            raise ModelBudgetBusy("model budget is reserved by outstanding calls")


async def reserve(
    session: AsyncSession, *, task_id: str, job_id: str, lease_token: int,
    call_key: str, input_hash: str, plan: CompletionPlan,
) -> Reservation:
    try:
        with session.no_autoflush:
            model_admission.clean(session)
            return await _reserve(
                session, task_id=task_id, job_id=job_id, lease_token=lease_token,
                call_key=call_key, input_hash=input_hash, plan=plan,
            )
    except model_admission.AdmissionGuardError as exc:
        await session.rollback()
        raise ModelLeaseError(str(exc)) from exc
    except BaseException:
        await session.rollback()
        raise


async def _reserve(
    session: AsyncSession, *, task_id: str, job_id: str, lease_token: int,
    call_key: str, input_hash: str, plan: CompletionPlan,
) -> Reservation:
    chain = await _authority(session, task_id=task_id, job_id=job_id, lease_token=lease_token)
    amounts = (plan.input_tokens, plan.max_output_tokens,
               plan.input_rate_usd_nanos, plan.output_rate_usd_nanos)
    if (any(type(value) is not int for value in amounts)
            or plan.rate_expires_at.tzinfo is None
            or plan.rate_expires_at <= await tasks.database_time(session)
            or plan.input_tokens <= 0 or not 0 < plan.max_output_tokens <= 32768
            or plan.input_tokens > 1000000000
            or not 0 <= plan.input_rate_usd_nanos <= 1000000000
            or not 0 <= plan.output_rate_usd_nanos <= 1000000000):
        raise ModelBudgetUnavailable("model reservation metadata is invalid or expired")
    existing = (await session.execute(select(ModelCall.id).where(
        ModelCall.job_id == job_id, ModelCall.lease_token == lease_token,
        ModelCall.call_key == call_key,
    ))).scalar_one_or_none()
    if existing is not None:
        raise ModelLeaseError("model attempt is already reserved")
    output_cap = plan.max_output_tokens
    input_cost = plan.input_tokens * plan.input_rate_usd_nanos
    # Refuse permanently insufficient limits; do not expire a task merely
    # because a concurrent call has temporarily reserved its available balance.
    for task in chain:
        if task.tokens_used + plan.input_tokens + 1 > task.max_tokens:
            raise tasks.TaskLimitError(
                task.id, "Task model token budget exhausted", dimension="tokens",
                token_cost=plan.input_tokens + 1,
            )
        minimum_cost = input_cost + plan.output_rate_usd_nanos
        if task.cost_accounted_usd_nanos + minimum_cost > task.max_cost_usd_nanos:
            raise tasks.TaskLimitError(
                task.id, "Task model cost budget exhausted", dimension="cost",
                cost_usd_nanos=minimum_cost,
            )
        tokens_left = task.max_tokens - task.tokens_used - task.tokens_reserved - plan.input_tokens
        cost_left = (task.max_cost_usd_nanos - task.cost_accounted_usd_nanos
                     - task.cost_reserved_usd_nanos - input_cost)
        output_cap = min(output_cap, tokens_left)
        if cost_left < 0:
            output_cap = 0
        elif plan.output_rate_usd_nanos:
            output_cap = min(output_cap, cost_left // plan.output_rate_usd_nanos)
    if output_cap < 1:
        raise ModelBudgetBusy("model budget is reserved by outstanding calls")
    await model_call_limits.check_tasks(session, chain)
    await model_admission.guard(
        session, chain, job_id=job_id, lease_token=lease_token,
        rate_expires_at=plan.rate_expires_at,
    )
    shared, period_time = await allowances.lock_current(session, chain[0], job_id)
    try:
        owner_limits = await budget_policy.effective_limits(session, shared)
    except budget_policy.BudgetPolicyConflict as exc:
        raise ModelBudgetUnavailable(str(exc)) from exc
    gap = await allowances.legacy_gap(
        session, period_time, {row.scope_key for row in shared}, root_task_id=chain[0].id)
    if gap:
        raise _gap_error(gap)
    await model_call_limits.check_daily(session, shared, period_time, owner_limits)
    output_cap = allowances.narrow_output(
        shared, period_time, input_tokens=plan.input_tokens, input_cost=input_cost,
        output_rate=plan.output_rate_usd_nanos, output_cap=output_cap,
        owner_limits=owner_limits, extra=gap.extra,
    )
    # Shared quota locks may have waited behind another task. Check lifetime
    # and rate validity at admission, not at the beginning of that wait.
    await _authority(session, task_id=task_id, job_id=job_id, lease_token=lease_token)
    admitted_at = (await tasks.database_time(session)).astimezone(UTC)
    if admitted_at.date() != period_time.date():
        raise ModelBudgetBusy(
            "model allowance admission crossed a UTC day; retry is needed", retryable=True,
        )
    if plan.rate_expires_at <= admitted_at:
        raise ModelBudgetUnavailable("model reservation rates expired before admission")
    admitted_at = await model_admission.guard(
        session, chain, job_id=job_id, lease_token=lease_token,
        period_time=period_time, rate_expires_at=plan.rate_expires_at,
    )
    plan = replace(plan, max_output_tokens=output_cap)
    current_job = await session.get(ProcessingJob, job_id)
    if current_job and current_job.message_id:
        from app.services import delegation_runtime, professional_service
        origin = await session.get(AgentMessage, current_job.message_id)
        config = await professional_service.published_config_for_agent(
            session, origin.recipient_agent_id,
        ) if origin else None
        if origin and config and config.policy_revision:
            await delegation_runtime.budget_check(session, origin, config, plan=plan)
    receipt = ModelCall(
        task_id=task_id, job_id=job_id, lease_token=lease_token, call_key=call_key,
        input_hash=input_hash, model=plan.model, location=plan.location,
        count_source=plan.count_source,
        counted_input_tokens=plan.input_tokens, max_output_tokens=plan.max_output_tokens,
        input_rate_usd_nanos=plan.input_rate_usd_nanos,
        output_rate_usd_nanos=plan.output_rate_usd_nanos, rate_source=plan.rate_source,
        rate_expires_at=plan.rate_expires_at, reserved_tokens=plan.reserved_tokens,
        reserved_cost_usd_nanos=plan.reserved_cost_usd_nanos,
        allowance_status="bound", allowance_scope_hash=allowances.scope_hash(shared),
        created_at=admitted_at,
    )
    for task in chain:
        task.tokens_reserved += plan.reserved_tokens
        task.cost_reserved_usd_nanos += plan.reserved_cost_usd_nanos
    chain[-1].stop_reason = None
    for row in shared:
        row.tokens_reserved += plan.reserved_tokens
        row.cost_reserved_usd_nanos += plan.reserved_cost_usd_nanos
    session.add(receipt)
    await session.flush()
    session.add_all(ModelCallAllowance(call_id=receipt.id, allowance_id=row.id) for row in shared)
    await budget_policy.bind_call(session, receipt.id, owner_limits)
    await session.flush()
    await model_admission.record(session, receipt, chain, checked_at=admitted_at)
    await session.commit()
    return Reservation(receipt.id, plan)


async def uncertain(session: AsyncSession, receipt_id: str, *, error_code: str) -> None:
    receipt = await session.get(ModelCall, receipt_id)
    if receipt is None:
        raise ModelBudgetUnavailable("model reservation is missing")
    chain = await tasks.task_chain(session, receipt.task_id, lock=True)
    receipt = (await session.execute(select(ModelCall).where(
        ModelCall.id == receipt_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one()
    if receipt.state in ("reconciled", "usage_disputed"):
        await model_reconciliation.record_late_usage(
            session, receipt, chain,
            input_tokens=None, output_tokens=None, usage_source=None,
        )
        return
    if receipt.state == "reserved":
        receipt.state = "uncertain"
        receipt.error_code = error_code
    await session.commit()


async def release_unexecuted(session: AsyncSession, receipt_id: str, *, error_code: str) -> None:
    """Return a reservation the provider provably rejected before doing any work.

    Only a still-`reserved` receipt is released, once: balances come off the task
    chain and the original allowance rows, and no usage is charged. A receipt in
    any other state (settled, uncertain, reconciled) is left exactly as it is.
    """
    receipt = await session.get(ModelCall, receipt_id)
    if receipt is None:
        raise ModelBudgetUnavailable("model reservation is missing")
    chain = await tasks.task_chain(session, receipt.task_id, lock=True)
    receipt = (await session.execute(select(ModelCall).where(
        ModelCall.id == receipt_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one()
    if receipt.state != "reserved":
        await session.commit()
        return
    try:
        shared = await allowances.lock_original(session, receipt)
    except allowances.AllowanceBindingError:
        # Cannot prove where the reservation sits: keep it for reconciliation.
        receipt.state, receipt.error_code = "uncertain", "allowance_binding_invalid"
        await session.commit()
        return
    # Annotated: mypy otherwise joins the two row types to their common base,
    # which has neither counter.
    rows: list[DurableTask | ModelAllowance] = [*chain, *shared]
    if any(row.tokens_reserved < receipt.reserved_tokens
           or row.cost_reserved_usd_nanos < receipt.reserved_cost_usd_nanos for row in rows):
        receipt.state, receipt.error_code = "uncertain", "reservation_counters_invalid"
        await session.commit()
        return
    for row in rows:
        row.tokens_reserved -= receipt.reserved_tokens
        row.cost_reserved_usd_nanos -= receipt.reserved_cost_usd_nanos
    receipt.state, receipt.error_code = NO_EXECUTION, error_code
    receipt.accounted_tokens, receipt.accounted_cost_usd_nanos = 0, 0
    await session.commit()


async def settle(session: AsyncSession, receipt_id: str, result: ModelResult) -> None:
    receipt = await session.get(ModelCall, receipt_id)
    if receipt is None:
        raise ModelBudgetUnavailable("model reservation is missing")
    # A paid call is accounted even after cancellation; it gains no permission
    # to release its output. The caller rechecks current authority afterwards.
    chain = await tasks.task_chain(session, receipt.task_id, lock=True)
    receipt = (await session.execute(select(ModelCall).where(
        ModelCall.id == receipt_id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one()
    digest = hashlib.sha256(result.text.encode()).hexdigest()
    if receipt.state == "settled":
        if (receipt.result_hash != digest or receipt.model != result.model
                or receipt.actual_input_tokens != result.input_tokens
                or receipt.actual_output_tokens != result.output_tokens
                or receipt.usage_source != result.usage_source
                or receipt.finish_reason != result.finish_reason):
            raise ModelBudgetUnavailable("settled model result cannot be replaced")
        await session.commit()
        return
    if receipt.state == "exceeded":
        raise tasks.TaskStateError("model usage exceeded its authorised reservation")
    if receipt.state not in ("reserved", "uncertain", "reconciled", "usage_disputed"):
        # e.g. no_execution: the hold was already returned. A late answer must not
        # subtract it again from counters that other in-flight calls still use.
        raise ModelBudgetUnavailable("model reservation is closed; late answer withheld")
    if (type(result.input_tokens) is not int or type(result.output_tokens) is not int
            or not 0 < result.input_tokens <= 1000000000
            or not 0 <= result.output_tokens <= 1000000000
            or (bool(result.text.strip()) and result.output_tokens == 0)
            or result.usage_source not in ("provider_response", "test_fixture")
            or result.model != receipt.model):
        if receipt.state in ("reconciled", "usage_disputed"):
            try:
                await model_reconciliation.record_late_usage(
                    session, receipt, chain, input_tokens=None, output_tokens=None,
                    usage_source=None,
                )
            except (model_reconciliation.UsageStateError, allowances.AllowanceBindingError) as exc:
                raise ModelBudgetUnavailable(str(exc)) from exc
            raise ModelBudgetUnavailable("late model usage is unavailable; resolution retained")
        receipt.state = "uncertain"
        receipt.error_code = "usage_unavailable"
        await session.commit()
        raise ModelBudgetUnavailable("model usage is unavailable; reservation retained")
    if receipt.state in ("reconciled", "usage_disputed"):
        try:
            await model_reconciliation.record_late_usage(
                session, receipt, chain, input_tokens=result.input_tokens,
                output_tokens=result.output_tokens, usage_source=result.usage_source,
            )
        except (model_reconciliation.UsageStateError, allowances.AllowanceBindingError) as exc:
            raise ModelBudgetUnavailable(str(exc)) from exc
        raise ModelBudgetUnavailable("model usage was reconciled; late answer withheld")
    cost = (result.input_tokens * receipt.input_rate_usd_nanos
            + result.output_tokens * receipt.output_rate_usd_nanos)
    try:
        shared = await allowances.lock_original(session, receipt)
    except allowances.AllowanceBindingError:
        receipt.actual_input_tokens = result.input_tokens
        receipt.actual_output_tokens = result.output_tokens
        receipt.usage_source = result.usage_source
        receipt.allowance_status = "unassigned"
        receipt.state = "uncertain"
        receipt.error_code = "allowance_binding_invalid"
        await session.commit()
        raise
    exceeded = (result.input_tokens > receipt.counted_input_tokens
                or result.output_tokens > receipt.max_output_tokens)
    holders: list[DurableTask | ModelAllowance] = [*chain, *shared]
    if any(row.tokens_reserved < receipt.reserved_tokens
           or row.cost_reserved_usd_nanos < receipt.reserved_cost_usd_nanos
           for row in holders):
        receipt.state, receipt.error_code = "uncertain", "reservation_counters_invalid"
        await session.commit()
        raise ModelBudgetUnavailable("reservation counters are inconsistent; held for repair")
    for task in chain:
        task.tokens_reserved -= receipt.reserved_tokens
        task.cost_reserved_usd_nanos -= receipt.reserved_cost_usd_nanos
        task.tokens_used += result.input_tokens + result.output_tokens
        task.cost_accounted_usd_nanos += cost
    for row in shared:
        row.tokens_reserved -= receipt.reserved_tokens
        row.cost_reserved_usd_nanos -= receipt.reserved_cost_usd_nanos
        row.tokens_used += result.input_tokens + result.output_tokens
        row.cost_accounted_usd_nanos += cost
    receipt.actual_input_tokens = result.input_tokens
    receipt.actual_output_tokens = result.output_tokens
    receipt.accounted_tokens = result.input_tokens + result.output_tokens
    receipt.usage_source = result.usage_source
    receipt.finish_reason = result.finish_reason
    receipt.accounted_cost_usd_nanos = cost
    receipt.state = "exceeded" if exceeded else "settled"
    if exceeded:
        receipt.error_code = "provider_usage_exceeded_reservation"
        await tasks.expire_tree(
            session, chain[0], "Model usage exceeded its authorised reservation",
        )
    else:
        receipt.result_text = result.text
        receipt.result_hash = digest
    await session.commit()
    if exceeded:
        raise tasks.TaskStateError("model usage exceeded its authorised reservation")
