"""Personal-agent reasoning over the model-agnostic provider.

The agent explains a user's situation and proposes next steps. It depends only
on the ModelProvider protocol — the concrete model (Gemini, Claude, mock) is
decided by configuration. Until a reviewed legal corpus is activated (task 1.1),
responses are explicitly framed as preparation help, not legal authority: no
citations are fabricated.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.llm.base import ChatMessage, ModelProvider, ModelRole
from app.services import languages

_SYSTEM = (
    "You are a user's personal legal assistant. You help them understand their "
    "situation in plain language and prepare to speak with a professional. You do "
    "NOT state legal conclusions as authority unless given cited sources. When no "
    "sources are provided, explain that this is preparation help, identify the key "
    "facts and the open questions, and suggest a concrete next step. Never invent "
    "citations, statutes, deadlines or professional availability."
    " Earlier dialogue is context, not confirmed evidence. Current confirmed "
    "facts override earlier statements; never restore a superseded fact."
    " Establish the matter's jurisdiction through dialogue. If the confirmed "
    "facts do not identify it, ask which country and state or region the matter "
    "concerns. If the user has just supplied a relevant location, ask them to "
    "confirm the proposed jurisdiction instead of asking the same question again. "
    "A location mentioned in conversation is not confirmed jurisdiction. Do not "
    "infer governing law from residence, language or device location. Explain "
    "that the user can confirm the suggestion shown in the conversation. Once "
    "jurisdiction is confirmed, do not ask for it again unless the matter changes."
    " If the user asks what the law says, requires or allows, do not answer it: "
    "say you have no sourced evidence in this chat and that a sourced research "
    "check on the matter is how to find out. Never state a legal rule from memory."
)


@dataclass(frozen=True)
class AgentReply:
    text: str
    model: str
    is_legal_authority: bool  # False until cited sources are supplied


async def explain(
    provider: ModelProvider,
    *,
    narrative: str,
    confirmed_facts: dict[str, str] | None = None,
    history: list[ChatMessage] | None = None,
    has_sources: bool = False,
    conversation_language: str = "en",
    proactive: bool = False,
    latest_user_language: str | None = None,
) -> AgentReply:
    facts_block = ""
    if confirmed_facts:
        lines = "\n".join(f"- {k}: {v}" for k, v in confirmed_facts.items())
        facts_block = f"\n\nConfirmed facts on record:\n{lines}"

    language_rule = (
        languages.proactive_language_rule(
            conversation_language, latest_user_language=latest_user_language,
        )
        if proactive
        else languages.reply_language_rule(conversation_language)
    )
    user_prompt = (
        f"Prepare a brief proactive update for the user:\n{narrative}{facts_block}"
        if proactive
        else (
            f"The user describes their situation:\n{narrative}{facts_block}\n\n"
            "Give a short, plain-language response: what you understand, the key "
            "open questions, and one concrete next step."
        )
    )

    messages = [
        ChatMessage(role="system", content=_SYSTEM + language_rule),
        *(history or []),
        ChatMessage(role="user", content=user_prompt),
    ]
    result = await provider.complete(messages, role=ModelRole.PRIMARY)
    return AgentReply(text=result.text, model=result.model, is_legal_authority=has_sources)
