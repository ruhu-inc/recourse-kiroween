"""Model-agnostic LLM layer (D21). Uses the deterministic mock — no network.

Verifies the abstraction boundary, role routing, and the fail-closed production
rule, plus the personal agent reasoning through the provider.
"""
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.llm.base import ChatMessage, ModelBudgetUnavailable, ModelProvider, ModelRole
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
    """D24/D37: Vertex AI calls carry europe-west1 and the project; Bedrock carries
    eu-north-1. This checks the request routing only, not live model access."""
    from app.core.config import Settings
    from app.llm.base import ModelRole
    from app.llm.litellm_provider import LiteLLMProvider

    provider = LiteLLMProvider(Settings(gcp_project_id="proj-1"))
    primary = provider._base_kwargs(provider._model_for(ModelRole.PRIMARY), 0.2)
    assert primary["vertex_location"] == "europe-west1"
    assert primary["vertex_project"] == "proj-1"
    bulk = provider._base_kwargs(provider._model_for(ModelRole.BULK), 0.2)
    assert bulk["aws_region_name"] == "eu-north-1"
    assert "vertex_location" not in bulk


def test_bedrock_uses_google_identity_federation_when_a_role_is_set():
    """D39: Cloud Run reaches Bedrock with its Google ID token, never a stored key."""
    from app.core.config import Settings
    from app.llm.base import ModelRole
    from app.llm.litellm_provider import LiteLLMProvider

    role = "arn:aws:iam::123456789012:role/recourse-bedrock"
    provider = LiteLLMProvider(
        Settings(aws_role_arn=role, aws_web_identity_audience="recourse-aws"))
    bulk = provider._base_kwargs(provider._model_for(ModelRole.BULK), 0.2)
    assert bulk["aws_role_name"] == role
    assert bulk["aws_web_identity_token"] == "oidc/google/recourse-aws"  # noqa: S105 - a lookup path
    assert bulk["aws_session_name"].startswith("recourse-")
    assert "aws_access_key_id" not in bulk and "aws_secret_access_key" not in bulk
    primary = provider._base_kwargs(provider._model_for(ModelRole.PRIMARY), 0.2)
    assert "aws_role_name" not in primary
    plain = LiteLLMProvider(Settings())._base_kwargs(provider._model_for(ModelRole.BULK), 0.2)
    assert "aws_role_name" not in plain and "aws_web_identity_token" not in plain


def _budget_settings(model):
    # These are synthetic rate ceilings for adapter tests, not provider prices.
    return Settings(primary_model=model, gcp_project_id="project-test", model_budget_rates={
        model: {"location": "europe-west1" if model.startswith("vertex_ai/") else "eu-north-1",
                "input_usd_nanos_per_token": 100, "output_usd_nanos_per_token": 200,
                "source": "test_fixture", "valid_until": "2099-01-01T00:00:00Z"}})


@pytest.mark.parametrize(("model", "source", "routing"), [
    ("vertex_ai/gemini-3.8-flash", "gemini",
     {"vertex_project": "project-test", "vertex_location": "europe-west1"}),
    ("bedrock/anthropic.claude-haiku-5-5", "bedrock_api", {"aws_region_name": "eu-north-1"}),
])
async def test_budget_count_uses_exact_model_and_deployment_routing(
    monkeypatch, model, source, routing,
):
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    from litellm.utils import ProviderConfigManager

    from app.llm.litellm_provider import LiteLLMProvider

    seen = []

    class Counter:
        def should_use_token_counting_api(self, provider):
            return True

        async def count_tokens(self, **kwargs):
            seen.append(kwargs)
            return SimpleNamespace(total_tokens=42, error=False, tokenizer_type=source,
                                   model_used=model.split("/", 1)[1], count_source="provider")

    monkeypatch.setattr(ProviderConfigManager, "get_provider_model_info",
                        lambda **kwargs: SimpleNamespace(get_token_counter=lambda: Counter()))
    provider = LiteLLMProvider(_budget_settings(model))
    messages = [ChatMessage(role="system", content="Approved context"),
                ChatMessage(role="system", content="Preserve schema instructions"),
                ChatMessage(role="user", content="A question")]
    plan = await provider.plan_completion(messages, role=ModelRole.PRIMARY, max_tokens=100)
    assert plan.input_tokens == 42 and plan.max_output_tokens == 100
    assert plan.count_source == source and plan.reserved_cost_usd_nanos == 24200
    if model.startswith("bedrock/"):
        assert seen[0]["messages"] == [{"role": "user", "content": "A question"}]
        assert seen[0]["system"] == [
            {"type": "text", "text": "Approved context"},
            {"type": "text", "text": "Preserve schema instructions"},
        ]
        assert seen[0]["messages_format"] == "anthropic"
    else:
        assert seen[0]["messages"] == [{"role": m.role, "content": m.content} for m in messages]
        assert seen[0]["messages_format"] == "openai"
    assert seen[0]["deployment"]["litellm_params"] == {"model": model, **routing}


