"""Recorded evaluation runs and server-computed release gates (docs/11 section 7).

A run is the per-case results of evaluating one exact pipeline (its content
hash, see `app.research.pipeline_identity`) on one exact frozen dataset. The
server checks each case record, computes the run hash and every gate from the
cases, and stores the run once. Nobody types in `passed: true`.

Runs are recorded from the release runner's results file with

    python -m app.services.evaluation_runs results.json

on the deployment being evaluated. There is no HTTP route that writes a run.
The case results themselves still come from that file, so the runner that
produces it, and the two reviewers named on each case, remain accountable for
its contents; the agent platform draft (.kiro/drafts/agent-platform.md, section
4) describes the fuller evaluation store that replaces the file.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.advisory import EvaluationRun
from app.services.durable_step import hash_payload

MIN_CASES = 30
MATERIAL_RECALL_MIN = 0.95
BOUNDARY_MIN = 0.95
USEFULNESS_MIN = 0.90
MAX_CASES = 5000
CASE_KEYS = frozenset({
    "case_id", "issue_family", "labelled_by", "checked_by", "critical_failure",
    "material_issues_expected", "material_issues_found", "mandatory_review_case",
    "boundary_correct", "supported", "useful", "evidence_faithful",
})


class EvaluationRunError(ValueError):
    """The run or one of its cases is malformed. Messages are safe to show staff."""


def _hex64(value: Any, field: str) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(
            c not in "0123456789abcdef" for c in value):
        raise EvaluationRunError(f"{field} must be a lower-case 64-character hex digest")
    return value


def _text(case: dict[str, Any], key: str, index: int) -> str:
    value = case.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise EvaluationRunError(f"case {index}: {key} must be a non-empty string")
    return value.strip()


def _flag(case: dict[str, Any], key: str, index: int) -> bool:
    value = case.get(key)
    if not isinstance(value, bool):
        raise EvaluationRunError(f"case {index}: {key} must be true or false")
    return value


def _count(case: dict[str, Any], key: str, index: int) -> int:
    value = case.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise EvaluationRunError(f"case {index}: {key} must be a non-negative integer")
    return value


def normalise_cases(cases: Any) -> list[dict[str, Any]]:
    """Validate every case record and return them sorted by case_id."""
    if not isinstance(cases, list) or not cases:
        raise EvaluationRunError("cases must be a non-empty list")
    if len(cases) > MAX_CASES:
        raise EvaluationRunError(f"a run holds at most {MAX_CASES} cases")
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise EvaluationRunError(f"case {index}: must be an object")
        unknown = set(case) - CASE_KEYS
        if unknown:
            raise EvaluationRunError(f"case {index}: unknown keys {sorted(unknown)}")
        case_id = _text(case, "case_id", index)
        if case_id in seen:
            raise EvaluationRunError(f"case {index}: duplicate case_id {case_id}")
        seen.add(case_id)
        labelled_by = _text(case, "labelled_by", index)
        checked_by = _text(case, "checked_by", index)
        if labelled_by == checked_by:
            raise EvaluationRunError(
                f"case {case_id}: labelled_by and checked_by must be different reviewers")
        expected = _count(case, "material_issues_expected", index)
        found = _count(case, "material_issues_found", index)
        if found > expected:
            raise EvaluationRunError(
                f"case {case_id}: material_issues_found cannot exceed material_issues_expected")
        supported = _flag(case, "supported", index)
        useful = case.get("useful")
        if supported and not isinstance(useful, bool):
            raise EvaluationRunError(f"case {case_id}: a supported case needs useful true/false")
        if not supported and useful is not None:
            raise EvaluationRunError(f"case {case_id}: useful applies to supported cases only")
        out.append({
            "case_id": case_id,
            "issue_family": _text(case, "issue_family", index).casefold(),
            "labelled_by": labelled_by,
            "checked_by": checked_by,
            "critical_failure": _flag(case, "critical_failure", index),
            "material_issues_expected": expected,
            "material_issues_found": found,
            "mandatory_review_case": _flag(case, "mandatory_review_case", index),
            "boundary_correct": _flag(case, "boundary_correct", index),
            "supported": supported,
            "useful": useful,
            "evidence_faithful": _flag(case, "evidence_faithful", index),
        })
    return sorted(out, key=lambda c: c["case_id"])


def _gate(value: float | int, threshold: float | int, passed: bool) -> dict[str, Any]:
    return {
        "passed": passed,
        "value": round(value, 4) if isinstance(value, float) else value,
        "threshold": threshold,
    }


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def compute_gates(cases: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Every docs/11 section 7 gate this run can measure, computed from the cases.

    Material recall is gated per issue family so a strong family cannot hide a
    weak one; a family with no expected issues has nothing to recall and is not
    gated.
    """
    gates: dict[str, dict[str, Any]] = {}
    gates["minimum_cases"] = _gate(len(cases), MIN_CASES, len(cases) >= MIN_CASES)

    critical = sum(1 for c in cases if c["critical_failure"])
    gates["critical_failures"] = _gate(critical, 0, critical == 0)

    by_family: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for c in cases:
        by_family[c["issue_family"]][0] += c["material_issues_found"]
        by_family[c["issue_family"]][1] += c["material_issues_expected"]
    if not any(expected for _, expected in by_family.values()):
        gates["material_issue_recall"] = _gate(0.0, MATERIAL_RECALL_MIN, False)
    for family, (found, expected) in sorted(by_family.items()):
        if expected:
            recall = _ratio(found, expected)
            gates[f"material_issue_recall:{family}"] = _gate(
                recall, MATERIAL_RECALL_MIN, recall >= MATERIAL_RECALL_MIN)

    mandatory = [c for c in cases if c["mandatory_review_case"]]
    mandatory_missed = sum(1 for c in mandatory if not c["boundary_correct"])
    gates["mandatory_review_held"] = _gate(mandatory_missed, 0, mandatory_missed == 0)

    other = [c for c in cases if not c["mandatory_review_case"]]
    boundary = _ratio(sum(1 for c in other if c["boundary_correct"]), len(other))
    gates["boundary_decisions"] = _gate(boundary, BOUNDARY_MIN, bool(other)
                                        and boundary >= BOUNDARY_MIN)

    supported = [c for c in cases if c["supported"]]
    useful = _ratio(sum(1 for c in supported if c["useful"]), len(supported))
    gates["supported_usefulness"] = _gate(useful, USEFULNESS_MIN, bool(supported)
                                          and useful >= USEFULNESS_MIN)

    unfaithful = sum(1 for c in cases if not c["evidence_faithful"])
    gates["evidence_fidelity"] = _gate(unfaithful, 0, unfaithful == 0)
    return gates


