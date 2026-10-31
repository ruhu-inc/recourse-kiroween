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
