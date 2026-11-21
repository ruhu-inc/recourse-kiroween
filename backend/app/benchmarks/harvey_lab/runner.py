"""Harvey LAB (`lab-core` v1.4.0) task runner wired to Recourse's LLM & research stack."""
from __future__ import annotations

import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from app.benchmarks.harvey_lab.document_loader import (
    LoadedDocument,
    load_task_documents,
    write_deliverable_file,
)
from app.benchmarks.harvey_lab.schema import (
    LAB_CORE_VERSION,
    WORK_TYPE_TO_TASK_TYPE,
    LabMetrics,
    LabRunConfig,
    LabTask,
    RecourseTaskType,
)
from app.core.config import Settings, get_settings
from app.llm.base import ChatMessage, ModelResult, ModelRole
from app.llm.litellm_provider import LiteLLMProvider
from app.research.jurisdictions import (
    GroundedSearchResult,
    JurisdictionRegistry,
    build_registry,
)

CompletionCallable = Callable[[list[ChatMessage]], Awaitable[ModelResult]]

_TASK_TYPE_ROLE_PROMPTS: dict[RecourseTaskType, str] = {
    "document_review": (
        "You are Recourse's legal analysis specialist executing a structured document and "
        "regulatory analysis task. Synthesize every relevant fact, obligation, deadline, "
        "threshold, and exception directly from the supplied matter files and verified research."
    ),
    "drafting": (
        "You are Recourse's legal drafting specialist producing a client-ready legal "
        "deliverable. Draft precise, consistent clauses or memoranda grounded strictly in "
        "the supplied matter files and instructions."
    ),
    "bulk_review": (
        "You are Recourse's systematic legal review specialist. Review all supplied matter "
        "files thoroughly, identifying exact clause references, discrepancies, redlines, "
        "and open risks without omitting material provisions."
    ),
    "legal_research": (
        "You are Recourse's grounded legal research specialist. Provide a thorough, "
        "jurisdiction-aware legal analysis citing only verifiable authorities and explicitly "
        "distinguishing binding primary law from non-binding research pointers."
    ),
}

_GROUNDED_CITATION_RULES = (
    "STRICT GROUNDING & ANTI-HALLUCINATION RULES:\n"
    "1. Ground every factual assertion in the provided matter documents and cite the "
    "source filename (e.g., [source: incident_report.txt]).\n"
    "2. Never invent case names, statutory sections, regulatory citations, dates, "
    "monetary figures, entity names, or facts absent from the provided documents or "
    "retrieved legal research.\n"
    "3. If a required fact, date, or jurisdiction detail is missing from the matter files, "
    "state explicitly that it is missing or requires client confirmation.\n"
    "4. Clearly label any retrieved public-API or web-grounded legal authorities as "
    "non-binding research pointers requiring independent legal verification.\n"
    "5. Produce the complete, directly usable text of the requested deliverable only "
    "(no meta-commentary about being an AI)."
)

_GROUNDING_WORK_TYPES = frozenset({"research", "analyze"})
_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9._-]+")
_MAX_DOC_CHARS_TOTAL = 600_000


@dataclass(frozen=True)
class LabRunResult:
    """Result handle returned by `HarveyLabRunner.run`."""

    run_dir: Path
    task_dir: Path
    task: LabTask
    config: LabRunConfig
    metrics: LabMetrics
    deliverable_paths: dict[str, Path]


def _safe_slug(value: str, *, fallback: str = "task") -> str:
    slug = _SAFE_SLUG_RE.sub("-", value.strip()).strip("-")
    return slug[:96] or fallback


