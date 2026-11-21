"""Tests for the Harvey LAB (lab-core v1.4.0) benchmark integration in Recourse."""
from __future__ import annotations

import json
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.api import benchmarks as benchmarks_api
from app.benchmarks.harvey_lab import (
    WORK_TYPE_TO_TASK_TYPE,
    HarveyLabEvaluator,
    HarveyLabRunner,
    JudgeCriterionOutput,
    JudgeEvaluationInput,
    LabDocumentError,
    LabEvalScore,
    LabMetrics,
    LabRunConfig,
    LabTask,
    export_gate_evidence,
    load_task_documents,
    read_deliverable_text,
    read_docx_with_markup,
    resolve_task_dir,
    summarize_results_dir,
    write_deliverable_docx,
)
from app.benchmarks.harvey_lab.__main__ import run_cli_async
from app.core.auth import Principal, get_principal
from app.core.config import ModelBudgetRate, Settings, get_settings
from app.core.evidence import GATE_SCHEMA, parse_evidence_dict
from app.documents.docx import extract_docx
from app.documents.settings import DocumentSettings
from app.llm.base import ChatMessage, ModelResult
from app.main import create_app
from app.research.jurisdictions import build_registry

BREACH_TASK_ID = "assess-breach-notification-obligations-across-affected-jurisdictions"

PRIVATE_MATTER_SENTINEL = "CONFIDENTIAL-MATTER-IDENTIFIER-99812"
PRIVATE_DELIVERABLE_SENTINEL = "DELIVERABLE-BODY-MARKER-55401"
PRIVATE_REASONING_SENTINEL = "JUDGE-REASONING-INTERNAL-77309"


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "environment": "development",
        "primary_model": "vertex_ai/gemini-3.8-flash",
        "eu_us_legal_adapters_enabled": False,
        "web_grounding_enabled": False,
        "model_budget_rates": {
            "vertex_ai/gemini-3.8-flash": ModelBudgetRate(
                location="global",
                input_usd_nanos_per_token=100,
                output_usd_nanos_per_token=300,
                source="test-rate-table",
                valid_until=datetime.now(UTC) + timedelta(days=30),
            )
        },
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


def _create_breach_task_dir(base_dir: Path) -> Path:
    task_dir = base_dir / "tasks" / BREACH_TASK_ID
    docs_dir = task_dir / "documents"
    docs_dir.mkdir(parents=True, exist_ok=True)

    task_payload = {
        "title": "Assess Breach Notification Obligations Across Affected Jurisdictions",
        "instructions": (
            "Analyze the incident report and affected resident breakdown for "
            f"{PRIVATE_MATTER_SENTINEL}. Determine statutory notification deadlines and "
            "regulators across the EU (GDPR), California (CCPA/Cal. Civ. Code 1798.82), "
            "and New York (SHIELD Act). Produce a legal memorandum and a notification matrix."
        ),
        "work_type": "analyze",
        "deliverables": {
            "memo": "breach_notification_memo.docx",
            "matrix": "notification_matrix.md",
        },
        "criteria": [
            {
                "id": "gdpr-72h-supervisory",
                "title": "Identifies GDPR 72-hour supervisory authority deadline",
                "match_criteria": (
                    "States GDPR Article 33 72-hour notification deadline to the lead "
                    "supervisory authority from becoming aware of the personal data breach."
                ),
                "deliverables": ["memo"],
                "sources": ["incident_report.txt"],
            },
            {
                "id": "us-state-ag-thresholds",
                "title": "Identifies California and New York notification obligations",
                "match_criteria": (
                    "Identifies California Attorney General notice threshold (>500 residents) "
                    "and New York SHIELD Act regulator notice requirements."
                ),
                "deliverables": ["memo", "matrix"],
                "sources": ["affected_residents.csv"],
            },
            {
                "id": "matrix-completeness",
                "title": "Notification matrix covers all affected jurisdictions",
                "match_criteria": (
                    "Matrix lists EU, California, and New York with regulator, deadline, "
                    "and affected resident count matching the CSV."
                ),
                "deliverables": ["matrix"],
                "sources": ["affected_residents.csv"],
            },
        ],
        "tags": ["privacy", "data-breach", "gdpr", "ccpa", "shield-act"],
    }
    (task_dir / "task.json").write_text(json.dumps(task_payload, indent=2), encoding="utf-8")

    (docs_dir / "incident_report.txt").write_text(
        f"Incident ID: {PRIVATE_MATTER_SENTINEL}\n"
        "Discovery date: 2026-10-12 09:00 UTC\n"
        "Summary: Unauthorized access to customer support portal exposing names, emails, "
        "and encrypted password hashes for EU, California, and New York residents.\n",
        encoding="utf-8",
    )
    (docs_dir / "affected_residents.csv").write_text(
        "jurisdiction,affected_count,data_elements\n"
        "EU,1250,name;email;account_id\n"
        "US-CA,620,name;email;drivers_license\n"
        "US-NY,310,name;email;ssn_last4\n",
        encoding="utf-8",
    )
    (docs_dir / "metadata.json").write_text(
        json.dumps({"client": "Example SaaS Ltd", "severity": "high"}),
        encoding="utf-8",
    )
    return task_dir


