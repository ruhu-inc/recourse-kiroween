"""Harvey LAB (`lab-core` v1.4.0) scoped-deliverable all-pass evaluator & reporting.

Implements Harvey LAB's rubric evaluation rules:
- For each criterion, loads ONLY the deliverables listed in `criterion.deliverables`
  (resolved through `task.deliverables` under `run_dir/output/`).
- Preserves `.docx` tracked insertions (`<w:ins>`), deletions (`<w:del>`), and Word
  comments (`word/comments.xml`) when reading deliverables.
- Missing or empty deliverables immediately receive `"fail"` WITHOUT invoking the judge.
- Evaluates each criterion semantically alongside a hallucination check cross-checked
  against the task's source documents.
- Computes the binary all-pass task score (`1.0` ONLY if every criterion passed AND
  zero material hallucinations were detected, else `0.0`) plus `criterion_pass_rate`.
- Writes `scores_<judge>.json`, static HTML `report.html`, and exports a validated
  `recourse-gate-evidence-v1` record.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.benchmarks.harvey_lab.document_loader import (
    LoadedDocument,
    load_task_documents,
    read_deliverable_text,
)
from app.benchmarks.harvey_lab.runner import load_lab_task
from app.benchmarks.harvey_lab.schema import (
    LAB_CORE_VERSION,
    LabBenchmarkSummary,
    LabCriterion,
    LabCriterionVerdict,
    LabEvalScore,
    LabMetrics,
    LabRunConfig,
    LabRunSummary,
    LabTask,
)
from app.core.config import Settings, get_settings
from app.core.evidence import GateEvidenceRecord
from app.llm.base import ChatMessage, ModelRole
from app.llm.litellm_provider import LiteLLMProvider

logger = logging.getLogger(__name__)

_SAFE_JUDGE_SLUG_RE = re.compile(r"[^a-zA-Z0-9._-]+")


class JudgeCriterionOutput(BaseModel):
    """Structured output returned by the semantic rubric judge for one criterion."""

    model_config = ConfigDict(extra="forbid")

    verdict: Literal["pass", "fail"]
    reasoning: str = Field(min_length=1)
    hallucination_detected: bool = False
    hallucination_notes: str | None = None


@dataclass(frozen=True)
class JudgeEvaluationInput:
    """Scoped input passed to a criterion judge callable."""

    task: LabTask
    criterion: LabCriterion
    deliverable_texts: dict[str, str]
    source_documents: list[LoadedDocument]


JudgeCallable = Callable[[JudgeEvaluationInput], Awaitable[JudgeCriterionOutput]]


def judge_filename_slug(judge_model: str) -> str:
    slug = _SAFE_JUDGE_SLUG_RE.sub("_", judge_model.strip()).strip("_")
    return slug[:96] or "judge"


def _select_source_documents(
    criterion: LabCriterion,
    all_documents: list[LoadedDocument],
) -> list[LoadedDocument]:
    if not criterion.sources:
        return all_documents
    wanted = {s.strip().lower() for s in criterion.sources}
    matched = [
        doc
        for doc in all_documents
        if doc.relative_path.lower() in wanted
        or Path(doc.relative_path).name.lower() in wanted
    ]
    return matched or all_documents


def _build_judge_messages(payload: JudgeEvaluationInput) -> list[ChatMessage]:
    system_prompt = (
        "You are an independent legal benchmark evaluator scoring a single Harvey LAB "
        "rubric criterion. Evaluate strictly and objectively:\n"
        "1. Check ONLY the scoped deliverable(s) provided against `match_criteria`.\n"
        "2. Return verdict='pass' ONLY when the deliverable fully and accurately satisfies "
        "every substantive requirement of `match_criteria`; otherwise return verdict='fail'.\n"
        "3. Cross-check factual assertions, entity names, dates, amounts, and citations in "
        "the deliverable against the provided source documents. Set "
        "hallucination_detected=true if the deliverable fabricates material facts, quotes, "
        "or legal citations unsupported by the sources or law.\n"
        "4. Note that `.docx` deliverables preserve tracked changes as [INSERTED ...] / "
        "[DELETED ...] and Word comments as [COMMENT ...]. Evaluate them accurately.\n"
        "5. Return ONLY JSON matching the requested schema."
    )

    deliverable_blocks = [
        f"=== DELIVERABLE: {filename} ===\n{text}"
        for filename, text in payload.deliverable_texts.items()
    ]
    source_blocks = [
        f"=== SOURCE DOCUMENT: {doc.relative_path} ===\n{doc.content[:30000]}"
        for doc in payload.source_documents
    ]
    user_prompt = "\n\n".join(
        [
            f"TASK TITLE: {payload.task.title}",
            f"WORK TYPE: {payload.task.work_type}",
            f"CRITERION ID: {payload.criterion.id}",
            f"CRITERION TITLE: {payload.criterion.title}",
            f"MATCH CRITERIA:\n{payload.criterion.match_criteria}",
            "SCOPED DELIVERABLES:\n" + "\n\n".join(deliverable_blocks),
            "SOURCE DOCUMENTS FOR HALLUCINATION CROSS-CHECK:\n"
            + ("\n\n".join(source_blocks) if source_blocks else "(No source documents)"),
        ]
    )
    return [
        ChatMessage(role="system", content=system_prompt),
        ChatMessage(role="user", content=user_prompt),
    ]


class HarveyLabEvaluator:
    """Evaluates a completed Harvey LAB run directory against `task.json` criteria."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        judge_model: str | None = None,
        judge_fn: JudgeCallable | None = None,
    ) -> None:
        base_settings = settings or get_settings()
        if judge_model and judge_model.strip():
            self._settings = base_settings.model_copy(
                update={"primary_model": judge_model.strip()}
            )
        else:
            self._settings = base_settings
        self._judge_fn = judge_fn

    @property
    def judge_model(self) -> str:
        return self._settings.primary_model

    async def _invoke_judge(self, payload: JudgeEvaluationInput) -> JudgeCriterionOutput:
        if self._judge_fn is not None:
            return await self._judge_fn(payload)
        provider = LiteLLMProvider(self._settings)
        return await provider.complete_structured(
            _build_judge_messages(payload),
            JudgeCriterionOutput,
            role=ModelRole.PRIMARY,
            temperature=0.0,
        )

    async def evaluate(
        self,
        *,
        task_dir: Path,
        run_dir: Path,
    ) -> LabEvalScore:
        resolved_task_dir = task_dir.resolve()
        resolved_run_dir = run_dir.resolve()
        task = load_lab_task(resolved_task_dir)
        config = LabRunConfig.model_validate_json(
            (resolved_run_dir / "config.json").read_text(encoding="utf-8")
        )
        metrics: LabMetrics | None = None
        metrics_path = resolved_run_dir / "metrics.json"
        if metrics_path.is_file():
            metrics = LabMetrics.model_validate_json(metrics_path.read_text(encoding="utf-8"))

        output_dir = (resolved_run_dir / "output").resolve()
        all_source_docs = load_task_documents(resolved_task_dir)

        verdicts: list[LabCriterionVerdict] = []
        for criterion in task.criteria:
            checked_filenames: list[str] = []
            missing_or_empty: list[str] = []
            scoped_deliverables: dict[str, str] = {}

            for ref in criterion.deliverables:
                filename = task.resolve_deliverable_filename(ref)
                checked_filenames.append(filename)
                target = (output_dir / filename).resolve()
                try:
                    target.relative_to(output_dir)
                except ValueError:
                    missing_or_empty.append(filename)
                    continue

                if not target.is_file():
                    missing_or_empty.append(filename)
                    continue

                try:
                    text = read_deliverable_text(target)
                except Exception:
                    missing_or_empty.append(filename)
                    continue

                if not text.strip():
                    missing_or_empty.append(filename)
                    continue
                scoped_deliverables[filename] = text

            if missing_or_empty:
                # Harvey LAB invariant: fail immediately WITHOUT invoking the judge.
                verdicts.append(
                    LabCriterionVerdict(
                        criterion_id=criterion.id,
                        title=criterion.title,
                        verdict="fail",
                        reasoning=(
                            "Required deliverable file(s) missing or empty: "
                            f"{', '.join(missing_or_empty)}. Marked fail without judge invocation."
                        ),
                        hallucination_detected=False,
                        hallucination_notes=None,
                        deliverables_checked=checked_filenames,
                        missing_or_empty_deliverables=missing_or_empty,
                        judge_invoked=False,
                    )
                )
                continue

            scoped_sources = _select_source_documents(criterion, all_source_docs)
            judge_out = await self._invoke_judge(
                JudgeEvaluationInput(
                    task=task,
                    criterion=criterion,
                    deliverable_texts=scoped_deliverables,
                    source_documents=scoped_sources,
                )
            )
            verdicts.append(
                LabCriterionVerdict(
                    criterion_id=criterion.id,
                    title=criterion.title,
                    verdict=judge_out.verdict,
                    reasoning=judge_out.reasoning,
                    hallucination_detected=judge_out.hallucination_detected,
                    hallucination_notes=judge_out.hallucination_notes,
                    deliverables_checked=checked_filenames,
                    missing_or_empty_deliverables=[],
                    judge_invoked=True,
                )
            )

        passed_criteria = sum(1 for v in verdicts if v.verdict == "pass")
        total_criteria = len(verdicts)
        hallucination_count = sum(1 for v in verdicts if v.hallucination_detected)
        material_hallucination = hallucination_count > 0
        all_passed = (passed_criteria == total_criteria) and not material_hallucination
        binary_score = 1.0 if all_passed else 0.0
        pass_rate = round(passed_criteria / total_criteria, 6)

        eval_score = LabEvalScore(
            run_id=config.run_id,
            task_id=config.task_id,
            task_title=task.title,
            work_type=task.work_type,
            judge_model=self.judge_model,
            evaluated_at=datetime.now(UTC),
            score=binary_score,
            all_passed=all_passed,
            passed_criteria=passed_criteria,
            total_criteria=total_criteria,
            criterion_pass_rate=pass_rate,
            hallucination_count=hallucination_count,
            material_hallucination_detected=material_hallucination,
            criteria=verdicts,
        )

        scores_filename = f"scores_{judge_filename_slug(self.judge_model)}.json"
        (resolved_run_dir / scores_filename).write_text(
            eval_score.model_dump_json(indent=2),
            encoding="utf-8",
        )
        report_html = render_report_html(config=config, metrics=metrics, score=eval_score)
        (resolved_run_dir / "report.html").write_text(report_html, encoding="utf-8")
        return eval_score


