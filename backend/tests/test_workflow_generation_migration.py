"""New builder origins migrate without changing existing saved choices."""

import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from app.models import Base
from tests.conftest import TEST_DB_URL, requires_pg

pytestmark = requires_pg


def test_workflow_migrations_round_trip_and_match_models():
    base = make_url(TEST_DB_URL).set(drivername="postgresql")
    schema = "workflow_migration_" + uuid.uuid4().hex
    scoped = base.set(query={**base.query, "options": f"-csearch_path={schema}"})
    env = {**os.environ, "DATABASE_URL": scoped.render_as_string(hide_password=False)}
    backend = Path(__file__).resolve().parents[1]

    def migrate(action, revision):
        result = subprocess.run(  # noqa: S603 - fixed migration operations, no shell
            [sys.executable, "-m", "alembic", action, revision],
            cwd=backend,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr

    with psycopg.connect(base.render_as_string(hide_password=False), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    engine = create_engine(scoped.set(drivername="postgresql+psycopg"))
    try:
        migrate("upgrade", "12ad48cb703e")
        migrate("upgrade", "head")
        migrate("downgrade", "12ad48cb703e")
        migrate("upgrade", "head")
        with engine.connect() as conn:
            drift = compare_metadata(MigrationContext.configure(conn), Base.metadata)
            assert drift == [], drift
    finally:
        engine.dispose()
        with psycopg.connect(base.render_as_string(hide_password=False), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
