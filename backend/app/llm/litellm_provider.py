"""Production provider: routes every call through LiteLLM.

LiteLLM presents one OpenAI-shaped interface over many providers. The concrete
model for each role comes from Settings (config), so switching Gemini <-> Claude
<-> anything is a config change, never a code change. This module is the only
place LiteLLM is imported.

Best practices applied (verified against current provider guidance, 2026):
- Gemini 3+ ignores and is deprecating temperature/top_p/top_k (future HTTP 400),
  so sampling params are NOT sent to Gemini 3+ models. Sampling guidance belongs
  in the system prompt instead.
- Structured output uses a BOUNDED RETRY to the SAME model with a deterministic
  Pydantic validator as the arbiter. Using a second model to "repair" output is a
  recognised anti-pattern and is not used.
"""
from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.llm.base import ChatMessage, ModelResult, ModelRole

T = TypeVar("T", bound=BaseModel)

# Models that ignore / are deprecating sampling params (Gemini 3+).
# Matched by substring on the configured model string.
_NO_SAMPLING_MARKERS = ("gemini-3", "gemini/gemini-3", "vertex_ai/gemini-3")

_STRUCTURED_RETRY_LIMIT = 2


def _sends_sampling(model: str) -> bool:
    lowered = model.lower()
    return not any(marker in lowered for marker in _NO_SAMPLING_MARKERS)


class LiteLLMProvider:
    def __init__(self, settings: Settings) -> None:
        self._models = {
            ModelRole.PRIMARY: settings.primary_model,
            ModelRole.BULK: settings.bulk_model,
            ModelRole.FALLBACK: settings.fallback_model,
        }
        self._vertex_project = settings.effective_vertex_project
        self._vertex_location = settings.vertex_location
        self._aws_region = settings.aws_region

    def _model_for(self, role: ModelRole) -> str:
        return self._models[role]

    def _routing_kwargs(self, model: str) -> dict[str, Any]:
        """Pin the provider region/project from config (D24): Vertex AI in
        europe-west1, Bedrock in us-east-1. Without this LiteLLM falls back to
        its own default location."""
        if model.startswith("vertex_ai/"):
            kwargs = {"vertex_location": self._vertex_location}
            if self._vertex_project:
                kwargs["vertex_project"] = self._vertex_project
            return kwargs
        if model.startswith("bedrock/"):
            return {"aws_region_name": self._aws_region}
        return {}

    def _base_kwargs(self, model: str, temperature: float) -> dict[str, Any]:
        kwargs: dict[str, Any] = self._routing_kwargs(model)
        # Only send sampling params to models that still honour them.
        if _sends_sampling(model):
            kwargs["temperature"] = temperature
        return kwargs

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> ModelResult:
        import litellm

        model = self._model_for(role)
        kwargs = self._base_kwargs(model, temperature)
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        resp = await litellm.acompletion(
            model=model,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            **kwargs,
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
        kwargs = self._base_kwargs(model, temperature)
        provider_messages = [{"role": m.role, "content": m.content} for m in messages]

        last_error: ValidationError | None = None
        for attempt in range(_STRUCTURED_RETRY_LIMIT + 1):
            resp = await litellm.acompletion(
                model=model,
                messages=provider_messages,
                response_format=schema,
                **kwargs,
            )
            content = resp["choices"][0]["message"]["content"] or ""
            try:
                return schema.model_validate_json(content)
            except ValidationError as exc:
                # Bounded retry against the SAME model, with the deterministic
                # Pydantic validator as the arbiter — not a second "repair" model.
                last_error = exc
                if attempt < _STRUCTURED_RETRY_LIMIT:
                    provider_messages = provider_messages + [
                        {"role": "assistant", "content": content},
                        {
                            "role": "user",
                            "content": (
                                "Your previous response did not match the required schema. "
                                f"Validation errors:\n{exc}\n\nReturn ONLY valid JSON that "
                                "matches the schema exactly."
                            ),
                        },
                    ]
        # Exhausted retries; surface the validation error to the caller.
        raise last_error  # type: ignore[misc]
