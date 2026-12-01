"""Unified release lifecycle state machine (Finding 10).

Advisory categories, legal-agent capabilities/task types, and future specialist
agents share one release lifecycle concept:

    draft -> evaluated -> approved_for_pilot -> active -> suspended -> retired

Existing database tables preserve their stored column values (`enabled` on
legal-agent tables maps to canonical `active`; `pilot` maps to canonical
`approved_for_pilot`). Domain profiles restrict transitions to the exact subset
permitted by each table's schema and operational rules while sharing canonical
state normalization, validation, and guard helpers.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

DRAFT = "draft"
EVALUATED = "evaluated"
APPROVED_FOR_PILOT = "approved_for_pilot"
ACTIVE = "active"
SUSPENDED = "suspended"
RETIRED = "retired"

CANONICAL_STATES: tuple[str, ...] = (
    DRAFT,
    EVALUATED,
    APPROVED_FOR_PILOT,
    ACTIVE,
    SUSPENDED,
    RETIRED,
)

# Legacy / domain aliases mapped onto canonical states.
STATE_ALIASES: dict[str, str] = {
    "enabled": ACTIVE,
    "pilot": APPROVED_FOR_PILOT,
}

# Domain storage mappings (canonical -> persisted DB value).
_LEGAL_AGENT_STORAGE: dict[str, str] = {
    DRAFT: "draft",
    EVALUATED: "evaluated",
    ACTIVE: "enabled",
    SUSPENDED: "suspended",
}

_ADVISORY_CATEGORY_STORAGE: dict[str, str] = {
    DRAFT: "draft",
    APPROVED_FOR_PILOT: "approved_for_pilot",
    ACTIVE: "active",
    SUSPENDED: "suspended",
    RETIRED: "retired",
}


class ReleaseLifecycleError(ValueError):
    """Base error for invalid release lifecycle states or transitions."""


class ReleaseTransitionError(ReleaseLifecycleError):
    """Raised when a requested lifecycle transition is not permitted."""

    def __init__(self, current: str, target: str, *, message: str | None = None) -> None:
        self.current = current
        self.target = target
        super().__init__(message or f"cannot transition from {current!r} to {target!r}")


@dataclass(frozen=True)
class LifecycleProfile:
    """Domain-specific allowed states and transition graph over canonical states."""

    name: str
    transitions: dict[str, frozenset[str]]
    storage_map: dict[str, str] | None = None

    @property
    def allowed_states(self) -> frozenset[str]:
        return frozenset(self.transitions.keys())


CANONICAL_TRANSITIONS: dict[str, frozenset[str]] = {
    DRAFT: frozenset({EVALUATED, APPROVED_FOR_PILOT, RETIRED}),
    EVALUATED: frozenset({APPROVED_FOR_PILOT, ACTIVE, RETIRED}),
    APPROVED_FOR_PILOT: frozenset({ACTIVE, SUSPENDED, RETIRED}),
    ACTIVE: frozenset({SUSPENDED, RETIRED}),
    SUSPENDED: frozenset({ACTIVE, RETIRED}),
    RETIRED: frozenset(),
}

CANONICAL_PROFILE = LifecycleProfile(
    name="canonical",
    transitions=CANONICAL_TRANSITIONS,
)

ADVISORY_CATEGORY_PROFILE = LifecycleProfile(
    name="advisory_category",
    transitions={
        DRAFT: frozenset({APPROVED_FOR_PILOT, RETIRED}),
        APPROVED_FOR_PILOT: frozenset({ACTIVE, RETIRED}),
        ACTIVE: frozenset({SUSPENDED, RETIRED}),
        SUSPENDED: frozenset({ACTIVE, RETIRED}),
        RETIRED: frozenset(),
    },
    storage_map=_ADVISORY_CATEGORY_STORAGE,
)

LEGAL_AGENT_PROFILE = LifecycleProfile(
    name="legal_agent",
    transitions={
        DRAFT: frozenset({EVALUATED, ACTIVE, SUSPENDED}),
        EVALUATED: frozenset({ACTIVE, SUSPENDED}),
        ACTIVE: frozenset({ACTIVE, SUSPENDED}),
        SUSPENDED: frozenset({SUSPENDED}),
    },
    storage_map=_LEGAL_AGENT_STORAGE,
)


def normalize_state(state: str) -> str:
    """Map a canonical state or known domain alias (`enabled`, `pilot`) to its canonical state."""
    if not isinstance(state, str):
        raise ReleaseLifecycleError(f"release state must be a string, got {type(state).__name__}")
    cleaned = state.strip().lower()
    canonical = STATE_ALIASES.get(cleaned, cleaned)
    if canonical not in CANONICAL_STATES:
        raise ReleaseLifecycleError(f"unknown release lifecycle state: {state!r}")
    return canonical


def to_storage_state(state: str, *, profile: LifecycleProfile) -> str:
    """Convert a canonical (or aliased) state into the persisted DB string for `profile`."""
    canonical = normalize_state(state)
    if profile.storage_map is None:
        return canonical
    if canonical not in profile.storage_map:
        raise ReleaseLifecycleError(
            f"state {canonical!r} is not supported by storage profile {profile.name!r}"
        )
    return profile.storage_map[canonical]


def to_legal_agent_state(state: str) -> str:
    """Convert canonical state to `LegalAgentCapabilityVersion` / `LegalTaskTypeVersion` value."""
    return to_storage_state(state, profile=LEGAL_AGENT_PROFILE)


def to_advisory_category_state(state: str) -> str:
    """Convert canonical state to `AdvisoryCategoryVersion` DB column value."""
    return to_storage_state(state, profile=ADVISORY_CATEGORY_PROFILE)


def can_transition(
    current: str,
    target: str,
    *,
    profile: LifecycleProfile = CANONICAL_PROFILE,
) -> bool:
    """Return True if transitioning `current -> target` is allowed under `profile`."""
    try:
        src = normalize_state(current)
        dst = normalize_state(target)
    except ReleaseLifecycleError:
        return False
    return dst in profile.transitions.get(src, frozenset())


def assert_transition(
    current: str,
    target: str,
    *,
    profile: LifecycleProfile = CANONICAL_PROFILE,
    subject: str = "release",
) -> str:
    """Validate `current -> target` under `profile` and return the canonical target state."""
    src = normalize_state(current)
    dst = normalize_state(target)
    if dst not in profile.transitions.get(src, frozenset()):
        raise ReleaseTransitionError(
            src,
            dst,
            message=f"a {current} {subject} cannot become {target}",
        )
    return dst


def is_live(state: str) -> bool:
    """True if `state` (canonical or alias like `enabled`) represents live/active serving."""
    return normalize_state(state) == ACTIVE


def is_suspended(state: str, *, suspended_at: Any = None) -> bool:
    """True if `state` is suspended or a suspension timestamp is recorded."""
    if suspended_at is not None:
        return True
    return normalize_state(state) == SUSPENDED


def is_terminal(state: str) -> bool:
    """True if `state` is terminal (`retired`)."""
    return normalize_state(state) == RETIRED
