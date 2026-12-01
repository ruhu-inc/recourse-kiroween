"""M2 end-to-end network proof (docs/07 section 15, steps 1-9) on the REAL flow.

One personal agent, two independently-owned professional agents with published
configurations, a bounded mandate, authenticated requests, an automatic reply
from Firm A and a bound review gate from Firm B, worker restart without duplicate
outreach, fact persistence and correction, and firm isolation.
"""
import json

import pytest
from sqlalchemy import func, select

from app.llm.mock_provider import MockProvider
from app.models.durable import DurableTask, OutboxEvent
from app.models.network import AgentMandate, HumanReview, NetworkThread
from app.services import professional_agent as pa
from app.services.durable_step import StaleLeaseError, StepRequest, commit_step
from app.services.inbox import OutboundMessage, thread_messages
from app.services.inquiry_service import (
    USER_ASSERTION,
    FactInput,
    add_fact,
    correct_fact,
    create_inquiry,
    current_facts,
)
from app.services.lease import acquire_lease
from tests.conftest import (
    clear_screening,
    personal_agent,
    published_professional,
    requires_pg,
    send_approved_request,
)

pytestmark = requires_pg


@pytest.mark.scenario("A16")
async def test_m2_full_network_proof(session, enable_autonomous_release):
    me = await personal_agent(session)
    lawyer_a, firm_a, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    lawyer_b, firm_b, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    assert len({me.id, firm_a.id, firm_b.id}) == 3
    assert lawyer_a.id != lawyer_b.id  # independently owned

    inquiry = await create_inquiry(session, owner_user_id=me.owner_user_id,
                                   jurisdiction="j", topic="services_contract")
    for k, v in {"amount": "500000", "jurisdiction": "j", "topic": "services_contract"}.items():
        await add_fact(session, inquiry_id=inquiry.id, owner_user_id=me.owner_user_id,
                       fact=FactInput(key=k, value=v, origin=USER_ASSERTION))

    mandate = AgentMandate(
        grantor_user_id=me.owner_user_id, grantee_agent_id=me.id, matter_id=inquiry.id,
        goal="Ask two firms whether they handle this",
        allowed_recipient_agent_ids=f"{firm_a.id},{firm_b.id}",
        allowed_message_types="service_query", shareable_fact_keys="topic,jurisdiction",
        max_messages=6,
        question=json.dumps({"question": "Do you handle this issue here?", "category": "p"}),
    )
    task = DurableTask(owner_user_id=me.owner_user_id, agent_id=me.id, matter_id=inquiry.id,
                       goal=mandate.goal, max_messages=6)
    thread_a = NetworkThread(initiator_agent_id=me.id, recipient_agent_id=firm_a.id,
                             matter_id=inquiry.id)
    thread_b = NetworkThread(initiator_agent_id=me.id, recipient_agent_id=firm_b.id,
                             matter_id=inquiry.id)
    session.add_all([mandate, task, thread_a, thread_b])
    await session.commit()
    for firm in (firm_a, firm_b):
        await clear_screening(session, matter_id=inquiry.id, owner_user_id=me.owner_user_id,
                              recipient_agent_id=firm.id)

    async def request(thread, firm, cid):
        return await send_approved_request(
            session,
            authenticated_agent_id=me.id,
            msg=OutboundMessage(
                thread_id=thread.id,
                client_message_id=cid,
                recipient_agent_id=firm.id,
                message_type="service_query",
                purpose="service query",
                payload=json.dumps({"question": "Do you handle this issue here?", "category": "p"}),
                task_id=task.id,
                mandate_id=mandate.id,
                disclosed_fact_keys=("topic", "jurisdiction"),
            ),
        )

    lease = await acquire_lease(session, task.id)
    await commit_step(session, StepRequest(
        task_id=task.id, step_id="dispatch_b", fencing_token=lease.fencing_token,
        expected_state_revision=lease.state_revision, input_hash="b1",
        next_state="waiting_for_agent", outbox_type="peer_message",
        outbox_payload={"to": "firm_b"}, outbox_idempotency_key="dispatch_b", message_cost=1,
    ))
    to_a = await request(thread_a, firm_a, "to_a")
    to_b = await request(thread_b, firm_b, "to_b")
    assert "500000" not in to_a.payload and "500000" not in to_b.payload

    reply_a = await pa.handle_request(session, MockProvider(), inbound=to_a,
                                      jurisdiction="j", category="p")
    reply_b = await pa.handle_request(session, MockProvider(), inbound=to_b,
                                      jurisdiction="j", category="p")
    assert reply_a.outcome == "answered"
    assert reply_b.outcome == "review_opened"
    gate = await session.get(HumanReview, reply_b.review_id)
    assert gate.thread_id == thread_b.id and gate.originating_message_id == to_b.id
    await session.commit()  # Persist worker output before simulating its replacement.

    # Worker restart: the stale lease cannot re-dispatch.
    new_lease = await acquire_lease(session, task.id)
    assert new_lease.fencing_token > lease.fencing_token
    with pytest.raises(StaleLeaseError):
        await commit_step(session, StepRequest(
            task_id=task.id, step_id="dispatch_b_dup", fencing_token=lease.fencing_token,
            expected_state_revision=lease.state_revision, input_hash="b1",
            next_state="waiting_for_agent", outbox_type="peer_message",
            outbox_payload={"to": "firm_b"}, outbox_idempotency_key="dispatch_b",
            message_cost=1,
        ))
    assert (await session.execute(select(func.count()).select_from(OutboxEvent)
                                  .where(OutboxEvent.idempotency_key == "dispatch_b"))
            ).scalar() == 1
    for row in (me, inquiry, firm_a, firm_b, thread_a, thread_b):
        await session.refresh(row)
    await session.refresh(gate)
    assert gate.state == "pending"  # restart never approves

    facts = await current_facts(session, inquiry_id=inquiry.id, owner_user_id=me.owner_user_id)
    amount = next(f for f in facts if f.key == "amount")
    await correct_fact(session, fact_id=amount.id, owner_user_id=me.owner_user_id,
                       new_value="750000", if_match=str(amount.version))
    after = await current_facts(session, inquiry_id=inquiry.id, owner_user_id=me.owner_user_id)
    assert {f.value for f in after if f.key == "amount"} == {"750000"}

    a_parts = {m.sender_agent_id for m in await thread_messages(session, thread_a.id)}
    b_parts = {m.sender_agent_id for m in await thread_messages(session, thread_b.id)}
    assert firm_b.id not in a_parts and firm_a.id not in b_parts
    _ = json  # payloads are JSON
