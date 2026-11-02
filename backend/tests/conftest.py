"""Test fixtures. Integration and property tests run against the local
Postgres+pgvector container (infra/docker-compose.yml). Tables are created
from SQLAlchemy metadata into an isolated test database per session.
"""
import os

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models import Base

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://recourse:recourse@localhost:5433/recourse_test",
)


def _pg_available() -> bool:
    import socket

    host, port = "localhost", 5433
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


requires_pg = pytest.mark.skipif(not _pg_available(), reason="local Postgres not running")


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    engine = create_async_engine(TEST_DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with maker() as s:
        yield s
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def grant_test_mandate(
    session,
    *,
    personal_agent,
    recipients,
    message_types=("service_query",),
    shareable=("jurisdiction",),
    facts=None,
    max_messages=6,
):
    """Create a matter (with optional confirmed facts) and an active mandate for
    `personal_agent`. Tests use this instead of bypassing the mandate check."""
    from app.models.inquiry import Fact, Inquiry
    from app.models.network import AgentMandate

    inquiry = Inquiry(owner_user_id=personal_agent.owner_user_id, topic="t")
    session.add(inquiry)
    await session.flush()
    for k, v in (facts or {}).items():
        session.add(Fact(inquiry_id=inquiry.id, key=k, value=v,
                         origin="user_assertion", confirmation_state="confirmed"))
    mandate = AgentMandate(
        grantor_user_id=personal_agent.owner_user_id,
        grantee_agent_id=personal_agent.id,
        matter_id=inquiry.id,
        goal="test",
        allowed_recipient_agent_ids=",".join(r.id for r in recipients),
        allowed_message_types=",".join(message_types),
        shareable_fact_keys=",".join(shareable),
        max_messages=max_messages,
    )
    session.add(mandate)
    await session.commit()
    return inquiry, mandate
