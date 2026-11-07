"""Provider-neutral LLM interface.

Nothing here imports a provider SDK. A role (primary/bulk/fallback) is resolved
to a concrete model string by configuration at the edge, so callers express
intent ("this is bulk extraction") rather than a vendor model name.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

from app.core.budget import ResourceBudgetUnavailable

T = TypeVar("T", bound=BaseModel)


class ModelRole(str, Enum):
    """Intent-based routing. Mapped to concrete models in config (D21)."""
    PRIMARY = "primary"    # agent reasoning, explanation, structured output
    BULK = "bulk"          # extraction, summarisation, high-volume tagging
    FALLBACK = "fallback"  # complex structured output when primary struggles


@dataclass(frozen=True)
class ChatMessage:
    role: str  # "system" | "user" | "assistant"
    content: str


@dataclass(frozen=True)
class ModelResult:
    text: str
    model: str                       # the concrete model that answered
    input_tokens: int | None = None
    output_tokens: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    usage_source: str | None = None
    finish_reason: str | None = None


class ModelBudgetUnavailable(ResourceBudgetUnavailable):
    """A reliable count or a current operator-approved rate is unavailable."""


class ModelPrivacyUnavailable(ResourceBudgetUnavailable):
    """The model runtime has an unapproved content-export or shared-cache hook."""


class ModelBudgetBusy(ResourceBudgetUnavailable):
    """In-flight or uncertain calls currently hold the remaining capacity."""

    def __init__(self, reason: str, *, retryable: bool = False):
        super().__init__(reason)
        self.retryable = retryable


@dataclass(frozen=True)
class CompletionPlan:
    model: str
    location: str
    input_tokens: int
    max_output_tokens: int
    count_source: str
    input_rate_usd_nanos: int
    output_rate_usd_nanos: int
    rate_source: str
    rate_expires_at: datetime

    @property
    def reserved_tokens(self) -> int:
        return self.input_tokens + self.max_output_tokens

    @property
    def reserved_cost_usd_nanos(self) -> int:
        return (self.input_tokens * self.input_rate_usd_nanos
                + self.max_output_tokens * self.output_rate_usd_nanos)


@runtime_checkable
class ModelProvider(Protocol):
    """The only surface business logic may depend on."""

    def model_for(self, role: ModelRole) -> str:
        ...

    async def plan_completion(
        self, messages: list[ChatMessage], *, role: ModelRole, max_tokens: int,
    ) -> CompletionPlan:
        """Count the exact input and bind the model, output cap and approved rates."""
        ...

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> ModelResult:
        """Return a free-text completion for the given messages."""
        ...

    async def complete_structured(
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.0,
    ) -> T:
        """Return a validated instance of `schema`. Raises on invalid output."""
        ...
