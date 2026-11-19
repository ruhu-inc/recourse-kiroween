"""Typed operational evidence, gate evidence, and approval record schemas
(operations task 12.1 / Requirement 24 & 25.1; roadmap task 1.1).

Hierarchy (single base format, never a second competing format):
- `BaseEvidenceRecord` (`recourse-evidence-v1`): operations-owned base format.
- `GateEvidenceRecord` (`recourse-gate-evidence-v1`): roadmap gate extension.
- `ApprovalRecord` (`recourse-approval-v1`): roadmap signed approval extension.

Invariants enforced (Property 16):
- A `local` or `synthetic` record never claims `deployed` or `live` access and
  never satisfies an exit item requiring `deployed` or `live` evidence.
- A missing resource on a `deployed` or `live` check cannot have outcome `pass`.
- `fail` and `blocked` outcomes require a non-empty `error_class`.
- Secret patterns never appear in any evidence or approval record.
- A change to any bound input in `stale_if` or `inputs` marks the record stale.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date as CalendarDate
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

BASE_SCHEMA: Literal["recourse-evidence-v1"] = "recourse-evidence-v1"
GATE_SCHEMA: Literal["recourse-gate-evidence-v1"] = "recourse-gate-evidence-v1"
APPROVAL_SCHEMA: Literal["recourse-approval-v1"] = "recourse-approval-v1"

BASE_KINDS = ("local", "synthetic", "deployed", "live")
GATE_KINDS = ("local", "deployed", "live", "review", "approval", "pilot")
OUTCOMES = ("pass", "fail", "blocked", "not_run")
APPROVAL_TYPES = (
    "pilot_entry",
    "pilot_completion",
    "category_activation",
    "recording_release",
)

_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bsk_live_[A-Za-z0-9]+"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}"),
)


def _assert_no_secrets(payload: dict[str, Any]) -> None:
    text = json.dumps(payload, sort_keys=True, default=str)
    for pat in _SECRET_PATTERNS:
        if pat.search(text):
            raise ValueError("evidence record contains a prohibited secret pattern")


class RateReviewInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, max_length=256)
    reviewed_on: CalendarDate
    valid_until: CalendarDate
    loaded_automatically: Literal[False] = False


class BaseEvidenceRecord(BaseModel):
    """Operations-owned base dated-JSON evidence format (`recourse-evidence-v1`)."""

    model_config = ConfigDict(extra="forbid")

    schema_name: str = Field(alias="schema", default=BASE_SCHEMA)
    date: CalendarDate
    scope: str = Field(min_length=1, max_length=512)
    boundaries: dict[str, Any] = Field(min_length=1)
    kind: str
    check: str = Field(min_length=1, max_length=128)
    command: str = Field(min_length=1, max_length=1024)
    resource_id: str | None = Field(default=None, max_length=256)
    region: str = Field(min_length=1, max_length=64)
    outcome: Literal["pass", "fail", "blocked", "not_run"]
    error_class: str | None = Field(default=None, max_length=128)
    redactions: list[str] = Field(min_length=1)
    commit: str | None = Field(default=None, max_length=64)
    source_sha256: str | None = Field(default=None, max_length=64)
    image_digest: str | None = Field(default=None, max_length=128)
    rate_review: RateReviewInfo | None = None

    @model_validator(mode="after")
    def _validate_base_invariants(self) -> BaseEvidenceRecord:
        if self.schema_name == BASE_SCHEMA and self.kind not in BASE_KINDS:
            raise ValueError(f"base evidence kind must be one of {BASE_KINDS}")
        if not self.commit and not self.source_sha256:
            raise ValueError("evidence record requires commit or source_sha256")
        if self.outcome in ("fail", "blocked") and not (self.error_class or "").strip():
            raise ValueError("fail and blocked outcomes require error_class")
        if self.kind in ("local", "synthetic"):
            if self.boundaries.get("deployed") is True or self.boundaries.get("live") is True:
                raise ValueError("local or synthetic evidence cannot claim deployed or live access")
            if self.boundaries.get("live_access_verified") is True:
                raise ValueError("local or synthetic evidence cannot claim live_access_verified")
        if self.kind in ("deployed", "live") and self.outcome == "pass":
            if not (self.resource_id or "").strip():
                raise ValueError("missing resource_id cannot be recorded as pass")
        _assert_no_secrets(self.model_dump(by_alias=True))
        return self

    def content_hash(self) -> str:
        canonical = json.dumps(
            self.model_dump(by_alias=True, mode="json"),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()


class GateEvidenceRecord(BaseEvidenceRecord):
    """Roadmap gate extension (`recourse-gate-evidence-v1`) of the operations base."""

    schema_name: Literal["recourse-gate-evidence-v1"] = Field(
        alias="schema", default=GATE_SCHEMA
    )
    gate: str = Field(min_length=1, max_length=128)
    kind: Literal["local", "deployed", "live", "review", "approval", "pilot"]
    build: dict[str, str] = Field(min_length=1)
    checked_at: datetime
    checked_by: str = Field(min_length=1, max_length=128)
    datasets: list[dict[str, str]] = Field(default_factory=list)
    artifacts: list[str] = Field(default_factory=list)
    stale_if: list[str] = Field(default_factory=list)

    def is_stale(self, changed_inputs: set[str]) -> bool:
        """True if any bound input listed in `stale_if` changed."""
        return bool(set(self.stale_if) & changed_inputs)

    def satisfies(self, *, required_kind: str, changed_inputs: set[str] | None = None) -> bool:
        """Property 16: local/blocked/not_run/fail/stale never satisfies deployed or live."""
        if self.outcome != "pass":
            return False
        if changed_inputs and self.is_stale(changed_inputs):
            return False
        if required_kind == "live":
            return self.kind == "live"
        if required_kind == "deployed":
            return self.kind in ("deployed", "live")
        return self.kind == required_kind


class ApprovalInputRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_id: str = Field(min_length=1, max_length=128)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ApproverEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    capacity: str = Field(min_length=1, max_length=128)


class ApprovalRecord(BaseEvidenceRecord):
    """Roadmap signed approval extension (`recourse-approval-v1`) of the operations base."""

    schema_name: Literal["recourse-approval-v1"] = Field(
        alias="schema", default=APPROVAL_SCHEMA
    )
    kind: Literal["approval"] = "approval"
    type: Literal[
        "pilot_entry",
        "pilot_completion",
        "category_activation",
        "recording_release",
    ]
    approval_scope: dict[str, Any] = Field(min_length=1)
    inputs: list[ApprovalInputRef] = Field(min_length=1)
    approvers: list[ApproverEntry] = Field(min_length=1)
    valid_until: CalendarDate
    supersedes: str | None = Field(default=None, max_length=128)

    def is_stale(
        self,
        *,
        current_input_hashes: dict[str, str],
        today: CalendarDate | None = None,
    ) -> bool:
        """Stale if any bound input hash changed, is missing, or `valid_until` passed."""
        check_day = today or CalendarDate.today()
        if check_day > self.valid_until:
            return True
        for ref in self.inputs:
            if current_input_hashes.get(ref.record_id) != ref.sha256:
                return True
        return False


def gate_evidence_filename(requirement: str, item: str, recorded_on: CalendarDate | str) -> str:
    """Canonical filename `gate-<requirement>-<item>-<date>.json`."""
    req = re.sub(r"[^a-zA-Z0-9._-]+", "-", requirement.strip()).strip("-")
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", item.strip()).strip("-")
    day = (
        recorded_on.isoformat()
        if isinstance(recorded_on, CalendarDate)
        else str(recorded_on).strip()
    )
    return f"gate-{req}-{slug}-{day}.json"


def parse_evidence_dict(data: dict[str, Any]) -> BaseEvidenceRecord:
    schema = data.get("schema")
    if schema == GATE_SCHEMA:
        return GateEvidenceRecord.model_validate(data)
    if schema == APPROVAL_SCHEMA:
        return ApprovalRecord.model_validate(data)
    if schema == BASE_SCHEMA:
        return BaseEvidenceRecord.model_validate(data)
    raise ValueError(f"unsupported evidence schema: {schema!r}")


def validate_evidence_file(path: str | Path) -> BaseEvidenceRecord:
    raw = Path(path).read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("evidence file must contain a single JSON object")
    return parse_evidence_dict(data)
