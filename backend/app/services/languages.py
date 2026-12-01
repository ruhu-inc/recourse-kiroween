"""The languages Recourse knows (.kiro/drafts/multilingual, Requirement 1).

This list mirrors `frontend/src/i18n/languages.ts`; a test checks they agree.

- `offered`: shown in the language picker and accepted as an account's
  language. A language is offered only once its interface catalogue is
  complete and reviewed (Requirement 1.4).
- Chat-ready languages come from settings (`CHAT_READY_LANGUAGES`), because a
  language becomes chat-ready only after its evaluation passes (Requirement 9).
  English is always chat-ready.
"""
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.config import get_settings


@dataclass(frozen=True)
class Language:
    code: str
    name: str  # in the language itself
    english: str
    rtl: bool
    offered: bool


LANGUAGES: tuple[Language, ...] = (
    Language("en", "English", "English", rtl=False, offered=True),
    Language("fr", "Français", "French", rtl=False, offered=False),
    Language("pt", "Português", "Portuguese", rtl=False, offered=False),
    Language("ar", "العربية", "Arabic", rtl=True, offered=False),
    Language("sw", "Kiswahili", "Swahili", rtl=False, offered=False),
)

_BY_CODE = {language.code: language for language in LANGUAGES}


def known(code: str) -> bool:
    return code in _BY_CODE


def offered_codes() -> tuple[str, ...]:
    return tuple(language.code for language in LANGUAGES if language.offered)


def chat_ready_codes() -> tuple[str, ...]:
    configured = {
        part.strip().lower()
        for part in get_settings().chat_ready_languages.split(",") if part.strip()
    }
    return tuple(language.code for language in LANGUAGES
                 if language.code == "en" or language.code in configured)


def english_name(code: str) -> str:
    language = _BY_CODE.get(code)
    return language.english if language else "English"


def reply_language_rule(conversation_language: str) -> str:
    """The instruction that tells the personal agent which language to answer in
    (Requirement 6.2–6.5 and 7.2)."""
    ready = chat_ready_codes()
    default = conversation_language if conversation_language in ready else "en"
    default_name = english_name(default)
    if len(ready) == 1:
        return (
            f" Reply in {default_name}. If the user writes in another language, say "
            f"briefly in {default_name} that you can only help in {default_name} for "
            "now, and do not explain law in any other language."
            " The user's language never indicates which country's law applies."
        )
    names = ", ".join(english_name(code) for code in ready)
    return (
        f" Reply in the language of the user's latest message if it is one of: "
        f"{names}. Otherwise reply in {default_name}: say briefly that you can't "
        "help in their language yet, offer to continue in one of those languages, "
        "and do not explain law in any other language. Keep any quoted legal text "
        "in its original language and label your own translation of it as an "
        "explanation, not the law's text. The user's language never indicates "
        "which country's law applies."
    )


def _primary_subtag(code: str | None) -> str:
    if not code:
        return ""
    return code.strip().lower().split("-")[0]


def latest_chat_ready_language(
    user_message_languages: Sequence[str | None],
    conversation_language: str = "en",
) -> str:
    """Return the language of the person's latest chat-ready message in a matter,
    falling back to `conversation_language` if chat-ready, otherwise English
    (Requirement 6.4)."""
    ready = chat_ready_codes()
    for raw in reversed(user_message_languages):
        code = _primary_subtag(raw)
        if code in ready:
            return code
    fallback = _primary_subtag(conversation_language)
    return fallback if fallback in ready else "en"


def resolve_proactive_language(
    conversation_language: str,
    latest_user_language: str | None = None,
) -> str:
    """Resolve the language for an agent-initiated message (Requirement 6.4)."""
    return latest_chat_ready_language(
        (latest_user_language,) if latest_user_language else (),
        conversation_language=conversation_language,
    )


def proactive_language_rule(
    conversation_language: str,
    latest_user_language: str | None = None,
) -> str:
    """The instruction for a message the agent starts on its own, before the
    person writes again (Requirement 6.4, 6.5 and 7.2)."""
    ready = chat_ready_codes()
    if len(ready) == 1:
        return (
            " You are starting this message on your own, before the user writes again."
            " Write in English. Do not explain law in any other language."
            " The user's language never indicates which country's law applies."
        )
    if latest_user_language is not None:
        target = resolve_proactive_language(conversation_language, latest_user_language)
        target_name = english_name(target)
        return (
            " You are starting this message on your own, before the user writes again."
            f" Write in {target_name}."
            " Keep any quoted legal text in its original language and label your own"
            " translation of it as an explanation, not the law's text."
            " The user's language never indicates which country's law applies."
        )
    default = resolve_proactive_language(conversation_language)
    default_name = english_name(default)
    names = ", ".join(english_name(code) for code in ready)
    return (
        " You are starting this message on your own, before the user writes again."
        " Write in the language of the user's latest message in the conversation if"
        f" it is one of: {names}. Otherwise write in {default_name}."
        " Keep any quoted legal text in its original language and label your own"
        " translation of it as an explanation, not the law's text."
        " The user's language never indicates which country's law applies."
    )
