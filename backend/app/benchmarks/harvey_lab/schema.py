"""Strict Pydantic schemas for the Harvey LAB (`lab-core` v1.4.0) benchmark integration."""
from __future__ import annotations

from datetime import datetime
from pathlib import PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

LAB_CORE_VERSION = "1.4.0"

LabWorkType = Literal["analyze", "draft", "review", "research"]
RecourseTaskType = Literal["document_review", "drafting", "bulk_review", "legal_research"]

WORK_TYPE_TO_TASK_TYPE: dict[LabWorkType, RecourseTaskType] = {
    "analyze": "document_review",
    "draft": "drafting",
    "review": "bulk_review",
    "research": "legal_research",
}


def _validate_safe_relpath(raw: str, *, field_name: str) -> str:
    value = raw.strip()
    if not value:
        raise ValueError(f"{field_name} must not be empty")
    if value.startswith("/") or "\\" in value:
        raise ValueError(f"{field_name} must be a relative POSIX path")
    parts = PurePosixPath(value).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"{field_name} must not contain path traversal segments")
    return value


class LabCriterion(BaseModel):
    """Single rubric criterion inside a Harvey LAB `task.json`."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=512)
    match_criteria: str = Field(min_length=1)
    deliverables: list[str] = Field(min_length=1)
    sources: list[str] = Field(default_factory=list)

    @field_validator("sources", mode="before")
    @classmethod
    def _coerce_none_sources(cls, value: Any) -> Any:
        return [] if value is None else value

    @field_validator("deliverables")
    @classmethod
    def _validate_deliverables(cls, items: list[str]) -> list[str]:
        cleaned = [item.strip() for item in items]
        if any(not item for item in cleaned):
            raise ValueError("criterion deliverables must contain non-empty names")
        return cleaned

    @field_validator("sources")
    @classmethod
    def _validate_sources(cls, items: list[str]) -> list[str]:
        return [_validate_safe_relpath(item, field_name="criterion.sources") for item in items]


class LabTask(BaseModel):
    """Harvey LAB `task.json` specification (`lab-core` v1.4.0)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=512)
    instructions: str = Field(min_length=1)
    work_type: LabWorkType
    deliverables: dict[str, str] = Field(min_length=1)
    criteria: list[LabCriterion] = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)

    @field_validator("tags", mode="before")
    @classmethod
    def _coerce_none_tags(cls, value: Any) -> Any:
        return [] if value is None else value

    @field_validator("deliverables")
    @classmethod
    def _validate_deliverable_map(cls, mapping: dict[str, str]) -> dict[str, str]:
        validated: dict[str, str] = {}
        for canonical_name, filename in mapping.items():
            key = canonical_name.strip()
            if not key:
                raise ValueError("deliverable canonical name must not be empty")
            validated[key] = _validate_safe_relpath(filename, field_name=f"deliverables[{key!r}]")
        return validated

    @model_validator(mode="after")
    def _validate_task_integrity(self) -> LabTask:
        seen_ids: set[str] = set()
        valid_names = set(self.deliverables.keys()) | set(self.deliverables.values())
        for criterion in self.criteria:
            if criterion.id in seen_ids:
                raise ValueError(f"duplicate criterion id: {criterion.id!r}")
            seen_ids.add(criterion.id)
            for ref in criterion.deliverables:
                if ref not in valid_names:
                    raise ValueError(
                        f"criterion {criterion.id!r} references unknown deliverable {ref!r}"
                    )
        return self

    @property
    def recourse_task_type(self) -> RecourseTaskType:
        return WORK_TYPE_TO_TASK_TYPE[self.work_type]

    def resolve_deliverable_filename(self, reference: str) -> str:
        """Resolve a canonical deliverable key (or exact filename) to its output filename."""
        if reference in self.deliverables:
            return self.deliverables[reference]
        if reference in self.deliverables.values():
            return reference
        raise KeyError(f"unknown deliverable reference: {reference!r}")


class LabRunConfig(BaseModel):
    """Metadata emitted to `results/<run-id>/config.json`."""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=128)
    task_id: str = Field(min_length=1, max_length=256)
    task_title: str = Field(min_length=1, max_length=512)
    work_type: LabWorkType
    recourse_task_type: RecourseTaskType
    lab_core_version: str = Field(default=LAB_CORE_VERSION, min_length=1, max_length=32)
    model: str = Field(min_length=1, max_length=256)
    use_grounding: bool = False
    include_web_grounding: bool = False
    jurisdictions: list[str] = Field(default_factory=list)
    expected_deliverables: dict[str, str] = Field(default_factory=dict)
    source_documents: list[str] = Field(default_factory=list)
    started_at: datetime
    git_commit: str | None = Field(default=None, max_length=64)


