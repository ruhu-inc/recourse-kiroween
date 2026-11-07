"""Persisted professional networking; synthetic identities, no client-access grant."""

import asyncio
import json
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.models.connection import ConnectionCommand, ProfessionalConnection
from app.models.durable import DurableTask, ModelCall
from app.models.identity import AgentIdentity, Membership, Organisation, User
from app.models.inquiry import Inquiry
from app.models.network import AgentMandate, AgentMessage, NetworkThread
from app.models.professional import LawyerProfile, Verification
from app.services import connections as svc
from tests.conftest import published_professional, requires_pg

pytestmark = requires_pg


async def parties(session, count=2):
    result = []
    for _ in range(count):
        user, agent, profile, _ = await published_professional(
            session, action_modes={"service_query": "human_required"}
        )
        result.append((user.id, profile.id, agent.id))
    return result


def command(actor, peer, action="request", revision=0):
    return svc.Command(uuid.uuid4().hex, actor[1], peer[1], action, revision)


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


@pytest.mark.parametrize("action", ["accept", "decline"])
async def test_only_recipient_responds_and_history_survives_reopening(session, action):
    a, b = await parties(session)
    sent = await svc.mutate(session, a[0], command(a, b))
    assert sent["connection"]["state"] == "pending"
    assert not sent["connection"]["can_respond"]
    incoming = (await svc.listing(session, b[0], b[1]))["connections"][0]
    assert incoming["direction"] == "incoming" and incoming["can_respond"]
    await session.commit()
    with pytest.raises(svc.ConnectionConflict):
        await svc.mutate(session, a[0], command(a, b, action, 1))
    response = await svc.mutate(session, b[0], command(b, a, action, 1))
    assert response["committed_revision"] == 2
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as restarted:
        current = (await svc.listing(restarted, a[0], a[1]))["connections"][0]
        assert current["state"] == ("accepted" if action == "accept" else "declined")
    for model in (AgentMandate, AgentMessage, NetworkThread, DurableTask, ModelCall):
        assert await count(session, model) == 0


async def test_exact_retry_does_not_repeat_an_invitation_or_hide_newer_state(session):
    a, b = await parties(session)
    request = command(a, b)
    sent = await svc.mutate(session, a[0], request)
    await svc.mutate(session, b[0], command(b, a, "block", 1))
    retried = await svc.mutate(session, a[0], request)
    assert retried["command_id"] == sent["command_id"]
    assert retried["committed_revision"] == 1 and retried["replayed"]
    assert retried["connection"]["state"] == "blocked"
    assert await count(session, ProfessionalConnection) == 1
    assert await count(session, ConnectionCommand) == 2
    with pytest.raises(svc.ConnectionConflict, match="different intent"):
        await svc.mutate(session, a[0], replace(request, action="block"))


async def test_decline_prevents_repeat_invitations_but_allows_recipient_led_reconnection(session):
    a, b = await parties(session)
    await svc.mutate(session, a[0], command(a, b))
    await svc.mutate(session, b[0], command(b, a, "decline", 1))
    with pytest.raises(svc.ConnectionConflict):
        await svc.mutate(session, a[0], command(a, b, revision=2))
    await svc.mutate(session, b[0], command(b, a, revision=2))
    accepted = await svc.mutate(session, a[0], command(a, b, "accept", 3))
    assert accepted["connection"]["state"] == "accepted"


async def test_either_participant_can_block_even_before_an_invitation(session):
    a, b = await parties(session)
    first = await svc.mutate(session, a[0], command(a, b, "block"))
    assert first["connection"]["direction"] == "none"
    assert first["connection"]["blocked_by_you"]
    second = await svc.mutate(session, b[0], command(b, a, "block", 1))
    assert second["connection"]["state"] == "blocked" and second["connection"]["blocked_by_you"]
    with pytest.raises(svc.ConnectionConflict):
        await svc.mutate(session, a[0], command(a, b, revision=2))
    assert (await svc.discover(session, a[0], a[1]))["profiles"] == []
    assert (await svc.discover(session, b[0], b[1]))["profiles"] == []


