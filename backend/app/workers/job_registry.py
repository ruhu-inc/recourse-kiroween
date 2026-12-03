"""Declarative job-kind registry for durable worker processing (Finding 8).

Replaces scattered if/elif dispatch and duplicated SQL task-lease joins in
``app/workers/processor.py`` with a single declarative registry mapping each
``ProcessingJob.kind`` to its target FK accessor, task-id resolver, SQL join
metadata, lease/retry policy, and async execution handler.

Adding a future job kind (such as a legal-agent work-order runner or metered
web grounding) requires registering one ``JobKindSpec`` entry here rather than
modifying dispatch, lease acquisition, lease release, and held-lease checks
across multiple files.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.budget import ResourceBudgetUnavailable
from app.core.config import get_settings
from app.llm.base import ModelBudgetBusy, ModelBudgetUnavailable, ModelProvider
from app.llm.task_provider import TaskModelProvider
from app.models.conversation import ConversationRequest
from app.models.durable import ProcessingJob
from app.models.network import AgentMessage
from app.services import model_budget
from app.services import professional_agent as pa
from app.services import task_service as task_svc
from app.services.durable_step import StepAuthorityError

DEFAULT_MAX_ATTEMPTS = 3


class StaleJobLeaseError(RuntimeError):
    """This worker's lease was superseded; its work was rolled back."""


@dataclass(frozen=True)
class Claim:
    job_id: str
    lease_token: int


class MissingJobTargetError(LookupError):
    """Raised when a job's required target row or task binding is missing on claim."""


class UnknownJobKindError(KeyError):
    """Raised when a ProcessingJob references an unregistered job kind."""


class DuplicateJobKindError(ValueError):
    """Raised when attempting to register a job kind that is already registered."""


JobHandler = Callable[
    [AsyncSession, ModelProvider, Claim, ProcessingJob],
    Awaitable[dict[str, str | None]],
]
TaskIdResolver = Callable[[AsyncSession, ProcessingJob], Awaitable[str | None]]


@dataclass(frozen=True)
class JobKindSpec:
    """Declarative specification for one ``ProcessingJob.kind``."""

    kind: str
    fk_column: str
    handler: JobHandler
    resolve_task_id: TaskIdResolver | None = None
    task_bound: bool = True
    task_join_sql: tuple[str, ...] = ()
    task_id_sql_expr: str | None = None
    max_attempts: int | None = None
    lease_seconds: int | None = None
    private: bool = False
    description: str = ""

    def target_id(self, job: ProcessingJob) -> str | None:
        """Return the FK value on ``job`` for this kind."""
        return getattr(job, self.fk_column, None)

    def effective_max_attempts(self) -> int:
        return self.max_attempts if self.max_attempts is not None else DEFAULT_MAX_ATTEMPTS

    def effective_lease_seconds(self) -> int:
        if self.lease_seconds is not None:
            return self.lease_seconds
        return get_settings().worker_lease_seconds


JOB_REGISTRY: dict[str, JobKindSpec] = {}


def register_job_kind(spec: JobKindSpec) -> JobKindSpec:
    """Register a ``JobKindSpec`` in ``JOB_REGISTRY``, rejecting duplicates."""
    if not spec.kind or not spec.kind.strip():
        raise ValueError("job kind must be a non-empty string")
    if not spec.fk_column or not spec.fk_column.strip():
        raise ValueError(f"job kind {spec.kind!r} must declare an fk_column")
    if spec.kind in JOB_REGISTRY:
        raise DuplicateJobKindError(f"job kind {spec.kind!r} is already registered")
    if spec.task_bound and spec.task_id_sql_expr and not spec.task_join_sql:
        raise ValueError(
            f"task-bound job kind {spec.kind!r} with task_id_sql_expr must provide task_join_sql"
        )
    JOB_REGISTRY[spec.kind] = spec
    return spec


