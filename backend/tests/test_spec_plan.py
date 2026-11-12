"""The per-feature specs and the roadmap plan stay consistent and gate-checked."""
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPECS = Path(".kiro/specs")
PLAN = SPECS / "roadmap/implementation-plan.json"
SAMPLE = "operations"  # any spec folder works; this one has leaf tasks in several waves


@pytest.fixture
def package(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts/sync_implementation_plan.py", tmp_path / "scripts")
    shutil.copytree(ROOT / SPECS, tmp_path / SPECS)
    return tmp_path


@pytest.fixture
def check_plan(package, monkeypatch):
    script = package / "scripts/sync_implementation_plan.py"
    spec = importlib.util.spec_from_file_location("sync_implementation_plan", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(sys, "argv", [str(script), "--check"])
    return module.main


def first_leaf(source):
    return re.search(r"^  - \[[ x-]\] (\d+\.\d+) .+$", source, re.M)


def test_check_accepts_the_real_specs(check_plan, capsys):
    check_plan()
    assert "14 specs" in capsys.readouterr().out


@pytest.mark.parametrize("state", [" ", "x", "-"])
def test_check_accepts_kiro_states_without_rewriting_evidence(package, check_plan, state):
    path = package / SPECS / SAMPLE / "tasks.md"
    match = first_leaf(path.read_text())
    line = re.sub(r"\[[ x-]\]", f"[{state}]", match.group(0), count=1)
    source = path.read_text().replace(match.group(0), line)
    path.write_text(source)
    check_plan()
    assert path.read_text() == source


@pytest.mark.parametrize("change", ["missing", "unexpected"])
def test_check_rejects_task_inventory_drift(package, check_plan, change):
    path = package / SPECS / SAMPLE / "tasks.md"
    source = path.read_text()
    match = first_leaf(source)
    if change == "missing":
        source = source.replace(match.group(0), "")
    else:
        extra = match.group(0) + "\n  - [ ] 99.99 Unplanned work"
        source = source.replace(match.group(0), extra)
    path.write_text(source)
    with pytest.raises(ValueError, match="graph/task mismatch|sub-task without"):
        check_plan()


def test_check_rejects_a_task_in_two_waves(package, check_plan):
    path = package / SPECS / SAMPLE / "tasks.md"
    source = path.read_text()
    block = re.search(r"```json\n(.*?)```", source, re.S)
    graph = json.loads(block.group(1))
    graph["waves"][1]["tasks"].append(graph["waves"][0]["tasks"][0])
    body = json.dumps(graph, indent=2) + "\n"
    path.write_text(source[: block.start(1)] + body + source[block.end(1):])
    with pytest.raises(ValueError, match="appears in two waves"):
        check_plan()


def test_check_rejects_a_dangling_milestone_feed(package, check_plan):
    path = package / PLAN
    plan = json.loads(path.read_text())
    plan["milestones"][0]["feeds"].append("operations:99.99")
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="no task or group"):
        check_plan()


def test_check_rejects_a_release_gate_bypass(package, check_plan):
    path = package / PLAN
    plan = json.loads(path.read_text())
    next(m for m in plan["milestones"] if m["id"] == "M5")["depends_on"] = ["M4"]
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="M5"):
        check_plan()


def test_check_rejects_a_missing_trace_result(package, check_plan):
    path = package / SPECS / "roadmap/design.md"
    path.write_text(path.read_text().replace("MISSING: none", "MISSING: some"))
    with pytest.raises(ValueError, match="MISSING: none"):
        check_plan()
