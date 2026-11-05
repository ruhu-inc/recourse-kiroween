"""Kiro task states preserve the complete, gate-checked implementation plan."""
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = Path(".kiro/specs/public-platform")


@pytest.fixture
def package(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / SPEC).mkdir(parents=True)
    shutil.copy2(ROOT / "scripts/sync_implementation_plan.py", tmp_path / "scripts")
    for name in ("tasks.md", "implementation-plan.json"):
        shutil.copy2(ROOT / SPEC / name, tmp_path / SPEC / name)
    return tmp_path


@pytest.fixture
def check_plan(package, monkeypatch):
    script = package / "scripts/sync_implementation_plan.py"
    spec = importlib.util.spec_from_file_location("sync_implementation_plan", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(sys, "argv", [str(script), "--check"])
    return module.main


@pytest.mark.parametrize("state", [" ", "x", "-"])
def test_check_accepts_kiro_states_without_rewriting_evidence(package, check_plan, capsys, state):
    path = package / SPEC / "tasks.md"
    source = re.sub(r"^(  - )\[[ x-]\]( 10\.5 )", rf"\g<1>[{state}]\2",
                    path.read_text(), flags=re.M)
    path.write_text(source)
    check_plan()
    assert "92 P0 tasks, 6 deferred tasks, 8 milestones" in capsys.readouterr().out
    assert path.read_text() == source


@pytest.mark.parametrize("change", ["missing", "duplicate", "unexpected"])
def test_check_still_rejects_task_inventory_drift(package, check_plan, change):
    path = package / SPEC / "tasks.md"
    source = path.read_text()
    task = re.search(r"^  - \[[ x-]\] 10\.5 .+$", source, re.M).group()
    if change == "missing":
        source = source.replace(task, "")
    elif change == "duplicate":
        source = source.replace(task, task + "\n" + task)
    else:
        source = source.replace(task, task + "\n  - [ ] 10.99 Unplanned work")
    path.write_text(source)
    message = ("Duplicate checklist task" if change == "duplicate"
               else "Task model/checklist mismatch")
    with pytest.raises(ValueError, match=message):
        check_plan()


def test_check_still_rejects_release_gate_bypass(package, check_plan):
    path = package / SPEC / "implementation-plan.json"
    plan = json.loads(path.read_text())
    task = next(t for t in plan["tasks"] if t["id"] == "10.15")
    task["depends_on"] = []
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError):
        check_plan()
