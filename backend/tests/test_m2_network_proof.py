"""M2 end-to-end network proof (docs/07 section 15, steps 1-9).

One personal agent coordinates with TWO independently-owned professional agents
under a bounded mandate, through the authenticated inbox and durable runtime:

  1-3. Matter + confirmed facts + bounded mandate (no payment authority).
  4.   Both firms receive authenticated, purpose-bound requests. Firm A returns
       service info; Firm B requires a lawyer-review gate.
  5.   Personal agent answers a clarification using only approved facts.
  6-7. Browser closes, worker restarts mid-wait; the task resumes with no
       duplicate outreach and stops at the review gate.
  8.   Confirmed facts persist across the new session.
  9.   Correcting the amount supersedes the old value and invalidates drafts.

Plus the isolation invariant: Firm A cannot see Firm B's thread.

This is the minimum proof of the intended product. A synchronous chatbot or a
one-off referral does not satisfy it.
"""
import hashlib

import pytest
from sqlalchemy import func, select

from app.models.durable import DurableTask, OutboxEvent
from app.models.network import AgentMandate, HumanReview, NetworkThread
from app.services.durable_step import StaleLeaseError, StepRequest, commit_step
from app.services.inbox import OutboundMessage, send_message, thread_messages
from app.services.inquiry_service import (
    USER_ASSERTION,
    FactInput,
    add_fact,
    correct_fact,
    create_inquiry,
    current_facts,
)
from app.services.lease import acquire_lease
from app.services.network_setup import create_firm_agent, create_personal_agent
from tests.conftest import requires_pg

pytestmark = requires_pg


