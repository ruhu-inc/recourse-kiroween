"""One durable research RUN: plan -> coverage -> retrieve -> currentness -> assess.

A run executes inside the existing private worker job (lease-fenced, bounded by the
worker step budget). Every stage persists before the next starts and each
intermediate commit is fenced on the job lease, so a replaced worker cannot write.
A retryable dependency failure persists the wait on the plan and ENDS the run; the
reconcile sweep creates the next run when the wait expires. Nothing sleeps.

The final step commits through the guarded application-step ledger together with
the user-visible typed reply and the job completion.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.budget import ResourceBudgetUnavailable
from app.core.config import Settings, get_settings
from app.legal.assessment import ValidationResult, validate_and_recompute
from app.legal.assessment.evidence import SupportVerdict
from app.legal.assessment.hashing import canonical_hash
from app.llm.base import ModelBudgetBusy, ModelProvider
from app.llm.task_provider import TaskModelProvider
from app.models.conversation import ConversationRequest
from app.models.durable import ModelCall, ProcessingJob
from app.models.inquiry import Fact, Inquiry
from app.models.research import (
    LegalAssessmentRevision,
    ResearchDocumentCoverage,
    ResearchIssue,
    ResearchPlan,
    ResearchQueryRecord,
    ResearchRequestedItem,
    ResearchRunMetrics,
)
from app.research import (
    adapter,
    assessing,
    document_reading,
    held_review,
    inputs,
    ledger,
    metering,
    planning,
    repair,
    reply,
    retrieval,
    service,
    specifics,
    stored_calls,
    support,
)
from app.research import coverage as coverage_mod
from app.research.retrieval import AccessBlocked, WaitRequired
from app.services import inquiry_service, model_admission, model_budget, task_service
from app.services.durable_step import (
    AuthorityProof,
    BudgetExhaustedError,
    StaleLeaseError,
    StepAuthorityError,
    StepRequest,
    commit_step,
    hash_payload,
    step_commit_id,
)

if TYPE_CHECKING:
    from app.workers.processor import Claim

RESULT_SCHEMA = "research-run-commit-v1"


async def _fence(session: AsyncSession, claim: Claim) -> None:
    """Commit the staged stage only while this worker still holds the job lease."""
    from app.workers import processor

    row = (await session.execute(text(
        "SELECT id FROM processing_jobs WHERE id = :id AND lease_token = :tok "
        "AND state = 'running' AND lease_expires_at > clock_timestamp() FOR UPDATE"),
        {"id": claim.job_id, "tok": claim.lease_token})).first()
    if row is None:
        await session.rollback()
        raise processor.StaleJobLeaseError(f"lease {claim.lease_token} superseded")
    await session.commit()


async def _load_plan(session: AsyncSession, plan_id: str) -> ResearchPlan:
    return (await session.execute(select(ResearchPlan).where(
        ResearchPlan.id == plan_id).execution_options(populate_existing=True))).scalar_one()


class _Final:
    """What the final guarded step records."""

    def __init__(
        self, *, release_outcome: str, state: str, reply_payload: dict[str, Any],
        assessment_row_id: str | None = None, outcome_reason: str | None = None,
        wait_until: datetime | None = None, wait_code: str | None = None,
        gap_recheck: bool = False, fingerprint: dict[str, Any] | None = None,
        quiet: bool = False, metrics: dict[str, Any] | None = None,
    ) -> None:
        self.release_outcome = release_outcome
        self.state = state
        self.reply_payload = reply_payload
        self.assessment_row_id = assessment_row_id
        self.outcome_reason = outcome_reason
        self.wait_until = wait_until
        self.wait_code = wait_code
        self.gap_recheck = gap_recheck
        self.fingerprint = fingerprint
        self.quiet = quiet
        self.metrics = metrics


async def run(
    session: AsyncSession, provider: ModelProvider, claim: Claim,
) -> dict[str, str | None]:
    """Run the plan bound to this claimed job. Called from conversation_work."""
    from app.workers import processor

    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    request = (await session.get(ConversationRequest, job.conversation_request_id)
               if job and job.conversation_request_id else None)
    plan = await service.plan_for_request(session, request.id) if request else None
    if job is None or request is None or plan is None:
        raise processor.StaleJobLeaseError("research run is not accessible")
    task_id, request_id, plan_id = request.task_id, request.id, plan.id
    task_token, task_revision = job.task_fencing_token, job.task_state_revision
    if task_token is None or task_revision is None:
        raise processor.StaleJobLeaseError("private worker has no proven task lease")
    try:
        await task_service.validate_task(session, task_id, permissions=True)
        return await _execute(
            session, provider, claim, plan_id=plan_id, task_id=task_id, request_id=request_id,
            task_token=task_token, task_revision=task_revision, settings=get_settings())
    except task_service.TaskLimitError as exc:
        await session.rollback()
        await task_service.stop_for_limit(session, exc)
        raise processor.StaleJobLeaseError(str(exc)) from exc
    except (ResourceBudgetUnavailable, task_service.TaskPermissionError,
            StepAuthorityError) as exc:
        if isinstance(exc, ModelBudgetBusy) and exc.retryable:
            raise
        from app.services.worker_failure import record

        outcome = await record(session, claim, reason=str(exc))
        await session.execute(update(ResearchPlan).where(
            ResearchPlan.id == plan_id, ResearchPlan.run_request_id == request_id,
            ResearchPlan.state.in_(("queued", "running")),
        ).values(state="stale", outcome_reason="run_stopped"))
        await session.commit()
        return outcome
    except (task_service.TaskStateError, model_budget.ModelLeaseError, StaleLeaseError,
            BudgetExhaustedError) as exc:
        await session.rollback()
        raise processor.StaleJobLeaseError(str(exc)) from exc


async def _execute(
    session: AsyncSession, provider: ModelProvider, claim: Claim, *, plan_id: str,
    task_id: str, request_id: str, task_token: int, task_revision: int, settings: Settings,
) -> dict[str, str | None]:
    plan = await _load_plan(session, plan_id)
    now = await task_service.database_time(session)
    recheck_run = plan.stage == "recheck"
    # Only a recheck of the same plan may end quietly when the corpus hasn't changed.
    # A re-planned one (its facts or documents changed) must research again.
    quiet_if_unchanged = recheck_run and plan.planned
    if recheck_run:
        # A recheck is a NEW bounded attempt: fresh counters and deadline.
        plan.usage = {"queries": 0, "retrieved_bytes": 0, "expansions": 0, "reformulations": 0}
        plan.deadline_at = now + _seconds(int(plan.budget.get("deadline_seconds", 86400)))
        for issue in await service.plan_issues(session, plan_id):
            if issue.state in ("evidence_gap", "stale", "wait_dependency", "blocked") and (
                    issue.completion_reason in retrieval.RECHECKABLE
                    or issue.state != "evidence_gap"):
                issue.state = "pending"
                issue.completion_reason = None
                issue.phrasing_cursor = 0
                issue.reformulations_used = 0
    plan.state = "running"
    plan.stage = "plan" if not plan.planned else "retrieve"
    await _fence(session, claim)

    handle = adapter.get_handle()
    if handle.client is None:
        return await _finish(
            session, claim, plan_id=plan_id, task_id=task_id, request_id=request_id,
            task_token=task_token, task_revision=task_revision,
            final=_blocked(plan, [], handle.state, metrics=_no_calls_metrics()))
    execution = TaskModelProvider(
        provider, sessions=async_sessionmaker(session.bind, expire_on_commit=False),
        task_id=task_id, job_id=claim.job_id, lease_token=claim.lease_token)
    # Notes which stage made each model call, for the run's metrics (R8.1).
    meter = metering.StageMeter(execution)
    start_matter = await session.get(Inquiry, plan.matter_id, populate_existing=True)
    start_memory_epoch = start_matter.memory_epoch if start_matter is not None else None
    facts = await inputs.confirmed_facts(session, plan.matter_id)
    doc_ctx = await inputs.document_context(
        session, owner_user_id=plan.owner_user_id, matter_id=plan.matter_id,
        reading_ids=list(plan.reading_version_ids or []),
        whole=settings.research_whole_document_enabled)
    fact_values = {f.key: f.value for f in facts}
    await session.commit()

    async with handle.client as client:
        try:
            # ---- plan (one structured model call; application minimises queries)
            if not plan.planned:
                assert plan.jurisdiction is not None
                proposed = await planning.propose(
                    meter.for_stage("plan"), question=plan.question, facts=fact_values,
                    doc_ctx=doc_ctx, jurisdiction=plan.jurisdiction, as_of=plan.as_of,
                    max_issues=settings.research_max_issues)
                plan = await _load_plan(session, plan_id)
                await planning.persist(session, plan=plan, proposed=proposed, facts=facts,
                                       doc_ctx=doc_ctx, settings=settings)
                await _fence(session, claim)
            # ---- coverage
            plan = await _load_plan(session, plan_id)
            plan.stage = "coverage"
            coverage = await retrieval.check_coverage(
                session, client, plan, run_number=plan.run_number, now=now, settings=settings)
            issues = await service.plan_issues(session, plan_id)
            await _fence(session, claim)
            if quiet_if_unchanged and not retrieval.fingerprint_changed(
                    plan.coverage_fingerprint, coverage.fingerprint):
                # Gradual publication has not changed anything: end quietly.
                return await _finish(
                    session, claim, plan_id=plan_id, task_id=task_id, request_id=request_id,
                    task_token=task_token, task_revision=task_revision,
                    final=_Final(
                        release_outcome=plan.outcome or "evidence_gap", state="completed",
                        reply_payload=plan.last_reply or {}, gap_recheck=True,
                        fingerprint=plan.coverage_fingerprint, quiet=True,
                        outcome_reason="coverage_unchanged",
                        metrics=await _stopped_metrics(session, task_id, claim.job_id, meter)))
            # ---- retrieve per issue (bounded)
            plan.stage = "retrieve"
            pack_facts: dict[str, Any] = {}
            for issue in issues:
                if issue.state not in ("pending", "wait_dependency"):
                    continue
                try:
                    pack_facts = await retrieval.retrieve_issue(
                        session, client, plan, issue, run_number=plan.run_number, now=now,
                        settings=settings, coverage=coverage, facts=fact_values) or pack_facts
                except WaitRequired:
                    issue.state = "wait_dependency"
                    issue.completion_reason = "dependency_wait"
                    await session.flush()
                    raise
                await _fence(session, claim)
            # ---- currentness of everything retrieved (before any drafting)
            plan.stage = "currentness"
            current = [s for s in await ledger.snapshots_for_plan(
                session, plan_id, states=("active",)) if _in_issues(s, issues)]
            by_id = {i.id: i for i in issues}
            await retrieval.check_snapshots(
                session, client, plan, current, run_number=plan.run_number, now=now,
                settings=settings, issues=by_id)
            _settle_issue_states(issues, await ledger.snapshots_for_plan(session, plan_id))
            await _fence(session, claim)
            # ---- assess (stages 4-10 in Requirement 6.1 order)
            plan.stage = "assess"
            snapshots = [s for s in await ledger.snapshots_for_plan(session, plan_id)
                         if _in_issues(s, issues)]
            active = [s for s in snapshots if s.state == "active"]
            requested_items = await service.plan_requested_items(session, plan_id)
            draft_obj: assessing.DraftAssessment | None = None
            prepared: document_reading.Prepared | None = None
            if active:
                if doc_ctx.reading_refs:
                    plan.stage = "read_documents"
                    prepared = await document_reading.prepare(
                        session, meter.for_stage("read_documents"), plan=plan,
                        issues=issues, doc_ctx=doc_ctx,
                        settings=settings, fence=lambda: _fence(session, claim))
                    plan.stage = "assess"
                # Stored by its prompt, so a resumed run gets the same draft back and
                # the stored support verdicts and repair rounds still apply (R6.4).
                draft_obj = await assessing.draft(
                    stored_calls.StoredProvider(session, meter.for_stage("draft"), plan=plan,
                                                kind="draft",
                                                fence=lambda: _fence(session, claim)),
                    issues=issues, snapshots=active, doc_ctx=doc_ctx, facts=facts,
                    explanation_language=plan.explanation_language)
            queries = await _queries(session, plan_id)
            task_id_text = task_id
            confirmed_fact_ids = {f.id for f in facts}
            doc_anchor_ids = {d.anchor_id for d in doc_ctx.facts}
            docs_fully_read = prepared.complete if prepared is not None else None
            extra_limit_lines: list[str] = (
                list(prepared.limit_lines) if prepared is not None else []
            )
            support_map: dict[tuple[str, str], SupportVerdict] = {}
            support_verdict_counts: dict[str, int] = {
                "supported": 0, "not_supported": 0, "unclear": 0,
                "missing_condition": 0, "unchecked": 0,
            }
            findings_repaired = 0
            tolerant_quotes_total = 0
            rounds_this_attempt = 0

            # Stages 6 -> 7 -> 8 -> 9 -> 10 (repair loops back to stage 6).
            while True:
                notes = assessing.BuildNotes(lines=list(extra_limit_lines))
                assessment = await assessing.build_assessment(
                    session, plan=plan, issues=issues, snapshots=snapshots, queries=queries,
                    doc_ctx=doc_ctx, draft_result=draft_obj, task_id=task_id_text, now=now,
                    notes=notes)
                tolerant_quotes_total = notes.tolerant_quotes
                base_evidence = ledger.evidence_set(
                    snapshots, doc_ctx.facts, assessing.fact_list(facts))
                pass1 = validate_and_recompute(
                    assessment, base_evidence, now=now,
                    caller_removals=assessing.absence_removals(assessment, docs_fully_read))

                support_map = {}
                if settings.research_claim_support_enabled and pass1.assessment.findings:
                    plan = await _load_plan(session, plan_id)
                    plan.stage = "support"
                    sup = await support.check_support(
                        session, meter.for_stage("support"), plan=plan,
                        assessment=pass1.assessment,
                        snapshots=snapshots, doc_ctx=doc_ctx, settings=settings, now=now,
                        fence=lambda: _fence(session, claim))
                    support_map = sup.support_map
                    support_verdict_counts = dict(sup.verdict_counts)
                    for line in sup.limit_lines:
                        if line not in extra_limit_lines:
                            extra_limit_lines.append(line)
                    if sup.unchecked_issue_ids:
                        for iss in issues:
                            if iss.key in sup.unchecked_issue_ids and not iss.completion_reason:
                                iss.completion_reason = "support_unchecked"

                if support_map:
                    ev_with_support = ledger.evidence_set(
                        snapshots, doc_ctx.facts, assessing.fact_list(facts),
                        support=support_map)
                    checked_val = validate_and_recompute(
                        assessment, ev_with_support, now=now,
                        caller_removals=assessing.absence_removals(assessment, docs_fully_read))
                else:
                    checked_val = pass1

                plan = await _load_plan(session, plan_id)
                plan.stage = "coverage_check"
                coverage_mod.dispositions(
                    checked_val.assessment, issues, requested_items,
                    confirmed_fact_ids=confirmed_fact_ids,
                    document_anchor_ids=doc_anchor_ids)
                uncovered = coverage_mod.uncovered_with_evidence(
                    checked_val.assessment, issues, requested_items, snapshots)

                if draft_obj is None or rounds_this_attempt >= settings.research_max_repair_rounds:
                    break
                rounds_this_attempt += 1
                plan = await _load_plan(session, plan_id)
                plan.stage = "repair"
                repair_out = await repair.run_round(
                    session, meter.for_stage("repair"), plan=plan, draft=draft_obj,
                    validation=checked_val,
                    uncovered=uncovered, issues=issues, snapshots=snapshots, doc_ctx=doc_ctx,
                    facts=facts, settings=settings, fence=lambda: _fence(session, claim))
                if repair_out is None:
                    break
                for line in repair_out.limit_lines:
                    if line not in extra_limit_lines:
                        extra_limit_lines.append(line)
                if repair_out.budget_exhausted or repair_out.repaired_findings == 0:
                    break
                if repair_out.draft == draft_obj:
                    break  # the round changed nothing; another would only repeat it
                findings_repaired += repair_out.repaired_findings
                draft_obj = repair_out.draft

            # ---- stage 11: recheck cited units immediately before release
            notes = assessing.BuildNotes(lines=list(extra_limit_lines))
            assessment = await assessing.build_assessment(
                session, plan=plan, issues=issues, snapshots=snapshots, queries=queries,
                doc_ctx=doc_ctx, draft_result=draft_obj, task_id=task_id_text, now=now,
                notes=notes)
            tolerant_quotes_total = notes.tolerant_quotes
            cited = set(assessing.cited_anchor_ids(assessment))
            if cited:
                plan = await _load_plan(session, plan_id)
                plan.stage = "release"
                await retrieval.check_snapshots(
                    session, client, plan, [s for s in snapshots if s.anchor_id in cited],
                    run_number=plan.run_number, now=now, settings=settings, issues=by_id)
                _settle_issue_states(issues, await ledger.snapshots_for_plan(session, plan_id))
                snapshots = [s for s in await ledger.snapshots_for_plan(session, plan_id)
                             if _in_issues(s, issues)]
                notes = assessing.BuildNotes(lines=list(extra_limit_lines))
                assessment = await assessing.build_assessment(
                    session, plan=plan, issues=issues, snapshots=snapshots, queries=queries,
                    doc_ctx=doc_ctx, draft_result=draft_obj, task_id=task_id_text, now=now,
                    notes=notes)
                tolerant_quotes_total = notes.tolerant_quotes
            claim_support: bool | None = None
            if settings.research_claim_support_enabled:
                # Release only on stored verdicts (R3.8): a citation without a stored
                # `supported` verdict for its current passage and statement fails.
                support_map = await support.stored_support_map(
                    session, plan_id=plan_id, assessment=assessment, snapshots=snapshots,
                    doc_ctx=doc_ctx)
            evidence = ledger.evidence_set(
                snapshots, doc_ctx.facts, assessing.fact_list(facts),
                support=support_map or None)
            result, decision = await assessing.validate_with_admission(
                session, assessment, evidence, plan=plan, issues=issues,
                snapshots=snapshots, facts=facts, now=now, settings=settings,
                labels=assessing.finding_labels(draft_obj),
                documents_fully_read=docs_fully_read)
            # Final dispositions & coverage outcome rule (R1.3-1.6, R2.4).
            result = coverage_mod.settle(
                result, decision, issues, requested_items,
                confirmed_fact_ids=confirmed_fact_ids, document_anchor_ids=doc_anchor_ids)
            if settings.research_claim_support_enabled:
                claim_support = await support.claim_support_satisfied(
                    session, plan_id=plan_id, assessment=result.assessment,
                    snapshots=snapshots, doc_ctx=doc_ctx)
            # Requirement 7: signal-only unverified specifics (reviewers only, never a gate).
            unverified_spec = specifics.check_assessment(
                result.assessment, snapshots=snapshots, facts=facts, doc_ctx=doc_ctx)
            outcome = result.assessment.outcome
            payload = reply.build_reply(
                outcome, plan=plan, issues=issues, assessment=result.assessment,
                release_decision=decision, requested_items=requested_items)
            row = await assessing.store_assessment(
                session, plan=plan, result=result, decision=decision, draft_obj=draft_obj,
                snapshots=snapshots, doc_ctx=doc_ctx, reply=payload, now=now,
                unverified_specifics=unverified_spec or None, claim_support=claim_support)
            payload["assessment_id"] = row.id
            row.reply = payload
            run_metrics = await _build_metrics(
                session, plan=plan, task_id=task_id, job_id=claim.job_id,
                issues=issues, requested_items=requested_items, result=result,
                support_verdict_counts=support_verdict_counts,
                findings_repaired=findings_repaired, repair_ran=rounds_this_attempt > 0,
                tolerant_quotes=tolerant_quotes_total, meter=meter)
            gap = outcome == "evidence_gap" and any(
                i.completion_reason in retrieval.RECHECKABLE for i in issues)
            fingerprint = {**coverage.fingerprint}
            if pack_facts.get("records_with_text") is not None:
                fingerprint["records_with_text"] = pack_facts["records_with_text"]
            if pack_facts.get("revisions_hash"):
                fingerprint["revisions_hash"] = pack_facts["revisions_hash"]
            final = _Final(
                release_outcome=outcome, state="completed", reply_payload=payload,
                assessment_row_id=row.id, gap_recheck=gap, fingerprint=fingerprint,
                outcome_reason=_dominant_reason(issues, outcome), metrics=run_metrics)
        except WaitRequired as wait:
            plan = await _load_plan(session, plan_id)
            issues = await service.plan_issues(session, plan_id)
            final = _Final(
                release_outcome="wait_dependency", state="waiting",
                reply_payload=reply.build_reply(
                    "wait_dependency", plan=plan, issues=issues,
                    wait_until=wait.until.isoformat()),
                wait_until=wait.until, wait_code=wait.code, outcome_reason=wait.code,
                metrics=await _stopped_metrics(session, task_id, claim.job_id, meter))
        except AccessBlocked as blocked:
            plan = await _load_plan(session, plan_id)
            issues = await service.plan_issues(session, plan_id)
            final = _blocked(plan, issues, blocked.code,
                             metrics=await _stopped_metrics(session, task_id, claim.job_id, meter))
    return await _finish(
        session, claim, plan_id=plan_id, task_id=task_id, request_id=request_id,
        task_token=task_token, task_revision=task_revision, final=final,
        start_memory_epoch=start_memory_epoch)


def _seconds(n: int) -> timedelta:
    return timedelta(seconds=n)


def _blocked(plan: ResearchPlan, issues: list[ResearchIssue], code: str,
             metrics: dict[str, Any] | None = None) -> _Final:
    return _Final(
        release_outcome="blocked", state="blocked", outcome_reason=code, metrics=metrics,
        reply_payload=reply.build_reply("blocked", plan=plan, issues=issues, reasons=[code]))


def _in_issues(snapshot: Any, issues: list[ResearchIssue]) -> bool:
    return bool(ledger.issue_ids_of(snapshot) & {i.id for i in issues})


def _settle_issue_states(issues: list[ResearchIssue], snapshots: list[Any]) -> None:
    """An issue with no ACTIVE evidence left is a gap, whatever it retrieved."""
    for issue in issues:
        if issue.state != "retrieved":
            continue
        mine = [s for s in snapshots if issue.id in ledger.issue_ids_of(s)]
        if not any(s.state == "active" for s in mine):
            stale = any(s.state == "stale" for s in mine)
            issue.state = "stale" if stale else "evidence_gap"
            issue.completion_reason = (
                "newer_version_available" if stale else "evidence_withdrawn")


async def _queries(session: AsyncSession, plan_id: str) -> list[ResearchQueryRecord]:
    return list((await session.execute(select(ResearchQueryRecord).where(
        ResearchQueryRecord.plan_id == plan_id,
    ).order_by(ResearchQueryRecord.created_at, ResearchQueryRecord.id)
        .execution_options(populate_existing=True))).scalars())


def _dominant_reason(issues: list[ResearchIssue], outcome: str) -> str | None:
    if outcome != "evidence_gap":
        return None
    reasons = [i.completion_reason for i in issues if i.completion_reason]
    return reasons[0] if reasons else "no_issues"


async def _model_receipts(
    session: AsyncSession, task_id: str, job_id: str,
) -> list[ModelCall]:
    receipts = list((await session.execute(select(ModelCall).where(
        ModelCall.job_id == job_id, ModelCall.task_id == task_id,
    ).order_by(ModelCall.created_at, ModelCall.id))).scalars())
    return [r for r in receipts if r.state != "no_execution"]


async def _build_metrics(
    session: AsyncSession,
    *,
    plan: ResearchPlan,
    task_id: str,
    job_id: str,
    issues: list[ResearchIssue],
    requested_items: list[ResearchRequestedItem],
    result: ValidationResult,
    support_verdict_counts: dict[str, int],
    findings_repaired: int,
    repair_ran: bool,
    tolerant_quotes: int,
    meter: metering.StageMeter,
) -> dict[str, Any]:
    """Count-only per-run metrics (Requirement 8.1). Never stores content."""
    by_disp: dict[str, int] = {}
    for item in requested_items:
        key = item.disposition or "unset"
        by_disp[key] = by_disp.get(key, 0) + 1

    unasked_keys = {i.key for i in issues if i.origin == "unasked"}
    unasked_answered = sum(
        1 for c in result.assessment.coverage
        if c.issue_id in unasked_keys and c.outcome == "answer"
    )

    doc_cov_rows = list((await session.execute(select(ResearchDocumentCoverage.state).where(
        ResearchDocumentCoverage.plan_id == plan.id,
        ResearchDocumentCoverage.run_number == plan.run_number,
    ))).scalars())
    doc_cov_counts: dict[str, int] = {}
    for st in doc_cov_rows:
        doc_cov_counts[st] = doc_cov_counts.get(st, 0) + 1

    calls = await _calls_metrics(session, task_id, job_id, meter)
    return {
        "requested_items": {
            "total": len(requested_items),
            "refused": sum(1 for it in requested_items if it.refused),
            "by_disposition": by_disp,
        },
        "unasked_issues": {
            "total": len(unasked_keys),
            "answered": unasked_answered,
        },
        "support_verdicts": dict(support_verdict_counts),
        "repair": {
            "rounds_used": plan.repair_rounds_used,
            "findings_repaired": findings_repaired,
            "findings_removed": len(result.removed_finding_ids),
            # Still failing after this attempt's repair rounds (R4.6); 0 without repair.
            "findings_removed_after_repair": (
                len(result.removed_finding_ids) if repair_ran else 0),
        },
        "quotes": {
            "located_tolerantly": tolerant_quotes,
        },
        "document_coverage": doc_cov_counts,
        "calls": calls,
    }


async def _calls_metrics(
    session: AsyncSession, task_id: str, job_id: str, meter: metering.StageMeter,
) -> dict[str, Any]:
    """This run's model calls: totals and, per stage, calls, tokens and cost."""
    receipts = await _model_receipts(session, task_id, job_id)
    by_stage = meter.summary(receipts)
    return {
        "total": len(receipts),
        "support": by_stage.get("support", {}).get("calls", 0),
        "repair": by_stage.get("repair", {}).get("calls", 0),
        "tokens": sum(int(r.accounted_tokens or 0) for r in receipts),
        "cost_usd_nanos": sum(int(r.accounted_cost_usd_nanos or 0) for r in receipts),
        "by_stage": by_stage,
    }


