"""Owner controls for durable work, independent of disclosure-mandate state.

Task rows are locked before their jobs, reviews and outbox entries. Stopping a
task fences its workers and holds/cancels future effects in the same transaction.
An effect already in dispatch requires reconciliation, never an automatic resend.
"""
from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.conversation import ConversationRequest
from app.models.durable import TASK_STATES, DurableTask, OutboxEvent, ProcessingJob
from app.models.identity import AgentIdentity
from app.models.network import (
    AgentInboxReceipt,
    AgentMandate,
    AgentMessage,
    HumanReview,
    NetworkThread,
)
from app.services.inquiry_service import _load_owned

TERMINAL = frozenset({"succeeded", "failed", "cancelled", "expired"})
STOPPED = TERMINAL | {"paused"}
EXECUTABLE = frozenset(TASK_STATES) - STOPPED


class TaskOwnershipError(RuntimeError):
    """The caller cannot control this task."""


class TaskStateError(RuntimeError):
    """Current task state or authority does not permit the requested action."""


class TaskPermissionError(TaskStateError):
    """Task execution needs current disclosure permission, not a past snapshot."""


class TaskLimitError(TaskStateError):
    """No action was staged; the caller records the stop after rolling back."""

    def __init__(
        self, task_id: str, reason: str, *, dimension: str = "messages", message_cost: int = 1,
        token_cost: int = 0, cost_usd_nanos: int = 0,
        recipient_agent_id: str | None = None, cycle_include_task: bool = False,
    ):
        super().__init__(reason)
        self.task_id = task_id
        self.reason = reason
        self.dimension = dimension
        self.message_cost = message_cost
        self.token_cost = token_cost
        self.cost_usd_nanos = cost_usd_nanos
        self.recipient_agent_id = recipient_agent_id
        self.cycle_include_task = cycle_include_task


async def database_time(session: AsyncSession) -> datetime:
    now: datetime = (await session.execute(select(func.clock_timestamp()))).scalar_one()
    return now


async def _row(
    session: AsyncSession, task_id: str, *, lock: bool = False,
) -> DurableTask:
    stmt = select(DurableTask).where(DurableTask.id == task_id)
    if lock:
        stmt = stmt.with_for_update()
    task = (
        await session.execute(stmt.execution_options(populate_existing=True))
    ).scalar_one_or_none()
    if task is None:
        raise TaskOwnershipError("task not accessible")
    return task


async def task_chain(
    session: AsyncSession, task_id: str, *, lock: bool = False,
) -> list[DurableTask]:
    """Immutable ancestry, locked root first under the matter's authority lock."""
    reverse: list[DurableTask] = []
    seen: set[str] = set()
    current: str | None = task_id
    while current is not None:
        if current in seen or len(seen) >= 33:
            raise TaskStateError("invalid task delegation chain")
        seen.add(current)
        task = await _row(session, current)
        if reverse and (task.owner_user_id != reverse[0].owner_user_id
                        or task.agent_id != reverse[0].agent_id
                        or task.matter_id != reverse[0].matter_id):
            raise TaskOwnershipError("task ancestry crosses its owner or matter")
        reverse.append(task)
        current = task.parent_task_id
    chain = list(reversed(reverse))
    if lock:
        root = chain[0]
        if root.matter_id:
            await _load_owned(session, root.matter_id, root.owner_user_id, lock=True)
        chain = [await _row(session, task.id, lock=True) for task in chain]
    return chain


async def load_task(
    session: AsyncSession, task_id: str, *, lock: bool = False,
) -> DurableTask:
    return (await task_chain(session, task_id, lock=lock))[-1]


async def validate_task(
    session: AsyncSession, task_id: str, *, lock: bool = False, permissions: bool = False,
) -> list[DurableTask]:
    chain = await task_chain(session, task_id, lock=lock)
    now = await database_time(session)
    for task in chain:
        require_executable(task)
        if task.expires_at is not None and task.expires_at <= now:
            raise TaskLimitError(task.id, "Task lifetime exhausted", dimension="lifetime")
    if permissions:
        await validate_permissions(session, chain, lock=lock)
    return chain


