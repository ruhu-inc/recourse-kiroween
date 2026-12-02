"""Research plans: start, status, recheck, resume and run authority.

Services flush(); callers commit (a start/recheck commits because it stages a job
the API then dispatches). A research RUN is a private conversation request + task
+ job, so it reuses the existing durable worker, lease fencing and fenced model
accounting. The plan row is the durable state that survives between runs.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.conversation import ConversationRequest
from app.models.durable import DurableTask, ProcessingJob
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Fact
from app.models.research import (
    LegalAssessmentRevision,
    ResearchIssue,
    ResearchPlan,
    ResearchRequestedItem,
)
from app.research import inputs, reply
from app.research.retrieval import (
    coverage_fingerprint,
    fingerprint_changed,
    jurisdiction_catalogue,
    match_jurisdiction,
)
from app.services import inquiry_service, task_service

ACTIVE_JOB_STATES = ("queued", "running", "paused")


class ResearchConflict(RuntimeError):
    """The request id was reused with different input, or a run is already active."""


def _hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def request_hash(
    *, question: str, as_of: date | None, as_of_omitted: bool, current_law: bool,
    review_scope_id: str | None, explanation_language: str | None,
) -> str:
    return _hash({"q": question, "as_of": as_of, "omitted": as_of_omitted,
                  "current": current_law, "scope": review_scope_id,
                  "lang": explanation_language})


def run_context_hash(plan: ResearchPlan) -> str:
    """Binds a run to the plan inputs it was accepted with."""
    return _hash({
        "plan": plan.id, "run": plan.run_number, "question": _hash(plan.question),
        "facts": plan.fact_refs, "jurisdiction": plan.jurisdiction,
        "as_of": plan.as_of, "as_of_omitted": plan.as_of_omitted,
        "readings": plan.reading_version_ids, "contract_set": plan.contract_set_version_id,
    })


async def plan_for_request(session: AsyncSession, request_id: str) -> ResearchPlan | None:
    return (await session.execute(select(ResearchPlan).where(
        ResearchPlan.run_request_id == request_id,
    ).execution_options(populate_existing=True))).scalar_one_or_none()


async def load_plan(
    session: AsyncSession, *, plan_id: str, matter_id: str, owner_user_id: str,
    lock: bool = False,
) -> ResearchPlan:
    """Owner-scoped load. Not-found and not-yours are the same error."""
    stmt = select(ResearchPlan).where(
        ResearchPlan.id == plan_id, ResearchPlan.matter_id == matter_id,
        ResearchPlan.owner_user_id == owner_user_id)
    if lock:
        stmt = stmt.with_for_update()
    plan = (await session.execute(
        stmt.execution_options(populate_existing=True))).scalar_one_or_none()
    if plan is None:
        raise inquiry_service.OwnershipError("research plan not accessible")
    return plan


async def plan_issues(session: AsyncSession, plan_id: str) -> list[ResearchIssue]:
    rows = (await session.execute(select(ResearchIssue).where(
        ResearchIssue.plan_id == plan_id, ResearchIssue.state != "superseded",
    ).order_by(ResearchIssue.key).execution_options(populate_existing=True))).scalars()
    return list(rows)


async def plan_requested_items(
    session: AsyncSession, plan_id: str,
) -> list[ResearchRequestedItem]:
    rows = (await session.execute(select(ResearchRequestedItem).where(
        ResearchRequestedItem.plan_id == plan_id,
    ).order_by(ResearchRequestedItem.key).execution_options(populate_existing=True))).scalars()
    return list(rows)


async def require_authority(
    session: AsyncSession, task: DurableTask, request: ConversationRequest, plan: ResearchPlan,
) -> None:
    """Current authority for one research run (called from private-task validation)."""
    if (request.owner_user_id != task.owner_user_id or request.inquiry_id != task.matter_id
            or task.parent_task_id is not None or task.recipient_agent_id is not None
            or task.max_messages != 0 or task.max_hop_depth != 0
            or task.max_tokens > request.max_tokens
            or task.max_cost_usd_nanos > request.max_cost_usd_nanos
            or plan.owner_user_id != task.owner_user_id or plan.matter_id != task.matter_id
            or plan.run_request_id != request.id):
        raise task_service.TaskPermissionError("no current research authority")
    if request.max_model_calls is not None and (
        task.max_model_calls is None or task.max_model_calls > request.max_model_calls
    ):
        raise task_service.TaskPermissionError("research model-call allowance exceeds its request")
    if run_context_hash(plan) != request.context_hash:
        raise task_service.TaskPermissionError("research inputs changed; start a new run")
    for ref in plan.fact_refs:
        fact = await session.get(Fact, ref["fact_id"], populate_existing=True)
        if (fact is None or fact.inquiry_id != plan.matter_id
                or fact.confirmation_state != inputs.CONFIRMED or fact.version != ref["revision"]):
            raise task_service.TaskPermissionError("Facts changed; start a new research run")


async def _ensure_agent(session: AsyncSession, owner_user_id: str) -> AgentIdentity:
    await session.execute(select(User.id).where(User.id == owner_user_id).with_for_update())
    await session.execute(insert(AgentIdentity).values(
        agent_type="personal", owner_user_id=owner_user_id, display_name="Personal agent",
    ).on_conflict_do_nothing(index_elements=[AgentIdentity.owner_user_id], index_where=text(
        "agent_type = 'personal' AND owner_user_id IS NOT NULL")))
    return (await session.execute(select(AgentIdentity).where(
        AgentIdentity.owner_user_id == owner_user_id,
        AgentIdentity.agent_type == "personal"))).scalar_one()


async def _active_conversation_job(session: AsyncSession, matter_id: str) -> bool:
    row = (await session.execute(select(ProcessingJob.id).join(
        ConversationRequest, ConversationRequest.id == ProcessingJob.conversation_request_id,
    ).where(ConversationRequest.inquiry_id == matter_id,
            ProcessingJob.state.in_(ACTIVE_JOB_STATES)).limit(1))).first()
    return row is not None


async def new_run(
    session: AsyncSession, plan: ResearchPlan, *, reason: str,
) -> tuple[ConversationRequest, ProcessingJob]:
    """Stage the task, request and job for the plan's next run (flush only)."""
    if await _active_conversation_job(session, plan.matter_id):
        raise ResearchConflict("Wait for the pending response before starting research")
    agent = await _ensure_agent(session, plan.owner_user_id)
    task = await task_service.create(
        session, owner_user_id=plan.owner_user_id, agent_id=agent.id, matter_id=plan.matter_id,
        goal="Run sourced legal research for the user's question", max_messages=0)
    plan.run_number += 1
    if reason != "resume":
        # Support calls and repair rounds are limits per attempt. A run resumed after
        # a wait continues the same attempt and keeps its counts (research-quality
        # R4.6, R6.4); a start or a recheck is a new bounded attempt.
        plan.support_calls_used = 0
        plan.repair_rounds_used = 0
    if plan.run_number == 1:
        turn = await inquiry_service.add_turn(
            session, inquiry_id=plan.matter_id, owner_user_id=plan.owner_user_id,
            role="user", text=plan.question, kind="research_question", commit=False)
    else:
        turn = await inquiry_service.add_turn(
            session, inquiry_id=plan.matter_id, owner_user_id=plan.owner_user_id,
            role="event", kind="research_run", text="",
            data={"plan_id": plan.id, "run": plan.run_number, "reason": reason}, commit=False)
    request = ConversationRequest(
        inquiry_id=plan.matter_id, owner_user_id=plan.owner_user_id, task_id=task.id,
        user_turn_id=turn.id, client_request_id=f"research:{plan.id}:{plan.run_number}",
        input_hash=_hash(plan.question), context_hash="", max_tokens=task.max_tokens,
        max_cost_usd_nanos=task.max_cost_usd_nanos, max_model_calls=task.max_model_calls)
    session.add(request)
    await session.flush()
    plan.run_request_id = request.id
    plan.task_id = task.id
    plan.state = "queued"
    plan.stage = "recheck" if reason == "recheck" else "plan" if not plan.planned else "resume"
    plan.wait_until = None
    plan.wait_code = None
    plan.revision += 1
    request.context_hash = run_context_hash(plan)
    job = ProcessingJob(kind="personal_conversation", conversation_request_id=request.id)
    session.add(job)
    await session.flush()
    return request, job


