"""The extraction prompt's jurisdiction rule.

On 2026-11-26 "I rent a flat in Kigali, Rwanda" proposed no jurisdiction in
production: the prompt asked for a place "explicitly identified as relevant",
and the model read the flat as residence. Gemini then proposed it in one run of
three, as the city. The rule now names where the matter is, asks for the country,
and keeps Requirement 5.8: residence or language alone never identifies it."""
from app.services.extraction import _SYSTEM


def test_the_place_of_the_matter_is_proposed_as_a_country():
    assert "I rent a flat in Kigali, Rwanda" in _SYSTEM
    assert "Give the country as the value" in _SYSTEM
    assert "not the city" in _SYSTEM


def test_residence_or_language_alone_still_never_identifies_the_jurisdiction():
    assert "Residence or language alone does not identify governing law" in _SYSTEM
    assert "candidate until the user confirms it" in _SYSTEM


def test_a_nigerian_state_is_named_because_tenancy_is_state_law():
    assert '"Lagos State, Nigeria"' in _SYSTEM
    assert "Federal Capital Territory, Nigeria" in _SYSTEM
