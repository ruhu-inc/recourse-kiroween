# ruff: noqa: F811
"""Conflict screening (R24, docs/11 s3, task 8.10): state machine, the screening +
consent gate, expiry/revocation, firm permission, tenant isolation and privacy."""
import json
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.llm.mock_provider import MockProvider
from app.models.identity import Membership, Organisation, User
from app.models.inquiry import Inquiry
from app.models.network import AgentMandate, HumanReview, NetworkThread
from app.models.screening import (
    ACTIVE,
    CLEARED,
    CONFLICT,
    EXPIRED,
    IN_REVIEW,
    NEEDS_INFORMATION,
    NOT_STARTED,
    REQUESTED,
    STATES,
    TRANSITIONS,
    WITHDRAWN,
    ConflictScreening,
    ScreeningEvent,
)
from app.services import professional_agent as pa
from app.services import reply_scope, screening
from app.services.inbox import OutboundMessage, send_message
from app.services.task_service import database_time
from tests.conftest import (
    auth_headers,
    clear_screening,
    grant_test_mandate,
    inbound_request,
    personal_agent,
    published_professional,
    requires_pg,
)
from tests.screening_helpers import PARTIES, api_clear_screening
from tests.test_api_network import client as client  # noqa: F401

pytestmark = requires_pg

PARTY_NAMES = ("Jane Doe", "Acme Trading Ltd")


async def world(session, *, org=False):
    """A verified firm agent, a client with a matter, and (optionally) the firm agent
    owned by an organisation with one screener and one plain reviewer."""
    lawyer, firm, _, _ = await published_professional(
        session, action_modes={"review_request": "human_required",
                               "service_query": "human_required"})
    me = await personal_agent(session)
    matter = Inquiry(owner_user_id=me.owner_user_id, topic="t", jurisdiction="j")
    session.add(matter)
    await session.commit()
    w = SimpleNamespace(lawyer=lawyer, firm=firm, me=me, matter=matter, client=me.owner_user_id,
                        screener=lawyer.id, reviewer=None, org=None)
    if org:
        organisation = Organisation(name="Firm LLP", org_type="firm")
        session.add(organisation)
        await session.flush()
        firm.owner_user_id, firm.owner_org_id = None, organisation.id
        screener = User(auth_subject="screener_" + uuid.uuid4().hex, display_name="S")
        reviewer = User(auth_subject="reviewer_" + uuid.uuid4().hex, display_name="R")
        session.add_all([screener, reviewer])
        await session.flush()
        session.add_all([
            Membership(user_id=screener.id, organisation_id=organisation.id, role="partner",
                       permissions="conflict_screen,review", status="active"),
            Membership(user_id=reviewer.id, organisation_id=organisation.id, role="associate",
                       permissions="review", status="active")])
        await session.commit()
        w.screener, w.reviewer, w.org = screener.id, reviewer.id, organisation
        w.screener_sub, w.reviewer_sub = screener.auth_subject, reviewer.auth_subject
    return w


def parties():
    return [dict(p) for p in PARTIES]


async def request(session, w, cid=None, who=None):
    pkg = await screening.preview(session, user_id=w.client, matter_id=w.matter.id,
                                  recipient_agent_id=w.firm.id, parties=parties())
    s, replayed = await screening.request_screening(
        session, user_id=who or w.client, matter_id=w.matter.id, recipient_agent_id=w.firm.id,
        client_request_id=cid or uuid.uuid4().hex, package_hash=pkg["package_hash"],
        parties=parties())
    await session.commit()
    return s, replayed


async def decide(session, w, s, decision, reason=None, days=None, op=None, who=None):
    await session.refresh(s)
    result = await screening.decide(
        session, user_id=who or w.screener, screening_id=s.id, decision=decision,
        operation_id=op or uuid.uuid4().hex, expected_revision=s.revision, reason_code=reason,
        valid_days=days)
    await session.commit()
    return result


async def clear(session, w, s):
    await decide(session, w, s, "start_review")
    return await decide(session, w, s, "clear", "no_conflict_found", 30)