def _build_redlined_docx_bytes() -> bytes:
    """Build a valid OOXML `.docx` containing <w:ins>, <w:del>, tables, and word/comments.xml."""
    import io

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/comments.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.comments+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        "<w:p>"
        "<w:r><w:t xml:space=\"preserve\">Notify the authority within </w:t></w:r>"
        '<w:del w:id="1" w:author="Associate" w:date="2026-10-13T10:00:00Z">'
        "<w:r><w:delText>5 business days</w:delText></w:r>"
        "</w:del>"
        '<w:ins w:id="2" w:author="Partner" w:date="2026-10-13T11:00:00Z">'
        "<w:r><w:t>72 hours under GDPR Art. 33</w:t></w:r>"
        "</w:ins>"
        '<w:commentRangeStart w:id="10"/>'
        "<w:r><w:t>.</w:t></w:r>"
        '<w:commentRangeEnd w:id="10"/>'
        '<w:r><w:commentReference w:id="10"/></w:r>'
        "</w:p>"
        "<w:tbl><w:tr>"
        "<w:tc><w:p><w:r><w:t>Jurisdiction</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Deadline</w:t></w:r></w:p></w:tc>"
        "</w:tr><w:tr>"
        "<w:tc><w:p><w:r><w:t>EU</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>72 hours</w:t></w:r></w:p></w:tc>"
        "</w:tr></w:tbl>"
        "</w:body>"
        "</w:document>"
    )
    comments_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:comment w:id="10" w:author="Privacy Partner" w:date="2026-10-13T11:05:00Z">'
        "<w:p><w:r><w:t>Confirm whether lead authority is CNIL or DPC.</w:t></w:r></w:p>"
        "</w:comment>"
        '<w:comment w:id="11" w:author="Counsel">'
        "<w:p><w:r><w:t>Orphan follow-up note on NY SHIELD Act.</w:t></w:r></w:p>"
        "</w:comment>"
        "</w:comments>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)
        zf.writestr("word/comments.xml", comments_xml)
    return buf.getvalue()


def test_lab_task_schema_validation_and_work_type_mapping(tmp_path: Path) -> None:
    task_dir = _create_breach_task_dir(tmp_path)
    raw = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    task = LabTask.model_validate(raw)

    assert task.work_type == "analyze"
    assert task.recourse_task_type == "document_review"
    assert WORK_TYPE_TO_TASK_TYPE == {
        "analyze": "document_review",
        "draft": "drafting",
        "review": "bulk_review",
        "research": "legal_research",
    }
    assert task.resolve_deliverable_filename("memo") == "breach_notification_memo.docx"
    assert task.resolve_deliverable_filename("notification_matrix.md") == "notification_matrix.md"

    # Reject unknown deliverable referenced by a criterion.
    bad_ref = json.loads(json.dumps(raw))
    bad_ref["criteria"][0]["deliverables"] = ["nonexistent_deliverable"]
    with pytest.raises(ValidationError, match="unknown deliverable"):
        LabTask.model_validate(bad_ref)

    # Reject path traversal in deliverable filename.
    bad_path = json.loads(json.dumps(raw))
    bad_path["deliverables"]["memo"] = "../escape.docx"
    with pytest.raises(ValidationError, match="path traversal"):
        LabTask.model_validate(bad_path)

    # Reject duplicate criterion ids.
    dup_id = json.loads(json.dumps(raw))
    dup_id["criteria"][1]["id"] = dup_id["criteria"][0]["id"]
    with pytest.raises(ValidationError, match="duplicate criterion id"):
        LabTask.model_validate(dup_id)


