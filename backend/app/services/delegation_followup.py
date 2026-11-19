"""Bounded, model-free reminders and review expiry with fenced task commits."""

from __future__ import annotations

import json
from datetime import UTC, datetime, time, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.budget import ResourceBudgetUnavailable
from app.models.delegation_runtime import DelegationExecution, DelegationFollowup
from app.models.durable import ProcessingJob
from app.models.network import AgentMessage, HumanReview
from app.models.professional import AgentConfiguration
from app.services import delegation_runtime as runtime
from app.services import inbox, professional_service, task_projection, task_service, thread_control
from app.services.durable_step import AuthorityProof, StepRequest, commit_step, hash_payload

if TYPE_CHECKING:
    from app.workers.processor import Claim

TEMPLATE = "Would you like to continue this enquiry? You can reply or cancel it."


def quiet_until(now: datetime, quiet: object) -> datetime | None:
    if quiet is None:
        return None
    from app.services.delegation_contract import QuietHours

    value = QuietHours.model_validate(quiet)
    zone = ZoneInfo(value.timezone)
    local = now.astimezone(zone)
    start, end = time.fromisoformat(value.start), time.fromisoformat(value.end)
    current = local.timetz().replace(tzinfo=None)
    inside = start <= current < end if start < end else current >= start or current < end
    if not inside:
        return None
    end_date = local.date() + timedelta(days=int(start >= end and current >= start))
    # The later fold cannot release before either interpretation of the end.
    return datetime.combine(end_date, end, tzinfo=zone).replace(fold=1).astimezone(UTC)


async def schedule(
    session: AsyncSession,
    context: tuple[runtime.Snapshot, runtime.Snapshot, DelegationExecution],
    inbound: AgentMessage,
) -> None:
    original, current, execution = context
    delays = sorted(
        set(original.policy.limits.followup_delays_seconds)
        & set(current.policy.limits.followup_delays_seconds)
    )
    if (
        not delays
        or original.policy.followup_template != "request_open_v1"
        or current.policy.followup_template != "request_open_v1"
    ):
        return
    previous = await session.scalar(
        select(DelegationFollowup.id)
        .where(
            DelegationFollowup.execution_id == execution.id,
            DelegationFollowup.kind == "reminder",
        )
        .limit(1)
    )
    if previous:
        return
    now = await task_service.database_time(session)
    for ordinal, delay in enumerate(delays, 1):
        due = now + timedelta(seconds=delay)
        if due < execution.deadline:
            session.add(
                DelegationFollowup(
                    execution_id=execution.id,
                    origin_message_id=inbound.id,
                    ordinal=ordinal,
                    kind="reminder",
                    due_at=due,
                    state="scheduled",
                )
            )


async def schedule_review(
    session: AsyncSession, inbound: AgentMessage, review: HumanReview
) -> None:
    config = await professional_service.published_config_for_agent(
        session, inbound.recipient_agent_id
    )
    if config is None or not config.policy_revision:
        return
    context = await runtime.request_context(session, inbound, config)
    assert context is not None
    original, current, execution = context
    due = min(
        review.created_at
        + timedelta(
            seconds=min(
                original.policy.review.deadline_seconds, current.policy.review.deadline_seconds
            )
        ),
        execution.deadline,
    )
    session.add(
        DelegationFollowup(
            execution_id=execution.id,
            origin_message_id=inbound.id,
            ordinal=0,
            kind="review_timeout",
            due_at=due,
            state="scheduled",
        )
    )


