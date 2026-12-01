"""Unit tests for the declarative worker job-kind registry (Finding 8)."""
from __future__ import annotations

import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.models.durable import ProcessingJob
from app.workers import job_registry, processor
from app.workers.job_registry import (
    DEFAULT_MAX_ATTEMPTS,
    JOB_REGISTRY,
    Claim,
    DuplicateJobKindError,
    JobKindSpec,
    UnknownJobKindError,
    get_job_spec,
    register_job_kind,
    registered_job_kinds,
    task_id_coalesce_expr,
    task_lease_join_clauses,
)


def _check_constraint_kinds() -> set[str]:
    """Extract all `kind = '...'` literals from ProcessingJob's ck_job_origin constraint."""
    for constraint in ProcessingJob.__table__.constraints:
        if constraint.name == "ck_job_origin":
            sql = str(constraint.sqltext)
            return set(re.findall(r"kind\s*=\s*'([^']+)'", sql))
    raise AssertionError("ck_job_origin check constraint not found on ProcessingJob")


def test_every_processing_job_kind_in_check_constraint_is_registered() -> None:
    constraint_kinds = _check_constraint_kinds()
    assert constraint_kinds, "expected at least one kind in ck_job_origin"
    registered = set(registered_job_kinds())
    assert constraint_kinds == registered
    assert set(JOB_REGISTRY.keys()) == constraint_kinds


def test_every_registered_spec_references_real_fk_column_and_handler() -> None:
    columns = set(ProcessingJob.__table__.columns.keys())
    for kind, spec in JOB_REGISTRY.items():
        assert spec.kind == kind
        assert spec.fk_column in columns, f"{kind} fk_column {spec.fk_column!r} missing"
        assert callable(spec.handler)
        if spec.task_bound:
            assert spec.resolve_task_id is not None
            assert spec.task_id_sql_expr is not None
            assert spec.task_join_sql
        else:
            assert spec.task_id_sql_expr is None
            assert not spec.task_join_sql


def test_duplicate_registration_is_rejected() -> None:
    async def _noop(*_args, **_kwargs):
        return {"outcome": "ok"}

    with pytest.raises(DuplicateJobKindError):
        register_job_kind(
            JobKindSpec(
                kind="inbound_request",
                fk_column="message_id",
                handler=_noop,
                task_bound=False,
            )
        )


def test_unknown_job_kind_raises() -> None:
    with pytest.raises(UnknownJobKindError):
        get_job_spec("nonexistent_job_kind_xyz")


def test_spec_target_id_and_policy_defaults() -> None:
    spec = get_job_spec("translation")
    fake_job = SimpleNamespace(translation_id="tr-123", message_id=None)
    assert spec.target_id(fake_job) == "tr-123"
    assert spec.effective_max_attempts() == DEFAULT_MAX_ATTEMPTS
    assert spec.effective_lease_seconds() > 0

    custom = JobKindSpec(
        kind="custom_test",
        fk_column="message_id",
        handler=spec.handler,
        task_bound=False,
        max_attempts=5,
        lease_seconds=120,
    )
    assert custom.effective_max_attempts() == 5
    assert custom.effective_lease_seconds() == 120


def test_task_lease_sql_builders_cover_all_task_bound_kinds() -> None:
    joins = task_lease_join_clauses()
    coalesce = task_id_coalesce_expr()

    assert coalesce.startswith("COALESCE(") and coalesce.endswith(")")
    for spec in JOB_REGISTRY.values():
        if spec.task_bound:
            assert spec.task_id_sql_expr is not None
            assert spec.task_id_sql_expr in coalesce
            for clause in spec.task_join_sql:
                assert clause in joins
        else:
            assert spec.fk_column not in joins


@pytest.mark.asyncio
async def test_processor_dispatches_through_job_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[tuple[str, str]] = []

    async def _custom_handler(session, provider, claim, job):
        called.append((claim.job_id, job.kind))
        return {"outcome": "custom_done"}

    custom_spec = JobKindSpec(
        kind="synthetic_work_order",
        fk_column="message_id",
        handler=_custom_handler,
        task_bound=False,
        description="Synthetic test kind verifying registry dispatch.",
    )
    monkeypatch.setitem(job_registry.JOB_REGISTRY, custom_spec.kind, custom_spec)

    fake_job = SimpleNamespace(id="job-99", kind="synthetic_work_order", message_id="msg-1")
    fake_session = AsyncMock()
    fake_session.get = AsyncMock(return_value=fake_job)
    fake_provider = object()
    claim = Claim(job_id="job-99", lease_token=1)

    result = await processor.process(fake_session, fake_provider, claim)
    assert result == {"outcome": "custom_done"}
    assert called == [("job-99", "synthetic_work_order")]
