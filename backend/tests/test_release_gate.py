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


def test_prepare_only_goes_to_review_never_automatic():
    config = AgentConfiguration(action_modes='{"service_query":"prepare_only"}')
    decision = gate.evaluate(config, gate.ReleaseContext(
        request_type="service_query", jurisdiction="j", practice_area="p",
        request_text="q", draft_text="a draft",
    ), autonomous_release_enabled=True)
    assert decision.decision == gate.ROUTE_TO_REVIEW
    assert decision.mode == gate.PREPARE_ONLY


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
    "We guarantee a good result.",
    "Success is guaranteed.",
])
def test_paraphrased_promises_are_not_released_automatically(draft):
    decision = _decide(_auto_config(), draft=draft)
    assert decision.decision == gate.ROUTE_TO_REVIEW
    assert "output_forbidden_promise" in decision.failed_checks


@pytest.mark.parametrize("draft", [
    "Our fee is $500 for this.",
    "The retainer would be £2,000 upfront.",
    "Our fees are ₦150,000 per hour.",
    "A first consultation costs 25,000 naira.",
    "We charge a flat fee.",
])
def test_invented_fees_are_not_released_automatically(draft):
    decision = _decide(_auto_config(), draft=draft)
    assert decision.decision == gate.ROUTE_TO_REVIEW
    assert "output_unconfirmed_fee" in decision.failed_checks


def _fee_ctx(config, draft):
    return gate.ReleaseContext(
        request_type="service_query", jurisdiction="j", practice_area="p",
        request_text="q", draft_text=draft, cited_ids=gate.extract_cited_ids(draft),
        confirmed_fees=gate.confirmed_fee_amounts(config),
    )


def test_fees_matching_the_firms_published_fees_are_allowed():
    config = AgentConfiguration(
        approved_services="Initial consultation: 25,000 naira. Contract review fee ₦150,000.",
        approved_faqs=json.dumps([{"id": "f1", "question": "Fees?",
                                   "answer": "Our hourly rate is 40000."}]),
    )
    for draft in ("A first consultation costs 25,000 naira.",
                  "A first consultation costs ₦25,000.",
                  "Contract review has a fee of NGN 150,000.",
                  "Our hourly rate is ₦40,000."):
        assert gate.output_failures(_fee_ctx(config, draft)) == (), draft
    # A different amount, or the same amount in another currency, is still invented.
    for draft in ("A first consultation costs ₦30,000.",
                  "A first consultation costs $25,000."):
        assert gate.output_failures(_fee_ctx(config, draft)) == ("output_unconfirmed_fee",), draft


def test_a_firm_members_own_words_skip_the_ai_promise_and_fee_checks():
    config = AgentConfiguration()
    text = "A first consultation with us costs 25,000 naira. We will represent you."
    assert gate.output_failures(_fee_ctx(config, text))
    assert gate.human_output_failures(_fee_ctx(config, text)) == ()
    # Structural checks still apply to people too.
    assert gate.human_output_failures(_fee_ctx(config, "  ")) == ("output_empty",)
    assert gate.human_output_failures(_fee_ctx(config, "See [[src:secret]].")) == (
        "output_unresolved_citation",)
    assert "published services" in gate.check_message(("output_unconfirmed_fee",))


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
