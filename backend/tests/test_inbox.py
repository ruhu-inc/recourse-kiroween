"""R10 authenticated network + R13 mandate enforcement (docs/08).

Invariants:
- Sender resolved from the authenticated principal; a non-participant is rejected.
- Duplicate inbound (same thread + client_message_id) => one message, one receipt.
- Mandate bounds recipient, message type and disclosed fact keys.
- A receipt (delivery) is distinct from a substantive response.
"""
import uuid

import pytest
from sqlalchemy import func, select

from app.models.identity import AgentIdentity, User
from app.models.network import AgentInboxReceipt, AgentMandate, NetworkThread
from app.services.inbox import (
    MandateViolationError,
    OutboundMessage,
    SenderMismatchError,
    send_message,
    thread_messages,
)
from tests.conftest import requires_pg

pytestmark = requires_pg


async def _agent(session, atype="personal"):
    u = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="U")
    session.add(u)
    await session.flush()
    a = AgentIdentity(agent_type=atype, owner_user_id=u.id, display_name=atype)
    session.add(a)
    await session.commit()
    return u, a


async def _thread(session, initiator, recipient):
    t = NetworkThread(
        initiator_agent_id=initiator.id, recipient_agent_id=recipient.id,
        purpose="compare services",
    )
    session.add(t)
    await session.commit()
    return t


async def test_send_creates_message_and_receipt(session):
    _, personal = await _agent(session, "personal")
    _, firm_a = await _agent(session, "firm")
    thread = await _thread(session, personal, firm_a)
    msg = await send_message(
        session, authenticated_agent_id=personal.id,
        msg=OutboundMessage(
            thread_id=thread.id, client_message_id="m1",
            recipient_agent_id=firm_a.id, message_type="service_query",
            purpose="do you handle this?",
        ),
    )
    assert msg.sender_agent_id == personal.id
    receipts = (await session.execute(
        select(func.count()).select_from(AgentInboxReceipt).where(
            AgentInboxReceipt.message_id == msg.id
        )
    )).scalar()
    assert receipts == 1


async def test_non_participant_sender_rejected(session):
    """Sender must be an authenticated thread participant (docs/08)."""
    _, personal = await _agent(session, "personal")
    _, firm_a = await _agent(session, "firm")
    _, outsider = await _agent(session, "firm")
    thread = await _thread(session, personal, firm_a)
    with pytest.raises(SenderMismatchError):
        await send_message(
            session, authenticated_agent_id=outsider.id,
            msg=OutboundMessage(
                thread_id=thread.id, client_message_id="m1",
                recipient_agent_id=firm_a.id, message_type="service_query",
                purpose="spoof",
            ),
        )


async def test_duplicate_message_deduplicated(session):
    """Duplicate inbound creates one logical message and one receipt."""
    _, personal = await _agent(session, "personal")
    _, firm_a = await _agent(session, "firm")
    thread = await _thread(session, personal, firm_a)
    out = OutboundMessage(
        thread_id=thread.id, client_message_id="dup1",
        recipient_agent_id=firm_a.id, message_type="service_query", purpose="q",
    )
    m1 = await send_message(session, authenticated_agent_id=personal.id, msg=out)
    m2 = await send_message(session, authenticated_agent_id=personal.id, msg=out)
    assert m1.id == m2.id
    all_msgs = await thread_messages(session, thread.id)
    assert len([m for m in all_msgs if m.client_message_id == "dup1"]) == 1
    receipts = (await session.execute(
        select(func.count()).select_from(AgentInboxReceipt)
    )).scalar()
    assert receipts == 1


async def test_mandate_blocks_recipient_outside_scope(session):
    grantor, personal = await _agent(session, "personal")
    _, firm_a = await _agent(session, "firm")
    _, firm_b = await _agent(session, "firm")
    thread = await _thread(session, personal, firm_b)
    # Mandate names only firm_a as an allowed recipient.
    mandate = AgentMandate(
        grantor_user_id=grantor.id, grantee_agent_id=personal.id, goal="compare",
        allowed_recipient_agent_ids=firm_a.id,
        allowed_message_types="service_query",
        shareable_fact_keys="topic",
    )
    session.add(mandate)
    await session.commit()
    with pytest.raises(MandateViolationError):
        await send_message(
            session, authenticated_agent_id=personal.id,
            msg=OutboundMessage(
                thread_id=thread.id, client_message_id="m1",
                recipient_agent_id=firm_b.id,  # not allowed
                message_type="service_query", purpose="q", mandate_id=mandate.id,
            ),
        )


async def test_mandate_blocks_fact_disclosure_outside_scope(session):
    """A new sensitive field outside the mandate requires fresh approval (R13)."""
    grantor, personal = await _agent(session, "personal")
    _, firm_a = await _agent(session, "firm")
    thread = await _thread(session, personal, firm_a)
    mandate = AgentMandate(
        grantor_user_id=grantor.id, grantee_agent_id=personal.id, goal="compare",
        allowed_recipient_agent_ids=firm_a.id,
        allowed_message_types="service_query,clarification_request",
        shareable_fact_keys="topic,jurisdiction",
    )
    session.add(mandate)
    await session.commit()
    # Disclosing 'amount' (not in shareable set) must be refused.
    with pytest.raises(MandateViolationError):
        await send_message(
            session, authenticated_agent_id=personal.id,
            msg=OutboundMessage(
                thread_id=thread.id, client_message_id="m1",
                recipient_agent_id=firm_a.id, message_type="clarification_request",
                purpose="answer", mandate_id=mandate.id,
                disclosed_fact_keys=("topic", "amount"),
            ),
        )
    # Disclosing only allowed keys succeeds.
    ok = await send_message(
        session, authenticated_agent_id=personal.id,
        msg=OutboundMessage(
            thread_id=thread.id, client_message_id="m2",
            recipient_agent_id=firm_a.id, message_type="clarification_request",
            purpose="answer", mandate_id=mandate.id,
            disclosed_fact_keys=("topic", "jurisdiction"),
        ),
    )
    assert ok.id is not None
