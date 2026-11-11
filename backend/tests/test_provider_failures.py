"""Definitive provider rejections release quota and retry; unknown outcomes stay held.

Exceptions are the SDK's own classes (installed litellm), raised by a test double
standing in for the network. No provider is called."""
import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.base import ModelBudgetBusy, ModelBudgetUnavailable
from app.llm.failure import no_execution_code, transient
from app.llm.mock_provider import MockProvider
from app.llm.task_provider import TaskModelProvider
from app.models.durable import DurableTask, ModelAllowance, ModelCall, ProcessingJob
from app.workers import processor
from tests.conftest import requires_pg
from tests.test_model_budget import MESSAGES, _work

pytestmark = requires_pg

_KW = {"llm_provider": "vertex_ai", "model": "gemini"}


def _sdk():
    # Imported lazily: litellm loads a local .env at import, which must not happen
    # during collection (it would leak settings into earlier-running tests).
    import litellm
    return litellm


def _rate_limit():
    return _sdk().RateLimitError("429 quota", **_KW)


def _auth():
    return _sdk().AuthenticationError("bad credentials", **_KW)


def _bad_request():
    return _sdk().BadRequestError("malformed", **_KW)


def _not_found():
    return _sdk().NotFoundError("no such model", **_KW)


def _permission():
    return _sdk().PermissionDeniedError("forbidden", response=httpx.Response(
        403, request=httpx.Request("POST", "https://provider.invalid")), **_KW)


def _context():
    return _sdk().ContextWindowExceededError("too long", **_KW)


def _refused():
    err = _sdk().APIConnectionError("connect failed", **_KW)
    err.__cause__ = httpx.ConnectError("connection refused")
    return err


DEFINITIVE = [_rate_limit, _auth, _bad_request, _not_found, _permission, _context, _refused]


def _timeout():
    return _sdk().Timeout("read timed out", **_KW)


def _server_error():
    return _sdk().InternalServerError("500 after processing", **_KW)


def _disconnect():  # connection lost after the request may have been sent
    err = _sdk().APIConnectionError("server disconnected", **_KW)
    err.__cause__ = httpx.RemoteProtocolError("server disconnected")
    return err


UNKNOWN = [_timeout, _server_error, _disconnect, lambda: TimeoutError("slow")]


class Failing(MockProvider):
    def __init__(self, error):
        super().__init__()
        self.error, self.calls = error, 0

    async def complete(self, messages, **kwargs):
        self.calls += 1
        raise self.error


def _wrap(session, task_id, claim, provider, lease=None):
    return TaskModelProvider(
        provider, sessions=async_sessionmaker(session.bind, expire_on_commit=False),
        task_id=task_id, job_id=claim.job_id, lease_token=lease or claim.lease_token)


@pytest.mark.parametrize("make", DEFINITIVE)
def test_definitive_rejections_are_classified(make):
    assert no_execution_code(make())


@pytest.mark.parametrize("make", UNKNOWN)
def test_unknown_outcomes_are_not_classified_as_no_execution(make):
    assert no_execution_code(make()) is None


async def _receipts(session):
    await session.rollback()
    rows = (await session.execute(select(ModelCall.state, ModelCall.accounted_tokens).order_by(
        ModelCall.created_at))).all()
    return [tuple(r) for r in rows]


async def _balances(session, *task_ids):
    await session.rollback()
    tasks = [await session.get(DurableTask, i, populate_existing=True) for i in task_ids]
    allowances = list((await session.execute(select(ModelAllowance).execution_options(
        populate_existing=True))).scalars())
    return tasks, allowances


@pytest.mark.parametrize("make", DEFINITIVE)
async def test_definitive_rejection_releases_quota_and_a_retry_needs_no_operator(session, make):
    root, child, claim = await _work(session)
    root_id, child_id = root.id, child.id
    provider = Failing(make())
    with pytest.raises(type(provider.error)):
        await _wrap(session, child_id, claim, provider).complete(MESSAGES)
    assert provider.calls == 1

    assert await _receipts(session) == [("no_execution", 0)]
    tasks, allowances = await _balances(session, root_id, child_id)
    assert all(t.tokens_reserved == t.tokens_used == t.cost_reserved_usd_nanos == 0
               for t in tasks)
    assert allowances and all(a.tokens_reserved == a.tokens_used == 0 for a in allowances)

    # The worker retries on a new lease: the released call does not block it.
    await session.execute(update(ProcessingJob).where(ProcessingJob.id == claim.job_id)
                          .values(lease_token=claim.lease_token + 1))
    await session.commit()
    result = await _wrap(session, child_id, claim, MockProvider(),
                         lease=claim.lease_token + 1).complete(MESSAGES)
    assert result.text
    receipts = await _receipts(session)
    assert [r[0] for r in receipts] == ["no_execution", "settled"]
    tasks, allowances = await _balances(session, root_id, child_id)
    charged = receipts[1][1]
    # Usage is counted exactly once, by the call that executed.
    assert all(t.tokens_used == charged and t.tokens_reserved == 0 for t in tasks)
    assert all(a.tokens_used == charged and a.tokens_reserved == 0 for a in allowances)