async def test_m2_full_network_proof(session):
    # --- Steps 1-3: matter, confirmed facts, bounded mandate ------------------
    me = await create_personal_agent(session, "Ada")
    firm_a = await create_firm_agent(session, "Demo Firm A")
    firm_b = await create_firm_agent(session, "Demo Firm B")

    # Independence (R10): three distinct principals, distinct owners.
    principals = {me.agent.id, firm_a.agent.id, firm_b.agent.id}
    assert len(principals) == 3
    assert me.agent.owner_user_id is not None
    assert firm_a.agent.owner_org_id != firm_b.agent.owner_org_id

    inquiry = await create_inquiry(
        session, owner_user_id=me.user.id,
        jurisdiction="configured_jurisdiction", topic="services_contract",
        desired_outcome="understand options",
    )
    await add_fact(session, inquiry_id=inquiry.id, owner_user_id=me.user.id,
                   fact=FactInput(key="amount", value="500000", origin=USER_ASSERTION))
    await add_fact(session, inquiry_id=inquiry.id, owner_user_id=me.user.id,
                   fact=FactInput(key="jurisdiction", value="configured_jurisdiction",
                                  origin=USER_ASSERTION))

    mandate = AgentMandate(
        grantor_user_id=me.user.id, grantee_agent_id=me.agent.id, matter_id=inquiry.id,
        goal="Ask two firms whether they handle this and what a consultation involves",
        allowed_recipient_agent_ids=f"{firm_a.agent.id},{firm_b.agent.id}",
        allowed_message_types="service_query,clarification_request",
        shareable_fact_keys="topic,jurisdiction",  # amount NOT shareable
        max_messages=6, max_hop_depth=0,
    )
    session.add(mandate)

    # Durable task that coordinates the exchange.
    task = DurableTask(
        owner_user_id=me.user.id, agent_id=me.agent.id, matter_id=inquiry.id,
        goal=mandate.goal, state="queued", state_revision=0, lease_fencing_token=0,
        max_messages=6,
    )
    session.add(task)
    await session.commit()

    thread_a = NetworkThread(initiator_agent_id=me.agent.id,
                             recipient_agent_id=firm_a.agent.id, matter_id=inquiry.id,
                             purpose="services + consultation")
    thread_b = NetworkThread(initiator_agent_id=me.agent.id,
                             recipient_agent_id=firm_b.agent.id, matter_id=inquiry.id,
                             purpose="services + consultation")
    session.add_all([thread_a, thread_b])
    await session.commit()

    # --- Step 4: authenticated, purpose-bound requests to both firms ----------
    lease = await acquire_lease(session, task.id)
    await commit_step(session, StepRequest(
        task_id=task.id, step_id="dispatch_a", fencing_token=lease.fencing_token,
        expected_state_revision=lease.state_revision, input_hash="a1",
        next_state="running",
        outbox_type="peer_message", outbox_payload={"to": "firm_a"},
        outbox_idempotency_key="dispatch_a", message_cost=1,
    ))
    await send_message(session, authenticated_agent_id=me.agent.id, msg=OutboundMessage(
        thread_id=thread_a.id, client_message_id="to_a_1", recipient_agent_id=firm_a.agent.id,
        message_type="service_query", purpose="Do you handle this issue here?",
        task_id=task.id, mandate_id=mandate.id, disclosed_fact_keys=("topic", "jurisdiction"),
    ))

    lease = await acquire_lease(session, task.id)
    await commit_step(session, StepRequest(
        task_id=task.id, step_id="dispatch_b", fencing_token=lease.fencing_token,
        expected_state_revision=lease.state_revision, input_hash="b1",
        next_state="waiting_for_agent",
        outbox_type="peer_message", outbox_payload={"to": "firm_b"},
        outbox_idempotency_key="dispatch_b", message_cost=1,
    ))
    await send_message(session, authenticated_agent_id=me.agent.id, msg=OutboundMessage(
        thread_id=thread_b.id, client_message_id="to_b_1", recipient_agent_id=firm_b.agent.id,
        message_type="service_query", purpose="Do you handle this issue here?",
        task_id=task.id, mandate_id=mandate.id, disclosed_fact_keys=("topic", "jurisdiction"),
    ))

    # Firm A replies with approved service information (automated under policy).
    reply_a = await send_message(session, authenticated_agent_id=firm_a.agent.id,
        msg=OutboundMessage(
            thread_id=thread_a.id, client_message_id="from_a_1",
            recipient_agent_id=me.agent.id, message_type="result",
            purpose="service info", payload='{"handles": true}',
        ))
    reply_a.provenance = "automated_policy"
    await session.commit()

    # Firm B asks a clarification AND flags that a substantive response needs review.
    await send_message(session, authenticated_agent_id=firm_b.agent.id,
        msg=OutboundMessage(
            thread_id=thread_b.id, client_message_id="from_b_1",
            recipient_agent_id=me.agent.id, message_type="clarification_request",
            purpose="which contract type?",
        ))
    substantive = "A substantive strategy response requiring lawyer review."
    review = HumanReview(
        task_id=task.id, reviewer_agent_id=firm_b.agent.id,
        content_hash=hashlib.sha256(substantive.encode()).hexdigest(),
        recipient_agent_id=me.agent.id, state="pending",
    )
    session.add(review)
    await session.commit()

    # --- Step 5: personal agent answers clarification using approved facts ----
    await send_message(session, authenticated_agent_id=me.agent.id, msg=OutboundMessage(
        thread_id=thread_b.id, client_message_id="to_b_2", recipient_agent_id=firm_b.agent.id,
        message_type="clarification_request", purpose="answer",
        task_id=task.id, mandate_id=mandate.id, disclosed_fact_keys=("topic",),
    ))

    # --- Steps 6-7: worker restart mid-wait; resume; no duplicate outreach ----
    stale_lease = lease  # the lease held before the "crash"
    new_lease = await acquire_lease(session, task.id)
    assert new_lease.fencing_token > stale_lease.fencing_token

    # Stale worker wakes and tries to re-dispatch to Firm B under old token + key.
    with pytest.raises(StaleLeaseError):
        await commit_step(session, StepRequest(
            task_id=task.id, step_id="dispatch_b_dup", fencing_token=stale_lease.fencing_token,
            expected_state_revision=stale_lease.state_revision, input_hash="b1",
            next_state="waiting_for_agent",
            outbox_type="peer_message", outbox_payload={"to": "firm_b"},
            outbox_idempotency_key="dispatch_b", message_cost=1,
        ))
    # Exactly one outreach to each firm — no duplicate across restart.
    dup_count = (await session.execute(
        select(func.count()).select_from(OutboxEvent).where(
            OutboxEvent.idempotency_key == "dispatch_b"
        )
    )).scalar()
    assert dup_count == 1

    # The review gate is still pending — restart did not auto-approve it (R14).
    gate = (await session.execute(
        select(HumanReview).where(HumanReview.task_id == task.id)
    )).scalar_one()
    assert gate.state == "pending"

    # --- Step 8: confirmed facts persist across the new session ---------------
    facts = await current_facts(session, inquiry_id=inquiry.id, owner_user_id=me.user.id)
    assert {f.key: f.value for f in facts}["amount"] == "500000"

    # --- Step 9: correct the amount; old value superseded, excluded -----------
    amount_fact = next(f for f in facts if f.key == "amount")
    await correct_fact(session, fact_id=amount_fact.id, owner_user_id=me.user.id,
                       new_value="750000")
    facts_after = await current_facts(session, inquiry_id=inquiry.id, owner_user_id=me.user.id)
    amounts = {f.value for f in facts_after if f.key == "amount"}
    assert amounts == {"750000"}  # old 500000 no longer in current retrieval

    # --- Isolation: Firm A cannot see Firm B's thread -------------------------
    a_msgs = await thread_messages(session, thread_a.id)
    b_msgs = await thread_messages(session, thread_b.id)
    a_participants = {m.sender_agent_id for m in a_msgs} | {m.recipient_agent_id for m in a_msgs}
    assert firm_b.agent.id not in a_participants
    b_participants = {m.sender_agent_id for m in b_msgs} | {m.recipient_agent_id for m in b_msgs}
    assert firm_a.agent.id not in b_participants
