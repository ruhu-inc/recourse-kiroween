"""Verify the frozen GPU runs and add explicitly post-hoc answer-content diagnostics."""

from __future__ import annotations

import hashlib
import json
import statistics
from collections import defaultdict
from pathlib import Path

from corpus import ROOT, load_cases
from evaluate import coverage_report, load_capture, normal, score, summarize


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def content_matches(case: dict, prediction: str) -> bool:
    """Diagnostic only: ignore structure/status/citations, accepting scalar/null answers.

    Defined after inspecting the primary outputs. It does not replace the frozen scorer.
    A literal string 'null' is treated as abstention, and numeric scalars as answer text.
    """
    try:
        value = json.loads(prediction)
    except ValueError:
        value = prediction.strip()
    if isinstance(value, dict):
        if "answer" not in value:
            return False
        value = value["answer"]
    if isinstance(value, (list, dict, bool)):
        return False
    if isinstance(value, str) and value.strip().casefold() == "null":
        value = None
    expected = case["expected"]["answer"]
    if expected is None:
        return value is None
    return value is not None and normal(str(value)) == normal(expected)


def verify_prediction(case: dict, packet: dict, row: dict) -> None:
    if row.get("error") or row.get("score") is None:
        raise ValueError("incomplete prediction")
    if row["snapshot_hash"] != packet["snapshot_hash"] or row["split"] != case["split"]:
        raise ValueError("prediction snapshot or split changed")
    measured = score(case, packet, row["prediction"])
    if row["finish_reason"] == "length":
        measured["passed"] = False
    if measured != row["score"]:
        raise ValueError("recorded score disagrees with frozen scorer")
    if not 0 <= row["output_tokens"] <= 256 or row["decoder_prompt_positions"] + 256 > 8192:
        raise ValueError("generation bounds exceeded")


def analyze() -> dict:
    cases = {case["id"]: case for case in load_cases()}
    capture = load_capture()
    packets = {row["case_id"]: row for row in capture["records"]}
    lock = json.loads((ROOT / "upstream.lock.json").read_text())
    model_manifest = ROOT / "results/gpu_artifact_inventory.json"
    models = json.loads(model_manifest.read_text())
    if models["upstream_revision"] != lock["revision"]:
        raise ValueError("upstream revision changed")
    for name, ref in lock["models"].items():
        if any(models["models"][name][key] != ref[key] for key in ("repository", "revision")):
            raise ValueError("model reference changed")
    unavailable = {
        row["case_id"]
        for row in coverage_report(capture)["rows"]
        if row["arm"] == "recourse" and row["required_fragments_available"] is False
    }
    all_rows, runs, seen = [], [], set()
    for run in sorted((ROOT / "results/runs").iterdir()):
        config = json.loads((run / "config.json").read_text())
        runtime = json.loads((run / "runtime.json").read_text())
        summary = json.loads((run / "summary.json").read_text())
        if summary["status"] != "complete" or summary["exit_code"] != 0:
            raise ValueError("GPU run is incomplete")
        for key, path in {
            "case_file_sha256": ROOT / "data/cases.jsonl",
            "capture_sha256": ROOT / "results/current_context.json",
            "upstream_lock_sha256": ROOT / "upstream.lock.json",
        }.items():
            if config[key] != sha(path):
                raise ValueError(f"run inputs changed: {key}")
        if runtime["model_manifest_sha256"] != sha(model_manifest):
            raise ValueError("downloaded model inventory changed")
        if config["max_output_tokens"] != 256 or config["context_positions"] != 8192:
            raise ValueError("protocol budgets changed")
        rows = [json.loads(line) for line in (run / "predictions.jsonl").read_text().splitlines()]
        if len(rows) != 36 or summarize(rows) != summary["model_quality_scores"]:
            raise ValueError("GPU summary changed")
        for row in rows:
            key = (row["case_id"], row["arm"])
            if key in seen or row["arm"] not in ("recourse", "long_context", "memorilla"):
                raise ValueError("duplicate prediction or unknown arm")
            seen.add(key)
            case = cases[row["case_id"]]
            if case["split"] != config["split"]:
                raise ValueError("run split changed")
            packet = packets[case["id"]][
                "long_context" if row["arm"] == "memorilla" else row["arm"]
            ]
            verify_prediction(case, packet, row)
        all_rows.extend(rows)
        runs.append(
            dict(
                id=run.name,
                split=config["split"],
                initialization_seconds=runtime["initialization_seconds"],
                memory_tokens=runtime["memory_tokens"],
                predictions_sha256=sha(run / "predictions.jsonl"),
            )
        )
    expected_keys = {
        (case, arm) for case in cases for arm in ("recourse", "long_context", "memorilla")
    }
    if seen != expected_keys:
        raise ValueError("comparison does not cover every case and arm exactly once")
    groups = defaultdict(list)
    for row in all_rows:
        groups[(row["split"], row["arm"])].append(row)
    diagnostics = []
    for (split, arm), rows in sorted(groups.items()):
        missing = [r for r in rows if r["case_id"] in unavailable]
        diagnostics.append(
            dict(
                split=split,
                arm=arm,
                cases=len(rows),
                schema_compliant=sum(r["score"]["valid_json"] for r in rows),
                content_only_matches=sum(
                    content_matches(cases[r["case_id"]], r["prediction"]) for r in rows
                ),
                old_history_cases=len(missing),
                old_history_content_matches=sum(
                    content_matches(cases[r["case_id"]], r["prediction"]) for r in missing
                ),
                median_prompt_positions=statistics.median(
                    r["decoder_prompt_positions"] for r in rows
                ),
                median_output_tokens=statistics.median(r["output_tokens"] for r in rows),
                median_total_seconds=statistics.median(r["elapsed_seconds"] for r in rows),
                median_decoder_seconds=statistics.median(r["decoder_seconds"] for r in rows),
            )
        )
    return dict(
        status="complete",
        model_inference_performed=True,
        verified_predictions=len(all_rows),
        runs=runs,
        primary_metrics=summarize(all_rows),
        post_hoc_diagnostics=diagnostics,
        diagnostic_note="Answer-content matching was added after viewing outputs; it ignores schema, status and evidence IDs and coerces literal null/numeric scalars. Primary scores are unchanged.",
        latency_note="Observed greedy completions have different lengths. Memorilla median output is two tokens; these times do not establish a quality-matched speedup.",
    )


if __name__ == "__main__":
    report = analyze()
    (ROOT / "results/comparison.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
