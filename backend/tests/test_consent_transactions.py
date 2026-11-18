"""Consent remains single-use and matter-scoped under retries and concurrency."""
import asyncio
import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.inquiry import Fact, Inquiry
from app.models.network import AgentMandate, AgentMessage, MandatePreview, NetworkThread
from app.services import inbox, inquiry_service, mandate_service
from tests.conftest import grant_test_mandate, personal_agent, published_professional, requires_pg

pytestmark = requires_pg


async def _preview_case(session):
    personal = await personal_agent(session)
    _, professional, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    matter = Inquiry(owner_user_id=personal.owner_user_id, jurisdiction="j", topic="p")
    session.add(matter)
    await session.commit()
    return dict(
        user_id=personal.owner_user_id, grantee_agent_id=personal.id, matter_id=matter.id,
        goal="Contact", question="Can you help?", recipient_agent_ids=[professional.id],
        message_types=["service_query"], requested_fact_keys=[], max_messages=1, max_hop_depth=0,
    )


async def test_repeated_and_concurrent_previews_remain_grantable(session):
    kwargs = await _preview_case(session)
    first = await mandate_service.create_preview(session, **kwargs)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def preview():
        async with maker() as other:
            return await mandate_service.create_preview(other, **kwargs)

    packages = await asyncio.wait_for(asyncio.gather(preview(), preview()), timeout=5)
    assert all(p.preview_hash == first.preview_hash for p in packages)
    count = (await session.execute(select(func.count()).select_from(MandatePreview).where(
        MandatePreview.preview_hash == first.preview_hash, MandatePreview.state == "open",
    ))).scalar_one()
    assert count == 1
    mandate = await mandate_service.grant_from_preview(
        session, user_id=kwargs["user_id"], preview_hash=first.preview_hash)
    assert mandate.max_messages == 1


async def test_concurrent_grants_cannot_multiply_the_confirmed_budget(session, monkeypatch):
    kwargs = await _preview_case(session)
    package = await mandate_service.create_preview(session, **kwargs)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    original = mandate_service._owned_matter
    arrivals = 0
    both_started = asyncio.Event()

    async def simultaneous_lookup(*args, **kw):
        nonlocal arrivals
        arrivals += 1
        if arrivals == 2:
            both_started.set()
        await both_started.wait()
        return await original(*args, **kw)

    monkeypatch.setattr(mandate_service, "_owned_matter", simultaneous_lookup)

    async def grant():
        async with maker() as other:
            return await mandate_service.grant_from_preview(
                other, user_id=kwargs["user_id"], preview_hash=package.preview_hash)

    outcomes = await asyncio.wait_for(
        asyncio.gather(grant(), grant(), return_exceptions=True), timeout=5)
    assert sum(isinstance(r, AgentMandate) for r in outcomes) == 1
    assert sum(isinstance(r, mandate_service.StalePreviewError) for r in outcomes) == 1
    budgets = (await session.execute(select(AgentMandate.max_messages).where(
        AgentMandate.matter_id == kwargs["matter_id"],
    ))).scalars().all()
    assert sum(budgets) == 1


async def _send_case(session):
    personal = await personal_agent(session)
    _, professional, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    matter, mandate = await grant_test_mandate(
        session, personal_agent=personal, recipients=[professional],
        shareable=("address",), facts={"address": "Old synthetic address"},
    )
    thread = NetworkThread(initiator_agent_id=personal.id, recipient_agent_id=professional.id,
                           matter_id=matter.id)
    session.add(thread)
    await session.commit()
    fact = (await session.execute(select(Fact).where(Fact.inquiry_id == matter.id))).scalar_one()
    return personal, matter, mandate, thread, fact, inbox.OutboundMessage(
        thread_id=thread.id, client_message_id="first", recipient_agent_id=professional.id,
        message_type="service_query", purpose="Contact", payload=mandate.question,
        mandate_id=mandate.id, disclosed_fact_keys=("address",),
    )


