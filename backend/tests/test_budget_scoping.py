"""One open accounting record fails closed for its own owners, not for the platform.

Fixtures here are synthetic: they stand in for the operator-created states
(`disputed`, legacy `unassigned`) and for a message written outside the
admission path."""
from dataclasses import replace

import pytest
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.llm.base import ModelBudgetUnavailable
from app.models.durable import ModelAllowance, ModelCall, ModelCallAllowance
from app.models.network import AgentMessage
from app.services import inbox, model_allowance, task_service
from app.services import message_budget as budgets
from tests.conftest import requires_pg
from tests.test_message_budget import setup as message_setup
from tests.test_model_allowance import _reserve, _rows, _work
from tests.test_model_budget import _plan

pytestmark = requires_pg


@pytest.fixture(autouse=True)
def settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def _open(session, call_id, *, unlinked):
    receipt = await session.get(ModelCall, call_id, populate_existing=True)
    if unlinked:  # pre-allowance usage: on no allowance row and with no links
        rows = (await session.execute(select(ModelAllowance).join(
            ModelCallAllowance, ModelCallAllowance.allowance_id == ModelAllowance.id,
        ).where(ModelCallAllowance.call_id == receipt.id))).scalars().all()
        for row in rows:
            row.tokens_reserved -= receipt.reserved_tokens
            row.cost_reserved_usd_nanos -= receipt.reserved_cost_usd_nanos
        await session.execute(delete(ModelCallAllowance).where(
            ModelCallAllowance.call_id == receipt.id))
        receipt.allowance_status = "unassigned"
    else:  # operator-disputed usage keeps its links
        receipt.allowance_status, receipt.state = "disputed", "usage_disputed"
    await session.commit()


async def test_disputed_call_blocks_only_its_own_task(session):
    client_a, professional, root_a, claim_a = await _work(session)
    client_b, _, root_b, claim_b = await _work(session, professional=professional)
    # Another task of client A, served by the same professional.
    _, _, root_a2, claim_a2 = await _work(
        session, client=client_a, professional=professional)
    ids = {"a": root_a.id, "b": root_b.id, "a2": root_a2.id}
    user_a = f"user:{client_a.owner_user_id}"
    first = await _reserve(session, ids["a"], claim_a, key="first")
    await _open(session, first.id, unlinked=False)
    # Client B, sharing only the professional, is admitted; so is A's other task.
    assert (await _reserve(session, ids["b"], claim_b, key="b")).plan.max_output_tokens > 0
    assert (await _reserve(session, ids["a2"], claim_a2, key="a2")).plan.max_output_tokens > 0
    # The disputed task itself stays blocked and the message names it.
    with pytest.raises(ModelBudgetUnavailable, match=f"Task {ids['a']}"):
        await _reserve(session, ids["a"], claim_a, key="second")
    await session.rollback()
    # The dispute's reservation is still held on A's allowance row; caps stay exact.
    assert (await _rows(session, user_a))[0].tokens_reserved >= 30


async def test_unlinked_call_blocks_only_its_own_chain_and_counts_against_owner(
        session, monkeypatch):
    client_a, professional, root_a, claim_a = await _work(session)
    client_b, _, root_b, claim_b = await _work(session, professional=professional)
    ids = {"a": root_a.id, "b": root_b.id}
    first = await _reserve(session, ids["a"], claim_a, key="first")
    await _open(session, first.id, unlinked=True)
    owner = await model_allowance._identity_key(session, professional.id)
    gap = await model_allowance.legacy_gap(
        session, await task_service.database_time(session), {owner},
        root_task_id=ids["b"])
    assert not gap and gap.extra[owner][0] == 30
    # A's own chain fails closed.
    with pytest.raises(ModelBudgetUnavailable, match=f"Task {ids['a']}"):
        await _reserve(session, ids["a"], claim_a, key="second")
    await session.rollback()
    # B is admitted, but the unlinked call's 30 reserved tokens reduce the
    # professional owner's remaining allowance (cap 45 - 30 - input).
    monkeypatch.setenv("MODEL_USER_DAILY_MAX_TOKENS", "45")
    monkeypatch.setenv("MODEL_ORGANISATION_DAILY_MAX_TOKENS", "45")
    get_settings.cache_clear()
    plan = await _plan()
    admitted = await _reserve(session, ids["b"], claim_b, key="b", plan=plan)
    assert admitted.plan.max_output_tokens == 45 - 30 - plan.input_tokens


async def test_message_without_admission_blocks_only_its_own_owner(session):
    a = await message_setup(session)
    b = await message_setup(session)
    # The first admitted send starts enforcement; later unadmitted rows are not history.
    await inbox.send_message(session, authenticated_agent_id=a.sender,
                             msg=replace(a.message, client_message_id="first"))
    session.add(AgentMessage(
        thread_id=a.thread, sender_agent_id=a.sender, recipient_agent_id=a.recipient,
        client_message_id="ungated", task_id=a.task, message_type="service_query",
        purpose="fixture", payload="{}", payload_hash="fixture"))
    await session.commit()

    with pytest.raises(budgets.MessageBudgetUnavailable, match="unallocated"):
        await inbox.send_message(session, authenticated_agent_id=a.sender,
                                 msg=replace(a.message, client_message_id="second"))
    await session.rollback()
    sent = await inbox.send_message(session, authenticated_agent_id=b.sender, msg=b.message)
    assert sent.id and sent.sender_agent_id == b.sender


async def test_unadmitted_message_still_counts_against_the_platform_cap(session, monkeypatch):
    monkeypatch.setenv("MESSAGE_PLATFORM_DAILY_MAX_MESSAGES", "2")
    get_settings.cache_clear()
    a = await message_setup(session)
    b = await message_setup(session)
    # The first admitted send starts enforcement; later unadmitted rows are not history.
    await inbox.send_message(session, authenticated_agent_id=a.sender,
                             msg=replace(a.message, client_message_id="first"))
    session.add(AgentMessage(
        thread_id=a.thread, sender_agent_id=a.sender, recipient_agent_id=a.recipient,
        client_message_id="ungated", task_id=a.task, message_type="service_query",
        purpose="fixture", payload="{}", payload_hash="fixture"))
    await session.commit()
    # The single platform slot is consumed by the unbound message: B is refused by
    # capacity (not by an unrelated owner's investigation state).
    with pytest.raises(budgets.MessageBudgetUnavailable, match="allowance reached"):
        await inbox.send_message(session, authenticated_agent_id=b.sender,
                                 msg=replace(b.message, client_message_id="b2"))
