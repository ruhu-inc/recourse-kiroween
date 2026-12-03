"""Check the schema on startup, and release each service process's database
pool and connector on shutdown."""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db.schema_check import check_schema_at_startup
from app.db.session import database


@asynccontextmanager
async def database_lifespan(_app: FastAPI) -> AsyncIterator[None]:
    try:
        # Refuses to start in development when the database is behind the code.
        await check_schema_at_startup(database.engine, database.settings)
        yield
    finally:
        await database.close()
