"""Shared platform model quotas, frozen to the original UTC admission day.

Task/mandate limits remain independent. Lock scopes in a stable order and never
hold allowance locks while calling a provider. Historical allocations are not
guessed from an agent's current owner.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.llm.base import ModelBudgetBusy, ModelBudgetUnavailable
from app.models.conversation import ConversationRequest
from app.models.durable import (
    DurableTask,
    ModelAllowance,
    ModelCall,
    ModelCallAllowance,
    ProcessingJob,
)
from app.models.identity import AgentIdentity, Organisation
from app.models.network import AgentMessage
from app.services import budget_policy
from app.services.task_service import database_time


class AllowanceBindingError(ModelBudgetUnavailable):
    """An allocation is missing or differs from the reservation's snapshot."""


@dataclass(frozen=True)
class ScopeLimit:
    key: str
    tokens: int
    cost_usd_nanos: int
    calls: int | None = None


async def _scope_limits(
    session: AsyncSession, root: DurableTask, job_id: str,
) -> list[ScopeLimit]:
    settings = get_settings()
    job = await session.get(ProcessingJob, job_id)
    if job is not None and job.kind in ("personal_conversation", "translation",
                                        "document_work"):
        from app.models.documents import DocumentWork
        from app.models.translation import Translation

        request: Translation | ConversationRequest | DocumentWork | None
        if job.kind == "translation":
            request = (await session.get(Translation, job.translation_id)
                       if job.translation_id else None)
        elif job.kind == "document_work":
            request = (await session.get(DocumentWork, job.document_work_id)
                       if job.document_work_id else None)
        else:
            request = (await session.get(ConversationRequest, job.conversation_request_id)
                       if job.conversation_request_id else None)
        if (request is None or request.task_id != root.id
                or request.owner_user_id != root.owner_user_id):
            raise ModelBudgetUnavailable("private model execution has no accountable owner")
        return [
            ScopeLimit("platform", settings.model_platform_daily_max_tokens,
                       settings.model_platform_daily_max_cost_usd_nanos,
                       settings.model_platform_daily_max_calls),
            ScopeLimit(f"user:{root.owner_user_id}", settings.model_user_daily_max_tokens,
                       settings.model_user_daily_max_cost_usd_nanos,
                       settings.model_user_daily_max_calls),
        ]
    message = (await session.get(AgentMessage, job.message_id)
               if job is not None and job.message_id else None)
    recipient = None
    if job is not None and job.kind == "professional_builder":
        from app.models.builder import AgentBuilderDraft, BuilderGeneration
        from app.models.professional import LawyerProfile
        generation = await session.get(BuilderGeneration, job.builder_generation_id)
        draft = await session.get(AgentBuilderDraft, generation.draft_id) if generation else None
        profile = await session.get(LawyerProfile, draft.profile_id) if draft else None
        recipient = await session.get(AgentIdentity, profile.agent_id) if profile else None
    if message is not None:
        recipient = (await session.execute(select(AgentIdentity).where(
            AgentIdentity.id == message.recipient_agent_id,
        ).with_for_update(read=True).execution_options(populate_existing=True))).scalar_one_or_none()
    if (recipient is None or recipient.agent_type not in ("lawyer", "firm")
            or recipient.status != "active"
            or bool(recipient.owner_user_id) == bool(recipient.owner_org_id)):
        raise ModelBudgetUnavailable("professional model execution has no active accountable owner")
    scopes = {
        "platform": ScopeLimit("platform", settings.model_platform_daily_max_tokens,
                               settings.model_platform_daily_max_cost_usd_nanos,
                               settings.model_platform_daily_max_calls),
    }

    def user_scope(user_id: str) -> None:
        key = f"user:{user_id}"
        scopes[key] = ScopeLimit(key, settings.model_user_daily_max_tokens,
                                 settings.model_user_daily_max_cost_usd_nanos,
                                 settings.model_user_daily_max_calls)

    user_scope(root.owner_user_id)
    if recipient.owner_user_id:
        user_scope(recipient.owner_user_id)
    elif recipient.owner_org_id:
        organisation = (await session.execute(select(Organisation).where(
            Organisation.id == recipient.owner_org_id,
        ).with_for_update(read=True).execution_options(populate_existing=True))).scalar_one_or_none()
        if organisation is None or organisation.status != "active":
            raise ModelBudgetUnavailable("professional organisation is not active")
        key = f"organisation:{organisation.id}"
        scopes[key] = ScopeLimit(key, settings.model_organisation_daily_max_tokens,
                                 settings.model_organisation_daily_max_cost_usd_nanos,
                                 settings.model_organisation_daily_max_calls)
    return [scopes[key] for key in sorted(scopes)]


