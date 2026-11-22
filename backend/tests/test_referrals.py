"""Tests for FR13 P1 lawyer-to-lawyer matter referrals.

Covers connection prerequisites, strict client-approval gating (receiving lawyer
404 before client approves), SHA-256 package hash & revision binding, idempotent
create/approve/decide/withdraw, withdrawal before decision, zero client PII in
connection records and notifications, and Alembic migration round-trip.
"""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.connection import ConnectionCommand, ProfessionalConnection
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Fact, Inquiry
from app.models.network import AgentMandate, NetworkThread
from app.models.notification import InAppNotification
from app.models.referrals import MatterReferral, ReferralEvent
from app.services import inquiry_service as inquiry_svc
from app.services import referrals as referral_svc
from tests.conftest import auth_headers, personal_agent, requires_pg
from tests.test_api_network import client as client
from tests.test_connections import parties
from tests.test_connections_api import body as conn_body
from tests.test_connections_api import connect as connect_http
from tests.test_connections_api import credentials
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = [requires_pg, pytest.mark.usefixtures("client")]


async def _setup_client_matter(
    session,
    *,
    referring_agent_id: str,
    confirmed_facts: dict[str, str] | None = None,
    candidate_facts: dict[str, str] | None = None,
) -> tuple[dict[str, str], str, str]:
    """Create a client user, matter with confirmed + candidate facts, and a thread
    linking the client's personal agent to the referring lawyer's agent."""
    person = await personal_agent(session)
    client_user = await session.get(User, person.owner_user_id)
    assert client_user is not None
    client_user.display_name = "Confidential Client Ada"
    matter = Inquiry(
        owner_user_id=client_user.id,
        jurisdiction="lagos",
        topic="employment_dispute",
    )
    session.add(matter)
    await session.flush()

    for key, value in (confirmed_facts or {"dispute_type": "wrongful_termination"}).items():
        session.add(
            Fact(
                inquiry_id=matter.id,
                key=key,
                value=value,
                origin="user_assertion",
                confirmation_state="confirmed",
            )
        )
    for key, value in (candidate_facts or {"unconfirmed_note": "secret_draft_value"}).items():
        session.add(
            Fact(
                inquiry_id=matter.id,
                key=key,
                value=value,
                origin="extracted",
                confirmation_state="candidate",
            )
        )
    thread = NetworkThread(
        initiator_agent_id=person.id,
        recipient_agent_id=referring_agent_id,
        matter_id=matter.id,
    )
    session.add(thread)
    await session.commit()
    return auth_headers(client_user.auth_subject), client_user.id, matter.id


def _create_payload(
    referring_profile_id: str,
    receiving_profile_id: str,
    matter_id: str,
    *,
    fact_keys: list[str] | None = None,
    summary: str = "Employment matter requiring specialist representation",
    reason: str = "specialist_expertise",
    idempotency_key: str | None = None,
    save_as_draft: bool = False,
) -> dict[str, object]:
    return {
        "referring_profile_id": referring_profile_id,
        "receiving_profile_id": receiving_profile_id,
        "matter_id": matter_id,
        "fact_keys": fact_keys if fact_keys is not None else ["dispute_type"],
        "summary": summary,
        "reason": reason,
        "idempotency_key": idempotency_key or uuid.uuid4().hex,
        "save_as_draft": save_as_draft,
    }


async def test_connection_prerequisite_refuses_missing_pending_declined_and_blocked(
    request, session
):
    http = request.getfixturevalue("client")
    a, b, c, d = await credentials(session, await parties(session, 4))
    _, _, matter_id = await _setup_client_matter(session, referring_agent_id=a[2])

    # 1. No connection -> 409 connection_required
    r_none = await http.post(
        "/v1/referrals", headers=a[0], json=_create_payload(a[1], b[1], matter_id)
    )
    assert r_none.status_code == 409, r_none.text
    assert r_none.json()["code"] == "connection_required"

    # 2. Pending connection -> 409 connection_required
    inv = await http.post("/v1/connections", headers=a[0], json=conn_body(a, b))
    assert inv.status_code == 200
    conn_ab_id = inv.json()["connection"]["id"]
    r_pending = await http.post(
        "/v1/referrals", headers=a[0], json=_create_payload(a[1], b[1], matter_id)
    )
    assert r_pending.status_code == 409
    assert r_pending.json()["code"] == "connection_required"

    # 3. Declined connection -> 409 connection_required
    dec = await http.post(
        f"/v1/connections/{conn_ab_id}/respond",
        headers=b[0],
        json=conn_body(b, action="decline", revision=1),
    )
    assert dec.status_code == 200
    r_declined = await http.post(
        "/v1/referrals", headers=a[0], json=_create_payload(a[1], b[1], matter_id)
    )
    assert r_declined.status_code == 409
    assert r_declined.json()["code"] == "connection_required"

    # 4. Blocked connection -> 409 connection_required
    blk = await http.post("/v1/connections", headers=a[0], json=conn_body(a, c, action="block"))
    assert blk.status_code == 200
    r_blocked = await http.post(
        "/v1/referrals", headers=a[0], json=_create_payload(a[1], c[1], matter_id)
    )
    assert r_blocked.status_code == 409
    assert r_blocked.json()["code"] == "connection_required"

    # 5. Accepted connection -> succeeds (201)
    await connect_http(http, a, d)
    r_ok = await http.post(
        "/v1/referrals", headers=a[0], json=_create_payload(a[1], d[1], matter_id)
    )
    assert r_ok.status_code == 201, r_ok.text
    assert r_ok.json()["state"] == "awaiting_client_approval"


