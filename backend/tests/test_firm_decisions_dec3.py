# ruff: noqa: F811 - pytest injects the imported shared fixtures by name.
"""Decisions from the 2 December manual test: the Reviewer role, prepare_only
merged into review, structured fees and verification decision notices."""
import json
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.identity import AgentIdentity, Membership, User
from app.models.notification import OBJ_VERIFICATION, VERIFICATION_DECIDED, InAppNotification
from app.models.professional import AgentConfiguration
from app.services import agent_builder, firm_fees, firm_invitations, firm_service, notifications
from app.services import professional_service as svc
from app.services import release_gate as gate
from app.services.builder_contract import ConfigPatch
from tests.conftest import requires_pg
from tests.test_agent_builder import act, complete, setup
from tests.test_api_professional import client  # noqa: F401

# --- Reviewer role --------------------------------------------------------------


def test_reviewer_only_reviews_and_earlier_bundles_keep_their_names():
    assert firm_invitations.role_label("review") == "Reviewer"
    assert firm_invitations.role_label(
        "conflict_screen,connect,edit,manage_budget,manage_team,publish,review") == "Admin"
    # Saved while Reviewer briefly included clearing conflict checks, and Admin before it did.
    assert firm_invitations.role_label("conflict_screen,review") == "Reviewer"
    assert firm_invitations.role_label(
        "connect,edit,manage_budget,manage_team,publish,review") == "Admin"
    assert firm_invitations.role_label("edit,publish") == "Custom role"
    assert "conflict_screen" in firm_service.ADMIN_PERMISSIONS


# --- prepare_only reads as review ------------------------------------------------


@pytest.mark.parametrize("said", ["prepare only", "prepare_only", "Prepare Only"])
def test_a_new_prepare_only_choice_is_stored_as_review(said):
    assert agent_builder.interpret("service_mode", said) == "human_required"
    assert agent_builder.interpret("review_mode", said) == "human_required"


def test_builder_questions_no_longer_offer_prepare_only():
    assert all("prepare only" not in q.lower() for q in agent_builder.FIELDS.values())
    with pytest.raises(svc.PublicationError, match="human review or prohibited"):
        agent_builder.interpret("review_mode", "automatic")


def test_a_proposed_prepare_only_mode_is_stored_as_review():
    patch = ConfigPatch(service_mode="prepare_only", review_mode="prepare_only")
    assert (patch.service_mode, patch.review_mode) == ("human_required", "human_required")
    assert ConfigPatch(service_mode="automatic").service_mode == "automatic"


def test_an_existing_prepare_only_configuration_still_routes_to_review():
    config = AgentConfiguration(action_modes='{"service_query":"prepare_only"}')
    assert gate.resolve_mode(config, "service_query") in ("prepare_only", "human_required")
    # Narrowing a live prepare_only to human review is allowed: they rank the same.
    assert (agent_builder._MODE_RANK["prepare_only"]
            == agent_builder._MODE_RANK["human_required"])


# --- Structured fees in the release gate ---------------------------------------------


def _fee_ctx(config, draft):
    return gate.ReleaseContext(
        request_type="service_query", jurisdiction="j", practice_area="p",
        request_text="q", draft_text=draft, cited_ids=gate.extract_cited_ids(draft),
        confirmed_fees=gate.confirmed_fee_amounts(config),
    )


def _fees(*items) -> str:
    return firm_fees.canonical([firm_fees.Fee.model_validate(i) for i in items])


def test_structured_fees_match_common_formats_in_the_same_currency():
    config = AgentConfiguration(
        approved_services="Contract review and consultations.",
        fees=_fees({"amount": "25000", "label": "First consultation"},
                   {"amount": "1500.50", "currency": "usd"}),
    )
    for draft in ("Our first consultation fee is ₦25,000.",
                  "The consultation fee is NGN 25,000.",
                  "The consultation fee is 25,000 naira.",
                  "The consultation fee is ₦25k.",
                  "The consultation fee is 25k naira.",
                  "Our rate is $1,500.50."):
        assert gate.output_failures(_fee_ctx(config, draft)) == (), draft
    for draft in ("Our consultation fee is $25,000.",
                  "Our consultation fee is ₦30,000.",
                  "Our consultation fee is ₦25,500."):
        assert gate.output_failures(_fee_ctx(config, draft)) == ("output_unconfirmed_fee",), draft


