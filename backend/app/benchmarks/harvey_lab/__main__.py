"""CLI entry point for running and evaluating Harvey LAB tasks against Recourse.

Usage:
    python -m app.benchmarks.harvey_lab --task-dir /path/to/task --results-dir results --evaluate
    python -m app.benchmarks.harvey_lab --lab-root "$LAB_ROOT" --task <task-id> --use-grounding
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.benchmarks.harvey_lab.evaluator import (
    JudgeCallable,
    evaluate_run,
    export_gate_evidence,
)
from app.benchmarks.harvey_lab.runner import (
    CompletionCallable,
    resolve_task_dir,
    run_harvey_lab_task,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.benchmarks.harvey_lab",
        description="Run and score Recourse on Harvey LAB (lab-core v1.4.0) legal agent tasks.",
    )
    parser.add_argument(
        "--task-dir",
        type=Path,
        default=None,
        help="Path to a Harvey LAB task directory containing task.json and documents/.",
    )
    parser.add_argument(
        "--lab-root",
        type=Path,
        default=None,
        help="Path to a local checkout of harveyai/harvey-labs (use with --task).",
    )
    parser.add_argument(
        "--task",
        dest="task_id",
        type=str,
        default=None,
        help="Task identifier under --lab-root (e.g. assess-breach-notification-...).",
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=Path(os.environ.get("HARVEY_LAB_RESULTS_DIR", "results/harvey-lab")),
        help="Directory where run folders (<run-id>/) are written.",
    )
    parser.add_argument(
        "--run-id",
        type=str,
        default=None,
        help="Optional explicit run identifier.",
    )
    parser.add_argument(
        "--evaluate",
        action="store_true",
        help="Run the scoped-deliverable all-pass rubric judge and emit report.html.",
    )
    parser.add_argument(
        "--use-grounding",
        action="store_true",
        help="Enable minimized EU/US/UK legal research for research/analyze tasks.",
    )
    parser.add_argument(
        "--include-web-grounding",
        action="store_true",
        help="Also query Vertex/Gemini Google Search Grounding when enabled in config.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Override Recourse primary model string (e.g. vertex_ai/gemini-2.5-pro).",
    )
    parser.add_argument(
        "--judge-model",
        type=str,
        default=None,
        help="Override judge model string when --evaluate is set (defaults to --model/config).",
    )
    parser.add_argument(
        "--export-gate-evidence",
        type=Path,
        default=None,
        help="Optional path to write a recourse-gate-evidence-v1 JSON record after --evaluate.",
    )
    return parser


async def run_cli_async(
    argv: Sequence[str] | None = None,
    *,
    completion_fn: CompletionCallable | None = None,
    judge_fn: JudgeCallable | None = None,
) -> dict[str, Any]:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    task_dir = resolve_task_dir(
        task_dir=args.task_dir,
        lab_root=args.lab_root,
        task_id=args.task_id,
    )
    run_result = await run_harvey_lab_task(
        task_dir=task_dir,
        results_dir=args.results_dir,
        model_override=args.model,
        run_id=args.run_id,
        use_grounding=args.use_grounding,
        include_web_grounding=args.include_web_grounding,
        completion_fn=completion_fn,
    )

    summary: dict[str, Any] = {
        "run_id": run_result.config.run_id,
        "task_id": run_result.config.task_id,
        "work_type": run_result.config.work_type,
        "recourse_task_type": run_result.config.recourse_task_type,
        "run_dir": str(run_result.run_dir),
        "finished_cleanly": run_result.metrics.finished_cleanly,
        "finish_reason": run_result.metrics.finish_reason,
        "deliverables_produced": run_result.metrics.deliverables_produced,
        "tokens_used": run_result.metrics.tokens_used,
        "latency_ms": run_result.metrics.latency_ms,
    }

    if args.evaluate:
        score = await evaluate_run(
            task_dir=task_dir,
            run_dir=run_result.run_dir,
            judge_model=args.judge_model or args.model,
            judge_fn=judge_fn,
        )
        summary["evaluation"] = {
            "judge_model": score.judge_model,
            "score": score.score,
            "all_passed": score.all_passed,
            "passed_criteria": score.passed_criteria,
            "total_criteria": score.total_criteria,
            "criterion_pass_rate": score.criterion_pass_rate,
            "hallucination_count": score.hallucination_count,
            "report_html": str(run_result.run_dir / "report.html"),
        }
        if args.export_gate_evidence is not None:
            record = export_gate_evidence(
                run_dir=run_result.run_dir,
                config=run_result.config,
                metrics=run_result.metrics,
                score=score,
            )
            args.export_gate_evidence.parent.mkdir(parents=True, exist_ok=True)
            args.export_gate_evidence.write_text(
                record.model_dump_json(by_alias=True, indent=2),
                encoding="utf-8",
            )
            summary["gate_evidence_path"] = str(args.export_gate_evidence)

    return summary


def main(argv: Sequence[str] | None = None) -> int:
    try:
        summary = asyncio.run(run_cli_async(argv))
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
