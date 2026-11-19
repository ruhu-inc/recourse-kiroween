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
    for name in ("sync_implementation_plan.py", "check_roadmap.py", "old_spec_frozen.json"):
        shutil.copy2(ROOT / "scripts" / name, tmp_path / "scripts")
    shutil.copytree(ROOT / SPECS, tmp_path / SPECS)
    shutil.copytree(ROOT / "backend/evidence", tmp_path / "backend/evidence")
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
    assert "16 specs" in capsys.readouterr().out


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


def test_check_rejects_edges_left_as_not_modelled(package, check_plan):
    path = package / PLAN
    plan = json.loads(path.read_text())
    plan["not_modelled_edges"] = ["a -> b: no task ids"]
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="not_modelled_edges"):
        check_plan()


def test_check_rejects_a_backlog_edge_from_a_missing_task(package, check_plan):
    path = package / PLAN
    plan = json.loads(path.read_text())
    # The real plan holds no backlog edge since legal agents became a spec (D51), so build one.
    plan["backlog_edges"] = [{"from": ["budgets:99.9"], "to_backlog": ["R33"], "reason": "test"}]
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="no task or group"):
        check_plan()


# ---- scripts/check_roadmap.py (roadmap task 2.1) ----

def load_roadmap_checker(package):
    script = package / "scripts/check_roadmap.py"
    spec = importlib.util.spec_from_file_location("check_roadmap_under_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def roadmap(package):
    module = load_roadmap_checker(package)
    return lambda: module.run(package)


def edit(path, old, new, count=1):
    source = path.read_text()
    assert old in source, f"{old!r} not found in {path}"
    path.write_text(source.replace(old, new, count))


@pytest.mark.parametrize(
    "name",
    [
        "trace-criteria", "trace-tasks", "reverse-trace", "open-questions",
        "edges", "milestones", "evidence",
    ],
)
def test_roadmap_checks_pass_on_the_real_repo(roadmap, name):
    assert roadmap()[name] == []


def design_row(package, prefix):
    text = (package / SPECS / "roadmap/design.md").read_text()
    return next(line for line in text.splitlines() if line.startswith(prefix))


def test_roadmap_trace_rejects_a_criterion_without_a_row(package, roadmap):
    edit(package / SPECS / "roadmap/design.md", design_row(package, "| R05.1 |") + "\n", "")
    assert any(e.startswith("R05.1: no row") for e in roadmap()["trace-criteria"])


def test_roadmap_trace_rejects_an_old_task_without_a_row(package, roadmap):
    edit(package / SPECS / "roadmap/design.md", design_row(package, "| 1.1 |") + "\n", "")
    assert any(e.startswith("old task 1.1: no row") for e in roadmap()["trace-tasks"])


def test_roadmap_edges_reject_a_plan_edge_missing_from_the_design(package, roadmap):
    path = package / PLAN
    plan = json.loads(path.read_text())
    plan["cross_spec_edges"].pop(0)
    path.write_text(json.dumps(plan))
    assert roadmap()["edges"]


def test_roadmap_edges_reject_a_cycle(package, roadmap):
    path = package / PLAN
    plan = json.loads(path.read_text())
    edge = plan["cross_spec_edges"][0]
    plan["cross_spec_edges"].append({"from": edge["to"][:1], "to": edge["from"], "reason": "cycle"})
    path.write_text(json.dumps(plan))
    assert any("form a cycle" in e for e in roadmap()["edges"])


def test_roadmap_milestones_reject_an_exit_task_the_old_spec_never_had(package, roadmap):
    path = package / PLAN
    plan = json.loads(path.read_text())
    plan["milestones"][0]["old_exit_tasks"].append("99.9")
    path.write_text(json.dumps(plan))
    assert any("exit task 99.9 is not an old task" in e for e in roadmap()["milestones"])


def test_roadmap_trace_rejects_a_missing_status(package, roadmap):
    row = design_row(package, "| R05.1 |")
    edit(package / SPECS / "roadmap/design.md", row, row.replace("| Carried |", "| MISSING |"))
    assert any(e.startswith("R05.1: status is") for e in roadmap()["trace-criteria"])


def test_roadmap_reverse_trace_rejects_an_unknown_old_criterion(package, roadmap):
    path = package / SPECS / "consent-and-agent-network/requirements.md"
    edit(path, "_Traces to old spec: R04.2, R04.4", "_Traces to old spec: R04.2, R04.99")
    assert any("old criterion R04.99 does not exist" in e for e in roadmap()["reverse-trace"])


def test_roadmap_open_questions_reject_a_question_missing_from_the_index(package, roadmap):
    path = package / SPECS / "operations/requirements.md"
    text = path.read_text()
    body = text.split("\n## Open questions", 1)[1].split("\n## ", 1)[0]
    last = max(int(n) for n in re.findall(r"(?m)^(\d+)\. \*\*", body))
    extra = f"\n{last + 1}. **Unindexed.** A question nobody indexed.\n"
    path.write_text(text.replace(body, body.rstrip("\n") + "\n" + extra, 1))
    errors = roadmap()["open-questions"]
    assert any(e.startswith(f"operations Q{last + 1}: listed 0 times") for e in errors)


def test_roadmap_open_questions_index_keeps_no_hand_written_total(package, roadmap):
    # The index derives any count from its rows; a hand-written total is not kept.
    path = package / SPECS / "roadmap/requirements.md"
    text = path.read_text()
    assert "Counts: " not in text.split("\n## Open questions", 1)[1]
    # If one is added back, the checker still holds it to the specs.
    path.write_text(text.rstrip("\n") + "\nCounts: operations 1.\n")
    errors = roadmap()["open-questions"]
    assert any("index count line says operations 1" in e for e in errors)


def test_roadmap_milestones_reject_a_missing_feeding_task(package, roadmap):
    path = package / PLAN
    plan = json.loads(path.read_text())
    plan["milestones"][0]["feeds"].append("operations:99.9")
    path.write_text(json.dumps(plan))
    assert any("feeding task operations:99.9 does not exist" in e for e in roadmap()["milestones"])


def test_roadmap_milestones_reject_an_unknown_gate_scenario(package, roadmap):
    path = package / PLAN
    plan = json.loads(path.read_text())
    plan["milestones"][1]["gates"] = "B01-B04 as one check; A99"
    path.write_text(json.dumps(plan))
    assert any("scenario A99" in e for e in roadmap()["milestones"])


def test_roadmap_milestones_reject_a_design_table_that_differs_from_the_plan(package, roadmap):
    edit(package / SPECS / "roadmap/design.md", "| 2.3, 3.7 |", "| 2.3 |")
    assert any(e.startswith("M1: design.md exit items") for e in roadmap()["milestones"])


def test_roadmap_milestones_reject_met_before_its_dependency(package, roadmap):
    edit(package / SPECS / "roadmap/design.md", "| M1 | Not met |", "| M1 | Met |")
    assert any("M1 is recorded Met but M0" in e for e in roadmap()["milestones"])


def test_roadmap_command_line_passes_on_the_real_repo(package):
    import subprocess

    command = [sys.executable, str(package / "scripts/check_roadmap.py"), "--root", str(package)]
    done = subprocess.run(command, capture_output=True, text=True)  # noqa: S603
    assert done.returncode == 0, done.stdout
    assert "FAIL" not in done.stdout


def test_roadmap_evidence_rejects_a_missing_a_malformed_and_a_shapeless_file(package, roadmap):
    folder = package / "backend/evidence"
    (folder / "local-acceptance-checks-2026-11-08.json").unlink()
    (folder / "local-gemini-checks-2026-11-07.json").write_text("{not json")
    (folder / "kiroween-rules-review-2026-11-06.json").write_text(json.dumps({"hello": 1}))
    errors = roadmap()["evidence"]
    assert any(e.startswith("local-acceptance-checks-2026-11-08.json: cited") for e in errors)
    assert any(e.startswith("local-gemini-checks-2026-11-07.json: not valid JSON") for e in errors)
    assert any(e.startswith("kiroween-rules-review-2026-11-06.json: no date") for e in errors)


def test_roadmap_evidence_checks_gate_records(package, roadmap):
    gates = package / "backend/evidence/gates"
    gates.mkdir()
    schema = "recourse-gate-evidence-v1"
    (gates / "gate-5.1-vertex.json").write_text(json.dumps({"schema": schema, "gate": "5.1"}))
    good = {
        "schema": schema, "gate": "5.2", "kind": "local", "build": "abc",
        "checked_at": "2026-11-12", "checked_by": "tool", "outcome": "blocked",
        "stale_if": "x", "deployed": True,
    }
    (gates / "gate-5.2-bedrock.json").write_text(json.dumps(good))
    errors = roadmap()["evidence"]
    assert any("gate-5.1-vertex.json: gate record lacks" in e for e in errors)
    assert any("local record claims deployed" in e for e in errors)
    assert any("without error_class" in e for e in errors)
    assert any("stale_if is not a list" in e for e in errors)


def test_roadmap_command_line_exits_non_zero_on_a_failure(package):
    import subprocess
    path = package / SPECS / "roadmap/design.md"
    edit(path, design_row(package, "| R05.1 |") + "\n", "")
    command = [sys.executable, str(package / "scripts/check_roadmap.py"), "--root", str(package)]
    done = subprocess.run(command, capture_output=True, text=True)  # noqa: S603
    assert done.returncode == 1
    assert "FAIL trace-criteria" in done.stdout and "PASS trace-tasks" in done.stdout