@dataclass
class StartResult:
    plan: ResearchPlan
    created: bool
    job: ProcessingJob | None


async def active_job(session: AsyncSession, plan: ResearchPlan) -> ProcessingJob | None:
    if plan.run_request_id is None:
        return None
    return (await session.execute(select(ProcessingJob).where(
        ProcessingJob.conversation_request_id == plan.run_request_id,
    ).execution_options(populate_existing=True))).scalar_one_or_none()


async def _record_reply(
    session: AsyncSession, plan: ResearchPlan, payload: dict[str, Any],
) -> None:
    plan.last_reply = payload
    await inquiry_service.add_turn(
        session, inquiry_id=plan.matter_id, owner_user_id=plan.owner_user_id, role="agent",
        kind="legal_assessment", text=payload["message"], data=payload, commit=False)


async def start(
    session: AsyncSession, *, matter_id: str, owner_user_id: str, client_request_id: str,
    question: str, as_of: date | None = None, as_of_omitted: bool = False,
    current_law: bool = False, review_scope_id: str | None = None,
    explanation_language: str | None = None,
) -> StartResult:
    """Idempotent start. Missing material jurisdiction/date ends in `ask_user`
    BEFORE any search or model call. Commits."""
    matter = await inquiry_service._load_owned(session, matter_id, owner_user_id, lock=True)
    digest = request_hash(
        question=question, as_of=as_of, as_of_omitted=as_of_omitted, current_law=current_law,
        review_scope_id=review_scope_id, explanation_language=explanation_language)
    existing = (await session.execute(select(ResearchPlan).where(
        ResearchPlan.owner_user_id == owner_user_id, ResearchPlan.matter_id == matter_id,
        ResearchPlan.client_request_id == client_request_id,
    ).execution_options(populate_existing=True))).scalar_one_or_none()
    if existing is not None:
        if existing.request_hash != digest:
            raise ResearchConflict("request ID is already bound to a different research request")
        job = await active_job(session, existing)
        await session.commit()
        return StartResult(existing, False, job)
    now = await task_service.database_time(session)
    resolved = await inputs.resolve(
        session, owner_user_id=owner_user_id, matter=matter, review_scope_id=review_scope_id,
        as_of=as_of, as_of_omitted=as_of_omitted, current_law=current_law, today=now.date())
    s = get_settings()
    plan = ResearchPlan(
        owner_user_id=owner_user_id, matter_id=matter_id, client_request_id=client_request_id,
        request_hash=digest, question=question, review_scope_id=resolved.review_scope_id,
        reading_version_ids=resolved.reading_version_ids,
        contract_set_version_id=resolved.contract_set_version_id,
        jurisdiction=resolved.jurisdiction, as_of=resolved.as_of,
        as_of_omitted=resolved.as_of_omitted,
        explanation_language=(explanation_language or matter.conversation_language or "en"),
        fact_refs=resolved.fact_refs,
        budget={"max_queries": s.research_max_queries,
                "max_retrieved_bytes": s.research_max_retrieved_bytes,
                "max_expansions": s.research_max_expansions,
                "max_reformulations": s.research_max_reformulations,
                "max_units": s.research_retrieve_max_units,
                "max_evidence_bytes": s.research_retrieve_max_bytes,
                "deadline_seconds": s.research_deadline_seconds},
        usage={"queries": 0, "retrieved_bytes": 0, "expansions": 0, "reformulations": 0},
        deadline_at=now + timedelta(seconds=s.research_deadline_seconds))
    session.add(plan)
    await session.flush()
    if resolved.missing:
        plan.state = "ask_user"
        plan.outcome = "ask_user"
        plan.pending_inputs = list(resolved.missing)
        await _record_reply(session, plan, reply.build_reply(
            "ask_user", plan=plan, issues=[], reasons=list(resolved.missing)))
        await session.commit()
        return StartResult(plan, True, None)
    try:
        _, job = await new_run(session, plan, reason="start")
    except ResearchConflict:
        await session.rollback()
        raise
    await session.commit()
    return StartResult(plan, True, job)


