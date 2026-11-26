"""Chats without a topic are told apart by the start of their first message.

On 2026-11-26 three of four chats in production were all called "New matter"."""
from app.services.inquiry_service import message_preview


def test_a_short_message_is_shown_whole_on_one_line():
    assert message_preview("  My landlord\nkept my deposit.  ") == "My landlord kept my deposit."


def test_a_long_message_is_cut_at_a_word():
    text = ("I rent a flat in Kigali, Rwanda. My landlord kept my 300,000 RWF deposit "
            "after I moved out.")
    preview = message_preview(text)
    assert preview == "I rent a flat in Kigali, Rwanda. My landlord kept my\u2026"
    assert len(preview) <= 61


def test_an_empty_message_has_no_preview():
    assert message_preview("   \n ") is None