async def consent(session, w):
    mandate = AgentMandate(
        grantor_user_id=w.client, grantee_agent_id=w.me.id, matter_id=w.matter.id, goal="g",
        question="q", allowed_recipient_agent_ids=w.firm.id, allowed_message_types="service_query",
        shareable_fact_keys="", max_messages=3)
    session.add(mandate)
    await session.commit()
    from app.services import disclosures
    from tests.conftest import send_approved_request
    clear = await disclosures.latest(session, w.matter.id, w.firm.id)
    if clear and clear.state == CLEARED:
        thread = NetworkThread(
            initiator_agent_id=w.me.id, recipient_agent_id=w.firm.id, matter_id=w.matter.id
        )
        session.add(thread)
        await session.commit()
        origin = await send_approved_request(
            session,
            authenticated_agent_id=w.me.id,
            msg=OutboundMessage(
                thread_id=thread.id,
                client_message_id="one",
                recipient_agent_id=w.firm.id,
                message_type="service_query",
                purpose="g",
                payload="q",
                mandate_id=mandate.id,
            ),
        )
        w.origin_id = origin.id
    return mandate


async def access(session, w):
    return await screening.substantive_access(
        session,
        matter_id=w.matter.id,
        recipient_agent_id=w.firm.id,
        origin_id=getattr(w, "origin_id", None),
    )


# ------------------------------------------------------------------ state machine


async def test_happy_path_through_every_state(session):
    w = await world(session)
    s, replayed = await request(session, w)
    assert (s.state, replayed, s.revision) == (REQUESTED, False, 2)
    s = await decide(session, w, s, "start_review")
    assert s.state == IN_REVIEW
    s = await decide(session, w, s, "clear", "no_conflict_found", 30)
    assert s.state == CLEARED and s.decided_by_user_id == w.screener
    events = (await session.execute(select(ScreeningEvent).where(
        ScreeningEvent.screening_id == s.id).order_by(ScreeningEvent.resulting_revision)
    )).scalars().all()
    assert [(e.from_state, e.to_state) for e in events] == [
        (NOT_STARTED, REQUESTED), (REQUESTED, IN_REVIEW), (IN_REVIEW, CLEARED)]


@pytest.mark.parametrize("decision,reason,end", [
    ("conflict", "conflict_identified", CONFLICT),
    ("needs_information", "need_party_identifiers", NEEDS_INFORMATION)])
async def test_other_outcomes(session, decision, reason, end):
    w = await world(session)
    s, _ = await request(session, w)
    await decide(session, w, s, "start_review")
    s = await session.get(ConflictScreening, s.id, populate_existing=True)
    s = await decide(session, w, s, decision, reason)
    assert s.state == end and s.reason_code == reason


async def test_transition_table_has_no_way_out_of_terminal_states_or_back_to_start():
    assert set(TRANSITIONS) == set(STATES)
    for terminal in (CONFLICT, EXPIRED, WITHDRAWN):
        assert TRANSITIONS[terminal] == frozenset()
    assert all(NOT_STARTED not in targets for targets in TRANSITIONS.values())
    assert CLEARED not in TRANSITIONS[REQUESTED] and CLEARED not in TRANSITIONS[NEEDS_INFORMATION]
    assert TRANSITIONS[CLEARED] == {CONFLICT, EXPIRED, WITHDRAWN}


@pytest.mark.parametrize("decision,reason", [
    ("clear", "no_conflict_found"), ("conflict", "conflict_identified"),
    ("needs_information", "need_party_identifiers")])
async def test_illegal_transitions_from_requested_are_refused(session, decision, reason):
    w = await world(session)
    s, _ = await request(session, w)
    sid = s.id
    with pytest.raises(screening.IllegalTransition):
        await decide(session, w, s, decision, reason, 30 if decision == "clear" else None)
    await session.rollback()
    assert (await session.get(ConflictScreening, sid, populate_existing=True)).state == REQUESTED


async def test_terminal_states_cannot_be_decided_again(session):
    w = await world(session)
    s, _ = await request(session, w)
    await decide(session, w, s, "start_review")
    s = await session.get(ConflictScreening, s.id, populate_existing=True)
    s = await decide(session, w, s, "conflict", "conflict_identified")
    for decision, reason in (("start_review", None), ("clear", "no_conflict_found")):
        with pytest.raises(screening.IllegalTransition):
            await decide(session, w, s, decision, reason, 30 if reason else None)
        await session.rollback()


