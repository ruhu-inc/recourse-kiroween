"""Count actual admission receipts, including uncertain and no-execution attempts.

Counts are derived from the ledger, never refunded or invented by a migration.
The caller holds task ancestry and, for daily checks, all applicable quota locks.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.llm.base import ModelBudgetUnavailable
from app.models.durable import DurableTask, ModelAllowance, ModelCall, ModelCallAllowance
from app.services.budget_policy import EffectiveLimit
from app.services.task_service import TaskLimitError


def task_cap(task: DurableTask) -> int:
    return (
        task.max_model_calls
        if task.max_model_calls is not None
        else get_settings().task_default_max_model_calls
    )


async def task_count(session: AsyncSession, task_id: str) -> int:
    descendants = select(DurableTask.id).where(DurableTask.id == task_id).cte(recursive=True)
    descendants = descendants.union(
        select(DurableTask.id).join(
            descendants,
            DurableTask.parent_task_id == descendants.c.id,
        )
    )
    value = await session.scalar(
        select(func.count())
        .select_from(ModelCall)
        .where(
            ModelCall.task_id.in_(select(descendants.c.id)),
        )
    )
    return int(value or 0)


async def check_tasks(session: AsyncSession, chain: list[DurableTask]) -> None:
    for task in chain:
        if await task_count(session, task.id) >= task_cap(task):
            raise TaskLimitError(
                task.id, "Task model-call budget exhausted", dimension="model_calls"
            )


async def daily_counts(session: AsyncSession, ids: list[str]) -> dict[str, int]:
    rows = (
        await session.execute(
            select(
                ModelCallAllowance.allowance_id,
                func.count(),
            )
            .where(ModelCallAllowance.allowance_id.in_(ids))
            .group_by(
                ModelCallAllowance.allowance_id,
            )
        )
    ).all()
    return {key: int(value) for key, value in rows}


async def check_daily(
    session: AsyncSession,
    rows: list[ModelAllowance],
    now: datetime,
    owner_limits: dict[str, EffectiveLimit],
) -> None:
    counts = await daily_counts(session, [row.id for row in rows])
    for row in rows:
        owner = owner_limits.get(row.scope_key)
        ceiling = row.max_model_calls
        if ceiling is None:
            raise ModelBudgetUnavailable("daily model-call ceiling is not bound")
        if owner is not None and owner.max_model_calls is not None:
            ceiling = min(ceiling, owner.max_model_calls)
        if counts.get(row.id, 0) >= ceiling:
            from app.services.model_allowance import exhausted

            raise exhausted(now)
