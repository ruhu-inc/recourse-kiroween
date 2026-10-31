"""Deterministic provider for tests and offline development.

No network, no SDK, fully reproducible. It produces plausible, schema-valid
output so the whole pipeline is testable without credentials. It is NEVER used
in production (the factory refuses to select it there).
"""
from __future__ import annotations

import hashlib
from typing import TypeVar

from pydantic import BaseModel

from app.llm.base import ChatMessage, ModelResult, ModelRole

T = TypeVar("T", bound=BaseModel)


class MockProvider:
    """Canned, deterministic responses keyed off the last user message."""

    def __init__(self, scripted: dict[str, str] | None = None) -> None:
        # Optional exact-match script: last user message -> reply text.
        self._scripted = scripted or {}

    def _last_user(self, messages: list[ChatMessage]) -> str:
        for m in reversed(messages):
            if m.role == "user":
                return m.content
        return ""

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> ModelResult:
        prompt = self._last_user(messages)
        if prompt in self._scripted:
            text = self._scripted[prompt]
        else:
            digest = hashlib.sha256(prompt.encode()).hexdigest()[:8]
            text = f"[mock:{role.value}] acknowledged ({digest})"
        return ModelResult(text=text, model=f"mock/{role.value}")

    async def complete_structured(
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.0,
    ) -> T:
        # Build a minimal schema-valid instance deterministically. Tests that need
        # specific shapes pass a scripted JSON string via the 'user' message.
        prompt = self._last_user(messages)
        if prompt in self._scripted:
            return schema.model_validate_json(self._scripted[prompt])
        # Fall back to constructing defaults where the schema allows it.
        return schema()  # type: ignore[call-arg]
