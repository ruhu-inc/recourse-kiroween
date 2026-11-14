"""Handles for professional agents (docs/14-agent-handles.md).

The one place the handle rules live: format, look-alike skeleton, reserved
words and suggestions. Every write path, the migration backfill and the
availability check call these functions; the frontend pattern is only a typing
hint and a test keeps it identical to PATTERN here.

Pure functions only. The database lifecycle is in handle_service.py.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

MIN_LENGTH = 3
MAX_LENGTH = 30
# A letter first; then letters, digits, or a single hyphen followed by a letter
# or digit (so no leading, trailing or doubled hyphens). 3-30 characters.
PATTERN = r"^[a-z](?:[a-z0-9]|-(?=[a-z0-9])){2,29}$"
_PATTERN = re.compile(PATTERN)

# Skeleton table, version 1 (section 4). Changing it is a migration that
# recomputes stored skeletons.
SKELETON_VERSION = 1
_SEQUENCES = (("rn", "m"), ("vv", "w"), ("cl", "d"))
_CHARS = str.maketrans({"0": "o", "1": "l", "i": "l", "5": "s", "8": "b"})

# Section 5. Exact words (compared by skeleton) that can never be claimed.
RESERVED_WORDS = frozenset(
    {
        # Routes and product words.
        "admin",
        "api",
        "app",
        "account",
        "settings",
        "login",
        "signin",
        "signup",
        "logout",
        "help",
        "support",
        "about",
        "terms",
        "privacy",
        "legal",
        "security",
        "status",
        "www",
        "mail",
        "root",
        "search",
        "find",
        "inbox",
        "agents",
        "lawyers",
        "firms",
        "practice",
        "new",
        "me",
        "you",
        "handles",
        "profile",
        "profiles",
        # Our roles.
        "staff",
        "team",
        "moderator",
        "system",
        # Authorities and official bodies (extend per launch country).
        "court",
        "courts",
        "judge",
        "judges",
        "judiciary",
        "police",
        "government",
        "gov",
        "ministry",
        "regulator",
        "bar",
        "barassociation",
        "lawsociety",
        "sra",
        "nba",
        "supremecourt",
        "highcourt",
        "attorneygeneral",
    }
)
# Fragments that may not appear anywhere in a handle: they claim status the
# Verified badge alone can give, or our own name.
RESERVED_FRAGMENTS = ("recourse", "official", "verified", "operator")
# Offensive terms, kept short here and extended as data by operators.
BLOCKED_FRAGMENTS = ("fuck", "shit", "cunt", "nigger", "faggot")


class HandleError(ValueError):
    """A handle that can never be valid; `code` is the API reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def normalize(raw: str) -> str:
    """What a person typed, in canonical form: trimmed, one leading @ removed,
    lowercased. It may still be invalid; validate() decides."""
    value = raw.strip()
    if value.startswith("@"):
        value = value[1:]
    return value.lower()


def skeleton(handle: str) -> str:
    """Folded form for comparing handles; never displayed (UTS #39 idea)."""
    value = handle.replace("-", "")
    for sequence, replacement in _SEQUENCES:
        value = value.replace(sequence, replacement)
    return value.translate(_CHARS)


def prefix_skeletons(handle: str) -> list[str]:
    """Skeletons of each leading part of `handle` that ends just before a
    hyphen: `hale-okafor-housing` gives those of `hale` and `hale-okafor`.
    A firm handle with one of these skeletons owns the handle's prefix
    (professional-presence Requirement 35.1)."""
    return [skeleton(handle[:i]) for i, ch in enumerate(handle) if ch == "-"]


_RESERVED_SKELETONS = frozenset(skeleton(w) for w in RESERVED_WORDS)
_RESERVED_FRAGMENT_SKELETONS = tuple(skeleton(f) for f in RESERVED_FRAGMENTS)
_BLOCKED_SKELETONS = tuple(skeleton(f) for f in BLOCKED_FRAGMENTS)


def format_problem(handle: str) -> str | None:
    if not handle.isascii() or not _PATTERN.fullmatch(handle):
        if len(handle) < MIN_LENGTH:
            return f"Use at least {MIN_LENGTH} characters."
        if len(handle) > MAX_LENGTH:
            return f"Use at most {MAX_LENGTH} characters."
        if not handle[:1].isalpha() or not handle[:1].isascii():
            return "Start with a letter."
        return "Use lowercase letters, numbers and single hyphens, not at the start or end."
    return None


def reserved_problem(handle: str) -> str | None:
    sk = skeleton(handle)
    if sk in _RESERVED_SKELETONS:
        return "This handle is reserved."
    if any(f in sk for f in _RESERVED_FRAGMENT_SKELETONS):
        return "Handles can't include words like “official”, “verified” or “Recourse”."
    if any(f in sk for f in _BLOCKED_SKELETONS):
        return "This handle isn't allowed."
    return None


def validate(raw: str) -> str:
    """Canonical handle, or HandleError(invalid_format | reserved)."""
    handle = normalize(raw)
    problem = format_problem(handle)
    if problem:
        raise HandleError("invalid_format", problem)
    problem = reserved_problem(handle)
    if problem:
        raise HandleError("reserved", problem)
    return handle


def slugify(text: str, limit: int = MAX_LENGTH - 3) -> str:
    """Words of a display name as a handle stem (may be empty). Leaves room
    under the limit for a "-2" style suffix."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", ascii_text.lower().replace("&", " "))
    stop = {"and", "the", "of", "llp", "ltd", "llc", "inc", "plc"}
    words = [w for w in words if w not in stop] or words
    while words and words[0][0].isdigit():
        words = words[1:]
    # Whole words only: stop before the one that would pass the length limit.
    slug = ""
    for word in words:
        candidate = f"{slug}-{word}" if slug else word
        if len(candidate) > limit:
            break
        slug = candidate
    return slug or (words[0][:limit] if words else "")


def suggestions(
    display_name: str,
    *,
    jurisdictions: Sequence[str] = (),
    practice_areas: Sequence[str] = (),
    limit: int = 6,
) -> list[str]:
    """Candidate handles from what the profile already says, in order of
    preference. Every candidate passes validate(); none adds a status word.
    Availability is checked by the caller."""
    base = slugify(display_name)
    stems: list[str] = []
    if base:
        stems.append(base)
        first_two = "-".join(base.split("-")[:2])
        if first_two != base:
            stems.append(first_two)
    extras = [slugify(a) for a in practice_areas[:2]] + [
        slugify(j.split(",")[0]) for j in jurisdictions[:2]
    ]
    for stem in list(stems[:2]):
        for extra in extras:
            if extra and extra not in stem:
                combined = f"{stem}-{extra}"
                if len(combined) <= MAX_LENGTH:
                    stems.append(combined)
    out: list[str] = []
    for candidate in stems:
        candidate = candidate[:MAX_LENGTH].rstrip("-")
        try:
            candidate = validate(candidate)
        except HandleError:
            continue
        if candidate not in out:
            out.append(candidate)
        if len(out) >= limit:
            break
    return out


def numbered(stem: str, n: int) -> str:
    """stem-2, stem-3, … kept within the length limit."""
    suffix = f"-{n}"
    return stem[: MAX_LENGTH - len(suffix)].rstrip("-") + suffix
