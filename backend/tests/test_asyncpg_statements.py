"""Raw SQL statements prepared through asyncpg, the driver production uses.

The rest of the suite runs on psycopg, which sends typed parameters; asyncpg
sends them untyped and lets Postgres infer the type from the statement, so a
statement can pass every test here and still fail on Cloud Run. On 2026-11-25
the task lease failed with "operator does not exist: text > timestamp with
time zone" and no chat reply could be processed."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.workers.processor import TASK_LEASE_SQL
from tests.conftest import TEST_DB_URL, requires_pg

pytestmark = requires_pg


async def test_the_task_lease_statement_prepares_on_asyncpg(session):
    # `session` creates the schema; the statement runs on its own engine.
    engine = create_async_engine(TEST_DB_URL.replace("+psycopg", "+asyncpg"))
    try:
        async with engine.begin() as conn:
            now = datetime.now(UTC)
            held = (await conn.execute(text(TASK_LEASE_SQL), {
                "id": "no-such-task", "revision": 0,
                "deadline": now + timedelta(minutes=5), "expires": now + timedelta(minutes=1),
            })).first()
    finally:
        await engine.dispose()
    assert held is None