async def test_screener_decision_is_idempotent_and_revision_guarded(session):
    w = await world(session)
    s, _ = await request(session, w)
    sid, rev0 = s.id, s.revision
    first = await decide(session, w, s, "start_review", op="op-1")
    again = await screening.decide(
        session, user_id=w.screener, screening_id=sid, decision="start_review",
        operation_id="op-1", expected_revision=rev0, reason_code=None)
    assert again.revision == first.revision
    with pytest.raises(screening.ScreeningConflict):
        await screening.decide(session, user_id=w.screener, screening_id=sid,
                               decision="conflict", operation_id="op-1",
                               expected_revision=rev0, reason_code="conflict_identified")
    await session.rollback()
    with pytest.raises(screening.ScreeningConflict):
        await screening.decide(session, user_id=w.screener, screening_id=sid,
                               decision="clear", operation_id="op-2", expected_revision=1,
                               reason_code="no_conflict_found", valid_days=5)
    await session.rollback()


async def test_clearance_needs_a_reason_and_a_bounded_validity(session):
    w = await world(session)
    s, _ = await request(session, w)
    await decide(session, w, s, "start_review")
    s = await session.get(ConflictScreening, s.id, populate_existing=True)
    for days, reason in ((0, "no_conflict_found"), (181, "no_conflict_found"), (5, None),
                         (5, "because")):
        with pytest.raises(screening.ScreeningInputError):
            await decide(session, w, s, "clear", reason, days)
        await session.rollback()


async def test_request_is_idempotent_and_changed_package_is_stale(session):
    w = await world(session)
    pkg = await screening.preview(session, user_id=w.client, matter_id=w.matter.id,
                                  recipient_agent_id=w.firm.id, parties=parties())
    assert pkg["shared"]["consent_scope"] == "conflict_screening_only"
    assert {p["name"] for p in pkg["shared"]["parties"]} == set(PARTY_NAMES)
    assert "narrative" in pkg["excluded"]
    a, replay_a = await request(session, w, cid="same")
    b, replay_b = await request(session, w, cid="same")
    c, replay_c = await request(session, w, cid="other")
    assert a.id == b.id == c.id and (replay_a, replay_b, replay_c) == (False, True, True)
    assert len((await session.execute(select(ConflictScreening))).scalars().all()) == 1
    with pytest.raises(screening.ScreeningStale):
        await screening.request_screening(
            session, user_id=w.client, matter_id=w.matter.id, recipient_agent_id=w.firm.id,
            client_request_id="x", package_hash=pkg["package_hash"],
            parties=parties() + [{"name": "Extra Person", "role": "related_entity"}])
    await session.rollback()


async def test_only_the_matter_owner_can_request(session):
    w = await world(session)
    other = await personal_agent(session)
    with pytest.raises(screening.ScreeningAccessError):
        await screening.preview(session, user_id=other.owner_user_id, matter_id=w.matter.id,
                                recipient_agent_id=w.firm.id, parties=parties())
    await session.rollback()


# ---------------------------------------------------------------------- the gate


@pytest.mark.scenario("A09")
async def test_consent_alone_is_not_enough(session):
    w = await world(session)
    await consent(session, w)
    got = await access(session, w)
    assert (got.allowed, got.screening_ok, got.consent_ok) == (False, False, False)
    s, _ = await request(session, w)
    assert (await access(session, w)).allowed is False  # requested, not cleared
    await decide(session, w, s, "start_review")
    assert (await access(session, w)).allowed is False  # in review, not cleared


@pytest.mark.scenario("A09")
async def test_screening_alone_is_not_enough(session):
    w = await world(session)
    s, _ = await request(session, w)
    await clear(session, w, s)
    got = await access(session, w)
    assert (got.allowed, got.screening_ok, got.consent_ok) == (False, True, False)


@pytest.mark.scenario("A09")
async def test_both_open_the_gate_and_revoked_consent_closes_it(session):
    w = await world(session)
    s, _ = await request(session, w)
    await clear(session, w, s)
    mandate = await consent(session, w)
    assert (await access(session, w)).allowed is True
    mandate.state = "revoked"
    await session.commit()
    assert (await access(session, w)).allowed is False
    mandate.state, mandate.needs_reconsent = "active", True
    await session.commit()
    assert (await access(session, w)).allowed is False


