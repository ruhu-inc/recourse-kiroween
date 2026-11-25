"""Choosing an agent's look keeps existing agents on the default look."""
from sqlalchemy import text

from tests.conftest import requires_pg
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_existing_agents_keep_the_default_look_and_downgrade_drops_it(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "d1e5b7c8a905")
    migrate("upgrade", "head")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id, auth_subject, display_name, preferred_language, "
                          "created_at, updated_at) "
                          "VALUES ('u_look', 'synthetic_look', '', 'en', now(), now())"))
        conn.execute(text("INSERT INTO agent_identities (id, agent_type, owner_user_id, "
                          "display_name, status, capability_version, verification_state, revision, "
                          "created_at, updated_at) VALUES ('a_look', 'personal', 'u_look', "
                          "'Personal agent', 'active', '1', 'demo_only', 1, now(), now())"))
        look = text("SELECT appearance FROM agent_identities WHERE id = 'a_look'")
        assert conn.scalar(look) is None
        conn.execute(text("UPDATE agent_identities SET appearance = 'owl:violet' "
                          "WHERE id = 'a_look'"))
        # The look the app saves today has a shape too.
        conn.execute(text("UPDATE agent_identities SET appearance = 'owl:violet:cloud' "
                          "WHERE id = 'a_look'"))
        assert conn.scalar(look) == "owl:violet:cloud"
    # Before the shape existed, the look keeps its style and colour.
    migrate("downgrade", "d4aa23691200")
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT appearance FROM agent_identities "
                                "WHERE id = 'a_look'")) == "owl:violet"
    migrate("downgrade", "d1e5b7c8a905")
    with engine.connect() as conn:
        columns = conn.execute(text("SELECT column_name FROM information_schema.columns "
                                    "WHERE table_name = 'agent_identities' "
                                    "AND table_schema = current_schema()")).scalars().all()
    assert "appearance" not in columns
    migrate("upgrade", "head")
