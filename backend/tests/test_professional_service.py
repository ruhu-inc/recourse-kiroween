"""R04/R05/R16: profile, config versioning, publication rules.

Publication is immutable + authorised + verified. Editing creates a new version;
publishing supersedes the prior published version; unverified or unauthorised
publication fails closed.
"""
import uuid

import pytest

from app.models.identity import AgentIdentity, User
from app.models.professional import Verification
from app.services import professional_service as svc
from tests.conftest import requires_pg

pytestmark = requires_pg


async def _pro(session):
    u = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="Lawyer")
    session.add(u)
    await session.flush()
    a = AgentIdentity(agent_type="lawyer", owner_user_id=u.id, display_name="Firm agent")
    session.add(a)
    await session.commit()
    return u, a


def _draft(label="", **overrides) -> svc.ConfigDraft:
    """A configuration for the "X" / ["j"] / ["p"] profile these tests create.
    Publication requires the profile's verified name and scope; `label` only
    makes one version's content differ from another's."""
    fields = dict(
        display_name="X", allowed_jurisdictions=["j"], practice_areas=["p"],
        approved_services=f"Contract review and consultation {label}".strip(),
        action_modes='{"service_query": "automatic", "review_request": "human_required"}',
    )
    return svc.ConfigDraft(**{**fields, **overrides})


async def _verify(session, profile_id):
    session.add(Verification(
        profile_id=profile_id, check_type="bar_membership", reviewer="ops",
        state="verified", checked_at="2026-10-31", expires_at="2027-10-31",
    ))
    await session.commit()


async def test_create_profile_and_draft_config(session):
    u, a = await _pro(session)
    profile = await svc.create_profile(
        session, owner_user_id=u.id, agent_id=a.id, display_name="Jane Doe Law",
        jurisdictions=["configured_jurisdiction"], practice_areas=["services_contract"],
        languages=["en"],
    )
    config = await svc.draft_configuration(
        session, profile_id=profile.id, owner_user_id=u.id, agent_id=a.id, draft=_draft(),
    )
    assert config.version == 1
    assert config.status == svc.DRAFT


async def test_editing_creates_new_version(session):
    u, a = await _pro(session)
    profile = await svc.create_profile(
        session, owner_user_id=u.id, agent_id=a.id, display_name="X", jurisdictions=["j"],
        practice_areas=["p"], languages=["en"],
    )
    c1 = await svc.draft_configuration(session, profile_id=profile.id, owner_user_id=u.id,
                                       agent_id=a.id, draft=_draft("v1"))
    c2 = await svc.draft_configuration(session, profile_id=profile.id, owner_user_id=u.id,
                                       agent_id=a.id, draft=_draft("v2"))
    assert c1.version == 1 and c2.version == 2
    assert c1.id != c2.id  # new row, old one untouched


async def test_publish_requires_verification(session):
    from tests.conftest import governed_publish_service

    u, a = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id, display_name="X",
                                       jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    view, config = await governed_publish_service(
        session, profile_id=profile.id, user_id=u.id, services="Contract review",
        service_mode="automatic", review_mode="human_required", publish=False,
    )
    # Unverified -> fails closed.
    with pytest.raises(svc.PublicationError, match="not verified"):
        await svc.publish_configuration(
            session, config_id=config.id, owner_user_id=u.id, expected_hash=view["values_hash"],
        )
    # Verify, then publish succeeds.
    await _verify(session, profile.id)
    published = await svc.publish_configuration(
        session, config_id=config.id, owner_user_id=u.id, expected_hash=view["values_hash"],
    )
    assert published.status == svc.PUBLISHED
    assert published.published_by_user_id == u.id


async def test_publishing_supersedes_previous(session):
    from tests.conftest import governed_publish_service

    u, a = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id, display_name="X",
                                       jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    await _verify(session, profile.id)
    _, c1 = await governed_publish_service(
        session, profile_id=profile.id, user_id=u.id, services="Contract review v1",
        service_mode="automatic", review_mode="human_required", publish=True,
    )
    _, c2 = await governed_publish_service(
        session, profile_id=profile.id, user_id=u.id, services="Contract review v2",
        service_mode="automatic", review_mode="human_required", publish=True,
    )
    live = await svc.published_configuration(session, profile.id)
    assert live is not None and live.id == c2.id  # only the latest is published
    await session.refresh(c1)
    assert c1.status == svc.REVOKED  # previous superseded


