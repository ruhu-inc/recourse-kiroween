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
