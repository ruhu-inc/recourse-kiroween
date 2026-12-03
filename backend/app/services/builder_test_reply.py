"""A private test reply from the agent builder's Test tab (manual test B3).

The firm types a message as a client would, and sees the reply its agent would
prepare under the draft it is editing: written by the model with the same prompt
and firm configuration a real enquiry gets (professional_agent
._generate_scoped_reply), then put through the same release checks
(release_gate via professional_agent.evaluate and the output checks a reviewer's
approval also needs).

Nothing is sent and nothing becomes a message, review or memory. The request
reuses the builder's own budgeted generation pipeline: a BuilderGeneration whose
context carries a "test_reply" block, a durable task under the firm member's
approved per-message limit, a professional_builder job, model admission and
allowance, settled receipts, and one fenced step commit. The result lives only
in that job's outcome, readable by people who can edit the agent.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.budget import ResourceBudgetUnavailable
from app.core.config import get_settings
from app.llm.base import ModelBudgetBusy, ModelProvider
from app.llm.task_provider import TaskModelProvider
from app.models.builder import AgentBuilderDraft, BuilderGeneration
from app.models.durable import ModelCall, ProcessingJob
from app.models.identity import AgentIdentity, User
from app.models.network import AgentMessage
from app.models.professional import AgentConfiguration, LawyerProfile
from app.services import agent_builder as builder
from app.services import model_admission, task_projection, task_service
from app.services import professional_agent as professional
from app.services import professional_service as profiles
from app.services import release_gate as gate
from app.services.content_boundary import validate_boundary
from app.services.durable_step import (
    AuthorityProof,
    BudgetExhaustedError,
    StaleLeaseError,
    StepAuthorityError,
    StepRequest,
    commit_step,
    hash_payload,
)

if TYPE_CHECKING:
    from app.workers.processor import Claim

TEST_KEY = "test_reply"
# The two kinds of message a client can send a firm: one about the firm's
# services, and one about the client's own case.
REQUEST_TYPES = ("service_query", "review_request")
CONFIG_FIELDS = ("services", "intake", "availability", "service_mode", "review_mode", "escalation")


class TestReplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_revision: int = Field(ge=1)
    operation_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.:-]+$")
    question: str = Field(min_length=1, max_length=2000)
    request_type: Literal["service_query", "review_request"] = "service_query"
    max_tokens: int = Field(ge=1000, le=100000)
    max_model_calls: int = Field(ge=1, le=3)
    max_cost_usd_nanos: int = Field(ge=1, le=1000000000)


def is_test(generation: BuilderGeneration) -> bool:
    try:
        context = json.loads(generation.context)
    except (json.JSONDecodeError, TypeError):
        return False
    return isinstance(context, dict) and TEST_KEY in context


def configuration(profile: LawyerProfile, values: dict[str, Any]) -> AgentConfiguration:
    """The configuration this draft would publish, built in memory and never stored."""
    missing = [key for key in CONFIG_FIELDS if not str(values.get(key) or "").strip()]
    if missing:
        raise profiles.PublicationError(
            "Answer the remaining builder questions before testing a reply."
        )
    fields = asdict(builder.config_draft(profile, values))
    fields["allowed_jurisdictions"] = ",".join(fields["allowed_jurisdictions"])
    fields["practice_areas"] = ",".join(fields["practice_areas"])
    return AgentConfiguration(
        profile_id=profile.id, agent_id=profile.agent_id, version=0,
        status=profiles.DRAFT, **fields,
    )


def _message(test: dict[str, Any]) -> AgentMessage:
    """The test question shaped like an incoming enquiry; it is never stored."""
    return AgentMessage(
        message_type=test["request_type"],
        purpose="test reply",
        payload=json.dumps({"question": test["question"], "facts": {}}),
    )


def _first(csv: str | None) -> str | None:
    items = [x.strip() for x in (csv or "").split(",") if x.strip()]
    return items[0] if items else None


def assess(
    config: AgentConfiguration, test: dict[str, Any], reply: str,
) -> tuple[str, str, list[str]]:
    """(decision, mode, check codes) for this reply under the real release checks."""
    inbound = _message(test)
    request_text = professional._request_text(inbound)
    boundary = validate_boundary(
        config, request_type=inbound.message_type, request_text=request_text, draft_text=reply,
    )
    decision = professional.evaluate(
        config, inbound, reply, test.get("jurisdiction"), test.get("category"),
        boundary=boundary,
    )
    # A person approving the draft in review is held to the same content checks.
    content = gate.output_failures(gate.ReleaseContext(
        request_type=inbound.message_type, jurisdiction=test.get("jurisdiction"),
        practice_area=test.get("category"), request_text=request_text, draft_text=reply,
        cited_ids=gate.extract_cited_ids(reply),
        available_ids=professional._available_ids(config),
        confirmed_fees=gate.confirmed_fee_amounts(config),
    ))
    codes: list[str] = []
    if decision.mode in (gate.HUMAN_REQUIRED, gate.PREPARE_ONLY):
        codes.append("mode_review")
    elif decision.decision != gate.RELEASE_AUTOMATIC:
        codes.extend(decision.failed_checks)
    codes.extend(content)
    outcome = {
        gate.RELEASE_AUTOMATIC: "automatic",
        gate.DECLINE: "declined",
    }.get(decision.decision, "review")
    return outcome, decision.mode, list(dict.fromkeys(codes))


def explain(codes: list[str], request_type: str) -> list[str]:
    """Plain words for each check, without internal codes."""
    kind = "questions about your services" if request_type == "service_query" else (
        "questions about a client's own case")
    words: list[str] = []
    generic = False
    for code in codes:
        if code.startswith("escalation:"):
            word = code.split(":", 2)[2] if code.count(":") >= 2 else ""
            words.append(
                f"It mentions “{word}”, one of your review words." if word and word != "always"
                else "Your settings send every message like this to a lawyer.")
            continue
        sentence = _PLAIN.get(code)
        if sentence is None:
            generic = True
        else:
            words.append(sentence.format(kind=kind) if code == "mode_review" else sentence)
    if generic and not words:
        words.append("A platform check sends it to a lawyer's review first.")
    return list(dict.fromkeys(words))


_PLAIN: dict[str, str] = {
    "mode_review": "Your settings send {kind} to a lawyer's review before anything is sent.",
    "prohibited": "Your settings don't allow your agent to answer this kind of message.",
    "activation_flag": (
        "Automatic replies aren't switched on for the platform yet, so a lawyer reviews it first."),
    "scope_jurisdiction": "It comes from outside the places your agent covers.",
    "scope_jurisdiction_unknown": "It doesn't say where the person is.",
    "scope_practice_area": "It's outside the areas of law your agent covers.",
    "scope_practice_area_unknown": "It doesn't say which area of law it's about.",
    "request_boundary": (
        "The message may need a lawyer's judgment, not only information about your services."),
    "output_boundary": "The reply may go beyond information about your services.",
    "owner_policy_missing": (
        "Answering case-specific questions automatically needs a confirmed workflow."),
    "output_unconfirmed_fee": (
        "The reply states a fee that isn't one of the fees you confirmed. It can't be sent "
        "until the amount is corrected or removed."),
    "output_forbidden_promise": (
        "The reply promises to act for the person or promises an outcome. It can't be sent "
        "as written."),
    "output_unresolved_citation": "The reply refers to a source your agent wasn't given.",
    "output_empty": "Your agent didn't write a reply.",
}


async def _personal_agent(session: AsyncSession, user_id: str) -> AgentIdentity:
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())
    await session.execute(
        insert(AgentIdentity)
        .values(agent_type="personal", owner_user_id=user_id, display_name="Personal agent")
        .on_conflict_do_nothing(
            index_elements=[AgentIdentity.owner_user_id],
            index_where=text("agent_type = 'personal' AND owner_user_id IS NOT NULL"),
        )
    )
    return (
        await session.execute(
            select(AgentIdentity).where(
                AgentIdentity.owner_user_id == user_id,
                AgentIdentity.agent_type == "personal",
            )
        )
    ).scalar_one()


async def enqueue(
    session: AsyncSession, *, profile_id: str, user_id: str, command: TestReplyRequest,
) -> tuple[BuilderGeneration, ProcessingJob]:
    from app.services.builder_work import active_job, snapshot

    # Only people who can edit the agent may test it (publish alone is not enough).
    profile = await builder.access(session, profile_id, user_id)
    draft = await builder.load(session, profile_id, user_id)
    request_hash = builder.digest(
        {"actor": user_id, "kind": TEST_KEY, "command": command.model_dump()}
    )
    existing = (
        await session.execute(
            select(BuilderGeneration).where(
                BuilderGeneration.draft_id == draft.id,
                BuilderGeneration.operation_id == command.operation_id,
            )
        )
    ).scalar_one_or_none()
    if existing:
        if request_hash != existing.request_hash:
            raise profiles.PublicationError("test reply operation reused with changed content")
        job = (
            await session.execute(
                select(ProcessingJob).where(ProcessingJob.builder_generation_id == existing.id)
            )
        ).scalar_one()
        await session.commit()
        return existing, job
    if draft.revision != command.expected_revision:
        raise profiles.PublicationError(
            "Your draft changed since you opened it. Reload it and try again.")
    if await active_job(session, draft.id):
        raise profiles.PublicationError(
            "The builder is still working on a request. Wait for it or cancel it first.")
    configuration(profile, json.loads(draft.values))
    agent = await _personal_agent(session, user_id)
    task = await task_service.create(
        session,
        owner_user_id=user_id,
        agent_id=agent.id,
        matter_id=None,
        goal="Write a private test reply for the agent builder; nothing is sent",
        max_messages=0,
        max_tokens=command.max_tokens,
        max_model_calls=command.max_model_calls,
        max_cost_usd_nanos=command.max_cost_usd_nanos,
        expires_at=await task_service.database_time(session) + timedelta(minutes=15),
    )
    context = {
        **await snapshot(session, draft),
        TEST_KEY: {
            "question": command.question,
            "request_type": command.request_type,
            # Tested as an enquiry inside the agent's own scope.
            "jurisdiction": _first(profile.jurisdictions),
            "category": _first(profile.practice_areas),
        },
    }
    request = BuilderGeneration(
        draft_id=draft.id,
        actor_user_id=user_id,
        task_id=task.id,
        operation_id=command.operation_id,
        draft_revision=draft.revision,
        narrative=command.question,
        context=builder.canonical(context),
        context_hash=builder.digest(context),
        request_hash=request_hash,
        max_tokens=command.max_tokens,
        max_model_calls=command.max_model_calls,
        max_cost_usd_nanos=command.max_cost_usd_nanos,
    )
    session.add(request)
    await session.flush()
    job = ProcessingJob(kind="professional_builder", builder_generation_id=request.id)
    session.add(job)
    await session.commit()
    return request, job


async def process(
    session: AsyncSession, provider: ModelProvider, claim: Claim,
) -> dict[str, str | None]:
    from app.services.worker_failure import record
    from app.workers import processor

    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    request = await session.get(BuilderGeneration, job.builder_generation_id) if job else None
    if (
        request is None
        or job is None
        or job.task_fencing_token is None
        or job.task_state_revision is None
    ):
        raise processor.StaleJobLeaseError("test reply job has no proven task binding")
    task_id, request_id = request.task_id, request.id
    input_hash = request.context_hash
    token, revision = job.task_fencing_token, job.task_state_revision
    try:
        # Runs builder_work.require_authority: current edit access, unchanged
        # draft and the approved limits.
        await task_service.validate_task(session, task_id, permissions=True)
        context = json.loads(request.context)
        test = context[TEST_KEY]
        profile = await session.get(LawyerProfile, context["profile"]["id"])
        if profile is None:
            raise task_service.TaskPermissionError("the agent's profile no longer exists")
        config = configuration(profile, context["values"])
        question = professional._request_text(_message(test))
        await session.rollback()
        execution = TaskModelProvider(
            provider,
            sessions=async_sessionmaker(session.bind, expire_on_commit=False),
            task_id=task_id,
            job_id=claim.job_id,
            lease_token=claim.lease_token,
            private_builder=True,
        )
        result = await professional._generate_scoped_reply(execution, config, question)
        reply = result.text
        decision, mode, codes = assess(config, test, reply)
        payload = {
            "generation_id": request_id, "reply": reply, "decision": decision,
            "mode": mode, "checks": codes,
        }
        result_hash = hash_payload(payload)
        await session.rollback()

        async def authorize() -> AuthorityProof:
            chain = await task_service.validate_task(session, task_id, lock=True, permissions=True)
            task = chain[-1]
            receipts = list(
                (
                    await session.execute(
                        select(ModelCall).where(
                            ModelCall.task_id == task_id,
                            ModelCall.job_id == claim.job_id,
                        )
                    )
                ).scalars()
            )
            receipts = [r for r in receipts if r.state != "no_execution"]
            if not receipts or any(
                r.state != "settled" or r.finish_reason != "stop" or r.allowance_status != "bound"
                for r in receipts
            ):
                raise task_service.TaskPermissionError("test reply usage needs reconciliation")
            for receipt in receipts:
                await model_admission.validate(session, receipt)
            if receipts[-1].result_text != reply:
                raise task_service.TaskPermissionError("test reply is not an accounted result")
            return AuthorityProof(
                "private_builder_commit",
                "allow",
                ("owner_request", "test_reply_only"),
                {
                    "task_id": task_id,
                    "owner_user_id": task.owner_user_id,
                    "actor_agent_id": task.agent_id,
                    "context_hash": input_hash,
                    "result_hash": result_hash,
                    "state_revision": task.state_revision,
                    "fencing_token": task.lease_fencing_token,
                    "generation_id": request_id,
                    "model_receipts": [r.id for r in receipts],
                    "checked_at": (await task_service.database_time(session)).isoformat(),
                },
            )

        async def apply() -> dict[str, object]:
            # The reply is kept only as this private job's outcome: no message,
            # review, draft change or memory is written.
            outcome: dict[str, str | None] = {
                "outcome": TEST_KEY,
                "generation_id": request_id,
                "reply": reply,
                "decision": decision,
                "mode": mode,
                "checks": json.dumps(codes),
            }
            await processor.stage_completion(
                session, claim, state="done", outcome=outcome, error=None
            )
            return {
                "schema": "private-builder-test-reply-v1",
                "result_hash": result_hash,
                "outcome": {"outcome": TEST_KEY, "generation_id": request_id},
            }

        committed = await commit_step(
            session,
            StepRequest(
                task_id=task_id,
                step_id="builder.propose:" + request_id,
                fencing_token=token,
                expected_state_revision=revision,
                input_hash=input_hash,
                next_state="succeeded",
                job_id=claim.job_id,
                job_lease_token=claim.lease_token,
                result_hash=result_hash,
            ),
            authorize=authorize,
            apply=apply,
        )
        await task_projection.recover_job(session, claim.job_id)
        assert committed.snapshot is not None
        return dict(committed.snapshot["outcome"])
    except task_service.TaskLimitError as exc:
        return await record(session, claim, reason=exc.reason)
    except profiles.PublicationError as exc:
        return await record(session, claim, reason=str(exc))
    except (ResourceBudgetUnavailable, task_service.TaskPermissionError, StepAuthorityError) as exc:
        if isinstance(exc, ModelBudgetBusy) and exc.retryable:
            raise
        return await record(session, claim, reason=str(exc))
    except (task_service.TaskStateError, StaleLeaseError, BudgetExhaustedError) as exc:
        await session.rollback()
        raise processor.StaleJobLeaseError(str(exc)) from exc


async def status(
    session: AsyncSession, *, profile_id: str, generation_id: str, user_id: str,
) -> dict[str, Any]:
    """The test reply and its checks, for people who can currently edit the agent."""
    from app.models.durable import DurableTask

    await builder.access(session, profile_id, user_id)
    generation = await session.get(BuilderGeneration, generation_id)
    draft = await session.get(AgentBuilderDraft, generation.draft_id) if generation else None
    if generation is None or draft is None or draft.profile_id != profile_id or not is_test(
        generation
    ):
        raise profiles.OwnershipError("test reply not found")
    job = (
        await session.execute(
            select(ProcessingJob).where(ProcessingJob.builder_generation_id == generation.id)
        )
    ).scalar_one()
    task = await session.get(DurableTask, generation.task_id)
    test = json.loads(generation.context)[TEST_KEY]
    body: dict[str, Any] = {
        "generation_id": generation.id,
        "job_id": job.id,
        "state": job.state,
        "task_state": task.state if task else "missing",
        "question": test["question"],
        "request_type": test["request_type"],
        "reason": _failure_words(job.error) if job.state == "failed" else None,
        "result": None,
    }
    outcome = json.loads(job.outcome) if job.outcome else {}
    if job.state == "done" and outcome.get("outcome") == TEST_KEY:
        codes = json.loads(outcome.get("checks") or "[]")
        body["result"] = {
            "reply": outcome.get("reply") or "",
            "decision": outcome.get("decision"),
            "checks": explain(codes, test["request_type"]),
            "autonomous_release_enabled": get_settings().autonomous_release_enabled,
        }
    await session.commit()
    return body


def _failure_words(error: str | None) -> str:
    text_ = (error or "").lower()
    if "context or confirmed budget changed" in text_:
        return "Your draft changed while the test reply was being written. Try again."
    if "limit" in text_ or "budget" in text_ or "allowance" in text_ or "exhausted" in text_:
        return ("The test reply couldn't be written within your limit or today's allowance. "
                "Raise the limit or try again later.")
    if "permission" in text_:
        return "You no longer have permission to edit this agent."
    return "The test reply couldn't be written. Try again in a moment."
