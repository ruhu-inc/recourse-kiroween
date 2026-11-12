#!/usr/bin/env python3
"""Validate the per-feature spec set and the roadmap plan.

Run with --check (the only mode). For every spec folder named in
.kiro/specs/roadmap/implementation-plan.json it verifies that tasks.md lists
its tasks, that the closing "Task Dependency Graph" JSON block parses and names
exactly those tasks, that waves are numbered in order, hold each task once and
respect the plain "Needs: N.M" / "Depends on N.M" lines inside the file. It then
verifies the roadmap plan: every spec, task, edge and milestone reference
exists, milestones are acyclic, and the old-spec trace says "MISSING: none".
Standard library only. This validates planning data, not application behaviour.
"""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / ".kiro/specs/roadmap/implementation-plan.json"
SCHEMA = "recourse-spec-plan-2"
SPEC_FILES = ("requirements.md", "design.md", "tasks.md")
TASK_LINE = re.compile(r"^\s*- \[[ x-]\] (\d+(?:\.\d+)?)\.? (.+)$", re.M)
NEEDS_LINE = re.compile(
    r"^\s+- (?:Needs:?|Depends on) (\d+(?:\.\d+)?(?:(?:, | and |, and )\d+(?:\.\d+)?)*)\.?$", re.M)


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


def parse_tasks(folder):
    """Return (leaf ids, all ids, waves) for one spec's tasks.md."""
    source = (folder / "tasks.md").read_text()
    ids = [i for i, _ in TASK_LINE.findall(source)]
    require(len(ids) == len(set(ids)), f"{folder.name}: duplicate task id")
    groups = {i for i in ids if "." not in i}
    children = {g for i in ids if "." in i for g in [i.split(".")[0]]}
    leaves = {i for i in ids if "." in i or i not in children}
    require(children <= groups, f"{folder.name}: sub-task without a parent group")
    block = re.search(r"## Task Dependency Graph.*?```json\n(.*?)```", source, re.S)
    require(block, f"{folder.name}: no Task Dependency Graph JSON block")
    waves = json.loads(block.group(1))["waves"]
    require([w["id"] for w in waves] == list(range(len(waves))), f"{folder.name}: waves not numbered 0..n in order")
    wave_of = {}
    for wave in waves:
        for task in wave["tasks"]:
            require(task not in wave_of, f"{folder.name}: task {task} appears in two waves")
            wave_of[task] = wave["id"]
    require(set(wave_of) == leaves,
            f"{folder.name}: graph/task mismatch: missing from graph={sorted(leaves - set(wave_of))}; "
            f"unknown in graph={sorted(set(wave_of) - leaves)}")
    # A plain "Needs: N.M" line must point at tasks in an earlier wave.
    sections = re.split(r"(?m)^(?=\s*- \[[ x-]\] \d+(?:\.\d+)?\.? )", source)
    for section in sections[1:]:
        head = TASK_LINE.match(section)
        if not head or head.group(1) not in wave_of:
            continue
        for line in NEEDS_LINE.findall(section):
            for ref in re.findall(r"\d+(?:\.\d+)?", line):
                targets = [t for t in wave_of if t == ref or t.startswith(ref + ".")]
                require(targets, f"{folder.name}: task {head.group(1)} needs unknown {ref}")
                for target in targets:
                    require(wave_of[target] < wave_of[head.group(1)],
                            f"{folder.name}: task {head.group(1)} (wave {wave_of[head.group(1)]}) "
                            f"needs {target} (wave {wave_of[target]}), which is not in an earlier wave")
    return leaves, set(ids), len(waves)


def check_reference(ref, universe, where):
    spec, _, task = ref.partition(":")
    require(spec in universe, f"{where}: unknown spec in {ref}")
    require(task in universe[spec], f"{where}: {spec} has no task or group {task}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate (the only mode)")
    parser.parse_args()
    plan = json.loads(PLAN.read_text())
    require(plan["schema_version"] == SCHEMA, "Unknown schema")
    universe, total_leaves, total_waves = {}, 0, 0
    for key, relative in plan["specs"].items():
        folder = ROOT / relative
        for name in SPEC_FILES:
            require((folder / name).is_file(), f"Missing spec file: {relative}/{name}")
        leaves, ids, waves = parse_tasks(folder)
        universe[key] = ids
        total_leaves += len(leaves)
        total_waves += waves
    on_disk = {p.name for p in (ROOT / ".kiro/specs").iterdir() if p.is_dir()}
    listed = {Path(p).name for p in plan["specs"].values()}
    require(on_disk == listed, f"Spec folders differ from the plan: unlisted={sorted(on_disk - listed)}; missing={sorted(listed - on_disk)}")
    for edge in plan["cross_spec_edges"]:
        for ref in edge["from"] + edge["to"]:
            check_reference(ref, universe, "edge")
    require("not_modelled_edges" not in plan, "not_modelled_edges must be empty: model each edge or put it in backlog_edges")
    for edge in plan.get("backlog_edges", []):
        for ref in edge["from"]:
            check_reference(ref, universe, "backlog edge")
        require(edge["to_backlog"] and all(re.fullmatch(r"R\d\d(\.\d+)?", t) for t in edge["to_backlog"]),
                "backlog edge must name old criteria (for example R33)")
    milestones = {m["id"]: m for m in plan["milestones"]}
    require(len(milestones) == len(plan["milestones"]), "Duplicate milestone")
    graph = {k: m["depends_on"] for k, m in milestones.items()}
    for key, row in milestones.items():
        require(set(row["depends_on"]) <= set(milestones), f"Unknown milestone dependency: {key}")
        require(len(row["feeds"]) == len(set(row["feeds"])), f"Duplicate milestone feed: {key}")
        for ref in row["feeds"]:
            check_reference(ref, universe, key)
        closure(graph, key)
    require(set(milestones["M5"]["depends_on"]) == {"M4", "M7"}, "M5 must wait for M4 and M7")
    require({"M4", "M6", "M7"} <= closure(graph, "M5"), "M5 must follow M4, M6 and M7")
    trace = (ROOT / ".kiro/specs/roadmap/design.md").read_text()
    require("MISSING: none" in trace, "Roadmap trace no longer says 'MISSING: none'")
    print(f"PASS: {len(universe)} specs, {total_leaves} tasks in {total_waves} waves, "
          f"{len(plan['cross_spec_edges'])} cross-spec edges, {len(milestones)} milestones; "
          f"{len(plan.get('backlog_edges', []))} backlog edges.")
    print("This validates planning data, not application behaviour.")


if __name__ == "__main__":
    main()
