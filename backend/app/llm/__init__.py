"""Model-agnostic LLM access.

Business logic depends only on the `ModelProvider` protocol and the role-based
model selection — never on a provider SDK. Production routes everything through
LiteLLM (so any of 100+ providers is a config string away); tests and offline
development use a deterministic mock. Swap via configuration, not code.
"""
from app.llm.base import ChatMessage, ModelProvider, ModelResult, ModelRole
from app.llm.factory import get_provider

__all__ = ["ChatMessage", "ModelProvider", "ModelResult", "ModelRole", "get_provider"]