async def validate_permissions(
    session: AsyncSession, chain: list[DurableTask], *, lock: bool,
) -> None:
    now = await database_time(session)
    root = chain[0]
    if root.mandate_id is None:
        from app.documents.work import require_authority as require_document_work
        from app.services.builder_work import require_authority as require_builder_authority
        from app.services.conversation_work import require_personal_authority
        from app.services.direct_chat import require_authority as require_direct_chat
        from app.services.translation_work import require_authority as require_translation
        if (await require_builder_authority(session, root) is None
                and await require_translation(session, root) is None
                and await require_document_work(session, root) is None
                and await require_direct_chat(session, root) is None):
            await require_personal_authority(session, root)
    else:
        stmt = select(AgentMandate).where(AgentMandate.id == root.mandate_id)
        if lock:
            stmt = stmt.with_for_update()
        mandate = (await session.execute(
            stmt.execution_options(populate_existing=True),
        )).scalar_one_or_none()
        if (mandate is None or mandate.state != "active" or mandate.needs_reconsent
                or (mandate.expires_at and mandate.expires_at < now.date().isoformat())
                or mandate.grantor_user_id != root.owner_user_id
                or mandate.grantee_agent_id != root.agent_id
                or mandate.matter_id != root.matter_id
                or root.max_messages > mandate.max_messages
                or root.max_hop_depth > mandate.max_hop_depth
                or root.max_tokens > mandate.max_tokens
                or root.max_cost_usd_nanos > mandate.max_cost_usd_nanos):
            raise TaskPermissionError("task disclosure permission is not currently active")
        if mandate.max_model_calls is not None and (
            root.max_model_calls is None or root.max_model_calls > mandate.max_model_calls
        ):
            raise TaskPermissionError("task model-call allowance exceeds its confirmed grant")
    agent_query = select(AgentIdentity).where(AgentIdentity.id == root.agent_id)
    if lock:
        agent_query = agent_query.with_for_update(read=True)
    agent = (await session.execute(agent_query.execution_options(
        populate_existing=True,
    ))).scalar_one_or_none()
    if (agent is None or agent.status != "active" or agent.owner_user_id != root.owner_user_id
            or agent.owner_org_id is not None
            or (root.mandate_id is None and agent.agent_type != "personal")):
        raise TaskPermissionError("task agent is not currently authorised for its owner")


async def validate_peer_request(
    session: AsyncSession, message: AgentMessage, *, lock: bool = True,
) -> list[DurableTask]:
    """A received request retains only its currently named recipient/type grant."""
    if message.task_id is None:
        raise TaskPermissionError("peer request has no current task permission")
    chain = await validate_task(session, message.task_id, lock=lock, permissions=True)
    root, task = chain[0], chain[-1]
    mandate = (await session.get(AgentMandate, root.mandate_id, populate_existing=True)
               if root.mandate_id else None)
    thread = await session.get(NetworkThread, message.thread_id, populate_existing=True)
    if mandate is None and root.mandate_id is None:
        # A direct chat: the open grant (checked in validate_task) is the scope,
        # and the Gate checked what each message carries when it was sent.
        from app.services import direct_chat

        grant = await direct_chat.require_authority(session, root)
        if (grant is None or thread is None or message.mandate_id is not None
                or message.thread_id != grant.thread_id
                or message.sender_agent_id != grant.initiator_agent_id
                or message.sender_agent_id != thread.initiator_agent_id
                or message.recipient_agent_id != grant.recipient_agent_id
                or message.recipient_agent_id != thread.recipient_agent_id
                or task.matter_id != thread.matter_id
                or message.message_type not in direct_chat.PERSONAL_REQUEST_TYPES):
            raise TaskPermissionError(
                "peer request is outside its current recipient or message scope")
        return chain
    if (mandate is None or thread is None or message.mandate_id != mandate.id
            or message.sender_agent_id != root.agent_id
            or message.sender_agent_id != thread.initiator_agent_id
            or message.recipient_agent_id != thread.recipient_agent_id
            or task.matter_id != thread.matter_id
            or task.recipient_agent_id not in (None, message.recipient_agent_id)
            or message.recipient_agent_id not in {
                value.strip() for value in mandate.allowed_recipient_agent_ids.split(",")}
            or message.message_type not in {
                value.strip() for value in mandate.allowed_message_types.split(",")}):
        raise TaskPermissionError("peer request is outside its current recipient or message scope")
    return chain