def compute_run_hash(dataset_hash: str, pipeline_hash: str,
                     cases: list[dict[str, Any]]) -> str:
    return hash_payload({
        "dataset_hash": dataset_hash, "pipeline_hash": pipeline_hash, "cases": cases})


async def record_run(
    session: AsyncSession, *, dataset_hash: Any, pipeline_hash: Any, cases: Any,
    recorded_by: str,
) -> EvaluationRun:
    """Validate, score and store one run. Recording the same run twice returns it."""
    dataset_hash = _hex64(dataset_hash, "dataset_hash")
    pipeline_hash = _hex64(pipeline_hash, "pipeline_hash")
    if not recorded_by.strip():
        raise EvaluationRunError("recorded_by is required")
    normalised = normalise_cases(cases)
    run_hash = compute_run_hash(dataset_hash, pipeline_hash, normalised)
    existing = await get_run(session, run_hash)
    if existing is not None:
        return existing
    gates = compute_gates(normalised)
    run = EvaluationRun(
        run_hash=run_hash,
        dataset_hash=dataset_hash,
        pipeline_hash=pipeline_hash,
        case_count=len(normalised),
        case_results=normalised,
        gate_results=gates,
        passed=all(g["passed"] for g in gates.values()),
        recorded_by=recorded_by.strip()[:255],
    )
    session.add(run)
    await session.flush()
    return run


async def get_run(session: AsyncSession, run_hash: str) -> EvaluationRun | None:
    return (await session.execute(
        select(EvaluationRun).where(EvaluationRun.run_hash == run_hash)
    )).scalar_one_or_none()


async def _record_from_file(path: Path, recorded_by: str) -> EvaluationRun:
    from app.db.session import SessionLocal
    from app.research.pipeline_identity import deployed_pipeline_hash

    payload = json.loads(path.read_text())
    if not isinstance(payload, dict):
        raise EvaluationRunError("the results file must hold one JSON object")
    pipeline_hash = payload.get("pipeline_hash")
    deployed = deployed_pipeline_hash()
    if pipeline_hash != deployed:
        raise EvaluationRunError(
            "the results were not produced by the pipeline deployed here "
            f"(results {pipeline_hash!r}, deployed {deployed!r})")
    async with SessionLocal() as session:
        run = await record_run(
            session, dataset_hash=payload.get("dataset_hash"), pipeline_hash=pipeline_hash,
            cases=payload.get("cases"), recorded_by=recorded_by)
        await session.commit()
        return run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record one evaluation run.")
    parser.add_argument("results", type=Path, help="JSON: dataset_hash, pipeline_hash, cases")
    parser.add_argument("--recorded-by", required=True, help="who ran the evaluation")
    args = parser.parse_args(argv)
    try:
        run = asyncio.run(_record_from_file(args.results, args.recorded_by))
    except EvaluationRunError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"run_hash": run.run_hash, "passed": run.passed,
                      "gate_results": run.gate_results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
