"""Preparation workflow; authority and durable outputs stay in application code.

Graph state is ephemeral. The application commits extraction before response
generation. Recovery validates that artifact and its receipts before choosing
the response node; an independent graph saver is never the application ledger.
"""
from collections.abc import Awaitable, Callable
from typing import NotRequired, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import ValidationError

from app.llm.base import ChatMessage, ModelProvider
from app.services.extraction import ExtractedFacts, extract_facts
from app.services.personal_agent import AgentReply, explain


class PreparationState(TypedDict):
    narrative: str
    history: list[ChatMessage]
    confirmed_facts: dict[str, str]
    extracted: NotRequired[ExtractedFacts]
    reply: NotRequired[AgentReply]


async def prepare(
    provider: ModelProvider, *, narrative: str, history: list[ChatMessage],
    confirmed_facts: dict[str, str],
    extracted: ExtractedFacts | None = None,
    checkpoint: Callable[[ExtractedFacts], Awaitable[None]] | None = None,
    conversation_language: str = "en",
    documents: str | None = None,
) -> tuple[ExtractedFacts, AgentReply]:
    async def extract(state: PreparationState) -> dict[str, object]:
        try:
            facts = await extract_facts(provider, message=state["narrative"])
        except ValidationError:
            facts = ExtractedFacts()
        if checkpoint is not None:
            await checkpoint(facts)
        return {"extracted": facts}

    async def respond(state: PreparationState) -> dict[str, object]:
        reply = await explain(
            provider, narrative=state["narrative"], history=state["history"],
            confirmed_facts=state["confirmed_facts"], has_sources=False,
            conversation_language=conversation_language, documents=documents,
        )
        return {"reply": reply}

    builder = StateGraph(PreparationState)
    builder.add_node("extract", extract)
    builder.add_node("respond", respond)
    builder.add_edge(START, "respond" if extracted is not None else "extract")
    builder.add_edge("extract", "respond")
    builder.add_edge("respond", END)
    graph = builder.compile(checkpointer=False)
    initial: PreparationState = {
        "narrative": narrative, "history": history, "confirmed_facts": confirmed_facts,
    }
    if extracted is not None:
        initial["extracted"] = extracted
    # Private narratives must not be exported by ambient tracing configuration.
    with tracing_context(enabled=False):
        state = cast(PreparationState, await graph.ainvoke(
            initial, config={"callbacks": [], "recursion_limit": 4},
        ))
    return state["extracted"], state["reply"]