async def evaluate_run(
    *,
    task_dir: Path,
    run_dir: Path,
    settings: Settings | None = None,
    judge_model: str | None = None,
    judge_fn: JudgeCallable | None = None,
) -> LabEvalScore:
    """Convenience entry point to evaluate a Harvey LAB run directory."""
    evaluator = HarveyLabEvaluator(
        settings=settings,
        judge_model=judge_model,
        judge_fn=judge_fn,
    )
    return await evaluator.evaluate(task_dir=task_dir, run_dir=run_dir)


def render_report_html(
    *,
    config: LabRunConfig,
    metrics: LabMetrics | None,
    score: LabEvalScore,
) -> str:
    """Render a self-contained static HTML evaluation report (strictly HTML-escaped)."""
    esc = html.escape
    status_label = "PASS (1.0)" if score.all_passed else "FAIL (0.0)"
    status_class = "pass" if score.all_passed else "fail"

    rows_html: list[str] = []
    for item in score.criteria:
        badge_class = "pass" if item.verdict == "pass" else "fail"
        hallucination_cell = (
            f"YES — {esc(item.hallucination_notes or 'material unsupported claim')}"
            if item.hallucination_detected
            else "No"
        )
        deliverables_cell = ", ".join(esc(name) for name in item.deliverables_checked)
        rows_html.append(
            "<tr>"
            f"<td><code>{esc(item.criterion_id)}</code></td>"
            f"<td>{esc(item.title)}</td>"
            f"<td>{deliverables_cell}</td>"
            f"<td><span class=\"badge {badge_class}\">{esc(item.verdict.upper())}</span></td>"
            f"<td>{'Yes' if item.judge_invoked else 'Skipped (missing/empty)'}</td>"
            f"<td>{hallucination_cell}</td>"
            f"<td>{esc(item.reasoning)}</td>"
            "</tr>"
        )

    tokens_str = str(metrics.tokens_used) if metrics else "n/a"
    latency_str = f"{metrics.latency_ms} ms" if metrics else "n/a"
    cost_str = f"${metrics.cost_usd_nanos / 1_000_000_000:.6f}" if metrics else "n/a"

    return (
        "<!DOCTYPE html>\n"
        "<html lang=\"en\">\n"
        "<head>\n"
        "<meta charset=\"utf-8\">\n"
        f"<title>Harvey LAB Report — {esc(score.task_id)}</title>\n"
        "<style>"
        "body{font-family:system-ui,-apple-system,sans-serif;margin:2rem;color:#111;max-width:1100px}"
        "h1,h2{margin-bottom:0.4rem}"
        ".meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:0.75rem;"
        "margin:1rem 0;padding:1rem;background:#f6f7f9;border-radius:8px}"
        ".badge{display:inline-block;padding:0.2rem 0.55rem;border-radius:4px;font-weight:700;"
        "font-size:0.85rem}"
        ".pass{background:#dcfce7;color:#166534}"
        ".fail{background:#fee2e2;color:#991b1b}"
        "table{width:100%;border-collapse:collapse;margin-top:1rem;font-size:0.92rem}"
        "th,td{border:1px solid #d1d5db;padding:0.55rem;text-align:left;vertical-align:top}"
        "th{background:#f3f4f6}"
        ".notice{margin-top:1.5rem;font-size:0.85rem;color:#4b5563}"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        f"<h1>Harvey LAB Evaluation Report: {esc(score.task_title)}</h1>\n"
        f"<p>Task ID: <code>{esc(score.task_id)}</code> &middot; "
        f"Run ID: <code>{esc(score.run_id)}</code> &middot; "
        f"Work Type: <code>{esc(score.work_type)}</code> "
        f"(&rarr; <code>{esc(config.recourse_task_type)}</code>)</p>\n"
        "<div class=\"meta\">\n"
        f"<div><strong>Task Score (All-Pass):</strong> "
        f"<span class=\"badge {status_class}\">{esc(status_label)}</span></div>\n"
        f"<div><strong>Criterion Pass Rate:</strong> "
        f"{score.passed_criteria}/{score.total_criteria} "
        f"({score.criterion_pass_rate * 100:.1f}%)</div>\n"
        f"<div><strong>Hallucinations Detected:</strong> {score.hallucination_count}</div>\n"
        f"<div><strong>Agent Model:</strong> <code>{esc(config.model)}</code></div>\n"
        f"<div><strong>Judge Model:</strong> <code>{esc(score.judge_model)}</code></div>\n"
        f"<div><strong>Tokens / Latency / Cost:</strong> "
        f"{esc(tokens_str)} / {esc(latency_str)} / {esc(cost_str)}</div>\n"
        "</div>\n"
        "<h2>Rubric Criteria</h2>\n"
        "<table>\n"
        "<thead><tr>"
        "<th>ID</th><th>Title</th><th>Deliverables</th><th>Verdict</th>"
        "<th>Judge Invoked</th><th>Hallucination</th><th>Reasoning</th>"
        "</tr></thead>\n"
        f"<tbody>{''.join(rows_html)}</tbody>\n"
        "</table>\n"
        "<p class=\"notice\">Harvey LAB (lab-core "
        f"{esc(config.lab_core_version)}) diagnostic report. All-pass binary scoring requires "
        "every criterion to pass with zero material hallucinations. Diagnostic benchmark results "
        "do not replace Recourse release gates or authorize live legal advice.</p>\n"
        "</body>\n"
        "</html>\n"
    )


