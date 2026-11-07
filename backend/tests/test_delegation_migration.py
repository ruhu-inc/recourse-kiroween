"""Existing action-mode configurations are not converted into owner approvals."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.models.identity import AgentIdentity, User
from app.models.professional import (
    AgentConfiguration,
    AgentWorkflowVersion,
    DelegationPolicyVersion,
    LawyerProfile,
)
from app.services.professional_service import compute_base_content_hash
from tests.conftest import TEST_DB_URL, requires_pg

pytestmark = requires_pg


def test_legacy_configuration_survives_without_an_invented_policy():
    backend = Path(__file__).resolve().parents[1]
    base = make_url(TEST_DB_URL).set(drivername="postgresql")
    schema = "recourse_delegation_" + uuid.uuid4().hex
    scoped = base.set(query={**base.query, "options": f"-csearch_path={schema}"})
    env = {**os.environ, "DATABASE_URL": scoped.render_as_string(hide_password=False)}

    def migrate(operation, revision):
        result = subprocess.run(  # noqa: S603 - fixed Alembic operations, no shell or user input
            [sys.executable, "-m", "alembic", operation, revision], cwd=backend, env=env,
            capture_output=True, text=True, timeout=60, check=False,
        )
        assert result.returncode == 0, result.stderr

    with psycopg.connect(base.render_as_string(hide_password=False), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    engine = create_engine(scoped.set(drivername="postgresql+psycopg"))
    try:
        migrate("upgrade", "head")
        with Session(engine) as session:
            owner = User(auth_subject="fixture_owner", display_name="Synthetic owner")
            session.add(owner)
            session.flush()
            agent = AgentIdentity(agent_type="lawyer", owner_user_id=owner.id,
                                  display_name="Synthetic professional")
            session.add(agent)
            session.flush()
            profile = LawyerProfile(owner_user_id=owner.id, agent_id=agent.id,
                                    display_name="Synthetic profile")
            session.add(profile)
            session.flush()
            config = AgentConfiguration(profile_id=profile.id, agent_id=agent.id, version=1,
                display_name="Legacy synthetic configuration", status="published",
                approved_services="Synthetic service catalogue",
                action_modes='{"service_query":"automatic"}', published_by_user_id=owner.id)
            session.add(config)
            session.flush()
            config.content_hash = compute_base_content_hash(config)
            config_id, original_hash = config.id, config.content_hash
            session.commit()
        migrate("downgrade", "f7a6180c3e42")
        migrate("upgrade", "head")
        with Session(engine) as session:
            saved = session.get(AgentConfiguration, config_id)
            assert saved.status == "published" and saved.content_hash == original_hash
            assert saved.approved_services == "Synthetic service catalogue"
            assert saved.action_modes == '{"service_query":"automatic"}'
            assert saved.policy_revision == 0 and saved.policy_hash == saved.workflow_hash == ""
            for model in (AgentWorkflowVersion, DelegationPolicyVersion):
                assert session.scalar(select(func.count()).select_from(model)) == 0
    finally:
        engine.dispose()
        with psycopg.connect(base.render_as_string(hide_password=False), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
