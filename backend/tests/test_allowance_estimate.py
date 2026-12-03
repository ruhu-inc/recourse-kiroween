"""Cautious "replies left today" (manual test A5) and the key-facts skip (D7)."""
from datetime import UTC, datetime, timedelta

from app.core.auth import Principal
from app.core.config import ModelBudgetRate, Settings
from app.models.identity import User
from app.services import allowance_estimate as estimate
from app.services import budget_policy
from tests.conftest import personal_agent, requires_pg


def _settings(**rates: tuple[int, int]) -> Settings:
    until = datetime.now(UTC) + timedelta(days=30)
    return Settings.model_construct(
        primary_model="vertex_ai/primary", bulk_model="bedrock/bulk",
        task_max_output_tokens=1536, chat_reply_max_output_tokens=4096,
        chat_document_context_chars=24000,
        model_budget_rates={model: ModelBudgetRate(
            location="eu", input_usd_nanos_per_token=i, output_usd_nanos_per_token=o,
            source="test", valid_until=until) for model, (i, o) in rates.items()},
    )


def _today(tokens: int, cost: int, calls: int) -> dict:
    return {"tokens_available": tokens, "cost_available_usd_nanos": cost,
            "model_calls_available": calls}


def test_one_reply_reserves_its_two_calls_at_their_caps_and_rates():
    settings = _settings(**{"vertex_ai/primary": (100, 400), "bedrock/bulk": (10, 50)})
    reply = estimate.chat_reply(settings)
    extraction_in = estimate.CHAT_EXTRACTION_INPUT_TOKENS
    reply_in = estimate.CHAT_REPLY_BASE_INPUT_TOKENS + 24000 // estimate.CHARS_PER_TOKEN
    assert reply.model_calls == 2
    assert reply.tokens == extraction_in + 1536 + reply_in + 4096
    assert reply.cost_usd_nanos == extraction_in * 10 + 1536 * 50 + reply_in * 100 + 4096 * 400


def test_the_tightest_of_tokens_cost_and_calls_wins_and_is_floored():
    settings = _settings(**{"vertex_ai/primary": (100, 400), "bedrock/bulk": (10, 50)})
    reply = estimate.chat_reply(settings)
    assert reply.cost_usd_nanos is not None
    plenty = 10 ** 15
    assert estimate.replies_left(_today(reply.tokens * 7 + 5, plenty, plenty), settings) == 7
    assert estimate.replies_left(
        _today(plenty, reply.cost_usd_nanos * 3 + 1, plenty), settings) == 3
    assert estimate.replies_left(_today(plenty, plenty, 9), settings) == 4
    assert estimate.replies_left(_today(reply.tokens - 1, plenty, plenty), settings) == 0
    assert estimate.replies_left(_today(0, 0, 0), settings) == 0


def test_a_model_without_a_current_rate_leaves_cost_out_of_the_estimate():
    settings = _settings()
    reply = estimate.chat_reply(settings)
    assert reply.cost_usd_nanos is None
    assert estimate.replies_left(_today(reply.tokens * 2, 0, 100), settings) == 2


def test_key_facts_on_upload_need_one_read_plus_a_few_replies_kept_for_chat():
    settings = _settings(**{"vertex_ai/primary": (0, 0), "bedrock/bulk": (0, 0)})
    needed = (estimate.key_facts(settings).tokens
              + estimate.CHAT_REPLY_RESERVE * estimate.chat_reply(settings).tokens)
    calls = 1 + estimate.CHAT_REPLY_RESERVE * 2
    assert estimate.key_facts_affordable(_today(needed, 0, calls), settings)
    assert not estimate.key_facts_affordable(_today(needed - 1, 0, calls), settings)
    assert not estimate.key_facts_affordable(_today(needed, 0, calls - 1), settings)


@requires_pg
async def test_a_persons_view_says_about_how_many_replies_are_left(session):
    owner_id = (await personal_agent(session)).owner_user_id
    user = await session.get(User, owner_id)
    view = await budget_policy.inspect(session, Principal(user.id, user.auth_subject))
    today = view["today"]
    assert today["replies_available"] == estimate.replies_left(today)
    assert today["replies_available"] > 0 and "chat reply" in view["reply_basis"]
    remaining = await budget_policy.remaining_today(session, owner_id)
    assert remaining["tokens_available"] == today["tokens_available"]
