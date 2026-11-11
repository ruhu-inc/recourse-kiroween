"""Existing professional agents get valid handles; downgrading removes them."""

from sqlalchemy import text

from tests.conftest import requires_pg
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_backfill_gives_published_agents_active_handles_and_drafts_pending_ones(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "b3d41f6e2a10")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, auth_subject, display_name, preferred_language, "
                "created_at, updated_at) VALUES ('u1', 'synthetic_owner', '', 'en', now(), now())"
            )
        )
        for n, (name, state) in enumerate(
            [("Hale & Okafor LLP", "published"), ("Hale Okafor", "draft"), ("Admin", "draft")]
        ):
            conn.execute(
                text(
                    "INSERT INTO agent_identities (id, agent_type, owner_user_id, display_name, "
                    "status, "
                    "capability_version, "
                    "verification_state, created_at, updated_at, revision) "
                    "VALUES (:a, 'lawyer', 'u1', :n, 'active', '1', 'unverified', now(), now(), 1)"
                ),
                {"a": f"agent{n}", "n": name},
            )
            conn.execute(
                text(
                    "INSERT INTO lawyer_profiles (id, owner_user_id, agent_id, display_name, "
                    "jurisdictions, "
                    "practice_areas, languages, publication_state, created_at, updated_at, "
                    "revision) "
                    "VALUES (:p, 'u1', :a, :n, 'lagos', 'contracts', 'en', :s, "
                    "now() + (:o || ' seconds')::interval, "
                    "now(), 1)"
                ),
                {"p": f"profile{n}", "a": f"agent{n}", "n": name, "s": state, "o": n},
            )
    migrate("upgrade", "head")
    with engine.connect() as conn:
        rows = dict(
            conn.execute(text("SELECT profile_id, handle || ':' || state FROM agent_handles")).all()
        )
    assert rows["profile0"] == "hale-okafor:active"
    # Same words, so the next free variant.
    assert rows["profile1"].endswith(":pending") and rows["profile1"] != "hale-okafor:pending"
    # A reserved name is never handed out; another valid candidate is used.
    assert not rows["profile2"].startswith("admin:")
    migrate("downgrade", "b3d41f6e2a10")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT to_regclass('agent_handles')")).scalar() is None
    migrate("upgrade", "head")