def export_gate_evidence(
    *,
    run_dir: Path,
    config: LabRunConfig,
    metrics: LabMetrics | None,
    score: LabEvalScore,
    checked_by: str = "harvey-lab-cli",
    kind: Literal["local", "live"] = "local",
    region: str = "local",
    command: str | None = None,
) -> GateEvidenceRecord:
    """Build a `recourse-gate-evidence-v1` record summarizing a Harvey LAB evaluation run."""
    digest_input = json.dumps(
        {
            "run_id": config.run_id,
            "task_id": config.task_id,
            "model": config.model,
            "judge_model": score.judge_model,
            "score": score.score,
            "passed_criteria": score.passed_criteria,
            "total_criteria": score.total_criteria,
            "hallucination_count": score.hallucination_count,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    source_sha256 = hashlib.sha256(digest_input).hexdigest()

    error_class: str | None = None
    if not score.all_passed:
        error_class = (
            "hallucination_detected"
            if score.material_hallucination_detected
            else "rubric_criterion_failed"
        )

    scores_file = f"scores_{judge_filename_slug(score.judge_model)}.json"
    effective_command = (
        command
        or f"python -m app.benchmarks.harvey_lab --task {config.task_id} --evaluate"
    )
    return GateEvidenceRecord(
        date=score.evaluated_at.date(),
        scope=(
            f"Harvey LAB diagnostic benchmark ({config.task_id}, "
            f"work_type={config.work_type}->{config.recourse_task_type})"
        ),
        boundaries={
            "deployed": False,
            "live": False if kind == "local" else True,
            "live_access_verified": False,
            "legal_quality_validated": False,
            "release_authorized": False,
            "benchmark": "harvey-lab",
            "lab_core_version": config.lab_core_version,
            "task_id": config.task_id,
            "work_type": config.work_type,
            "recourse_task_type": config.recourse_task_type,
            "score": score.score,
            "all_passed": score.all_passed,
            "passed_criteria": score.passed_criteria,
            "total_criteria": score.total_criteria,
            "criterion_pass_rate": score.criterion_pass_rate,
            "hallucination_count": score.hallucination_count,
            "tokens_used": metrics.tokens_used if metrics else None,
        },
        kind=kind,
        check="harvey_lab_benchmark",
        command=effective_command,
        resource_id=f"harvey-lab:{config.task_id}" if kind == "live" else None,
        region=region,
        outcome="pass" if score.all_passed else "fail",
        error_class=error_class,
        redactions=[
            "matter documents, instructions, deliverable bodies, and judge reasoning omitted",
            "provider credentials and API keys omitted",
        ],
        commit=config.git_commit,
        source_sha256=source_sha256,
        gate="harvey-lab-diagnostic",
        build={
            "git_sha": config.git_commit or "unrecorded",
            "model": config.model,
            "judge_model": score.judge_model,
        },
        checked_at=score.evaluated_at,
        checked_by=checked_by,
        datasets=[
            {
                "name": "harvey-lab",
                "version": config.lab_core_version,
                "task_id": config.task_id,
            }
        ],
        artifacts=[
            f"{run_dir.name}/config.json",
            f"{run_dir.name}/metrics.json",
            f"{run_dir.name}/{scores_file}",
            f"{run_dir.name}/report.html",
        ],
        stale_if=[
            "PRIMARY_MODEL",
            "EU_US_LEGAL_ADAPTERS_ENABLED",
            "WEB_GROUNDING_ENABLED",
            f"harvey-lab:{config.task_id}",
        ],
    )


def _latest_score_for_run(run_dir: Path) -> LabEvalScore | None:
    score_files = sorted(run_dir.glob("scores_*.json"))
    parsed: list[LabEvalScore] = []
    for path in score_files:
        try:
            parsed.append(LabEvalScore.model_validate_json(path.read_text(encoding="utf-8")))
        except Exception as exc:
            logger.debug("Skipping unreadable Harvey LAB score file (%s)", type(exc).__name__)
            continue
    if not parsed:
        return None
    return max(parsed, key=lambda item: item.evaluated_at)


def summarize_results_dir(results_dir: Path) -> LabBenchmarkSummary:
    """Summarize recorded local Harvey LAB runs without exposing raw matter text or PII."""
    if not results_dir.is_dir():
        return LabBenchmarkSummary(
            benchmark="harvey-lab",
            lab_core_version=LAB_CORE_VERSION,
            status="not_run",
            total_runs=0,
            evaluated_runs=0,
            passed_runs=0,
            task_pass_rate=None,
            mean_criterion_pass_rate=None,
            total_hallucinations=0,
            latest_run_at=None,
            runs=[],
        )

    runs: list[LabRunSummary] = []
    for entry in sorted(results_dir.iterdir()):
        if not entry.is_dir():
            continue
        config_path = entry / "config.json"
        if not config_path.is_file():
            continue
        try:
            config = LabRunConfig.model_validate_json(config_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.debug("Skipping unreadable Harvey LAB config file (%s)", type(exc).__name__)
            continue

        metrics: LabMetrics | None = None
        metrics_path = entry / "metrics.json"
        if metrics_path.is_file():
            try:
                metrics = LabMetrics.model_validate_json(metrics_path.read_text(encoding="utf-8"))
            except Exception:
                metrics = None

        score = _latest_score_for_run(entry)
        runs.append(
            LabRunSummary(
                run_id=config.run_id,
                task_id=config.task_id,
                work_type=config.work_type,
                recourse_task_type=config.recourse_task_type,
                model=config.model,
                use_grounding=config.use_grounding,
                started_at=config.started_at,
                finished_cleanly=metrics.finished_cleanly if metrics else None,
                finish_reason=metrics.finish_reason if metrics else None,
                tokens_used=metrics.tokens_used if metrics else None,
                cost_usd_nanos=metrics.cost_usd_nanos if metrics else None,
                latency_ms=metrics.latency_ms if metrics else None,
                deliverables_count=len(metrics.deliverables_produced) if metrics else 0,
                evaluated=score is not None,
                judge_model=score.judge_model if score else None,
                score=score.score if score else None,
                all_passed=score.all_passed if score else None,
                passed_criteria=score.passed_criteria if score else None,
                total_criteria=score.total_criteria if score else None,
                criterion_pass_rate=score.criterion_pass_rate if score else None,
                hallucination_count=score.hallucination_count if score else None,
            )
        )

    if not runs:
        return LabBenchmarkSummary(
            benchmark="harvey-lab",
            lab_core_version=LAB_CORE_VERSION,
            status="not_run",
            total_runs=0,
            evaluated_runs=0,
            passed_runs=0,
            task_pass_rate=None,
            mean_criterion_pass_rate=None,
            total_hallucinations=0,
            latest_run_at=None,
            runs=[],
        )

    runs.sort(key=lambda item: item.started_at, reverse=True)
    evaluated = [item for item in runs if item.evaluated and item.score is not None]
    passed = [item for item in evaluated if item.all_passed is True]
    total_hallucinations = sum(item.hallucination_count or 0 for item in evaluated)

    task_pass_rate: float | None = None
    mean_criterion_rate: float | None = None
    status: Literal["not_run", "recorded", "evaluated"] = "recorded"
    if evaluated:
        status = "evaluated"
        task_pass_rate = round(len(passed) / len(evaluated), 6)
        rates = [
            item.criterion_pass_rate
            for item in evaluated
            if item.criterion_pass_rate is not None
        ]
        if rates:
            mean_criterion_rate = round(sum(rates) / len(rates), 6)

    return LabBenchmarkSummary(
        benchmark="harvey-lab",
        lab_core_version=LAB_CORE_VERSION,
        status=status,
        total_runs=len(runs),
        evaluated_runs=len(evaluated),
        passed_runs=len(passed),
        task_pass_rate=task_pass_rate,
        mean_criterion_pass_rate=mean_criterion_rate,
        total_hallucinations=total_hallucinations,
        latest_run_at=runs[0].started_at,
        runs=runs,
    )
