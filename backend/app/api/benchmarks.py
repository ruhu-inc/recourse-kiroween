"""Operator-only benchmark summary API for Harvey LAB local evaluation runs.

Access control:
- Unauthenticated requests receive 401 via `get_principal`.
- Authenticated non-operators receive 404 (no endpoint enumeration).
- Responses return strictly sanitized run metadata and aggregate scores with zero
  raw matter documents, deliverable text, judge reasoning, or PII.
- Reports an honest `not_run` status whenever no local benchmark runs exist.
"""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Depends

from app.benchmarks.harvey_lab.evaluator import summarize_results_dir
from app.benchmarks.harvey_lab.schema import LabBenchmarkSummary
from app.core.auth import Principal, get_principal
from app.core.problem import not_found

router = APIRouter(prefix="/v1/operator/benchmarks", tags=["operator"])

_DEFAULT_RESULTS_DIR = Path(__file__).resolve().parents[2] / "results" / "harvey-lab"


def get_harvey_lab_results_dir() -> Path:
    """Resolve the local directory storing Harvey LAB benchmark run folders."""
    configured = os.environ.get("HARVEY_LAB_RESULTS_DIR", "").strip()
    return Path(configured) if configured else _DEFAULT_RESULTS_DIR


@router.get("/harvey-lab", response_model=LabBenchmarkSummary)
async def get_harvey_lab_benchmark_summary(
    principal: Principal = Depends(get_principal),
    results_dir: Path = Depends(get_harvey_lab_results_dir),
) -> LabBenchmarkSummary:
    """Return sanitized summaries of recorded local Harvey LAB benchmark runs."""
    if not principal.is_operator:
        raise not_found()
    return summarize_results_dir(results_dir)
