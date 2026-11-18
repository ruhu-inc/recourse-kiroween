"""R10/R13 inbox authority. Includes the four bypasses the semantic review
reproduced: omitting the mandate, exceeding the budget, smuggling undeclared
private content, and addressing a non-participant.
"""
import json
import uuid

import pytest
from sqlalchemy import func, select

from app.models.identity import AgentIdentity, User
from app.models.network import AgentInboxReceipt, AgentMandate, NetworkThread
from app.services import task_service
from app.services.inbox import (
    DuplicateConflictError,
    MandateViolationError,
    OutboundMessage,
    SenderMismatchError,
    send_message,
)
from tests.conftest import grant_test_mandate, requires_pg

pytestmark = requires_pg


async def _agent(session, atype="personal"):
    u = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="U")
    session.add(u)
    await session.flush()
    a = AgentIdentity(agent_type=atype, owner_user_id=u.id, display_name=atype)
    session.add(a)
    await session.commit()
    return a


async def _thread(session, a, b):
    mandate = (await session.execute(
        select(AgentMandate).where(AgentMandate.grantee_agent_id == a.id)
        .order_by(AgentMandate.created_at.desc()).limit(1)
    )).scalar_one_or_none()
    t = NetworkThread(initiator_agent_id=a.id, recipient_agent_id=b.id,
                      matter_id=mandate.matter_id if mandate else None)
    session.add(t)
    await session.commit()
    return t


def _q(thread, recipient, cid="m1", mandate=None, keys=(), payload="Do you handle this?"):
    return OutboundMessage(
        thread_id=thread.id, client_message_id=cid, recipient_agent_id=recipient.id,
        message_type="service_query", purpose="service query", payload=payload,
        mandate_id=mandate.id if mandate else None, disclosed_fact_keys=keys,
    )


async def test_send_with_mandate_creates_message_receipt_and_server_payload(session):
    me, firm = await _agent(session), await _agent(session, "firm")
    _, mandate = await grant_test_mandate(
        session, personal_agent=me, recipients=[firm],
        facts={"jurisdiction": "lagos", "amount": "500000"},
    )
    thread = await _thread(session, me, firm)
    from tests.conftest import send_approved_request
    msg = await send_approved_request(session, authenticated_agent_id=me.id,
                                      msg=_q(thread, firm, mandate=mandate, keys=("jurisdiction",)))
    body = json.loads(msg.payload)
    # Server built the facts block from confirmed facts; amount is absent.
    assert body["facts"] == {"jurisdiction": "lagos"}
    receipts = (await session.execute(select(func.count()).select_from(AgentInboxReceipt)
                                      .where(AgentInboxReceipt.message_id == msg.id))).scalar()
    assert receipts == 1


async def test_omitting_mandate_is_rejected(session):
    """Exploit 1: previously, leaving out mandate_id skipped all checks."""
    me, firm = await _agent(session), await _agent(session, "firm")
    thread = await _thread(session, me, firm)
    with pytest.raises(MandateViolationError, match="mandate is required"):
        await send_message(session, authenticated_agent_id=me.id, msg=_q(thread, firm))


async def test_revoked_mandate_cannot_be_bypassed(session):
    me, firm = await _agent(session), await _agent(session, "firm")
    _, mandate = await grant_test_mandate(session, personal_agent=me, recipients=[firm])
    mandate.state = "revoked"
    await session.commit()
    thread = await _thread(session, me, firm)
    sender_id = me.id
    first = _q(thread, firm, mandate=mandate)
    second = _q(thread, firm, cid="m2")
    with pytest.raises(MandateViolationError):
        await send_message(session, authenticated_agent_id=sender_id, msg=first)
    with pytest.raises(MandateViolationError):
        await send_message(session, authenticated_agent_id=sender_id, msg=second)


async def test_message_budget_is_enforced(session):
    """Exploit 2: max_messages was stored but never enforced."""
    me, firm = await _agent(session), await _agent(session, "firm")
    _, mandate = await grant_test_mandate(session, personal_agent=me, recipients=[firm],
                                          max_messages=2)
    thread = await _thread(session, me, firm)
    for i in range(2):
        await send_message(session, authenticated_agent_id=me.id,
                           msg=_q(thread, firm, cid=f"m{i}", mandate=mandate))
    mandate_id = mandate.id
    with pytest.raises(task_service.TaskLimitError, match="budget exhausted") as error:
        await send_message(session, authenticated_agent_id=me.id,
                           msg=_q(thread, firm, cid="m3", mandate=mandate))
    task = await task_service.load_task(session, error.value.task_id)
    mandate = await session.get(AgentMandate, mandate_id)
    assert task.state == "expired" and "message budget" in task.stop_reason
    assert task.messages_used == mandate.messages_used == 2


