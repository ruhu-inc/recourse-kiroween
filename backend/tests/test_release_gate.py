"""Unsupported escalation policies never become automatic release authority."""
import json

import pytest

from app.models.professional import AgentConfiguration
from app.services import professional_service
from app.services import release_gate as gate


@pytest.mark.parametrize("trigger", [
    {"type": "deadline_within", "hours": 24},
    {"type": "keyword"},
    {"type": "keyword", "value": "   "},
    {"type": "keyword_any", "values": "court"},
    {"type": "keyword_any", "values": []},
    {"type": "keyword_any", "values": [42]},
    {"type": "keyword", "value": "court", "fields": "request"},
    {"type": "keyword", "value": "court", "fields": ["unrecognised"]},
    {"type": "keyword", "value": "court", "fields": []},
])
def test_unsupported_or_malformed_escalation_routes_to_review(trigger):
    config = AgentConfiguration(
        action_modes='{"service_query":"automatic"}', allowed_jurisdictions="j",
        practice_areas="p", escalation_triggers=json.dumps([trigger]),
    )
    decision = gate.evaluate(config, gate.ReleaseContext(
        request_type="service_query", jurisdiction="j", practice_area="p",
        request_text="My deadline is today.", draft_text="A scoped response.",
    ), autonomous_release_enabled=True)
    assert decision.decision == gate.ROUTE_TO_REVIEW
    assert "escalation:always" in decision.failed_checks
    assert professional_service.run_dry_run(config)["result"] == "failed"


def test_valid_escalation_can_target_only_the_draft():
    config = AgentConfiguration(
        action_modes='{"service_query":"automatic"}', allowed_jurisdictions="j",
        practice_areas="p", escalation_triggers=json.dumps([
            {"type": "keyword_any", "values": ["court"], "fields": ["draft"]},
        ]),
    )
    decision = gate.evaluate(config, gate.ReleaseContext(
        request_type="service_query", jurisdiction="j", practice_area="p",
        request_text="A question mentioning court.", draft_text="A scoped response.",
    ), autonomous_release_enabled=True)
    assert decision.decision == gate.RELEASE_AUTOMATIC


def test_prepare_only_is_a_private_outcome_not_a_review():
    config = AgentConfiguration(action_modes='{"service_query":"prepare_only"}')
    decision = gate.evaluate(config, gate.ReleaseContext(
        request_type="service_query", jurisdiction="j", practice_area="p",
        request_text="q", draft_text="a draft",
    ), autonomous_release_enabled=True)
    assert decision.decision == gate.PREPARE_PRIVATE
    assert decision.decision not in (gate.RELEASE_AUTOMATIC, gate.ROUTE_TO_REVIEW)


def _auto_config(*triggers):
    return AgentConfiguration(
        action_modes='{"service_query":"automatic"}', allowed_jurisdictions="j",
        practice_areas="p", escalation_triggers=json.dumps(list(triggers)),
    )


def _decide(config, *, request="A question.", draft="A scoped response."):
    return gate.evaluate(config, gate.ReleaseContext(
        request_type="service_query", jurisdiction="j", practice_area="p",
        request_text=request, draft_text=draft,
    ), autonomous_release_enabled=True)


@pytest.mark.parametrize("draft", [
    "We'll represent you in this matter.",
    "WE ARE HAPPY TO TAKE YOUR CASE.",
    "We  will   represent\u00a0you.",
    "We w\u200bill represent you.",
    "I promise you will get a refund.",
    "Our fee is $500 for this.",
    "The retainer would be £2,000 upfront.",
    "Our fees are ₦150,000 per hour.",
    "We guarantee a good result.",
    "Success is guaranteed.",
])
def test_paraphrased_promises_and_fees_are_not_released_automatically(draft):
    decision = _decide(_auto_config(), draft=draft)
    assert decision.decision == gate.ROUTE_TO_REVIEW
    assert "output_forbidden_promise" in decision.failed_checks


def test_ordinary_service_information_still_releases():
    decision = _decide(_auto_config(), draft="We offer an initial consultation. Ask the practice.")
    assert decision.decision == gate.RELEASE_AUTOMATIC


@pytest.mark.parametrize("request_text", [
    "I want to t e r m i n a t e it", "TERMINATE", "ter\u200bminate", "Ｔｅｒｍｉｎａｔｅ",
])
def test_escalation_keywords_survive_spacing_case_and_lookalike_forms(request_text):
    decision = _decide(_auto_config({"type": "keyword", "value": "terminate"}),
                       request=request_text)
    assert decision.decision == gate.ROUTE_TO_REVIEW