async def test_bedrock_count_refuses_unmatched_mid_conversation_system(monkeypatch):
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    from app.llm.litellm_provider import LiteLLMProvider

    provider = LiteLLMProvider(_budget_settings("bedrock/anthropic.claude-haiku-5-5"))
    with pytest.raises(ModelBudgetUnavailable, match="mid-conversation system"):
        await provider.plan_completion([
            ChatMessage(role="user", content="A question"),
            ChatMessage(role="system", content="Later instruction"),
        ], role=ModelRole.PRIMARY, max_tokens=100)


@pytest.mark.parametrize("changes", [
    {"tokenizer_type": "local_tokenizer"}, {"count_source": "local_estimate"},
    {"model_used": "another-model"}, {"error": True}, {"total_tokens": 0},
])
async def test_budget_plan_rejects_fallback_estimates_and_different_models(monkeypatch, changes):
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    from litellm.utils import ProviderConfigManager

    from app.llm.litellm_provider import LiteLLMProvider

    class Counter:
        def should_use_token_counting_api(self, provider):
            return True

        async def count_tokens(self, **kwargs):
            values = dict(total_tokens=42, error=False, tokenizer_type="gemini",
                          model_used="gemini-3.8-flash", count_source="provider")
            return SimpleNamespace(**{**values, **changes})

    monkeypatch.setattr(ProviderConfigManager, "get_provider_model_info",
                        lambda **kwargs: SimpleNamespace(get_token_counter=lambda: Counter()))
    provider = LiteLLMProvider(_budget_settings("vertex_ai/gemini-3.8-flash"))
    with pytest.raises(ModelBudgetUnavailable):
        await provider.plan_completion(
            [ChatMessage(role="user", content="A question")],
            role=ModelRole.PRIMARY, max_tokens=100)


async def test_task_rate_configuration_is_required_and_must_not_be_expired(monkeypatch):
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    from app.llm.litellm_provider import LiteLLMProvider

    settings = _budget_settings("vertex_ai/gemini-3.8-flash")
    from datetime import UTC, datetime
    settings.model_budget_rates[settings.primary_model].valid_until = datetime(
        2020, 1, 1, tzinfo=UTC)
    for configured in (Settings(), settings):
        provider = LiteLLMProvider(configured)
        with pytest.raises(ModelBudgetUnavailable, match="rates are not configured"):
            await provider.plan_completion(
                [ChatMessage(role="user", content="A question")],
                role=ModelRole.PRIMARY, max_tokens=100)


async def test_inference_disables_hidden_retries_and_preserves_unknown_usage(monkeypatch):
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    import litellm

    from app.llm.litellm_provider import LiteLLMProvider

    calls = []

    async def completion(**kwargs):
        calls.append(kwargs)
        return {"choices": [{"message": {"content": "An answer"}, "finish_reason": "stop"}]}

    monkeypatch.setattr(litellm, "acompletion", completion)
    provider = LiteLLMProvider(Settings(gcp_project_id="project-test"))
    result = await provider.complete(
        [ChatMessage(role="user", content="A question")], max_tokens=25)
    assert result.input_tokens is None and result.output_tokens is None
    assert result.usage_source is None
    assert result.finish_reason == "stop"
    assert calls[0]["max_tokens"] == 25 and calls[0]["num_retries"] == 0
    assert calls[0]["vertex_location"] == "europe-west1"


@pytest.mark.parametrize(("status", "waits"), [
    (429, True), (503, True), (500, True), (400, False), (403, False), (None, False),
])
async def test_a_throttled_count_is_a_wait_and_a_rejected_one_is_not(monkeypatch, status, waits):
    """The counter reports API failures in its result. Throttling and outages
    are retried later; a request the provider rejects stays a hard stop."""
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    from litellm.utils import ProviderConfigManager

    from app.llm.base import ModelBudgetBusy
    from app.llm.litellm_provider import LiteLLMProvider

    class Counter:
        def should_use_token_counting_api(self, provider):
            return True

        async def count_tokens(self, **kwargs):
            return SimpleNamespace(total_tokens=0, error=True, status_code=status,
                                   tokenizer_type="gemini", model_used="gemini-3.8-flash",
                                   count_source="provider")

    monkeypatch.setattr(ProviderConfigManager, "get_provider_model_info",
                        lambda **kwargs: SimpleNamespace(get_token_counter=lambda: Counter()))
    provider = LiteLLMProvider(_budget_settings("vertex_ai/gemini-3.8-flash"))
    call = provider.plan_completion([ChatMessage(role="user", content="A question")],
                                    role=ModelRole.PRIMARY, max_tokens=100)
    if waits:
        with pytest.raises(ModelBudgetBusy) as raised:
            await call
        assert raised.value.retryable
    else:
        with pytest.raises(ModelBudgetUnavailable):
            await call
