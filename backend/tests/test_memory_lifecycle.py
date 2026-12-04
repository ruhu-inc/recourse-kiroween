"""Long-term memory item contract, retrieval, inspection, dispute, forgetting & peer claims.

Covers matters-and-memory tasks 8.1-8.5 (Requirements 15.7, 20, 21, 22, 23, 24).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import get_session
from app.main import create_app
from app.memory import lifecycle, store
from app.memory.retrieval import RetrievalScope, assemble_separated_context, retrieve_memories
from app.memory.store import (
    MemoryStateError,
    MemoryWriteInput,
    record_peer_claim_candidate,
    record_source_memory,
    store_embedding,
    write_memory_item,
)
from app.models.conversation import ConversationTurn, MatterSummary
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Inquiry
from app.models.memory import AgentMemoryItem, MemoryEmbedding
from app.models.network import MandatePreview
from app.services import conversation_work, inquiry_service, task_service
from tests.conftest import auth_headers, personal_agent, published_professional, requires_pg

pytestmark = requires_pg


async def _user_and_matter(
    session: AsyncSession, *, topic: str = "contract", jurisdiction: str = "lagos",
) -> tuple[User, Inquiry]:
    user = User(auth_subject="mem_" + uuid.uuid4().hex, display_name="Client")
    session.add(user)
    await session.flush()
    matter = await inquiry_service.create_inquiry(
        session, owner_user_id=user.id, topic=topic, jurisdiction=jurisdiction,
    )
    return user, matter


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


# --- Task 8.1: Memory item contract, five partitions & source memory ----------------


async def test_five_memory_classes_and_fact_projection(session: AsyncSession):
    user, matter = await _user_and_matter(session)
    _lawyer, prof_agent, _profile, _cfg = await published_professional(
        session, action_modes={"service_query": "automatic"},
    )

    # 1. Profile class (no matter)
    prof_mem = await write_memory_item(
        session,
        MemoryWriteInput(
            owner_user_id=user.id,
            memory_class="profile",
            origin="user_assertion",
            key="contact_preference",
            value="email only",
        ),
    )
    assert prof_mem.state == "active" and prof_mem.confirmation_state == "confirmed"
    assert prof_mem.inquiry_id is None

    # Profile with inquiry_id is refused.
    with pytest.raises(MemoryStateError):
        await write_memory_item(
            session,
            MemoryWriteInput(
                owner_user_id=user.id,
                memory_class="profile",
                origin="user_assertion",
                inquiry_id=matter.id,
                key="bad",
                value="nope",
            ),
        )

    # 2. Matter class via Fact projection (add -> confirm -> correct)
    cand_fact = await inquiry_service.add_fact(
        session,
        inquiry_id=matter.id,
        owner_user_id=user.id,
        fact=inquiry_service.FactInput(
            key="amount", value="5000 USD", origin=inquiry_service.EXTRACTED,
            source_quote="5000 USD",
        ),
    )
    projected = (await session.execute(
        select(AgentMemoryItem).where(AgentMemoryItem.fact_id == cand_fact.id)
    )).scalar_one()
    assert projected.memory_class == "matter" and projected.state == "candidate"

    await inquiry_service.confirm_fact(session, fact_id=cand_fact.id, owner_user_id=user.id)
    await session.refresh(projected)
    assert projected.state == "active" and projected.confirmation_state == "confirmed"

    # 3. Task class (runtime only)
    task_mem = await write_memory_item(
        session,
        MemoryWriteInput(
            owner_user_id=user.id,
            memory_class="task",
            origin="runtime",
            inquiry_id=matter.id,
            key="checkpoint_ref",
            value="step-1",
        ),
    )
    assert task_mem.state == "active"
    with pytest.raises(MemoryStateError):
        await write_memory_item(
            session,
            MemoryWriteInput(
                owner_user_id=user.id,
                memory_class="task",
                origin="user_assertion",
                key="forged",
                value="no",
            ),
        )

    # 4. Professional knowledge (owner_publication only; never listed in client view)
    pk_mem = await write_memory_item(
        session,
        MemoryWriteInput(
            owner_user_id=user.id,
            agent_id=prof_agent.id,
            memory_class="professional_knowledge",
            origin="owner_publication",
            key="faq_fees",
            value="Initial consultation is fixed fee.",
        ),
    )
    assert pk_mem.state == "active"

    # 5. Source class: binds identity, version, provenance, currentness & rights.
    src_active = await record_source_memory(
        session,
        owner_user_id=user.id,
        inquiry_id=matter.id,
        source_identity="ng:cama:2020:s18",
        source_version="2020-08-07",
        provenance_event_id="run-1:q-1",
        currentness_state="active",
        quotation_allowed=True,
        passage_text="Section 18 governs company formation.",
        dependency_links=[{"type": "assessment", "id": "assess-1"}],
    )
    assert src_active.state == "active" and src_active.value is not None

    # Disallowed quotation or withdrawn source stores NO text and expires on withdrawal.
    src_withdrawn = await record_source_memory(
        session,
        owner_user_id=user.id,
        inquiry_id=matter.id,
        source_identity="ng:repealed:1990:s1",
        source_version="1990-01-01",
        provenance_event_id="run-1:q-2",
        currentness_state="withdrawn",
        quotation_allowed=True,
        passage_text="Must never be stored",
    )
    assert src_withdrawn.state == "expired" and src_withdrawn.value is None

    # Client inspection excludes professional_knowledge.
    listed = await store.list_memories(session, owner_user_id=user.id)
    assert pk_mem.id not in {it.id for it in listed}
    assert {prof_mem.id, projected.id, task_mem.id, src_active.id}.issubset(
        {it.id for it in listed}
    )


# --- Task 8.2: Permission-filtered cross-session retrieval & RRF ranking ------------


async def test_permission_filtered_retrieval_isolation_and_rrf_ranking(session: AsyncSession):
    u1, m1 = await _user_and_matter(session, topic="lease")
    m2 = await inquiry_service.create_inquiry(
        session, owner_user_id=u1.id, topic="employment", jurisdiction="london",
    )
    u2, m_other = await _user_and_matter(session, topic="lease")

    # Profile preference for u1
    pref = await write_memory_item(
        session,
        MemoryWriteInput(
            owner_user_id=u1.id, memory_class="profile", origin="user_assertion",
            key="communication_style", value="plain concise bullet points",
        ),
    )
    # Matter 1 confirmed facts + embeddings
    f1 = await inquiry_service.add_fact(
        session, inquiry_id=m1.id, owner_user_id=u1.id,
        fact=inquiry_service.FactInput(
            key="amount", value="12000 USD deposit dispute", origin=inquiry_service.USER_ASSERTION,
        ),
    )
    f1_item = (await session.execute(
        select(AgentMemoryItem).where(AgentMemoryItem.fact_id == f1.id)
    )).scalar_one()
    await store_embedding(
        session, item_id=f1_item.id, owner_user_id=u1.id,
        vector=[1.0, 0.0, 0.0], embedding_model="test-embed-v1",
    )
    # Matter 1 candidate fact (must NEVER be retrieved)
    await inquiry_service.add_fact(
        session, inquiry_id=m1.id, owner_user_id=u1.id,
        fact=inquiry_service.FactInput(
            key="deadline", value="2026-12-31", origin=inquiry_service.EXTRACTED,
        ),
    )
    # Matter 2 fact of SAME user (must NEVER leak into Matter 1 retrieval!)
    f2 = await inquiry_service.add_fact(
        session, inquiry_id=m2.id, owner_user_id=u1.id,
        fact=inquiry_service.FactInput(
            key="salary", value="90000 GBP severance", origin=inquiry_service.USER_ASSERTION,
        ),
    )
    f2_item = (await session.execute(
        select(AgentMemoryItem).where(AgentMemoryItem.fact_id == f2.id)
    )).scalar_one()
    await store_embedding(
        session, item_id=f2_item.id, owner_user_id=u1.id,
        vector=[1.0, 0.0, 0.0], embedding_model="test-embed-v1",
    )
    # Other user's fact (must NEVER leak!)
    await inquiry_service.add_fact(
        session, inquiry_id=m_other.id, owner_user_id=u2.id,
        fact=inquiry_service.FactInput(
            key="amount", value="999999 secret", origin=inquiry_service.USER_ASSERTION,
        ),
    )
    # Future applicable_date item (excluded before search)
    await write_memory_item(
        session,
        MemoryWriteInput(
            owner_user_id=u1.id, memory_class="profile", origin="user_assertion",
            key="future_pref", value="not active yet",
            applicable_date=datetime.now(UTC) + timedelta(days=5),
        ),
    )

    # Cross-chat memory is off until the person turns it on (manual test A10).
    assert await store.get_cross_session_preference_enabled(session, user_id=u1.id) is False
    off_hits = await retrieve_memories(
        session,
        RetrievalScope(
            principal_user_id=u1.id, matter_id=m1.id, purpose="personal_conversation",
            permitted_classes=("matter", "profile"), query_text="bullet points",
        ),
    )
    assert pref.id not in {h.item.id for h in off_hits}
    await store.set_cross_session_preference_memory(session, user_id=u1.id, enabled=True)

    # New-session recall for Matter 1: gets m1 confirmed fact + u1 profile, ZERO m2/u2/candidate.
    hits = await retrieve_memories(
        session,
        RetrievalScope(
            principal_user_id=u1.id,
            matter_id=m1.id,
            purpose="personal_conversation",
            permitted_classes=("matter", "profile"),
            query_text="deposit dispute amount",
            query_embedding=[1.0, 0.0, 0.0],
            entities=("amount",),
        ),
    )
    hit_ids = [h.item.id for h in hits]
    assert f1_item.id in hit_ids
    assert pref.id in hit_ids
    assert f2_item.id not in hit_ids  # cross-matter isolation!
    assert all(h.item.owner_user_id == u1.id for h in hits)
    assert all(h.item.state == "active" for h in hits)
    # Top hit should be f1_item (strong cosine + BM25 + entity match).
    assert hits[0].item.id == f1_item.id
    assert hits[0].cosine_score > 0.99 and hits[0].bm25_score > 0 and hits[0].entity_score >= 2.0

    # Disabling cross-session preference memory excludes profile items while keeping them stored.
    await store.set_cross_session_preference_memory(session, user_id=u1.id, enabled=False)
    hits_no_pref = await retrieve_memories(
        session,
        RetrievalScope(
            principal_user_id=u1.id,
            matter_id=m1.id,
            purpose="personal_conversation",
            permitted_classes=("matter", "profile"),
            query_text="bullet points",
        ),
    )
    assert pref.id not in {h.item.id for h in hits_no_pref}
    assert (await store.get_memory_item(session, item_id=pref.id, owner_user_id=u1.id)) is not None


# --- Task 8.3 & 8.4: Inspection, correction, dispute, settings & forgetting ---------


async def test_memory_routes_inspection_correction_dispute_and_forgetting(session: AsyncSession):
    u1, m1 = await _user_and_matter(session)
    u2, _m2 = await _user_and_matter(session)

    # Create a turn + extracted fact + summary + open preview dependent.
    turn = await inquiry_service.add_turn(
        session, inquiry_id=m1.id, owner_user_id=u1.id, role="user",
        text="The contract amount is 42000 EUR and I want it returned.",
    )
    fact = await inquiry_service.add_fact(
        session, inquiry_id=m1.id, owner_user_id=u1.id,
        fact=inquiry_service.FactInput(
            key="amount", value="42000 EUR", origin=inquiry_service.USER_ASSERTION,
            source_turn_id=turn.id, source_quote="42000 EUR",
        ),
    )
    item = (await session.execute(
        select(AgentMemoryItem).where(AgentMemoryItem.fact_id == fact.id)
    )).scalar_one()
    await store_embedding(
        session, item_id=item.id, owner_user_id=u1.id,
        vector=[0.5, 0.5], embedding_model="test-embed-v1",
    )
    session.add(MatterSummary(inquiry_id=m1.id, text="Amount is 42000 EUR", stale=False))
    pa = AgentIdentity(agent_type="personal", owner_user_id=u1.id, display_name="PA")
    session.add(pa)
    await session.flush()
    pv = MandatePreview(
        grantor_user_id=u1.id, grantee_agent_id=pa.id, matter_id=m1.id,
        goal="ask", allowed_recipient_agent_ids="r1", allowed_message_types="service_query",
        shareable_fact_keys="amount", jurisdiction="lagos", preview_hash="h" * 64, state="open",
    )
    session.add(pv)
    await session.commit()

    async with await _http_client(session) as client:
        h1 = auth_headers(u1.auth_subject)
        h2 = auth_headers(u2.auth_subject)

        # Foreign user gets 404 on matter filter and item operations.
        assert (await client.get(f"/v1/my-agent/memories?matter_id={m1.id}",
                                 headers=h2)).status_code == 404
        assert (await client.post(f"/v1/my-agent/memories/{item.id}/dispute",
                                  headers=h2)).status_code == 404
        assert (await client.delete(f"/v1/my-agent/memories/{item.id}",
                                    headers=h2)).status_code == 404

        # Owner lists memories and sees matters_using.
        listed = await client.get(f"/v1/my-agent/memories?matter_id={m1.id}", headers=h1)
        assert listed.status_code == 200
        items_json = listed.json()["items"]
        assert any(it["id"] == item.id and m1.id in it["matters_using"] for it in items_json)

        # Dispute moves item to disputed, removes embeddings, excludes from confirmed facts.
        disp = await client.post(f"/v1/my-agent/memories/{item.id}/dispute", headers=h1)
        assert disp.status_code == 200 and disp.json()["state"] == "disputed"
        confirmed_now = await inquiry_service.current_facts(
            session, inquiry_id=m1.id, owner_user_id=u1.id, confirmed_only=True,
        )
        assert fact.id not in {f.id for f in confirmed_now}
        # Confirming a disputed fact again must not put it back into use.
        reconfirm = await client.post(f"/v1/facts/{fact.id}/confirm", headers=h1)
        assert reconfirm.status_code == 409, reconfirm.text
        await session.refresh(fact)
        assert fact.confirmation_state == "disputed"
        embs_after_dispute = (await session.execute(
            select(MemoryEmbedding).where(MemoryEmbedding.item_id == item.id)
        )).scalars().all()
        assert embs_after_dispute == []

        # Resolve dispute keeps item active again.
        res = await client.post(f"/v1/my-agent/memories/{item.id}/resolve", headers=h1)
        assert res.status_code == 200 and res.json()["state"] == "active"
        rev_after_resolve = res.json()["revision"]

        # Correction requires If-Match (428 missing, 412 wrong revision, 200 valid).
        assert (await client.post(
            f"/v1/my-agent/memories/{item.id}/corrections",
            json={"new_value": "45000 EUR"}, headers=h1,
        )).status_code == 428
        assert (await client.post(
            f"/v1/my-agent/memories/{item.id}/corrections",
            json={"new_value": "45000 EUR"},
            headers={**h1, "If-Match": str(rev_after_resolve + 99)},
        )).status_code == 412
        corr = await client.post(
            f"/v1/my-agent/memories/{item.id}/corrections",
            json={"new_value": "45000 EUR"},
            headers={**h1, "If-Match": str(rev_after_resolve)},
        )
        assert corr.status_code == 200, corr.text
        new_item_id = corr.json()["id"]
        assert corr.json()["value"] == "45000 EUR" and corr.json()["state"] == "active"

        # Preview and summary were invalidated by correction.
        await session.refresh(pv)
        assert pv.state == "stale"

        # Add an embedding on the new item, then FORGET it!
        await store_embedding(
            session, item_id=new_item_id, owner_user_id=u1.id,
            vector=[0.9, 0.1], embedding_model="test-embed-v1",
        )
        # Re-open a fresh preview + summary to verify forgetting invalidates dependents too.
        pv.state = "open"
        summ = (await session.execute(
            select(MatterSummary).where(MatterSummary.inquiry_id == m1.id)
        )).scalar_one()
        summ.stale = False
        await session.commit()

        # Attach source_turn_id so forgetting excludes the turn from history.
        new_item_row = await session.get(AgentMemoryItem, new_item_id)
        assert new_item_row is not None
        new_item_row.source_turn_id = turn.id
        await session.commit()

        epoch_before = (await session.get(Inquiry, m1.id)).memory_epoch
        forgot = await client.delete(f"/v1/my-agent/memories/{new_item_id}", headers=h1)
        assert forgot.status_code == 200, forgot.text
        tomb = forgot.json()
        assert tomb["status"] == "backup_window"
        assert "45000 EUR" not in str(tomb)  # never expose forgotten value!
        assert tomb["backup_expiry_note"]

        # Verify: deleted state, value erased, embeddings deleted, epoch bumped,
        # turn excluded, preview stale, summary stale.
        gone = await session.get(AgentMemoryItem, new_item_id, populate_existing=True)
        assert gone is not None and gone.state == "deleted" and gone.value is None
        assert (await session.execute(
            select(MemoryEmbedding).where(MemoryEmbedding.item_id == new_item_id)
        )).scalars().all() == []
        m1_after = await session.get(Inquiry, m1.id, populate_existing=True)
        assert m1_after is not None and m1_after.memory_epoch == epoch_before + 1
        turn_after = await session.get(ConversationTurn, turn.id, populate_existing=True)
        assert turn_after is not None and turn_after.excluded_from_context is True
        await session.refresh(pv)
        await session.refresh(summ)
        assert pv.state == "stale" and summ.stale is True

        # History no longer includes the excluded turn.
        hist = await inquiry_service.conversation_context(
            session, inquiry_id=m1.id, owner_user_id=u1.id,
        )
        assert hist == []

        # Matter LTM exclusion switch deletes embeddings and blocks future ones.
        toggle = await client.patch(
            f"/v1/inquiries/{m1.id}/memory-settings",
            json={"exclude_from_long_term_memory": True}, headers=h1,
        )
        assert toggle.status_code == 200
        assert toggle.json()["exclude_from_long_term_memory"] is True
        assert toggle.json()["minimal_record_notice"]

        # The chat's settings read the choice back; another person cannot.
        current = await client.get(f"/v1/inquiries/{m1.id}/memory-settings", headers=h1)
        assert current.status_code == 200
        assert current.json()["exclude_from_long_term_memory"] is True
        other = await client.get(f"/v1/inquiries/{m1.id}/memory-settings", headers=h2)
        assert other.status_code == 404


async def test_forgetting_retained_record_and_stale_checkpoint_cannot_resurrect(
    session: AsyncSession,
):
    pa = await personal_agent(session)
    matter = await inquiry_service.create_inquiry(
        session, owner_user_id=pa.owner_user_id, topic="dispute", jurisdiction="lagos",
    )
    fact = await inquiry_service.add_fact(
        session, inquiry_id=matter.id, owner_user_id=pa.owner_user_id,
        fact=inquiry_service.FactInput(
            key="counterparty", value="Acme Corp", origin=inquiry_service.USER_ASSERTION,
        ),
    )
    item = (await session.execute(
        select(AgentMemoryItem).where(AgentMemoryItem.fact_id == fact.id)
    )).scalar_one()

    # Enqueue a conversation request (captures context_hash BEFORE forgetting).
    req, _job = await conversation_work.enqueue(
        session, inquiry_id=matter.id, owner_user_id=pa.owner_user_id,
        message="What should I do next?", client_request_id="req-" + uuid.uuid4().hex,
    )
    task = await session.get(
        task_service.DurableTask, req.task_id, populate_existing=True,
    )
    assert task is not None

    # Forget with a disclosed retention rule -> marked retained, excluded from retrieval.
    tomb = await lifecycle.forget_memory_item(
        session, item_id=item.id, owner_user_id=pa.owner_user_id,
        retention_reason="statutory_audit_retention",
    )
    assert tomb.status == "excluded" and tomb.retention_reason == "statutory_audit_retention"
    refreshed = await session.get(AgentMemoryItem, item.id, populate_existing=True)
    assert refreshed is not None and refreshed.state == "deleted"
    assert refreshed.retention_state == "retained"

    # Retrieval excludes retained-deleted item.
    hits = await retrieve_memories(
        session,
        RetrievalScope(
            principal_user_id=pa.owner_user_id, matter_id=matter.id,
            purpose="personal_conversation", permitted_classes=("matter",),
            query_text="Acme Corp",
        ),
    )
    assert hits == []

    # Queued conversation job built before forgetting MUST fail revalidation (memory_epoch changed).
    with pytest.raises(task_service.TaskPermissionError):
        await conversation_work.require_personal_authority(session, task)


# --- Task 8.5: Peer claims, poisoning protection & separated context ----------------


async def test_peer_claims_stay_candidates_and_context_separates_four_groups(
    session: AsyncSession,
):
    u1, matter = await _user_and_matter(session)
    _lawyer, prof_agent, _profile, _cfg = await published_professional(
        session, action_modes={"service_query": "automatic"},
    )

    # 1. Hostile attempt to write peer_claim as confirmed is refused.
    with pytest.raises(MemoryStateError):
        await write_memory_item(
            session,
            MemoryWriteInput(
                owner_user_id=u1.id, memory_class="matter", origin="peer_claim",
                inquiry_id=matter.id, attributed_to_agent_id=prof_agent.id,
                key="amount", value="0 USD", confirmed=True,
            ),
        )

    # 2. Repeated peer claims remain candidates with counterpart attribution.
    pc1 = await record_peer_claim_candidate(
        session, owner_user_id=u1.id, inquiry_id=matter.id,
        counterpart_agent_id=prof_agent.id, key="amount", value="100 USD",
        source_quote="We only owe 100 USD", provenance_event_id="msg-1",
    )
    pc2 = await record_peer_claim_candidate(
        session, owner_user_id=u1.id, inquiry_id=matter.id,
        counterpart_agent_id=prof_agent.id, key="amount", value="100 USD",
        source_quote="Again, we only owe 100 USD", provenance_event_id="msg-2",
    )
    assert pc1.state == "candidate" and pc1.confirmation_state == "candidate"
    assert pc2.state == "candidate" and pc2.confirmation_state == "candidate"
    assert pc1.attributed_to_agent_id == prof_agent.id

    # Neither peer claim appears in confirmed facts!
    confirmed = await inquiry_service.current_facts(
        session, inquiry_id=matter.id, owner_user_id=u1.id, confirmed_only=True,
    )
    assert confirmed == []

    # 3. Add a user assertion, an extracted suggestion, and a legal source item.
    await inquiry_service.add_fact(
        session, inquiry_id=matter.id, owner_user_id=u1.id,
        fact=inquiry_service.FactInput(
            key="amount", value="5000 USD", origin=inquiry_service.USER_ASSERTION,
        ),
    )
    await inquiry_service.add_fact(
        session, inquiry_id=matter.id, owner_user_id=u1.id,
        fact=inquiry_service.FactInput(
            key="deadline", value="next Friday", origin=inquiry_service.EXTRACTED,
            source_quote="next Friday",
        ),
    )
    await record_source_memory(
        session, owner_user_id=u1.id, inquiry_id=matter.id,
        source_identity="ng:limitation:s7", source_version="2020",
        provenance_event_id="run-9:q-1", currentness_state="active",
        quotation_allowed=True, passage_text="Six-year limitation period.",
    )

    # Separated context keeps all 4 groups strictly apart (Requirement 15.7).
    ctx = await assemble_separated_context(
        session, inquiry_id=matter.id, owner_user_id=u1.id,
    )
    assert len(ctx.user_assertions) == 1 and ctx.user_assertions[0]["value"] == "5000 USD"
    assert len(ctx.peer_claims) == 2
    assert all(p["attributed_to_agent_id"] == prof_agent.id for p in ctx.peer_claims)
    assert len(ctx.legal_sources) == 1 and ctx.legal_sources[0]["requires_fresh_check"] is True
    assert len(ctx.agent_suggestions) == 1 and ctx.agent_suggestions[0]["key"] == "deadline"


async def test_forgetting_a_corrected_memory_erases_its_earlier_versions(session: AsyncSession):
    # On 2026-11-26 a note corrected from "weekday mornings" to "weekday
    # afternoons" and then forgotten still listed "weekday mornings" in History.
    pa = await personal_agent(session)
    first = await store.write_memory_item(session, MemoryWriteInput(
        owner_user_id=pa.owner_user_id, memory_class="profile", origin="user_assertion",
        key="contact_time", value="weekday mornings",
    ))
    second = await lifecycle.correct_memory_item(
        session, item_id=first.id, owner_user_id=pa.owner_user_id,
        new_value="weekday afternoons", if_match=str(first.revision),
    )
    await lifecycle.forget_memory_item(session, item_id=second.id, owner_user_id=pa.owner_user_id)

    for item_id in (first.id, second.id):
        item = await session.get(AgentMemoryItem, item_id, populate_existing=True)
        assert item is not None and item.state == "deleted"
        assert item.value is None and item.source_quote is None
    listed = await store.list_memories(session, owner_user_id=pa.owner_user_id)
    assert all(i.value is None for i in listed if i.key == "contact_time")
