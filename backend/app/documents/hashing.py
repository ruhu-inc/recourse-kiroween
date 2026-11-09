"""Canonical hashing for readings and contract sets (docs/11 s4).

Stable JSON (sorted keys, no whitespace, UTF-8, no ASCII escaping) hashed with
sha256. These are the values a LegalAssessment binds (ReadingRef.reading_hash,
contract_set_hash), so the encoding must never change silently: bump the schema
string inside the hashed payload instead.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")


def sha256_hex(value: Any) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()