def resolve_task_dir(
    *,
    task_dir: Path | None = None,
    lab_root: Path | None = None,
    task_id: str | None = None,
) -> Path:
    """Resolve a Harvey LAB task directory from `--task-dir` or `--lab-root` + `--task`."""
    if task_dir is not None:
        resolved = task_dir.resolve()
        if not (resolved / "task.json").is_file():
            raise FileNotFoundError(f"task.json not found in {resolved}")
        return resolved

    if lab_root is None or not (task_id or "").strip():
        raise ValueError("Provide either task_dir or both lab_root and task_id")

    root = lab_root.resolve()
    clean_id = (task_id or "").strip()
    if clean_id.startswith("/") or ".." in Path(clean_id).parts or "\\" in clean_id:
        raise ValueError(f"unsafe task_id: {task_id!r}")

    candidates = [
        root / "tasks" / clean_id,
        root / clean_id,
    ]
    for candidate in candidates:
        resolved = candidate.resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        if (resolved / "task.json").is_file():
            return resolved

    for task_json in sorted(root.rglob("task.json")):
        parent = task_json.parent.resolve()
        if parent.name == clean_id:
            try:
                parent.relative_to(root)
                return parent
            except ValueError:
                continue

    raise FileNotFoundError(f"Harvey LAB task {clean_id!r} not found under {root}")


def load_lab_task(task_dir: Path) -> LabTask:
    """Load and strictly validate `<task_dir>/task.json`."""
    task_json = task_dir / "task.json"
    if not task_json.is_file():
        raise FileNotFoundError(f"task.json not found at {task_json}")
    raw = json.loads(task_json.read_text(encoding="utf-8"))
    return LabTask.model_validate(raw)


def _format_documents_context(documents: list[LoadedDocument]) -> str:
    if not documents:
        return "(No matter documents supplied in documents/.)"
    blocks: list[str] = []
    used = 0
    for doc in documents:
        header = f"=== DOCUMENT: {doc.relative_path} (format={doc.format}) ===\n"
        body = doc.content or "(empty document)"
        remaining = _MAX_DOC_CHARS_TOTAL - used - len(header)
        if remaining <= 0:
            blocks.append(f"{header}[Truncated due to benchmark context budget]")
            break
        if len(body) > remaining:
            body = body[:remaining] + "\n[Truncated due to benchmark context budget]"
        block = f"{header}{body}"
        blocks.append(block)
        used += len(block)
    return "\n\n".join(blocks)


def _format_grounding_context(grounding: GroundedSearchResult | None) -> str:
    if grounding is None or not grounding.hits:
        return ""
    lines = [
        "=== RETRIEVED GROUNDED LEGAL RESEARCH (NON-BINDING POINTERS) ===",
        f"Minimized query: {grounding.minimized_query}",
        f"Jurisdictions searched: {', '.join(grounding.jurisdictions)}",
        f"Notice: {grounding.non_binding_notice}",
    ]
    for idx, hit in enumerate(grounding.hits, start=1):
        lines.append(
            f"{idx}. [{hit.jurisdiction} | {hit.provenance}] {hit.title} "
            f"({hit.citation}) — {hit.url}\n   Excerpt: {hit.snippet}"
        )
    if grounding.deadline_hints:
        lines.append("Deadline hints:")
        for hint in grounding.deadline_hints:
            lines.append(
                f"- [{hint.jurisdiction}] {hint.rule_name} ({hint.deadline_days} days, "
                f"{hint.statute_citation}): {hint.summary}"
            )
    return "\n".join(lines)


def _build_grounding_query(task: LabTask) -> str:
    tags = ", ".join(task.tags)
    instr_excerpt = " ".join(task.instructions.split())[:350]
    parts = [task.title]
    if tags:
        parts.append(f"Topics: {tags}")
    parts.append(instr_excerpt)
    return " — ".join(parts)[:1800]