async def descendants(
    session: AsyncSession, task: DurableTask, *, lock: bool = True,
) -> list[DurableTask]:
    """Caller holds the ancestry locks; child creation takes the same root lock."""
    result = [task]
    seen = {task.id}
    frontier = [task.id]
    while frontier:
        stmt = select(DurableTask).where(DurableTask.parent_task_id.in_(frontier))
        if lock:
            stmt = stmt.with_for_update()
        rows = (await session.execute(
            stmt.order_by(DurableTask.id).execution_options(populate_existing=True)
        )).scalars().all()
        frontier = []
        for child in rows:
            if (child.id in seen or child.owner_user_id != task.owner_user_id
                    or child.agent_id != task.agent_id or child.matter_id != task.matter_id):
                raise TaskStateError("invalid child-task ownership or cycle")
            seen.add(child.id)
            result.append(child)
            frontier.append(child.id)
    return result


async def create(
    session: AsyncSession, *, owner_user_id: str, agent_id: str, matter_id: str | None,
    goal: str, max_messages: int = 6, max_hop_depth: int = 0,
    parent_task_id: str | None = None, recipient_agent_id: str | None = None,
    expires_at: datetime | None = None,
    max_tokens: int | None = None, max_cost_usd_nanos: int | None = None,
    max_model_calls: int | None = None,
) -> DurableTask:
    agent = await session.get(AgentIdentity, agent_id)
    if agent is None or agent.owner_user_id != owner_user_id or agent.status != "active":
        raise TaskOwnershipError("task agent not accessible")
    if matter_id:
        await _load_owned(session, matter_id, owner_user_id, lock=True)
    if max_messages < 0 or not 0 <= max_hop_depth <= 32:
        raise TaskStateError("invalid task budget")
    goal = goal.strip()
    if not goal or len(goal) > 10000:
        raise TaskStateError("task goal must contain between 1 and 10000 characters")
    settings = get_settings()
    tokens = settings.task_default_max_tokens if max_tokens is None else max_tokens
    cost = (settings.task_default_max_cost_usd_nanos
            if max_cost_usd_nanos is None else max_cost_usd_nanos)
    calls: int | None = (settings.task_default_max_model_calls
                         if max_model_calls is None else max_model_calls)
    if type(calls) is not int or not 0 <= calls <= 1000000:
        raise TaskStateError("invalid model-call budget")
    if not 0 <= tokens <= 1000000000 or not 0 <= cost <= 1000000000000:
        raise TaskStateError("invalid model budget")
    now = await database_time(session)
    deadline = expires_at or now + timedelta(seconds=get_settings().task_default_lifetime_seconds)
    if deadline.tzinfo is None or deadline <= now:
        raise TaskStateError("task deadline must be a future timezone-aware time")
    mandate_id = None
    if parent_task_id:
        parent = await _owned_task(session, parent_task_id, owner_user_id)
        chain = await validate_task(session, parent.id, lock=True)
        if parent.agent_id != agent_id or parent.matter_id != matter_id:
            raise TaskOwnershipError("child must retain its parent's agent and matter")
        if parent.max_hop_depth == 0:
            raise TaskLimitError(
                parent.id, "Task delegation depth budget exhausted", dimension="hops",
            )
        if max_hop_depth >= parent.max_hop_depth:
            raise TaskStateError("delegation depth exceeds the parent allowance")
        if max_messages > parent.max_messages:
            raise TaskStateError("child message allowance exceeds its parent")
        if max_tokens is None:
            tokens = parent.max_tokens
        if max_cost_usd_nanos is None:
            cost = parent.max_cost_usd_nanos
        if tokens > parent.max_tokens or cost > parent.max_cost_usd_nanos:
            raise TaskStateError("child model allowance exceeds its parent")
        from app.services.model_call_limits import task_cap

        if max_model_calls is None:
            calls = parent.max_model_calls
        elif max_model_calls > task_cap(parent):
            raise TaskStateError("child model-call allowance exceeds its parent")
        if recipient_agent_id and recipient_agent_id in {t.recipient_agent_id for t in chain}:
            raise TaskLimitError(
                parent.id, "delegation would repeat a recipient in its ancestry", dimension="cycle",
                recipient_agent_id=recipient_agent_id, cycle_include_task=True,
            )
        root = chain[0]
        if len(await descendants(session, root)) >= 100:
            raise TaskStateError("task tree reached its platform limit")
        deadlines = [t.expires_at for t in chain if t.expires_at is not None]
        if deadlines:
            deadline = min(deadline, *deadlines)
        mandate_id = root.mandate_id
        if recipient_agent_id:
            mandate = await session.get(AgentMandate, mandate_id) if mandate_id else None
            if (mandate is None
                    or recipient_agent_id not in mandate.allowed_recipient_agent_ids.split(",")):
                raise TaskStateError("recipient is outside the parent disclosure permission")
    elif recipient_agent_id:
        raise TaskStateError("recipient-bound branches require an approved parent task")
    task = DurableTask(
        owner_user_id=owner_user_id, agent_id=agent_id, matter_id=matter_id, goal=goal,
        max_messages=max_messages, max_hop_depth=max_hop_depth, expires_at=deadline,
        parent_task_id=parent_task_id, recipient_agent_id=recipient_agent_id, mandate_id=mandate_id,
        max_tokens=tokens, max_cost_usd_nanos=cost,
        max_model_calls=calls,
    )
    session.add(task)
    await session.flush()
    return task