async def enqueue_due(session: AsyncSession, *, limit: int) -> list[str]:
    now = await task_service.database_time(session)
    candidates = list(
        (
            await session.execute(
                select(DelegationFollowup.id)
                .where(
                    DelegationFollowup.state == "scheduled",
                    DelegationFollowup.due_at <= now,
                )
                .order_by(DelegationFollowup.due_at, DelegationFollowup.id)
                .limit(limit)
            )
        ).scalars()
    )
    await session.rollback()
    ids = []
    for identity in candidates:
        row = await session.get(DelegationFollowup, identity)
        origin = await session.get(AgentMessage, row.origin_message_id) if row else None
        if row is None or origin is None:
            await session.rollback()
            continue
        try:
            await task_service.validate_peer_request(session, origin)
        except task_service.TaskStateError:
            await session.rollback()
            current = await session.get(DelegationFollowup, identity)
            if current and current.state == "scheduled":
                current.state, current.stop_reason = "stopped", "client_authority_unavailable"
                await session.commit()
            continue
        row = (
            await session.execute(
                select(DelegationFollowup)
                .where(
                    DelegationFollowup.id == identity,
                    DelegationFollowup.state == "scheduled",
                )
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if row is None:
            await session.rollback()
            continue
        job = await session.scalar(
            select(ProcessingJob).where(ProcessingJob.delegation_followup_id == row.id)
        )
        if job is None:
            job = ProcessingJob(kind="delegation_followup", delegation_followup_id=row.id)
            session.add(job)
        elif job.state == "done":
            job.state, job.outcome, job.error = "queued", None, None
            job.lease_expires_at, job.task_fencing_token, job.task_state_revision = None, None, None
            job.dispatched_at, job.dispatch_error = None, None
            job.dispatch_seq += 1
            job.attempts = 0  # Deliberate quiet-hours waiting is not a failed paid attempt.
        else:
            await session.rollback()
            continue
        await session.flush()
        row.state = "queued"
        ids.append(job.id)
        await session.commit()
    return ids


async def conditions(
    session: AsyncSession, row: DelegationFollowup
) -> tuple[str, str, runtime.Snapshot | None]:
    now = await task_service.database_time(session)
    origin = await session.get(AgentMessage, row.origin_message_id, populate_existing=True)
    if origin is None:
        return "stop", "origin_missing", None
    await task_service.validate_peer_request(session, origin)
    act_status = await professional_service.agent_may_act_now(
        session, origin.recipient_agent_id
    )
    if not act_status.allowed or act_status.config is None:
        return "stop", act_status.code or "agent_stopped", None
    config = act_status.config
    if not config.policy_revision:
        return "stop", "delegation_changed", None
    if row.kind == "review_timeout":
        # Expiry removes authority even when the execution deadline has already
        # passed. It must not require the send authority that it is closing.
        execution = await session.get(DelegationExecution, row.execution_id)
        if execution is None:
            return "stop", "execution_missing", None
        original_config = await session.get(AgentConfiguration, execution.config_id)
        if original_config is None:
            return "stop", "original_configuration_missing", None
        original = await runtime.snapshot(session, original_config)
        current = await runtime.snapshot(session, config)
        review = (
            await session.execute(
                select(HumanReview)
                .where(
                    HumanReview.originating_message_id == origin.id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if review is None or review.state != "pending":
            return "stop", "review_already_resolved", current
        deadline = min(
            review.created_at
            + timedelta(
                seconds=min(
                    original.policy.review.deadline_seconds,
                    current.policy.review.deadline_seconds,
                )
            ),
            execution.deadline,
        )
        if deadline > now:
            return "defer", deadline.isoformat(), current
        return "expire_review", "review_deadline", current
    context = await runtime.request_context(session, origin, config)
    assert context is not None
    original, current, execution = context
    await thread_control.require_agent(session, origin.thread_id)
    if (
        original.policy.followup_template != "request_open_v1"
        or current.policy.followup_template != "request_open_v1"
        or row.ordinal > len(original.policy.limits.followup_delays_seconds)
        or original.policy.limits.followup_delays_seconds[row.ordinal - 1]
        not in current.policy.limits.followup_delays_seconds
    ):
        return "stop", "followup_not_currently_permitted", current
    newer = await session.scalar(
        select(AgentMessage.id)
        .where(
            AgentMessage.thread_id == origin.thread_id,
            AgentMessage.sender_agent_id == origin.sender_agent_id,
            AgentMessage.created_at > origin.created_at,
        )
        .limit(1)
    )
    if newer:
        return "stop", "client_has_replied", current
    job = await session.scalar(select(ProcessingJob).where(ProcessingJob.message_id == origin.id))
    for snap in (original, current):
        selected_mode, _ = runtime.decision(
            snap.policy,
            kind=origin.message_type,
            jurisdiction=job.jurisdiction if job else None,
            topic=job.category if job else None,
            recipient=origin.sender_agent_id,
            facts=set(json.loads(origin.payload).get("facts", {})),
            now=now,
        )
        if selected_mode in ("prepare_only", "prohibited"):
            return "stop", "followup_scope_restricted", current
        rule = runtime.select_rule(snap.policy, origin.message_type)
        if (
            rule is None
            or rule.mode in ("prohibited", "prepare_only")
            or "send_reply" not in rule.allowed_tools
        ):
            return "stop", "followup_action_restricted", current
    deferred = [
        at
        for snap in (original, current)
        if (at := quiet_until(now, snap.policy.limits.quiet_hours)) is not None
    ]
    if deferred:
        return "defer", max(deferred).isoformat(), current
    await runtime.budget_check(session, origin, config, message=True)
    return "send", "approved_template_with_current_authority", current


async def authorize_message(
    session: AsyncSession, *, origin: AgentMessage, logical_id: str, payload: str
) -> None:
    row = await session.get(DelegationFollowup, logical_id.removeprefix("followup_"))
    if (
        row is None
        or row.origin_message_id != origin.id
        or row.state != "dispatching"
        or row.kind != "reminder"
        or json.loads(payload) != {"text": TEMPLATE}
    ):
        raise runtime.DelegationDenied("follow-up lacks its exact approved scheduled artifact")
    proof = session.info.get("guarded_authority")
    if (
        not isinstance(proof, AuthorityProof)
        or proof.action_type != "delegation_followup_commit"
        or proof.snapshot.get("followup_id") != row.id
    ):
        raise runtime.DelegationDenied("reminder delivery needs its guarded scheduled commit")
    action, _, _ = await conditions(session, row)
    if action != "send":
        raise runtime.DelegationDenied("scheduled follow-up no longer has current authority")


async def process(session: AsyncSession, claim: Claim) -> dict[str, str | None]:
    from app.services.worker_failure import record
    from app.workers import processor

    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    row = await session.get(DelegationFollowup, job.delegation_followup_id) if job else None
    origin = await session.get(AgentMessage, row.origin_message_id) if row else None
    if (
        job is None
        or row is None
        or origin is None
        or not origin.task_id
        or job.task_fencing_token is None
        or job.task_state_revision is None
    ):
        raise processor.StaleJobLeaseError("scheduled step has no proven task binding")
    task_id, row_id = origin.task_id, row.id
    token, revision = job.task_fencing_token, job.task_state_revision
    due_identity = hash_payload(row.due_at.isoformat())[:12]
    try:
        action, reason, current = await conditions(session, row)
        config_hash = current.config.content_hash if current else None
        input_hash = hash_payload(
            {
                "followup_id": row_id,
                "origin_hash": origin.payload_hash,
                "config_hash": config_hash,
                "kind": row.kind,
            }
        )
        result_hash = hash_payload(
            {
                "action": action,
                "reason": reason,
                "followup": row_id,
                "template": TEMPLATE if action == "send" else None,
            }
        )
        pending_review = await session.scalar(
            select(HumanReview.id).where(
                HumanReview.originating_message_id == origin.id,
                HumanReview.state == "pending",
            )
        )
        next_state = (
            "waiting_for_lawyer"
            if pending_review and action != "expire_review"
            else "waiting_for_user"
        )
        await session.rollback()

        async def authorize() -> AuthorityProof:
            chain = await task_service.validate_task(session, task_id, lock=True, permissions=True)
            current_row = (
                await session.execute(
                    select(DelegationFollowup)
                    .where(
                        DelegationFollowup.id == row_id,
                    )
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalar_one()
            observed, observed_reason, selected = await conditions(session, current_row)
            if (
                observed != action
                or observed_reason != reason
                or (selected.config.content_hash if selected else None) != config_hash
            ):
                raise runtime.DelegationDenied("scheduled authority changed while waiting")
            task = chain[-1]
            return AuthorityProof(
                "delegation_followup_commit",
                "allow",
                (reason,),
                {
                    "schema": "delegation-followup-authority-v1",
                    "task_id": task.id,
                    "owner_user_id": task.owner_user_id,
                    "actor_agent_id": task.agent_id,
                    "context_hash": input_hash,
                    "result_hash": result_hash,
                    "state_revision": task.state_revision,
                    "fencing_token": task.lease_fencing_token,
                    "followup_id": row_id,
                    "configuration_hash": config_hash,
                    "action": action,
                    "checked_at": (await task_service.database_time(session)).isoformat(),
                },
            )

        async def apply() -> dict[str, object]:
            current_row = await session.get(DelegationFollowup, row_id)
            assert current_row is not None
            current_origin = await session.get(AgentMessage, current_row.origin_message_id)
            assert current_origin is not None
            outcome: dict[str, str | None] = {"outcome": action, "reason": reason}
            if action == "send":
                current_row.state = "dispatching"
                await session.flush()
                message, _ = await inbox.stage_message(
                    session,
                    authenticated_agent_id=current_origin.recipient_agent_id,
                    msg=inbox.OutboundMessage(
                        thread_id=current_origin.thread_id,
                        client_message_id=f"followup_{row_id}",
                        recipient_agent_id=current_origin.sender_agent_id,
                        message_type="task_update",
                        purpose="approved enquiry follow-up",
                        payload=json.dumps({"text": TEMPLATE}),
                        in_reply_to=current_origin.id,
                    ),
                )
                message.provenance = "automated_under_policy"
                current_row.state, current_row.result_message_id = "sent", message.id
                from app.services.professional_agent import ProfessionalReply

                await processor._record_outcome_turn(
                    session,
                    inbound=current_origin,
                    reply=ProfessionalReply(message.id, None, "answered", "automated_under_policy"),
                )
                outcome["reply_message_id"] = message.id
            elif action == "expire_review":
                review = await session.scalar(
                    select(HumanReview).where(
                        HumanReview.originating_message_id == current_origin.id,
                        HumanReview.state == "pending",
                    )
                )
                if review:
                    review.state, review.decided_by_user_id = "invalidated", None
                execution = await session.get(DelegationExecution, current_row.execution_id)
                if execution:
                    execution.state = "stopped"
                current_row.state, current_row.stop_reason = "expired", reason
            elif action == "defer":
                current_row.state, current_row.due_at = "scheduled", datetime.fromisoformat(reason)
            else:
                current_row.state, current_row.stop_reason = "stopped", reason
            await processor.stage_completion(
                session, claim, state="done", outcome=outcome, error=None
            )
            return {
                "schema": "delegation-followup-commit-v1",
                "result_hash": result_hash,
                "outcome": outcome,
            }

        await commit_step(
            session,
            StepRequest(
                task_id=task_id,
                step_id="delegation.followup:" + row_id + ":" + due_identity,
                fencing_token=token,
                expected_state_revision=revision,
                input_hash=input_hash,
                next_state=next_state,
                job_id=claim.job_id,
                job_lease_token=claim.lease_token,
                result_hash=result_hash,
            ),
            authorize=authorize,
            apply=apply,
        )
        await task_projection.recover_job(session, claim.job_id)
        return outcome_from(action, reason)
    except (ResourceBudgetUnavailable, task_service.TaskPermissionError) as exc:
        return await record(session, claim, reason=str(exc))


def outcome_from(action: str, reason: str) -> dict[str, str | None]:
    return {"outcome": action, "reason": reason}