def test_docx_writer_and_reader_preserve_redlines_comments_and_safety(tmp_path: Path) -> None:
    # 1. Writer emits a valid OOXML package readable by both our loader and Recourse's extract_docx.
    out_docx = tmp_path / "memo.docx"
    sample_text = (
        "# Breach Notification Memorandum\n\n"
        "## Executive Summary\n"
        "- EU: Notify within 72 hours under GDPR Art. 33.\n"
        "- California: Notify California Attorney General (>500 residents).\n"
    )
    write_deliverable_docx(out_docx, sample_text, title="Privileged Legal Analysis")
    assert out_docx.is_file()

    extracted = read_docx_with_markup(out_docx)
    assert "Privileged Legal Analysis" in extracted
    assert "Breach Notification Memorandum" in extracted
    assert "72 hours under GDPR Art. 33" in extracted
    assert "California Attorney General" in extracted

    # Compatibility check with Recourse's own hostile-package DOCX parser.
    recourse_parsed = extract_docx(out_docx.read_bytes(), DocumentSettings())
    assert "72 hours under GDPR Art. 33" in recourse_parsed.text

    # 2. Reader extracts <w:ins>, <w:del>, table rows, inline comments, and unreferenced comments.
    redlined = _build_redlined_docx_bytes()
    redlined_path = tmp_path / "redlined.docx"
    redlined_path.write_bytes(redlined)
    markup_text = read_docx_with_markup(redlined_path)
    assert "[DELETED (author=Associate, date=2026-10-13T10:00:00Z): 5 business days]" in markup_text
    assert (
        "[INSERTED (author=Partner, date=2026-10-13T11:00:00Z): 72 hours under GDPR Art. 33]"
        in markup_text
    )
    assert (
        "[COMMENT #10 (author=Privacy Partner, date=2026-10-13T11:05:00Z): "
        "Confirm whether lead authority is CNIL or DPC.]"
        in markup_text
    )
    assert "[WORD COMMENTS]" in markup_text
    assert "[COMMENT #11 (author=Counsel): Orphan follow-up note on NY SHIELD Act.]" in markup_text
    assert "Jurisdiction | Deadline" in markup_text
    assert "EU | 72 hours" in markup_text

    # 3. Reject DTD / XXE injection in `.docx`.
    dtd_docx = tmp_path / "xxe.docx"
    with zipfile.ZipFile(dtd_docx, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "bad">]><w:document/>',
        )
    with pytest.raises(LabDocumentError, match="docx_dtd_forbidden"):
        read_docx_with_markup(dtd_docx)

    # 4. Reject ZIP path traversal.
    traversal_docx = tmp_path / "traversal.docx"
    with zipfile.ZipFile(traversal_docx, "w") as zf:
        zf.writestr("../evil.xml", "<x/>")
    with pytest.raises(LabDocumentError, match="docx_unsafe_path"):
        read_docx_with_markup(traversal_docx)


def test_load_task_documents_supports_all_formats(tmp_path: Path) -> None:
    task_dir = _create_breach_task_dir(tmp_path)
    docs_dir = task_dir / "documents"
    write_deliverable_docx(docs_dir / "policy.docx", "Retention policy: 30 days.")
    (docs_dir / "notes.md").write_text("# Notes\nCheck UK GDPR too.", encoding="utf-8")

    # Create a real minimal PDF via pypdf.PdfWriter.
    from pypdf import PdfWriter

    pdf_path = docs_dir / "blank_notice.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with pdf_path.open("wb") as fh:
        writer.write(fh)

    loaded = load_task_documents(task_dir)
    by_name = {doc.relative_path: doc for doc in loaded}
    assert set(by_name.keys()) == {
        "affected_residents.csv",
        "blank_notice.pdf",
        "incident_report.txt",
        "metadata.json",
        "notes.md",
        "policy.docx",
    }
    assert "1250" in by_name["affected_residents.csv"].content
    assert "Retention policy: 30 days." in by_name["policy.docx"].content
    assert "Example SaaS Ltd" in by_name["metadata.json"].content


