"""New work is never discarded to downgrade to the old peer-only queue."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.conversation import ConversationRequest, ConversationTurn
from app.models.durable import DurableTask, ProcessingJob
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Inquiry
from tests.conftest import TEST_DB_URL, requires_pg

pytestmark = requires_pg


def test_request_origin_constraints_and_lossy_downgrade_refusal():
    backend = Path(__file__).resolve().parents[1]
    base = make_url(TEST_DB_URL).set(drivername="postgresql")
    schema = "recourse_conversation_" + uuid.uuid4().hex
    scoped = base.set(query={**base.query, "options": f"-csearch_path={schema}"})
    env = {**os.environ, "DATABASE_URL": scoped.render_as_string(hide_password=False)}

    def migrate(operation, revision):
        return subprocess.run(  # noqa: S603 -- fixed commands against an isolated schema
            [sys.executable, "-m", "alembic", operation, revision], cwd=backend, env=env,
            capture_output=True, text=True, timeout=60, check=False,
        )

    with psycopg.connect(base.render_as_string(hide_password=False), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    engine = create_engine(scoped.set(drivername="postgresql+psycopg"))
    try:
        result = migrate("upgrade", "head")
        assert result.returncode == 0, result.stderr
        with Session(engine) as session:
            owner = User(auth_subject="synthetic-owner", display_name="Fixture")
            session.add(owner)
            session.flush()
            agent = AgentIdentity(agent_type="personal", owner_user_id=owner.id, display_name="AI")
            matter = Inquiry(owner_user_id=owner.id)
            session.add_all([agent, matter])
            session.flush()
            task = DurableTask(owner_user_id=owner.id, agent_id=agent.id, matter_id=matter.id,
                               goal="Synthetic request", max_messages=0)
            turn = ConversationTurn(inquiry_id=matter.id, owner_user_id=owner.id,
                                    role="user", text="Synthetic question")
            session.add_all([task, turn])
            session.flush()
            request = ConversationRequest(inquiry_id=matter.id, owner_user_id=owner.id,
                task_id=task.id, user_turn_id=turn.id, client_request_id="synthetic",
                input_hash="i" * 64, context_hash="c" * 64, max_tokens=100,
                max_cost_usd_nanos=100)
            session.add(request)
            session.flush()
            request_id = request.id
            session.add(ProcessingJob(
                kind="personal_conversation", conversation_request_id=request_id,
            ))
            session.commit()
            with pytest.raises(IntegrityError) as invalid:
                session.add(ProcessingJob(
                    kind="inbound_request", conversation_request_id=request_id,
                ))
                session.flush()
            assert invalid.value.orig.sqlstate == "23514"
            session.rollback()
        result = migrate("downgrade", "1c8f62a9d504")
        assert result.returncode != 0 and "cannot preserve durable conversation" in result.stderr
        with Session(engine) as session:
            assert session.get(ConversationRequest, request_id).client_request_id == "synthetic"
            assert session.scalar(select(ProcessingJob.kind)) == "personal_conversation"
    finally:
        engine.dispose()
        with psycopg.connect(base.render_as_string(hide_password=False), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