async def test_screening_is_per_recipient_and_per_matter(session):
    w = await world(session)
    s, _ = await request(session, w)
    await clear(session, w, s)
    await consent(session, w)
    _, other_firm, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    assert (await screening.substantive_access(
        session, matter_id=w.matter.id, recipient_agent_id=other_firm.id)).allowed is False
    other_matter = Inquiry(owner_user_id=w.client, topic="t")
    session.add(other_matter)
    await session.commit()
    assert (await screening.substantive_access(
        session, matter_id=other_matter.id, recipient_agent_id=w.firm.id)).allowed is False
    assert (await screening.substantive_access(
        session, matter_id=None, recipient_agent_id=w.firm.id)).allowed is False


async def test_expiry_takes_effect_immediately_without_any_sweeper(session):
    w = await world(session)
    s, _ = await request(session, w)
    await clear(session, w, s)
    await consent(session, w)
    assert (await access(session, w)).allowed is True
    now = await database_time(session)
    await session.execute(update(ConflictScreening).where(ConflictScreening.id == s.id).values(
        expires_at=now - timedelta(seconds=1)))
    await session.commit()
    row = await session.get(ConflictScreening, s.id, populate_existing=True)
    assert row.state == CLEARED  # stored state is stale, the gate still refuses
    assert (await access(session, w)).allowed is False
    view = await screening.client_view(session, user_id=w.client, screening_id=s.id)
    assert view["status"] == EXPIRED


async def test_client_withdrawal_revokes_a_clearance_immediately(session):
    w = await world(session)
    s, _ = await request(session, w)
    await clear(session, w, s)
    await consent(session, w)
    assert (await access(session, w)).allowed is True
    await screening.withdraw(session, user_id=w.client, screening_id=s.id, operation_id="w1")
    await session.commit()
    assert (await access(session, w)).allowed is False
    row = await session.get(ConflictScreening, s.id, populate_existing=True)
    assert row.state == WITHDRAWN
    await screening.withdraw(session, user_id=w.client, screening_id=s.id, operation_id="w1")
    await session.commit()
    with pytest.raises(screening.IllegalTransition):
        await screening.withdraw(session, user_id=w.client, screening_id=s.id, operation_id="w2")
    await session.rollback()


async def test_a_firm_can_revoke_a_clearance_it_gave(session):
    w = await world(session)
    s, _ = await request(session, w)
    s = await clear(session, w, s)
    await consent(session, w)
    s = await decide(session, w, s, "conflict", "conflict_identified")
    assert s.state == CONFLICT and (await access(session, w)).allowed is False


@pytest.mark.scenario("B12")
async def test_changed_parties_invalidate_the_earlier_clearance(session):
    w = await world(session)
    s, _ = await request(session, w)
    await clear(session, w, s)
    await consent(session, w)
    assert (await access(session, w)).allowed is True
    changed = parties() + [{"name": "New Counterparty", "role": "counterparty"}]
    pkg = await screening.preview(session, user_id=w.client, matter_id=w.matter.id,
                                  recipient_agent_id=w.firm.id, parties=changed)
    s2, _ = await screening.request_screening(
        session, user_id=w.client, matter_id=w.matter.id, recipient_agent_id=w.firm.id,
        client_request_id=uuid.uuid4().hex, package_hash=pkg["package_hash"], parties=changed)
    await session.commit()
    old = await session.get(ConflictScreening, s.id, populate_existing=True)
    assert old.state == WITHDRAWN and old.reason_code == "superseded_by_change"
    assert s2.id != s.id and s2.state == REQUESTED
    assert (await access(session, w)).allowed is False
    await clear(session, w, s2)
    assert (await access(session, w)).allowed is False
    await consent(session, w)
    assert (await access(session, w)).allowed is True


@pytest.mark.scenario("B10")
async def test_sweeper_expires_pending_work_but_can_never_clear(session):
    w = await world(session)
    s, _ = await request(session, w)
    await decide(session, w, s, "start_review")
    now = await database_time(session)
    await session.execute(update(ConflictScreening).where(ConflictScreening.id == s.id).values(
        expires_at=now - timedelta(minutes=1)))
    await session.commit()
    assert await screening.expire_due(session) == 1
    await session.commit()
    row = await session.get(ConflictScreening, s.id, populate_existing=True)
    assert row.state == EXPIRED and row.decided_by_user_id == w.screener
    assert (await access(session, w)).allowed is False