def get_job_spec(kind: str) -> JobKindSpec:
    """Look up a registered ``JobKindSpec`` by kind name."""
    try:
        return JOB_REGISTRY[kind]
    except KeyError as exc:
        raise UnknownJobKindError(f"unregistered job kind: {kind!r}") from exc


def registered_job_kinds() -> tuple[str, ...]:
    """Return all registered job kind names in registration order."""
    return tuple(JOB_REGISTRY.keys())


def task_lease_join_clauses() -> str:
    """Build SQL ``LEFT JOIN`` clauses from ``processing_jobs j`` for all task-bound kinds."""
    clauses: list[str] = []
    for spec in JOB_REGISTRY.values():
        if spec.task_bound and spec.task_id_sql_expr:
            clauses.extend(spec.task_join_sql)
    return " ".join(clauses)


def task_id_coalesce_expr() -> str:
    """Build SQL ``COALESCE(...)`` resolving ``durable_tasks.id`` across all task-bound kinds."""
    exprs = [
        spec.task_id_sql_expr
        for spec in JOB_REGISTRY.values()
        if spec.task_bound and spec.task_id_sql_expr
    ]
    if not exprs:
        return "NULL"
    return f"COALESCE({', '.join(exprs)})"


# ---------------------------------------------------------------------------
# Built-in task-id resolvers
# ---------------------------------------------------------------------------


async def _resolve_inbound_request_task_id(
    session: AsyncSession, job: ProcessingJob,
) -> str | None:
    if not job.message_id:
        return None
    origin = await session.get(AgentMessage, job.message_id)
    return origin.task_id if origin else None


async def _resolve_personal_conversation_task_id(
    session: AsyncSession, job: ProcessingJob,
) -> str | None:
    request = await session.get(ConversationRequest, job.conversation_request_id)
    if request is None:
        raise MissingJobTargetError(
            f"conversation_request {job.conversation_request_id!r} not found"
        )
    return request.task_id


async def _resolve_professional_builder_task_id(
    session: AsyncSession, job: ProcessingJob,
) -> str | None:
    from app.models.builder import BuilderGeneration

    builder_request = await session.get(BuilderGeneration, job.builder_generation_id)
    return builder_request.task_id if builder_request else None


async def _resolve_delegation_followup_task_id(
    session: AsyncSession, job: ProcessingJob,
) -> str | None:
    from app.models.delegation_runtime import DelegationFollowup

    scheduled = await session.get(DelegationFollowup, job.delegation_followup_id)
    scheduled_origin = (
        await session.get(AgentMessage, scheduled.origin_message_id) if scheduled else None
    )
    return scheduled_origin.task_id if scheduled_origin else None


async def _resolve_translation_task_id(
    session: AsyncSession, job: ProcessingJob,
) -> str | None:
    from app.models.translation import Translation

    translation = (
        await session.get(Translation, job.translation_id) if job.translation_id else None
    )
    if translation is None or translation.task_id is None:
        raise MissingJobTargetError(
            f"translation {job.translation_id!r} missing or unbound to a task"
        )
    return translation.task_id


async def _resolve_document_work_task_id(
    session: AsyncSession, job: ProcessingJob,
) -> str | None:
    from app.models.documents import DocumentWork

    # A retried run gets a new task: always read the current binding.
    work = (await session.get(DocumentWork, job.document_work_id, populate_existing=True)
            if job.document_work_id else None)
    if work is None or work.task_id is None:
        raise MissingJobTargetError(
            f"document work {job.document_work_id!r} missing or unbound to a task"
        )
    return work.task_id


# ---------------------------------------------------------------------------
# Built-in job handlers
# ---------------------------------------------------------------------------


