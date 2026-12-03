"""Direct client-to-professional chat under immutable entry grants (R26, Property 12).

Covers consent-and-agent-network task 8.2:
- Entry preview shows & hashes exact Matter, Recipient, purpose, permitted fields,
  fact keys, files, excerpts, workflow version, and expiry.
- Stale preview after fact correction fails closed with 409 stale_preview.
- Property 12: later text/requests cannot widen the grant; revocation or expiry
  between two protected steps denies the second and stops pending work; a fresh
  workflow version requires a fresh confirmation.
- Screening Gate separation: direct-chat grant is disclosure authority only,
  never substantive consent; closed Gate quarantines confidential messages under
  the client principal with zero Recipient rows.
- Same typed-message, idempotency, conflict, and job-status rules as Personal_Agent sends.
"""
from __future__ import annotations

import uuid
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import get_session
from app.main import create_app
from app.models.direct_chat import DirectChatGrant, DirectChatHeldMessage
from app.models.durable import DurableTask, ProcessingJob
from app.models.identity import User
from app.models.network import AgentInboxReceipt, AgentMessage
from app.models.screening import CLEARED, ConflictScreening
from app.services import direct_chat, inquiry_service, task_service
from app.services.direct_chat import DirectChatAuthorityError
from tests.conftest import auth_headers, clear_screening, published_professional, requires_pg

pytestmark = requires_pg


async def _setup_client_and_firm(session: AsyncSession):
    client_user = User(auth_subject="dc_" + uuid.uuid4().hex, display_name="Client")
    session.add(client_user)
    await session.flush()
    matter = await inquiry_service.create_inquiry(
        session, owner_user_id=client_user.id, topic="contract", jurisdiction="lagos",
    )
    amount_fact = await inquiry_service.add_fact(
        session, inquiry_id=matter.id, owner_user_id=client_user.id,
        fact=inquiry_service.FactInput(
            key="amount", value="25000 USD", origin=inquiry_service.USER_ASSERTION,
        ),
    )
    secret_fact = await inquiry_service.add_fact(
        session, inquiry_id=matter.id, owner_user_id=client_user.id,
        fact=inquiry_service.FactInput(
            key="counterparty", value="SecretCounterpartyLLC",
            origin=inquiry_service.USER_ASSERTION,
        ),
    )
    _lawyer, prof_agent, _profile, _cfg = await published_professional(
        session, action_modes={"service_query": "automatic"},
    )
    return client_user, matter, amount_fact, secret_fact, prof_agent


async def _http_client(session: AsyncSession) -> httpx.AsyncClient:
    app = create_app()
    maker = async_sessionmaker(session.bind, expire_on_commit=False, class_=AsyncSession)

    async def _override():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = _override
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://api.test",
    )


