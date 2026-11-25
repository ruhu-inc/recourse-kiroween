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

from datetime import UTC, datetime
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.core.telemetry import record_diagnostic
from app.llm.base import (
    ChatMessage,
    CompletionPlan,
    ModelBudgetBusy,
    ModelBudgetUnavailable,
    ModelResult,
    ModelRole,
)
from app.llm.failure import transient_status
from app.llm.privacy import private_options, private_sdk

T = TypeVar("T", bound=BaseModel)

# Models that ignore / are deprecating sampling params (Gemini 3+).
# Matched by substring on the configured model string.
_NO_SAMPLING_MARKERS = ("gemini-3", "gemini/gemini-3", "vertex_ai/gemini-3")

_STRUCTURED_RETRY_LIMIT = 2


def _sends_sampling(model: str) -> bool:
    lowered = model.lower()
    return not any(marker in lowered for marker in _NO_SAMPLING_MARKERS)


def _error_summary(exc: ValidationError) -> str:
    """Field paths and messages only: no echoed input values or private text."""
    return "\n".join(
        f"- {'.'.join(str(p) for p in e['loc']) or 'response'}: {e['msg']}"
        for e in exc.errors(include_input=False, include_url=False, include_context=False)
    )[:2000]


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
        self._aws_role_arn = settings.aws_role_arn
        self._aws_audience = settings.aws_web_identity_audience
        self._budget_rates = settings.model_budget_rates

    async def plan_completion(
        self, messages: list[ChatMessage], *, role: ModelRole, max_tokens: int,
    ) -> CompletionPlan:
        # Use the provider counter directly: acount_tokens silently falls back
        # to estimates and cannot pass this deployment's routing parameters.
        model = self._model_for(role)
        rate = self._budget_rates.get(model)
        if rate is None or rate.valid_until <= datetime.now(UTC):
            raise ModelBudgetUnavailable("current model budget rates are not configured")
        provider, model_id = model.split("/", 1)
        if provider not in ("vertex_ai", "bedrock"):
            raise ModelBudgetUnavailable("provider token counting is not configured for this route")
        location = self._vertex_location if provider == "vertex_ai" else self._aws_region
        if rate.location != location:
            raise ModelBudgetUnavailable("model budget rates do not match the configured region")
        private_sdk()
        from litellm.types.utils import LlmProviders
        from litellm.utils import ProviderConfigManager

        info = ProviderConfigManager.get_provider_model_info(
            model=model, provider=LlmProviders(provider),
        )
        counter = info.get_token_counter() if info is not None else None
        if counter is None or not counter.should_use_token_counting_api(provider):
            raise ModelBudgetUnavailable("provider token counting is unavailable")
        count_messages = [{"role": m.role, "content": m.content} for m in messages]
        count_options: dict[str, Any] = {"messages_format": "openai"}
        if provider == "bedrock":
            # The Bedrock counter expects system blocks separately, even when
            # messages_format is openai. Match the leading system blocks that
            # LiteLLM hoists when preparing the inference request.
            leading = next((i for i, m in enumerate(messages) if m.role != "system"),
                           len(messages))
            if any(m.role == "system" for m in messages[leading:]):
                raise ModelBudgetUnavailable("mid-conversation system counting is unsupported")
            count_options = {"messages_format": "anthropic"}
            system = [{"type": "text", "text": m.content}
                      for m in messages[:leading] if m.content]
            if system:
                count_options["system"] = system
            count_messages = count_messages[leading:]
        count = await counter.count_tokens(
            model_to_use=model_id,
            messages=count_messages,
            contents=None, request_model=model,
            deployment={"litellm_params": {"model": model, **self._routing_kwargs(model)}},
            **count_options,
        )
        allowed_sources = {"gemini"} if provider == "vertex_ai" else {
            "bedrock_api", "bedrock_mantle_api",
        }
        if (count is not None and count.error
                and transient_status(getattr(count, "status_code", None))):
            # The counter reports a throttled or unavailable API in its result
            # rather than raising. Nothing ran: wait and count again.
            raise ModelBudgetBusy(
                "provider token counting is temporarily unavailable", retryable=True)
        if (count is None or count.error or count.tokenizer_type not in allowed_sources
                or count.model_used != model_id or count.total_tokens <= 0
                or count.count_source not in (None, "provider")):
            # Say why, without any message text: the provider's status and a
            # short error, and which check failed.
            record_diagnostic(
                "model_token_count_unavailable", model=model, location=location,
                missing=count is None,
                error=bool(count and count.error),
                status_code=getattr(count, "status_code", None),
                error_message=str(getattr(count, "error_message", "") or "")[:300],
                tokenizer_type=getattr(count, "tokenizer_type", None),
                model_used=getattr(count, "model_used", None),
                total_tokens=getattr(count, "total_tokens", None),
                count_source=getattr(count, "count_source", None),
            )
            raise ModelBudgetUnavailable("an exact provider token count is unavailable")
        return CompletionPlan(
            model=model, location=location, input_tokens=count.total_tokens,
            max_output_tokens=max_tokens,
            count_source=count.tokenizer_type,
            input_rate_usd_nanos=rate.input_usd_nanos_per_token,
            output_rate_usd_nanos=rate.output_usd_nanos_per_token,
            rate_source=rate.source, rate_expires_at=rate.valid_until,
        )

    def _model_for(self, role: ModelRole) -> str:
        return self._models[role]

    def model_for(self, role: ModelRole) -> str:
        return self._model_for(role)

    def _routing_kwargs(self, model: str) -> dict[str, Any]:
        """Pin provider routing to config, including the local Gemini EU route.
        Deployment checks retain europe-west1 for Vertex and eu-north-1 for
        Bedrock. Without explicit routing LiteLLM uses its own defaults."""
        if model.startswith("vertex_ai/"):
            kwargs = {"vertex_location": self._vertex_location}
            if self._vertex_project:
                kwargs["vertex_project"] = self._vertex_project
            return kwargs
        if model.startswith("bedrock/"):
            kwargs = {"aws_region_name": self._aws_region}
            if self._aws_role_arn:
                # Federation (D39): LiteLLM fetches the Cloud Run identity token
                # for this audience from the metadata server and assumes the role.
                kwargs.update(
                    aws_role_name=self._aws_role_arn,
                    aws_web_identity_token=f"oidc/google/{self._aws_audience}",
                    aws_session_name="recourse-bedrock",
                )
            return kwargs
        return {}

    def _base_kwargs(self, model: str, temperature: float) -> dict[str, Any]:
        kwargs: dict[str, Any] = {**self._routing_kwargs(model), **private_options()}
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
        litellm = private_sdk()

        model = self._model_for(role)
        kwargs = self._base_kwargs(model, temperature)
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        resp = await litellm.acompletion(
            model=model,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            num_retries=0,
            **kwargs,
        )
        choice = resp["choices"][0]["message"]["content"]
        usage = resp.get("usage", {}) or {}
        return ModelResult(
            text=choice or "",
            model=model,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            raw=dict(resp),
            usage_source="provider_response" if usage else None,
            finish_reason=resp["choices"][0].get("finish_reason"),
        )

    async def complete_structured(
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.0,
    ) -> T:
        model = self._model_for(role)
        kwargs = self._base_kwargs(model, temperature)
        provider_messages = [{"role": m.role, "content": m.content} for m in messages]

        last_error: ValidationError | None = None
        for attempt in range(_STRUCTURED_RETRY_LIMIT + 1):
            litellm = private_sdk()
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
                                f"Validation errors:\n{_error_summary(exc)}\n\n"
                                "Return ONLY valid JSON that matches the schema exactly."
                            ),
                        },
                    ]
        # Exhausted retries; surface the validation error to the caller.
        raise last_error  # type: ignore[misc]