def test_the_published_text_still_confirms_fees_without_structured_ones():
    config = AgentConfiguration(approved_services="Initial consultation: ₦25k.")
    assert gate.output_failures(_fee_ctx(config, "The consultation fee is ₦25,000.")) == ()
    assert gate.confirmed_fee_amounts(AgentConfiguration(approved_services="")) == frozenset()


def test_malformed_stored_fees_are_ignored_not_fatal():
    config = AgentConfiguration(approved_services="", fees='[{"amount": "x"}, 7, "nope"]')
    assert gate.confirmed_fee_amounts(config) == frozenset()
    assert firm_fees.parse("not json") == []


def test_fee_input_is_checked_and_stored_plainly():
    fee = firm_fees.Fee.model_validate({"amount": "25000.00", "currency": " ngn ",
                                        "label": "  First   consultation "})
    assert (fee.amount, fee.currency) == (Decimal("25000.00"), "NGN")
    assert fee.label == "First consultation"
    assert json.loads(firm_fees.canonical([fee])) == [
        {"amount": "25000", "currency": "NGN", "label": "First consultation"}]
    assert firm_fees.describe([fee]) == "First consultation: NGN 25,000"
    for bad in ({"amount": "0"}, {"amount": "-5"}, {"amount": "1", "currency": "N1"},
                {"amount": "1", "currency": "naira"}, {"amount": "1.234"}):
        with pytest.raises(ValueError):
            firm_fees.Fee.model_validate(bad)
    with pytest.raises(ValueError):
        firm_fees.canonical([fee] * 6)


def test_empty_fees_keep_existing_content_hashes():
    config = AgentConfiguration(display_name="X", allowed_jurisdictions="j", practice_areas="p",
                                approved_services="s", approved_faqs="[]", intake_questions="[]",
                                action_modes="{}", escalation_triggers="[]",
                                availability_message="", fees="[]")
    before = svc.compute_base_content_hash(config)
    config.fees = _fees({"amount": "25000"})
    assert svc.compute_base_content_hash(config) != before


async def test_firm_configuration_context_names_the_confirmed_fees():
    from app.llm.mock_provider import MockProvider
    from app.services.professional_agent import _generate_scoped_reply

    config = AgentConfiguration(approved_services="Consultations", approved_faqs="[]",
                                intake_questions="[]", allowed_jurisdictions="Lagos",
                                availability_message="Weekdays",
                                fees=_fees({"amount": "25000", "label": "First consultation"}))
    provider = MockProvider()
    seen: list[str] = []
    real = provider.complete

    async def capture(messages, **kwargs):
        seen.extend(m.content for m in messages if m.role == "system")
        return await real(messages, **kwargs)

    provider.complete = capture  # type: ignore[method-assign]
    await _generate_scoped_reply(provider, config, "How much?")
    assert any("Confirmed fees: First consultation: NGN 25,000" in text for text in seen)


# --- Fees through the builder -----------------------------------------------------


@requires_pg
async def test_fees_are_proposed_confirmed_simulated_and_carried_into_the_version(client, session):
    headers, profile, draft = await setup(client)
    draft = await complete(client, headers, profile, draft)
    fees = [{"amount": "25,000", "currency": "NGN", "label": "First consultation"}]
    # Amounts are numbers; "25,000" is refused at the door.
    refused = await act(client, headers, profile, draft, "say", field="fees", fees=fees)
    assert refused.status_code == 422
    fees[0]["amount"] = "25000"
    proposed = await act(client, headers, profile, draft, "say", field="fees", fees=fees)
    assert proposed.status_code == 200, proposed.text
    body = proposed.json()
    assert body["candidate"]["field"] == "fees" and "fees" not in body["values"]
    assert body["conversation"][-2]["text"] == "First consultation: NGN 25,000"
    confirmed = await act(client, headers, profile, body, "confirm")
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert json.loads(body["values"]["fees"]) == [
        {"amount": "25000", "currency": "NGN", "label": "First consultation"}]
    assert body["missing"] == []
    simulated = await act(client, headers, profile, body, "simulate")
    assert simulated.status_code == 200, simulated.text
    config = await session.get(AgentConfiguration, simulated.json()["config"]["id"])
    assert config is not None
    await session.refresh(config)
    assert json.loads(config.fees)[0]["amount"] == "25000"
    assert ("ngn", "25000") in gate.confirmed_fee_amounts(config)
    # Six fees are too many; "say" without fees for the fees field is refused.
    too_many = await act(client, headers, profile, simulated.json(), "say", field="fees",
                         fees=[{"amount": str(i + 1)} for i in range(6)])
    assert too_many.status_code == 422
    missing = await act(client, headers, profile, simulated.json(), "say", field="fees")
    assert missing.status_code in (409, 422)