async def test_preview_drift_rejected_and_confirm_creates_immutable_grant(session: AsyncSession):
    user, matter, amount_fact, _secret, prof = await _setup_client_and_firm(session)
    other = User(auth_subject="stranger_" + uuid.uuid4().hex, display_name="Other")
    session.add(other)
    await session.commit()

    async with await _http_client(session) as client:
        h = auth_headers(user.auth_subject)
        h_other = auth_headers(other.auth_subject)

        # Foreign user gets 404 on preview.
        assert (await client.post(
            "/v1/direct-chats/preview",
            json={
                "matter_id": matter.id, "recipient_agent_id": prof.id,
                "purpose": "Discuss contract",
            },
            headers=h_other,
        )).status_code == 404

        # Valid preview binds exact Matter, Recipient, purpose, fields, facts, workflow, expiry.
        p1 = await client.post(
            "/v1/direct-chats/preview",
            json={
                "matter_id": matter.id,
                "recipient_agent_id": prof.id,
                "purpose": "Discuss contract claim",
                "permitted_fields": ["free_text", "facts", "files"],
                "permitted_fact_keys": ["amount"],
                "selected_file_ids": ["doc-1"],
                "workflow_version": "direct-chat-v1",
            },
            headers=h,
        )
        assert p1.status_code == 201, p1.text
        pv1 = p1.json()
        assert pv1["matter_id"] == matter.id and pv1["recipient_agent_id"] == prof.id
        assert pv1["permitted_fact_keys"] == ["amount"]
        assert pv1["selected_file_ids"] == ["doc-1"]
        assert len(pv1["preview_hash"]) == 64

        # Correcting the bound fact before confirm invalidates the preview -> 409 stale_preview.
        await inquiry_service.correct_fact(
            session, fact_id=amount_fact.id, owner_user_id=user.id,
            new_value="30000 USD", if_match=str(amount_fact.version),
        )
        stale = await client.post(
            "/v1/direct-chats",
            json={"preview_id": pv1["preview_id"], "expected_hash": pv1["preview_hash"]},
            headers=h,
        )
        assert stale.status_code == 409 and stale.json()["code"] == "stale_preview"

        # Fresh preview after correction succeeds and creates immutable grant.
        p2 = await client.post(
            "/v1/direct-chats/preview",
            json={
                "matter_id": matter.id,
                "recipient_agent_id": prof.id,
                "purpose": "Discuss contract claim",
                "permitted_fields": ["free_text", "facts", "files"],
                "permitted_fact_keys": ["amount"],
                "selected_file_ids": ["doc-1"],
                "workflow_version": "direct-chat-v1",
            },
            headers=h,
        )
        assert p2.status_code == 201
        pv2 = p2.json()
        g = await client.post(
            "/v1/direct-chats",
            json={"preview_id": pv2["preview_id"], "expected_hash": pv2["preview_hash"]},
            headers=h,
        )
        assert g.status_code == 201, g.text
        grant = g.json()
        assert grant["state"] == "active" and grant["revision"] == 1
        assert grant["grant_hash"] == pv2["preview_hash"]
        assert grant["thread_id"] and grant["task_id"]

        # Foreign user gets 404 on GET grant.
        assert (await client.get(
            f"/v1/direct-chats/{grant['grant_id']}", headers=h_other,
        )).status_code == 404


async def test_gate_closed_quarantines_confidential_direct_messages_without_recipient_rows(
    session: AsyncSession,
):
    user, matter, _amt, _secret, prof = await _setup_client_and_firm(session)
    # Note: NO conflict screening clearance has been recorded yet!
    pv = await direct_chat.preview_direct_chat(
        session,
        owner_user_id=user.id,
        matter_id=matter.id,
        recipient_agent_id=prof.id,
        purpose="Discuss confidential dispute",
        permitted_fields=["free_text", "facts"],
        permitted_fact_keys=["amount"],
    )
    grant = await direct_chat.confirm_direct_chat(
        session, owner_user_id=user.id, preview_id=pv.id, expected_hash=pv.preview_hash,
    )

    # Protected step revalidation fails closed when Gate is closed (grant != substantive consent).
    with pytest.raises(DirectChatAuthorityError, match="screening gate is closed"):
        await direct_chat.authorize_protected_step(
            session,
            grant_id=grant.id,
            owner_user_id=user.id,
            attempted_action="read_confidential_facts",
            requested_fields=("facts",),
            requested_fact_keys=("amount",),
            requires_gate=True,
        )

    # Sending a confidential direct message while Gate is closed quarantines it under client.
    async with await _http_client(session) as client:
        h = auth_headers(user.auth_subject)
        resp = await client.post(
            f"/v1/direct-chats/{grant.id}/messages",
            json={
                "client_message_id": "dc-msg-1",
                "message_type": "service_query",
                "text": "Can you review my 25000 USD claim?",
                "disclosed_fact_keys": ["amount"],
            },
            headers=h,
        )
        assert resp.status_code == 202, resp.text
        body = resp.json()
        assert body["state"] == "held"
        assert body["held_message_id"] is not None
        assert body["job_id"] is None and body["message_id"] is None
        assert body["dispatch_state"] == "held"

    # ZERO Recipient-owned messages, receipts, or processing jobs exist!
    assert (await session.execute(
        select(AgentMessage).where(AgentMessage.thread_id == grant.thread_id)
    )).scalars().all() == []
    assert (await session.execute(select(AgentInboxReceipt))).scalars().all() == []
    assert (await session.execute(select(ProcessingJob))).scalars().all() == []
    held_rows = (await session.execute(
        select(DirectChatHeldMessage).where(DirectChatHeldMessage.grant_id == grant.id)
    )).scalars().all()
    assert len(held_rows) == 1 and held_rows[0].owner_user_id == user.id


