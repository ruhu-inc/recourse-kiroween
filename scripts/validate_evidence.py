#!/usr/bin/env python3
"""Validate operational, gate, and approval evidence JSON files
(operations task 12.1; roadmap task 1.1).

Usage:
    python3 scripts/validate_evidence.py backend/evidence/<file>.json [...]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.core.evidence import validate_evidence_file  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Recourse evidence JSON files")
    parser.add_argument("files", nargs="+", help="Path(s) to evidence JSON files")
    args = parser.parse_args(argv)

    failed = 0
    for raw_path in args.files:
        path = Path(raw_path)
        try:
            record = validate_evidence_file(path)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL {path}: {exc}", file=sys.stderr)
            failed += 1
        else:
            print(
                f"OK {path}: schema={record.schema_name} kind={record.kind} "
                f"outcome={record.outcome}"
            )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
