"""Advice admission (docs/11 section 2; task 5.13): tri-state predicates, output
boundary validation and the `AdviceAdmissionDecision` receipt.

Authority comes from an ACTIVE `AdvisoryCategoryVersion` that matches the matter, and
from nothing else. A planner label, a self-described `explanation` or a confidence
score never grants it. Predicate results are `true | false | unknown`; `unknown`
never becomes permission, it holds the affected issue for exact lawyer review.

Binding: the first admission of a task run records the category version, its hash
and its permitted sets (`bound_authority`). Every later evaluation of the same run,
and every release recheck, applies the NARROWER of that bound authority and the
authority of the category as it is now. Expanding a category therefore cannot widen
a running task, while suspending or narrowing it restricts the task immediately.
The boundary checks only add restrictions; they never add permission.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.legal.assessment import Assessment
from app.legal.assessment.models import Finding
from app.models.advisory import (
    ACTIVE,
    ADMIT_AUTOMATIC,
    NOT_ADMITTED,
    REVIEW_REQUIRED,
    AdviceAdmissionDecision,
    AdvisoryCategoryVersion,
)
from app.models.inquiry import Fact, Inquiry
from app.models.research import EvidenceSnapshot, ResearchIssue, ResearchPlan
from app.research import ledger
from app.services.durable_step import hash_payload

TRUE, FALSE, UNKNOWN = "true", "false", "unknown"
NOT_APPLICABLE_VALUE = "not_applicable"
RULE_ID = "advisory_admission_v1"
CURRENT_GENERATOR_VERSION = "assessment-gen-1"
CURRENT_VALIDATOR_VERSION = "legal-assessment-2"
CURRENT_PROMPT_VERSION = "research-prompt-1"


@dataclass(frozen=True)
class Authority:
    """The permitted sets of one category version (or the narrower of two)."""
    jurisdictions: frozenset[str]
    topic_families: frozenset[str]
    issue_families: frozenset[str]
    party_roles: frozenset[str]
    claim_kinds: frozenset[str]
    recommendation_types: frozenset[str]
    prohibited_outputs: frozenset[str]
    review_triggers: frozenset[str]
    required_facts: frozenset[str]
    required_source_classes: frozenset[str]
    currentness_required: bool
    applicability_required: bool
    generator_version: str | None = None
    validator_version: str | None = None
    prompt_version: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "jurisdictions": sorted(self.jurisdictions),
            "topic_families": sorted(self.topic_families),
            "issue_families": sorted(self.issue_families),
            "party_roles": sorted(self.party_roles),
            "claim_kinds": sorted(self.claim_kinds),
            "recommendation_types": sorted(self.recommendation_types),
            "prohibited_outputs": sorted(self.prohibited_outputs),
            "review_triggers": sorted(self.review_triggers),
            "required_facts": sorted(self.required_facts),
            "required_source_classes": sorted(self.required_source_classes),
            "currentness_required": self.currentness_required,
            "applicability_required": self.applicability_required,
            "generator_version": self.generator_version,
            "validator_version": self.validator_version,
            "prompt_version": self.prompt_version,
        }

    @staticmethod
    def from_json(d: dict[str, Any]) -> Authority:
        return Authority(
            frozenset(d.get("jurisdictions", [])), frozenset(d.get("topic_families", [])),
            frozenset(d.get("issue_families", [])), frozenset(d.get("party_roles", [])),
            frozenset(d.get("claim_kinds", [])), frozenset(d.get("recommendation_types", [])),
            frozenset(d.get("prohibited_outputs", [])), frozenset(d.get("review_triggers", [])),
            frozenset(d.get("required_facts", [])),
            frozenset(d.get("required_source_classes", [])),
            bool(d.get("currentness_required")), bool(d.get("applicability_required")),
            d.get("generator_version"), d.get("validator_version"), d.get("prompt_version"))


def authority_of(row: AdvisoryCategoryVersion) -> Authority:
    return Authority(
        frozenset(row.scope.get("jurisdictions", [])),
        frozenset(row.scope.get("topic_families", [])),
        frozenset(row.scope.get("issue_families", [])),
        frozenset(row.scope.get("party_roles", [])),
        frozenset(row.permitted_claim_kinds), frozenset(row.permitted_recommendation_types),
        frozenset(row.prohibited_outputs), frozenset(row.review_triggers),
        frozenset(row.required_facts), frozenset(row.required_source_classes),
        bool(row.source_checks.get("currentness_required")),
        bool(row.source_checks.get("applicability_required")),
        row.generator_version, row.validator_version, row.prompt_version)


def _narrow_scope(a: frozenset[str], b: frozenset[str]) -> frozenset[str]:
    return a & b if a and b else a | b


def narrower(bound: Authority, current: Authority) -> Authority:
    """Permissions intersect; restrictions and requirements accumulate."""
    return Authority(
        _narrow_scope(bound.jurisdictions, current.jurisdictions),
        _narrow_scope(bound.topic_families, current.topic_families),
        bound.issue_families | current.issue_families,
        _narrow_scope(bound.party_roles, current.party_roles),
        bound.claim_kinds & current.claim_kinds,
        bound.recommendation_types & current.recommendation_types,
        bound.prohibited_outputs | current.prohibited_outputs,
        bound.review_triggers | current.review_triggers,
        bound.required_facts | current.required_facts,
        bound.required_source_classes | current.required_source_classes,
        bound.currentness_required or current.currentness_required,
        bound.applicability_required or current.applicability_required,
        current.generator_version or bound.generator_version,
        current.validator_version or bound.validator_version,
        current.prompt_version or bound.prompt_version)


@dataclass
class Evaluation:
    decision: str
    category: AdvisoryCategoryVersion | None
    predicates: list[dict[str, Any]] = field(default_factory=list)
    per_issue: dict[str, str] = field(default_factory=dict)
    held: set[str] = field(default_factory=set)
    boundary: dict[str, Any] = field(default_factory=dict)
    bound_authority: dict[str, Any] = field(default_factory=dict)
    effective_authority: dict[str, Any] = field(default_factory=dict)
    labels: dict[str, str | None] = field(default_factory=dict)
    receipt_id: str | None = None
    note: str | None = None

    @property
    def category_ref(self) -> str | None:
        return f"{self.category.category_key}@{self.category.version}" if self.category else None


def _p(pid: str, result: str, reason: str, **refs: Any) -> dict[str, Any]:
    return {"id": pid, "result": result, "reason": reason, "refs": refs}


def _texts(f: Finding) -> list[str]:
    return [t for t in (f.statement, f.recommendation, f.rationale, f.impact, *f.conditions,
                        *f.alternatives) if t]


def _contains(texts: list[str], phrases: frozenset[str]) -> list[str]:
    hay = "\n".join(texts).casefold()
    return sorted(p for p in phrases if p and p in hay)


def consequential_finding_ids(assessment: Assessment, consequential_kinds: frozenset[str],
                              ) -> dict[str, list[Finding]]:
    """Findings grouped by issue id for issues that carry a consequential finding."""
    recommended = {fid for o in assessment.options if o.recommended for fid in o.finding_ids}
    held_issues = {f.issue_id for f in assessment.findings
                   if f.claim_kind in consequential_kinds or f.recommendation
                   or f.id in recommended}
    out: dict[str, list[Finding]] = {}
    for f in assessment.findings:
        if f.issue_id in held_issues:
            out.setdefault(f.issue_id, []).append(f)
    return out


def _scope_predicates(
    auth: Authority, *, jurisdiction: str | None, topic: str | None, role: str | None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def member(pid: str, allowed: frozenset[str], value: str | None, required: bool) -> None:
        if not allowed and not required:
            out.append(_p(pid, TRUE, "unconstrained"))
        elif not value or not value.strip():
            out.append(_p(pid, UNKNOWN, "value_missing"))
        elif value.strip().casefold() in allowed:
            out.append(_p(pid, TRUE, "in_scope"))
        else:
            out.append(_p(pid, FALSE, "out_of_scope"))

    member("jurisdiction_in_scope", auth.jurisdictions, jurisdiction, True)
    member("topic_in_scope", auth.topic_families, topic, True)
    member("party_role_in_scope", auth.party_roles, role, False)
    out.append(_p("issue_families_in_scope", TRUE if not auth.issue_families else UNKNOWN,
                  "unconstrained" if not auth.issue_families else "no_issue_family_labels"))
    return out


def _facts_predicate(auth: Authority, facts: list[Fact]) -> dict[str, Any]:
    present = {f.key for f in facts
               if f.confirmation_state == "confirmed" and (f.value or "").strip()}
    missing = sorted(auth.required_facts - present)
    if missing:
        return _p("required_facts_confirmed", UNKNOWN, "required_facts_missing", missing=missing)
    return _p("required_facts_confirmed", TRUE,
              "confirmed_or_expressly_not_applicable")


def _source_classes_predicate(
    auth: Authority, issues: list[ResearchIssue], snapshots: list[EvidenceSnapshot],
) -> dict[str, Any]:
    active_issue_ids = {
        i for s in snapshots if s.state == "active" for i in ledger.issue_ids_of(s)}
    covered = {c for i in issues if i.id in active_issue_ids for c in i.source_classes}
    missing = sorted(auth.required_source_classes - covered)
    if missing:
        return _p("required_source_classes_covered", FALSE, "authority_missing", missing=missing)
    return _p("required_source_classes_covered", TRUE, "covered")


def _source_checks(auth: Authority, findings: list[Finding]) -> tuple[str, str]:
    cur, app = TRUE, TRUE
    refs = [r for f in findings for r in f.legal_refs if getattr(r, "provider", "") ==
            "open_alvary"]
    if not refs:
        return UNKNOWN, UNKNOWN
    if auth.currentness_required:
        states = {getattr(r, "currentness", "unknown") for r in refs}
        cur = (FALSE if states & {"not_in_force", "contested", "partly_in_force"}
               else TRUE if states == {"in_force"} else UNKNOWN)
    if auth.applicability_required:
        binds = {getattr(r, "binds", "unknown") for r in refs}
        app = (FALSE if "not_bound" in binds else TRUE if binds == {"binds"} else UNKNOWN)
    return cur, app


def check_boundary(
    auth: Authority, findings: list[Finding], labels: dict[str, str | None],
) -> dict[str, Any]:
    """Reject claim kinds, recommendation types and prohibited outputs outside the
    category. Restrictive only: a pass here never grants authority."""
    violations: list[dict[str, str]] = []
    for f in findings:
        if f.claim_kind not in auth.claim_kinds:
            violations.append({"finding": f.id, "code": "claim_kind_not_permitted"})
        if f.recommendation:
            label = labels.get(f.id)
            if not label:
                violations.append({"finding": f.id, "code": "recommendation_type_unknown"})
            elif label not in auth.recommendation_types:
                violations.append({"finding": f.id, "code": "recommendation_type_not_permitted"})
        for phrase in _contains(_texts(f), auth.prohibited_outputs):
            violations.append({"finding": f.id, "code": "prohibited_output",
                               "phrase_hash": hash_payload(phrase)[:12]})
        if _contains(_texts(f), auth.review_triggers):
            violations.append({"finding": f.id, "code": "review_trigger_in_output"})
    return {"checked_findings": [f.id for f in findings], "violations": violations,
            "passed": not violations}


async def select_category(
    session: AsyncSession, *, jurisdiction: str | None, topic: str | None,
) -> AdvisoryCategoryVersion | None:
    """The ACTIVE category matching the matter's jurisdiction (and topic if it can).
    None when no active category matches: callers then apply the interim rule."""
    if not jurisdiction or not jurisdiction.strip():
        return None
    rows = list((await session.execute(select(AdvisoryCategoryVersion).where(
        AdvisoryCategoryVersion.state == ACTIVE,
    ).order_by(AdvisoryCategoryVersion.category_key,
               AdvisoryCategoryVersion.version.desc()))).scalars())
    j = jurisdiction.strip().casefold()
    matching = [r for r in rows if j in r.scope.get("jurisdictions", [])]
    if not matching:
        return None
    t = (topic or "").strip().casefold()
    for r in matching:
        if t and t in r.scope.get("topic_families", []):
            return r
    return matching[0]


async def _bound_decision(
    session: AsyncSession, plan: ResearchPlan, bound_decision_id: str | None,
) -> AdviceAdmissionDecision | None:
    if bound_decision_id:
        return await session.get(AdviceAdmissionDecision, bound_decision_id)
    return (await session.execute(select(AdviceAdmissionDecision).where(
        AdviceAdmissionDecision.plan_id == plan.id,
        AdviceAdmissionDecision.run_number == plan.run_number,
        AdviceAdmissionDecision.category_version_id.is_not(None),
    ).order_by(AdviceAdmissionDecision.created_at, AdviceAdmissionDecision.id).limit(1)
    )).scalar_one_or_none()


async def _current_for(
    session: AsyncSession, bound_row: AdvisoryCategoryVersion,
) -> AdvisoryCategoryVersion | None:
    """The category as it stands now: the bound row if still active, else None. A newer
    active version of the same key is considered too and can only narrow the task."""
    if bound_row.state != ACTIVE:
        return None
    newer = (await session.execute(select(AdvisoryCategoryVersion).where(
        AdvisoryCategoryVersion.category_key == bound_row.category_key,
        AdvisoryCategoryVersion.state == ACTIVE,
        AdvisoryCategoryVersion.version > bound_row.version,
    ).order_by(AdvisoryCategoryVersion.version.desc()).limit(1))).scalar_one_or_none()
    return newer or bound_row


async def evaluate(
    session: AsyncSession, *, plan: ResearchPlan, issues: list[ResearchIssue],
    snapshots: list[EvidenceSnapshot], facts: list[Fact], assessment: Assessment,
    consequential_kinds: frozenset[str], labels: dict[str, str | None], settings: Settings,
    bound_decision_id: str | None = None, recheck: bool = False,
    generator_version: str = CURRENT_GENERATOR_VERSION,
    validator_version: str = CURRENT_VALIDATOR_VERSION,
    prompt_version: str = CURRENT_PROMPT_VERSION,
) -> Evaluation | None:
    """Evaluate admission for the consequential issues of `assessment`.

    Returns None when there is nothing to decide (no consequential issue and no bound
    category). The caller applies `held` and stores the receipt returned in
    `receipt_id`. With `recheck=True` no new category is ever picked up: the run keeps
    the version it was first admitted under, or none.
    """
    groups = consequential_finding_ids(assessment, consequential_kinds)
    bound = await _bound_decision(session, plan, bound_decision_id)
    matter = await session.get(Inquiry, plan.matter_id)
    jurisdiction = plan.jurisdiction or (matter.jurisdiction if matter else None)
    topic = matter.topic if matter else None
    role = next((f.value for f in facts if f.key == "party_role"
                 and f.confirmation_state == "confirmed"), None)

    bound_row: AdvisoryCategoryVersion | None = None
    bound_auth: Authority | None = None
    if bound is not None and bound.category_version_id:
        bound_row = await session.get(AdvisoryCategoryVersion, bound.category_version_id)
        bound_auth = Authority.from_json(bound.bound_authority) if bound.bound_authority else (
            authority_of(bound_row) if bound_row else None)
    elif not recheck:
        bound_row = await select_category(session, jurisdiction=jurisdiction, topic=topic)
        bound_auth = authority_of(bound_row) if bound_row else None

    if bound_row is None or bound_auth is None:
        if not groups:
            return None
        ev = Evaluation(NOT_ADMITTED, None, held=set(groups),
                        per_issue={i: "review" for i in groups},
                        note="no_active_category_matches")
        ev.predicates = [_p("active_category_matches", FALSE, "no_active_category")]
        return await _store(
            session, plan, assessment, ev, settings, recheck, None,
            generator_version=generator_version,
            validator_version=validator_version,
            prompt_version=prompt_version,
        )

    current_row = await _current_for(session, bound_row)
    if not labels and bound is not None:
        labels = dict(bound.finding_labels or {})
    ev = Evaluation(REVIEW_REQUIRED, bound_row, labels=dict(labels),
                    bound_authority=bound_auth.to_json())
    if current_row is None:
        ev.decision = NOT_ADMITTED
        ev.held = set(groups)
        ev.per_issue = {i: "review" for i in groups}
        ev.predicates = [_p("category_active", FALSE, f"category_{bound_row.state}",
                            category=bound_row.id)]
        ev.note = "category_not_active"
        ev.effective_authority = {}
        return await _store(
            session, plan, assessment, ev, settings, recheck, bound,
            generator_version=generator_version,
            validator_version=validator_version,
            prompt_version=prompt_version,
        )

    auth = narrower(bound_auth, authority_of(current_row))
    ev.effective_authority = auth.to_json()
    preds = [_p("category_active", TRUE, "active", category=current_row.id)]
    mismatched_versions: list[str] = []
    if auth.generator_version and auth.generator_version != generator_version:
        mismatched_versions.append("generator_version")
    if auth.validator_version and auth.validator_version != validator_version:
        mismatched_versions.append("validator_version")
    if auth.prompt_version and auth.prompt_version != prompt_version:
        mismatched_versions.append("prompt_version")
    preds.append(_p(
        "pipeline_versions_match",
        FALSE if mismatched_versions else TRUE,
        "approved_version_mismatch" if mismatched_versions else "versions_match",
        mismatched=mismatched_versions,
        runtime={
            "generator_version": generator_version,
            "validator_version": validator_version,
            "prompt_version": prompt_version,
        },
        approved={
            "generator_version": auth.generator_version,
            "validator_version": auth.validator_version,
            "prompt_version": auth.prompt_version,
        },
    ))
    preds += _scope_predicates(auth, jurisdiction=jurisdiction, topic=topic, role=role)
    preds.append(_facts_predicate(auth, facts))
    preds.append(_source_classes_predicate(auth, issues, snapshots))
    request_hits = _contains([plan.question or ""], auth.review_triggers)
    preds.append(_p("request_boundary", FALSE if request_hits else TRUE,
                    "review_trigger_in_request" if request_hits else "no_trigger",
                    triggers=[hash_payload(h)[:12] for h in request_hits]))
    preds.append(_p("autonomous_release_enabled",
                    TRUE if settings.autonomous_release_enabled else FALSE,
                    "enabled" if settings.autonomous_release_enabled else "flag_off"))
    global_ok = all(p["result"] == TRUE for p in preds)
    out_of_category = any(p["id"] in ("jurisdiction_in_scope", "topic_in_scope",
                                      "party_role_in_scope") and p["result"] == FALSE
                          for p in preds)

    findings_by_issue = groups
    held: set[str] = set()
    boundary_all: list[dict[str, Any]] = []
    for issue_id, fs in findings_by_issue.items():
        b = check_boundary(auth, fs, ev.labels)
        cur, app = _source_checks(auth, fs)
        issue_ok = b["passed"] and (not auth.currentness_required or cur == TRUE) and (
            not auth.applicability_required or app == TRUE)
        boundary_all.append({"issue": issue_id, **b, "currentness": cur, "applicability": app})
        if not issue_ok or not global_ok:
            held.add(issue_id)
    changed = True
    while changed:
        changed = False
        held_findings = {f.id for i in held for f in findings_by_issue.get(i, [])}
        for issue_id, fs in findings_by_issue.items():
            if issue_id not in held and any(
                    d in held_findings or d in held
                    for f in fs for d in (*f.depends_on_findings, *f.unresolved_dependencies)):
                held.add(issue_id)
                changed = True
    ev.predicates = preds
    ev.boundary = {"issues": boundary_all,
                   "passed": all(b["passed"] for b in boundary_all) if boundary_all else True}
    ev.held = held
    ev.per_issue = {i: ("review" if i in held else "automatic") for i in findings_by_issue}
    if out_of_category:
        ev.decision = NOT_ADMITTED
    elif groups and not held:
        ev.decision = ADMIT_AUTOMATIC
    elif not groups:
        ev.decision = ADMIT_AUTOMATIC
        ev.note = "no_consequential_findings"
    else:
        ev.decision = REVIEW_REQUIRED
    return await _store(
        session, plan, assessment, ev, settings, recheck, bound,
        generator_version=generator_version,
        validator_version=validator_version,
        prompt_version=prompt_version,
    )


async def _store(
    session: AsyncSession, plan: ResearchPlan, assessment: Assessment, ev: Evaluation,
    settings: Settings, recheck: bool, bound: AdviceAdmissionDecision | None,
    *,
    generator_version: str = CURRENT_GENERATOR_VERSION,
    validator_version: str = CURRENT_VALIDATOR_VERSION,
    prompt_version: str = CURRENT_PROMPT_VERSION,
) -> Evaluation:
    row = AdviceAdmissionDecision(
        owner_user_id=plan.owner_user_id, matter_id=plan.matter_id, plan_id=plan.id,
        run_number=plan.run_number, kind="release_recheck" if recheck else "evaluate",
        bound_decision_id=bound.id if bound is not None else None,
        category_version_id=ev.category.id if ev.category else None,
        category_key=ev.category.category_key if ev.category else None,
        category_version=ev.category.version if ev.category else None,
        category_hash=ev.category.content_hash if ev.category else None,
        bound_authority=(bound.bound_authority if bound is not None and bound.bound_authority
                         else ev.bound_authority),
        effective_authority=ev.effective_authority, predicates=ev.predicates,
        boundary=ev.boundary, per_issue=ev.per_issue,
        finding_labels=ev.labels or (bound.finding_labels if bound is not None else {}),
        decision=ev.decision,
        autonomous_release_enabled=settings.autonomous_release_enabled,
        generator_version=generator_version,
        validator_version=validator_version,
        prompt_version=prompt_version,
        input_hash=hash_payload({
            "category": ev.category.content_hash if ev.category else None,
            "plan": [plan.id, plan.run_number, plan.jurisdiction],
            "facts": [[f["fact_id"], f["revision"]] for f in plan.fact_refs],
            "request": hash_payload(plan.question or "")}),
        output_hash=assessment.content_hash(), note=ev.note)
    session.add(row)
    await session.flush()
    ev.receipt_id = row.id
    return ev