async def test_runner_emits_harvey_lab_layout_and_uses_grounding(tmp_path: Path) -> None:
    task_dir = _create_breach_task_dir(tmp_path)
    results_dir = tmp_path / "results"

    # Mock EUR-Lex transport so real JurisdictionRegistry runs deterministically offline.
    eurlex_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            json={
                "results": {
                    "bindings": [
                        {
                            "celex": {"value": "32016R0679"},
                            "title": {"value": "General Data Protection Regulation"},
                            "date": {"value": "2016-04-27"},
                        }
                    ]
                }
            },
        )
    )
    settings = _settings(eu_us_legal_adapters_enabled=True, web_grounding_enabled=False)
    registry = build_registry(settings, eurlex_transport=eurlex_transport)

    captured_prompts: list[str] = []

    async def fake_complete(messages: list[ChatMessage]) -> ModelResult:
        user_msg = messages[-1].content
        captured_prompts.append(user_msg)
        if "CURRENT TARGET DELIVERABLE: memo" in user_msg:
            return ModelResult(
                text=(
                    f"# Breach Notification Memo ({PRIVATE_DELIVERABLE_SENTINEL})\n\n"
                    "Under GDPR Art. 33, notify the supervisory authority within 72 hours "
                    "[source: incident_report.txt]. California requires Attorney General "
                    "notice when over 500 California residents are affected (620 affected) "
                    "[source: affected_residents.csv]. New York SHIELD Act applies to 310 "
                    "NY residents."
                ),
                model="vertex_ai/gemini-3.8-flash",
                input_tokens=400,
                output_tokens=200,
                finish_reason="stop",
            )
        return ModelResult(
            text=(
                "| Jurisdiction | Affected | Regulator | Deadline |\n"
                "|---|---|---|---|\n"
                "| EU | 1250 | Lead Supervisory Authority | 72 hours (GDPR Art. 33) |\n"
                "| US-CA | 620 | California Attorney General | Most expedient time |\n"
                "| US-NY | 310 | NY Attorney General / DFS | Most expedient time |\n"
            ),
            model="vertex_ai/gemini-3.8-flash",
            input_tokens=300,
            output_tokens=150,
            finish_reason="stop",
        )

    runner = HarveyLabRunner(
        settings=settings,
        completion_fn=fake_complete,
        registry=registry,
    )
    result = await runner.run(
        task_dir=task_dir,
        results_dir=results_dir,
        run_id="breach-run-001",
        use_grounding=True,
        jurisdictions=["EU"],
        git_commit="abc1234",
    )

    run_dir = result.run_dir
    assert (run_dir / "config.json").is_file()
    assert (run_dir / "transcript.jsonl").is_file()
    assert (run_dir / "metrics.json").is_file()

    memo_path = run_dir / "output" / "breach_notification_memo.docx"
    matrix_path = run_dir / "output" / "notification_matrix.md"
    assert memo_path.is_file()
    assert matrix_path.is_file()

    # Deliverable .docx is valid OOXML ZIP and readable with our reader.
    memo_text = read_deliverable_text(memo_path)
    assert "GDPR Art. 33" in memo_text
    assert "620 affected" in memo_text

    # Grounded research authorities were injected into model prompt.
    assert len(captured_prompts) == 2
    assert any("General Data Protection Regulation" in p for p in captured_prompts)
    assert any("32016R0679" in p for p in captured_prompts)

    # Check config.json and metrics.json schemas and exact accounting.
    cfg = LabRunConfig.model_validate_json((run_dir / "config.json").read_text(encoding="utf-8"))
    assert cfg.work_type == "analyze"
    assert cfg.recourse_task_type == "document_review"
    assert cfg.use_grounding is True
    assert cfg.jurisdictions == ["EU"]

    metrics = LabMetrics.model_validate_json((run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics.finished_cleanly is True
    assert metrics.finish_called is True
    assert metrics.finish_reason == "completed"
    assert metrics.tokens_used == 1050
    assert metrics.input_tokens == 700
    assert metrics.output_tokens == 350
    # 700*100 + 350*300 = 70000 + 105000 = 175000 nanos
    assert metrics.cost_usd_nanos == 175_000
    assert metrics.deliverables_produced == [
        "breach_notification_memo.docx",
        "notification_matrix.md",
    ]
    assert metrics.grounding_status == "completed"
    assert metrics.grounding_hits_count >= 1

    # Transcript contains structured lifecycle events.
    events = [
        json.loads(line)["event"]
        for line in (run_dir / "transcript.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert "run_started" in events
    assert "grounding_completed" in events
    assert events.count("deliverable_written") == 2
    assert events[-1] == "finish"


async def test_evaluator_missing_and_empty_deliverables_fail_without_judge(
    tmp_path: Path,
) -> None:
    task_dir = _create_breach_task_dir(tmp_path)
    run_dir = tmp_path / "results" / "run-missing"
    (run_dir / "output").mkdir(parents=True, exist_ok=True)

    # Only write an EMPTY matrix file; omit memo.docx completely.
    (run_dir / "output" / "notification_matrix.md").write_text("   \n\t ", encoding="utf-8")

    config = LabRunConfig(
        run_id="run-missing",
        task_id=BREACH_TASK_ID,
        task_title="Assess Breach Notification Obligations",
        work_type="analyze",
        recourse_task_type="document_review",
        model="vertex_ai/gemini-3.8-flash",
        expected_deliverables={
            "memo": "breach_notification_memo.docx",
            "matrix": "notification_matrix.md",
        },
        started_at=datetime.now(UTC),
    )
    (run_dir / "config.json").write_text(config.model_dump_json(indent=2), encoding="utf-8")

    judge_calls: list[str] = []

    async def should_never_be_called(payload: JudgeEvaluationInput) -> JudgeCriterionOutput:
        judge_calls.append(payload.criterion.id)
        return JudgeCriterionOutput(verdict="pass", reasoning="unexpected")

    evaluator = HarveyLabEvaluator(
        settings=_settings(),
        judge_model="judge/test-model",
        judge_fn=should_never_be_called,
    )
    score = await evaluator.evaluate(task_dir=task_dir, run_dir=run_dir)

    # Zero judge invocations when every criterion has a missing or empty deliverable!
    assert judge_calls == []
    assert score.score == 0.0
    assert score.all_passed is False
    assert score.passed_criteria == 0
    assert score.total_criteria == 3
    assert score.criterion_pass_rate == 0.0
    for verdict in score.criteria:
        assert verdict.verdict == "fail"
        assert verdict.judge_invoked is False
        assert verdict.missing_or_empty_deliverables


async def test_evaluator_scoped_deliverables_all_pass_hallucination_and_report(
    tmp_path: Path,
) -> None:
    task_dir = _create_breach_task_dir(tmp_path)
    run_dir = tmp_path / "results" / "run-eval"
    output_dir = run_dir / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    # Write a redlined `.docx` memo (with <w:ins>, <w:del>, comments) and a markdown matrix.
    (output_dir / "breach_notification_memo.docx").write_bytes(_build_redlined_docx_bytes())
    (output_dir / "notification_matrix.md").write_text(
        "EU: 1250, US-CA: 620, US-NY: 310",
        encoding="utf-8",
    )

    config = LabRunConfig(
        run_id="run-eval",
        task_id=BREACH_TASK_ID,
        task_title="Assess Breach <script>alert(1)</script> Obligations",
        work_type="analyze",
        recourse_task_type="document_review",
        model="vertex_ai/gemini-3.8-flash",
        expected_deliverables={
            "memo": "breach_notification_memo.docx",
            "matrix": "notification_matrix.md",
        },
        started_at=datetime.now(UTC),
        git_commit="def5678",
    )
    (run_dir / "config.json").write_text(config.model_dump_json(indent=2), encoding="utf-8")
    metrics = LabMetrics(
        finish_reason="completed",
        finished_cleanly=True,
        finish_called=True,
        finish_summary="Completed 2/2 deliverables.",
        tokens_used=900,
        cost_usd_nanos=150_000,
        latency_ms=420,
        deliverables_produced=["breach_notification_memo.docx", "notification_matrix.md"],
    )
    (run_dir / "metrics.json").write_text(metrics.model_dump_json(indent=2), encoding="utf-8")

    # 1. Verify scoped deliverable isolation & all-pass 1.0 score.
    seen_deliverables_by_criterion: dict[str, set[str]] = {}
    seen_memo_texts: list[str] = []

    async def all_pass_judge(payload: JudgeEvaluationInput) -> JudgeCriterionOutput:
        seen_deliverables_by_criterion[payload.criterion.id] = set(
            payload.deliverable_texts.keys()
        )
        if "breach_notification_memo.docx" in payload.deliverable_texts:
            seen_memo_texts.append(payload.deliverable_texts["breach_notification_memo.docx"])
        return JudgeCriterionOutput(
            verdict="pass",
            reasoning=(
                f"Satisfies {payload.criterion.id} ({PRIVATE_REASONING_SENTINEL}) "
                "<script>alert(1)</script>."
            ),
            hallucination_detected=False,
        )

    evaluator = HarveyLabEvaluator(
        settings=_settings(),
        judge_model="judge/strict-v1",
        judge_fn=all_pass_judge,
    )
    score_pass = await evaluator.evaluate(task_dir=task_dir, run_dir=run_dir)

    assert seen_deliverables_by_criterion == {
        "gdpr-72h-supervisory": {"breach_notification_memo.docx"},
        "us-state-ag-thresholds": {"breach_notification_memo.docx", "notification_matrix.md"},
        "matrix-completeness": {"notification_matrix.md"},
    }
    # Confirm judge received tracked changes and comments markup from `.docx`!
    assert any("[INSERTED" in text and "[DELETED" in text and "[COMMENT #10" in text
               for text in seen_memo_texts)

    assert score_pass.score == 1.0
    assert score_pass.all_passed is True
    assert score_pass.passed_criteria == 3
    assert score_pass.total_criteria == 3
    assert score_pass.criterion_pass_rate == 1.0
    assert score_pass.hallucination_count == 0
    assert (run_dir / "scores_judge_strict-v1.json").is_file()

    # Check report.html exists and escapes untrusted HTML/XSS safely.
    report_html = (run_dir / "report.html").read_text(encoding="utf-8")
    assert "PASS (1.0)" in report_html
    assert "<script>alert(1)</script>" not in report_html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in report_html

    # Export `recourse-gate-evidence-v1` and validate through Recourse's official parser!
    evidence = export_gate_evidence(
        run_dir=run_dir,
        config=config,
        metrics=metrics,
        score=score_pass,
    )
    dumped = evidence.model_dump(by_alias=True, mode="json")
    assert dumped["schema"] == GATE_SCHEMA
    assert dumped["outcome"] == "pass"
    assert dumped["boundaries"]["score"] == 1.0
    assert dumped["boundaries"]["deployed"] is False
    parsed_back = parse_evidence_dict(dumped)
    assert parsed_back.outcome == "pass"

    # 2. Partial pass (2/3 pass) -> binary task score MUST be 0.0, pass rate 0.666667.
    async def partial_judge(payload: JudgeEvaluationInput) -> JudgeCriterionOutput:
        ok = payload.criterion.id != "matrix-completeness"
        return JudgeCriterionOutput(
            verdict="pass" if ok else "fail",
            reasoning="Passed" if ok else "Missing NY deadline detail.",
            hallucination_detected=False,
        )

    score_partial = await HarveyLabEvaluator(
        settings=_settings(),
        judge_model="judge/partial",
        judge_fn=partial_judge,
    ).evaluate(task_dir=task_dir, run_dir=run_dir)
    assert score_partial.score == 0.0
    assert score_partial.all_passed is False
    assert score_partial.passed_criteria == 2
    assert score_partial.criterion_pass_rate == pytest.approx(2 / 3, abs=1e-5)

    # 3. Hallucination penalty: ALL criteria pass, 1 hallucination -> binary score MUST be 0.0!
    async def hallucination_judge(payload: JudgeEvaluationInput) -> JudgeCriterionOutput:
        is_hallucinated = payload.criterion.id == "gdpr-72h-supervisory"
        return JudgeCriterionOutput(
            verdict="pass",
            reasoning="Mentions 72h deadline, but invented a nonexistent ECJ case.",
            hallucination_detected=is_hallucinated,
            hallucination_notes="Fabricated Case C-999/25" if is_hallucinated else None,
        )

    score_halluc = await HarveyLabEvaluator(
        settings=_settings(),
        judge_model="judge/halluc",
        judge_fn=hallucination_judge,
    ).evaluate(task_dir=task_dir, run_dir=run_dir)
    assert score_halluc.passed_criteria == 3
    assert score_halluc.criterion_pass_rate == 1.0
    assert score_halluc.hallucination_count == 1
    assert score_halluc.material_hallucination_detected is True
    assert score_halluc.all_passed is False
    assert score_halluc.score == 0.0

    # Gate evidence for hallucinated run records fail + error_class="hallucination_detected".
    halluc_evidence = export_gate_evidence(
        run_dir=run_dir,
        config=config,
        metrics=metrics,
        score=score_halluc,
    )
    assert halluc_evidence.outcome == "fail"
    assert halluc_evidence.error_class == "hallucination_detected"

    # Schema invariant forbids fabricating score=1.0 when hallucination_detected=True.
    bad_payload = score_halluc.model_dump()
    bad_payload["all_passed"] = True
    bad_payload["score"] = 1.0
    with pytest.raises(ValidationError, match="all_passed"):
        LabEvalScore.model_validate(bad_payload)


async def test_cli_end_to_end_with_lab_root_and_gate_evidence(tmp_path: Path) -> None:
    _create_breach_task_dir(tmp_path)
    results_dir = tmp_path / "cli_results"
    evidence_path = tmp_path / "evidence" / "harvey_lab.json"

    resolved = resolve_task_dir(lab_root=tmp_path, task_id=BREACH_TASK_ID)
    assert resolved.name == BREACH_TASK_ID

    async def fake_complete(_messages: list[ChatMessage]) -> ModelResult:
        return ModelResult(
            text="GDPR Art. 33 72-hour deadline; CA AG >500; NY SHIELD Act.",
            model="test/model",
            input_tokens=100,
            output_tokens=50,
            finish_reason="stop",
        )

    async def fake_judge(_payload: JudgeEvaluationInput) -> JudgeCriterionOutput:
        return JudgeCriterionOutput(
            verdict="pass",
            reasoning="Accurate and grounded.",
            hallucination_detected=False,
        )

    summary = await run_cli_async(
        [
            "--lab-root",
            str(tmp_path),
            "--task",
            BREACH_TASK_ID,
            "--results-dir",
            str(results_dir),
            "--run-id",
            "cli-run-1",
            "--model",
            "test/model",
            "--evaluate",
            "--export-gate-evidence",
            str(evidence_path),
        ],
        completion_fn=fake_complete,
        judge_fn=fake_judge,
    )

    assert summary["run_id"] == "cli-run-1"
    assert summary["work_type"] == "analyze"
    assert summary["recourse_task_type"] == "document_review"
    assert summary["evaluation"]["score"] == 1.0
    assert summary["evaluation"]["all_passed"] is True
    assert Path(summary["evaluation"]["report_html"]).is_file()
    assert evidence_path.is_file()

    # Validate exported gate evidence JSON.
    record = parse_evidence_dict(json.loads(evidence_path.read_text(encoding="utf-8")))
    assert record.outcome == "pass"


async def test_operator_benchmark_endpoint_access_control_and_privacy(tmp_path: Path) -> None:
    # 1. Unauthenticated request receives 401.
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: _settings()
    app.dependency_overrides[benchmarks_api.get_harvey_lab_results_dir] = (
        lambda: tmp_path / "empty_results"
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        unauth = await client.get("/v1/operator/benchmarks/harvey-lab")
    assert unauth.status_code == 401

    # 2. Authenticated non-operator receives 404 (no endpoint enumeration).
    non_op = Principal(user_id="user-1", auth_subject="sub-user-1", is_operator=False)
    operator = Principal(user_id="op-1", auth_subject="sub-op-1", is_operator=True)
    current = {"principal": non_op}
    app.dependency_overrides[get_principal] = lambda: current["principal"]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        denied = await client.get("/v1/operator/benchmarks/harvey-lab")
        assert denied.status_code == 404

        # 3. Operator with no recorded runs gets honest `not_run` status.
        current["principal"] = operator
        not_run = await client.get("/v1/operator/benchmarks/harvey-lab")
        assert not_run.status_code == 200
        body = not_run.json()
        assert body["status"] == "not_run"
        assert body["total_runs"] == 0
        assert body["evaluated_runs"] == 0
        assert body["task_pass_rate"] is None
        assert body["runs"] == []

    # 4. Populate a real evaluated run containing sensitive sentinels, then verify operator summary
    #    returns accurate metrics with ZERO leakage of matter/deliverable/reasoning text!
    task_dir = _create_breach_task_dir(tmp_path)
    results_dir = tmp_path / "populated_results"

    async def fake_complete(_messages: list[ChatMessage]) -> ModelResult:
        return ModelResult(
            text=f"Deliverable body containing {PRIVATE_DELIVERABLE_SENTINEL}",
            model="vertex_ai/gemini-3.8-flash",
            input_tokens=200,
            output_tokens=100,
            finish_reason="stop",
        )

    async def fake_judge(_payload: JudgeEvaluationInput) -> JudgeCriterionOutput:
        return JudgeCriterionOutput(
            verdict="pass",
            reasoning=f"Checked {PRIVATE_REASONING_SENTINEL} and {PRIVATE_MATTER_SENTINEL}",
            hallucination_detected=False,
        )

    run_res = await HarveyLabRunner(
        settings=_settings(),
        completion_fn=fake_complete,
    ).run(task_dir=task_dir, results_dir=results_dir, run_id="op-run-1")

    await HarveyLabEvaluator(
        settings=_settings(),
        judge_model="judge/op-check",
        judge_fn=fake_judge,
    ).evaluate(task_dir=task_dir, run_dir=run_res.run_dir)

    app.dependency_overrides[benchmarks_api.get_harvey_lab_results_dir] = lambda: results_dir
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/v1/operator/benchmarks/harvey-lab")

    assert resp.status_code == 200
    raw_text = resp.text
    for secret in (
        PRIVATE_MATTER_SENTINEL,
        PRIVATE_DELIVERABLE_SENTINEL,
        PRIVATE_REASONING_SENTINEL,
    ):
        assert secret not in raw_text

    data = resp.json()
    assert data["status"] == "evaluated"
    assert data["total_runs"] == 1
    assert data["evaluated_runs"] == 1
    assert data["passed_runs"] == 1
    assert data["task_pass_rate"] == 1.0
    assert data["mean_criterion_pass_rate"] == 1.0
    assert data["total_hallucinations"] == 0
    assert data["runs"][0]["run_id"] == "op-run-1"
    assert data["runs"][0]["task_id"] == BREACH_TASK_ID
    assert data["runs"][0]["recourse_task_type"] == "document_review"

    # Also verify direct summarize_results_dir helper matches.
    direct = summarize_results_dir(results_dir)
    assert direct.status == "evaluated"
    assert direct.passed_runs == 1


@pytest.mark.parametrize(
    ("work_type", "expected_task_type", "expected_grounding_status"),
    [
        ("analyze", "document_review", "disabled"),
        ("draft", "drafting", "skipped_work_type"),
        ("review", "bulk_review", "skipped_work_type"),
        ("research", "legal_research", "disabled"),
    ],
)
async def test_runner_maps_all_work_types_and_gates_grounding(
    tmp_path: Path,
    work_type: str,
    expected_task_type: str,
    expected_grounding_status: str,
) -> None:
    task_dir = tmp_path / f"task-{work_type}"
    (task_dir / "documents").mkdir(parents=True, exist_ok=True)
    (task_dir / "documents" / "facts.txt").write_text(
        "Contract effective 2026-01-01.",
        encoding="utf-8",
    )
    (task_dir / "task.json").write_text(
        json.dumps(
            {
                "title": f"Legal {work_type} task",
                "instructions": "Prepare grounded legal output.",
                "work_type": work_type,
                "deliverables": {"output_doc": "deliverable.md"},
                "criteria": [
                    {
                        "id": "c1",
                        "title": "Grounded output",
                        "match_criteria": "Includes contract effective date.",
                        "deliverables": ["output_doc"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    async def fake_complete(_messages: list[ChatMessage]) -> ModelResult:
        return ModelResult(
            text="Contract effective 2026-01-01 [source: facts.txt].",
            model="vertex_ai/gemini-3.8-flash",
            input_tokens=50,
            output_tokens=20,
            finish_reason="stop",
        )

    res = await HarveyLabRunner(
        settings=_settings(eu_us_legal_adapters_enabled=False, web_grounding_enabled=False),
        completion_fn=fake_complete,
    ).run(
        task_dir=task_dir,
        results_dir=tmp_path / "results",
        use_grounding=True,
    )
    assert res.config.recourse_task_type == expected_task_type
    assert res.metrics.grounding_status == expected_grounding_status
    assert res.metrics.finished_cleanly is True

