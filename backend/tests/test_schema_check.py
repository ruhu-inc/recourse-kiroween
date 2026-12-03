"""Startup check that the database is at the latest migration (manual test E1)."""
import json
import logging
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.db import schema_check


def _settings(environment: str) -> Settings:
    return Settings.model_construct(environment=environment)


def test_there_is_one_migration_head():
    assert len(schema_check.migration_heads()) == 1


def test_describe_says_what_is_wrong():
    assert schema_check.describe({"abc"}, {"abc"}) is None
    assert "no migrations applied" in (schema_check.describe(None, {"abc"}) or "")
    assert "at migration old" in (schema_check.describe({"old"}, {"new"}) or "")


async def test_development_refuses_to_start_when_behind():
    with patch.object(schema_check, "applied_revisions", AsyncMock(return_value={"old"})), \
            patch.object(schema_check, "migration_heads", return_value={"new"}):
        with pytest.raises(schema_check.SchemaOutOfDate, match="alembic upgrade head"):
            await schema_check.check_schema_at_startup(object(), _settings("development"))


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


async def test_deployed_environments_log_an_alertable_event_instead_of_failing():
    # Monitoring alerts on this exact event name at ERROR severity (manual test D11).
    # Captured on the operations logger itself: it may not propagate to the root.
    logger = logging.getLogger("recourse.operations")
    capture, level = _Capture(), logger.level
    logger.addHandler(capture)
    logger.setLevel(logging.INFO)
    try:
        with patch.object(schema_check, "applied_revisions", AsyncMock(return_value={"old"})), \
                patch.object(schema_check, "migration_heads", return_value={"new"}):
            await schema_check.check_schema_at_startup(object(), _settings("production"))
    finally:
        logger.removeHandler(capture)
        logger.setLevel(level)
    records = capture.records
    assert len(records) == 1 and records[0].levelno == logging.ERROR
    event = json.loads(records[0].getMessage())
    assert event["event"] == "database_schema_out_of_date" == schema_check.OUT_OF_DATE_EVENT
    assert event["severity"] == "ERROR"
    assert event["applied_revisions"] == ["old"] and event["expected_revisions"] == ["new"]
    assert event["environment"] == "production" and "out of date" in event["message"]


async def test_current_database_starts_quietly(caplog):
    with patch.object(schema_check, "applied_revisions", AsyncMock(return_value={"new"})), \
            patch.object(schema_check, "migration_heads", return_value={"new"}):
        await schema_check.check_schema_at_startup(object(), _settings("development"))
    assert "SCHEMA" not in caplog.text


async def test_unreachable_database_is_left_to_requests():
    failing = AsyncMock(side_effect=OperationalError("select", {}, Exception("refused")))
    with patch.object(schema_check, "applied_revisions", failing):
        await schema_check.check_schema_at_startup(object(), _settings("development"))
