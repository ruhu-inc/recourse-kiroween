"""Languages (.kiro/drafts/multilingual): the list, chat readiness and the reply rule."""
import re
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services import languages

FRONTEND_LIST = Path(__file__).resolve().parents[2] / "frontend/src/i18n/languages.ts"


@pytest.fixture
def chat_ready(monkeypatch):
    def configure(value: str) -> None:
        monkeypatch.setenv("CHAT_READY_LANGUAGES", value)
        get_settings.cache_clear()

    yield configure
    get_settings.cache_clear()


def test_the_backend_and_frontend_lists_agree():
    source = FRONTEND_LIST.read_text(encoding="utf-8")
    entry = (r'code: "([a-z-]+)", name: "([^"]+)", english: "([^"]+)", '
             r'dir: "(ltr|rtl)", offered: (true|false)')
    entries = re.findall(entry, source)
    assert entries, "no languages found in languages.ts"
    frontend = {code: (name, english, direction == "rtl", offered == "true")
                for code, name, english, direction, offered in entries}
    backend = {lang.code: (lang.name, lang.english, lang.rtl, lang.offered)
               for lang in languages.LANGUAGES}
    assert frontend == backend


def test_english_is_always_offered_and_chat_ready(chat_ready):
    chat_ready("")
    assert "en" in languages.offered_codes()
    assert languages.chat_ready_codes() == ("en",)


def test_only_known_languages_become_chat_ready(chat_ready):
    chat_ready("fr, SW, xx")
    assert languages.chat_ready_codes() == ("en", "fr", "sw")


def test_with_english_only_the_agent_says_so_and_explains_no_law_in_other_languages(chat_ready):
    chat_ready("en")
    rule = languages.reply_language_rule("fr")
    assert "Reply in English" in rule
    assert "do not explain law in any other language" in rule
    assert "never indicates which country's law applies" in rule


def test_with_more_languages_the_agent_follows_the_person_and_keeps_sources_original(chat_ready):
    chat_ready("fr,sw")
    rule = languages.reply_language_rule("sw")
    assert "latest message" in rule
    assert "English, French, Swahili" in rule
    assert "Otherwise reply in Swahili" in rule
    assert "original language" in rule and "explanation" in rule
    # A matter in a language that isn't chat-ready falls back to English.
    assert "Otherwise reply in English" in languages.reply_language_rule("ar")


def test_proactive_message_uses_latest_chat_ready_user_message_language(chat_ready):
    chat_ready("fr,sw")
    # Matter started in English, user switched to French, then sent an unready Arabic message:
    # proactive message uses the latest chat-ready message language (French).
    assert languages.latest_chat_ready_language(["en", "fr-SN", "ar"], "en") == "fr"
    # If no user message is chat-ready, falls back to conversation_language when chat-ready.
    assert languages.latest_chat_ready_language(["ar", None], "sw") == "sw"
    # If neither is chat-ready, falls back to English.
    assert languages.latest_chat_ready_language(["ar"], "pt") == "en"

    rule_explicit = languages.proactive_language_rule("en", latest_user_language="fr")
    assert "Write in French." in rule_explicit
    assert "never indicates which country's law applies" in rule_explicit

    rule_unready_latest = languages.proactive_language_rule("sw", latest_user_language="ar")
    assert "Write in Swahili." in rule_unready_latest

    rule_from_history = languages.proactive_language_rule("sw")
    assert "latest message in the conversation" in rule_from_history
    assert "English, French, Swahili" in rule_from_history
    assert "Otherwise write in Swahili." in rule_from_history


@pytest.mark.asyncio
async def test_personal_agent_proactive_explain_uses_proactive_language_rule(chat_ready):
    from app.llm.base import ChatMessage, ModelResult, ModelRole
    from app.services import personal_agent

    chat_ready("fr,sw")
    captured: list[ChatMessage] = []

    class _StubProvider:
        async def complete(
            self, messages: list[ChatMessage], *, role: ModelRole = ModelRole.PRIMARY, **_kw
        ) -> ModelResult:
            captured.extend(messages)
            return ModelResult(text="Mise à jour.", model="stub")

    reply = await personal_agent.explain(
        _StubProvider(),
        narrative="A lawyer responded to your enquiry.",
        conversation_language="en",
        proactive=True,
        latest_user_language="fr",
    )
    assert reply.text == "Mise à jour."
    assert captured and captured[0].role == "system"
    assert "starting this message on your own" in captured[0].content
    assert "Write in French." in captured[0].content


def test_problem_includes_structured_params_for_localised_errors():
    from app.core.problem import Problem

    err = Problem(
        422,
        "language_not_chat_ready",
        "Translation into this language isn't available yet",
        params={"language": "sw"},
    )
    assert err.status_code == 422
    assert err.params == {"language": "sw"}
    assert err.detail["code"] == "language_not_chat_ready"
    assert err.detail["params"] == {"language": "sw"}
    assert err.detail["message"] == "Translation into this language isn't available yet"
