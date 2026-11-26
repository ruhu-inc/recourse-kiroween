"""Matters deleted before deletion reached their memory have it erased."""
from sqlalchemy import text

from tests.conftest import requires_pg
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def _required_columns(conn, table):
    return conn.execute(text(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_name = :t AND table_schema = current_schema() "
        "AND is_nullable = 'NO' AND column_default IS NULL"), {"t": table}).all()


def _insert(conn, table, values):
    # Fill every other required column with a neutral value for its type.
    filler = {"integer": 0, "bigint": 0, "boolean": False, "jsonb": "{}", "json": "{}",
              "timestamp with time zone": "2026-11-26T00:00:00Z"}
    row = dict(values)
    for name, kind in _required_columns(conn, table):
        row.setdefault(name, filler.get(kind, "x"))
    cols = ", ".join(row)
    params = ", ".join(":" + c for c in row)
    # Table and column names come from this file and the schema, never from input.
    conn.execute(text(f"INSERT INTO {table} ({cols}) VALUES ({params})"), row)  # noqa: S608


def test_memory_of_deleted_matters_is_erased_and_live_matters_keep_theirs(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "f2c7a9e4b318")
    with engine.begin() as conn:
        _insert(conn, "users", {"id": "u_del", "auth_subject": "synthetic_del"})
        _insert(conn, "inquiries", {"id": "m_gone", "owner_user_id": "u_del",
                                    "deletion_generation": 1, "status": "deleted"})
        _insert(conn, "inquiries", {"id": "m_live", "owner_user_id": "u_del",
                                    "deletion_generation": 0, "status": "open"})
        for item, matter in (("i_gone", "m_gone"), ("i_live", "m_live")):
            _insert(conn, "agent_memory_items", {
                "id": item, "owner_user_id": "u_del", "inquiry_id": matter, "key": "amount",
                "value": "300,000 RWF", "source_quote": "300,000 RWF", "memory_class": "matter",
                "state": "candidate", "retention_state": "normal", "revision": 1,
                "origin": "extracted", "confirmation_state": "candidate"})
    migrate("upgrade", "head")
    with engine.connect() as conn:
        rows = dict(conn.execute(text(
            "SELECT id, (state, retention_state, value, source_quote) FROM agent_memory_items "
            "WHERE id IN ('i_gone', 'i_live')")).all())
    assert tuple(rows["i_gone"]) == ("deleted", "erased", None, None)
    assert tuple(rows["i_live"]) == ("candidate", "normal", "300,000 RWF", "300,000 RWF")