async def test_client_approval_gate_gives_receiving_lawyer_404_until_approved(request, session):
    http = request.getfixturevalue("client")
    a, b, outsider = await credentials(session, await parties(session, 3))
    client_hdrs, client_user_id, matter_id = await _setup_client_matter(
        session,
        referring_agent_id=a[2],
        confirmed_facts={"dispute_type": "lease_termination", "amount_ngn": "2500000"},
        candidate_facts={"draft_only": "must_never_leak"},
    )
    await connect_http(http, a, b)

    # Connected lawyer B without matter relationship gets 404 trying to refer A's client matter.
    unauth_create = await http.post(
        "/v1/referrals", headers=b[0], json=_create_payload(b[1], a[1], matter_id)
    )
    assert unauth_create.status_code == 404

    created = await http.post(
        "/v1/referrals",
        headers=a[0],
        json=_create_payload(
            a[1],
            b[1],
            matter_id,
            fact_keys=["dispute_type", "draft_only"],
        ),
    )
    assert created.status_code == 201, created.text
    ref = created.json()
    ref_id = ref["id"]
    pkg_hash = ref["package_hash"]
    assert ref["state"] == "awaiting_client_approval"
    assert ref["revision"] == 1
    assert ref["approved_payload"]["confirmed_fact_keys"] == ["dispute_type"]
    # Referring lawyer does not receive raw unshared client fact values, nor candidate facts.
    assert "confirmed_facts" not in ref["approved_payload"]
    assert "must_never_leak" not in json.dumps(ref)

    # Receiving lawyer MUST get 404 before client approves on detail, decide, approve, withdraw.
    assert (await http.get(f"/v1/referrals/{ref_id}", headers=b[0])).status_code == 404
    assert (
        await http.post(
            f"/v1/referrals/{ref_id}/decide",
            headers=b[0],
            json={
                "decision": "accept",
                "expected_revision": 1,
                "expected_hash": pkg_hash,
                "reason_code": "available_for_referral",
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 404
    assert (
        await http.post(
            f"/v1/referrals/{ref_id}/client-approve",
            headers=b[0],
            json={
                "package_hash": pkg_hash,
                "expected_revision": 1,
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 404
    assert (
        await http.post(
            f"/v1/referrals/{ref_id}/withdraw",
            headers=b[0],
            json={
                "expected_revision": 1,
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 404

    # Receiving lawyer inbox MUST be completely empty before client approves.
    b_list = await http.get("/v1/referrals", headers=b[0])
    assert b_list.status_code == 200
    assert b_list.json()["incoming_referrals"] == []
    assert b_list.json()["referrals"] == []

    # Zero notifications for receiving lawyer before client approval.
    b_agent = await session.get(AgentIdentity, b[2])
    assert b_agent is not None
    b_notifs_before = await session.scalar(
        select(func.count())
        .select_from(InAppNotification)
        .where(InAppNotification.principal_id == b_agent.owner_user_id)
    )
    assert b_notifs_before == 0

    # Outsider gets 404 everywhere.
    assert (await http.get(f"/v1/referrals/{ref_id}", headers=outsider[0])).status_code == 404
    assert (
        await http.post(
            f"/v1/referrals/{ref_id}/client-approve",
            headers=outsider[0],
            json={
                "package_hash": pkg_hash,
                "expected_revision": 1,
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 404
    # Referring lawyer cannot approve on client's behalf.
    assert (
        await http.post(
            f"/v1/referrals/{ref_id}/client-approve",
            headers=a[0],
            json={
                "package_hash": pkg_hash,
                "expected_revision": 1,
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 404

    # Client sees referral in pending list and previews exact package + hash.
    c_list = await http.get("/v1/referrals?role=client", headers=client_hdrs)
    assert c_list.status_code == 200
    assert len(c_list.json()["client_referrals"]) == 1
    assert c_list.json()["client_referrals"][0]["id"] == ref_id

    c_detail = await http.get(f"/v1/referrals/{ref_id}", headers=client_hdrs)
    assert c_detail.status_code == 200
    preview = c_detail.json()
    assert preview["package_hash"] == pkg_hash
    assert preview["approved_payload"]["confirmed_facts"] == [
        {"key": "dispute_type", "value": "lease_termination"}
    ]
    assert "must_never_leak" not in json.dumps(preview)

    # Client explicitly approves -> delivered privately to receiving lawyer's inbox.
    approve_op = uuid.uuid4().hex
    approved = await http.post(
        f"/v1/referrals/{ref_id}/client-approve",
        headers=client_hdrs,
        json={
            "package_hash": pkg_hash,
            "expected_revision": 1,
            "operation_id": approve_op,
        },
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["state"] == "sent"
    assert approved.json()["revision"] == 2
    assert approved.json()["client_approved_at"] is not None
    assert approved.json()["replayed"] is False

    # Receiving lawyer now receives 1 content-free notification and sees referral in inbox.
    b_notifs_after = list(
        (
            await session.execute(
                select(InAppNotification).where(
                    InAppNotification.principal_id == b_agent.owner_user_id
                )
            )
        ).scalars()
    )
    assert len(b_notifs_after) == 1
    assert b_notifs_after[0].object_type == "referral"
    assert b_notifs_after[0].status_code == "referral_awaiting_lawyer"
    assert "lease_termination" not in b_notifs_after[0].dedup_key
    assert "Ada" not in b_notifs_after[0].dedup_key

    b_notif_http = await http.get("/v1/notifications", headers=b[0])
    assert b_notif_http.status_code == 200
    assert any(
        n["object_type"] == "referral"
        and n["object_id"] == ref_id
        and n["status_code"] == "referral_awaiting_lawyer"
        for n in b_notif_http.json()["notifications"]
    )

    b_inbox = await http.get("/v1/referrals?role=incoming", headers=b[0])
    assert b_inbox.status_code == 200
    assert len(b_inbox.json()["incoming_referrals"]) == 1
    assert b_inbox.json()["incoming_referrals"][0]["id"] == ref_id

    b_detail = await http.get(f"/v1/referrals/{ref_id}", headers=b[0])
    assert b_detail.status_code == 200
    assert b_detail.json()["approved_payload"]["confirmed_facts"] == [
        {"key": "dispute_type", "value": "lease_termination"}
    ]

    # Receiving lawyer accepts with exact revision + hash + reason_code + operation_id.
    decide_op = uuid.uuid4().hex
    decided = await http.post(
        f"/v1/referrals/{ref_id}/decide",
        headers=b[0],
        json={
            "decision": "accept",
            "expected_revision": 2,
            "expected_hash": pkg_hash,
            "reason_code": "available_for_referral",
            "operation_id": decide_op,
        },
    )
    assert decided.status_code == 200, decided.text
    body = decided.json()
    assert body["state"] == "accepted"
    assert body["revision"] == 3
    assert body["decision_reason_code"] == "available_for_referral"
    assert body["is_engagement"] is False
    assert [ev["action"] for ev in body["history"]] == ["create", "client_approve", "accept"]
    assert client_user_id is not None


async def test_hash_revision_binding_fact_drift_and_connection_block_before_approval(
    request, session
):
    http = request.getfixturevalue("client")
    a, b = await credentials(session, await parties(session, 2))
    client_hdrs, client_user_id, matter_id = await _setup_client_matter(
        session,
        referring_agent_id=a[2],
        confirmed_facts={"dispute_type": "contract_breach"},
    )
    conn_id = await connect_http(http, a, b)

    created = await http.post(
        "/v1/referrals", headers=a[0], json=_create_payload(a[1], b[1], matter_id)
    )
    assert created.status_code == 201
    ref_id = created.json()["id"]
    pkg_hash = created.json()["package_hash"]

    # Wrong package_hash -> 409
    bad_hash = await http.post(
        f"/v1/referrals/{ref_id}/client-approve",
        headers=client_hdrs,
        json={
            "package_hash": "0" * 64,
            "expected_revision": 1,
            "operation_id": uuid.uuid4().hex,
        },
    )
    assert bad_hash.status_code == 409

    # Wrong expected_revision -> 409
    bad_rev = await http.post(
        f"/v1/referrals/{ref_id}/client-approve",
        headers=client_hdrs,
        json={
            "package_hash": pkg_hash,
            "expected_revision": 2,
            "operation_id": uuid.uuid4().hex,
        },
    )
    assert bad_rev.status_code == 409

    # Client corrects the confirmed fact before approving -> live hash drift -> 409 stale!
    old_fact = await session.scalar(
        select(Fact).where(Fact.inquiry_id == matter_id, Fact.key == "dispute_type")
    )
    assert old_fact is not None
    await inquiry_svc.correct_fact(
        session,
        fact_id=old_fact.id,
        owner_user_id=client_user_id,
        new_value="updated_contract_breach",
        if_match="1",
    )
    stale = await http.post(
        f"/v1/referrals/{ref_id}/client-approve",
        headers=client_hdrs,
        json={
            "package_hash": pkg_hash,
            "expected_revision": 1,
            "operation_id": uuid.uuid4().hex,
        },
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "referral_stale"
    # Receiving lawyer still sees 404.
    assert (await http.get(f"/v1/referrals/{ref_id}", headers=b[0])).status_code == 404

    # Fresh referral drafted on updated fact, then connection gets blocked before client approves.
    fresh = await http.post(
        "/v1/referrals", headers=a[0], json=_create_payload(a[1], b[1], matter_id)
    )
    assert fresh.status_code == 201
    fresh_id = fresh.json()["id"]
    fresh_hash = fresh.json()["package_hash"]
    assert fresh_hash != pkg_hash

    block_resp = await http.post(
        f"/v1/connections/{conn_id}/respond",
        headers=b[0],
        json=conn_body(b, action="block", revision=2),
    )
    assert block_resp.status_code == 200

    blocked_approve = await http.post(
        f"/v1/referrals/{fresh_id}/client-approve",
        headers=client_hdrs,
        json={
            "package_hash": fresh_hash,
            "expected_revision": 1,
            "operation_id": uuid.uuid4().hex,
        },
    )
    assert blocked_approve.status_code == 409
    assert blocked_approve.json()["code"] == "connection_required"


async def test_idempotent_create_approve_and_decide_reject_mismatched_intent(request, session):
    http = request.getfixturevalue("client")
    a, b = await credentials(session, await parties(session, 2))
    client_hdrs, _, matter_id = await _setup_client_matter(session, referring_agent_id=a[2])
    await connect_http(http, a, b)

    idem = uuid.uuid4().hex
    payload = _create_payload(a[1], b[1], matter_id, idempotency_key=idem)
    first = await http.post("/v1/referrals", headers=a[0], json=payload)
    assert first.status_code == 201
    assert first.json()["replayed"] is False

    # Exact retry returns existing referral without creating a duplicate.
    retry_create = await http.post("/v1/referrals", headers=a[0], json=payload)
    assert retry_create.status_code == 201
    assert retry_create.json()["id"] == first.json()["id"]
    assert retry_create.json()["replayed"] is True
    assert await session.scalar(select(func.count()).select_from(MatterReferral)) == 1

    # Reusing idempotency_key with changed summary -> 409.
    conflict_create = await http.post(
        "/v1/referrals",
        headers=a[0],
        json={**payload, "summary": "Different referral summary"},
    )
    assert conflict_create.status_code == 409

    ref_id = first.json()["id"]
    pkg_hash = first.json()["package_hash"]

    # Idempotent client-approve.
    approve_op = uuid.uuid4().hex
    app1 = await http.post(
        f"/v1/referrals/{ref_id}/client-approve",
        headers=client_hdrs,
        json={"package_hash": pkg_hash, "expected_revision": 1, "operation_id": approve_op},
    )
    assert app1.status_code == 200 and app1.json()["replayed"] is False
    app2 = await http.post(
        f"/v1/referrals/{ref_id}/client-approve",
        headers=client_hdrs,
        json={"package_hash": pkg_hash, "expected_revision": 1, "operation_id": approve_op},
    )
    assert app2.status_code == 200 and app2.json()["replayed"] is True
    assert app2.json()["revision"] == 2

    # Same operation_id with different hash -> 409.
    app_bad = await http.post(
        f"/v1/referrals/{ref_id}/client-approve",
        headers=client_hdrs,
        json={"package_hash": "f" * 64, "expected_revision": 1, "operation_id": approve_op},
    )
    assert app_bad.status_code == 409

    # Receiving lawyer wrong hash/revision/reason_code rejected before deciding.
    assert (
        await http.post(
            f"/v1/referrals/{ref_id}/decide",
            headers=b[0],
            json={
                "decision": "decline",
                "expected_revision": 2,
                "expected_hash": "a" * 64,
                "reason_code": "conflict_of_interest",
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 409
    assert (
        await http.post(
            f"/v1/referrals/{ref_id}/decide",
            headers=b[0],
            json={
                "decision": "decline",
                "expected_revision": 1,
                "expected_hash": pkg_hash,
                "reason_code": "conflict_of_interest",
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 409
    assert (
        await http.post(
            f"/v1/referrals/{ref_id}/decide",
            headers=b[0],
            json={
                "decision": "decline",
                "expected_revision": 2,
                "expected_hash": pkg_hash,
                "reason_code": "Client Ada has a conflict!",
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 422

    # Idempotent receiving lawyer decline.
    dec_op = uuid.uuid4().hex
    dec1 = await http.post(
        f"/v1/referrals/{ref_id}/decide",
        headers=b[0],
        json={
            "decision": "decline",
            "expected_revision": 2,
            "expected_hash": pkg_hash,
            "reason_code": "conflict_of_interest",
            "operation_id": dec_op,
        },
    )
    assert dec1.status_code == 200
    assert dec1.json()["state"] == "declined"
    assert dec1.json()["replayed"] is False

    dec2 = await http.post(
        f"/v1/referrals/{ref_id}/decide",
        headers=b[0],
        json={
            "decision": "decline",
            "expected_revision": 2,
            "expected_hash": pkg_hash,
            "reason_code": "conflict_of_interest",
            "operation_id": dec_op,
        },
    )
    assert dec2.status_code == 200
    assert dec2.json()["replayed"] is True
    assert dec2.json()["revision"] == 3

    # Reusing decide operation_id with accept -> 409.
    dec_bad = await http.post(
        f"/v1/referrals/{ref_id}/decide",
        headers=b[0],
        json={
            "decision": "accept",
            "expected_revision": 2,
            "expected_hash": pkg_hash,
            "reason_code": "conflict_of_interest",
            "operation_id": dec_op,
        },
    )
    assert dec_bad.status_code == 409

    # Exactly 3 events recorded (create, client_approve, decline).
    event_count = await session.scalar(
        select(func.count()).select_from(ReferralEvent).where(ReferralEvent.referral_id == ref_id)
    )
    assert event_count == 3


async def test_client_decline_and_withdrawal_before_and_after_approval(request, session):
    http = request.getfixturevalue("client")
    a, b = await credentials(session, await parties(session, 2))
    client_hdrs, _, matter_id = await _setup_client_matter(session, referring_agent_id=a[2])
    await connect_http(http, a, b)

    # 1. Client declines referral before approval -> receiving lawyer still gets 404.
    r1 = (
        await http.post(
            "/v1/referrals", headers=a[0], json=_create_payload(a[1], b[1], matter_id)
        )
    ).json()
    declined = await http.post(
        f"/v1/referrals/{r1['id']}/client-decline",
        headers=client_hdrs,
        json={
            "expected_revision": 1,
            "operation_id": uuid.uuid4().hex,
            "reason_code": "prefer_current_counsel",
        },
    )
    assert declined.status_code == 200
    assert declined.json()["state"] == "declined"
    assert declined.json()["client_approved_at"] is None
    assert (await http.get(f"/v1/referrals/{r1['id']}", headers=b[0])).status_code == 404

    # 2. Referring lawyer withdraws before client approval.
    r2 = (
        await http.post(
            "/v1/referrals", headers=a[0], json=_create_payload(a[1], b[1], matter_id)
        )
    ).json()
    w_op = uuid.uuid4().hex
    w2 = await http.post(
        f"/v1/referrals/{r2['id']}/withdraw",
        headers=a[0],
        json={
            "expected_revision": 1,
            "operation_id": w_op,
            "reason_code": "referring_lawyer_withdrawn",
        },
    )
    assert w2.status_code == 200
    assert w2.json()["state"] == "withdrawn"
    assert w2.json()["replayed"] is False
    # Idempotent replay of withdraw.
    w2_replay = await http.post(
        f"/v1/referrals/{r2['id']}/withdraw",
        headers=a[0],
        json={
            "expected_revision": 1,
            "operation_id": w_op,
            "reason_code": "referring_lawyer_withdrawn",
        },
    )
    assert w2_replay.status_code == 200 and w2_replay.json()["replayed"] is True
    # Client can no longer approve withdrawn referral; receiving lawyer still gets 404.
    assert (
        await http.post(
            f"/v1/referrals/{r2['id']}/client-approve",
            headers=client_hdrs,
            json={
                "package_hash": r2["package_hash"],
                "expected_revision": 2,
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 409
    assert (await http.get(f"/v1/referrals/{r2['id']}", headers=b[0])).status_code == 404

    # 3. Client withdraws AFTER approval (sent) but BEFORE receiving lawyer decides.
    r3 = (
        await http.post(
            "/v1/referrals", headers=a[0], json=_create_payload(a[1], b[1], matter_id)
        )
    ).json()
    assert (
        await http.post(
            f"/v1/referrals/{r3['id']}/client-approve",
            headers=client_hdrs,
            json={
                "package_hash": r3["package_hash"],
                "expected_revision": 1,
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 200
    w3 = await http.post(
        f"/v1/referrals/{r3['id']}/withdraw",
        headers=client_hdrs,
        json={
            "expected_revision": 2,
            "operation_id": uuid.uuid4().hex,
            "reason_code": "client_withdrawn",
        },
    )
    assert w3.status_code == 200
    assert w3.json()["state"] == "withdrawn"
    # Receiving lawyer cannot decide once withdrawn.
    late_decide = await http.post(
        f"/v1/referrals/{r3['id']}/decide",
        headers=b[0],
        json={
            "decision": "accept",
            "expected_revision": 3,
            "expected_hash": r3["package_hash"],
            "reason_code": "available_for_referral",
            "operation_id": uuid.uuid4().hex,
        },
    )
    assert late_decide.status_code == 409

    # 4. Cannot withdraw AFTER receiving lawyer accepts.
    r4 = (
        await http.post(
            "/v1/referrals", headers=a[0], json=_create_payload(a[1], b[1], matter_id)
        )
    ).json()
    assert (
        await http.post(
            f"/v1/referrals/{r4['id']}/client-approve",
            headers=client_hdrs,
            json={
                "package_hash": r4["package_hash"],
                "expected_revision": 1,
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 200
    assert (
        await http.post(
            f"/v1/referrals/{r4['id']}/decide",
            headers=b[0],
            json={
                "decision": "accept",
                "expected_revision": 2,
                "expected_hash": r4["package_hash"],
                "reason_code": "available_for_referral",
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 200
    assert (
        await http.post(
            f"/v1/referrals/{r4['id']}/withdraw",
            headers=client_hdrs,
            json={"expected_revision": 3, "operation_id": uuid.uuid4().hex},
        )
    ).status_code == 409


async def test_draft_isolation_and_expiry_block_approval(request, session):
    http = request.getfixturevalue("client")
    a, b = await credentials(session, await parties(session, 2))
    client_hdrs, _, matter_id = await _setup_client_matter(session, referring_agent_id=a[2])
    await connect_http(http, a, b)

    # Draft saved with save_as_draft=True is private to referring lawyer until submitted.
    draft = await http.post(
        "/v1/referrals",
        headers=a[0],
        json=_create_payload(a[1], b[1], matter_id, save_as_draft=True),
    )
    assert draft.status_code == 201
    draft_id = draft.json()["id"]
    assert draft.json()["state"] == "draft"
    assert (await http.get(f"/v1/referrals/{draft_id}", headers=client_hdrs)).status_code == 404
    assert (await http.get(f"/v1/referrals/{draft_id}", headers=b[0])).status_code == 404

    # Submitting the draft moves it to awaiting_client_approval.
    a_agent = await session.get(AgentIdentity, a[2])
    assert a_agent is not None and a_agent.owner_user_id is not None
    submitted = await referral_svc.submit_draft_referral(
        session,
        user_id=a_agent.owner_user_id,
        referral_id=draft_id,
        expected_revision=1,
        operation_id=uuid.uuid4().hex,
    )
    await session.commit()
    assert submitted["state"] == "awaiting_client_approval"
    assert submitted["revision"] == 2

    # Force expiry -> client approval refused with 409 stale.
    row = await session.get(MatterReferral, draft_id)
    assert row is not None
    row.expires_at = datetime.now(UTC) - timedelta(minutes=5)
    await session.commit()

    expired_resp = await http.post(
        f"/v1/referrals/{draft_id}/client-approve",
        headers=client_hdrs,
        json={
            "package_hash": submitted["package_hash"],
            "expected_revision": 2,
            "operation_id": uuid.uuid4().hex,
        },
    )
    assert expired_resp.status_code == 409
    assert expired_resp.json()["code"] == "referral_stale"


async def test_zero_client_pii_in_connection_records_and_notifications(request, session):
    http = request.getfixturevalue("client")
    a, b = await credentials(session, await parties(session, 2))
    sensitive_fact = "Confidential_Client_Ada_99182_Salary"
    sensitive_summary = "Ada Okafor wrongful termination at Meridian Logistics"
    client_hdrs, _, matter_id = await _setup_client_matter(
        session,
        referring_agent_id=a[2],
        confirmed_facts={"salary_details": sensitive_fact},
    )
    await connect_http(http, a, b)

    created = (
        await http.post(
            "/v1/referrals",
            headers=a[0],
            json=_create_payload(
                a[1],
                b[1],
                matter_id,
                fact_keys=["salary_details"],
                summary=sensitive_summary,
                reason="specialist_expertise",
            ),
        )
    ).json()
    assert (
        await http.post(
            f"/v1/referrals/{created['id']}/client-approve",
            headers=client_hdrs,
            json={
                "package_hash": created["package_hash"],
                "expected_revision": 1,
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 200
    assert (
        await http.post(
            f"/v1/referrals/{created['id']}/decide",
            headers=b[0],
            json={
                "decision": "accept",
                "expected_revision": 2,
                "expected_hash": created["package_hash"],
                "reason_code": "available_for_referral",
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 200

    # Verify HTTP connection listings contain ZERO client PII, matter_id, or referral payload.
    for party in (a, b):
        conn_page = await http.get(f"/v1/connections?profile_id={party[1]}", headers=party[0])
        assert conn_page.status_code == 200
        for forbidden in (
            sensitive_fact,
            sensitive_summary,
            "Confidential Client Ada",
            "Ada Okafor",
            matter_id,
            created["id"],
            "salary_details",
        ):
            assert forbidden not in conn_page.text

    # Verify DB ProfessionalConnection and ConnectionCommand rows contain zero client PII.
    conns = list((await session.execute(select(ProfessionalConnection))).scalars())
    cmds = list((await session.execute(select(ConnectionCommand))).scalars())
    assert len(conns) == 1
    assert len(cmds) == 2
    cmd_dump = json.dumps(
        [
            {
                "authority_snapshot": c.authority_snapshot,
                "result_snapshot": c.result_snapshot,
                "client_operation_id": c.client_operation_id,
            }
            for c in cmds
        ]
    )
    for forbidden in (sensitive_fact, sensitive_summary, "Ada", matter_id, created["id"]):
        assert forbidden not in cmd_dump

    # Verify InAppNotification rows are strictly content-free.
    notifs = list((await session.execute(select(InAppNotification))).scalars())
    assert len(notifs) >= 3
    notif_dump = json.dumps(
        [
            {
                "type": n.notification_type,
                "object_type": n.object_type,
                "object_id": n.object_id,
                "status_code": n.status_code,
                "dedup_key": n.dedup_key,
            }
            for n in notifs
        ]
    )
    for forbidden in (sensitive_fact, sensitive_summary, "Ada", "salary_details"):
        assert forbidden not in notif_dump

    # Verify client's /v1/notifications endpoint projects the consent + decision notifications.
    c_notifs = await http.get("/v1/notifications", headers=client_hdrs)
    assert c_notifs.status_code == 200
    codes = {item["status_code"] for item in c_notifs.json()["notifications"]}
    assert "referral_pending_client" in codes
    assert "referral_accepted" in codes
    for forbidden in (sensitive_fact, sensitive_summary, "Ada"):
        assert forbidden not in c_notifs.text


async def test_org_membership_permissions_and_chain_referral_requires_fresh_client_approval(
    request, session
):
    from app.models.identity import Membership, Organisation

    http = request.getfixturevalue("client")
    a, b, c = await credentials(session, await parties(session, 3))
    client_hdrs, _, matter_id = await _setup_client_matter(session, referring_agent_id=a[2])
    await connect_http(http, a, b)
    await connect_http(http, b, c)

    # Convert B's agent to firm-owned to verify explicit PERM_REVIEW enforcement.
    org = Organisation(name="Receiving Firm LLP", org_type="firm")
    reviewer = User(auth_subject="reviewer_" + uuid.uuid4().hex, display_name="Reviewer")
    staff_no_review = User(auth_subject="staff_" + uuid.uuid4().hex, display_name="Staff")
    session.add_all([org, reviewer, staff_no_review])
    await session.flush()
    b_agent = await session.get(AgentIdentity, b[2])
    assert b_agent is not None
    b_agent.owner_user_id = None
    b_agent.owner_org_id = org.id
    session.add_all([
        Membership(
            user_id=reviewer.id,
            organisation_id=org.id,
            role="partner",
            permissions="review,connect",
            status="active",
        ),
        Membership(
            user_id=staff_no_review.id,
            organisation_id=org.id,
            role="staff",
            permissions="edit",
            status="active",
        ),
    ])
    await session.commit()

    reviewer_hdrs = auth_headers(reviewer.auth_subject)
    staff_hdrs = auth_headers(staff_no_review.auth_subject)

    r1 = (
        await http.post(
            "/v1/referrals", headers=a[0], json=_create_payload(a[1], b[1], matter_id)
        )
    ).json()
    assert (
        await http.post(
            f"/v1/referrals/{r1['id']}/client-approve",
            headers=client_hdrs,
            json={
                "package_hash": r1["package_hash"],
                "expected_revision": 1,
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 200

    # Staff without PERM_REVIEW gets 404 on incoming referral; reviewer with PERM_REVIEW succeeds.
    assert (await http.get(f"/v1/referrals/{r1['id']}", headers=staff_hdrs)).status_code == 404
    assert (await http.get(f"/v1/referrals/{r1['id']}", headers=reviewer_hdrs)).status_code == 200
    assert (
        await http.post(
            f"/v1/referrals/{r1['id']}/decide",
            headers=reviewer_hdrs,
            json={
                "decision": "accept",
                "expected_revision": 2,
                "expected_hash": r1["package_hash"],
                "reason_code": "available_for_referral",
                "operation_id": uuid.uuid4().hex,
            },
        )
    ).status_code == 200

    # Staff without PERM_CONNECT cannot refer onward; reviewer with PERM_CONNECT can draft to C.
    assert (
        await http.post(
            "/v1/referrals", headers=staff_hdrs, json=_create_payload(b[1], c[1], matter_id)
        )
    ).status_code == 404
    chain = await http.post(
        "/v1/referrals", headers=reviewer_hdrs, json=_create_payload(b[1], c[1], matter_id)
    )
    assert chain.status_code == 201
    # C still gets 404 until the client explicitly approves the new referral to C.
    assert (await http.get(f"/v1/referrals/{chain.json()['id']}", headers=c[0])).status_code == 404


async def test_referable_matters_list_only_what_the_lawyer_was_already_shown(request, session):
    """The referral form's matter picker: same access rule as create, no client data."""
    http = request.getfixturevalue("client")
    a, b, outsider = await credentials(session, await parties(session, 3))
    client_hdrs, client_user_id, matter_id = await _setup_client_matter(
        session,
        referring_agent_id=a[2],
        confirmed_facts={"dispute_type": "lease_termination", "amount_ngn": "2500000"},
        candidate_facts={"draft_only": "must_never_leak"},
    )
    # A second matter the lawyer can see, later deleted, must drop out of the list.
    _, _, deleted_matter_id = await _setup_client_matter(session, referring_agent_id=a[2])
    deleted = await session.get(Inquiry, deleted_matter_id)
    deleted.status = "deleted"
    # The client's agent sent messages under a mandate sharing dispute_type: that
    # key was disclosed. An unused mandate disclosed nothing, so its key is absent.
    session.add(AgentMandate(
        grantor_user_id=client_user_id, grantee_agent_id=a[2], matter_id=matter_id,
        goal="Ask about representation", shareable_fact_keys="dispute_type",
        messages_used=1,
    ))
    session.add(AgentMandate(
        grantor_user_id=client_user_id, grantee_agent_id=a[2], matter_id=matter_id,
        goal="Unused", shareable_fact_keys="amount_ngn", messages_used=0,
    ))
    await session.commit()
    url = "/v1/referrals/referable-matters"

    listed = await http.get(url, headers=a[0], params={"referring_profile_id": a[1]})
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert [m["matter_id"] for m in body["matters"]] == [matter_id]
    entry = body["matters"][0]
    assert entry["sources"] == ["conversation"]
    assert entry["shared_fact_keys"] == ["dispute_type"]
    assert entry["last_activity_at"]
    # A network thread discloses neither jurisdiction nor topic.
    assert entry["jurisdiction"] is None and entry["topic"] is None
    text = json.dumps(body)
    for private in ("must_never_leak", "lease_termination", "2500000", "draft_only",
                    "Confidential Client Ada", client_user_id, "amount_ngn", "lagos"):
        assert private not in text

    # A connected professional with no link to the matter sees nothing; acting
    # for someone else's profile is a 404, like every other referral access failure.
    await connect_http(http, a, b)
    other = await http.get(url, headers=b[0], params={"referring_profile_id": b[1]})
    assert other.status_code == 200 and other.json() == {"matters": []}
    foreign = await http.get(url, headers=outsider[0], params={"referring_profile_id": a[1]})
    assert foreign.status_code == 404
    assert (await http.get(url, headers=a[0])).status_code == 422

    # Every listed matter is one create_referral accepts.
    created = await http.post(
        "/v1/referrals", headers=a[0],
        json=_create_payload(a[1], b[1], matter_id, fact_keys=entry["shared_fact_keys"]),
    )
    assert created.status_code == 201, created.text


def test_referral_alembic_migration_roundtrip(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "d4f1a8c3b209")
    migrate("upgrade", "head")
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(MatterReferral)) == 0
        assert s.scalar(select(func.count()).select_from(ReferralEvent)) == 0
