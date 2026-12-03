"""Check at startup that the database is at the latest Alembic migration.

A database left behind the code (manual test E1: eight migrations behind after
a branch switch) turns every signed-in request into a 500 with no hint why.
In development the process refuses to start and says which command fixes it;
in deployed environments, where the migration job may run just after a new
revision starts, it writes a structured ERROR event instead of failing the
rollout. The event name `database_schema_out_of_date` is stable: monitoring
alerts on it (see the deployment notes in `backend/README.md`).
"""
from __future__ import annotations

import logging

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.telemetry import record_error

log = logging.getLogger("recourse.schema")

# Stable event name for log-based alerts. Do not rename without updating them.
OUT_OF_DATE_EVENT = "database_schema_out_of_date"
FIX = "Run `cd backend && .venv/bin/alembic upgrade head`, then start the API again."


class SchemaOutOfDate(RuntimeError):
    """The database is not at the code's latest migration."""


def migration_heads() -> set[str]:
    config = Config()
    config.set_main_option("script_location", "app:db/migrations")
    return set(ScriptDirectory.from_config(config).get_heads())


async def applied_revisions(engine: AsyncEngine) -> set[str] | None:
    """The revisions recorded in the database; None when there is no record."""
    async with engine.connect() as conn:
        try:
            rows = (await conn.execute(text("SELECT version_num FROM alembic_version"))).all()
        except ProgrammingError:
            return None
    return {row[0] for row in rows}


def describe(applied: set[str] | None, heads: set[str]) -> str | None:
    """A sentence saying what is wrong, or None when the database is current."""
    if applied == heads:
        return None
    if not applied:
        return ("The database has no migrations applied (no alembic_version row); "
                f"the code expects {', '.join(sorted(heads))}.")
    return (f"The database is at migration {', '.join(sorted(applied))}, "
            f"but the code expects {', '.join(sorted(heads))}.")


async def check_schema_at_startup(engine: AsyncEngine, settings: Settings) -> None:
    try:
        applied = await applied_revisions(engine)
    except (OperationalError, DBAPIError, OSError) as exc:
        # An unreachable database is reported by the requests that need it.
        log.warning("Could not check the database migration at startup: %s", type(exc).__name__)
        return
    heads = migration_heads()
    problem = describe(applied, heads)
    if problem is None:
        return
    if settings.environment == "development":
        log.error("%s %s", problem, FIX)
        raise SchemaOutOfDate(f"{problem} {FIX}")
    record_error(
        OUT_OF_DATE_EVENT, environment=settings.environment,
        applied_revisions=sorted(applied or ()), expected_revisions=sorted(heads),
        message=f"Database schema out of date: {problem} "
                "Requests may fail until the migration job runs.",
    )