async def coordination_task(session: AsyncSession, mandate: AgentMandate) -> DurableTask:
    """One root per grant; caller holds the matter and mandate authority locks."""
    task = (await session.execute(select(DurableTask).where(
        DurableTask.mandate_id == mandate.id, DurableTask.parent_task_id.is_(None),
    ))).scalar_one_or_none()
    if task is not None:
        return task
    deadline = None
    if mandate.expires_at:
        deadline = datetime.combine(
            date.fromisoformat(mandate.expires_at) + timedelta(days=1), time.min, tzinfo=UTC,
        )
    task = await create(
        session, owner_user_id=mandate.grantor_user_id, agent_id=mandate.grantee_agent_id,
        matter_id=mandate.matter_id, goal=mandate.goal, max_messages=mandate.max_messages,
        max_hop_depth=mandate.max_hop_depth, expires_at=deadline,
        max_tokens=mandate.max_tokens, max_cost_usd_nanos=mandate.max_cost_usd_nanos,
        max_model_calls=mandate.max_model_calls,
    )
    task.mandate_id = mandate.id
    task.max_model_calls = mandate.max_model_calls  # None retains an unknown legacy count grant.
    # Legacy grants may already have sent messages before task binding existed.
    task.messages_used = mandate.messages_used
    await session.flush()
    return task


async def reserve_message(
    session: AsyncSession, task: DurableTask, mandate: AgentMandate, recipient_agent_id: str,
) -> None:
    chain = await validate_task(session, task.id, lock=True)
    root = chain[0]
    if root.mandate_id not in (None, mandate.id):
        raise TaskStateError("task is bound to a different disclosure permission")
    if root.max_messages > mandate.max_messages:
        raise TaskStateError("task message allowance exceeds the confirmed permission")
    if root.max_hop_depth > mandate.max_hop_depth:
        raise TaskStateError("task delegation allowance exceeds the confirmed permission")
    if root.max_tokens > mandate.max_tokens or root.max_cost_usd_nanos > mandate.max_cost_usd_nanos:
        raise TaskStateError("task model allowance exceeds the confirmed permission")
    if mandate.max_model_calls is not None and (
        root.max_model_calls is None or root.max_model_calls > mandate.max_model_calls
    ):
        raise TaskStateError("task model-call allowance exceeds the confirmed permission")
    if task.recipient_agent_id not in (None, recipient_agent_id):
        raise TaskStateError("message recipient differs from this task branch")
    if recipient_agent_id in {ancestor.recipient_agent_id for ancestor in chain[:-1]}:
        raise TaskLimitError(
            task.id, "delegation would repeat a recipient in its ancestry", dimension="cycle",
            recipient_agent_id=recipient_agent_id,
        )
    existing = (await session.execute(select(DurableTask.id).where(
        DurableTask.mandate_id == mandate.id, DurableTask.parent_task_id.is_(None),
    ))).scalar_one_or_none()
    if existing is not None and existing != root.id:
        raise TaskStateError("disclosure permission belongs to another task tree")
    for ancestor in chain:
        if ancestor.messages_used + 1 > ancestor.max_messages:
            raise TaskLimitError(ancestor.id, "Task message budget exhausted")
    root.mandate_id = mandate.id
    if task.parent_task_id is not None:
        task.recipient_agent_id = recipient_agent_id
    if root.expires_at is None:
        root.expires_at = await database_time(session) + timedelta(
            seconds=get_settings().task_default_lifetime_seconds,
        )
    for ancestor in chain:
        ancestor.messages_used += 1
    await session.flush()