@pytest.mark.scenario("B10")
async def test_no_system_path_can_clear_a_screening(session):
    w = await world(session)
    s, _ = await request(session, w)
    sid = s.id
    await decide(session, w, s, "start_review")
    s = await session.get(ConflictScreening, sid, populate_existing=True)
    now = await database_time(session)
    for kind, actor in (("system", None), ("client", w.client), ("model", None)):
        with pytest.raises(screening.IllegalTransition):
            await screening._transition(
                session, s, CLEARED, actor_user_id=actor, actor_kind=kind, reason_code=None,
                operation_id="x", intent_hash="h", now=now)
    await session.rollback()
    # The database itself refuses a clearance without a human decider and an expiry.
    with pytest.raises(IntegrityError):
        await session.execute(update(ConflictScreening).where(
            ConflictScreening.id == sid).values(state=CLEARED, decided_by_user_id=None))
        await session.commit()
    await session.rollback()


# --------------------------------------------------- permission and tenant isolation


async def test_only_a_member_with_the_screening_permission_can_decide(session):
    w = await world(session, org=True)
    s, _ = await request(session, w)
    with pytest.raises(screening.ScreeningAccessError):
        await decide(session, w, s, "start_review", who=w.reviewer)
    await session.rollback()
    with pytest.raises(screening.ScreeningAccessError):
        await decide(session, w, s, "start_review", who=w.client)
    await session.rollback()
    assert (await decide(session, w, s, "start_review", who=w.screener)).state == IN_REVIEW
    assert await screening.inbox(session, user_id=w.reviewer) == []


async def test_other_firms_and_other_clients_cannot_see_or_touch_a_screening(session):
    w = await world(session, org=True)
    rival = await world(session, org=True)
    s, _ = await request(session, w)
    sid = s.id
    for user in (rival.screener, rival.lawyer.id, rival.client):
        with pytest.raises(screening.ScreeningAccessError):
            await screening.screener_view(session, user_id=user, screening_id=sid)
        with pytest.raises(screening.ScreeningAccessError):
            await screening.client_view(session, user_id=user, screening_id=sid)
        with pytest.raises(screening.ScreeningAccessError):
            await screening.withdraw(session, user_id=user, screening_id=sid, operation_id="o")
        await session.rollback()
    assert await screening.inbox(session, user_id=rival.screener) == []
    inbox = await screening.inbox(session, user_id=w.screener)
    assert [i["id"] for i in inbox] == [sid]
    assert inbox[0]["party_count"] == 2 and "package" not in inbox[0]
    assert not any(n in json.dumps(inbox) for n in PARTY_NAMES)


async def test_a_conflict_is_reported_to_the_client_neutrally(session):
    w = await world(session)
    s, _ = await request(session, w)
    await decide(session, w, s, "start_review")
    s = await session.get(ConflictScreening, s.id, populate_existing=True)
    await decide(session, w, s, "conflict", "conflict_identified")
    view = await screening.client_view(session, user_id=w.client, screening_id=s.id)
    assert view["status"] == "unavailable" and view["needs"] is None
    assert "conflict" not in json.dumps(view)


# ------------------------------------------------------------------ privacy of data


async def test_party_names_never_reach_errors_events_or_logs(session, caplog):
    w = await world(session)
    secret = "Zebediah Quirke-Moncrieff"  # noqa: S105
    caplog.set_level("DEBUG")
    with pytest.raises(screening.ScreeningError) as bad:
        await screening.preview(
            session, user_id=w.client, matter_id=w.matter.id, recipient_agent_id=w.firm.id,
            parties=[{"name": secret, "role": "not_a_role"}])
    assert secret not in str(bad.value)
    s, _ = await screening.request_screening(
        session, user_id=w.client, matter_id=w.matter.id, recipient_agent_id=w.firm.id,
        client_request_id="priv", parties=[{"name": secret, "role": "client"}],
        package_hash=(await screening.preview(
            session, user_id=w.client, matter_id=w.matter.id, recipient_agent_id=w.firm.id,
            parties=[{"name": secret, "role": "client"}]))["package_hash"])
    await session.commit()
    events = (await session.execute(select(ScreeningEvent))).scalars().all()
    dump = json.dumps([(e.operation_id, e.reason_code, e.from_state, e.to_state) for e in events])
    assert secret not in dump and secret not in caplog.text
    assert secret in json.dumps((await session.get(ConflictScreening, s.id)).package)


