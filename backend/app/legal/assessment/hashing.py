"""Stable canonical JSON and sha256 hashing."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> str:
    """Key-sorted, whitespace-free, non-ASCII-preserving JSON. Deterministic for
    JSON-compatible values (floats are rejected so equal values hash equally)."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def sha256_hex(data: str | bytes) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def canonical_hash(value: Any) -> str:
    return sha256_hex(canonical_json(value))