def require_executable(task: DurableTask) -> None:
    if task.budget_wait_id is not None:
        raise TaskStateError("task is waiting for budget; explicit owner resume is required")
    if task.cancel_requested or task.state not in EXECUTABLE:
        raise TaskStateError(task.stop_reason or f"task is {task.state}")


async def _owned_task(
    session: AsyncSession, task_id: str, owner_user_id: str,
) -> DurableTask:
    task = await load_task(session, task_id)
    if task.owner_user_id != owner_user_id:
        raise TaskOwnershipError("task not accessible")
    if task.matter_id:
        await _load_owned(session, task.matter_id, owner_user_id, lock=True)
    task = await load_task(session, task_id, lock=True)
    return task


async def _jobs(session: AsyncSession, task_id: str) -> list[ProcessingJob]:
    from app.models.builder import BuilderGeneration
    from app.models.delegation_runtime import DelegationFollowup
    from app.models.documents import DocumentWork
    from app.models.translation import Translation
    return list((await session.execute(
        select(ProcessingJob).where(or_(
            ProcessingJob.delegation_followup_id.in_(select(DelegationFollowup.id).join(
                AgentMessage, AgentMessage.id == DelegationFollowup.origin_message_id,
            ).where(AgentMessage.task_id == task_id)),
            ProcessingJob.builder_generation_id.in_(select(BuilderGeneration.id).where(
                BuilderGeneration.task_id == task_id,
            )),
            ProcessingJob.message_id.in_(select(AgentMessage.id).where(
                AgentMessage.task_id == task_id,
            )),
            ProcessingJob.conversation_request_id.in_(select(ConversationRequest.id).where(
                ConversationRequest.task_id == task_id,
            )),
            ProcessingJob.translation_id.in_(select(Translation.id).where(
                Translation.task_id == task_id,
            )),
            ProcessingJob.document_work_id.in_(select(DocumentWork.id).where(
                DocumentWork.task_id == task_id,
            )),
        )).order_by(ProcessingJob.id)
        .with_for_update(of=ProcessingJob).execution_options(populate_existing=True)
    )).scalars().all())


async def _stop_effects(session: AsyncSession, task: DurableTask, *, paused: bool) -> None:
    for job in await _jobs(session, task.id):
        if job.state not in ("queued", "running", "paused"):
            continue
        if paused and job.state == "running":
            # The pause, not the work, ended this attempt, and its outputs are
            # fenced out. Counting it would bring a job paused on its last
            # attempt back as unclaimable, to be failed by the next sweep.
            job.attempts = max(job.attempts - 1, 0)
        job.state = "paused" if paused else "cancelled"
        job.lease_token += 1
        job.lease_expires_at = None
        if not paused:
            job.outcome = json.dumps({
                "outcome": "expired" if task.state == "expired" else "cancelled",
                "reason": task.stop_reason,
            })
    events = (await session.execute(
        select(OutboxEvent).where(OutboxEvent.task_id == task.id)
        .with_for_update().execution_options(populate_existing=True)
    )).scalars().all()
    for event in events:
        if event.status in ("pending", "paused"):
            event.status = "paused" if paused else "cancelled"
            event.lease_token += 1
            event.revision += 1
            event.lease_expires_at = None
        elif event.status == "dispatching":
            event.status = "reconciliation_required"
            event.revision += 1
            event.lease_expires_at = None
            event.reconciliation_reason = (
                "task_paused_in_flight" if paused else "task_stopped_in_flight"
            )
    if not paused:
        reviews = (await session.execute(
            select(HumanReview).where(
                HumanReview.task_id == task.id, HumanReview.state == "pending",
            ).with_for_update()
        )).scalars().all()
        for review in reviews:
            review.state = "invalidated"