async def test_mandate_cannot_disclose_into_another_matter(session):
    personal, matter, mandate, thread, _, message = await _send_case(session)
    other = Inquiry(owner_user_id=personal.owner_user_id, jurisdiction="other")
    session.add(other)
    await session.flush()
    thread.matter_id = other.id
    await session.commit()
    assert matter.id != other.id
    with pytest.raises(inbox.MandateViolationError, match="thread's matter"):
        await inbox.send_message(session, authenticated_agent_id=personal.id, msg=message)
    await session.refresh(mandate)
    assert mandate.messages_used == 0
    assert (await session.execute(select(func.count()).select_from(AgentMessage))).scalar_one() == 0


async def test_correction_blocks_an_overlapping_send_until_reconsent(session, monkeypatch):
    personal, _, mandate, _, fact, message = await _send_case(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    invalidated = asyncio.Event()
    allow_commit = asyncio.Event()
    original = inquiry_service._invalidate_dependents

    async def pause_correction(*args, **kwargs):
        await original(*args, **kwargs)
        invalidated.set()
        await allow_commit.wait()

    monkeypatch.setattr(inquiry_service, "_invalidate_dependents", pause_correction)

    async def correct():
        async with maker() as other:
            return await inquiry_service.correct_fact(
                other, fact_id=fact.id, owner_user_id=personal.owner_user_id,
                new_value="Corrected synthetic address", if_match="1")

    async def send():
        async with maker() as other:
            return await inbox.send_message(other, authenticated_agent_id=personal.id, msg=message)

    correction = asyncio.create_task(correct())
    await asyncio.wait_for(invalidated.wait(), timeout=5)
    sending = asyncio.create_task(send())
    try:
        await asyncio.sleep(0.05)
        assert not sending.done()
    finally:
        allow_commit.set()
        outcomes = await asyncio.wait_for(
            asyncio.gather(correction, sending, return_exceptions=True), timeout=5)
    assert isinstance(outcomes[0], Fact)
    assert isinstance(outcomes[1], inbox.MandateViolationError)
    await session.refresh(mandate)
    assert mandate.needs_reconsent and mandate.messages_used == 0


async def test_send_and_correction_have_one_transaction_order(session, monkeypatch):
    personal, _, mandate, _, fact, message = await _send_case(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    authorised = asyncio.Event()
    finish_send = asyncio.Event()
    original = inbox._reserve_budget

    async def pause_reservation(*args, **kwargs):
        authorised.set()
        await finish_send.wait()
        await original(*args, **kwargs)

    monkeypatch.setattr(inbox, "_reserve_budget", pause_reservation)

    async def send():
        async with maker() as other:
            from tests.conftest import send_approved_request

            return await send_approved_request(
                other, authenticated_agent_id=personal.id, msg=message
            )

    async def correct():
        async with maker() as other:
            return await inquiry_service.correct_fact(
                other, fact_id=fact.id, owner_user_id=personal.owner_user_id,
                new_value="Corrected synthetic address", if_match="1")

    sending = asyncio.create_task(send())
    await asyncio.wait_for(authorised.wait(), timeout=5)
    correcting = asyncio.create_task(correct())
    try:
        await asyncio.sleep(0.05)
        assert not correcting.done()
    finally:
        finish_send.set()
        sent, _ = await asyncio.wait_for(asyncio.gather(sending, correcting), timeout=5)
    assert json.loads(sent.payload)["facts"] == {"address": "Old synthetic address"}
    # The send committed first; all subsequent use requires renewed permission.
    async with maker() as other:
        with pytest.raises(inbox.MandateViolationError, match="re-consent"):
            await inbox.send_message(other, authenticated_agent_id=personal.id, msg=message)
    await session.refresh(mandate)
    assert mandate.messages_used == 1 and mandate.needs_reconsent