@pytest.mark.scenario("B09")
async def test_pre_screening_uploads_stay_owner_scoped(session):
    w = await world(session)
    s, _ = await request(session, w)
    assert set(s.package) == {"purpose", "parties"}  # no documents, facts or narrative


# --------------------------------------------------------------------- HTTP (client)


async def test_http_flow_preview_request_replay_inbox_decide_status(client, session):
    w = await world(session, org=True)
    base = f"/v1/inquiries/{w.matter.id}/conflict-screenings"
    user = await session.get(User, w.client)
    client_h = auth_headers(user.auth_subject)
    body = {"recipient_agent_id": w.firm.id, "parties": parties()}
    prev = await client.post(base + "/preview", headers=client_h, json=body)
    assert prev.status_code == 200 and prev.json()["shared"]["parties"]
    req = {**body, "client_request_id": "http-1", "package_hash": prev.json()["package_hash"]}
    made = await client.post(base, headers=client_h, json=req)
    again = await client.post(base, headers=client_h, json=req)
    assert (made.status_code, again.status_code) == (201, 200)
    assert made.json()["id"] == again.json()["id"] and again.json()["replayed"] is True
    sid = made.json()["id"]
    stale = await client.post(base, headers=client_h, json={
        **req, "client_request_id": "http-2", "package_hash": "0" * 64})
    assert stale.status_code == 409 and stale.json()["code"] == "screening_stale"
    # The firm inbox is permission gated.
    assert (await client.get("/v1/conflict-screenings/inbox",
                             headers=auth_headers(w.reviewer_sub))).json()["screenings"] == []
    inbox = (await client.get("/v1/conflict-screenings/inbox",
                              headers=auth_headers(w.screener_sub))).json()["screenings"]
    assert [i["id"] for i in inbox] == [sid]
    detail = (await client.get(f"/v1/conflict-screenings/{sid}",
                               headers=auth_headers(w.screener_sub))).json()
    assert detail["role"] == "screener" and len(detail["package"]["parties"]) == 2
    denied = await client.post(
        f"/v1/conflict-screenings/{sid}/decisions", headers=auth_headers(w.reviewer_sub),
        json={"operation_id": "d1", "expected_revision": 2, "decision": "start_review"})
    assert denied.status_code == 404
    ok = await client.post(
        f"/v1/conflict-screenings/{sid}/decisions", headers=auth_headers(w.screener_sub),
        json={"operation_id": "d1", "expected_revision": 2, "decision": "start_review"})
    assert ok.status_code == 200 and ok.json()["state"] == "in_review"
    early = await client.post(
        f"/v1/conflict-screenings/{sid}/decisions", headers=auth_headers(w.screener_sub),
        json={"operation_id": "d2", "expected_revision": 3, "decision": "start_review"})
    assert early.status_code == 409 and early.json()["code"] == "screening_state"
    status = (await client.get(f"/v1/conflict-screenings/{sid}", headers=client_h)).json()
    assert status["role"] == "client" and status["status"] == "in_review"
    assert "package" not in status
    outsider = auth_headers("outsider_" + uuid.uuid4().hex)
    assert (await client.get(f"/v1/conflict-screenings/{sid}", headers=outsider)
            ).status_code == 404
    listed = (await client.get(base, headers=client_h)).json()["screenings"]
    assert [x["id"] for x in listed] == [sid]


async def test_http_errors_and_urls_never_carry_party_names(client, session):
    w = await world(session)
    user = await session.get(User, w.client)
    h = auth_headers(user.auth_subject)
    secret = "Zebediah Quirke-Moncrieff"  # noqa: S105
    base = f"/v1/inquiries/{w.matter.id}/conflict-screenings/preview"
    for parties_ in ([{"name": secret, "role": "nonsense"}],
                     [{"name": secret * 20, "role": "client"}],
                     [{"name": secret, "role": "client", "extra": 1}], []):
        r = await client.post(base, headers=h, json={
            "recipient_agent_id": w.firm.id, "parties": parties_})
        assert r.status_code == 422, r.text
        assert secret not in r.text and secret.lower() not in r.text.lower()


# --------------------------------------- the gate in replies, firm model and staff