class LabMetrics(BaseModel):
    """Execution telemetry emitted to `results/<run-id>/metrics.json`."""

    model_config = ConfigDict(extra="forbid")

    finish_reason: str = Field(min_length=1, max_length=128)
    finished_cleanly: bool
    finish_called: bool
    finish_summary: str
    tokens_used: int = Field(ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd_nanos: int = Field(default=0, ge=0)
    latency_ms: int = Field(ge=0)
    deliverables_produced: list[str] = Field(default_factory=list)
    model_calls: int = Field(default=0, ge=0)
    grounding_hits_count: int = Field(default=0, ge=0)
    grounding_status: Literal[
        "not_requested", "completed", "disabled", "skipped_work_type"
    ] = "not_requested"


class LabCriterionVerdict(BaseModel):
    """Judge verdict for a single Harvey LAB rubric criterion."""

    model_config = ConfigDict(extra="forbid")

    criterion_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=512)
    verdict: Literal["pass", "fail"]
    reasoning: str = Field(min_length=1)
    hallucination_detected: bool = False
    hallucination_notes: str | None = None
    deliverables_checked: list[str] = Field(default_factory=list)
    missing_or_empty_deliverables: list[str] = Field(default_factory=list)
    judge_invoked: bool = True

    @model_validator(mode="after")
    def _validate_missing_deliverable_invariant(self) -> LabCriterionVerdict:
        if self.missing_or_empty_deliverables:
            if self.verdict != "fail":
                raise ValueError("criterion with missing or empty deliverables must fail")
            if self.judge_invoked:
                raise ValueError("missing or empty deliverables must fail without calling judge")
        return self


class LabEvalScore(BaseModel):
    """Harvey LAB all-pass binary task evaluation emitted to `scores_<judge>.json`."""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=128)
    task_id: str = Field(min_length=1, max_length=256)
    task_title: str = Field(min_length=1, max_length=512)
    work_type: LabWorkType
    judge_model: str = Field(min_length=1, max_length=256)
    evaluated_at: datetime
    score: float = Field(ge=0.0, le=1.0)
    all_passed: bool
    passed_criteria: int = Field(ge=0)
    total_criteria: int = Field(ge=1)
    criterion_pass_rate: float = Field(ge=0.0, le=1.0)
    hallucination_count: int = Field(ge=0)
    material_hallucination_detected: bool
    criteria: list[LabCriterionVerdict] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_all_pass_invariants(self) -> LabEvalScore:
        total = len(self.criteria)
        passed = sum(1 for item in self.criteria if item.verdict == "pass")
        hallucinations = sum(1 for item in self.criteria if item.hallucination_detected)
        material_hallucination = hallucinations > 0
        expected_all_passed = (passed == total) and not material_hallucination
        expected_score = 1.0 if expected_all_passed else 0.0

        if self.total_criteria != total:
            raise ValueError("total_criteria must match len(criteria)")
        if self.passed_criteria != passed:
            raise ValueError("passed_criteria must match count of passing verdicts")
        if self.hallucination_count != hallucinations:
            raise ValueError("hallucination_count must match count of hallucination verdicts")
        if self.material_hallucination_detected != material_hallucination:
            raise ValueError("material_hallucination_detected must match hallucination_count > 0")
        if self.all_passed != expected_all_passed:
            raise ValueError(
                "all_passed must be True iff every criterion passed with zero hallucinations"
            )
        if self.score != expected_score:
            raise ValueError("score must be binary 1.0 (all-pass, zero hallucinations) or 0.0")
        expected_rate = round(passed / total, 6)
        if abs(self.criterion_pass_rate - expected_rate) > 1e-5:
            raise ValueError("criterion_pass_rate must equal passed_criteria / total_criteria")
        return self


class LabRunSummary(BaseModel):
    """Sanitized per-run summary exposed to operators (zero raw matter content or PII)."""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=128)
    task_id: str = Field(min_length=1, max_length=256)
    work_type: LabWorkType
    recourse_task_type: RecourseTaskType
    model: str = Field(min_length=1, max_length=256)
    use_grounding: bool = False
    started_at: datetime
    finished_cleanly: bool | None = None
    finish_reason: str | None = None
    tokens_used: int | None = Field(default=None, ge=0)
    cost_usd_nanos: int | None = Field(default=None, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
    deliverables_count: int = Field(default=0, ge=0)
    evaluated: bool = False
    judge_model: str | None = None
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    all_passed: bool | None = None
    passed_criteria: int | None = Field(default=None, ge=0)
    total_criteria: int | None = Field(default=None, ge=0)
    criterion_pass_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    hallucination_count: int | None = Field(default=None, ge=0)


class LabBenchmarkSummary(BaseModel):
    """Aggregate summary of recorded local Harvey LAB benchmark runs."""

    model_config = ConfigDict(extra="forbid")

    benchmark: Literal["harvey-lab"] = "harvey-lab"
    lab_core_version: str = LAB_CORE_VERSION
    status: Literal["not_run", "recorded", "evaluated"]
    total_runs: int = Field(ge=0)
    evaluated_runs: int = Field(ge=0)
    passed_runs: int = Field(ge=0)
    task_pass_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    mean_criterion_pass_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    total_hallucinations: int = Field(default=0, ge=0)
    latest_run_at: datetime | None = None
    runs: list[LabRunSummary] = Field(default_factory=list)
    evidence_notice: str = (
        "Diagnostic local benchmark summary only; no score is claimed without recorded "
        "runs and independent judge evaluation."
    )