async def lock_current(
    session: AsyncSession, root: DurableTask, job_id: str,
) -> tuple[list[ModelAllowance], datetime]:
    """Caller already holds task/job authority; quota caps only narrow today."""
    period = (await database_time(session)).astimezone(UTC).date()
    rows = []
    scopes = await _scope_limits(session, root, job_id)
    await budget_policy.lock_scopes(session, [scope.key for scope in scopes], shared=True)
    for scope in scopes:
        await session.execute(insert(ModelAllowance).values(
            scope_key=scope.key, period_start=period, max_tokens=scope.tokens,
            max_cost_usd_nanos=scope.cost_usd_nanos,
            max_model_calls=scope.calls,
        ).on_conflict_do_nothing(index_elements=["scope_key", "period_start"]))
        row = (await session.execute(select(ModelAllowance).where(
            ModelAllowance.scope_key == scope.key, ModelAllowance.period_start == period,
        ).with_for_update().execution_options(populate_existing=True))).scalar_one()
        row.max_tokens = min(row.max_tokens, scope.tokens)
        row.max_cost_usd_nanos = min(row.max_cost_usd_nanos, scope.cost_usd_nanos)
        if scope.calls is not None:
            row.max_model_calls = min(row.max_model_calls, scope.calls) \
                if row.max_model_calls is not None else scope.calls
        rows.append(row)
    now = (await database_time(session)).astimezone(UTC)
    if now.date() != period:
        raise ModelBudgetBusy(
            "model allowance admission crossed a UTC day; retry is needed", retryable=True,
        )
    return rows, now


async def _identity_key(session: AsyncSession, agent_id: str | None) -> str | None:
    """Owner scope key of an agent, read without locks."""
    agent = await session.get(AgentIdentity, agent_id) if agent_id else None
    if agent is None:
        return None
    if agent.owner_user_id:
        return f"user:{agent.owner_user_id}"
    return f"organisation:{agent.owner_org_id}" if agent.owner_org_id else None


async def _call_scope_keys(session: AsyncSession, call: ModelCall) -> set[str]:
    """Owner scopes (never the shared platform scope) one open call is accountable to.

    Bound allowance links are authoritative. A legacy or unlinked call is attributed
    the same way admission derives scopes: the task owner and the owner of the
    professional agent that served the job.
    """
    keys = set((await session.execute(select(ModelAllowance.scope_key).join(
        ModelCallAllowance, ModelCallAllowance.allowance_id == ModelAllowance.id,
    ).where(ModelCallAllowance.call_id == call.id))).scalars())
    task = await session.get(DurableTask, call.task_id)
    if task is not None:
        keys.add(f"user:{task.owner_user_id}")
        keys.add(await _identity_key(session, task.recipient_agent_id) or "")
    job = await session.get(ProcessingJob, call.job_id)
    message = (await session.get(AgentMessage, job.message_id)
               if job is not None and job.message_id else None)
    if message is not None:
        keys.add(await _identity_key(session, message.recipient_agent_id) or "")
    elif job is not None and job.builder_generation_id:
        from app.models.builder import AgentBuilderDraft, BuilderGeneration
        from app.models.professional import LawyerProfile
        generation = await session.get(BuilderGeneration, job.builder_generation_id)
        draft = await session.get(AgentBuilderDraft, generation.draft_id) if generation else None
        profile = await session.get(LawyerProfile, draft.profile_id) if draft else None
        keys.add(await _identity_key(session, profile.agent_id if profile else None) or "")
    keys.discard("")
    keys.discard("platform")
    return keys


