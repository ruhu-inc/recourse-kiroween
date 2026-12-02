"""Model calls whose results a resumed run reuses (research-quality Requirement 6.4).

The draft, each repair round and each document read window are stored in
`research_model_outputs`, keyed by the hash of the model, role and exact messages.
A run that resumes after a wait, or is retried after losing its lease, sends the
same prompt for the same evidence and gets the stored result back without a new
model call. A changed prompt, from
new evidence, facts or documents, never matches, so nothing stale is reused.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.legal.assessment.hashing import canonical_hash
from app.llm.base import ChatMessage, CompletionPlan, ModelProvider, ModelResult, ModelRole
from app.models.research import ResearchModelOutput, ResearchPlan

T = TypeVar("T", bound=BaseModel)
Kind = Literal["draft", "repair", "window"]


def input_hash(provider: ModelProvider, messages: list[ChatMessage], role: ModelRole) -> str:
    return canonical_hash({
        "model": provider.model_for(role), "role": role.value,
        "messages": [{"role": m.role, "content": m.content} for m in messages],
    })


async def stored(
    session: AsyncSession, *, plan: ResearchPlan, kind: Kind, key: str, schema: type[T],
) -> T | None:
    row = (await session.execute(select(ResearchModelOutput).where(
        ResearchModelOutput.plan_id == plan.id, ResearchModelOutput.kind == kind,
        ResearchModelOutput.input_hash == key))).scalar_one_or_none()
    if row is None:
        return None
    try:
        return schema.model_validate(row.output)
    except ValidationError:
        return None  # a schema change since it was stored: call again


async def store(
    session: AsyncSession, *, plan: ResearchPlan, kind: Kind, key: str, result: BaseModel,
) -> None:
    await session.execute(insert(ResearchModelOutput).values(
        plan_id=plan.id, run_number=plan.run_number, kind=kind, input_hash=key,
        output=result.model_dump(mode="json"),
    ).on_conflict_do_nothing(constraint="uq_research_model_output"))


class StoredProvider:
    """A provider for one kind of call that answers from the store when it can.

    `fence` commits while the job lease is held. It runs before a model call, so the
    call never waits on rows this run's session holds, and after the result is
    stored, so the result survives the run."""

    def __init__(self, session: AsyncSession, provider: ModelProvider, *, plan: ResearchPlan,
                 kind: Kind, fence: Callable[[], Awaitable[None]]) -> None:
        self._session = session
        self._provider = provider
        self._plan = plan
        self._kind: Kind = kind
        self._fence = fence
        self.reused = False

    def model_for(self, role: ModelRole) -> str:
        return self._provider.model_for(role)

    async def plan_completion(
        self, messages: list[ChatMessage], *, role: ModelRole, max_tokens: int,
    ) -> CompletionPlan:
        return await self._provider.plan_completion(messages, role=role, max_tokens=max_tokens)

    async def complete(
        self, messages: list[ChatMessage], *, role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.2, max_tokens: int | None = None,
    ) -> ModelResult:
        """Free-text calls aren't stored; only structured results are reused."""
        return await self._provider.complete(
            messages, role=role, temperature=temperature, max_tokens=max_tokens)

    async def complete_structured(
        self, messages: list[ChatMessage], schema: type[T], *,
        role: ModelRole = ModelRole.PRIMARY, temperature: float = 0.0,
    ) -> T:
        key = input_hash(self._provider, messages, role)
        found = await stored(self._session, plan=self._plan, kind=self._kind, key=key,
                             schema=schema)
        if found is not None:
            self.reused = True
            return found
        await self._fence()
        result = await self._provider.complete_structured(
            messages, schema, role=role, temperature=temperature)
        await store(self._session, plan=self._plan, kind=self._kind, key=key, result=result)
        await self._fence()
        return result
