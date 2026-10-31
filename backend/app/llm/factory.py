"""Provider selection by configuration.

- Production always uses LiteLLM (the mock is refused).
- Development/demo defaults to LiteLLM when model credentials are expected, but
  can be switched to the mock via `llm_provider=mock` for offline/test runs.
The rest of the app calls `get_provider()` and never constructs a provider
directly, so swapping implementations is a one-line config change.
"""
from __future__ import annotations

from functools import lru_cache

from app.core.config import Settings, get_settings
from app.llm.base import ModelProvider


def build_provider(settings: Settings) -> ModelProvider:
    choice = settings.llm_provider.lower()

    if choice == "mock":
        if settings.environment == "production":
            raise RuntimeError("mock LLM provider is not permitted in production")
        from app.llm.mock_provider import MockProvider

        return MockProvider()

    # Default: LiteLLM (model-agnostic; concrete models come from config).
    from app.llm.litellm_provider import LiteLLMProvider

    return LiteLLMProvider(settings)


@lru_cache
def get_provider() -> ModelProvider:
    return build_provider(get_settings())
