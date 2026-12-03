"""Database adapter boundaries; synthetic connectors are not Cloud SQL evidence."""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from asgi_lifespan import LifespanManager
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import NullPool

from app.core.capabilities import capability_report
from app.core.config import Settings
from app.db.runtime import DatabaseRuntime, database_url


def iam_settings(**changes):
    return Settings(_env_file=None, **{
        "database_connection_mode": "cloud_sql_iam",
        "cloud_sql_instance": "test-project:europe-west1:test-instance",
        "cloud_sql_database": "test_database",
        "cloud_sql_iam_user": "runtime@test-project.iam",
        **changes,
    })


@pytest.mark.parametrize("changes", [
    {"cloud_sql_instance": ""}, {"cloud_sql_database": ""}, {"cloud_sql_iam_user": ""},
    {"cloud_sql_instance": "test-project:us-central1:test-instance"},
    {"cloud_sql_instance": "test-project:europe-west1:"},
    {"cloud_sql_instance": "test-project:europe-west1:test instance"},
    {"cloud_sql_instance": "test-project:europe-west1:test-instance "},
    {"cloud_sql_iam_user": "runtime@test-project.iam.gserviceaccount.com"},
    {"cloud_sql_iam_user": "runtime user@test-project.iam"},
    {"gcp_project_id": "different-project"}, {"gcp_region": "us-central1"},
    {"cloud_sql_ip_type": "anything"}, {"database_pool_size": 0},
    {"database_max_overflow": -1}, {"database_connect_timeout_seconds": 0},
    {"database_pool_timeout_seconds": 0}, {"database_connection_mode": "url"},
])
def test_invalid_iam_configuration_is_refused(changes):
    with pytest.raises(ValidationError):
        iam_settings(**changes)


def test_cloud_sql_does_not_expose_or_use_the_password_url():
    settings = iam_settings(database_url="postgresql://hidden:secret@localhost/private")
    assert database_url(settings) == "postgresql+asyncpg://"
    report = capability_report(settings)["capabilities"]["database"]
    assert report["mode"] == "cloud_sql_iam" and report["iam_authentication"]
    assert report["live_access"] == "not_verified"
    assert "secret" not in str(report) and "private" not in str(report)
    assert database_url(Settings(_env_file=None, database_url="postgresql://a@localhost/b")) == (
        "postgresql+psycopg://a@localhost/b"
    )


async def test_connector_is_lazy_shared_and_closed_after_the_pool():
    calls = []
    connector = AsyncMock()

    async def create(**kwargs):
        await asyncio.sleep(0)
        calls.append(("create", kwargs))
        return connector

    with patch("app.db.runtime.create_async_connector", side_effect=create) as factory:
        database = DatabaseRuntime(iam_settings())
        assert factory.call_count == 0
        assert database.engine.dialect.name == "postgresql"
        assert database.engine.dialect.driver == "asyncpg"
        await asyncio.gather(*(database._connect_cloud_sql() for _ in range(5)))
        assert factory.call_count == 1
        assert calls == [("create", {
            "refresh_strategy": "lazy", "enable_iam_auth": True,
            "ip_type": "private", "timeout": 30,
        })]
        assert connector.connect_async.await_count == 5
        connector.connect_async.assert_awaited_with(
            "test-project:europe-west1:test-instance", "asyncpg",
            user="runtime@test-project.iam", db="test_database", enable_iam_auth=True,
        )
        with patch.object(AsyncEngine, "dispose", new_callable=AsyncMock) as dispose:
            dispose.side_effect = lambda: calls.append(("dispose", {}))
            connector.close_async.side_effect = lambda: calls.append(("close", {}))
            await database.close()
            assert [call[0] for call in calls] == ["create", "dispose", "close"]
        # A later service lifespan creates a fresh connector in its active loop.
        await database._connect_cloud_sql()
        assert factory.call_count == 2
        await database.close()


async def test_connector_failure_has_no_local_database_fallback():
    with patch("app.db.runtime.create_async_connector", new_callable=AsyncMock) as factory:
        factory.side_effect = RuntimeError("ADC unavailable")
        database = DatabaseRuntime(iam_settings())
        with pytest.raises(RuntimeError, match="ADC unavailable"):
            async with database.engine.connect():
                pytest.fail("must not connect to the default local URL")
        assert factory.await_count == 1
        await database.close()


async def test_connector_closes_when_pool_cleanup_fails():
    connector = AsyncMock()
    with patch("app.db.runtime.create_async_connector", return_value=connector):
        database = DatabaseRuntime(iam_settings())
        await database._connect_cloud_sql()
        with patch.object(AsyncEngine, "dispose", side_effect=RuntimeError("pool failure")):
            with pytest.raises(RuntimeError, match="pool failure"):
                await database.close()
        connector.close_async.assert_awaited_once()
        await database.close()
        connector.close_async.assert_awaited_once()


@pytest.mark.parametrize("component", ["api", "worker"])
async def test_service_lifespan_releases_database_resources(component):
    from app.main import create_app
    from app.workers.service import create_worker_app

    with patch("app.db.lifecycle.database.close", new_callable=AsyncMock) as close, \
            patch("app.db.lifecycle.check_schema_at_startup", new_callable=AsyncMock) as check:
        app = create_app() if component == "api" else create_worker_app()
        async with LifespanManager(app):
            close.assert_not_awaited()
            check.assert_awaited_once()
        close.assert_awaited_once()


@pytest.mark.parametrize("mode", ["url", "cloud_sql_iam"])
async def test_real_local_postgres_through_both_dialects(mode):
    # Exercise SQLAlchemy's native asyncpg creator against the TEST database.
    # Only the connector transport is substituted; this is not IAM evidence.
    import asyncpg

    from tests.conftest import TEST_DB_URL

    connector = AsyncMock()
    dsn = TEST_DB_URL.replace("postgresql+psycopg://", "postgresql://", 1)

    async def connect(*args, **kwargs):
        return await asyncpg.connect(dsn)

    connector.connect_async.side_effect = connect
    settings = iam_settings() if mode == "cloud_sql_iam" else Settings(
        _env_file=None, database_url=TEST_DB_URL,
    )
    with patch("app.db.runtime.create_async_connector", return_value=connector) as factory:
        database = DatabaseRuntime(settings, pooled=False)
        assert isinstance(database.engine.pool, NullPool)
        try:
            async with database.engine.connect() as connection:
                assert (await connection.execute(text("SELECT 42"))).scalar_one() == 42
            assert factory.call_count == (1 if mode == "cloud_sql_iam" else 0)
        finally:
            await database.close()
