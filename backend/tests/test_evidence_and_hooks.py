"""Tests for operational evidence base format, roadmap gate/approval extensions,
validator CLI, and active .kiro/hooks definitions
(operations tasks 12.1 and 14; roadmap task 1.1; Property 16).
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.evidence import (
    APPROVAL_SCHEMA,
    BASE_SCHEMA,
    GATE_SCHEMA,
    ApprovalRecord,
    BaseEvidenceRecord,
    GateEvidenceRecord,
    gate_evidence_filename,
    parse_evidence_dict,
    validate_evidence_file,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _base_payload(**overrides):
    data = {
        "schema": BASE_SCHEMA,
        "date": "2026-11-19",
        "scope": "local notification smoke verification",
        "boundaries": {"deployed": False, "live_access_verified": False},
        "kind": "local",
        "check": "in_app_notification_smoke",
        "command": "pytest tests/test_notifications.py",
        "resource_id": "notif_local_1",
        "region": "europe-west1",
        "outcome": "pass",
        "error_class": None,
        "redactions": ["tokens omitted", "no private matter text"],
        "commit": "c1e9dbc",
        "image_digest": None,
    }
    data.update(overrides)
    return data


def _gate_payload(**overrides):
    data = _base_payload(
        schema=GATE_SCHEMA,
        kind="deployed",
        boundaries={"deployed": True, "live_access_verified": False},
        gate="5.1 vertex_primary",
        build={"git_sha": "c1e9dbc", "image_digest": "sha256:" + "a" * 64},
        checked_at=datetime(2026, 11, 19, 1, 0, tzinfo=UTC).isoformat(),
        checked_by="release-operator",
        datasets=[],
        artifacts=["logs/vertex-smoke.txt"],
        stale_if=["model_config_hash", "image_digest"],
        image_digest="sha256:" + "a" * 64,
    )
    data.update(overrides)
    return data


def _approval_payload(**overrides):
    data = _base_payload(
        schema=APPROVAL_SCHEMA,
        kind="approval",
        boundaries={"deployed": True, "live_access_verified": True},
        type="pilot_entry",
        approval_scope={
            "category": "services_contract_notice_options_v1",
            "version": 1,
            "jurisdiction": "GB-EAW",
            "user_count": 10,
        },
        inputs=[{"record_id": "gate-5.1-vertex-2026-11-19.json", "sha256": "b" * 64}],
        approvers=[{"name": "Jane Counsel", "capacity": "Qualified Solicitor"}],
        valid_until="2027-01-31",
        supersedes=None,
    )
    data.update(overrides)
    return data


def test_roadmap_extensions_inherit_from_single_operations_base() -> None:
    """Roadmap task 1.1: gate and approval records extend the operations base, never a second."""
    assert issubclass(GateEvidenceRecord, BaseEvidenceRecord)
    assert issubclass(ApprovalRecord, BaseEvidenceRecord)

    base = parse_evidence_dict(_base_payload())
    assert isinstance(base, BaseEvidenceRecord)
    assert base.schema_name == BASE_SCHEMA

    gate_rec = parse_evidence_dict(_gate_payload())
    assert isinstance(gate_rec, GateEvidenceRecord)
    assert gate_rec.schema_name == GATE_SCHEMA

    approval = parse_evidence_dict(_approval_payload())
    assert isinstance(approval, ApprovalRecord)
    assert approval.schema_name == APPROVAL_SCHEMA


def test_property_16_local_never_satisfies_deployed_or_live_and_missing_resource() -> None:
    # Local claiming deployed=True is rejected.
    with pytest.raises(ValidationError):
        BaseEvidenceRecord.model_validate(
            _base_payload(kind="local", boundaries={"deployed": True})
        )

    # Local claiming live_access_verified=True is rejected.
    with pytest.raises(ValidationError):
        BaseEvidenceRecord.model_validate(
            _base_payload(kind="synthetic", boundaries={"live_access_verified": True})
        )

    # Missing resource_id on deployed/live cannot be recorded as pass.
    with pytest.raises(ValidationError):
        BaseEvidenceRecord.model_validate(
            _base_payload(
                kind="deployed",
                boundaries={"deployed": True, "live_access_verified": False},
                resource_id=None,
                outcome="pass",
            )
        )

    # fail/blocked without error_class is rejected.
    with pytest.raises(ValidationError):
        BaseEvidenceRecord.model_validate(_base_payload(outcome="blocked", error_class=None))

    # Secret pattern in evidence is rejected.
    with pytest.raises(ValidationError):
        BaseEvidenceRecord.model_validate(
            _base_payload(command="curl -H 'Authorization: Bearer sk_live_1234567890abcdef'")
        )

    # Local gate record never satisfies deployed or live requirement.
    local_gate = GateEvidenceRecord.model_validate(
        _gate_payload(kind="local", boundaries={"deployed": False, "live_access_verified": False})
    )
    assert local_gate.satisfies(required_kind="local") is True
    assert local_gate.satisfies(required_kind="deployed") is False
    assert local_gate.satisfies(required_kind="live") is False


def test_gate_and_approval_staleness_and_filename_format() -> None:
    gate_rec = GateEvidenceRecord.model_validate(_gate_payload())
    assert gate_rec.satisfies(required_kind="deployed") is True
    assert gate_rec.is_stale({"unrelated_input"}) is False
    assert gate_rec.is_stale({"image_digest"}) is True
    assert gate_rec.satisfies(required_kind="deployed", changed_inputs={"image_digest"}) is False

    fname = gate_evidence_filename("5.1", "vertex_primary", date(2026, 11, 19))
    assert fname == "gate-5.1-vertex_primary-2026-11-19.json"

    approval = ApprovalRecord.model_validate(_approval_payload())
    assert (
        approval.is_stale(
            current_input_hashes={"gate-5.1-vertex-2026-11-19.json": "b" * 64},
            today=date(2026, 12, 1),
        )
        is False
    )
    # Input hash drift makes approval stale.
    assert (
        approval.is_stale(
            current_input_hashes={"gate-5.1-vertex-2026-11-19.json": "c" * 64},
            today=date(2026, 12, 1),
        )
        is True
    )
    # Expiry makes approval stale.
    assert (
        approval.is_stale(
            current_input_hashes={"gate-5.1-vertex-2026-11-19.json": "b" * 64},
            today=date(2027, 2, 1),
        )
        is True
    )


def test_validate_evidence_cli_accepts_valid_and_rejects_invalid(tmp_path: Path) -> None:
    valid_path = tmp_path / "gate-5.1-vertex-2026-11-19.json"
    valid_path.write_text(json.dumps(_gate_payload()), encoding="utf-8")
    parsed = validate_evidence_file(valid_path)
    assert isinstance(parsed, GateEvidenceRecord)

    invalid_path = tmp_path / "bad.json"
    invalid_path.write_text(
        json.dumps(_base_payload(outcome="fail", error_class=None)), encoding="utf-8"
    )

    script = REPO_ROOT / "scripts" / "validate_evidence.py"
    ok = subprocess.run(  # noqa: S603
        [sys.executable, str(script), str(valid_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0
    assert "OK" in ok.stdout

    bad = subprocess.run(  # noqa: S603
        [sys.executable, str(script), str(invalid_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 1
    assert "FAIL" in bad.stderr


def test_active_kiro_hooks_exist_and_are_valid_json() -> None:
    """Operations task 14: active hooks in .kiro/hooks/ cover all four documented events."""
    hooks_dir = REPO_ROOT / ".kiro" / "hooks"
    hook_files = sorted(hooks_dir.glob("*.kiro.hook"))
    assert len(hook_files) == 4

    events_seen: set[str] = set()
    for path in hook_files:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        assert isinstance(data, dict)
        assert data.get("enabled") is True
        assert isinstance(data.get("name"), str) and data["name"].strip()
        assert isinstance(data.get("description"), str) and data["description"].strip()
        when = data.get("when")
        then = data.get("then")
        assert isinstance(when, dict) and isinstance(when.get("event"), str)
        assert isinstance(then, dict) and isinstance(then.get("type"), str)
        events_seen.add(when["event"])

    assert events_seen == {"PostFileSave", "PostTaskExec", "PreToolUse", "SessionStart"}
