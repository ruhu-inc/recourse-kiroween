"""Names people type for their own things: a chat's title, their agent's name.

Only the owner sees these names. They are tidied (one line, no control or
direction-override characters, single spaces) and length-checked; nothing else
about them is judged.
"""
from __future__ import annotations

import unicodedata

# The name a personal agent has until its owner chooses another. The apps say
# "your agent" in sentences while the agent still has this name.
DEFAULT_PERSONAL_AGENT_NAME = "Personal agent"
AGENT_NAME_MAX = 40
CHAT_TITLE_MAX = 120


class NameTooLongError(ValueError):
    def __init__(self, limit: int) -> None:
        super().__init__(f"Use at most {limit} characters.")
        self.limit = limit


def clean_name(raw: str, *, max_length: int) -> str | None:
    """The tidied name, or None when nothing is left. Raises NameTooLongError."""
    text = unicodedata.normalize("NFC", raw)
    # Control and format characters (line breaks, bidi overrides, zero-width
    # joiners) become spaces, so a name stays one plain line.
    text = "".join(" " if unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") else ch
                   for ch in text)
    text = " ".join(text.split())
    if not text:
        return None
    if len(text) > max_length:
        raise NameTooLongError(max_length)
    return text
