"""Firm invitations: one pending invitation per firm and email, and the table
goes away cleanly on downgrade."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.conftest import requires_pg
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_one_pending_invitation_per_email_and_downgrade_drops_the_table(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "e7a2c9d41f30")
    migrate("upgrade", "head")
    insert = text(
        "INSERT INTO firm_invitations (id, organisation_id, email, permissions, state, "
        "invited_by_user_id, expires_at, revision, created_at, updated_at) VALUES "
        "(:id, 'o_inv', 'ward@example.law', 'review', :state, 'u_inv', now() + interval '14 days', "
        "1, now(), now())")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id, auth_subject, display_name, preferred_language, "
                          "created_at, updated_at) "
                          "VALUES ('u_inv', 'synthetic_inv', '', 'en', now(), now())"))
        conn.execute(text("INSERT INTO organisations (id, name, org_type, status, handle_revision, "
                          "created_at, updated_at) "
                          "VALUES ('o_inv', 'Firm', 'firm', 'active', 0, now(), now())"))
        conn.execute(insert, {"id": "i1", "state": "pending"})
        # A revoked one doesn't block a new pending one for the same email.
        conn.execute(insert, {"id": "i0", "state": "revoked"})
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(insert, {"id": "i2", "state": "pending"})
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(insert, {"id": "i3", "state": "sent"})
    migrate("downgrade", "e7a2c9d41f30")
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT to_regclass('firm_invitations')")) is None
    migrate("upgrade", "head")
