"""Fenced message-budget stops and explicit owner resumes, without new grants."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.models.durable import DurableTask
from app.models.identity import AgentIdentity
from app.models.message_budget import MessageAllowance, TaskBudgetResume, TaskBudgetWait
from app.services import task_service
from app.services.durable_step import hash_payload

if TYPE_CHECKING:
    from app.services.message_budget import Context, MessageBudgetUnavailable

Observation = tuple[str, int, int, str, str]


def binding(task: DurableTask) -> dict[str, Any]:
    return {
        key: getattr(task, key)
        for key in (
            "id",
            "owner_user_id",
            "agent_id",
            "matter_id",
            "parent_task_id",
            "mandate_id",
            "recipient_agent_id",
            "goal",
            "plan_version",
            "max_messages",
            "max_hop_depth",
            "max_tokens",
            "max_model_calls",
            "max_cost_usd_nanos",
        )
    } | {"expires_at": task.expires_at.astimezone(UTC).isoformat() if task.expires_at else None}


def observe(task: DurableTask) -> Observation:
    return (
        task.id,
        task.state_revision,
        task.lease_fencing_token,
        task.state,
        hash_payload(binding(task)),
    )


async def matching_chain(session: AsyncSession, context: Context) -> list[DurableTask]:
    if not context.personal_task_id or not context.tasks:
        return []
    try:
        chain = await task_service.task_chain(session, context.personal_task_id, lock=True)
    except (task_service.TaskOwnershipError, task_service.TaskStateError):
        return []
    if (
        tuple(observe(task) for task in chain) != context.tasks
        or any(
            task.budget_wait_id
            or task.cancel_requested
            or task.state not in task_service.EXECUTABLE
            for task in chain
        )
        or chain[-1].owner_user_id != context.user_id
        or chain[-1].agent_id != context.sender_id
    ):
        return []
    sender = await session.scalar(
        select(AgentIdentity)
        .where(
            AgentIdentity.id == context.sender_id,
        )
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if (
        sender is None
        or sender.status != "active"
        or sender.agent_type != "personal"
        or sender.owner_user_id != context.user_id
        or sender.owner_org_id is not None
        or sender.revision != context.revision
        or sender.capability_version != context.capability_version
    ):
        return []
    return chain


async def scope_snapshot(
    session: AsyncSession,
    rows: list[MessageAllowance],
) -> list[dict[str, Any]]:
    from app.services import message_budget as budgets

    used = await budgets.counts(session, [row.id for row in rows])
    result = []
    for row in rows:
        version = (
            await budgets.current(session, row.scope_key) if row.scope_key != "platform" else None
        )
        result.append(
            {
                "allowance_id": row.id,
                "scope_key": row.scope_key,
                "period_start": row.period_start.isoformat(),
                "max_messages": min(
                    row.max_messages, version.max_messages if version else row.max_messages
                ),
                "messages_admitted": used.get(row.id, 0),
                "policy_version_id": version.id if version else None,
                "policy_hash": version.snapshot_hash if version else None,
            }
        )
    return result


async def stop_guard(
    session: AsyncSession,
    task: DurableTask,
    reason: str,
    *,
    period: date | None = None,
) -> datetime | None:
    state = task.state
    changed = (
        await session.execute(
            text(
                "WITH instant AS MATERIALIZED (SELECT clock_timestamp() AS checked_at) "
                "UPDATE durable_tasks SET state='waiting_for_user', paused_from_state=state, "
                "paused_by_task_id=:root, stop_reason=:reason, state_revision=state_revision+1, "
                "lease_fencing_token=lease_fencing_token+1, lease_expires_at=NULL FROM instant "
                "WHERE id=:id AND state_revision=:revision AND lease_fencing_token=:fence "
                "AND owner_user_id=:owner AND agent_id=:agent AND state=:state "
                "AND cancel_requested=false AND budget_wait_id IS NULL "
                "AND (CAST(:period AS date) IS NULL OR CAST(:period AS date)="
                "(instant.checked_at AT TIME ZONE 'UTC')::date) "
                "RETURNING state_revision, lease_fencing_token, instant.checked_at",
            ),
            {
                "id": task.id,
                "root": task.id,
                "owner": task.owner_user_id,
                "agent": task.agent_id,
                "state": state,
                "revision": task.state_revision,
                "fence": task.lease_fencing_token,
                "reason": reason,
                "period": period,
            },
        )
    ).first()
    if changed is None:
        return None
    for key, value in {
        "state": "waiting_for_user",
        "paused_from_state": state,
        "paused_by_task_id": task.id,
        "stop_reason": reason,
        "state_revision": changed[0],
        "lease_fencing_token": changed[1],
        "lease_expires_at": None,
    }.items():
        set_committed_value(task, key, value)
    checked_at: datetime = changed[2]
    return checked_at


async def stage_wait(
    session: AsyncSession,
    error: MessageBudgetUnavailable,
    chain: list[DurableTask],
    rows: list[MessageAllowance],
) -> None:
    from app.services import message_budget as budgets

    now = (await task_service.database_time(session)).astimezone(UTC)
    if not chain or error.kind != "capacity" or now.date() != error.context.period:
        return
    scopes = await scope_snapshot(session, rows)
    if not any(row["messages_admitted"] >= row["max_messages"] for row in scopes):
        return  # An owner may have raised the limit after the rejected transaction.
    if await budgets.unallocated_gap(session, error.context.owner_key):
        return  # Do not invent a capacity diagnosis for incomplete accounting.
    task = chain[-1]
    if any(row.expires_at is not None and row.expires_at <= now for row in chain):
        await task_service.expire_tree(session, task, "Task lifetime exhausted")
        return
    tree = await task_service.descendants(session, task)
    stopping = [
        row
        for row in tree
        if row.state in task_service.EXECUTABLE
        and not row.cancel_requested
        and row.budget_wait_id is None
    ]
    entries = [
        {
            "id": row.id,
            "binding_hash": hash_payload(binding(row)),
            "from_state": row.state,
            "revision": row.state_revision,
            "fence": row.lease_fencing_token,
        }
        for row in stopping
    ]
    wait_id = hash_payload(
        {
            "schema": "task-message-wait-identity-v1",
            "task_id": task.id,
            "observations": error.context.tasks,
        }
    )[:32]
    if await session.get(TaskBudgetWait, wait_id) is not None:
        raise task_service.TaskStateError("budget wait history requires investigation")
    reason = str(error)[:512]
    checked = await stop_guard(session, task, reason, period=error.context.period)
    if checked is None:
        if (await task_service.database_time(session)).astimezone(
            UTC
        ).date() != error.context.period:
            return
        raise task_service.TaskStateError("task changed before the budget stop")
    snapshot = {
        "schema": "task-message-budget-wait-v1",
        "task_id": task.id,
        "wait_id": wait_id,
        "resource": "messages",
        "reason": reason,
        "sender_agent_id": error.context.sender_id,
        "owner_key": error.context.owner_key,
        "checked_at": checked.astimezone(UTC).isoformat(),
        "scopes": scopes,
        "tasks": entries,
        "decision": "deny",
        "grants_execution": False,
    }
    session.add(
        TaskBudgetWait(
            id=wait_id,
            task_id=task.id,
            resource="messages",
            snapshot=json.dumps(snapshot, sort_keys=True),
            snapshot_hash=hash_payload(snapshot),
        )
    )
    await session.flush()
    for child in stopping:
        if child.id != task.id and not await stop_guard(session, child, reason):
            raise task_service.TaskStateError("child changed before the budget stop")
        child.budget_wait_id = wait_id
        child.paused_by_task_id = task.id
        await task_service._stop_effects(session, child, paused=True)


async def validate_wait(
    session: AsyncSession,
    task: DurableTask,
    tree: list[DurableTask],
) -> TaskBudgetWait:
    wait = await session.get(TaskBudgetWait, task.budget_wait_id, populate_existing=True)
    try:
        if wait is None or wait.task_id != task.id or wait.resource != "messages":
            raise ValueError("resume the task that owns this budget wait")
        snapshot = json.loads(wait.snapshot)
        if (
            hash_payload(snapshot) != wait.snapshot_hash
            or snapshot["schema"] != "task-message-budget-wait-v1"
            or snapshot["task_id"] != task.id
            or snapshot["wait_id"] != wait.id
            or snapshot["decision"] != "deny"
            or snapshot["grants_execution"] is not False
            or snapshot["sender_agent_id"] != task.agent_id
            or snapshot["owner_key"] != "user:" + task.owner_user_id
        ):
            raise ValueError("budget wait evidence changed")
        entries = {row["id"]: row for row in snapshot["tasks"]}
        if len(entries) != len(snapshot["tasks"]) or task.id not in entries:
            raise ValueError("budget wait task bindings changed")
        for child in tree:
            if child.budget_wait_id != wait.id:
                continue
            entry = entries[child.id]
            if (
                entry["binding_hash"] != hash_payload(binding(child))
                or child.state != "waiting_for_user"
                or child.paused_by_task_id != task.id
                or child.paused_from_state != entry["from_state"]
                or child.state_revision != entry["revision"] + 1
                or child.lease_fencing_token != entry["fence"] + 1
            ):
                raise ValueError("waiting task changed")
        if await session.scalar(
            select(TaskBudgetResume.id).where(TaskBudgetResume.wait_id == wait.id)
        ):
            raise ValueError("this budget wait already has a resume receipt")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise task_service.TaskStateError(
            "budget wait requires investigation: " + str(exc)
        ) from exc
    return wait


async def resume_capacity(session: AsyncSession, task: DurableTask) -> list[dict[str, Any]]:
    from app.services import message_budget as budgets

    context = await budgets.begin(session, task.agent_id, None)
    allocation = await budgets.allocate(session, context)
    return await scope_snapshot(session, [row for row, _, _ in allocation.scopes])


async def record_resume(
    session: AsyncSession,
    wait: TaskBudgetWait,
    task: DurableTask,
    restoring: list[DurableTask],
    scopes: list[dict[str, Any]],
    deadline: datetime | None,
) -> None:
    checked: datetime | None = await session.scalar(
        text(
            "WITH instant AS MATERIALIZED (SELECT clock_timestamp() AS checked_at) "
            "UPDATE durable_tasks SET updated_at=instant.checked_at FROM instant "
            "WHERE id=:id AND budget_wait_id=:wait AND state='waiting_for_user' "
            "AND state_revision=:revision AND lease_fencing_token=:fence "
            "AND cancel_requested=false "
            "AND owner_user_id=:owner AND agent_id=:agent "
            "AND CAST(:period AS date)=(instant.checked_at AT TIME ZONE 'UTC')::date "
            "AND (CAST(:deadline AS timestamptz) IS NULL OR :deadline>instant.checked_at) "
            "AND (expires_at IS NULL OR expires_at>instant.checked_at) "
            "RETURNING instant.checked_at",
        ),
        {
            "id": task.id,
            "wait": wait.id,
            "revision": task.state_revision,
            "fence": task.lease_fencing_token,
            "owner": task.owner_user_id,
            "agent": task.agent_id,
            "period": scopes[0]["period_start"],
            "deadline": deadline,
        },
    )
    if checked is None:
        raise task_service.TaskStateError("task changed before budget resume")
    snapshot = {
        "schema": "task-message-budget-resume-v1",
        "wait_id": wait.id,
        "wait_hash": wait.snapshot_hash,
        "task_id": task.id,
        "actor_user_id": task.owner_user_id,
        "scopes": scopes,
        "restoring": [
            {
                "id": row.id,
                "state": row.paused_from_state,
                "revision": row.state_revision,
                "fence": row.lease_fencing_token,
            }
            for row in restoring
        ],
        "checked_at": checked.astimezone(UTC).isoformat(),
        "grants_execution": False,
    }
    session.add(
        TaskBudgetResume(
            wait_id=wait.id,
            actor_user_id=task.owner_user_id,
            snapshot=json.dumps(snapshot, sort_keys=True),
            snapshot_hash=hash_payload(snapshot),
        )
    )