async def test_idempotent_retry_does_not_spend_budget(session):
    me, firm = await _agent(session), await _agent(session, "firm")
    _, mandate = await grant_test_mandate(session, personal_agent=me, recipients=[firm])
    thread = await _thread(session, me, firm)
    m1 = await send_message(session, authenticated_agent_id=me.id,
                            msg=_q(thread, firm, mandate=mandate))
    m2 = await send_message(session, authenticated_agent_id=me.id,
                            msg=_q(thread, firm, mandate=mandate))
    assert m1.id == m2.id
    await session.refresh(mandate)
    assert mandate.messages_used == 1


async def test_retry_with_different_content_conflicts(session):
    me, firm = await _agent(session), await _agent(session, "firm")
    _, mandate = await grant_test_mandate(session, personal_agent=me, recipients=[firm])
    thread = await _thread(session, me, firm)
    await send_message(session, authenticated_agent_id=me.id,
                       msg=_q(thread, firm, mandate=mandate))
    # Re-bind the mandate so the question gate passes and the idempotency check
    # (same client_message_id, different content) is what is under test.
    mandate.question = "different"
    await session.commit()
    with pytest.raises(DuplicateConflictError):
        await send_message(session, authenticated_agent_id=me.id,
                           msg=_q(thread, firm, mandate=mandate, payload="different"))


async def test_undeclared_private_content_is_refused(session):
    """Exploit 3: caller listed safe keys but put a private value in free text."""
    me, firm = await _agent(session), await _agent(session, "firm")
    _, mandate = await grant_test_mandate(
        session, personal_agent=me, recipients=[firm],
        facts={"jurisdiction": "lagos", "amount": "500000"},
        question="My claim is 500000, can you help?",
    )
    thread = await _thread(session, me, firm)
    with pytest.raises(MandateViolationError, match="undisclosed fact 'amount'"):
        await send_message(session, authenticated_agent_id=me.id, msg=_q(
            thread, firm, mandate=mandate, keys=("jurisdiction",),
            payload="My claim is 500000, can you help?"))


async def test_disclosure_key_outside_mandate_refused(session):
    me, firm = await _agent(session), await _agent(session, "firm")
    _, mandate = await grant_test_mandate(session, personal_agent=me, recipients=[firm],
                                          facts={"amount": "500000"})
    thread = await _thread(session, me, firm)
    with pytest.raises(MandateViolationError, match="outside mandate"):
        await send_message(session, authenticated_agent_id=me.id,
                           msg=_q(thread, firm, mandate=mandate, keys=("amount",)))


async def test_non_participant_recipient_rejected(session):
    """Exploit 4: recipient need not have been a participant in the thread."""
    me, firm_a, firm_b = (await _agent(session), await _agent(session, "firm"),
                          await _agent(session, "firm"))
    _, mandate = await grant_test_mandate(session, personal_agent=me,
                                          recipients=[firm_a, firm_b])
    thread = await _thread(session, me, firm_a)
    with pytest.raises(SenderMismatchError, match="other thread participant"):
        await send_message(session, authenticated_agent_id=me.id,
                           msg=_q(thread, firm_b, mandate=mandate))


async def test_non_participant_sender_rejected(session):
    me, firm, outsider = (await _agent(session), await _agent(session, "firm"),
                          await _agent(session, "firm"))
    thread = await _thread(session, me, firm)
    with pytest.raises(SenderMismatchError):
        await send_message(session, authenticated_agent_id=outsider.id, msg=_q(thread, me))


async def test_mandate_of_another_agent_cannot_be_used(session):
    me, other, firm = (await _agent(session), await _agent(session),
                       await _agent(session, "firm"))
    _, mandate = await grant_test_mandate(session, personal_agent=other, recipients=[firm])
    thread = await _thread(session, me, firm)
    with pytest.raises(MandateViolationError, match="not granted to this agent"):
        await send_message(session, authenticated_agent_id=me.id,
                           msg=_q(thread, firm, mandate=mandate))


async def test_expired_mandate_rejected(session):
    me, firm = await _agent(session), await _agent(session, "firm")
    _, mandate = await grant_test_mandate(session, personal_agent=me, recipients=[firm])
    mandate.expires_at = "2020-01-01"
    await session.commit()
    thread = await _thread(session, me, firm)
    with pytest.raises(MandateViolationError, match="expired"):
        await send_message(session, authenticated_agent_id=me.id,
                           msg=_q(thread, firm, mandate=mandate))


async def test_cancel_needs_no_mandate(session):
    me, firm = await _agent(session), await _agent(session, "firm")
    thread = await _thread(session, me, firm)
    msg = await send_message(session, authenticated_agent_id=me.id, msg=OutboundMessage(
        thread_id=thread.id, client_message_id="c1", recipient_agent_id=firm.id,
        message_type="cancel", purpose="stop"))
    assert msg.message_type == "cancel"
    _ = AgentMandate  # imported for type clarity
