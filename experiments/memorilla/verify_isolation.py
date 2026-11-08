"""Verify the protected pre-experiment evidence and unchanged production context sources."""

from __future__ import annotations

import hashlib
import json
import subprocess

from corpus import ROOT


def main() -> None:
    repo = ROOT.parents[1]
    expected = json.loads((ROOT / "protected-evidence.json").read_text())
    checks = {
        name: hashlib.sha256((repo / name).read_bytes()).hexdigest() == sha
        for name, sha in expected.items()
    }
    capture = json.loads((ROOT / "results/current_context.json").read_text())
    sources = {
        name: hashlib.sha256((repo / name).read_bytes()).hexdigest() == sha
        for name, sha in capture["production_sources"].items()
    }
    changed = subprocess.check_output(
        ["git", "diff", "HEAD", "--name-only"], cwd=repo, text=True
    ).splitlines()
    outside = [name for name in changed if not name.startswith("experiments/memorilla/")]
    report = dict(
        kiro_evidence_unchanged=all(checks.values()),
        protected_files=checks,
        production_context_sources_unchanged=all(sources.values()),
        source_files=sources,
        tracked_changes_outside_experiment=outside,
        passed=all(checks.values()) and all(sources.values()) and not outside,
    )
    (ROOT / "results/isolation.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
