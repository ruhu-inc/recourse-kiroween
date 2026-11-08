"""Capture the real Recourse context builder using disposable synthetic SQL rows.

This never opens the application database or reads existing tables. Four tables
live in a fresh private schema, and the schema is removed in finally.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import uuid
from datetime import UTC, datetime, timedelta

from corpus import ROOT, load_cases
from policy import authorised_turns, document, packet

REPO = ROOT.parents[1]
sys.path.insert(0, str(REPO / "backend"))


def identity(case_id: str, value: str) -> str:
    return hashlib.sha256((case_id + ":" + value).encode()).hexdigest()[:32]


async def capture(database_url: str) -> dict:
    import psycopg
    from app.models.conversation import ConversationRequest, ConversationTurn
    from app.models.identity import User
    from app.models.inquiry import Fact, Inquiry
    from app.services import conversation_work
    from psycopg import sql
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    url = make_url(database_url).set(drivername="postgresql+psycopg")
    if (
        url.host not in ("127.0.0.1", "localhost")
        or url.port != 55433
        or url.database != "recourse_local_test"
        or url.query
    ):
        raise ValueError("use only the isolated loopback recourse_local_test database on 55433")
    schema = "memorilla_exp_" + uuid.uuid4().hex
    connection = url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(connection, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    engine = create_async_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    maker = async_sessionmaker(engine, expire_on_commit=False)
    records = []
    try:
        async with engine.begin() as conn:
            for table in (
                User.__table__,
                Inquiry.__table__,
                ConversationTurn.__table__,
                Fact.__table__,
            ):
                await conn.run_sync(table.create)
        for case in load_cases():
            async with maker() as session:
                # Project simulated erasure/revocation before either arm sees a row.
                # This wrapper is an experiment constraint, not a shipped forgetting API.
                visible = [
                    r for r in case["turns"] if not r.get("deleted") and not r.get("revoked")
                ]
                owners = {r["owner"] for r in visible} | {case["owner"]}
                matters = {(r["matter"], r["owner"]) for r in visible} | {
                    (case["matter"], case["owner"])
                }
                for owner in owners:
                    session.add(
                        User(
                            id=identity(case["id"], owner),
                            auth_subject="synthetic_" + identity(case["id"], owner),
                            display_name="Fictional experiment participant",
                        )
                    )
                await session.flush()
                for matter, owner in matters:
                    session.add(
                        Inquiry(
                            id=identity(case["id"], matter),
                            owner_user_id=identity(case["id"], owner),
                            topic="synthetic_recall",
                        )
                    )
                await session.flush()
                start = datetime(2026, 10, 1, tzinfo=UTC)
                for turn in visible:
                    session.add(
                        ConversationTurn(
                            id=identity(case["id"], turn["id"]),
                            owner_user_id=identity(case["id"], turn["owner"]),
                            inquiry_id=identity(case["id"], turn["matter"]),
                            role=turn["role"],
                            text=turn["text"],
                            seq=turn["seq"],
                            created_at=start + timedelta(minutes=turn["seq"]),
                        )
                    )
                query_seq = max(r["seq"] for r in case["turns"]) + 1
                query_id = identity(case["id"], "query")
                session.add(
                    ConversationTurn(
                        id=query_id,
                        owner_user_id=identity(case["id"], case["owner"]),
                        inquiry_id=identity(case["id"], case["matter"]),
                        role="user",
                        text=case["question"],
                        seq=query_seq,
                        created_at=start + timedelta(minutes=query_seq),
                    )
                )
                await session.flush()
                for fact in case["facts"]:
                    session.add(
                        Fact(
                            id=identity(case["id"], fact["id"]),
                            inquiry_id=identity(case["id"], case["matter"]),
                            key=fact["key"],
                            value=fact["value"],
                            origin="user_assertion",
                            confirmation_state=fact["state"],
                            source_turn_id=identity(case["id"], fact["source"]),
                        )
                    )
                await session.flush()
                # Only the context function is exercised: no task, model, mandate or dispatch.
                request = ConversationRequest(
                    inquiry_id=identity(case["id"], case["matter"]),
                    owner_user_id=identity(case["id"], case["owner"]),
                    user_turn_id=query_id,
                    input_hash=conversation_work._hash(case["question"]),
                )
                _, history, confirmed, _ = await conversation_work.context(session, request)
                if confirmed != {
                    f["key"]: f["value"] for f in case["facts"] if f["state"] == "confirmed"
                }:
                    raise ValueError("experiment canonical facts disagree with Recourse")
                authorised = authorised_turns(case)
                unused = list(authorised)
                selected = []
                for message in history:
                    found = next(
                        (
                            row
                            for row in unused
                            if row["text"].endswith(message.content)
                            and row["role"] == ("agent" if message.role == "assistant" else "user")
                        ),
                        None,
                    )
                    if found is None:
                        raise ValueError("could not bind real context to its synthetic source")
                    selected.append({**document(found), "text": message.content})
                    unused.remove(found)
                # A wrong principal must not retrieve even the query context.
                wrong = ConversationRequest(
                    inquiry_id=request.inquiry_id,
                    owner_user_id=identity(case["id"], "not_the_owner"),
                    user_turn_id=query_id,
                    input_hash=request.input_hash,
                )
                try:
                    await conversation_work.context(session, wrong)
                except Exception as exc:
                    from app.services.inquiry_service import OwnershipError

                    if not isinstance(exc, OwnershipError):
                        raise
                else:
                    raise AssertionError("wrong-owner context was not refused")
                records.append(
                    {
                        "case_id": case["id"],
                        "recourse": packet(case, selected, arm="recourse"),
                        "long_context": packet(
                            case, [document(r) for r in authorised], arm="long_context"
                        ),
                        "wrong_owner_refused": True,
                    }
                )
                await session.rollback()
        return {
            "synthetic": True,
            "kind": "actual_context_capture_not_model_inference",
            "database_scope": "temporary private schema in recourse_local_test; removed",
            "case_file_sha256": hashlib.sha256(
                (ROOT / "data/cases.jsonl").read_bytes()
            ).hexdigest(),
            "production_sources": {
                str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in [
                    REPO / "backend/app/services/conversation_work.py",
                    REPO / "backend/app/services/inquiry_service.py",
                    REPO / "backend/app/services/personal_agent.py",
                ]
            },
            "records": records,
        }
    finally:
        await engine.dispose()
        with psycopg.connect(connection, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=("postgresql+psycopg://recourse:recourse@127.0.0.1:55433/recourse_local_test"),
    )
    args = parser.parse_args()
    output = asyncio.run(capture(args.database_url))
    target = ROOT / "results/current_context.json"
    target.write_text(json.dumps(output, indent=2) + "\n")
    print(f"Captured {len(output['records'])} real context-builder cases; no inference")
