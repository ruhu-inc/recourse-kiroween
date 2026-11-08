"""One open accounting record fails closed for its own owners, not for the platform.

Fixtures here are synthetic: they stand in for the operator-created states
(`disputed`, legacy `unassigned`) and for a message written outside the
admission path."""
from dataclasses import replace

import pytest
from sqlalchemy import delete

from app.core.config import get_settings
from app.llm.base import ModelBudgetUnavailable
from app.models.durable import ModelCall, ModelCallAllowance
from app.models.network import AgentMessage
from app.services import inbox
from app.services import message_budget as budgets
from tests.conftest import requires_pg
from tests.test_message_budget import setup as message_setup
from tests.test_model_allowance import _reserve, _rows, _work

pytestmark = requires_pg


@pytest.fixture(autouse=True)
def settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.parametrize("legacy_unlinked", [False, True])
async def test_open_model_call_for_one_user_does_not_block_another(session, legacy_unlinked):
    client_a, _, root_a, claim_a = await _work(session)
    client_b, _, root_b, claim_b = await _work(session)
    first = await _reserve(session, root_a.id, claim_a, key="first")
    user_a, user_b = f"user:{client_a.owner_user_id}", f"user:{client_b.owner_user_id}"
    receipt = await session.get(ModelCall, first.id, populate_existing=True)
    if legacy_unlinked:  # pre-allowance usage with no allowance links
        await session.execute(delete(ModelCallAllowance).where(
            ModelCallAllowance.call_id == receipt.id))
        receipt.allowance_status = "unassigned"
    else:  # operator-disputed usage keeps its links
        receipt.allowance_status, receipt.state = "disputed", "usage_disputed"
    await session.commit()

    # Unrelated user B is admitted.
    admitted = await _reserve(session, root_b.id, claim_b, key="b")
    assert admitted.plan.max_output_tokens > 0
    # A is refused (fail closed for A's own budget).
    with pytest.raises(ModelBudgetUnavailable, match="aggregate reconciliation"):
        await _reserve(session, root_a.id, claim_a, key="second")
    await session.rollback()
    # A's allowance still reflects the open call; B's reflects only B's.
    if not legacy_unlinked:
        assert (await _rows(session, user_a))[0].tokens_reserved == 30
    assert (await _rows(session, user_b))[0].tokens_reserved == 30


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
