"""Release each service process's database pool and connector on shutdown."""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db.session import database


@asynccontextmanager
async def database_lifespan(_app: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        await database.close()
