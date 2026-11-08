"""Application-owned extraction continuation, separate from graph projections."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import ConversationExtraction, ConversationRequest, ConversationTurn
from app.models.durable import (
    ApplicationStepCommit,
    AuthorityDecision,
    DurableTask,
    ModelCall,
    OutboxEvent,
    ProcessingJob,
)
from app.services import model_admission, private_step, task_service
from app.services.durable_step import AuthorityProof, hash_payload, step_commit_id
from app.services.extraction import ExtractedFacts


@dataclass(frozen=True)
class Continuation:
    extracted: ExtractedFacts
    next_call_sequence: int
    commit_id: str


def candidates(extracted: ExtractedFacts, narrative: str) -> ExtractedFacts:
    """Validate provenance before persisting proposals; never confirm them."""
    seen: set[tuple[str, str, str]] = set()
    result = ExtractedFacts()
    for fact in extracted.facts:
        key, value, quote = fact.key.strip(), fact.value.strip(), fact.quote
        identity = key, value, quote
        if not key or not value or not quote.strip() or quote not in narrative or identity in seen:
            continue
        seen.add(identity)
        result.facts.append(fact.model_copy(update={"key": key, "value": value}))
    return result


def result_payload(request_id: str, digest: str, sequence: int) -> dict[str, object]:
    return {
        "schema": "private-extraction-result-v1",
        "request_id": request_id,
        "candidates_hash": digest,
        "next_call_sequence": sequence,
        "next_node": "respond",
        "is_legal_authority": False,
    }


def _denied() -> task_service.TaskPermissionError:
    return task_service.TaskPermissionError("private extraction checkpoint requires reconciliation")


def _source_metadata(row: ModelCall) -> dict[str, object]:
    return {
        "id": row.id,
        "call_key": row.call_key,
        "input_hash": row.input_hash,
        "model": row.model,
        "result_hash": row.result_hash,
    }


async def _sources(
    session: AsyncSession,
    request: ConversationRequest,
    job_id: str,
    sequence: int,
    receipt_ids: list[str] | None = None,
) -> tuple[ExtractedFacts, list[ModelCall]]:
    if type(sequence) is not int or not 1 <= sequence <= 3:
        raise _denied()
    query = select(ModelCall).where(
        ModelCall.task_id == request.task_id,
        ModelCall.job_id == job_id,
        ModelCall.state != "no_execution",  # released after a provider pre-execution rejection
        ModelCall.call_key.in_([str(index) for index in range(sequence)]),
    )
    if receipt_ids is not None:
        if len(receipt_ids) != sequence or len(set(receipt_ids)) != sequence:
            raise _denied()
        query = query.where(ModelCall.id.in_(receipt_ids))
    rows = list((await session.execute(query.order_by(ModelCall.call_key))).scalars())
    if len(rows) != sequence:
        raise _denied()
    parsed = ExtractedFacts()
    for index, row in enumerate(rows):
        try:
            await model_admission.validate(session, row)
        except model_admission.AdmissionEvidenceError as exc:
            raise _denied() from exc
        if (
            row.call_key != str(index)
            or row.state != "settled"
            or row.finish_reason != "stop"
            or row.allowance_status != "bound"
            or row.result_text is None
            or row.result_hash != hashlib.sha256(row.result_text.encode()).hexdigest()
        ):
            raise _denied()
        try:
            parsed = ExtractedFacts.model_validate_json(row.result_text)
        except ValidationError:
            if index == sequence - 1 and sequence != 3:
                raise _denied() from None
            parsed = ExtractedFacts()
        else:
            if index != sequence - 1:
                raise _denied()  # A valid result must stop the structured retry loop.
    turn = await session.get(ConversationTurn, request.user_turn_id, populate_existing=True)
    if (
        turn is None
        or turn.inquiry_id != request.inquiry_id
        or turn.owner_user_id != request.owner_user_id
        or turn.role != "user"
        or hash_payload(turn.text) != request.input_hash
    ):
        raise _denied()
    return candidates(parsed, turn.text), rows


async def authorize(
    session: AsyncSession,
    *,
    request: ConversationRequest,
    job_id: str,
    extracted: ExtractedFacts,
    sequence: int,
) -> AuthorityProof:
    proven, sources = await _sources(session, request, job_id, sequence)
    digest = hash_payload(extracted.model_dump())
    if hash_payload(proven.model_dump()) != digest:
        raise _denied()
    source = sources[-1]
    assert source.result_hash is not None
    result_hash = hash_payload(result_payload(request.id, digest, sequence))
    proof = await private_step.authorize(
        session,
        task_id=request.task_id,
        job_id=job_id,
        input_hash=request.context_hash,
        result_hash=result_hash,
        reply_hash=source.result_hash,
        reply_model=source.model,
    )
    snapshot = {
        **proof.snapshot,
        "schema": "private-extraction-authority-v1",
        "candidates_hash": digest,
        "next_call_sequence": sequence,
        "next_node": "respond",
        "extraction_receipt_ids": [row.id for row in sources],
        "extraction_receipts": [_source_metadata(row) for row in sources],
    }
    snapshot.pop("reply_source_receipt_id")
    return AuthorityProof(
        action_type="private_extraction_commit",
        decision="allow",
        reason_codes=proof.reason_codes,
        snapshot=snapshot,
    )


async def stage(
    session: AsyncSession,
    *,
    request_id: str,
    commit_id: str,
    job_id: str,
    extracted: ExtractedFacts,
    sequence: int,
    revision: int,
) -> dict[str, object]:
    digest = hash_payload(extracted.model_dump())
    artifact = ConversationExtraction(
        request_id=request_id,
        step_commit_id=commit_id,
        candidates=extracted.model_dump_json(),
        candidates_hash=digest,
        next_call_sequence=sequence,
    )
    session.add(artifact)
    await session.flush()
    job = await session.get(ProcessingJob, job_id)
    assert job is not None
    job.task_state_revision = revision
    payload = result_payload(request_id, digest, sequence)
    return {
        "schema": "private-extraction-commit-v1",
        "result_hash": hash_payload(payload),
        "request_id": request_id,
        "artifact_id": artifact.id,
        **{key: payload[key] for key in ("candidates_hash", "next_call_sequence", "next_node")},
    }


async def validate(
    session: AsyncSession,
    step: ApplicationStepCommit,
    decision: AuthorityDecision | None,
) -> Continuation:
    """Check authoritative artifacts/receipts; a graph snapshot cannot grant continuation."""
    try:
        output = json.loads(step.output_snapshot or "null")
        authority = json.loads(decision.snapshot) if decision else None
        request = (
            await session.execute(
                select(ConversationRequest).where(
                    ConversationRequest.task_id == step.task_id,
                )
            )
        ).scalar_one_or_none()
        artifact = (
            await session.execute(
                select(ConversationExtraction).where(
                    ConversationExtraction.step_commit_id == step.id,
                )
            )
        ).scalar_one_or_none()
        job = await session.get(ProcessingJob, step.job_id) if step.job_id else None
        task = await session.get(DurableTask, step.task_id, populate_existing=True)
        if (
            not isinstance(output, dict)
            or not isinstance(authority, dict)
            or request is None
            or task is None
            or artifact is None
            or job is None
            or decision is None
            or job.kind != "personal_conversation"
            or job.conversation_request_id != request.id
            or artifact.request_id != request.id
            or step.step_id != "conversation.extract:" + request.id
            or step.id != step_commit_id(request.task_id, step.step_id)
            or step.state_after != "running"
            or step.state_revision is None
            or step.state_revision > task.state_revision
            or decision.actor_agent_id != task.agent_id
            or authority.get("actor_agent_id") != task.agent_id
            or task.owner_user_id != request.owner_user_id
            or task.matter_id != request.inquiry_id
            or step.input_hash != request.context_hash
            or hash_payload(output) != step.snapshot_hash
            or decision.step_commit_id != step.id
            or decision.task_id != step.task_id
            or decision.owner_user_id != request.owner_user_id
            or decision.action_type != "private_extraction_commit"
            or decision.decision != "allow"
            or hash_payload(authority) != decision.snapshot_hash
            or decision.snapshot_hash != step.authority_hash
            or authority.get("schema") != "private-extraction-authority-v1"
            or authority.get("task_id") != request.task_id
            or authority.get("request_id") != request.id
            or authority.get("input_hash") != request.input_hash
            or authority.get("context_hash") != step.input_hash
            or authority.get("result_hash") != step.result_hash
            or authority.get("state_revision") != step.state_revision - 1
            or authority.get("fencing_token") != step.fencing_token
        ):
            raise _denied()
        extracted = ExtractedFacts.model_validate_json(artifact.candidates)
        digest, sequence = hash_payload(extracted.model_dump()), artifact.next_call_sequence
        payload = result_payload(request.id, digest, sequence)
        expected = {
            "schema": "private-extraction-commit-v1",
            "result_hash": hash_payload(payload),
            "request_id": request.id,
            "artifact_id": artifact.id,
            "candidates_hash": digest,
            "next_call_sequence": sequence,
            "next_node": "respond",
        }
        if (
            output != expected
            or digest != artifact.candidates_hash
            or output["result_hash"] != step.result_hash
            or authority.get("candidates_hash") != digest
            or authority.get("next_call_sequence") != sequence
            or authority.get("next_node") != "respond"
            or not isinstance(authority.get("extraction_receipt_ids"), list)
            or await session.scalar(
                select(OutboxEvent.id)
                .where(
                    OutboxEvent.step_commit_id == step.id,
                )
                .limit(1)
            )
            is not None
        ):
            raise _denied()
        proven, sources = await _sources(
            session, request, job.id, sequence, authority["extraction_receipt_ids"]
        )
        if hash_payload(proven.model_dump()) != digest or authority.get("extraction_receipts") != [
            _source_metadata(row) for row in sources
        ]:
            raise _denied()
        return Continuation(extracted, sequence, step.id)
    except (ValueError, TypeError, KeyError) as exc:
        raise _denied() from exc


async def load(session: AsyncSession, request: ConversationRequest) -> Continuation | None:
    identity = step_commit_id(request.task_id, "conversation.extract:" + request.id)
    step = await session.get(ApplicationStepCommit, identity, populate_existing=True)
    artifact = await session.scalar(
        select(ConversationExtraction.id).where(
            ConversationExtraction.request_id == request.id,
        )
    )
    if step is None:
        if artifact is not None:
            raise _denied()
        return None
    decision = await session.scalar(
        select(AuthorityDecision).where(
            AuthorityDecision.step_commit_id == step.id,
        )
    )
    return await validate(session, step, decision)
