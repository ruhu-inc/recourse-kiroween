#!/usr/bin/env python3
"""Refresh inventory after reviewed edits; never use to conceal missing inputs."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = (
    "01-product-specification", "02-experience-and-workflows",
    "03-agents-and-trust", "04-architecture-and-data", "05-delivery-and-validation",
    "06-research-and-decisions", "07-agent-network-memory-and-runtime",
    "08-agent-protocol-and-runtime-contracts", "09-professional-autonomy-and-agent-builder",
    "10-legal-research-advice-and-documents", "11-build-readiness-and-enforcement",
    "12-industry-lessons-and-model-improvement",
    "13-legal-agents-and-professional-coordination",
)
STEERING = ("opensrc-references", "package-integrity", "product", "stack", "trust-and-implementation")
READING_SOURCES = (
    tuple(f"docs/{name}.md" for name in DOCUMENTS)
    + tuple(f".kiro/specs/public-platform/{name}.md" for name in ("requirements", "design", "tasks"))
    + tuple(f".kiro/steering/{name}.md" for name in STEERING)
)
PACKAGE_PATHS = (
    "README.md", "KIRO_START_HERE.md", "LICENSE", "Recourse-Platform-Foundation.md",
    "Recourse-Platform-Foundation.html", ".kiro/hooks/README.md",
    ".kiro/specs/public-platform/implementation-plan.json",
    "scripts/sync_implementation_plan.py", "scripts/check_spec_package.py",
    "scripts/refresh_spec_manifest.py",
) + READING_SOURCES


def main():
    manifest_path = ROOT / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    entries = []
    for name in sorted(PACKAGE_PATHS):
        path = ROOT / name
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(ROOT):
            raise SystemExit(f"Refusing refresh: missing or non-local file {path}")
        data = path.read_bytes()
        entries.append({"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    manifest["files"] = entries
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Recorded {len(entries)} files for version {manifest['version']} at {ROOT}")


if __name__ == "__main__":
    main()