async def test_other_pro_cannot_publish(session):
    from tests.conftest import governed_publish_service

    u, a = await _pro(session)
    attacker, _ = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id, display_name="X",
                                       jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    await _verify(session, profile.id)
    view, config = await governed_publish_service(
        session, profile_id=profile.id, user_id=u.id, publish=False,
    )
    with pytest.raises(svc.OwnershipError):
        await svc.publish_configuration(
            session, config_id=config.id, owner_user_id=attacker.id,
            expected_hash=view["values_hash"],
        )


async def test_owner_evidence_is_pending_not_verified(session):
    """R04/FR17: owner-submitted evidence is pending, never verified."""
    u, a = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id, display_name="X",
                                       jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    record = await svc.submit_verification_evidence(
        session, profile_id=profile.id, owner_user_id=u.id,
        check_type="bar_membership", evidence_reference="doc1",
    )
    assert record.state == "pending"
    assert await svc.is_verified(session, profile.id) is False  # not verified yet


async def test_operator_decision_verifies(session):
    u, a = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id, display_name="X",
                                       jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    rec = await svc.submit_verification_evidence(
        session, profile_id=profile.id, owner_user_id=u.id,
        check_type="bar", evidence_reference="d",
    )
    await svc.decide_verification(session, verification_id=rec.id,
                                  operator_subject="ops_sub", approve=True,
                                  expires_at="2027-10-31")
    assert await svc.is_verified(session, profile.id) is True


async def test_expired_verification_does_not_count(session):
    u, a = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id, display_name="X",
                                       jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    rec = await svc.submit_verification_evidence(session, profile_id=profile.id,
                                                 owner_user_id=u.id, check_type="bar",
                                                 evidence_reference="d")
    # An approval cannot be given an expiry that has already passed...
    with pytest.raises(svc.VerificationStateError):
        await svc.decide_verification(session, verification_id=rec.id,
                                      operator_subject="ops", approve=True,
                                      expires_at="2020-01-01")
    # ...and a verification whose expiry has since passed no longer counts.
    await svc.decide_verification(session, verification_id=rec.id,
                                  operator_subject="ops", approve=True,
                                  expires_at="2027-10-31")
    rec.expires_at = "2020-01-01"
    await session.commit()
    assert await svc.is_verified(session, profile.id) is False  # expired



async def test_profile_without_agent_provisions_a_lawyer_agent(session):
    """Fix 4: a profile is always bound to a professional (not personal) agent."""
    from app.models.identity import AgentIdentity
    u, _ = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, display_name="Solo",
                                       jurisdictions=["j"], practice_areas=["p"],
                                       languages=["en"])
    agent = await session.get(AgentIdentity, profile.agent_id)
    assert agent.agent_type == "lawyer"
    assert agent.owner_user_id == u.id


async def test_personal_agent_cannot_back_a_profile(session):
    from app.models.identity import AgentIdentity, User
    u = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="U")
    session.add(u)
    await session.flush()
    personal = AgentIdentity(agent_type="personal", owner_user_id=u.id, display_name="PA")
    session.add(personal)
    await session.commit()
    with pytest.raises(svc.OwnershipError, match="lawyer or firm"):
        await svc.create_profile(session, owner_user_id=u.id, agent_id=personal.id,
                                 display_name="X", jurisdictions=["j"],
                                 practice_areas=["p"], languages=["en"])


async def test_config_must_use_profile_agent(session):
    u, a = await _pro(session)
    _, other = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id,
                                       display_name="X", jurisdictions=["j"],
                                       practice_areas=["p"], languages=["en"])
    with pytest.raises(svc.OwnershipError, match="profile's professional agent"):
        await svc.draft_configuration(session, profile_id=profile.id, owner_user_id=u.id,
                                      agent_id=other.id, draft=_draft())


async def test_firm_profile_requires_publish_membership(session):
    from app.models.identity import Membership, Organisation
    u, _ = await _pro(session)
    org = Organisation(name="Firm LLP", org_type="firm")
    session.add(org)
    await session.flush()
    session.add(Membership(user_id=u.id, organisation_id=org.id, role="associate",
                           permissions="review"))
    await session.commit()
    with pytest.raises(svc.OwnershipError, match="organisation"):
        await svc.create_profile(session, owner_user_id=u.id, organisation_id=org.id,
                                 display_name="Firm", jurisdictions=["j"],
                                 practice_areas=["p"], languages=["en"])