def _estimate_cost_usd_nanos(
    settings: Settings,
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> int:
    rate = settings.model_budget_rates.get(model)
    if rate is None:
        return 0
    return (
        input_tokens * rate.input_usd_nanos_per_token
        + output_tokens * rate.output_usd_nanos_per_token
    )


def _append_transcript(path: Path, event: str, payload: dict[str, Any]) -> None:
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event": event,
        **payload,
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


class HarveyLabRunner:
    """Executes Recourse's legal agent & grounded research pipeline on a Harvey LAB task."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        model_override: str | None = None,
        completion_fn: CompletionCallable | None = None,
        registry: JurisdictionRegistry | None = None,
        max_output_tokens: int = 24576,
    ) -> None:
        base_settings = settings or get_settings()
        if model_override and model_override.strip():
            self._settings = base_settings.model_copy(
                update={"primary_model": model_override.strip()}
            )
        else:
            self._settings = base_settings
        self._completion_fn = completion_fn
        self._registry = registry
        self._max_output_tokens = max_output_tokens

    @property
    def model_name(self) -> str:
        return self._settings.primary_model

    async def _complete(self, messages: list[ChatMessage]) -> ModelResult:
        if self._completion_fn is not None:
            return await self._completion_fn(messages)
        provider = LiteLLMProvider(self._settings)
        return await provider.complete(
            messages,
            role=ModelRole.PRIMARY,
            temperature=0.1,
            max_tokens=self._max_output_tokens,
        )

    async def run(
        self,
        *,
        task_dir: Path,
        results_dir: Path,
        run_id: str | None = None,
        use_grounding: bool = False,
        include_web_grounding: bool = False,
        jurisdictions: list[str] | None = None,
        git_commit: str | None = None,
    ) -> LabRunResult:
        started_at = datetime.now(UTC)
        t0 = time.monotonic()

        resolved_task_dir = task_dir.resolve()
        task = load_lab_task(resolved_task_dir)
        task_id = resolved_task_dir.name
        recourse_task_type = WORK_TYPE_TO_TASK_TYPE[task.work_type]
        stamp = started_at.strftime("%Y%m%dT%H%M%SZ")
        effective_run_id = run_id or f"{_safe_slug(task_id)}-{stamp}"

        run_dir = (results_dir / _safe_slug(effective_run_id, fallback="run")).resolve()
        output_dir = run_dir / "output"
        output_dir.mkdir(parents=True, exist_ok=True)
        transcript_path = run_dir / "transcript.jsonl"
        transcript_path.write_text("", encoding="utf-8")

        documents = load_task_documents(resolved_task_dir)
        _append_transcript(
            transcript_path,
            "run_started",
            {
                "run_id": effective_run_id,
                "task_id": task_id,
                "work_type": task.work_type,
                "recourse_task_type": recourse_task_type,
                "model": self.model_name,
                "document_count": len(documents),
            },
        )
        _append_transcript(
            transcript_path,
            "documents_loaded",
            {
                "documents": [
                    {
                        "path": doc.relative_path,
                        "format": doc.format,
                        "size_bytes": doc.size_bytes,
                        "sha256": doc.sha256,
                    }
                    for doc in documents
                ],
            },
        )

        # Optional minimized EU/US/UK grounded legal research for research/analyze tasks.
        grounding_result: GroundedSearchResult | None = None
        grounding_status: Literal[
            "not_requested", "completed", "disabled", "skipped_work_type"
        ] = "not_requested"
        if use_grounding:
            if task.work_type in _GROUNDING_WORK_TYPES:
                registry = self._registry or build_registry(self._settings)
                query = _build_grounding_query(task)
                try:
                    grounding_result = await registry.search(
                        query,
                        jurisdictions=jurisdictions,
                        topic=task.title[:120],
                        include_web_grounding=include_web_grounding,
                        limit=6,
                    )
                    grounding_status = grounding_result.status
                    _append_transcript(
                        transcript_path,
                        "grounding_completed",
                        {
                            "status": grounding_result.status,
                            "minimized_query": grounding_result.minimized_query,
                            "jurisdictions": grounding_result.jurisdictions,
                            "hits_count": len(grounding_result.hits),
                            "provenance_summary": grounding_result.provenance_summary,
                            "adapter_statuses": grounding_result.adapter_statuses,
                        },
                    )
                except ValueError as exc:
                    grounding_status = "disabled"
                    _append_transcript(
                        transcript_path,
                        "grounding_skipped",
                        {"reason": f"query_not_minimizable: {exc}"},
                    )
            else:
                grounding_status = "skipped_work_type"
                _append_transcript(
                    transcript_path,
                    "grounding_skipped",
                    {"reason": f"work_type={task.work_type}"},
                )

        config = LabRunConfig(
            run_id=effective_run_id,
            task_id=task_id,
            task_title=task.title,
            work_type=task.work_type,
            recourse_task_type=recourse_task_type,
            lab_core_version=LAB_CORE_VERSION,
            model=self.model_name,
            use_grounding=use_grounding,
            include_web_grounding=include_web_grounding,
            jurisdictions=(
                list(grounding_result.jurisdictions)
                if grounding_result is not None
                else list(jurisdictions or [])
            ),
            expected_deliverables=dict(task.deliverables),
            source_documents=[doc.relative_path for doc in documents],
            started_at=started_at,
            git_commit=git_commit,
        )
        (run_dir / "config.json").write_text(
            config.model_dump_json(indent=2),
            encoding="utf-8",
        )

        docs_context = _format_documents_context(documents)
        grounding_context = _format_grounding_context(grounding_result)
        system_prompt = (
            f"{_TASK_TYPE_ROLE_PROMPTS[recourse_task_type]}\n\n"
            f"Recourse workflow mode: {recourse_task_type} (Harvey LAB work_type: {task.work_type})"
            f"\n\n{_GROUNDED_CITATION_RULES}"
        )

        total_input_tokens = 0
        total_output_tokens = 0
        total_cost_nanos = 0
        model_calls = 0
        deliverables_produced: list[str] = []
        deliverable_paths: dict[str, Path] = {}
        finish_reason = "completed"
        finished_cleanly = True
        last_model_used = self.model_name

        deliverables_list = ", ".join(
            f"{key} -> {filename}" for key, filename in task.deliverables.items()
        )

        for canonical_name, filename in task.deliverables.items():
            user_parts = [
                f"TASK TITLE: {task.title}",
                f"WORK TYPE: {task.work_type} (Recourse mode: {recourse_task_type})",
                f"ALL EXPECTED DELIVERABLES: {deliverables_list}",
                f"CURRENT TARGET DELIVERABLE: {canonical_name} (output file: {filename})",
                f"\nINSTRUCTIONS:\n{task.instructions}",
                f"\nMATTER DOCUMENTS:\n{docs_context}",
            ]
            if grounding_context:
                user_parts.append(f"\n{grounding_context}")
            user_parts.append(
                f"\nProduce the full, grounded content for deliverable '{canonical_name}' "
                f"({filename}) now."
            )
            messages = [
                ChatMessage(role="system", content=system_prompt),
                ChatMessage(role="user", content="\n".join(user_parts)),
            ]

            _append_transcript(
                transcript_path,
                "llm_request",
                {
                    "deliverable_key": canonical_name,
                    "deliverable_file": filename,
                    "model": self.model_name,
                    "message_count": len(messages),
                },
            )
            call_t0 = time.monotonic()
            try:
                result = await self._complete(messages)
            except Exception as exc:
                finished_cleanly = False
                finish_reason = f"error:{type(exc).__name__}"
                _append_transcript(
                    transcript_path,
                    "llm_error",
                    {
                        "deliverable_key": canonical_name,
                        "error_type": type(exc).__name__,
                    },
                )
                break

            call_latency_ms = int((time.monotonic() - call_t0) * 1000)
            model_calls += 1
            last_model_used = result.model or self.model_name
            in_tok = max(0, int(result.input_tokens or 0))
            out_tok = max(0, int(result.output_tokens or 0))
            total_input_tokens += in_tok
            total_output_tokens += out_tok
            total_cost_nanos += _estimate_cost_usd_nanos(
                self._settings, last_model_used, in_tok, out_tok
            )
            if result.finish_reason and result.finish_reason not in ("stop", "end_turn"):
                finish_reason = result.finish_reason

            _append_transcript(
                transcript_path,
                "llm_response",
                {
                    "deliverable_key": canonical_name,
                    "model": last_model_used,
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "finish_reason": result.finish_reason,
                    "latency_ms": call_latency_ms,
                    "output_chars": len(result.text),
                },
            )

            target_path = (output_dir / filename).resolve()
            try:
                target_path.relative_to(output_dir.resolve())
            except ValueError as exc:
                raise ValueError(f"deliverable path escapes output dir: {filename!r}") from exc

            if result.text.strip():
                write_deliverable_file(target_path, result.text, title=task.title)
                deliverables_produced.append(filename)
                deliverable_paths[canonical_name] = target_path
                _append_transcript(
                    transcript_path,
                    "deliverable_written",
                    {
                        "deliverable_key": canonical_name,
                        "filename": filename,
                        "size_bytes": target_path.stat().st_size,
                    },
                )
            else:
                finished_cleanly = False
                finish_reason = "empty_deliverable"

        if finished_cleanly and len(deliverables_produced) < len(task.deliverables):
            finished_cleanly = False
            finish_reason = "incomplete_deliverables"

        latency_ms = int((time.monotonic() - t0) * 1000)
        finish_summary = (
            f"Produced {len(deliverables_produced)}/{len(task.deliverables)} deliverables "
            f"for {task_id} ({recourse_task_type}) via {last_model_used}."
        )
        metrics = LabMetrics(
            finish_reason=finish_reason,
            finished_cleanly=finished_cleanly,
            finish_called=True,
            finish_summary=finish_summary,
            tokens_used=total_input_tokens + total_output_tokens,
            input_tokens=total_input_tokens,
            output_tokens=total_output_tokens,
            cost_usd_nanos=total_cost_nanos,
            latency_ms=latency_ms,
            deliverables_produced=deliverables_produced,
            model_calls=model_calls,
            grounding_hits_count=len(grounding_result.hits) if grounding_result else 0,
            grounding_status=grounding_status,
        )
        (run_dir / "metrics.json").write_text(
            metrics.model_dump_json(indent=2),
            encoding="utf-8",
        )
        _append_transcript(
            transcript_path,
            "finish",
            {
                "finish_reason": metrics.finish_reason,
                "finished_cleanly": metrics.finished_cleanly,
                "deliverables_produced": metrics.deliverables_produced,
                "tokens_used": metrics.tokens_used,
                "latency_ms": metrics.latency_ms,
            },
        )

        return LabRunResult(
            run_dir=run_dir,
            task_dir=resolved_task_dir,
            task=task,
            config=config,
            metrics=metrics,
            deliverable_paths=deliverable_paths,
        )


async def run_harvey_lab_task(
    *,
    task_dir: Path,
    results_dir: Path,
    settings: Settings | None = None,
    model_override: str | None = None,
    run_id: str | None = None,
    use_grounding: bool = False,
    include_web_grounding: bool = False,
    jurisdictions: list[str] | None = None,
    completion_fn: CompletionCallable | None = None,
    registry: JurisdictionRegistry | None = None,
    git_commit: str | None = None,
) -> LabRunResult:
    """Convenience entry point to execute a single Harvey LAB task."""
    runner = HarveyLabRunner(
        settings=settings,
        model_override=model_override,
        completion_fn=completion_fn,
        registry=registry,
    )
    return await runner.run(
        task_dir=task_dir,
        results_dir=results_dir,
        run_id=run_id,
        use_grounding=use_grounding,
        include_web_grounding=include_web_grounding,
        jurisdictions=jurisdictions,
        git_commit=git_commit,
    )
