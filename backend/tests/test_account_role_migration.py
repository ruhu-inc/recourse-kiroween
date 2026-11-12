"""Recording how someone uses Recourse assumes nothing about existing accounts."""
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.identity import User
from tests.conftest import requires_pg
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_existing_accounts_keep_no_role_and_downgrade_drops_it(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "a82cfb907a65")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id, auth_subject, display_name, preferred_language, "
                          "created_at, updated_at) "
                          "VALUES ('u_existing', 'synthetic_existing', '', 'en', now(), now())"))
    migrate("upgrade", "head")
    with Session(engine) as session:
        assert session.scalar(select(User.account_role).where(User.id == "u_existing")) is None
        session.execute(text("UPDATE users SET account_role = 'personal' WHERE id = 'u_existing'"))
        session.commit()
    migrate("downgrade", "a82cfb907a65")
    with engine.connect() as conn:
        columns = conn.execute(text("SELECT column_name FROM information_schema.columns "
                                    "WHERE table_name = 'users' "
                                    "AND table_schema = current_schema()")).scalars().all()
    assert "account_role" not in columns
    migrate("upgrade", "head")