async def recheck(
    session: AsyncSession, *, plan: ResearchPlan, force: bool = False,
) -> StartResult:
    """Matter reopened / operator trigger: re-resolve inputs for an ask_user plan, or
    re-run an evidence-gap/stale plan. The run itself compares current coverage with
    the fingerprint stored on the plan and short-circuits when nothing changed.
    Commits. A plan with an active run, or a finished non-gap answer, is untouched."""
    plan = await load_plan(session, plan_id=plan.id, matter_id=plan.matter_id,
                           owner_user_id=plan.owner_user_id, lock=True)
    job = await active_job(session, plan)
    if job is not None and job.state in ACTIVE_JOB_STATES:
        await session.commit()
        return StartResult(plan, False, job)
    if plan.state == "ask_user":
        matter = await inquiry_service._load_owned(
            session, plan.matter_id, plan.owner_user_id, lock=True)
        now = await task_service.database_time(session)
        resolved = await inputs.resolve(
            session, owner_user_id=plan.owner_user_id, matter=matter,
            review_scope_id=plan.review_scope_id, as_of=plan.as_of,
            as_of_omitted=plan.as_of_omitted, current_law=False, today=now.date())
        if resolved.missing:
            plan.pending_inputs = list(resolved.missing)
            await session.commit()
            return StartResult(plan, False, None)
        plan.jurisdiction = resolved.jurisdiction
        plan.as_of = resolved.as_of
        plan.as_of_omitted = resolved.as_of_omitted
        plan.fact_refs = resolved.fact_refs
        plan.reading_version_ids = resolved.reading_version_ids
        plan.pending_inputs = []
        _, job = await new_run(session, plan, reason="start")
        await session.commit()
        return StartResult(plan, True, job)
    eligible = plan.state in ("stale", "blocked") or force or (
        plan.state == "completed" and plan.gap_recheck and plan.outcome == "evidence_gap")
    if not eligible:
        await session.commit()
        return StartResult(plan, False, None)
    if plan.state == "stale":
        # Inputs changed: bind to the CURRENT confirmed facts and matter jurisdiction.
        matter = await inquiry_service._load_owned(
            session, plan.matter_id, plan.owner_user_id, lock=True)
        now = await task_service.database_time(session)
        resolved = await inputs.resolve(
            session, owner_user_id=plan.owner_user_id, matter=matter,
            review_scope_id=plan.review_scope_id, as_of=plan.as_of,
            as_of_omitted=plan.as_of_omitted, current_law=False, today=now.date())
        if resolved.missing:
            plan.state = "ask_user"
            plan.outcome = "ask_user"
            plan.pending_inputs = list(resolved.missing)
            await session.commit()
            return StartResult(plan, False, None)
        plan.jurisdiction = resolved.jurisdiction
        plan.fact_refs = resolved.fact_refs
        plan.reading_version_ids = resolved.reading_version_ids
        plan.planned = False
        await session.execute(update(ResearchIssue).where(
            ResearchIssue.plan_id == plan.id).values(state="superseded"))
        # The requested items belong to the plan being replaced: their issues are
        # superseded, and the new plan lists the items again (research-quality R1.1).
        await session.execute(delete(ResearchRequestedItem).where(
            ResearchRequestedItem.plan_id == plan.id))
    _, job = await new_run(session, plan, reason="recheck")
    await session.commit()
    return StartResult(plan, True, job)


