"""Chat titles, and cross-chat memory off by default for new people only (A9, A10)."""
from sqlalchemy import text

from tests.conftest import requires_pg
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg

BEFORE = "d4e2a7c9b513"


def _user(conn, user_id: str) -> None:
    conn.execute(text("INSERT INTO users (id, auth_subject, display_name, preferred_language, "
                      "created_at, updated_at) "
                      "VALUES (:id, :subject, '', 'en', now(), now())"),
                 {"id": user_id, "subject": f"synthetic_{user_id}"})


def test_existing_people_keep_cross_chat_memory_and_new_people_start_without_it(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", BEFORE)
    with engine.begin() as conn:
        _user(conn, "u_before")
        _user(conn, "u_chose_off")
        conn.execute(text("INSERT INTO memory_preferences (user_id, "
                          "cross_session_preferences_enabled, created_at, updated_at) "
                          "VALUES ('u_chose_off', false, now(), now())"))
    migrate("upgrade", "head")
    with engine.begin() as conn:
        prefs = dict(conn.execute(text(
            "SELECT user_id, cross_session_preferences_enabled FROM memory_preferences")).all())
        # Before: no row meant on, so it stays on; an explicit choice is kept.
        assert prefs == {"u_before": True, "u_chose_off": False}
        _user(conn, "u_after")
        conn.execute(text("INSERT INTO memory_preferences (user_id, created_at, updated_at) "
                          "VALUES ('u_after', now(), now())"))
        assert conn.scalar(text("SELECT cross_session_preferences_enabled FROM memory_preferences "
                                "WHERE user_id = 'u_after'")) is False
        columns = conn.execute(text("SELECT column_name FROM information_schema.columns "
                                    "WHERE table_name = 'inquiries' "
                                    "AND table_schema = current_schema()")).scalars().all()
        assert "title" in columns
    migrate("downgrade", BEFORE)
    with engine.connect() as conn:
        columns = conn.execute(text("SELECT column_name FROM information_schema.columns "
                                    "WHERE table_name = 'inquiries' "
                                    "AND table_schema = current_schema()")).scalars().all()
    assert "title" not in columns
    migrate("upgrade", "head")