async def _handle_document_version(
    session: AsyncSession,
    provider: ModelProvider,
    claim: Claim,
    job: ProcessingJob,
) -> dict[str, str | None]:
    del provider, job
    from app.documents import jobs as document_jobs
    from app.workers import dispatch

    outcome = await document_jobs.process(session, claim)
    next_job_id = outcome.pop("next_job_id", None)
    work_job_id = outcome.pop("work_job_id", None)
    for queued in (next_job_id, work_job_id):
        if queued:
            # The next job is committed; wake it after commit (never in the transaction).
            await dispatch.dispatch_job(session, dispatch.get_dispatcher(), queued)
    return outcome


async def _handle_document_work(
    session: AsyncSession,
    provider: ModelProvider,
    claim: Claim,
    job: ProcessingJob,
) -> dict[str, str | None]:
    del job
    from app.documents import work

    return await work.process(session, provider, claim)


async def _handle_delegation_followup(
    session: AsyncSession,
    provider: ModelProvider,
    claim: Claim,
    job: ProcessingJob,
) -> dict[str, str | None]:
    del provider, job
    from app.services import delegation_followup

    return await delegation_followup.process(session, claim)


async def _handle_professional_builder(
    session: AsyncSession,
    provider: ModelProvider,
    claim: Claim,
    job: ProcessingJob,
) -> dict[str, str | None]:
    del job
    from app.services import builder_work

    return await builder_work.process(session, provider, claim)


async def _handle_personal_conversation(
    session: AsyncSession,
    provider: ModelProvider,
    claim: Claim,
    job: ProcessingJob,
) -> dict[str, str | None]:
    del job
    from app.services import conversation_work

    return await conversation_work.process(session, provider, claim)


async def _handle_translation(
    session: AsyncSession,
    provider: ModelProvider,
    claim: Claim,
    job: ProcessingJob,
) -> dict[str, str | None]:
    del job
    from app.services import translation_work

    return await translation_work.process(session, provider, claim)


async def _handle_inbound_request(
    session: AsyncSession,
    provider: ModelProvider,
    claim: Claim,
    job: ProcessingJob,
) -> dict[str, str | None]:
    message = await session.get(AgentMessage, job.message_id) if job.message_id else None
    try:
        if message is not None and message.task_id:
            await task_svc.validate_task(session, message.task_id, permissions=True)
        if message is None:
            raise pa.NoPublishedConfigError("originating message no longer exists")
        if message.task_id is None:
            raise ModelBudgetUnavailable(
                "request has no budgeted task; renewed permission is needed",
            )
        execution_provider = provider
        if message.task_id:
            execution_provider = TaskModelProvider(
                provider,
                sessions=async_sessionmaker(session.bind, expire_on_commit=False),
                task_id=message.task_id,
                job_id=claim.job_id,
                lease_token=claim.lease_token,
            )
        prepared = await pa.prepare_request(
            session,
            execution_provider,
            inbound=message,
            jurisdiction=job.jurisdiction,
            category=job.category,
        )
        from app.services import professional_work

        return await professional_work.commit_result(session, claim, prepared)
    except task_svc.TaskLimitError as exc:
        await session.rollback()
        await task_svc.stop_for_limit(session, exc)
        raise StaleJobLeaseError(str(exc)) from exc
    except (ResourceBudgetUnavailable, task_svc.TaskPermissionError, StepAuthorityError) as exc:
        if isinstance(exc, ModelBudgetBusy) and exc.retryable:
            raise
        from app.services import message_budget, professional_work, thread_control
        from app.services.worker_failure import record

        if isinstance(exc, message_budget.MessageBudgetUnavailable):
            await message_budget.latch_failure(session, exc)

        # A takeover can commit while a paid model response is in flight. Keep
        # the accounted result held, without failing the client's ability to
        # receive a human response. This branch cannot call another model.
        if isinstance(exc.__cause__, thread_control.HumanControlActive) or isinstance(
            exc,
            thread_control.HumanControlActive,
        ):
            await session.rollback()
            current_job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
            current_message = (
                await session.get(AgentMessage, current_job.message_id)
                if current_job and current_job.message_id
                else None
            )
            if current_message is not None and current_job is not None:
                try:
                    held = await pa.prepare_request(
                        session,
                        provider,
                        inbound=current_message,
                        jurisdiction=current_job.jurisdiction,
                        category=current_job.category,
                        require_human_control=True,
                    )
                    return await professional_work.commit_result(session, claim, held)
                except thread_control.ControlConflict as changed:
                    raise StaleJobLeaseError(str(changed)) from changed

        return await record(session, claim, reason=str(exc))
    except (task_svc.TaskStateError, model_budget.ModelLeaseError) as exc:
        await session.rollback()
        raise StaleJobLeaseError(str(exc)) from exc
    except pa.NoPublishedConfigError as exc:
        from app.services.worker_failure import record

        return await record(session, claim, reason=str(exc))