async def test_property_12_non_widening_revocation_expiry_and_new_workflow_confirmation(
    session: AsyncSession,
):
    user, matter, _amt, _secret, prof = await _setup_client_and_firm(session)
    scr = await clear_screening(
        session, matter_id=matter.id, owner_user_id=user.id, recipient_agent_id=prof.id,
    )
    from app.services import screening as screening_svc

    consent_prev = await screening_svc.preview_substantive_consent(
        session,
        user_id=user.id,
        matter_id=matter.id,
        recipient_agent_id=prof.id,
        purpose="Contract review",
        permitted_fields=["free_text", "facts", "files"],
        fact_keys=["amount"],
        file_ids=["doc-1"],
        excerpt_ids=[],
        package_revision=1,
        reply_scope="document_review",
        valid_days=14,
    )
    await screening_svc.create_substantive_consent(
        session,
        user_id=user.id,
        matter_id=matter.id,
        recipient_agent_id=prof.id,
        screening_id=scr.id,
        screening_revision=scr.revision,
        purpose="Contract review",
        permitted_fields=["free_text", "facts", "files"],
        fact_keys=["amount"],
        file_ids=["doc-1"],
        excerpt_ids=[],
        package_revision=1,
        reply_scope="document_review",
        package_hash=consent_prev["package_hash"],
        valid_days=14,
    )
    await session.commit()
    pv = await direct_chat.preview_direct_chat(
        session,
        owner_user_id=user.id,
        matter_id=matter.id,
        recipient_agent_id=prof.id,
        purpose="Contract review",
        permitted_fields=["free_text", "facts", "files"],
        permitted_fact_keys=["amount"],
        selected_file_ids=["doc-1"],
        workflow_version="direct-chat-v1",
    )
    grant = await direct_chat.confirm_direct_chat(
        session, owner_user_id=user.id, preview_id=pv.id, expected_hash=pv.preview_hash,
    )

    async with await _http_client(session) as client:
        h = auth_headers(user.auth_subject)

        # 1. Multiple messages inside unchanged workflow succeed without fresh confirmation.
        m1 = await client.post(
            f"/v1/direct-chats/{grant.id}/messages",
            json={
                "client_message_id": "m1",
                "text": "Here is our claim amount.",
                "disclosed_fact_keys": ["amount"],
                "selected_file_ids": ["doc-1"],
                "workflow_version": "direct-chat-v1",
            },
            headers=h,
        )
        assert m1.status_code == 202 and m1.json()["state"] == "accepted"
        assert m1.json()["job_id"] is not None

        # Exact replay is idempotent; changed payload on same client_message_id -> 409 conflict.
        m1_dup = await client.post(
            f"/v1/direct-chats/{grant.id}/messages",
            json={
                "client_message_id": "m1",
                "text": "Here is our claim amount.",
                "disclosed_fact_keys": ["amount"],
                "selected_file_ids": ["doc-1"],
                "workflow_version": "direct-chat-v1",
            },
            headers=h,
        )
        assert m1_dup.status_code == 202 and m1_dup.json()["duplicate"] is True
        m1_conflict = await client.post(
            f"/v1/direct-chats/{grant.id}/messages",
            json={
                "client_message_id": "m1",
                "text": "Different text on same id",
                "disclosed_fact_keys": ["amount"],
            },
            headers=h,
        )
        assert m1_conflict.status_code == 409 and m1_conflict.json()["code"] == "duplicate_conflict"

        # 2. Property 12: later message CANNOT widen facts, files, excerpts, leak secrets,
        # or switch workflow_version.
        widen_fact = await client.post(
            f"/v1/direct-chats/{grant.id}/messages",
            json={
                "client_message_id": "m-wide-fact",
                "text": "Adding counterparty",
                "disclosed_fact_keys": ["counterparty"],
            },
            headers=h,
        )
        assert widen_fact.status_code == 403

        widen_file = await client.post(
            f"/v1/direct-chats/{grant.id}/messages",
            json={
                "client_message_id": "m-wide-file",
                "text": "Adding extra doc",
                "selected_file_ids": ["doc-2"],
            },
            headers=h,
        )
        assert widen_file.status_code == 403

        leak_secret = await client.post(
            f"/v1/direct-chats/{grant.id}/messages",
            json={
                "client_message_id": "m-leak",
                "text": "The other side is SecretCounterpartyLLC",
            },
            headers=h,
        )
        assert leak_secret.status_code == 403

        new_workflow = await client.post(
            f"/v1/direct-chats/{grant.id}/messages",
            json={
                "client_message_id": "m-wf2",
                "text": "Switching workflow",
                "workflow_version": "direct-chat-v2",
            },
            headers=h,
        )
        assert new_workflow.status_code == 403

        # 3. Revocation between two protected steps denies the second, cancels task/jobs,
        # and does NOT touch Screening clearance!
        rev = await client.post(f"/v1/direct-chats/{grant.id}/revoke", headers=h)
        assert rev.status_code == 200 and rev.json()["state"] == "revoked"

        after_rev = await client.post(
            f"/v1/direct-chats/{grant.id}/messages",
            json={"client_message_id": "m-after-rev", "text": "Second step after revoke"},
            headers=h,
        )
        assert after_rev.status_code == 403

        task_row = await session.get(DurableTask, grant.task_id, populate_existing=True)
        assert task_row is not None and task_row.state == "cancelled"
        scr_row = await session.get(ConflictScreening, scr.id, populate_existing=True)
        assert scr_row is not None and scr_row.state == CLEARED

    # 4. Expiry between two protected steps denies the second step.
    pv_exp = await direct_chat.preview_direct_chat(
        session,
        owner_user_id=user.id,
        matter_id=matter.id,
        recipient_agent_id=prof.id,
        purpose="Short workflow",
        permitted_fields=["free_text"],
    )
    grant_exp = await direct_chat.confirm_direct_chat(
        session, owner_user_id=user.id, preview_id=pv_exp.id, expected_hash=pv_exp.preview_hash,
    )
    # First protected step succeeds.
    await direct_chat.authorize_protected_step(
        session, grant_id=grant_exp.id, owner_user_id=user.id,
        attempted_action="step_1", requested_fields=("free_text",), requires_gate=True,
    )
    # Advance expiry into the past (by DB time) -> second protected step denied.
    row_exp = await session.get(DirectChatGrant, grant_exp.id, populate_existing=True)
    assert row_exp is not None
    row_exp.expires_at = await task_service.database_time(session) - timedelta(seconds=5)
    await session.commit()
    with pytest.raises(DirectChatAuthorityError, match="expired"):
        await direct_chat.authorize_protected_step(
            session, grant_id=grant_exp.id, owner_user_id=user.id,
            attempted_action="step_2", requested_fields=("free_text",), requires_gate=True,
        )


