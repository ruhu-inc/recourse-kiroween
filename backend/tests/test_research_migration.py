"""The research migration applies on the current head, matches the models and reverses."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

from tests.conftest import TEST_DB_URL, requires_pg

pytestmark = requires_pg
TABLES = {"research_plans", "research_issues", "research_queries", "evidence_snapshots",
          "legal_assessment_revisions", "change_feed_cursors"}


def test_upgrade_check_downgrade_roundtrip():
    backend = Path(__file__).resolve().parents[1]
    base = make_url(TEST_DB_URL).set(drivername="postgresql")
    schema = "recourse_research_" + uuid.uuid4().hex
    scoped = base.set(query={**base.query, "options": f"-csearch_path={schema}"})
    env = {**os.environ, "DATABASE_URL": scoped.render_as_string(hide_password=False)}

    def alembic(*args):
        return subprocess.run(  # noqa: S603 -- fixed commands against an isolated schema
            [sys.executable, "-m", "alembic", *args], cwd=backend, env=env,
            capture_output=True, text=True, timeout=120, check=False)

    with psycopg.connect(base.render_as_string(hide_password=False), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    engine = create_engine(scoped.set(drivername="postgresql+psycopg"))
    try:
        assert alembic("upgrade", "head").returncode == 0
        assert TABLES <= set(inspect(engine).get_table_names())
        uniques = {u["name"] for u in inspect(engine).get_unique_constraints("research_plans")}
        assert {"uq_research_plan_request", "uq_research_plan_run_request"} <= uniques
        snapshot_uniques = inspect(engine).get_unique_constraints("evidence_snapshots")
        assert any(u["column_names"] == ["plan_id", "anchor_id", "span_hash"]
                   for u in snapshot_uniques)
        check = alembic("check")
        assert check.returncode == 0, check.stdout + check.stderr
        assert alembic("downgrade", "70205a2383c8").returncode == 0
        assert not TABLES & set(inspect(engine).get_table_names())
        assert alembic("upgrade", "head").returncode == 0
    finally:
        engine.dispose()
        with psycopg.connect(base.render_as_string(hide_password=False), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