async def test_reverse_requests_race_without_implicit_acceptance(session):
    a, b = await parties(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def send(actor, peer):
        async with maker() as other:
            try:
                return await svc.mutate(other, actor[0], command(actor, peer))
            except svc.ConnectionConflict as exc:
                return exc

    results = await asyncio.gather(send(a, b), send(b, a))
    assert sum(isinstance(r, dict) for r in results) == 1
    assert (
        await count(session, ProfessionalConnection) == await count(session, ConnectionCommand) == 1
    )
    assert await session.scalar(select(ProfessionalConnection.state)) == "pending"


async def test_only_one_racing_response_commits_for_a_displayed_revision(session):
    a, b = await parties(session)
    await svc.mutate(session, a[0], command(a, b))
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def respond(action):
        async with maker() as other:
            try:
                return await svc.mutate(other, b[0], command(b, a, action, 1))
            except svc.ConnectionConflict as exc:
                return exc

    results = await asyncio.gather(respond("accept"), respond("block"))
    assert sum(isinstance(r, dict) for r in results) == 1
    assert await count(session, ConnectionCommand) == 2
    assert await session.scalar(select(ProfessionalConnection.revision)) == 2


async def test_wrong_owner_and_revoked_role_cannot_read_act_or_replay(session):
    a, b, outsider = await parties(session, 3)
    request = command(a, b)
    await svc.mutate(session, a[0], request)
    with pytest.raises(svc.ConnectionAccessError):
        await svc.listing(session, outsider[0], a[1])
    with pytest.raises(svc.ConnectionAccessError):
        await svc.mutate(session, outsider[0], command(b, a, "accept", 1))
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as other:
        await other.execute(
            update(AgentIdentity).where(AgentIdentity.id == a[2]).values(status="inactive")
        )
        await other.commit()
    with pytest.raises(svc.ConnectionAccessError):
        await svc.mutate(session, a[0], request)


async def test_org_membership_needs_explicit_networking_permission(session):
    a, b = await parties(session)
    organisation = Organisation(name="Synthetic practice", org_type="firm")
    member = User(auth_subject="member_" + uuid.uuid4().hex, display_name="Member")
    session.add_all([organisation, member])
    await session.flush()
    agent = await session.get(AgentIdentity, a[2])
    agent.owner_user_id, agent.owner_org_id = None, organisation.id
    assignment = Membership(
        user_id=member.id,
        organisation_id=organisation.id,
        role="staff",
        permissions="review",
        status="active",
    )
    session.add(assignment)
    await session.commit()
    member_id, assignment_id = member.id, assignment.id
    with pytest.raises(svc.ConnectionAccessError):
        await svc.mutate(session, member_id, command(a, b))
    assignment = await session.get(Membership, assignment_id)
    assignment.permissions = "connect"
    await session.commit()
    result = await svc.mutate(session, member_id, command(a, b))
    receipt = await session.get(ConnectionCommand, result["command_id"])
    assert json.loads(receipt.authority_snapshot)["membership_id"] == assignment_id


@pytest.mark.parametrize("change", ["unpublished", "unverified", "malformed_expiry"])
async def test_peer_unavailability_stops_acceptance_and_hides_new_private_profile_text(
    session, change
):
    a, b = await parties(session)
    await svc.mutate(session, a[0], command(a, b))
    profile = await session.get(LawyerProfile, a[1])
    profile.display_name = "Private draft profile name"
    if change == "unpublished":
        profile.publication_state = "draft"
    else:
        verification = await session.scalar(
            select(Verification).where(Verification.profile_id == a[1])
        )
        if change == "unverified":
            verification.state = "revoked"
        else:
            verification.expires_at = "2099-99-99"
    await session.commit()
    with pytest.raises(svc.ConnectionAccessError):
        await svc.mutate(session, b[0], command(b, a, "accept", 1))
    view = await svc.listing(session, b[0], b[1])
    assert "Private draft profile name" not in json.dumps(view)
    assert not view["connections"][0]["can_respond"]
    assert all(p["id"] != a[1] for p in (await svc.discover(session, b[0], b[1]))["profiles"])
    blocked = await svc.mutate(session, b[0], command(b, a, "block", 1))
    assert blocked["connection"]["state"] == "blocked"


async def test_daily_rate_limit_does_not_prevent_blocking(session, monkeypatch):
    a, b, c = await parties(session, 3)
    monkeypatch.setenv("CONNECTION_REQUESTS_PER_DAY", "1")
    get_settings.cache_clear()
    try:
        await svc.mutate(session, a[0], command(a, b))
        with pytest.raises(svc.ConnectionRateLimit):
            await svc.mutate(session, a[0], command(a, c))
        assert (await svc.mutate(session, a[0], command(a, c, "block")))["connection"]["state"] == (
            "blocked"
        )
    finally:
        get_settings.cache_clear()


async def test_failure_before_receipt_commit_rolls_back_the_relationship(session, monkeypatch):
    a, b = await parties(session)
    flush = session.flush

    async def interrupted(*args, **kwargs):
        if any(isinstance(row, ConnectionCommand) for row in session.new):
            raise RuntimeError("synthetic crash after connection insert")
        await flush(*args, **kwargs)

    monkeypatch.setattr(session, "flush", interrupted)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await svc.mutate(session, a[0], command(a, b))
    assert (
        await count(session, ProfessionalConnection) == await count(session, ConnectionCommand) == 0
    )


async def test_connection_mutation_does_not_flush_or_commit_an_unrelated_private_edit(session):
    a, b = await parties(session)
    session.add(Inquiry(owner_user_id=a[0], topic="Unrelated private draft"))
    with pytest.raises(svc.ConnectionConflict, match="pending"):
        await svc.mutate(session, a[0], command(a, b))
    assert await count(session, Inquiry) == await count(session, ProfessionalConnection) == 0


async def test_damaged_receipt_cannot_be_replayed_as_a_new_invitation(session):
    a, b = await parties(session)
    request = command(a, b)
    outcome = await svc.mutate(session, a[0], request)
    record = await session.get(ConnectionCommand, outcome["command_id"])
    record.result_snapshot = '{"id":"changed","revision":1}'
    await session.commit()
    with pytest.raises(svc.ConnectionConflict, match="reconciliation"):
        await svc.mutate(session, a[0], request)
    assert (
        await count(session, ProfessionalConnection) == await count(session, ConnectionCommand) == 1
    )


async def test_daily_invitation_limit_uses_utc_even_if_database_time_has_another_offset(
    session,
    monkeypatch,
):
    a, b, c = await parties(session, 3)
    instant = datetime(2030, 1, 1, 14, tzinfo=UTC)

    async def clock(_session):
        return instant.astimezone(timezone(timedelta(hours=14)))

    monkeypatch.setattr(svc, "database_time", clock)
    monkeypatch.setenv("CONNECTION_REQUESTS_PER_DAY", "1")
    get_settings.cache_clear()
    try:
        await svc.mutate(session, a[0], command(a, b))
        first = await session.scalar(select(ConnectionCommand))
        first.created_at = instant.replace(hour=0)
        await session.commit()
        with pytest.raises(svc.ConnectionRateLimit):
            await svc.mutate(session, a[0], command(a, c))
    finally:
        get_settings.cache_clear()