async def test_publish_without_coverage_is_refused(session):
    """Publishing a verified config with NO simulation coverage is refused with
    typed code `coverage_required`."""
    from sqlalchemy import delete

    from app.models.professional import AgentCoverageRecord
    from tests.conftest import governed_publish_service

    u, a = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id, display_name="X",
                                       jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    await _verify(session, profile.id)
    view, config = await governed_publish_service(
        session, profile_id=profile.id, user_id=u.id, publish=False,
    )
    await session.execute(
        delete(AgentCoverageRecord).where(AgentCoverageRecord.config_id == config.id)
    )
    await session.commit()
    with pytest.raises(svc.PublicationError) as exc_info:
        await svc.publish_configuration(
            session, config_id=config.id, owner_user_id=u.id, expected_hash=view["values_hash"],
        )
    assert exc_info.value.code == "coverage_required"


async def test_coverage_invalidated_by_config_change(session):
    """Simulating, then editing the config content, makes the old coverage stale
    (the content hash moves) so the EDITED version cannot publish on it."""
    from tests.conftest import governed_publish_service

    u, a = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id, display_name="X",
                                       jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    await _verify(session, profile.id)
    view, config = await governed_publish_service(
        session, profile_id=profile.id, user_id=u.id, services="Contract review", publish=False,
    )
    # Mutate a gated field on the (still draft) config: the stored hash no longer
    # matches the coverage record's hash.
    config.approved_services = "A different approved service scope"
    await session.commit()
    assert await svc.matching_coverage(session, config) is None
    with pytest.raises(svc.PublicationError):
        await svc.publish_configuration(
            session, config_id=config.id, owner_user_id=u.id, expected_hash=view["values_hash"],
        )
    # Re-confirm and re-simulate through the governed builder -> publish ok.
    _, published = await governed_publish_service(
        session, profile_id=profile.id, user_id=u.id,
        services="A different approved service scope", publish=True,
    )
    assert published.status == svc.PUBLISHED


async def test_simulation_runs_real_gate_scenarios(session):
    u, a = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id, display_name="X",
                                       jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    config = await svc.draft_configuration(session, profile_id=profile.id, owner_user_id=u.id,
                                           agent_id=a.id, draft=_draft())
    record = await svc.simulate_configuration(session, config_id=config.id, owner_user_id=u.id)
    assert record.scenarios_total > 0
    assert record.result == "passed"
    assert record.config_hash == svc.compute_content_hash(config)


@pytest.mark.parametrize("overrides, reason", [
    ({"display_name": "Another Chambers"}, "name"),
    ({"allowed_jurisdictions": "j,elsewhere"}, "jurisdictions"),
    ({"allowed_jurisdictions": ""}, "jurisdictions"),
    ({"practice_areas": "unverified_area"}, "practice areas"),
    ({"practice_areas": ""}, "practice areas"),
])
async def test_publication_keeps_the_verified_name_and_scope(session, overrides, reason):
    """Clients see the published name and scope beside "verified": a configuration
    cannot publish a different identity or out-of-scope jurisdictions/practice areas."""
    u, a = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id, display_name="X",
                                       jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    await _verify(session, profile.id)
    config = await svc.draft_configuration(session, profile_id=profile.id, owner_user_id=u.id,
                                           agent_id=a.id, draft=_draft())
    for k, v in overrides.items():
        setattr(config, k, v)
    with pytest.raises(svc.PublicationError, match=reason):
        svc._require_verified_identity(profile, config)
    assert await svc.published_configuration(session, profile.id) is None


async def test_an_agent_may_serve_part_of_the_verified_scope(session):
    from tests.conftest import governed_publish_service

    u, a = await _pro(session)
    profile = await svc.create_profile(session, owner_user_id=u.id, agent_id=a.id, display_name="X",
                                       jurisdictions=["j", "k"], practice_areas=["p", "q"],
                                       languages=["en"])
    await _verify(session, profile.id)
    _, published = await governed_publish_service(
        session, profile_id=profile.id, user_id=u.id,
        scope_override={"jurisdictions": ["k"], "practice_areas": ["p", "q"]},
        publish=True,
    )
    assert published.status == svc.PUBLISHED
    assert published.allowed_jurisdictions == "k"
