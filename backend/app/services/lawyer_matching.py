"""Suggest published lawyer and firm agents for a person's matter.

Matching uses only what the person has given the app about this matter (its
confirmed jurisdiction, its topic, their confirmed facts and their own messages)
plus anything they type as a search. It is deterministic word matching against
each agent's published jurisdictions, practice areas and name: no model call,
no ranking signal the person cannot see. Every result carries the plain reasons
it was suggested, and nothing about the matter is sent to any lawyer by
searching; contacting one still needs the person's approval of what is shared.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Words that say nothing about the area of law.
_STOP = frozenset(
    """
a an and are as at be been but by can could did do does for from had has have he her his
how i if in into is it its me my no not of on or our she so than that the their them
they this to was we were what when where which who why will with would you your yes
about after again also am any because before being both each few more most other over
own same some such then there these those through too under until very just dont didnt
need want help please law legal lawyer lawyers firm firms matter case question
""".split()
)


def _stem(word: str) -> str:
    # Enough to meet "tenancy" with "tenant" and "contracts" with "contract".
    return word[:5] if len(word) > 5 else word


def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))
    return {_stem(w) for w in words if len(w) > 2 and w not in _STOP}


@dataclass(frozen=True)
class Candidate:
    agent_id: str
    display_name: str
    owner_display_name: str
    jurisdictions: list[str]
    practice_areas: list[str]


@dataclass
class Match:
    candidate: Candidate
    score: float
    reasons: list[str] = field(default_factory=list)


def _place_matches(wanted: str, offered: str) -> bool:
    w, o = wanted.lower().strip(), offered.lower().strip()
    return bool(w and o) and (w in o or o in w or bool(tokens(w) & tokens(o)))


def rank(
    candidates: list[Candidate],
    *,
    jurisdiction: str | None,
    context: str,
    query: str,
    limit: int = 20,
) -> list[Match]:
    """Best matches first. With nothing to go on, every agent is listed by name."""
    words = tokens(f"{context} {query}")
    query_words = tokens(query)
    out: list[Match] = []
    for c in candidates:
        score, reasons = 0.0, []
        place = next(
            (j for j in c.jurisdictions if jurisdiction and _place_matches(jurisdiction, j)), None
        )
        if place:
            score += 3
            reasons.append(f"Acts in {place}")
        areas = [a for a in c.practice_areas if tokens(a) & words]
        if areas:
            score += 2 * len(areas)
            reasons.append("Handles " + ", ".join(a.replace("_", " ") for a in areas))
        named = tokens(f"{c.display_name} {c.owner_display_name}") & query_words
        if named:
            score += 1.5
            reasons.append("Name matches your search")
        if query_words:
            places = [j for j in c.jurisdictions if tokens(j) & query_words]
            if places and not place:
                score += 2
                reasons.append(f"Acts in {places[0]}")
        # A search or a matter that matches nothing about an agent hides it,
        # unless there was nothing to match on at all.
        if (words or jurisdiction) and score == 0:
            continue
        out.append(Match(c, score, reasons))
    out.sort(key=lambda m: (-m.score, m.candidate.display_name.lower()))
    return out[:limit]
