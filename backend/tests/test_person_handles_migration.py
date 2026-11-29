"""Person handles migrate in and out without touching agent or firm handles (D54)."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.conftest import requires_pg
from tests.test_firm_handles_migration import _seed
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_person_rows_go_on_downgrade_and_agent_and_firm_handles_stay(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with engine.begin() as conn:
        _seed(conn)
        conn.execute(text(
            "INSERT INTO agent_handles (handle, skeleton, organisation_id, owner_user_id, state) "
            "VALUES ('hale-okafor', 'haleokafor', 'o1', 'u1', 'active')"))
        conn.execute(text(
            "INSERT INTO agent_handles (handle, skeleton, account_user_id, owner_user_id, state) "
            "VALUES ('quiet-river-482', 'quletrlverb4z', 'u1', 'u1', 'active')"))
    # A row names exactly one of a profile, a firm or a person.
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO agent_handles (handle, skeleton, profile_id, account_user_id, state) "
            "VALUES ('two-kinds', 'twoklnds', 'p1', 'u1', 'previous')"))
    # A person's handle is never pending.
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO agent_handles (handle, skeleton, account_user_id, state) "
            "VALUES ('pending-person', 'pendlngperson', 'u1', 'pending')"))
    # One active handle per person.
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO agent_handles (handle, skeleton, account_user_id, state) "
            "VALUES ('second-person', 'secondperson', 'u1', 'active')"))
    migrate("downgrade", "c4e8b2f71a90")
    with engine.connect() as conn:
        handles = conn.execute(
            text("SELECT handle FROM agent_handles ORDER BY handle")).scalars().all()
        assert handles == ["hale-okafor", "hale-okafor-desk"]
    migrate("upgrade", "head")
    with engine.connect() as conn:
        assert conn.execute(text(
            "SELECT count(*) FROM agent_handles WHERE account_user_id IS NOT NULL")).scalar() == 0
