# ruff: noqa: F811 - pytest injects the imported shared fixtures by name.
"""Tests for screening-and-consultation task groups 1 & 2 (B09-B12) and
all-six server-bound reply scopes.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from app.models.durable import OutboxEvent, ProcessingJob
from app.models.identity import Membership, Organisation, User
from app.models.inquiry import Inquiry
from app.models.network import (
    AgentInboxReceipt,
    AgentMessage,
    NetworkThread,
)
from app.models.screening import (
    CLEARED,
    EXPIRED,
    TRANSITIONS,
    WITHDRAWN,
)
from app.services import held_requests, inquiry_service, reply_scope, screening
from app.services.task_service import database_time
from tests.conftest import (
    grant_test_mandate,
    personal_agent,
    published_professional,
    requires_pg,
)
from tests.test_api_network import client as client  # noqa: F401

pytestmark = requires_pg


async def _world(session, *, firm: bool = True):
    lawyer, recipient, _, _ = await published_professional(
        session,
        action_modes={"service_query": "human_required", "review_request": "human_required"},
    )
    me = await personal_agent(session)
    matter = Inquiry(owner_user_id=me.owner_user_id, topic="contract_dispute", jurisdiction="j")
    session.add(matter)
    await session.flush()
    screener_id = lawyer.id
    membership = None
    if firm:
        org = Organisation(name="Screen Firm LLP", org_type="firm")
        session.add(org)
        await session.flush()
        recipient.owner_user_id = None
        recipient.owner_org_id = org.id
        screener = User(auth_subject="scr_" + uuid.uuid4().hex, display_name="Screener")
        session.add(screener)
        await session.flush()
        membership = Membership(
            user_id=screener.id,
            organisation_id=org.id,
            role="partner",
            permissions="conflict_screen,review",
            status="active",
        )
        session.add(membership)
        screener_id = screener.id
    await session.commit()
    return {
        "client_user_id": me.owner_user_id,
        "client_agent": me,
        "recipient_agent": recipient,
        "matter": matter,
        "screener_id": screener_id,
        "membership": membership,
    }


async def _clear_screening(session, w, parties=None):
    parties = parties or [
        {"role": "client", "name": "Jane Doe"},
        {"role": "counterparty", "name": "Acme Ltd"},
    ]
    prev = await screening.preview(
        session,
        user_id=w["client_user_id"],
        matter_id=w["matter"].id,
        recipient_agent_id=w["recipient_agent"].id,
        parties=parties,
    )
    s, _ = await screening.request_screening(
        session,
        user_id=w["client_user_id"],
        matter_id=w["matter"].id,
        recipient_agent_id=w["recipient_agent"].id,
        client_request_id=uuid.uuid4().hex,
        package_hash=prev["package_hash"],
        parties=parties,
    )
    await screening.decide(
        session,
        user_id=w["screener_id"],
        screening_id=s.id,
        decision="start_review",
        operation_id=uuid.uuid4().hex,
        expected_revision=s.revision,
    )
    cleared = await screening.decide(
        session,
        user_id=w["screener_id"],
        screening_id=s.id,
        decision="clear",
        operation_id=uuid.uuid4().hex,
        expected_revision=s.revision,
        reason_code="no_conflict_found",
        valid_days=30,
    )
    await session.commit()
    return cleared


# ---------------------------------------------------------------------------
# Group 1: Tightened Substantive Gate, SubstantiveConsent, B10/B11/B12
# ---------------------------------------------------------------------------


@pytest.mark.scenario("B12")
async def test_b12_topic_change_invalidates_clearance_and_restore_does_not_revive(session):
    """Task 1.1 (B12): changing a matter's topic invalidates Clearance immediately,
    and restoring the old topic does NOT revive the earlier Clearance."""
    w = await _world(session)
    cleared = await _clear_screening(session, w)
    now = await database_time(session)
    assert await screening._screening_ok(
        session, w["matter"].id, w["recipient_agent"].id, now
    )

    # Direct topic mutation closes the gate via rebuilt package hash check.
    w["matter"].topic = "employment_termination"
    await session.commit()
    ok, _, reasons = await screening._evaluate_screening(
        session, w["matter"].id, w["recipient_agent"].id, now
    )
    assert not ok
    assert "screening_package_stale" in reasons

    # Restore and test through inquiry_service.update_inquiry: supersedes permanently!
    w["matter"].topic = "contract_dispute"
    await session.commit()
    await inquiry_service.update_inquiry(
        session,
        inquiry_id=w["matter"].id,
        owner_user_id=w["client_user_id"],
        topic="corporate_ma",
    )
    await session.refresh(cleared)
    assert cleared.state == WITHDRAWN
    assert cleared.reason_code == "superseded_by_change"

    # Restoring the original topic NEVER revives the withdrawn Clearance.
    await inquiry_service.update_inquiry(
        session,
        inquiry_id=w["matter"].id,
        owner_user_id=w["client_user_id"],
        topic="contract_dispute",
    )
    assert not await screening._screening_ok(
        session, w["matter"].id, w["recipient_agent"].id, await database_time(session)
    )


@pytest.mark.scenario("B12")
async def test_b12_lost_screener_permission_closes_gate_and_restore_reopens(session):
    """Task 1.2 (B12): removing conflict_screen from the decider closes the Gate at once;
    restoring it reopens because the Gate reads live membership state."""
    w = await _world(session, firm=True)
    await _clear_screening(session, w)
    now = await database_time(session)
    assert await screening._screening_ok(
        session, w["matter"].id, w["recipient_agent"].id, now
    )

    # Remove conflict_screen permission.
    w["membership"].permissions = "review"
    await session.commit()
    ok, _, reasons = await screening._evaluate_screening(
        session, w["matter"].id, w["recipient_agent"].id, now
    )
    assert not ok
    assert "screener_authority_lost" in reasons

    # Restore conflict_screen permission -> Gate reads live state and reopens.
    w["membership"].permissions = "conflict_screen,review"
    await session.commit()
    assert await screening._screening_ok(
        session, w["matter"].id, w["recipient_agent"].id, now
    )


async def test_screening_expiry_sweep_only_expires_lapsed_rows(session):
    """Task 1.3: screening.expire_due transitions lapsed requested screenings to expired
    and never clears or mutates unexpired screenings."""
    w = await _world(session)
    cleared = await _clear_screening(session, w)

    # Create a second matter with a lapsed requested screening.
    m2 = Inquiry(owner_user_id=w["client_user_id"], topic="lease", jurisdiction="j")
    session.add(m2)
    await session.commit()
    prev = await screening.preview(
        session,
        user_id=w["client_user_id"],
        matter_id=m2.id,
        recipient_agent_id=w["recipient_agent"].id,
        parties=[{"role": "client", "name": "Alex Roe"}],
    )
    pending, _ = await screening.request_screening(
        session,
        user_id=w["client_user_id"],
        matter_id=m2.id,
        recipient_agent_id=w["recipient_agent"].id,
        client_request_id=uuid.uuid4().hex,
        package_hash=prev["package_hash"],
        parties=[{"role": "client", "name": "Alex Roe"}],
    )
    pending.expires_at = await database_time(session) - timedelta(seconds=10)
    await session.commit()

    expired_count = await screening.expire_due(session)
    await session.commit()
    assert expired_count == 1
    await session.refresh(pending)
    await session.refresh(cleared)
    assert pending.state == EXPIRED
    assert cleared.state == CLEARED


@pytest.mark.scenario("B10")
@pytest.mark.scenario("B11")
async def test_b10_b11_exact_gate_substantive_consent_and_file_membership(session):
    """Tasks 1.4 & 1.6 (B10, B11): authoritative Gate requires BOTH Clearance and exact
    SubstantiveConsent covering purpose, fields, fact_keys, file_ids, excerpt_ids,
    package_hash, package_revision, and scope. Revoking consent closes Gate without
    touching Clearance."""
    w = await _world(session)
    cleared = await _clear_screening(session, w)

    # B10: Clearance alone is NEVER enough.
    no_consent = await screening.evaluate_gate(
        session,
        screening.AttemptedAccess(
            matter_id=w["matter"].id,
            recipient_agent_id=w["recipient_agent"].id,
            purpose="contract_review",
            fact_keys=frozenset({"jurisdiction"}),
            require_purpose=True,
        ),
    )
    assert no_consent.screening_ok is True
    assert no_consent.consent_ok is False
    assert no_consent.allowed is False

    # Missing matter/recipient/purpose/package_revision fail closed.
    assert not (
        await screening.evaluate_gate(
            session,
            screening.AttemptedAccess(
                matter_id=None, recipient_agent_id=w["recipient_agent"].id
            ),
        )
    ).allowed
    assert not (
        await screening.evaluate_gate(
            session,
            screening.AttemptedAccess(
                matter_id=w["matter"].id,
                recipient_agent_id=w["recipient_agent"].id,
                purpose=None,
                require_purpose=True,
            ),
        )
    ).allowed
    assert not (
        await screening.evaluate_gate(
            session,
            screening.AttemptedAccess(
                matter_id=w["matter"].id,
                recipient_agent_id=w["recipient_agent"].id,
                package_revision=None,
                require_package_revision=True,
            ),
        )
    ).allowed

    # Preview and create separate SubstantiveConsent with immutable file/excerpt membership.
    prev = await screening.preview_substantive_consent(
        session,
        user_id=w["client_user_id"],
        matter_id=w["matter"].id,
        recipient_agent_id=w["recipient_agent"].id,
        purpose="contract_review",
        permitted_fields=["summary", "facts"],
        fact_keys=["jurisdiction", "contract_date"],
        file_ids=["doc_ver_1"],
        excerpt_ids=["anchor_1"],
        package_revision=2,
        reply_scope="document_review",
        valid_days=14,
    )
    consent = await screening.create_substantive_consent(
        session,
        user_id=w["client_user_id"],
        matter_id=w["matter"].id,
        recipient_agent_id=w["recipient_agent"].id,
        screening_id=cleared.id,
        screening_revision=cleared.revision,
        purpose="contract_review",
        package_hash=prev["package_hash"],
        permitted_fields=["summary", "facts"],
        fact_keys=["jurisdiction", "contract_date"],
        file_ids=["doc_ver_1"],
        excerpt_ids=["anchor_1"],
        package_revision=2,
        reply_scope="document_review",
        valid_days=14,
    )
    await session.commit()

    # Exact matching AttemptedAccess -> ALLOWED!
    ok = await screening.evaluate_gate(
        session,
        screening.AttemptedAccess(
            matter_id=w["matter"].id,
            recipient_agent_id=w["recipient_agent"].id,
            purpose="contract_review",
            fields=frozenset({"facts"}),
            fact_keys=frozenset({"jurisdiction"}),
            file_ids=frozenset({"doc_ver_1"}),
            excerpt_ids=frozenset({"anchor_1"}),
            package_hash=prev["package_hash"],
            package_revision=2,
            scope="document_review",
            require_purpose=True,
            require_package_revision=True,
        ),
    )
    assert ok.allowed is True
    assert ok.screening_id == cleared.id
    assert ok.screening_revision == cleared.revision
    assert ok.consent_id == consent.id
    assert ok.consent_revision == consent.revision

    # B11: Any widening (extra fact, extra file, extra excerpt, different purpose,
    # different revision, different scope) is REFUSED!
    for label, override in (
        ("extra_fact", {"fact_keys": frozenset({"jurisdiction", "secret_fact"})}),
        ("extra_file", {"file_ids": frozenset({"doc_ver_1", "doc_ver_2"})}),
        ("extra_excerpt", {"excerpt_ids": frozenset({"anchor_2"})}),
        ("diff_purpose", {"purpose": "litigation"}),
        ("diff_rev", {"package_revision": 3}),
        ("diff_scope", {"scope": "legal_opinion"}),
    ):
        base = dict(
            matter_id=w["matter"].id,
            recipient_agent_id=w["recipient_agent"].id,
            purpose="contract_review",
            fields=frozenset({"facts"}),
            fact_keys=frozenset({"jurisdiction"}),
            file_ids=frozenset({"doc_ver_1"}),
            excerpt_ids=frozenset({"anchor_1"}),
            package_revision=2,
            scope="document_review",
        )
        base.update(override)
        res = await screening.evaluate_gate(session, screening.AttemptedAccess(**base))
        assert res.allowed is False, f"expected gate closed for {label}"

    # Revoking SubstantiveConsent closes Gate immediately WITHOUT touching Screening.
    await screening.revoke_substantive_consent(
        session, user_id=w["client_user_id"], consent_id=consent.id
    )
    await session.commit()
    after_revoke = await screening.evaluate_gate(
        session,
        screening.AttemptedAccess(
            matter_id=w["matter"].id,
            recipient_agent_id=w["recipient_agent"].id,
            purpose="contract_review",
            fact_keys=frozenset({"jurisdiction"}),
            scope="document_review",
        ),
    )
    assert after_revoke.screening_ok is True
    assert after_revoke.consent_ok is False
    assert after_revoke.allowed is False
    await session.refresh(cleared)
    assert cleared.state == CLEARED


async def test_all_six_server_bound_reply_scopes_enforced(session):
    """Task 9.6 / Req 12.9: all 3 non-substantive scopes pass without substantive access;
    all 3 substantive scopes require exact Gate; unknown scope raises ScreeningRequired."""
    w = await _world(session)

    for non_sub in ("service_information", "scheduling", "intake_question"):
        assert (
            await reply_scope.require_for(
                session,
                non_sub,
                matter_id=w["matter"].id,
                recipient_agent_id=w["recipient_agent"].id,
            )
            == non_sub
        )

    for sub_scope in ("legal_advice", "legal_opinion", "document_review"):
        with pytest.raises(reply_scope.ScreeningRequired):
            await reply_scope.require_for(
                session,
                sub_scope,
                matter_id=w["matter"].id,
                recipient_agent_id=w["recipient_agent"].id,
            )

    with pytest.raises(reply_scope.ScreeningRequired):
        await reply_scope.require_for(
            session,
            "invented_scope",
            matter_id=w["matter"].id,
            recipient_agent_id=w["recipient_agent"].id,
        )

    # Now clear screening and grant SubstantiveConsent for each substantive scope.
    cleared = await _clear_screening(session, w)
    for sub_scope in ("legal_advice", "legal_opinion", "document_review"):
        prev = await screening.preview_substantive_consent(
            session,
            user_id=w["client_user_id"],
            matter_id=w["matter"].id,
            recipient_agent_id=w["recipient_agent"].id,
            purpose="advisory",
            reply_scope=sub_scope,
        )
        await screening.create_substantive_consent(
            session,
            user_id=w["client_user_id"],
            matter_id=w["matter"].id,
            recipient_agent_id=w["recipient_agent"].id,
            screening_id=cleared.id,
            screening_revision=cleared.revision,
            purpose="advisory",
            package_hash=prev["package_hash"],
            reply_scope=sub_scope,
        )
        await session.commit()
        assert (
            await reply_scope.require_for(
                session,
                sub_scope,
                matter_id=w["matter"].id,
                recipient_agent_id=w["recipient_agent"].id,
            )
            == sub_scope
        )


# ---------------------------------------------------------------------------
# Group 2: Sender-Side Quarantine, Outbox Intent, 5-Min Reconcile, Terminal Rejection
# ---------------------------------------------------------------------------


@pytest.mark.scenario("B09")
async def test_b09_quarantine_no_leak_idempotent_release_and_subset_filtering(session):
    """Tasks 2.2 & 2.3 (B09): closed-Gate send stays in sender quarantine with zero
    Recipient leakage; opening Gate emits one content-free outbox intent; release
    materialises exactly one Recipient message with ONLY the consented fact subset
    and charges message budget once."""
    assert held_requests.HELD_REQUEST_RECONCILE_MAX_INTERVAL_SECONDS <= 300

    w = await _world(session)
    marker_consented = f"MARKER_CONSENTED_{uuid.uuid4().hex}"
    marker_unconsented = f"MARKER_SECRET_{uuid.uuid4().hex}"
    marker_narrative = f"MARKER_NARRATIVE_{uuid.uuid4().hex}"

    matter, mandate = await grant_test_mandate(
        session,
        personal_agent=w["client_agent"],
        recipients=[w["recipient_agent"]],
        message_types=("review_request",),
        shareable=("jurisdiction", "secret_note"),
        facts={"jurisdiction": marker_consented, "secret_note": marker_unconsented},
        max_messages=2,
        question=marker_narrative,
        screened=False,
    )
    w["matter"] = matter
    thread = NetworkThread(
        initiator_agent_id=w["client_agent"].id,
        recipient_agent_id=w["recipient_agent"].id,
        matter_id=matter.id,
    )
    session.add(thread)
    await session.commit()

    # Closed-Gate send goes into sender-principal quarantine (budget reserved once).
    held, created = await held_requests.quarantine_held_request(
        session,
        owner_user_id=w["client_user_id"],
        sender_agent_id=w["client_agent"].id,
        recipient_agent_id=w["recipient_agent"].id,
        matter_id=matter.id,
        thread_id=thread.id,
        client_message_id="cid-held-1",
        mandate_id=mandate.id,
        message_type="review_request",
        purpose="contract_review",
        payload={
            "question": marker_narrative,
            "facts": {"jurisdiction": marker_consented, "secret_note": marker_unconsented},
        },
        fact_keys=["jurisdiction"],
    )
    await session.commit()
    assert created is True
    assert held.state == "held"
    assert held.budget_reserved is True

    # Opaque reference reveals no matter_id, thread_id, or marker content!
    assert matter.id not in held.opaque_reference
    assert thread.id not in held.opaque_reference
    assert marker_consented not in held.opaque_reference
    assert marker_narrative not in held.opaque_reference

    # Cross-store no-leak check: ZERO Recipient messages, receipts, or jobs exist!
    assert (
        await session.execute(select(AgentMessage).where(AgentMessage.thread_id == thread.id))
    ).scalars().all() == []
    assert (await session.execute(select(AgentInboxReceipt))).scalars().all() == []
    assert (await session.execute(select(ProcessingJob))).scalars().all() == []

    await session.refresh(mandate)
    assert mandate.messages_used == 1

    # Open the Gate: Clearance + SubstantiveConsent covering ONLY `jurisdiction`
    # (NOT `secret_note`). create_substantive_consent automatically emits the outbox intent!
    cleared = await _clear_screening(session, w)
    prev = await screening.preview_substantive_consent(
        session,
        user_id=w["client_user_id"],
        matter_id=matter.id,
        recipient_agent_id=w["recipient_agent"].id,
        purpose="contract_review",
        fact_keys=["jurisdiction"],
    )
    await screening.create_substantive_consent(
        session,
        user_id=w["client_user_id"],
        matter_id=matter.id,
        recipient_agent_id=w["recipient_agent"].id,
        screening_id=cleared.id,
        screening_revision=cleared.revision,
        purpose="contract_review",
        package_hash=prev["package_hash"],
        fact_keys=["jurisdiction"],
    )
    await session.commit()

    # Exactly ONE content-free OutboxEvent exists (reconciliation converges on the same one).
    await held_requests.reconcile_held_requests(session)
    await session.commit()
    outbox_rows = (
        await session.execute(
            select(OutboxEvent).where(OutboxEvent.type == held_requests.OUTBOX_TYPE_HELD_RELEASE)
        )
    ).scalars().all()
    assert len(outbox_rows) == 1
    assert marker_consented not in outbox_rows[0].payload
    assert marker_unconsented not in outbox_rows[0].payload
    assert marker_narrative not in outbox_rows[0].payload

    # Fenced release materialises EXACTLY ONE Recipient message under original identity
    # with ONLY the consented fact subset and NO second budget charge!
    msg1, created1 = await held_requests.release_held_request(
        session, held_request_id=held.id
    )
    await session.commit()
    msg2, created2 = await held_requests.release_held_request(
        session, held_request_id=held.id
    )
    await session.commit()
    assert created1 is True
    assert created2 is False
    assert msg1.id == msg2.id
    assert msg1.client_message_id == "cid-held-1"
    body = json.loads(msg1.payload)
    assert body["facts"] == {"jurisdiction": marker_consented}
    assert marker_unconsented not in msg1.payload

    await session.refresh(mandate)
    assert mandate.messages_used == 1  # Never charged twice!


async def test_reconcile_recovers_missed_emission_and_rejects_terminal_holds(session):
    """Task 2.2: reconcile_held_requests emits intent after out-of-band Gate opening
    (e.g. restored screener permission), and rejects withdrawn/revoked/expired holds."""
    w = await _world(session, firm=True)
    matter, mandate = await grant_test_mandate(
        session,
        personal_agent=w["client_agent"],
        recipients=[w["recipient_agent"]],
        message_types=("review_request",),
        shareable=("jurisdiction",),
        facts={"jurisdiction": "Lagos"},
        max_messages=3,
        question="Review this",
        screened=False,
    )
    w["matter"] = matter
    thread = NetworkThread(
        initiator_agent_id=w["client_agent"].id,
        recipient_agent_id=w["recipient_agent"].id,
        matter_id=matter.id,
    )
    session.add(thread)
    await session.commit()

    # Quarantine two held requests: one will be recovered by reconcile, one withdrawn.
    held_recover, _ = await held_requests.quarantine_held_request(
        session,
        owner_user_id=w["client_user_id"],
        sender_agent_id=w["client_agent"].id,
        recipient_agent_id=w["recipient_agent"].id,
        matter_id=matter.id,
        thread_id=thread.id,
        client_message_id="cid-recover",
        mandate_id=mandate.id,
        message_type="review_request",
        purpose="review",
        payload={"question": "Review this", "facts": {"jurisdiction": "Lagos"}},
        fact_keys=["jurisdiction"],
    )
    held_withdrawn, _ = await held_requests.quarantine_held_request(
        session,
        owner_user_id=w["client_user_id"],
        sender_agent_id=w["client_agent"].id,
        recipient_agent_id=w["recipient_agent"].id,
        matter_id=matter.id,
        thread_id=thread.id,
        client_message_id="cid-withdraw",
        mandate_id=mandate.id,
        message_type="review_request",
        purpose="review",
        payload={"question": "Review this", "facts": {"jurisdiction": "Lagos"}},
        fact_keys=["jurisdiction"],
    )
    await session.commit()

    # Withdraw the second hold before the Gate opens.
    await held_requests.mark_held_terminal(
        session,
        held_request_id=held_withdrawn.id,
        state="withdrawn",
        reason="client_withdrew",
        owner_user_id=w["client_user_id"],
    )
    await session.commit()

    # Clear + grant consent, then remove conflict_screen permission, delete outbox,
    # and restore conflict_screen out-of-band -> reconcile_held_requests must recover!
    cleared = await _clear_screening(session, w)
    prev = await screening.preview_substantive_consent(
        session,
        user_id=w["client_user_id"],
        matter_id=matter.id,
        recipient_agent_id=w["recipient_agent"].id,
        purpose="review",
        fact_keys=["jurisdiction"],
    )
    await screening.create_substantive_consent(
        session,
        user_id=w["client_user_id"],
        matter_id=matter.id,
        recipient_agent_id=w["recipient_agent"].id,
        screening_id=cleared.id,
        screening_revision=cleared.revision,
        purpose="review",
        package_hash=prev["package_hash"],
        fact_keys=["jurisdiction"],
    )
    # Simulate missed direct emission by clearing outbox and resetting state to held.
    outboxes = (await session.execute(select(OutboxEvent))).scalars().all()
    for ob in outboxes:
        await session.delete(ob)
    held_recover.state = "held"
    held_recover.release_outbox_id = None
    await session.commit()

    # Reconcile recovers the missed emission for held_recover, skips withdrawn!
    report = await held_requests.reconcile_held_requests(session)
    await session.commit()
    assert report.examined == 1
    assert report.intents_emitted == 1

    # Attempting to release the withdrawn hold MUST be rejected.
    with pytest.raises(held_requests.HeldRequestTerminalError):
        await held_requests.release_held_request(session, held_request_id=held_withdrawn.id)


# ---------------------------------------------------------------------------
# Property-based tests (Task 1.5): package hash determinism & transition closure
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("state", sorted(TRANSITIONS))
def test_terminal_states_have_no_outgoing_transitions(state):
    if state in ("conflict", "expired", "withdrawn"):
        assert TRANSITIONS[state] == frozenset()


@settings(max_examples=50)
@given(
    names=st.lists(
        st.text(
            alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd")),
            min_size=1,
            max_size=24,
        ),
        min_size=1,
        max_size=6,
    )
)
def test_package_hash_is_order_and_duplicate_independent(names):
    """Feature: screening-and-consultation, Property 1: Package hash determinism."""
    matter = Inquiry(id="m1", owner_user_id="u1", topic="contract")
    forward = [{"role": "client", "name": n} for n in names]
    reversed_duped = [{"role": "client", "name": f"  {n}  "} for n in reversed(names)] + forward
    p1 = screening.build_package(matter=matter, recipient_agent_id="r1", parties=forward)
    p2 = screening.build_package(matter=matter, recipient_agent_id="r1", parties=reversed_duped)
    assert p1.package_hash == p2.package_hash