async def test_held_message_is_listed_and_sent_once_after_the_gate_opens(session: AsyncSession):
    user, matter, _amt, _secret, prof = await _setup_client_and_firm(session)
    pv = await direct_chat.preview_direct_chat(
        session, owner_user_id=user.id, matter_id=matter.id, recipient_agent_id=prof.id,
        purpose="consultation_request", permitted_fields=["free_text", "facts"],
        permitted_fact_keys=["amount"],
    )
    grant = await direct_chat.confirm_direct_chat(
        session, owner_user_id=user.id, preview_id=pv.id, expected_hash=pv.preview_hash,
    )
    msg = {"client_message_id": "dc-held-1", "message_type": "capability_query",
           "text": "Can you help with my claim?", "disclosed_fact_keys": ["amount"]}
    async with await _http_client(session) as client:
        h = auth_headers(user.auth_subject)
        first = await client.post(f"/v1/direct-chats/{grant.id}/messages", json=msg, headers=h)
        assert first.status_code == 202 and first.json()["state"] == "held"
        view = (await client.get(f"/v1/direct-chats/{grant.id}", headers=h)).json()
        assert [m["client_message_id"] for m in view["held_messages"]] == ["dc-held-1"]
        assert view["held_messages"][0]["fact_keys"] == ["amount"]
        # Still closed: sending it again keeps it held and sends nothing.
        again = await client.post(f"/v1/direct-chats/{grant.id}/messages", json=msg, headers=h)
        assert again.json()["state"] == "held"
        assert (await session.execute(select(AgentMessage).where(
            AgentMessage.thread_id == grant.thread_id))).scalars().all() == []

    scr = await clear_screening(
        session, matter_id=matter.id, owner_user_id=user.id, recipient_agent_id=prof.id,
    )
    scr.permitted_purpose = "consultation_request"
    await session.commit()
    from app.services import screening as screening_svc

    consent = await screening_svc.preview_substantive_consent(
        session, user_id=user.id, matter_id=matter.id, recipient_agent_id=prof.id,
        purpose="consultation_request", permitted_fields=["free_text", "facts"],
        fact_keys=["amount"], valid_days=2,
    )
    await screening_svc.create_substantive_consent(
        session, user_id=user.id, matter_id=matter.id, recipient_agent_id=prof.id,
        screening_id=scr.id, screening_revision=scr.revision, purpose="consultation_request",
        permitted_fields=["free_text", "facts"], fact_keys=["amount"],
        package_hash=consent["package_hash"], valid_days=2,
    )
    await session.commit()

    async with await _http_client(session) as client:
        h = auth_headers(user.auth_subject)
        status = (await client.get(f"/v1/conflict-screenings/{scr.id}", headers=h)).json()
        assert status["permitted_purpose"] == "consultation_request"
        sent = await client.post(f"/v1/direct-chats/{grant.id}/messages", json=msg, headers=h)
        assert sent.status_code == 202 and sent.json()["state"] == "accepted", sent.text
        replay = await client.post(f"/v1/direct-chats/{grant.id}/messages", json=msg, headers=h)
        assert replay.json()["duplicate"] is True
        view = (await client.get(f"/v1/direct-chats/{grant.id}", headers=h)).json()
        assert view["held_messages"] == []
        # The person sees their own words in the thread; the firm's owner doesn't get them here.
        mine = (await client.get(f"/v1/agent-network/threads/{grant.thread_id}", headers=h)).json()
        assert [m["own_text"] for m in mine["messages"]] == ["Can you help with my claim?"]
        firm_owner = await session.get(User, prof.owner_user_id)
        theirs = (await client.get(f"/v1/agent-network/threads/{grant.thread_id}",
                                   headers=auth_headers(firm_owner.auth_subject))).json()
        assert [m["own_text"] for m in theirs["messages"]] == [None]
    rows = (await session.execute(select(AgentMessage).where(
        AgentMessage.thread_id == grant.thread_id))).scalars().all()
    assert len(rows) == 1
    held = (await session.execute(select(DirectChatHeldMessage).where(
        DirectChatHeldMessage.grant_id == grant.id))).scalar_one()
    assert held.state == "released"
    # The firm's side accepts it: the same payload hash every peer request
    # carries, and the open chat as its scope (no disclosure mandate).
    import hashlib

    sent_row = rows[0]
    # It was admitted to the owner's daily message budget like any sent message,
    # so the owner's allowance isn't withheld as "unallocated".
    from app.models.message_budget import MessageAdmission
    from app.services import message_budget

    assert await session.get(MessageAdmission, sent_row.id) is not None
    assert await message_budget.unallocated_gap(session, f"user:{user.id}") is None
    assert sent_row.payload_hash == hashlib.sha256(
        f"{sent_row.message_type}\n{sent_row.purpose}\n{sent_row.payload}".encode()).hexdigest()
    await task_service.validate_peer_request(session, sent_row)
    # The firm's lists name the conversation by the enquirer's question.
    from app.models.network import NetworkThread
    from app.services import thread_control

    thread = await session.get(NetworkThread, grant.thread_id)
    assert await thread_control.subject(session, thread) == "Can you help with my claim?"
    await direct_chat.revoke_direct_chat(session, grant_id=grant.id, owner_user_id=user.id)
    with pytest.raises(task_service.TaskStateError):
        await task_service.validate_peer_request(session, sent_row)


async def test_an_open_direct_chat_authorises_its_own_task_until_it_ends(session: AsyncSession):
    # The firm's processing runs under the chat's task, which has no disclosure
    # mandate: the chat itself is its authority (the Gate checked each message).
    user, matter, _amt, _secret, prof = await _setup_client_and_firm(session)
    pv = await direct_chat.preview_direct_chat(
        session, owner_user_id=user.id, matter_id=matter.id, recipient_agent_id=prof.id,
        purpose="consultation_request", permitted_fields=["free_text"],
    )
    grant = await direct_chat.confirm_direct_chat(
        session, owner_user_id=user.id, preview_id=pv.id, expected_hash=pv.preview_hash,
    )
    assert grant.task_id is not None
    await task_service.validate_task(session, grant.task_id, permissions=True)
    await direct_chat.revoke_direct_chat(session, grant_id=grant.id, owner_user_id=user.id)
    with pytest.raises(task_service.TaskStateError):
        await task_service.validate_task(session, grant.task_id, permissions=True)
