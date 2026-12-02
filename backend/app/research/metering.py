"""Which research stage made each model call (research-quality Requirement 8.1).

The task-bound provider numbers its calls (`call_key`) per lease. A `StageMeter`
hands each stage a provider that notes the numbers its calls used, so the run's
model-call receipts can be summed per stage: counts, tokens and cost only.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from app.llm.base import ChatMessage, CompletionPlan, ModelProvider, ModelResult, ModelRole

T = TypeVar("T", bound=BaseModel)


class _Sequenced(Protocol):
    @property
    def next_call_sequence(self) -> int: ...


class StageMeter:
    def __init__(self, provider: ModelProvider) -> None:
        self._provider = provider
        self.stage_by_call_key: dict[str, str] = {}

    def _position(self) -> int | None:
        seq = getattr(self._provider, "next_call_sequence", None)
        return seq if isinstance(seq, int) else None

    def note(self, stage: str, start: int | None) -> None:
        end = self._position()
        if start is None or end is None:
            return
        for key in range(start, end):
            self.stage_by_call_key.setdefault(str(key), stage)

    def for_stage(self, stage: str) -> _StageProvider:
        return _StageProvider(self, stage)

    @property
    def provider(self) -> ModelProvider:
        return self._provider

    def summary(self, receipts: Iterable[Any]) -> dict[str, dict[str, int]]:
        """Calls, tokens and cost per stage. Receipts from an earlier lease of the job
        can't be placed and count as `earlier_lease`."""
        out: dict[str, dict[str, int]] = {}
        for r in receipts:
            stage = self.stage_by_call_key.get(str(r.call_key), "earlier_lease")
            row = out.setdefault(stage, {"calls": 0, "tokens": 0, "cost_usd_nanos": 0})
            row["calls"] += 1
            row["tokens"] += int(r.accounted_tokens or 0)
            row["cost_usd_nanos"] += int(r.accounted_cost_usd_nanos or 0)
        return out


class _StageProvider:
    """Delegates to the run's provider and notes which call numbers it used."""

    def __init__(self, meter: StageMeter, stage: str) -> None:
        self._meter = meter
        self._stage = stage

    def model_for(self, role: ModelRole) -> str:
        return self._meter.provider.model_for(role)

    async def plan_completion(
        self, messages: list[ChatMessage], *, role: ModelRole, max_tokens: int,
    ) -> CompletionPlan:
        return await self._meter.provider.plan_completion(
            messages, role=role, max_tokens=max_tokens)

    async def complete(
        self, messages: list[ChatMessage], *, role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.2, max_tokens: int | None = None,
    ) -> ModelResult:
        start = self._meter._position()
        try:
            return await self._meter.provider.complete(
                messages, role=role, temperature=temperature, max_tokens=max_tokens)
        finally:
            self._meter.note(self._stage, start)

    async def complete_structured(
        self, messages: list[ChatMessage], schema: type[T], *,
        role: ModelRole = ModelRole.PRIMARY, temperature: float = 0.0,
    ) -> T:
        start = self._meter._position()
        try:
            return await self._meter.provider.complete_structured(
                messages, schema, role=role, temperature=temperature)
        finally:
            self._meter.note(self._stage, start)
