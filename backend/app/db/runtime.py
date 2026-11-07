"""Database pools for local PostgreSQL and IAM-authenticated Cloud SQL.

Connector credentials and network access are acquired on first connection in
the running event loop. Importing the API or running offline migrations does
not contact Google. IAM mode never falls back to the local connection URL.
"""
from __future__ import annotations

import asyncio
from typing import cast

from google.cloud.sql.connector import Connector, create_async_connector
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.core.config import Settings


def database_url(settings: Settings) -> str:
    if settings.database_connection_mode == "cloud_sql_iam":
        return "postgresql+asyncpg://"
    return settings.database_url.replace("postgresql://", "postgresql+psycopg://", 1)


class DatabaseRuntime:
    def __init__(self, settings: Settings, *, pooled: bool = True) -> None:
        self.settings = settings
        self._connector: Connector | None = None
        self._connector_lock = asyncio.Lock()
        self.engine = self._create_engine(pooled=pooled)

    def _create_engine(self, *, pooled: bool) -> AsyncEngine:
        options = {"async_creator": self._connect_cloud_sql} if (
            self.settings.database_connection_mode == "cloud_sql_iam"
        ) else {}
        if not pooled:
            return create_async_engine(database_url(self.settings), poolclass=pool.NullPool,
                                       hide_parameters=True, **options)
        return create_async_engine(
            database_url(self.settings), pool_pre_ping=True, hide_parameters=True,
            pool_size=self.settings.database_pool_size,
            max_overflow=self.settings.database_max_overflow,
            pool_timeout=self.settings.database_pool_timeout_seconds,
            **options,
        )

    async def _connect_cloud_sql(self) -> object:
        async with self._connector_lock:
            if self._connector is None:
                self._connector = await create_async_connector(
                    refresh_strategy="lazy", enable_iam_auth=True,
                    ip_type=self.settings.cloud_sql_ip_type,
                    timeout=self.settings.database_connect_timeout_seconds,
                )
            connector = self._connector
        return cast(object, await connector.connect_async(
            self.settings.cloud_sql_instance, "asyncpg",
            user=self.settings.cloud_sql_iam_user, db=self.settings.cloud_sql_database,
            enable_iam_auth=True,
        ))

    async def close(self) -> None:
        # Return pooled connections before shutting down their TLS connector.
        try:
            await self.engine.dispose()
        finally:
            async with self._connector_lock:
                if self._connector is not None:
                    await self._connector.close_async()
                    self._connector = None