@dataclass(frozen=True)
class LegacyGap:
    """Open accounting records that matter to one admission.

    `blocked_task_id` is set when a record in this task's own chain is unresolved;
    only that chain fails closed. `extra` is the reserved usage of unlinked calls
    (no allowance rows) accountable to the scopes being admitted, per scope key.
    """
    blocked_task_id: str | None = None
    extra: dict[str, tuple[int, int]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return self.blocked_task_id is not None


async def _root_id(session: AsyncSession, task_id: str) -> str:
    seen: set[str] = set()
    while task_id not in seen:
        seen.add(task_id)
        parent = await session.scalar(select(DurableTask.parent_task_id).where(
            DurableTask.id == task_id))
        if parent is None:
            break
        task_id = parent
    return task_id


async def legacy_gap(
    session: AsyncSession, now: datetime, scope_keys: set[str], *, root_task_id: str,
) -> LegacyGap:
    """Unbound, uncertain or disputed usage that affects admitting this task chain.
    - A call whose allowance links are intact (`bound`, `disputed`) already holds
      its reservation on the allowance rows, so caps stay exact and it blocks
      nobody else. If it belongs to this task's own chain, that chain stays blocked.
    - A truly unlinked call (`unassigned`) is on no allowance row. It blocks only
      its own root task chain, and its reserved tokens/cost are added to the used
      totals of the owner scopes it is accountable to (as `unadmitted_today` does
      for messages), so other users' admission stays exact without being refused.
    The shared platform scope is not matched: such a call is already booked there
    or is legacy history older than the daily window. The scan reads the small
    partial index on non-bound calls.
    """
    start = datetime.combine(now.astimezone(UTC).date(), time.min, tzinfo=UTC)
    owners = {key for key in scope_keys if key != "platform"}
    calls = (await session.execute(select(ModelCall).where(
        ModelCall.allowance_status != "bound",
        or_(ModelCall.created_at >= start,
            ModelCall.state.in_(("reserved", "uncertain", "usage_disputed"))),
    ).order_by(ModelCall.id))).scalars().all()
    extra: dict[str, tuple[int, int]] = {}
    for call in calls:
        if await _root_id(session, call.task_id) == root_task_id:
            return LegacyGap(blocked_task_id=root_task_id)
        if call.allowance_status != "unassigned":
            continue  # linked: reservation already held on the allowance rows
        for key in await _call_scope_keys(session, call) & owners:
            tokens, cost = extra.get(key, (0, 0))
            extra[key] = (tokens + call.reserved_tokens, cost + call.reserved_cost_usd_nanos)
    return LegacyGap(extra=extra)


def exhausted(now: datetime) -> ModelBudgetUnavailable:
    end = datetime.combine(now.astimezone(UTC).date() + timedelta(days=1), time.min, tzinfo=UTC)
    return ModelBudgetUnavailable(
        f"Shared daily model allowance reached; try again after {end:%Y-%m-%d %H:%M} UTC",
    )


def preflight_error(
    rows: list[ModelAllowance], now: datetime,
    *, owner_limits: dict[str, budget_policy.EffectiveLimit] | None = None,
    extra: dict[str, tuple[int, int]] | None = None,
) -> ModelBudgetUnavailable | ModelBudgetBusy | None:
    for row in rows:
        unlinked = (extra or {}).get(row.scope_key, (0, 0))[0]
        limit = owner_limits.get(row.scope_key) if owner_limits else None
        max_tokens = min(row.max_tokens, limit.max_tokens) if limit else row.max_tokens
        if row.tokens_used + unlinked >= max_tokens:
            return exhausted(now)
        if row.tokens_used + unlinked + row.tokens_reserved >= max_tokens:
            return ModelBudgetBusy("shared model capacity is reserved by outstanding calls")
    return None


def narrow_output(
    rows: list[ModelAllowance], now: datetime, *, input_tokens: int, input_cost: int,
    output_rate: int, output_cap: int,
    owner_limits: dict[str, budget_policy.EffectiveLimit] | None = None,
    extra: dict[str, tuple[int, int]] | None = None,
) -> int:
    for row in rows:
        unlinked_tokens, unlinked_cost = (extra or {}).get(row.scope_key, (0, 0))
        limit = owner_limits.get(row.scope_key) if owner_limits else None
        max_tokens = min(row.max_tokens, limit.max_tokens) if limit else row.max_tokens
        max_cost = (min(row.max_cost_usd_nanos, limit.max_cost_usd_nanos)
                    if limit else row.max_cost_usd_nanos)
        used = row.tokens_used + unlinked_tokens
        accounted = row.cost_accounted_usd_nanos + unlinked_cost
        if (used + input_tokens + 1 > max_tokens
                or accounted + input_cost + output_rate > max_cost):
            raise exhausted(now)
        tokens_left = max_tokens - used - row.tokens_reserved - input_tokens
        cost_left = (max_cost - accounted - row.cost_reserved_usd_nanos - input_cost)
        output_cap = min(output_cap, tokens_left)
        if cost_left < 0:
            output_cap = 0
        elif output_rate:
            output_cap = min(output_cap, cost_left // output_rate)
    if output_cap < 1:
        raise ModelBudgetBusy("shared model capacity is reserved by outstanding calls")
    return output_cap


def scope_hash(rows: list[ModelAllowance]) -> str:
    scopes = sorted((row.scope_key, row.period_start.isoformat()) for row in rows)
    return hashlib.sha256(json.dumps(scopes).encode()).hexdigest()


async def lock_original(session: AsyncSession, receipt: ModelCall) -> list[ModelAllowance]:
    if receipt.allowance_status == "unassigned":
        if receipt.allowance_scope_hash is not None:
            # A failed binding check is not a legacy receipt. A retry must not
            # settle its task while silently skipping the original allowances.
            raise AllowanceBindingError("model usage allocation needs reconciliation")
        # Older receipts can still settle their known task usage. They block
        # fresh generation while any current-day/uncertain usage is unallocated.
        return []
    rows = list((await session.execute(select(ModelAllowance).join(
        ModelCallAllowance, ModelCallAllowance.allowance_id == ModelAllowance.id,
    ).where(ModelCallAllowance.call_id == receipt.id)
        .order_by(ModelAllowance.scope_key, ModelAllowance.period_start)
        .with_for_update(of=ModelAllowance).execution_options(populate_existing=True))).scalars().all())
    if (receipt.allowance_status not in ("bound", "disputed") or not rows
            or scope_hash(rows) != receipt.allowance_scope_hash):
        raise AllowanceBindingError("model usage allocation needs reconciliation")
    return rows
