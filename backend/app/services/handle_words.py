"""Words for a person's automatic handle (D54).

A person's first handle is two plain words and a number, such as
`quiet-river-482`. It is never built from their name, email or sign-in subject,
so it says nothing about who they are until they choose otherwise. The words are
neutral: no legal, status, official or emotional terms. Every candidate still
goes through `handles.validate`, so a word list change can never create a
reserved or invalid handle.
"""

import secrets

ADJECTIVES = (
    "amber", "bright", "brisk", "calm", "clear", "cool", "crisp", "early", "even",
    "fair", "gentle", "golden", "green", "grey", "keen", "kind", "late", "light",
    "lively", "mellow", "mild", "misty", "neat", "nimble", "open", "pale", "plain",
    "quick", "quiet", "rapid", "ready", "round", "silver", "simple", "slow", "small",
    "smooth", "soft", "steady", "still", "sunny", "swift", "tidy", "warm", "wide",
)

NOUNS = (
    "acorn", "aspen", "bay", "birch", "brook", "cedar", "cloud", "coast", "comet",
    "cove", "creek", "delta", "dune", "ember", "fern", "field", "finch", "fjord",
    "grove", "harbour", "heron", "hill", "isle", "lake", "lark", "leaf", "maple",
    "meadow", "moss", "oak", "orchard", "pebble", "pine", "pond", "reef",
    "ridge", "river", "robin", "shore", "sky", "spring", "stone", "valley", "willow", "wren",
)


def candidate() -> str:
    """One random candidate: adjective, noun and a number from 100 to 999."""
    return f"{secrets.choice(ADJECTIVES)}-{secrets.choice(NOUNS)}-{100 + secrets.randbelow(900)}"