# ---------------------------------------------------------------------------
# Register all built-in ProcessingJob kinds
# ---------------------------------------------------------------------------

register_job_kind(
    JobKindSpec(
        kind="inbound_request",
        fk_column="message_id",
        handler=_handle_inbound_request,
        resolve_task_id=_resolve_inbound_request_task_id,
        task_bound=True,
        task_join_sql=("LEFT JOIN agent_messages m ON j.message_id = m.id",),
        task_id_sql_expr="m.task_id",
        description="Inbound peer request routed to a professional agent.",
    )
)

register_job_kind(
    JobKindSpec(
        kind="personal_conversation",
        fk_column="conversation_request_id",
        handler=_handle_personal_conversation,
        resolve_task_id=_resolve_personal_conversation_task_id,
        task_bound=True,
        task_join_sql=("LEFT JOIN conversation_requests r ON j.conversation_request_id = r.id",),
        task_id_sql_expr="r.task_id",
        private=True,
        description="Private personal-agent conversation turn.",
    )
)

register_job_kind(
    JobKindSpec(
        kind="professional_builder",
        fk_column="builder_generation_id",
        handler=_handle_professional_builder,
        resolve_task_id=_resolve_professional_builder_task_id,
        task_bound=True,
        task_join_sql=("LEFT JOIN builder_generations b ON j.builder_generation_id = b.id",),
        task_id_sql_expr="b.task_id",
        private=True,
        description="Professional agent configuration builder generation.",
    )
)

register_job_kind(
    JobKindSpec(
        kind="delegation_followup",
        fk_column="delegation_followup_id",
        handler=_handle_delegation_followup,
        resolve_task_id=_resolve_delegation_followup_task_id,
        task_bound=True,
        task_join_sql=(
            "LEFT JOIN delegation_followups d ON j.delegation_followup_id = d.id",
            "LEFT JOIN agent_messages f ON d.origin_message_id = f.id",
        ),
        task_id_sql_expr="f.task_id",
        description="Scheduled delegation follow-up for a delegated peer request.",
    )
)

register_job_kind(
    JobKindSpec(
        kind="document_version",
        fk_column="document_version_id",
        handler=_handle_document_version,
        resolve_task_id=None,
        task_bound=False,
        description="Private document version extraction and indexing pipeline.",
    )
)

register_job_kind(
    JobKindSpec(
        kind="translation",
        fk_column="translation_id",
        handler=_handle_translation,
        resolve_task_id=_resolve_translation_task_id,
        task_bound=True,
        task_join_sql=("LEFT JOIN translations tr ON j.translation_id = tr.id",),
        task_id_sql_expr="tr.task_id",
        private=True,
        description="Task-bound document or message translation job.",
    )
)

register_job_kind(
    JobKindSpec(
        kind="document_work",
        fk_column="document_work_id",
        handler=_handle_document_work,
        resolve_task_id=_resolve_document_work_task_id,
        task_bound=True,
        task_join_sql=("LEFT JOIN document_work dw ON j.document_work_id = dw.id",),
        task_id_sql_expr="dw.task_id",
        private=True,
        description="Task-bound reading of the owner's own documents (key facts, questions).",
    )
)