async def _stopped_metrics(
    session: AsyncSession, task_id: str, job_id: str, meter: metering.StageMeter,
) -> dict[str, Any]:
    """Metrics for a run that waits, is blocked or ends quietly: what it spent."""
    return {"calls": await _calls_metrics(session, task_id, job_id, meter)}


def _no_calls_metrics() -> dict[str, Any]:
    return {"calls": {"total": 0, "support": 0, "repair": 0, "tokens": 0,
                      "cost_usd_nanos": 0, "by_stage": {}}}


async def _finish(
    session: AsyncSession, claim: Claim, *, plan_id: str, task_id: str, request_id: str,
    task_token: int, task_revision: int, final: _Final,
    start_memory_epoch: int | None = None,
) -> dict[str, str | None]:
    """The final guarded step: plan end state, typed reply and job completion commit
    together with the task transition, or not at all."""
    from app.workers import processor

    await _fence(session, claim)  # the guarded step requires a clean session
    plan = await _load_plan(session, plan_id)
    owner_id, matter_id, run_number = plan.owner_user_id, plan.matter_id, plan.run_number
    request = await session.get(ConversationRequest, request_id, populate_existing=True)
    assert request is not None
    input_hash = request.context_hash
    digest = hash_payload({
        "schema": RESULT_SCHEMA, "plan_id": plan_id, "run": run_number,
        "outcome": final.release_outcome, "state": final.state,
        "reply": canonical_hash(final.reply_payload) if final.reply_payload else None,
        "assessment_id": final.assessment_row_id})
    step_id = f"research.result:{plan_id}:{run_number}"
    commit_id = step_commit_id(task_id, step_id)
    await session.commit()

    async def authorize() -> AuthorityProof:
        chain = await task_service.validate_task(session, task_id, lock=True, permissions=True)
        task = chain[-1]
        current = await session.get(ConversationRequest, request_id, populate_existing=True)
        if current is None or current.task_id != task_id or current.context_hash != input_hash:
            raise task_service.TaskPermissionError("research step is not bound to its request")
        receipts = await _model_receipts(session, task_id, claim.job_id)
        if any(r.state != "settled" or r.finish_reason != "stop" or r.result_hash is None
               or r.allowance_status != "bound" for r in receipts):
            raise task_service.TaskPermissionError(
                "model outcomes require reconciliation before output")
        for receipt in receipts:
            try:
                await model_admission.validate(session, receipt)
            except model_admission.AdmissionEvidenceError as exc:
                raise task_service.TaskPermissionError(str(exc)) from exc
        if (task.tokens_used + task.tokens_reserved > task.max_tokens
                or task.cost_accounted_usd_nanos + task.cost_reserved_usd_nanos
                > task.max_cost_usd_nanos):
            raise task_service.TaskPermissionError(
                "accounted model work exceeds the task allowance")
        fact_rows = (await session.execute(select(
            Fact.id, Fact.version, Fact.confirmation_state,
        ).where(Fact.inquiry_id == matter_id).order_by(Fact.id))).all()
        return AuthorityProof(
            action_type="private_preparation_commit", decision="allow",
            reason_codes=("owner_request", "context_current", "no_peer_authority",
                          "validators_decided_outcome"),
            snapshot={
                "schema": "research-authority-v1", "task_id": task.id,
                "owner_user_id": task.owner_user_id, "actor_agent_id": task.agent_id,
                "matter_id": task.matter_id, "request_id": request_id, "plan_id": plan_id,
                "context_hash": input_hash, "result_hash": digest,
                "state_revision": task.state_revision, "fencing_token": task.lease_fencing_token,
                "checked_at": (await task_service.database_time(session)).isoformat(),
                "fact_revisions": [list(f) for f in fact_rows],
                "model_receipts": [{"id": r.id, "model": r.model, "result_hash": r.result_hash,
                                    "tokens": r.accounted_tokens,
                                    "cost_upper_usd_nanos": r.accounted_cost_usd_nanos}
                                   for r in receipts],
                "budget": {"max_tokens": task.max_tokens, "used_tokens": task.tokens_used,
                           "max_cost_usd_nanos": task.max_cost_usd_nanos,
                           "accounted_cost_usd_nanos": task.cost_accounted_usd_nanos},
                "release_outcome": final.release_outcome,
            })

    async def apply() -> dict[str, object]:
        current_plan = await _load_plan(session, plan_id)
        current_matter = await session.get(Inquiry, matter_id, populate_existing=True)
        matter_changed = (
            current_matter is None
            or current_matter.deleted_at is not None
            or (
                start_memory_epoch is not None
                and current_matter.memory_epoch != start_memory_epoch
            )
        )
        reply_turn_id: str | None = None
        if not final.quiet and not matter_changed:
            turn = await inquiry_service.add_turn(
                session, inquiry_id=matter_id, owner_user_id=owner_id, role="agent",
                kind="legal_assessment", text=final.reply_payload["message"],
                data=final.reply_payload, commit=False)
            reply_turn_id = turn.id
            current_plan.last_reply = final.reply_payload
        if matter_changed:
            current_plan.state = "stale"
            current_plan.outcome = final.release_outcome
            current_plan.outcome_reason = "matter_changed_during_run"
            if final.assessment_row_id is not None:
                stale_row = await session.get(
                    LegalAssessmentRevision, final.assessment_row_id, populate_existing=True
                )
                if stale_row is not None:
                    stale_row.state = "stale"
        else:
            current_plan.state = final.state
            current_plan.outcome = final.release_outcome
            current_plan.outcome_reason = final.outcome_reason
        current_plan.wait_until = final.wait_until
        current_plan.wait_code = final.wait_code
        current_plan.gap_recheck = final.gap_recheck
        current_plan.stage = "done" if final.state == "completed" else final.state
        if final.fingerprint is not None:
            current_plan.coverage_fingerprint = final.fingerprint
        if final.metrics is not None:
            current_plan.metrics = final.metrics
            # One row per run, so runs can be compared and none is overwritten (R8.1).
            await session.execute(insert(ResearchRunMetrics).values(
                plan_id=plan_id, run_number=run_number,
                outcome=final.release_outcome, metrics=final.metrics,
            ).on_conflict_do_update(
                constraint="uq_research_run_metrics",
                set_={"outcome": final.release_outcome, "metrics": final.metrics}))
        current_plan.revision += 1
        held_review_id: str | None = None
        if final.release_outcome == "lawyer_review" and final.assessment_row_id is not None:
            assessment_row = await session.get(
                LegalAssessmentRevision, final.assessment_row_id, populate_existing=True,
            )
            if assessment_row is not None:
                matter = await session.get(Inquiry, matter_id, populate_existing=True)
                scope: dict[str, Any] = {}
                if current_plan.jurisdiction:
                    scope["jurisdictions"] = [current_plan.jurisdiction]
                if matter is not None and matter.topic and matter.topic.strip():
                    scope["practice_areas"] = [matter.topic.strip()]
                exact_reply = held_review.build_exact_reply_text(
                    assessment_row,
                    fallback_message=str(final.reply_payload.get("message", "")),
                )
                req = await held_review.emit_held_assessment_review(
                    session,
                    assessment_row=assessment_row,
                    exact_reply_text=exact_reply,
                    required_reviewer_scope=scope,
                    now=await task_service.database_time(session),
                    commit=False,
                    idempotent=True,
                )
                held_review_id = req.id
        outcome: dict[str, str | None] = {
            "outcome": "researched", "release_outcome": final.release_outcome,
            "reply_turn_id": reply_turn_id, "model": "research", "plan_id": plan_id,
            "assessment_id": final.assessment_row_id, "step_commit_id": commit_id,
            "held_review_id": held_review_id,
        }
        await processor.stage_completion(
            session, claim, state="done", outcome=outcome, error=None)
        return {"schema": RESULT_SCHEMA, "result_hash": digest, "plan_id": plan_id,
                "outcome": outcome}

    committed = await commit_step(session, StepRequest(
        task_id=task_id, step_id=step_id, fencing_token=task_token,
        expected_state_revision=task_revision, input_hash=input_hash, next_state="succeeded",
        job_id=claim.job_id, job_lease_token=claim.lease_token, result_hash=digest,
    ), authorize=authorize, apply=apply)
    assert committed.snapshot is not None
    from app.services import task_projection

    await task_projection.recover_job(session, claim.job_id)
    return dict(committed.snapshot["outcome"])