async def pause(
    session: AsyncSession, *, task_id: str, owner_user_id: str,
) -> DurableTask:
    task = await _owned_task(session, task_id, owner_user_id)
    if task.state == "paused":
        await session.commit()
        return task
    await validate_task(session, task.id, lock=True)
    for child in await descendants(session, task):
        if child.state in STOPPED or child.budget_wait_id is not None:
            continue
        child.paused_from_state = child.state
        child.paused_by_task_id = task.id
        child.state = "paused"
        child.stop_reason = "Paused by the task owner"
        child.state_revision += 1
        child.lease_fencing_token += 1
        child.lease_expires_at = None
        await _stop_effects(session, child, paused=True)
    await session.commit()
    return task


async def cancel(
    session: AsyncSession, *, task_id: str, owner_user_id: str, commit: bool = True,
) -> DurableTask:
    task = await _owned_task(session, task_id, owner_user_id)
    if task.state in TERMINAL:
        if commit:
            await session.commit()
        return task
    for child in await descendants(session, task):
        if child.state in TERMINAL:
            continue
        child.state = "cancelled"
        child.budget_wait_id = None
        child.cancel_requested = True
        child.paused_from_state = None
        child.paused_by_task_id = None
        child.stop_reason = "Cancelled by the task owner"
        child.state_revision += 1
        child.lease_fencing_token += 1
        child.lease_expires_at = None
        await _stop_effects(session, child, paused=False)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return task


async def stop_for_limit(
    session: AsyncSession, error: TaskLimitError, *, commit: bool = True,
) -> bool:
    """Recheck and persist a limit stop after the failed action was rolled back."""
    try:
        task = await load_task(session, error.task_id, lock=True)
    except TaskOwnershipError:
        return False
    now = await database_time(session)
    if error.dimension == "lifetime":
        exceeded = task.expires_at is not None and task.expires_at <= now
    elif error.dimension == "tokens":
        exceeded = task.tokens_used + error.token_cost > task.max_tokens
    elif error.dimension == "cost":
        exceeded = task.cost_accounted_usd_nanos + error.cost_usd_nanos > task.max_cost_usd_nanos
    elif error.dimension == "model_calls":
        from app.services.model_call_limits import task_cap, task_count

        exceeded = await task_count(session, task.id) >= task_cap(task)
    elif error.dimension == "hops":
        exceeded = task.max_hop_depth == 0
    elif error.dimension == "cycle":
        chain = await task_chain(session, task.id, lock=True)
        candidates = chain if error.cycle_include_task else chain[:-1]
        exceeded = (error.recipient_agent_id is not None and error.recipient_agent_id
                    in {ancestor.recipient_agent_id for ancestor in candidates})
    else:
        exceeded = task.messages_used + error.message_cost > task.max_messages
    if not exceeded or task.state in TERMINAL:
        if commit:
            await session.commit()
        return False
    await expire_tree(session, task, error.reason)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return True


async def expire_tree(session: AsyncSession, task: DurableTask, reason: str) -> None:
    """Caller holds ancestry locks; stage a terminal stop without committing."""
    for child in await descendants(session, task):
        if child.state in TERMINAL:
            continue
        child.state = "expired"
        child.budget_wait_id = None
        child.stop_reason = reason
        child.paused_from_state = None
        child.paused_by_task_id = None
        child.state_revision += 1
        child.lease_fencing_token += 1
        child.lease_expires_at = None
        await _stop_effects(session, child, paused=False)
    await session.flush()


async def expire_due_tasks(session: AsyncSession, *, limit: int = 50) -> int:
    ids = (await session.execute(select(DurableTask.id).where(
        DurableTask.state.not_in(TERMINAL), DurableTask.expires_at <= func.clock_timestamp(),
    ).order_by(DurableTask.expires_at, DurableTask.id).limit(limit))).scalars().all()
    await session.commit()
    expired = 0
    for task_id in ids:
        expired += await stop_for_limit(session, TaskLimitError(
            task_id, "Task lifetime exhausted", dimension="lifetime",
        ))
    return expired


async def resume(
    session: AsyncSession, *, task_id: str, owner_user_id: str,
) -> DurableTask:
    from app.services import message_budget

    try:
        return await _resume(session, task_id=task_id, owner_user_id=owner_user_id)
    except message_budget.MessageBudgetUnavailable as exc:
        await message_budget.latch_failure(session, exc)
        raise
    except BaseException:
        await session.rollback()
        raise