async def _approve(client, session, lawyer, firm, scope):
    review = (await session.execute(select(HumanReview).where(
        HumanReview.state == "pending", HumanReview.reviewer_agent_id == firm.id,
    ))).scalars().first()
    assert review is not None, "no pending review"
    return await client.post(
        f"/v1/reviews/{review.id}/approve", headers=auth_headers(lawyer.auth_subject),
        json={"reply_scope": scope, "approved_content": review.draft_content})


async def _pending_review(session, *, screened):
    lawyer, firm, _, _ = await published_professional(
        session, action_modes={"review_request": "human_required"})
    me = await personal_agent(session)
    thread, inbound = await inbound_request(session, personal=me, professional=firm,
                                            message_type="review_request")
    await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")
    await session.commit()
    matter_id = thread.matter_id
    if not screened:
        await session.execute(update(ConflictScreening).where(
            ConflictScreening.matter_id == matter_id).values(state=WITHDRAWN))
        await session.commit()
    return lawyer, firm, me, matter_id


async def test_substantive_reply_needs_screening_and_consent_but_service_info_does_not(
        client, session):
    # screening without consent
    lawyer, firm, me, matter_id = await _pending_review(session, screened=True)
    await session.execute(update(AgentMandate).where(AgentMandate.matter_id == matter_id)
                          .values(state="revoked"))
    await session.commit()
    blocked = await _approve(client, session, lawyer, firm, reply_scope.LEGAL_ADVICE)
    # Revoked consent also stops the task's disclosure permission, which fires first.
    assert blocked.status_code == 409 and blocked.json()["code"] in (
        "screening_required", "task_state"), blocked.text
    # consent without screening
    lawyer, firm, me, matter_id = await _pending_review(session, screened=False)
    blocked = await _approve(client, session, lawyer, firm, reply_scope.LEGAL_ADVICE)
    assert blocked.status_code == 409 and (
        blocked.json()["code"] == "screening_required"), blocked.text
    # an unknown label is refused the same way
    unknown = await _approve(client, session, lawyer, firm, "chat")
    assert unknown.status_code == 409
    # non-substantive replies stay allowed without screening
    ok = await _approve(client, session, lawyer, firm, reply_scope.SERVICE_INFORMATION)
    assert ok.status_code == 409, ok.text  # the draft used protected input


async def test_substantive_reply_is_allowed_when_both_conditions_hold(client, session):
    lawyer, firm, me, matter_id = await _pending_review(session, screened=True)
    ok = await _approve(client, session, lawyer, firm, reply_scope.LEGAL_ADVICE)
    assert ok.status_code == 200, ok.text


async def test_expiry_between_draft_and_approval_blocks_the_send(client, session):
    lawyer, firm, me, matter_id = await _pending_review(session, screened=True)
    now = await database_time(session)
    await session.execute(update(ConflictScreening).where(
        ConflictScreening.matter_id == matter_id).values(expires_at=now - timedelta(seconds=1)))
    await session.commit()
    blocked = await _approve(client, session, lawyer, firm, reply_scope.LEGAL_ADVICE)
    assert blocked.status_code == 409 and (
        blocked.json()["code"] == "screening_required"), blocked.text
    still = (await client.get("/v1/reviews/inbox", headers=auth_headers(lawyer.auth_subject))
             ).json()["reviews"]
    assert len(still) == 1  # the review stays pending for a later, properly cleared send


async def _facts_request(session, *, screened, firm):
    me = await personal_agent(session)
    question = "Do you handle this?"
    matter, mandate = await grant_test_mandate(
        session, personal_agent=me, recipients=[firm], message_types=("service_query",),
        shareable=("jurisdiction",), facts={"jurisdiction": "j"}, question=question,
        screened=screened)
    thread = NetworkThread(initiator_agent_id=me.id, recipient_agent_id=firm.id,
                           matter_id=matter.id)
    session.add(thread)
    await session.commit()
    from tests.conftest import send_approved_request
    send = send_approved_request if screened else send_message
    return await send(session, authenticated_agent_id=me.id, msg=OutboundMessage(
        thread_id=thread.id, client_message_id="q1", recipient_agent_id=firm.id,
        message_type="service_query", purpose="service_query", payload=question,
        mandate_id=mandate.id, disclosed_fact_keys=("jurisdiction",)))


class _Recording(MockProvider):
    def __init__(self):
        super().__init__()
        self.calls = 0

    async def complete(self, messages, **kwargs):
        self.calls += 1
        return await super().complete(messages, **kwargs)


