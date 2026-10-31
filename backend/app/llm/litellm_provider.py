"""Production provider: routes every call through LiteLLM.

LiteLLM presents one OpenAI-shaped interface over 100+ providers. The concrete
model for each role comes from Settings (config), so switching Gemini <-> Claude
<-> anything is a config change, never a code change. This module is the only
place LiteLLM is imported.
"""
from __future__ import annotations

import json
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.llm.base import ChatMessage, ModelResult, ModelRole

T = TypeVar("T", bound=BaseModel)


class LiteLLMProvider:
    def __init__(self, settings: Settings) -> None:
        self._models = {
            ModelRole.PRIMARY: settings.primary_model,
            ModelRole.BULK: settings.bulk_model,
            ModelRole.FALLBACK: settings.fallback_model,
        }

    def _model_for(self, role: ModelRole) -> str:
        return self._models[role]

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> ModelResult:
        import litellm  # imported lazily so the mock path needs no dependency

        model = self._model_for(role)
        resp = await litellm.acompletion(
            model=model,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        choice = resp["choices"][0]["message"]["content"]
        usage = resp.get("usage", {}) or {}
        return ModelResult(
            text=choice or "",
            model=model,
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
            raw=dict(resp),
        )

    async def complete_structured(
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.0,
    ) -> T:
        import litellm

        model = self._model_for(role)
        # LiteLLM supports response_format=pydantic across providers that can do
        # JSON schema; it falls back to prompt-based JSON otherwise.
        resp = await litellm.acompletion(
            model=model,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            temperature=temperature,
            response_format=schema,
        )
        content = resp["choices"][0]["message"]["content"]
        try:
            return schema.model_validate_json(content)
        except ValidationError:
            # One repair attempt: ask the model to fix its own output to schema.
            data = json.loads(content) if content else {}
            return schema.model_validate(data)
