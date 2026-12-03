"""Cautious estimates of what one piece of model work may reserve.

Used to say "About N replies left today" (manual test A5) and to skip reading
key facts on upload when that would leave too little for chat (D7). These are
estimates for people, never admission: every model call is still admitted (and
its output narrowed) by `model_budget.reserve` under its own locks.

A reservation holds the counted input plus the full output cap at the model's
approved upper rate, so an estimate built from the same caps is cautious: real
use settles at or below it. Input is not known in advance, so each kind of work
uses a documented upper bound on a typical input (below).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings, get_settings

# Roughly four characters per token for the prompts' languages; used only to
# turn character limits into token bounds.
CHARS_PER_TOKEN = 4

# --- Chat reply --------------------------------------------------------------
# One reply is two model calls (`agents.conversation.prepare`):
# 1. fact extraction on the bulk model, output capped at task_max_output_tokens;
#    input is the extraction prompt, its JSON schema and the person's message.
# 2. the reply on the primary model, output capped at chat_reply_max_output_tokens;
#    input is the system prompt, recent history, confirmed facts and up to
#    chat_document_context_chars of the person's documents.
# A structured retry of the extraction is an exception and is not counted.
CHAT_REPLY_MODEL_CALLS = 2
CHAT_EXTRACTION_INPUT_TOKENS = 2_000
# System prompt, the recent conversation window and confirmed facts, before
# documents. Long chats with many facts can exceed this; most do not.
CHAT_REPLY_BASE_INPUT_TOKENS = 6_000

# --- Key facts from one document ---------------------------------------------
# One structured call on the bulk model (`documents.work`), reading up to
# KEY_FACTS_CHARS of the document, output capped at chat_reply_max_output_tokens.
# Corrections (up to two more calls) are rare and reserve separately.
KEY_FACTS_MODEL_CALLS = 1
KEY_FACTS_PROMPT_TOKENS = 1_500

# Replies kept back for chat before reading key facts automatically.
CHAT_REPLY_RESERVE = 3


@dataclass(frozen=True)
class WorkCost:
    tokens: int
    # None when the model has no current approved rate: cost is then not a
    # dimension of the estimate (the call would not be admitted at all).
    cost_usd_nanos: int | None
    model_calls: int

    def plus(self, other: WorkCost, times: int = 1) -> WorkCost:
        cost = (None if self.cost_usd_nanos is None or other.cost_usd_nanos is None
                else self.cost_usd_nanos + times * other.cost_usd_nanos)
        return WorkCost(self.tokens + times * other.tokens, cost,
                        self.model_calls + times * other.model_calls)


def _call(settings: Settings, model: str, input_tokens: int, output_tokens: int) -> WorkCost:
    rate = settings.model_budget_rates.get(model)
    cost = (None if rate is None or rate.valid_until <= datetime.now(UTC)
            else input_tokens * rate.input_usd_nanos_per_token
            + output_tokens * rate.output_usd_nanos_per_token)
    return WorkCost(input_tokens + output_tokens, cost, 1)


def chat_reply(settings: Settings | None = None) -> WorkCost:
    """The most one chat reply is expected to reserve."""
    settings = settings or get_settings()
    extraction = _call(settings, settings.bulk_model, CHAT_EXTRACTION_INPUT_TOKENS,
                       settings.task_max_output_tokens)
    reply = _call(
        settings, settings.primary_model,
        CHAT_REPLY_BASE_INPUT_TOKENS + settings.chat_document_context_chars // CHARS_PER_TOKEN,
        settings.chat_reply_max_output_tokens,
    )
    total = extraction.plus(reply)
    assert total.model_calls == CHAT_REPLY_MODEL_CALLS
    return total


def key_facts(settings: Settings | None = None) -> WorkCost:
    """The most one automatic key-facts read is expected to reserve."""
    from app.documents.work import KEY_FACTS_CHARS

    settings = settings or get_settings()
    return _call(settings, settings.bulk_model,
                 KEY_FACTS_PROMPT_TOKENS + KEY_FACTS_CHARS // CHARS_PER_TOKEN,
                 settings.chat_reply_max_output_tokens)


def how_many(today: dict[str, Any], cost: WorkCost) -> int:
    """How many times `cost` fits in today's remaining allowance (tightest wins)."""
    fits = [int(today["tokens_available"]) // max(1, cost.tokens),
            int(today["model_calls_available"]) // max(1, cost.model_calls)]
    if cost.cost_usd_nanos:
        fits.append(int(today["cost_available_usd_nanos"]) // cost.cost_usd_nanos)
    return max(0, min(fits))


def replies_left(today: dict[str, Any], settings: Settings | None = None) -> int:
    return how_many(today, chat_reply(settings))


def key_facts_affordable(today: dict[str, Any], settings: Settings | None = None) -> bool:
    """True when one key-facts read fits and still leaves a few chat replies."""
    settings = settings or get_settings()
    needed = key_facts(settings).plus(chat_reply(settings), times=CHAT_REPLY_RESERVE)
    return how_many(today, needed) >= 1