async def _resume(
    session: AsyncSession, *, task_id: str, owner_user_id: str,
) -> DurableTask:
    from app.services import task_budget_wait

    task = await _owned_task(session, task_id, owner_user_id)
    budget_wait = task.budget_wait_id is not None
    if (task.cancel_requested or (task.state != "paused" if not budget_wait
                                 else task.state != "waiting_for_user")):
        raise TaskStateError("only a paused or budget-waiting task can resume")
    chain = await task_chain(session, task.id, lock=True)
    for ancestor in chain[:-1]:
        require_executable(ancestor)
    now = await database_time(session)
    for ancestor in chain:
        if ancestor.expires_at is not None and ancestor.expires_at <= now:
            raise TaskLimitError(ancestor.id, "Task lifetime exhausted", dimension="lifetime")
    agent = (await session.execute(
        select(AgentIdentity).where(AgentIdentity.id == task.agent_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if agent is None or agent.owner_user_id != owner_user_id or agent.status != "active":
        raise TaskStateError("task agent is not currently authorised")
    tree = await descendants(session, task)
    wait = await task_budget_wait.validate_wait(session, task, tree) if budget_wait else None
    mandate_ids = {t.mandate_id for t in [*chain, *tree] if t.mandate_id is not None}
    mandates = (await session.execute(
        select(AgentMandate).where(AgentMandate.id.in_(mandate_ids))
        .execution_options(populate_existing=True)
    )).scalars().all()
    historical = (await session.execute(
        select(AgentMandate).join(AgentMessage, AgentMessage.mandate_id == AgentMandate.id)
        .where(AgentMessage.task_id.in_([t.id for t in tree])).distinct()
        .execution_options(populate_existing=True)
    )).scalars().all()
    for mandate in [*mandates, *historical]:
        if (mandate.state != "active" or mandate.needs_reconsent
                or (mandate.expires_at and mandate.expires_at < date.today().isoformat())):
            raise TaskStateError("task requires renewed disclosure permission before resuming")
    scopes = []
    if wait:
        await validate_permissions(session, chain, lock=True)
        scopes = await task_budget_wait.resume_capacity(session, task)
    for child in tree:
        if child.expires_at is not None and child.expires_at <= now:
            await stop_for_limit(session, TaskLimitError(
                child.id, "Task lifetime exhausted", dimension="lifetime",
            ), commit=False)
    resuming = [child for child in tree if (
        child.state == "waiting_for_user" and child.budget_wait_id == wait.id
        if wait else child.state == "paused" and child.budget_wait_id is None
        and child.paused_by_task_id in (None, task.id))]
    if wait:
        deadlines = [row.expires_at for row in chain if row.expires_at is not None]
        await task_budget_wait.record_resume(
            session, wait, task, resuming, scopes, min(deadlines) if deadlines else None,
        )
    for child in resuming:
        child.state = child.paused_from_state or "queued"
        child.budget_wait_id = None
        child.paused_from_state = None
        child.paused_by_task_id = None
        child.stop_reason = None
        child.state_revision += 1
        child.lease_fencing_token += 1
        child.lease_expires_at = None
        for job in await _jobs(session, child.id):
            if job.state == "paused":
                job.state = "queued"
                job.lease_token += 1
                job.dispatched_at = None
                job.dispatch_seq += 1
    resuming_ids = [child.id for child in resuming]
    events = (await session.execute(
        select(OutboxEvent).where(
            OutboxEvent.task_id.in_(resuming_ids), OutboxEvent.status == "paused",
        ).with_for_update().execution_options(populate_existing=True)
    )).scalars().all()
    for event in events:
        event.status = "pending"
        event.revision += 1
        event.lease_token += 1
        event.dispatched_at = None
        event.dispatch_seq += 1
    held = (await session.execute(
        select(AgentInboxReceipt).join(
            AgentMessage, AgentMessage.id == AgentInboxReceipt.message_id,
        )
        .where(AgentMessage.task_id.in_(resuming_ids),
               AgentInboxReceipt.status == "held_for_resume")
        .with_for_update(of=AgentInboxReceipt)
    )).scalars().all()
    for receipt in held:
        receipt.status = "received"
    await session.commit()
    return task
