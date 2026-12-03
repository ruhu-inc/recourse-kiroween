"""Founders of existing firms get Admin; fees and verification notices (c3f8a1d6e472)."""
from sqlalchemy import text

from tests.conftest import requires_pg
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg

BEFORE = "a6c4e2f8b915"
ADMIN = "conflict_screen,connect,edit,manage_budget,manage_team,publish,review"


def _seed(conn) -> None:
    for uid in ("u_f1", "u_f2", "u_staff"):
        conn.execute(text("INSERT INTO users (id, auth_subject, display_name, preferred_language,"
                          " created_at, updated_at) VALUES (:id, :id, '', 'en', now(), now())"),
                     {"id": uid})
    conn.execute(text("INSERT INTO organisations (id, name, org_type, status, created_at,"
                      " updated_at) VALUES ('o_1', 'F', 'firm', 'active', now(), now())"))
    for mid, uid, role, perms in (
        ("m_f1", "u_f1", "founder", "connect,edit,manage_budget,manage_team,publish,review"),
        ("m_f2", "u_f2", "founder", "edit,intake,publish"),
        ("m_staff", "u_staff", "staff", "review"),
    ):
        conn.execute(text("INSERT INTO memberships (id, user_id, organisation_id, role,"
                          " permissions, status, revision, created_at, updated_at)"
                          " VALUES (:id, :u, 'o_1', :r, :p, 'active', 1, now(), now())"),
                     {"id": mid, "u": uid, "r": role, "p": perms})


def test_founders_get_admin_and_keep_extra_permissions(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", BEFORE)
    with engine.begin() as conn:
        _seed(conn)
    migrate("upgrade", "head")
    with engine.begin() as conn:
        rows = dict(conn.execute(text(
            "SELECT id, permissions FROM memberships WHERE id LIKE 'm\\_%'")).all())
        assert rows == {"m_f1": ADMIN, "m_f2": ADMIN.replace("edit,", "edit,intake,"),
                        "m_staff": "review"}
        assert conn.scalar(text("SELECT revision FROM memberships WHERE id = 'm_f1'")) == 2
        assert conn.scalar(text("SELECT revision FROM memberships WHERE id = 'm_staff'")) == 1
        assert conn.scalar(text(
            "SELECT column_default FROM information_schema.columns WHERE table_name ="
            " 'agent_configurations' AND column_name = 'fees'"
            " AND table_schema = current_schema()")) == "'[]'::text"
        conn.execute(text("INSERT INTO in_app_notifications (id, principal_id, notification_type,"
                          " object_type, object_id, status_code, dedup_key, created_at)"
                          " VALUES ('n_v', 'u_f1', 'verification_decided', 'verification', 'v1',"
                          " 'verification_approved', 'k_v', now())"))
    # Downgrade drops the notices and the column; founders keep what they were given.
    migrate("downgrade", BEFORE)
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM in_app_notifications WHERE id = 'n_v'")) == 0
        assert conn.scalar(text("SELECT permissions FROM memberships WHERE id = 'm_f1'")) == ADMIN
        assert conn.scalar(text(
            "SELECT count(*) FROM information_schema.columns WHERE table_name ="
            " 'agent_configurations' AND column_name = 'fees'"
            " AND table_schema = current_schema()")) == 0
    migrate("upgrade", "head")
