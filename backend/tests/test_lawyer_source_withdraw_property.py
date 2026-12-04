"""Property: only the people with a stake in a lawyer-added source may restrict
or withdraw it (legal-research Requirement 23.6 and 23.7, matter isolation).

The rule: the matter owner, or an active verified professional who submitted or
verified that source AND still holds a current conflict clearance plus the
client's substantive consent on the matter. A verified professional with no
connection to the matter, or with clearance and consent but no part in this
source, must get the same 404 as a stranger, and the source text must survive
the refusal. Withdrawing clears the
text, so a wrong "yes" destroys the client's evidence.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.models.identity import AgentIdentity, User
from app.models.inquiry import Inquiry
from app.models.lawyer_sources import LawyerAddedSourceVersion
from app.models.professional import LawyerProfile, Verification
from app.services import lawyer_sources as svc
from app.services import screening
from tests.conftest import clear_screening, requires_pg

ACTORS = (
    "owner",
    "submitter",
    "verifier",
    "unrelated_lawyer",
    "screened_bystander",
    "unverified_user",
    "other_client",
)


async def _user(session: Any, name: str) -> User:
    user = User(auth_subject=f"pbt_{uuid.uuid4().hex[:12]}", display_name=name)
    session.add(user)
    await session.flush()
    return user


async def _verified_lawyer(session: Any, name: str) -> tuple[User, AgentIdentity]:
    user = await _user(session, name)
    agent = AgentIdentity(
        owner_user_id=user.id, agent_type="lawyer", display_name=name, status="active"
    )
    session.add(agent)
    await session.flush()
    profile = LawyerProfile(
        owner_user_id=user.id,
        agent_id=agent.id,
        display_name=name,
        jurisdictions=["NG"],
        practice_areas=["contract"],
        languages=["en"],
        publication_state="published",
    )
    session.add(profile)
    await session.flush()
    session.add(
        Verification(
            profile_id=profile.id,
            check_type="bar_roll",
            evidence_reference=f"bar-roll-{uuid.uuid4().hex[:6]}",
            reviewer="operator-sub-1",
            state="verified",
            checked_at=datetime.now(UTC).date().isoformat(),
            expires_at=(datetime.now(UTC) + timedelta(days=365)).date().isoformat(),
        )
    )
    await session.flush()
    return user, agent


async def _grant_access(session: Any, *, matter_id: str, owner_id: str, agent_id: str) -> None:
    """Human conflict clearance plus the client's separate substantive consent."""
    await clear_screening(
        session, matter_id=matter_id, owner_user_id=owner_id, recipient_agent_id=agent_id
    )
    preview = await screening.preview_substantive_consent(
        session, user_id=owner_id, matter_id=matter_id, recipient_agent_id=agent_id,
        purpose="case_review",
    )
    await screening.create_substantive_consent(
        session, user_id=owner_id, matter_id=matter_id, recipient_agent_id=agent_id,
        screening_id=preview["screening_id"],
        screening_revision=preview["screening_revision"],
        purpose="case_review", package_hash=preview["package_hash"],
    )
    await session.commit()


@requires_pg
@pytest.mark.asyncio
@settings(
    max_examples=30,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    actor=st.sampled_from(ACTORS),
    target_state=st.sampled_from(["restricted", "withdrawn"]),
    verified_first=st.booleans(),
)
async def test_property_only_stakeholders_restrict_or_withdraw(
    session: Any, actor: str, target_state: str, verified_first: bool
) -> None:
    owner = await _user(session, "Client")
    matter = Inquiry(owner_user_id=owner.id, topic="contract", jurisdiction="NG")
    session.add(matter)
    await session.flush()
    submitter, submitter_agent = await _verified_lawyer(session, "Submitting Lawyer")
    verifier, verifier_agent = await _verified_lawyer(session, "Verifying Lawyer")
    unrelated, _unrelated_agent = await _verified_lawyer(session, "Unrelated Lawyer")
    bystander, bystander_agent = await _verified_lawyer(session, "Screened Bystander")
    unverified = await _user(session, "Unverified User")
    other_client = await _user(session, "Other Client")
    actor_ids = {
        "owner": owner.id,
        "submitter": submitter.id,
        "verifier": verifier.id,
        "unrelated_lawyer": unrelated.id,
        "screened_bystander": bystander.id,
        "unverified_user": unverified.id,
        "other_client": other_client.id,
    }
    matter_id = matter.id
    owner_id = owner.id
    await session.commit()
    for agent in (submitter_agent, verifier_agent, bystander_agent):
        await _grant_access(session, matter_id=matter_id, owner_id=owner_id, agent_id=agent.id)

    nonce = uuid.uuid4().hex[:8]
    source, version, _ = await svc.create_candidate(
        session,
        matter_id=matter_id,
        actor_user_id=actor_ids["submitter"],
        client_request_id=f"cand-{nonce}",
        title="Evidence Act s.84",
        source_kind="pasted_law",
        text="Section 84(1): Computer-generated statements require a certificate.",
        jurisdiction="NG",
        scope_label="electronic evidence",
    )
    await session.commit()

    if verified_first:
        version, _receipt, _ = await svc.verify_version(
            session,
            source_id=source.id,
            version_id=version.id,
            actor_user_id=actor_ids["verifier"],
            expected_revision=version.revision,
            client_request_id=f"ver-{nonce}",
            provenance="Official Gazette",
            authority="Federal Act",
            jurisdiction="NG",
            relevant_date_status="in_force",
            currentness_state="in_force",
        )
        await session.commit()

    # The verifier has a stake only once they have actually verified this version.
    allowed = actor in ("owner", "submitter") or (actor == "verifier" and verified_first)

    # Read everything needed before the call: a rollback expires loaded rows.
    version_id, source_id = version.id, source.id
    text_before = version.text
    revision = version.revision
    try:
        await svc.restrict_or_withdraw_version(
            session,
            source_id=source_id,
            version_id=version_id,
            actor_user_id=actor_ids[actor],
            expected_revision=revision,
            target_state=target_state,
            reason="property test",
        )
        await session.commit()
        succeeded = True
    except svc.LawyerSourceNotFound:
        await session.rollback()
        succeeded = False

    assert succeeded == allowed, f"{actor} {'was let through' if succeeded else 'was refused'}"

    session.expire_all()
    row = await session.get(LawyerAddedSourceVersion, version_id)
    assert row is not None
    if not allowed:
        # A refusal changes nothing: same revision, text intact.
        assert row.revision == revision
        assert row.text == text_before
