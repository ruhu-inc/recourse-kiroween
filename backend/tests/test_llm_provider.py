"""Model-agnostic LLM layer (D21). Uses the deterministic mock — no network.

Verifies the abstraction boundary, role routing, and the fail-closed production
rule, plus the personal agent reasoning through the provider.
"""
import pytest

from app.core.config import Settings
from app.llm.base import ChatMessage, ModelProvider, ModelRole
from app.llm.factory import build_provider
from app.llm.mock_provider import MockProvider
from app.services.personal_agent import explain


def test_factory_selects_mock_in_dev():
    settings = Settings(environment="development", llm_provider="mock")
    provider = build_provider(settings)
    assert isinstance(provider, MockProvider)
    assert isinstance(provider, ModelProvider)  # satisfies the protocol


def test_factory_refuses_mock_in_production():
    settings = Settings(environment="production", llm_provider="mock")
    with pytest.raises(RuntimeError, match="not permitted in production"):
        build_provider(settings)


def test_factory_defaults_to_litellm():
    settings = Settings(environment="development", llm_provider="litellm")
    provider = build_provider(settings)
    # It satisfies the protocol without importing litellm at construction.
    assert isinstance(provider, ModelProvider)


async def test_mock_completion_is_deterministic():
    provider = MockProvider()
    msgs = [ChatMessage(role="user", content="hello")]
    r1 = await provider.complete(msgs, role=ModelRole.BULK)
    r2 = await provider.complete(msgs, role=ModelRole.BULK)
    assert r1.text == r2.text
    assert r1.model == "mock/bulk"


async def test_personal_agent_explains_without_fabricating_authority():
    # Scripted mock reply simulates a model response.
    narrative = "My landlord kept my deposit after I moved out."
    provider = MockProvider(scripted={
        narrative + "\n\nGive it": "ignored",  # not matched; exercises default path
    })
    reply = await explain(provider, narrative=narrative, has_sources=False)
    assert reply.text  # produced something
    assert reply.is_legal_authority is False  # no sources => not authority
    assert reply.model.startswith("mock/")


def test_litellm_withholds_sampling_for_gemini3():
    """Best practice: Gemini 3+ ignores/deprecates temperature; do not send it."""
    from app.llm.litellm_provider import _sends_sampling
    assert _sends_sampling("vertex_ai/gemini-3.8-flash") is False
    assert _sends_sampling("gemini/gemini-3.5-flash") is False
    # Non-Gemini-3 models still accept sampling params.
    assert _sends_sampling("bedrock/anthropic.claude-haiku-5-5") is True
    assert _sends_sampling("gpt-4o") is True


async def test_litellm_provider_sampling_kwargs(monkeypatch):
    """Verify sampling kwargs are built per-model without any network call."""
    from app.core.config import Settings
    from app.llm.base import ModelRole
    from app.llm.litellm_provider import LiteLLMProvider

    settings = Settings(
        primary_model="vertex_ai/gemini-3.8-flash",
        bulk_model="bedrock/anthropic.claude-haiku-5-5",
        fallback_model="bedrock/anthropic.claude-sonnet-5-5",
    )
    provider = LiteLLMProvider(settings)
    # Gemini 3 primary -> no temperature.
    assert "temperature" not in provider._base_kwargs(
        provider._model_for(ModelRole.PRIMARY), 0.2
    )
    # Claude bulk -> temperature included.
    assert provider._base_kwargs(
        provider._model_for(ModelRole.BULK), 0.2
    )["temperature"] == 0.2


def test_litellm_routes_to_configured_regions():
    """D24: Vertex AI calls carry europe-west1 and the project; Bedrock carries
    us-east-1. This checks the request routing only, not live model access."""
    from app.core.config import Settings
    from app.llm.base import ModelRole
    from app.llm.litellm_provider import LiteLLMProvider

    provider = LiteLLMProvider(Settings(gcp_project_id="proj-1"))
    primary = provider._base_kwargs(provider._model_for(ModelRole.PRIMARY), 0.2)
    assert primary["vertex_location"] == "europe-west1"
    assert primary["vertex_project"] == "proj-1"
    bulk = provider._base_kwargs(provider._model_for(ModelRole.BULK), 0.2)
    assert bulk["aws_region_name"] == "us-east-1"
    assert "vertex_location" not in bulk
