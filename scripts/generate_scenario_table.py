#!/usr/bin/env python3
"""Scan backend/tests/ for @pytest.mark.scenario(...) markers and emit a coverage table.

Covers all 68 roadmap acceptance scenarios:
- A01..A16 (docs/09 section 9)
- RDA01..RDA24 (docs/10 section 9)
- B01..B28 (docs/11 section 8)

Usage:
    python3 scripts/generate_scenario_table.py
    python3 scripts/generate_scenario_table.py --strict   # exit 1 if any unknown IDs
"""
from __future__ import annotations

import argparse
import ast
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
TESTS_DIR = REPO_ROOT / "backend" / "tests"

ALL_SCENARIOS: list[str] = (
    [f"A{i:02d}" for i in range(1, 17)]
    + [f"RDA{i:02d}" for i in range(1, 25)]
    + [f"B{i:02d}" for i in range(1, 29)]
)
VALID_SCENARIOS: frozenset[str] = frozenset(ALL_SCENARIOS)

BLOCKED_REASONS: dict[str, str] = {
    "RDA12": "BLOCKED (no OCR provider configured)",
    "RDA24": "BLOCKED (requires OCR, viewer, and full upload-to-opinion journey)",
    "B25": "BLOCKED (frozen category evaluation datasets not yet built; RM2)",
    "B26": "BLOCKED (frozen category evaluation datasets not yet built; RM2)",
    "B27": "BLOCKED (frozen category evaluation datasets not yet built; RM2)",
}


def _extract_scenario_ids(decorators: list[ast.expr]) -> list[str]:
    """Return all scenario IDs from @pytest.mark.scenario(...) decorators."""
    ids: list[str] = []
    for dec in decorators:
        if not isinstance(dec, ast.Call):
            continue
        func = dec.func
        # Match pytest.mark.scenario(...) or mark.scenario(...)
        if isinstance(func, ast.Attribute) and func.attr == "scenario":
            for arg in dec.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    ids.append(arg.value)
            for kw in dec.keywords:
                if kw.arg == "id" and isinstance(kw.value, ast.Constant) and isinstance(
                    kw.value.value, str
                ):
                    ids.append(kw.value.value)
    return ids


def scan_tests(tests_dir: pathlib.Path) -> tuple[dict[str, list[str]], list[tuple[str, str]]]:
    """Scan all test_*.py files under tests_dir for scenario markers.

    Returns:
        (mapping of scenario_id -> sorted list of node IDs, list of (unknown_id, node_id))
    """
    coverage: dict[str, list[str]] = {sid: [] for sid in ALL_SCENARIOS}
    unknown: list[tuple[str, str]] = []

    for path in sorted(tests_dir.rglob("test_*.py")):
        rel = path.relative_to(tests_dir.parent).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

        for node in tree.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                if not node.name.startswith("test_"):
                    continue
                node_id = f"{rel}::{node.name}"
                for sid in _extract_scenario_ids(node.decorator_list):
                    if sid in coverage:
                        coverage[sid].append(node_id)
                    else:
                        unknown.append((sid, node_id))
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                class_ids = _extract_scenario_ids(node.decorator_list)
                for item in node.body:
                    if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and (
                        item.name.startswith("test_")
                    ):
                        node_id = f"{rel}::{node.name}::{item.name}"
                        for sid in class_ids + _extract_scenario_ids(item.decorator_list):
                            if sid in coverage:
                                coverage[sid].append(node_id)
                            else:
                                unknown.append((sid, node_id))

    for sid in coverage:
        coverage[sid] = sorted(set(coverage[sid]))
    return coverage, unknown


def format_markdown(coverage: dict[str, list[str]]) -> str:
    """Format the coverage map as a Markdown table plus family summary."""
    lines: list[str] = [
        "# Roadmap Acceptance Scenario Coverage",
        "",
        "| Scenario | Status | Covering Tests |",
        "|---|---|---|",
    ]
    covered_count = 0
    blocked_count = 0
    uncovered_count = 0

    for sid in ALL_SCENARIOS:
        tests = coverage[sid]
        if tests:
            covered_count += 1
            status = "COVERED"
            rendered = "<br>".join(f"`{t}`" for t in tests)
        elif sid in BLOCKED_REASONS:
            blocked_count += 1
            status = "BLOCKED"
            rendered = BLOCKED_REASONS[sid]
        else:
            uncovered_count += 1
            status = "UNCOVERED"
            rendered = "—"
        lines.append(f"| {sid} | {status} | {rendered} |")

    def _family_summary(prefix: str, ids: list[str]) -> str:
        cov = sum(1 for s in ids if coverage[s])
        blk = sum(1 for s in ids if not coverage[s] and s in BLOCKED_REASONS)
        unc = len(ids) - cov - blk
        return f"- **{prefix}**: {cov}/{len(ids)} covered, {blk} blocked, {unc} uncovered"

    a_ids = [s for s in ALL_SCENARIOS if s.startswith("A")]
    rda_ids = [s for s in ALL_SCENARIOS if s.startswith("RDA")]
    b_ids = [s for s in ALL_SCENARIOS if s.startswith("B")]

    lines.extend(
        [
            "",
            "## Summary",
            "",
            f"- **Total**: {covered_count}/{len(ALL_SCENARIOS)} covered, "
            f"{blocked_count} blocked, {uncovered_count} uncovered",
            _family_summary("A01–A16", a_ids),
            _family_summary("RDA01–RDA24", rda_ids),
            _family_summary("B01–B28", b_ids),
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate roadmap scenario coverage table.")
    parser.add_argument(
        "--tests-dir",
        type=pathlib.Path,
        default=TESTS_DIR,
        help="Path to backend/tests directory",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any unknown scenario IDs or UNCOVERED scenarios exist.",
    )
    args = parser.parse_args(argv)

    coverage, unknown = scan_tests(args.tests_dir)
    if unknown:
        for sid, node_id in unknown:
            print(f"ERROR: unknown scenario ID {sid!r} on {node_id}", file=sys.stderr)
        return 1

    print(format_markdown(coverage))

    if args.strict:
        uncovered = [s for s in ALL_SCENARIOS if not coverage[s] and s not in BLOCKED_REASONS]
        if uncovered:
            print(f"\nERROR: uncovered scenarios: {', '.join(uncovered)}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