@pytest.mark.parametrize("make", UNKNOWN)
async def test_possibly_executed_calls_stay_uncertain_and_are_not_double_charged(session, make):
    root, child, claim = await _work(session)
    root_id, child_id = root.id, child.id
    provider = Failing(make())
    with pytest.raises(type(provider.error)):
        await _wrap(session, child_id, claim, provider).complete(MESSAGES)
    assert [r[0] for r in await _receipts(session)] == ["uncertain"]
    (before, *_), _ = await _balances(session, root_id)
    held = before.tokens_reserved
    assert held > 0 and before.tokens_used == 0

    with pytest.raises(ModelBudgetUnavailable, match="unresolved"):
        await _wrap(session, child_id, claim, provider).complete(MESSAGES)
    assert provider.calls == 1
    (after, *_), _ = await _balances(session, root_id)
    assert after.tokens_reserved == held and after.tokens_used == 0


async def test_rate_limit_through_the_worker_requeues_the_job_and_retries(session):
    _, child, claim = await _work(session)
    child_id = child.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as other:
        with pytest.raises(_sdk().RateLimitError):
            await processor.process(other, Failing(_rate_limit()), claim)
    # Exactly what the worker service does on a transient failure.
    async with maker() as other:
        state = await processor.release_after_failure(other, claim, error="RateLimitError")
    assert state == "queued"
    retry = await processor.claim_job(session, claim.job_id)
    assert retry is not None and retry.lease_token != claim.lease_token
    outcome = await processor.process(session, MockProvider(), retry)
    assert outcome["outcome"] in ("review_opened", "answered", "prepared_private", "declined")
    receipts = await _receipts(session)
    assert [r[0] for r in receipts] == ["no_execution", "settled"]
    (task, *_), _ = await _balances(session, child_id)
    assert task.tokens_reserved == 0 and task.tokens_used == receipts[1][1]


# --- Token counting: no inference runs, so a throttled counter is only a wait ---

TRANSIENT = [_rate_limit, _timeout, _server_error, _refused, _disconnect,
             lambda: TimeoutError("slow"), lambda: ConnectionResetError("reset")]
PERMANENT = [_auth, _bad_request, _not_found, _permission, _context,
             lambda: KeyError("unexpected counter response")]


@pytest.mark.parametrize("make", TRANSIENT)
def test_throttling_and_outages_are_transient(make):
    assert transient(make())


@pytest.mark.parametrize("make", PERMANENT)
def test_rejections_and_unknown_errors_are_not_transient(make):
    assert not transient(make())


class CountFails(MockProvider):
    """The provider's token counter fails `times` times, then works."""

    def __init__(self, error, times=1):
        super().__init__()
        self.error, self.times, self.completions = error, times, 0

    async def plan_completion(self, messages, **kwargs):
        if self.times > 0:
            self.times -= 1
            raise self.error
        return await super().plan_completion(messages, **kwargs)

    async def complete(self, messages, **kwargs):
        self.completions += 1
        return await super().complete(messages, **kwargs)


async def test_a_throttled_count_is_a_wait_with_nothing_reserved(session):
    _, child, claim = await _work(session)
    provider = CountFails(_rate_limit())
    with pytest.raises(ModelBudgetBusy) as raised:
        await _wrap(session, child.id, claim, provider).complete(MESSAGES)
    assert raised.value.retryable and provider.completions == 0
    assert await _receipts(session) == []


async def test_a_rejected_count_still_stops_the_call(session):
    _, child, claim = await _work(session)
    with pytest.raises(ModelBudgetUnavailable, match="token counting failed"):
        await _wrap(session, child.id, claim, CountFails(_auth())).complete(MESSAGES)
    assert await _receipts(session) == []


async def test_a_throttled_count_through_the_worker_keeps_the_job_and_its_attempts(session):
    """Before this, one failed count recorded the job as permanently failed."""
    _, child, claim = await _work(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    provider = CountFails(_rate_limit())
    async with maker() as other:
        with pytest.raises(ModelBudgetBusy):
            await processor.process(other, provider, claim)
    # What the worker service does with a retryable wait.
    async with maker() as other:
        state = await processor.release_after_failure(
            other, claim, error="ModelBudgetBusy", refund_attempt=True)
    assert state == "queued"
    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    assert job.attempts == 0 and job.state == "queued"
    retry = await processor.claim_job(session, claim.job_id)
    outcome = await processor.process(session, provider, retry)
    assert outcome["outcome"] in ("review_opened", "answered", "prepared_private", "declined")
    assert [r[0] for r in await _receipts(session)] == ["settled"]