# --- Verification decision notices -------------------------------------------------


async def _user(session, name: str) -> User:
    user = User(auth_subject="auth_" + uuid.uuid4().hex, display_name=name)
    session.add(user)
    await session.flush()
    return user


@requires_pg
@pytest.mark.parametrize("approve", [True, False])
async def test_a_verification_decision_notifies_publishers_and_team_managers(session, approve):
    founder = await _user(session, "Founder")
    org = await firm_service.create(session, user_id=founder.id, name="Hale LLP")
    manager, reviewer, outsider = [await _user(session, n) for n in ("M", "R", "O")]
    session.add_all([
        Membership(user_id=manager.id, organisation_id=org.id, role="staff",
                   permissions="manage_team", status="active"),
        Membership(user_id=reviewer.id, organisation_id=org.id, role="staff",
                   permissions="review,conflict_screen", status="active"),
    ])
    await session.commit()
    profile = await svc.create_profile(session, owner_user_id=founder.id, display_name="Hale LLP",
                                       jurisdictions=["Lagos"], practice_areas=["p"],
                                       languages=["en"], organisation_id=org.id)
    record = await svc.submit_verification_evidence(
        session, profile_id=profile.id, owner_user_id=founder.id,
        check_type="bar_membership", evidence_reference="NBA/1")
    await svc.decide_verification(session, verification_id=record.id, operator_subject="ops",
                                  approve=approve, expires_at=None,
                                  reason=None if approve else "The number didn't match.")
    rows = (await session.execute(select(InAppNotification).where(
        InAppNotification.object_id == record.id))).scalars().all()
    assert sorted(r.principal_id for r in rows) == sorted([founder.id, manager.id])
    status = "verification_approved" if approve else "verification_rejected"
    assert {(r.notification_type, r.object_type, r.status_code) for r in rows} == {
        (VERIFICATION_DECIDED, OBJ_VERIFICATION, status)}
    # Shown to them, content-free; not to a reviewer-only member or a stranger.
    items, unread = await notifications.list_notifications(session, user_id=manager.id)
    assert unread == 1 and items[0]["type"] == VERIFICATION_DECIDED
    assert items[0]["display_label"] == notifications.SAFE_STATUS_LABELS[status]
    assert "match" not in json.dumps(items)
    for other in (reviewer, outsider):
        assert await notifications.authorize_notification_object(
            session, user_id=other.id, object_type=OBJ_VERIFICATION, object_id=record.id) is None
    # Losing the permission hides the notice.
    member = (await session.execute(select(Membership).where(
        Membership.user_id == manager.id))).scalar_one()
    member.permissions = "review"
    await session.commit()
    assert (await notifications.list_notifications(session, user_id=manager.id))[0] == []


@requires_pg
async def test_an_individual_lawyers_decision_notifies_the_owner(session):
    owner = await _user(session, "Lawyer")
    agent = AgentIdentity(agent_type="lawyer", owner_user_id=owner.id, display_name="X assistant")
    session.add(agent)
    await session.commit()
    profile = await svc.create_profile(session, owner_user_id=owner.id, agent_id=agent.id,
                                       display_name="X", jurisdictions=["j"],
                                       practice_areas=["p"], languages=["en"])
    record = await svc.submit_verification_evidence(
        session, profile_id=profile.id, owner_user_id=owner.id, check_type="bar",
        evidence_reference="d")
    await svc.decide_verification(session, verification_id=record.id, operator_subject="ops",
                                  approve=True, expires_at=None)
    items, _ = await notifications.list_notifications(session, user_id=owner.id)
    assert [i["status_code"] for i in items] == ["verification_approved"]
