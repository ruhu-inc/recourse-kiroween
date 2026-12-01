"""Unit tests for the unified release lifecycle state machine (Finding 10)."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.models import advisory as advisory_models
from app.models.legal_agents import CAPABILITY_STATES, TASK_TYPE_STATES
from app.services.release_lifecycle import (
    ACTIVE,
    ADVISORY_CATEGORY_PROFILE,
    APPROVED_FOR_PILOT,
    CANONICAL_PROFILE,
    CANONICAL_STATES,
    DRAFT,
    EVALUATED,
    LEGAL_AGENT_PROFILE,
    RETIRED,
    SUSPENDED,
    ReleaseLifecycleError,
    ReleaseTransitionError,
    assert_transition,
    can_transition,
    is_live,
    is_suspended,
    is_terminal,
    normalize_state,
    to_advisory_category_state,
    to_legal_agent_state,
)


def test_canonical_states_and_aliases() -> None:
    assert CANONICAL_STATES == (
        "draft",
        "evaluated",
        "approved_for_pilot",
        "active",
        "suspended",
        "retired",
    )
    assert normalize_state("enabled") == ACTIVE
    assert normalize_state("ENABLED") == ACTIVE
    assert normalize_state("pilot") == APPROVED_FOR_PILOT
    assert normalize_state("  approved_for_pilot ") == APPROVED_FOR_PILOT

    with pytest.raises(ReleaseLifecycleError):
        normalize_state("unknown_state")


def test_canonical_lifecycle_happy_path_and_invalid_transitions() -> None:
    assert can_transition(DRAFT, EVALUATED)
    assert can_transition(EVALUATED, APPROVED_FOR_PILOT)
    assert can_transition(APPROVED_FOR_PILOT, ACTIVE)
    assert can_transition(ACTIVE, SUSPENDED)
    assert can_transition(SUSPENDED, ACTIVE)
    assert can_transition(ACTIVE, RETIRED)
    assert can_transition(SUSPENDED, RETIRED)

    # Alias inputs work seamlessly
    assert assert_transition("pilot", "enabled") == ACTIVE
    assert assert_transition("enabled", "suspended") == SUSPENDED

    # Disallowed jumps
    assert not can_transition(DRAFT, ACTIVE)
    assert not can_transition(DRAFT, SUSPENDED)
    for target in CANONICAL_STATES:
        assert not can_transition(RETIRED, target)

    with pytest.raises(ReleaseTransitionError) as exc_info:
        assert_transition(DRAFT, ACTIVE, subject="agent")
    assert exc_info.value.current == DRAFT
    assert exc_info.value.target == ACTIVE
    assert "cannot become" in str(exc_info.value)


def test_advisory_category_profile_matches_model_transitions() -> None:
    assert ADVISORY_CATEGORY_PROFILE.transitions == advisory_models.TRANSITIONS
    for state in advisory_models.CATEGORY_STATES:
        assert to_advisory_category_state(state) == state

    # Advisory categories do not store `evaluated` yet
    with pytest.raises(ReleaseLifecycleError):
        to_advisory_category_state(EVALUATED)

    assert can_transition(DRAFT, APPROVED_FOR_PILOT, profile=ADVISORY_CATEGORY_PROFILE)
    assert can_transition(APPROVED_FOR_PILOT, ACTIVE, profile=ADVISORY_CATEGORY_PROFILE)
    assert not can_transition(DRAFT, ACTIVE, profile=ADVISORY_CATEGORY_PROFILE)
    assert not can_transition(RETIRED, ACTIVE, profile=ADVISORY_CATEGORY_PROFILE)


def test_legal_agent_profile_preserves_db_values_and_blocks_suspended_reenable() -> None:
    assert to_legal_agent_state(ACTIVE) == "enabled"
    assert to_legal_agent_state("enabled") == "enabled"
    assert to_legal_agent_state(DRAFT) == "draft"
    assert to_legal_agent_state(EVALUATED) == "evaluated"
    assert to_legal_agent_state(SUSPENDED) == "suspended"

    for persisted in CAPABILITY_STATES:
        assert normalize_state(persisted) in LEGAL_AGENT_PROFILE.allowed_states
    for persisted in TASK_TYPE_STATES:
        assert normalize_state(persisted) in LEGAL_AGENT_PROFILE.allowed_states

    # Enablement from draft, evaluated, or idempotently from enabled succeeds
    assert assert_transition("draft", "enabled", profile=LEGAL_AGENT_PROFILE) == ACTIVE
    assert assert_transition("evaluated", ACTIVE, profile=LEGAL_AGENT_PROFILE) == ACTIVE
    assert assert_transition("enabled", ACTIVE, profile=LEGAL_AGENT_PROFILE) == ACTIVE

    # Re-enabling a suspended capability/task type is refused
    assert not can_transition("suspended", "enabled", profile=LEGAL_AGENT_PROFILE)
    with pytest.raises(ReleaseTransitionError):
        assert_transition("suspended", ACTIVE, profile=LEGAL_AGENT_PROFILE)

    # Suspension is permitted from draft, evaluated, enabled, or idempotently suspended
    for src in ("draft", "evaluated", "enabled", "suspended"):
        assert assert_transition(src, SUSPENDED, profile=LEGAL_AGENT_PROFILE) == SUSPENDED


def test_lifecycle_guards() -> None:
    assert is_live("active")
    assert is_live("enabled")
    assert not is_live("draft")
    assert not is_live("suspended")

    assert is_suspended("suspended")
    assert is_suspended("enabled", suspended_at=datetime.now(UTC))
    assert not is_suspended("enabled", suspended_at=None)

    assert is_terminal("retired")
    assert not is_terminal("suspended")
    assert not is_terminal("active")

    # Canonical profile has no outgoing edges from retired
    assert CANONICAL_PROFILE.transitions[RETIRED] == frozenset()
