"""Quota migration preserves old receipts without guessing historical owners."""
import hashlib
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.models.durable import (
    DurableTask,
    ModelAllowance,
    ModelCall,
    ModelCallAllowance,
    ProcessingJob,
)
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Inquiry
from app.models.network import AgentMessage, NetworkThread
from app.services.model_allowance import scope_hash
from tests.conftest import TEST_DB_URL, requires_pg

pytestmark = requires_pg


def test_legacy_receipt_survives_upgrade_without_an_invented_allocation():
    backend = Path(__file__).resolve().parents[1]
    base_url = make_url(TEST_DB_URL).set(drivername="postgresql")
    schema = "recourse_allowance_" + uuid.uuid4().hex
    scoped_url = base_url.set(query={**base_url.query, "options": f"-csearch_path={schema}"})
    env = {**os.environ, "DATABASE_URL": scoped_url.render_as_string(hide_password=False)}

    def migrate(operation, revision):
        result = subprocess.run(  # noqa: S603 - fixed Alembic operations; no shell or user input
            [sys.executable, "-m", "alembic", operation, revision], cwd=backend,
            env=env, capture_output=True, text=True, timeout=60, check=False,
        )
        assert result.returncode == 0, result.stderr

    with psycopg.connect(base_url.render_as_string(hide_password=False), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    engine = create_engine(scoped_url.set(drivername="postgresql+psycopg"))
    try:
        migrate("upgrade", "head")
        with Session(engine) as session:
            users = [User(auth_subject=f"fixture_{i}", display_name="Synthetic user")
                     for i in range(3)]
            session.add_all(users)
            session.flush()
            client = AgentIdentity(agent_type="personal", owner_user_id=users[0].id,
                                   display_name="Personal fixture")
            professional = AgentIdentity(agent_type="firm", owner_user_id=users[1].id,
                                         display_name="Professional fixture")
            matter = Inquiry(owner_user_id=users[0].id, topic="synthetic")
            session.add_all([client, professional, matter])
            session.flush()
            task = DurableTask(owner_user_id=users[0].id, agent_id=client.id, matter_id=matter.id,
                               goal="Synthetic migration fixture", tokens_used=13,
                               cost_accounted_usd_nanos=1600)
            thread = NetworkThread(initiator_agent_id=client.id, recipient_agent_id=professional.id,
                                   matter_id=matter.id)
            session.add_all([task, thread])
            session.flush()
            message = AgentMessage(thread_id=thread.id, sender_agent_id=client.id,
                recipient_agent_id=professional.id, client_message_id="fixture", task_id=task.id,
                message_type="service_query", purpose="Fixture", payload="{}", payload_hash="h")
            session.add(message)
            session.flush()
            job = ProcessingJob(message_id=message.id, state="done")
            session.add(job)
            session.flush()
            now = datetime.now(UTC)
            rows = [ModelAllowance(
                scope_key=key, period_start=now.date(), max_tokens=1000,
                max_cost_usd_nanos=100000, tokens_used=13, cost_accounted_usd_nanos=1600,
            ) for key in ("platform", f"user:{users[0].id}", f"user:{users[1].id}")]
            session.add_all(rows)
            session.flush()
            receipt = ModelCall(task_id=task.id, job_id=job.id, lease_token=1, call_key="fixture",
                input_hash="input", model="mock/primary", location="test_fixture",
                count_source="test_fixture", counted_input_tokens=10, max_output_tokens=20,
                input_rate_usd_nanos=100, output_rate_usd_nanos=200, rate_source="test_fixture",
                rate_expires_at=now + timedelta(days=1), reserved_tokens=30,
                reserved_cost_usd_nanos=5000, state="settled", actual_input_tokens=10,
                actual_output_tokens=3, accounted_cost_usd_nanos=1600, usage_source="test_fixture",
                result_text="synthetic", result_hash=hashlib.sha256(b"synthetic").hexdigest(),
                allowance_status="bound", allowance_scope_hash=scope_hash(rows))
            session.add(receipt)
            session.flush()
            session.add_all(
                ModelCallAllowance(call_id=receipt.id, allowance_id=row.id) for row in rows)
            receipt_id, task_id = receipt.id, task.id
            actor_id, new_owner_id = professional.id, users[2].id
            session.commit()
        migrate("downgrade", "d8e4a9062b17")
        # The older schema recorded no aggregate allocation. A later owner is
        # not evidence of who held the professional account at admission time.
        # Core update, not an ORM load: the downgraded table lacks columns
        # added later (such as the agent's appearance) that the model selects.
        with Session(engine) as session:
            identities = AgentIdentity.__table__
            session.execute(update(identities).where(identities.c.id == actor_id)
                            .values(owner_user_id=new_owner_id))
            session.commit()
        migrate("upgrade", "head")
        with Session(engine) as session:
            saved = session.get(ModelCall, receipt_id)
            assert saved.state == "settled" and saved.actual_input_tokens == 10
            assert saved.actual_output_tokens == 3 and saved.accounted_cost_usd_nanos == 1600
            assert saved.accounted_tokens == 13
            assert saved.usage_source == "test_fixture" and saved.result_text == "synthetic"
            assert saved.allowance_status == "unassigned" and saved.allowance_scope_hash is None
            assert session.scalar(select(func.count()).select_from(ModelAllowance)) == 0
            assert session.scalar(select(func.count()).select_from(ModelCallAllowance)) == 0
            task = session.get(DurableTask, task_id)
            assert task.tokens_used == 13 and task.cost_accounted_usd_nanos == 1600
    finally:
        engine.dispose()
        with psycopg.connect(
            base_url.render_as_string(hide_password=False), autocommit=True,
        ) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
