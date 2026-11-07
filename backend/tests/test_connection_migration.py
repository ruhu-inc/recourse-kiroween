"""Networking upgrades invent no relationships and preserve recorded evidence."""

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.connection import ConnectionCommand, ProfessionalConnection
from app.models.identity import AgentIdentity, User
from app.models.professional import LawyerProfile
from tests.conftest import requires_pg
from tests.test_step_migration import migrated_schema as migrated_schema

pytestmark = requires_pg


def test_upgrade_creates_no_inferred_relationships_or_client_grants(request):
    engine, migrate = request.getfixturevalue("migrated_schema")
    migrate("downgrade", "6c458d20b173")
    migrate("upgrade", "head")
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(ProfessionalConnection)) == 0
        assert session.scalar(select(func.count()).select_from(ConnectionCommand)) == 0


@pytest.mark.parametrize("with_command", [False, True])
def test_downgrade_retains_networking_relationship_and_receipt_evidence(request, with_command):
    engine, migrate = request.getfixturevalue("migrated_schema")
    with Session(engine) as session:
        user = User(auth_subject="synthetic_network_owner", display_name="Synthetic owner")
        session.add(user)
        session.flush()
        profiles = []
        for name in ("First synthetic profile", "Second synthetic profile"):
            agent = AgentIdentity(owner_user_id=user.id, agent_type="lawyer", display_name=name)
            session.add(agent)
            session.flush()
            profile = LawyerProfile(owner_user_id=user.id, agent_id=agent.id, display_name=name)
            session.add(profile)
            session.flush()
            profiles.append(profile.id)
        a, b = sorted(profiles)
        relationship = ProfessionalConnection(
            profile_a_id=a, profile_b_id=b, requested_by_profile_id=a, state="pending"
        )
        session.add(relationship)
        session.flush()
        if with_command:
            session.add(
                ConnectionCommand(
                    connection_id=relationship.id,
                    actor_profile_id=a,
                    actor_user_id=user.id,
                    client_operation_id="migration_fixture",
                    action="request",
                    expected_revision=0,
                    intent_hash="i" * 64,
                    authority_snapshot="{}",
                    authority_hash="a" * 64,
                    result_snapshot="{}",
                    result_hash="r" * 64,
                )
            )
        session.commit()
        identity = relationship.id
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
    result = migrate("downgrade", "6c458d20b173", success=False)
    assert "cannot preserve professional connection evidence" in result.stderr
    with Session(engine) as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == head
        assert session.get(ProfessionalConnection, identity).state == "pending"
        assert session.scalar(select(func.count()).select_from(ConnectionCommand)) == int(
            with_command
        )