async def resume_due(session: AsyncSession, *, now: datetime, limit: int = 50) -> list[str]:
    """Create the next run for every plan whose durable wait has expired. Commits.
    Called by the reconcile endpoint; nothing spins in between."""
    ids = list((await session.execute(select(ResearchPlan.id).where(
        ResearchPlan.state == "waiting", ResearchPlan.wait_until <= now,
    ).order_by(ResearchPlan.wait_until).limit(limit))).scalars())
    await session.commit()
    created: list[str] = []
    for plan_id in ids:
        plan = (await session.execute(select(ResearchPlan).where(
            ResearchPlan.id == plan_id, ResearchPlan.state == "waiting",
        ).with_for_update(skip_locked=True).execution_options(
            populate_existing=True))).scalar_one_or_none()
        if plan is None:
            await session.rollback()
            continue
        try:
            _, job = await new_run(session, plan, reason="resume")
        except (ResearchConflict, task_service.TaskStateError):
            await session.rollback()
            continue
        await session.commit()
        created.append(job.id)
    return created


async def recheck_gap_plans(
    session: AsyncSession, client: Any, *, limit: int = 50,
) -> list[str]:
    """Gradual publication: one /coverage call, then re-run only the evidence-gap
    plans whose jurisdiction coverage changed since they ended. Commits."""
    plans: list[tuple[str, str | None, dict[str, Any] | None]] = [
        (r[0], r[1], r[2]) for r in (await session.execute(select(
            ResearchPlan.id, ResearchPlan.jurisdiction, ResearchPlan.coverage_fingerprint,
        ).where(
            ResearchPlan.state == "completed", ResearchPlan.gap_recheck.is_(True),
            ResearchPlan.outcome == "evidence_gap",
        ).order_by(ResearchPlan.updated_at).limit(limit))).all()]
    await session.commit()
    if not plans:
        return []
    cov = await client.coverage()
    catalogue = (await jurisdiction_catalogue(client)
                 if any(j and match_jurisdiction(j, cov.jurisdictions or {}) is None
                        for _, j, _ in plans) else [])
    created: list[str] = []
    for plan_id, jurisdiction, old in plans:
        if jurisdiction is None:
            continue
        _, fingerprint = coverage_fingerprint(cov, jurisdiction, catalogue)
        if not fingerprint_changed(old, fingerprint):
            continue
        plan = (await session.execute(select(ResearchPlan).where(
            ResearchPlan.id == plan_id, ResearchPlan.state == "completed",
        ).with_for_update(skip_locked=True).execution_options(
            populate_existing=True))).scalar_one_or_none()
        if plan is None:
            await session.rollback()
            continue
        try:
            _, job = await new_run(session, plan, reason="recheck")
        except (ResearchConflict, task_service.TaskStateError):
            await session.rollback()
            continue
        await session.commit()
        created.append(job.id)
    return created


