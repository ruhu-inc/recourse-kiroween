#!/usr/bin/env python3
"""Refresh the combined reading edition and the manifest after reviewed edits.

  refresh_spec_manifest.py                  record sizes and SHA-256 in manifest.json
  refresh_spec_manifest.py --rebuild-reading  also rebuild Recourse-Platform-Foundation.md
                                            from its sources (the text before the
                                            first source marker is kept as written)

Never use this to conceal missing inputs. Standard library only.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
READING = "Recourse-Platform-Foundation.md"
DOCUMENTS = (
    "01-product-specification", "02-experience-and-workflows",
    "03-agents-and-trust", "04-architecture-and-data", "05-delivery-and-validation",
    "06-research-and-decisions", "07-agent-network-memory-and-runtime",
    "08-agent-protocol-and-runtime-contracts", "09-professional-autonomy-and-agent-builder",
    "10-legal-research-advice-and-documents", "11-build-readiness-and-enforcement",
    "12-industry-lessons-and-model-improvement",
    "13-legal-agents-and-professional-coordination", "14-agent-handles",
)
# The roadmap first: it holds the plan, milestones and gates the others are read against.
SPECS = (
    "roadmap", "identity-and-organisations", "durable-runtime", "matters-and-memory",
    "usage-budgets", "professional-presence", "private-documents", "personal-agent",
    "consent-and-agent-network", "legal-research", "professional-agent-builder",
    "professional-agent-runtime", "screening-and-consultation", "legal-agents", "billing",
    "mobile-app", "operations",
)
SPEC_FILES = ("requirements", "design", "tasks")
STEERING = ("opensrc-references", "package-integrity", "product", "stack", "trust-and-implementation")
READING_SOURCES = (
    tuple(f"docs/{name}.md" for name in DOCUMENTS)
    + tuple(f".kiro/specs/{spec}/{name}.md" for spec in SPECS for name in SPEC_FILES)
    + tuple(f".kiro/steering/{name}.md" for name in STEERING)
)
# The reading edition is Markdown only. The earlier HTML edition had no generator in
# the repository and is not part of the package.
PACKAGE_PATHS = (
    "README.md", "KIRO_START_HERE.md", "LICENSE", READING, ".kiro/hooks/README.md",
    ".kiro/specs/roadmap/implementation-plan.json",
    "scripts/sync_implementation_plan.py", "scripts/check_spec_package.py",
    "scripts/refresh_spec_manifest.py",
) + READING_SOURCES


def source_body(name):
    text = (ROOT / name).read_text()
    return re.sub(r"\A---\n.*?\n---\n", "", text, count=1, flags=re.S).strip()


def rebuild_reading():
    path = ROOT / READING
    current = path.read_text()
    intro = current.split("<!-- Source: ", 1)[0].rstrip() + "\n\n"
    parts = [f"<!-- Source: {name} -->\n\n{source_body(name)}\n" for name in READING_SOURCES]
    path.write_text(intro + "\n".join(parts))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rebuild-reading", action="store_true")
    args = parser.parse_args()
    if args.rebuild_reading:
        rebuild_reading()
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
