"""Firm handles and firm domains migrate in and out without touching agent handles."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.conftest import requires_pg
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def _seed(conn):
    conn.execute(text(
        "INSERT INTO users (id, auth_subject, display_name, preferred_language, created_at, "
        "updated_at) VALUES ('u1', 'synthetic_owner', '', 'en', now(), now())"))
    conn.execute(text(
        "INSERT INTO organisations (id, name, org_type, status, created_at, updated_at) "
        "VALUES ('o1', 'Hale Okafor', 'firm', 'active', now(), now())"))
    conn.execute(text(
        "INSERT INTO agent_identities (id, agent_type, owner_user_id, display_name, status, "
        "capability_version, verification_state, created_at, updated_at, revision) "
        "VALUES ('a1', 'lawyer', 'u1', 'Desk', 'active', '1', 'unverified', now(), now(), 1)"))
    conn.execute(text(
        "INSERT INTO lawyer_profiles (id, owner_user_id, agent_id, display_name, jurisdictions, "
        "practice_areas, languages, publication_state, created_at, updated_at, revision) "
        "VALUES ('p1', 'u1', 'a1', 'Desk', 'lagos', 'housing', 'en', 'published', "
        "now(), now(), 1)"))
    conn.execute(text(
        "INSERT INTO agent_handles (handle, skeleton, profile_id, owner_user_id, state) "
        "VALUES ('hale-okafor-desk', 'haleokafordesk', 'p1', 'u1', 'active')"))


def test_firm_rows_go_on_downgrade_and_agent_handles_stay(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with engine.begin() as conn:
        _seed(conn)
        conn.execute(text(
            "INSERT INTO agent_handles (handle, skeleton, organisation_id, owner_user_id, state) "
            "VALUES ('hale-okafor', 'haleokafor', 'o1', 'u1', 'active')"))
        conn.execute(text(
            "INSERT INTO firm_domains (id, organisation_id, domain, token, state, "
            "created_by_user_id) VALUES ('d1', 'o1', 'okafor.law', 't', 'verified', 'u1')"))
    # A row names a profile or a firm, never both.
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO agent_handles (handle, skeleton, profile_id, organisation_id, state) "
            "VALUES ('both-kinds', 'bothklnds', 'p1', 'o1', 'previous')"))
    # One verified holder per domain.
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO organisations (id, name, org_type, status, created_at, updated_at) "
            "VALUES ('o2', 'Other', 'firm', 'active', now(), now())"))
        conn.execute(text(
            "INSERT INTO firm_domains (id, organisation_id, domain, token, state, "
            "created_by_user_id) VALUES ('d2', 'o2', 'okafor.law', 't', 'verified', 'u1')"))
    migrate("downgrade", "c7e2a9d4b501")
    with engine.connect() as conn:
        handles = conn.execute(text("SELECT handle FROM agent_handles")).scalars().all()
        assert handles == ["hale-okafor-desk"]
        assert conn.execute(text("SELECT to_regclass('firm_domains')")).scalar() is None
    migrate("upgrade", "head")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM firm_domains")).scalar() == 0