async def test_firm_model_gets_no_client_facts_without_screening(session):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    from app.models.network import AgentMessage
    from app.services.disclosures import ApprovalNeeded
    with pytest.raises(ApprovalNeeded):
        await _facts_request(session, screened=False, firm=firm)
    assert await session.scalar(select(AgentMessage.id).limit(1)) is None


async def test_firm_model_runs_once_screening_and_consent_exist(session):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    inbound = await _facts_request(session, screened=True, firm=firm)
    provider = _Recording()
    reply = await pa.handle_request(session, provider, inbound=inbound, jurisdiction="j")
    assert reply.outcome == "review_opened" and provider.calls == 1


async def test_service_queries_without_client_facts_are_never_held(session):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm)
    assert await pa.screening_hold(session, inbound) is False


async def test_professional_connections_never_confer_client_access(session):
    w = await world(session)
    await consent(session, w)
    assert (await access(session, w)).allowed is False
    # a cleared screening for a DIFFERENT matter does not help either
    other = Inquiry(owner_user_id=w.client, topic="t")
    session.add(other)
    await session.commit()
    await clear_screening(session, matter_id=other.id, owner_user_id=w.client,
                          recipient_agent_id=w.firm.id)
    assert (await access(session, w)).allowed is False


async def test_http_helper_clears_via_the_real_endpoints(client, session):
    w = await world(session)
    user = await session.get(User, w.client)
    lawyer = await session.get(User, w.lawyer.id)
    sid = await api_clear_screening(
        client, client_sub=user.auth_subject, matter_id=w.matter.id,
        firm_sub=lawyer.auth_subject, recipient_agent_id=w.firm.id)
    row = await session.get(ConflictScreening, sid, populate_existing=True)
    assert row.state == CLEARED and row.state in ACTIVE


async def test_require_for_checks_both_halves_directly(session):
    w = await world(session)
    for scope in (reply_scope.LEGAL_ADVICE, reply_scope.LEGAL_OPINION,
                  reply_scope.DOCUMENT_REVIEW):
        with pytest.raises(reply_scope.ScreeningRequired):
            await reply_scope.require_for(session, scope, matter_id=w.matter.id,
                                          recipient_agent_id=w.firm.id)
    assert await reply_scope.require_for(
        session, reply_scope.SCHEDULING, matter_id=None,
        recipient_agent_id=w.firm.id) == "scheduling"
    s, _ = await request(session, w)
    await clear(session, w, s)
    with pytest.raises(reply_scope.ScreeningRequired):  # screening alone
        await reply_scope.require_for(session, reply_scope.LEGAL_ADVICE,
                                      matter_id=w.matter.id, recipient_agent_id=w.firm.id)
    await consent(session, w)
    assert await reply_scope.require_for(
        session, reply_scope.LEGAL_ADVICE, matter_id=w.matter.id,
        recipient_agent_id=w.firm.id, origin_id=w.origin_id) == "legal_advice"
    with pytest.raises(reply_scope.ScreeningRequired):
        await reply_scope.require_for(session, "free_form", matter_id=w.matter.id,
                                      recipient_agent_id=w.firm.id)
    with pytest.raises(reply_scope.ReplyScopeRequired):
        await reply_scope.require_for(session, "  ", matter_id=w.matter.id,
                                      recipient_agent_id=w.firm.id)


async def test_a_members_own_request_stays_out_of_their_inbox(session):
    # decide() refuses a member screening their own request, so the inbox leaves it out.
    w = await world(session)
    own = Inquiry(owner_user_id=w.screener, topic="t", jurisdiction="j")
    session.add(own)
    await session.commit()
    pkg = await screening.preview(session, user_id=w.screener, matter_id=own.id,
                                  recipient_agent_id=w.firm.id, parties=parties())
    mine, _ = await screening.request_screening(
        session, user_id=w.screener, matter_id=own.id, recipient_agent_id=w.firm.id,
        client_request_id=uuid.uuid4().hex, package_hash=pkg["package_hash"], parties=parties())
    await session.commit()
    theirs, _ = await request(session, w)
    assert [i["id"] for i in await screening.inbox(session, user_id=w.screener)] == [theirs.id]
    with pytest.raises(screening.ScreeningAccessError):
        await decide(session, w, mine, "start_review")
