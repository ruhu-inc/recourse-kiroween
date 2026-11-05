"""Provider-neutral LLM interface.

Nothing here imports a provider SDK. A role (primary/bulk/fallback) is resolved
to a concrete model string by configuration at the edge, so callers express
intent ("this is bulk extraction") rather than a vendor model name.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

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
    input_tokens: int = 0
    output_tokens: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class ModelProvider(Protocol):
    """The only surface business logic may depend on."""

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
