"""Deliberate fact extraction from a conversation turn (R11, docs/07 memory).

The model proposes DISCRETE facts from what the user said, each with the exact
quote it was drawn from, through the model-agnostic provider using Pydantic-
validated structured output (the provider's bounded retry is the arbiter — see
app/llm). Extraction never collapses a message into one opaque "note" key.

Every proposed fact is stored as a CANDIDATE with provenance to the originating
turn and quote. A candidate is never treated as confirmed and is never shareable
until the user explicitly confirms it (mem0 candidate/confirmed pattern,
.kiro/steering/opensrc-references.md). Controlled domain keys are preferred;
an unknown key is allowed as a candidate but flagged uncontrolled.

There is NO canned extraction. The mock provider is a test double only; in
production the real provider answers. If extraction yields nothing or fails
validation after the bounded retry, no candidate facts are created (the turn is
still persisted) — we never invent facts.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.llm.base import ChatMessage, ModelProvider, ModelRole

# Controlled keys for the services-contract domain (P0). Unknown keys are still
# allowed as candidates but marked uncontrolled so the UI can flag them.
CONTROLLED_KEYS: frozenset[str] = frozenset(
    {
        "counterparty",
        "contract_type",
        "amount",
        "deadline",
        "signed_date",
        "jurisdiction",
        "dispute",
        "desired_outcome",
        "notice_given",
        "breach",
    }
)


class ExtractedFact(BaseModel):
    """One discrete fact the model proposes from the user's message."""

    key: str = Field(description="a short snake_case field name for this fact")
    value: str = Field(description="the fact value as a concise string")
    quote: str = Field(
        description="the exact span of the user's message this fact was drawn from"
    )


class ExtractedFacts(BaseModel):
    """The structured extraction result. May be empty when nothing is assertable."""

    facts: list[ExtractedFact] = Field(default_factory=list)


_SYSTEM = (
    "You extract discrete, individually-checkable facts from what a user tells "
    "their legal assistant. Return ONLY facts the user actually stated. For each "
    "fact give a short snake_case key, a concise value, and the exact quote from "
    "the message it came from. Prefer these keys when they fit: "
    + ", ".join(sorted(CONTROLLED_KEYS))
    + ". Do not invent facts, do not infer beyond what was said, and never return "
    "a single catch-all 'note'. If the message states no concrete fact, return an "
    "empty list. Propose jurisdiction when the user says where the matter "
    "itself is: where a rented home, workplace, property, contract, business "
    "or dispute is, or where the events happened (\"I rent a flat in Kigali, "
    "Rwanda\" or \"my employer in Lagos\" place the matter there). Give the "
    "country as the value, with the state or region where its law differs "
    "(\"Rwanda\", \"California, USA\"), not the city; quote the words that "
    "name the place. In Nigeria, tenancy, land and many other matters are state "
    "law, so name the state: \"my flat in Lagos\" or \"in Ikeja\" is \"Lagos "
    "State, Nigeria\", and Abuja is \"Federal Capital Territory, Nigeria\". "
    "Residence or language alone does not identify governing "
    "law (Requirement 5.8): do not propose it from where the user lives or "
    "comes from when the matter is elsewhere or unstated, nor from their "
    "language or currency. Jurisdiction remains a candidate until the user "
    "confirms it. Keys are always English snake_case. Write each value in the "
    "language the user wrote in, and copy each quote exactly as written."
)


async def extract_facts(provider: ModelProvider, *, message: str) -> ExtractedFacts:
    """Ask the model for discrete candidate facts. Structured output is validated
    by the provider (bounded retry); the caller stores the result as candidates
    with provenance. Returns an empty result rather than raising when the message
    carries nothing assertable or the model returns an empty list."""
    messages = [
        ChatMessage(role="system", content=_SYSTEM),
        ChatMessage(
            role="user",
            content=(
                "Extract discrete candidate facts from this message. Return JSON "
                'matching {"facts": [{"key","value","quote"}]}.\n\nMessage:\n'
                f"{message}"
            ),
        ),
    ]
    # BULK role: extraction / high-volume tagging per the stack steering.
    return await provider.complete_structured(messages, ExtractedFacts, role=ModelRole.BULK)


def is_controlled(key: str) -> bool:
    return key in CONTROLLED_KEYS
