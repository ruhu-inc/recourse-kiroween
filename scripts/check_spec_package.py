#!/usr/bin/env python3
"""Check a complete documentation handoff using only the Python standard library."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

from refresh_spec_manifest import PACKAGE_PATHS, READING_SOURCES, ROOT


def check():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-version", required=True, help="Version supplied by the handoff, not inferred from the copy")
    args = parser.parse_args()
    print(f"Specification root: {ROOT}", flush=True)
    errors = []
    for name in (*PACKAGE_PATHS, "manifest.json"):
        path = ROOT / name
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            errors.append(f"Missing or non-local required file: {path}")
    if errors:
        return errors
    manifest = json.loads((ROOT / "manifest.json").read_text())
    version = manifest.get("version")
    print(f"Package version: {version}; expected: {args.expected_version}", flush=True)
    if version != args.expected_version:
        errors.append("Wrong package version; obtain the expected complete handoff")
    entries = manifest["files"]
    names = [entry["path"] for entry in entries]
    if len(set(names)) != len(names) or set(names) != set(PACKAGE_PATHS):
        errors.append("Manifest inventory differs from the required package files")
    for entry in entries:
        name = entry["path"]
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts or name not in PACKAGE_PATHS:
            errors.append(f"Unexpected manifest path: {name}")
            continue
        data = (ROOT / name).read_bytes()
        if len(data) != entry.get("bytes") or hashlib.sha256(data).hexdigest() != entry.get("sha256"):
            errors.append(f"Snapshot mismatch: {name}; inspect changes before refreshing the inventory")
    spec = ROOT / ".kiro/specs/public-platform"
    plan = json.loads((spec / "implementation-plan.json").read_text())
    if plan.get("foundation_version") != version:
        errors.append("Plan foundation_version differs from the manifest")
    for name in ("requirements.md", "design.md"):
        text = (spec / name).read_text()
        if "legal-assessment-2" not in text or "legal-assessment-1" in text:
            errors.append(f"Canonical schema mismatch in {name}; expected legal-assessment-2")
    for name in (".kiro/specs/public-platform/design.md", ".kiro/steering/stack.md"):
        text = (ROOT / name).read_text()
        if "europe-west1" not in text or "me-west1" in text:
            errors.append(f"Region mismatch in {name}; expected europe-west1")
    combined = (ROOT / "Recourse-Platform-Foundation.md").read_text()
    sections = re.split(r"<!-- Source: ([^\n]+) -->\n", combined)
    if sections[1::2] != list(READING_SOURCES):
        errors.append("Combined Markdown source inventory/order is incomplete")
    for name, body in zip(sections[1::2], sections[2::2]):
        if name not in READING_SOURCES:
            continue
        source = (ROOT / name).read_text()
        source = re.sub(r"\A---\n.*?\n---\n", "", source, count=1, flags=re.S)
        if body.strip() != source.strip():
            errors.append(f"Stale combined Markdown section: {name}")
    if f"Version {version}" not in combined or f"Version {version}" not in (ROOT / "Recourse-Platform-Foundation.html").read_text():
        errors.append("Reading edition version does not match the manifest")
    if errors:
        return errors
    result = subprocess.run([sys.executable, str(ROOT / "scripts/sync_implementation_plan.py"), "--check"], cwd=ROOT, check=False)
    if result.returncode:
        errors.append("Prerequisite/milestone validation failed")
    else:
        print(f"PASS: {len(names)} files verified; reading sources current; legal-assessment-2; europe-west1.")
        print("This validates the specification package, not implementation, legal quality or live readiness.")
    return errors


if __name__ == "__main__":
    try:
        failures = check()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        failures = [f"Cannot validate package at {ROOT}: {exc}"]
    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    sys.exit(1 if failures else 0)