# ------------------------------------------------------------------------ views


async def latest_assessment(
    session: AsyncSession, plan_id: str,
) -> LegalAssessmentRevision | None:
    return (await session.execute(select(LegalAssessmentRevision).where(
        LegalAssessmentRevision.plan_id == plan_id,
    ).order_by(LegalAssessmentRevision.run_number.desc()).limit(1)
        .execution_options(populate_existing=True))).scalar_one_or_none()


async def plan_view(session: AsyncSession, plan: ResearchPlan) -> dict[str, Any]:
    """Status without the question, queries or evidence text."""
    issues = await plan_issues(session, plan.id)
    job = await active_job(session, plan)
    latest = await latest_assessment(session, plan.id)
    return {
        "id": plan.id, "matter_id": plan.matter_id, "state": plan.state, "stage": plan.stage,
        "outcome": plan.outcome, "outcome_reason": plan.outcome_reason,
        "pending_inputs": list(plan.pending_inputs or []),
        "jurisdiction": plan.jurisdiction,
        "as_of": plan.as_of.isoformat() if plan.as_of else None,
        "as_of_omitted": plan.as_of_omitted, "run_number": plan.run_number,
        "wait_until": plan.wait_until.isoformat() if plan.wait_until else None,
        "wait_code": plan.wait_code, "budget": plan.budget, "usage": plan.usage,
        "deadline_at": plan.deadline_at.isoformat() if plan.deadline_at else None,
        "gap_recheck": plan.gap_recheck,
        "issues": [{"id": i.key, "state": i.state, "completion_reason": i.completion_reason,
                    "queries_used": i.queries_used, "reformulations_used": i.reformulations_used,
                    "rejected_phrasings": len(i.rejected_codes or [])} for i in issues],
        "run": ({"request_id": plan.run_request_id, "task_id": plan.task_id,
                 "job_id": job.id, "job_state": job.state} if job is not None else None),
        "assessment_id": latest.id if latest is not None else None,
        "reply": plan.last_reply,
    }


def assessment_view(row: LegalAssessmentRevision, *, full: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": row.id, "plan_id": row.plan_id, "matter_id": row.matter_id,
        "assessment_id": row.payload.get("assessment_id"), "revision": row.revision,
        "run_number": row.run_number, "outcome": row.outcome, "state": row.state,
        "content_hash": row.content_hash,
        "released_at": row.released_at.isoformat() if row.released_at else None,
        "last_checked_at": row.last_checked_at.isoformat() if row.last_checked_at else None,
        "stale": row.stale_report, "reply": row.reply,
    }
    if full:
        # Held outcomes keep their conclusions for the reviewer, not the user.
        released = row.outcome in ("answer", "answer_partial")
        out["assessment"] = row.payload if released else {
            k: v for k, v in row.payload.items()
            if k in ("schema_version", "assessment_id", "revision", "matter_id", "outcome",
                     "issues", "coverage", "unanswered_issues", "limits", "jurisdiction",
                     "assessment_date", "freshness", "facts")}
        out["bindings"] = row.bindings
        out["validation"] = {k: v for k, v in row.validation.items() if k != "violations"}
        out["validation"]["violation_codes"] = sorted(
            {v["code"] for v in row.validation.get("violations", [])})
    return out
