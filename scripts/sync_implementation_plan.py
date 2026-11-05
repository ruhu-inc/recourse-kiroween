#!/usr/bin/env python3
"""Validate the implementation DAG and render its task/milestone tables.

Run without arguments to refresh tasks.md; --check detects stale generated text.
Standard library only. This validates planning data, not application behaviour.
"""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / ".kiro/specs/public-platform"
BEGIN = "<!-- BEGIN GENERATED IMPLEMENTATION PLAN -->"
END = "<!-- END GENERATED IMPLEMENTATION PLAN -->"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def closure(graph, node, active=None, memo=None):
    active = set() if active is None else active
    memo = {} if memo is None else memo
    if node in memo:
        return memo[node]
    require(node not in active, f"Dependency cycle at {node}")
    active.add(node)
    result = {node}
    for dependency in graph[node]:
        result.update(closure(graph, dependency, active, memo))
    active.remove(node)
    memo[node] = result
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = json.loads((SPEC / "implementation-plan.json").read_text())
    require(data["schema_version"] == "alvary-implementation-plan-1", "Unknown schema")
    source = (SPEC / "tasks.md").read_text()
    # Kiro uses [-] for an in-progress task; it still belongs to the plan.
    checklist = re.findall(r"^  - \[[ x-]\] (\d+\.\d+) (.+)$", source, re.M)
    require(len(checklist) == len(dict(checklist)), "Duplicate checklist task")
    titles = dict(checklist)
    records = data["tasks"]
    tasks = {row["id"]: row for row in records}
    require(len(tasks) == len(records), "Duplicate task node")
    require(
        set(tasks) == set(titles),
        f"Task model/checklist mismatch: missing={sorted(set(tasks) - set(titles))}; "
        f"unexpected={sorted(set(titles) - set(tasks))}",
    )
    graph = {key: row["depends_on"] for key, row in tasks.items()}
    for key, row in tasks.items():
        deps = graph[key]
        require(len(deps) == len(set(deps)), f"Duplicate prerequisite: {key}")
        require(set(deps) <= set(tasks), f"Unknown prerequisite: {key}")
        require(row["scope"] in {"P0", "deferred"}, f"Unknown scope: {key}")
        require((row["scope"] == "deferred") == key.startswith("11."), f"Scope drift: {key}")
        closure(graph, key)
        if row["scope"] == "P0":
            require(all(tasks[d]["scope"] == "P0" for d in deps), f"P0 gated on deferred work: {key}")

    milestone_records = data["milestones"]
    milestones = {row["id"]: row for row in milestone_records}
    require(len(milestones) == len(milestone_records), "Duplicate milestone")
    milestone_graph = {key: row["depends_on"] for key, row in milestones.items()}
    for key, row in milestones.items():
        require(set(row["depends_on"]) <= set(milestones), f"Unknown milestone dependency: {key}")
        require(row["exit_tasks"] and set(row["exit_tasks"]) <= set(tasks), f"Invalid exit tasks: {key}")
        require(len(row["exit_tasks"]) == len(set(row["exit_tasks"])), f"Duplicate milestone exit: {key}")
        closure(milestone_graph, key)

    def milestone_tasks(key):
        covered = set()
        for ancestor in closure(milestone_graph, key):
            for task_id in milestones[ancestor]["exit_tasks"]:
                covered.update(closure(graph, task_id))
        return covered

    all_covered = set().union(*(milestone_tasks(key) for key in milestones))
    p0 = {key for key, row in tasks.items() if row["scope"] == "P0"}
    require(all_covered == p0, f"Milestone P0 coverage mismatch: {p0 ^ all_covered}")
    early = milestone_tasks("M2")
    require({"3.8", "4.3", "6.7", "7.1", "7.2", "7.5", "8.2"} <= early, "Early network lacks core controls")
    require(not ({"5.6", "5.16", "6.10", "10.15"} & early), "Early network accidentally gated on full research/publication/release work")
    require({"5.16", "6.11", "6.12", "8.10", "8.11"} <= milestone_tasks("M4"), "Full P0 integration missing core scope")
    require({"10.3", "10.11", "9.4"} <= closure(graph, "10.7"), "Pilot approval lacks readiness evidence")
    require(not ({"10.4", "10.6"} & closure(graph, "10.7")), "Pilot approval wrongly depends on demo packaging/video")
    require({"10.7", "10.14", "10.11", "6.13"} <= closure(graph, "10.15"), "Activation bypasses pilot/readiness")
    require(not ({"10.7", "10.14", "10.15"} & closure(graph, "6.13")), "Activation-control implementation has a release cycle")
    require("10.12" in closure(graph, "5.2"), "Legal generation must follow dataset preparation")
    require({"1.3", "5.17", "10.11"} <= milestone_tasks("M4"), "Real application integration lacks live evidence")
    require({"10.11", "10.15"} <= closure(graph, "10.6"), "Recording bypasses live integration or category activation")
    require("M7" in closure(milestone_graph, "M5"), "Recording milestone bypasses authorised release")
    require(not ({"10.4", "10.6"} & closure(graph, "10.15")), "Autonomous release wrongly depends on recording")

    # Compute waves: topological layers over the prerequisite graph. A task's
    # wave is 1 + the max wave of its prerequisites (0 if it has none).
    import json as _json
    wave_of: dict[str, int] = {}

    def _wave(node: str) -> int:
        if node in wave_of:
            return wave_of[node]
        deps = graph[node]
        w = 0 if not deps else 1 + max(_wave(d) for d in deps)
        wave_of[node] = w
        return w

    for key in tasks:
        _wave(key)
    max_wave = max(wave_of.values()) if wave_of else 0
    waves = [
        {"id": w, "tasks": sorted(k for k, v in wave_of.items() if v == w)}
        for w in range(max_wave + 1)
    ]
    waves_json = _json.dumps({"waves": waves}, indent=2)

    lines = [BEGIN,
             "## Task Dependency Graph", "",
             "The milestone and prerequisite tables below express the task dependency graph: each task lists the tasks that must complete before it, and milestones group exit tasks with their transitive prerequisites. This is the canonical readable view of implementation-plan.json.", "",
             "```json", waves_json, "```", "",
             "## Milestones and exit evidence", "",
             "Milestones are evidence checkpoints, not dates or barriers to unrelated ready work. Completion includes each listed exit task and its transitive prerequisites. Milestone IDs are stable identifiers, not execution order: M4 integration → M6 pilot entry → M7 authorised activation → M5 recording/submission. Release never depends on making a video.", "",
             "| Milestone | Milestone prerequisites | Exit tasks | Required evidence |",
             "|---|---|---|---|"]
    for row in milestone_records:
        lines.append(f"| {row['id']} — {row['title']} | {', '.join(row['depends_on']) or 'None'} | {', '.join(row['exit_tasks'])} | {row['acceptance']} |")
    lines += ["", "## Direct task prerequisites", "",
              "All dependencies are AND prerequisites. None means ready to start subject to the task's permissions and scope. Read the task description above for its deliverable; live deployment always retains the release gates. Deferred rows require separate P1 approval.", "",
              "| Task | Scope | Must complete first |", "|---|---|---|"]
    for row in records:
        lines.append(f"| {row['id']} | {row['scope']} | {', '.join(row['depends_on']) or 'None'} |")
    lines += ["", END]
    rendered = "\n".join(lines)
    if BEGIN in source:
        require(source.count(BEGIN) == source.count(END) == 1, "Malformed generated markers")
        start = source.index(BEGIN)
        end = source.index(END) + len(END)
        updated = source[:start] + rendered + source[end:]
    else:
        require(END not in source, "Missing opening marker")
        updated = source.rstrip() + "\n\n" + rendered + "\n"
    if args.check:
        require(source == updated, "Generated tables stale; run scripts/sync_implementation_plan.py")
    else:
        (SPEC / "tasks.md").write_text(updated)
    print(f"PASS: {len(p0)} P0 tasks, {len(tasks) - len(p0)} deferred tasks, {len(milestones)} milestones; acyclic, complete and gate-checked.")


if __name__ == "__main__":
    main()
