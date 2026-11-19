"""Durable outbox dispatcher and bounded reconciler (R22.4, R22.5, docs/11 s1).

Outward effects are recorded as ``outbox_events`` rows inside a guarded step
transaction (``durable_step.commit_step``) and never executed inside that
transaction. Dispatch is a separate fenced workflow:

1. Claim: acquire canonical locks (matter -> task chain -> outbox row), recheck
   current permissions, policy, cancellation, takeover, recipient screening,
   artifact/disclosure, review and input versions, and budget. If blocked,
   hold or cancel the not-started row without sending. Otherwise move
   ``pending -> dispatching`` in one conditional UPDATE storing a monotonic
   ``lease_token``, ``revision``, ``lease_expires_at``, exact ``action_hash``
   and stable ``dispatch_identity`` (reused across retries).
2. Execute: call the external destination outside any DB transaction using the
   stored ``dispatch_identity``.
3. Receipt: write the acknowledgment and mark ``delivered`` only under a
   fenced UPDATE matching ``(lease_token, revision, action_hash,
   dispatch_identity)`` and a live lease. Never mark ``delivered`` before the
   destination acknowledges.
4. Reconcile: uncertain outcomes (timeouts, crashes, mid-flight revocations)
   move to ``reconciliation_required`` and are never blindly resent. The
   reconciler queries the destination under the original ``dispatch_identity``:
   - confirmed landed -> record receipt and mark ``delivered`` (never claim
     false retraction for an in-flight send that already landed);
   - confirmed not landed -> recheck authority; cancel/pause if blocked, or
     return to ``pending`` under the same ``dispatch_identity`` if allowed;
   - destination lacks idempotency/receipt lookup -> stop in
     ``reconciliation_required`` for operational resolution.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.telemetry import exception_name, record_failure
from app.models.durable import ApplicationStepCommit, DurableTask, OutboxEvent
from app.models.network import HumanReview, ProfessionalThreadControl
from app.models.professional import AgentConfiguration, LawyerProfile
from app.models.screening import CLEARED, ConflictScreening, DisclosureRequest, ScreeningConsent
from app.services import task_service
from app.services.durable_step import hash_payload

MAX_OUTBOX_ATTEMPTS = 3
OPERATIONAL_RESOLUTION_REASON = "destination_lacks_reconciliation"


class StaleOutboxLeaseError(RuntimeError):
    """The outbox claim lease or revision was superseded; no receipt was written."""


class OutboxConflictError(RuntimeError):
    """The outbox action payload or hash conflicts with its recorded identity."""


class DefinitiveNotSentError(RuntimeError):
    """The destination proved the action was rejected before acceptance."""

    def __init__(self, reason: str, *, retryable: bool = True) -> None:
        super().__init__(reason)
        self.retryable = retryable


class UncertainDeliveryError(RuntimeError):
    """Provider acceptance is unknown (e.g. timeout or network drop after send)."""


@dataclass(frozen=True)
class OutboxClaim:
    event_id: str
    task_id: str | None
    outbox_type: str
    idempotency_key: str
    payload: dict[str, Any]
    action_hash: str
    dispatch_identity: str
    lease_token: int
    revision: int
    lease_expires_at: datetime
    attempts: int


@dataclass(frozen=True)
class DeliveryRequest:
    event_id: str
    outbox_type: str
    idempotency_key: str
    dispatch_identity: str
    action_hash: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class DeliveryAck:
    provider_message_id: str | None = None
    receipt: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DeliveryLookup:
    status: Literal["delivered", "not_found", "unknown"]
    ack: DeliveryAck | None = None
    reason: str | None = None


class OutboxDestination(Protocol):
    supports_reconciliation: bool

    async def send(self, request: DeliveryRequest) -> DeliveryAck: ...

    async def lookup(self, dispatch_identity: str, *, action_hash: str) -> DeliveryLookup: ...


class DestinationRegistry:
    """Maps outbox event types to external destination adapters."""

    def __init__(self, destinations: dict[str, OutboxDestination] | None = None) -> None:
        self._destinations: dict[str, OutboxDestination] = dict(destinations or {})

    def register(self, outbox_type: str, destination: OutboxDestination) -> None:
        self._destinations[outbox_type] = destination

    def get(self, outbox_type: str) -> OutboxDestination | None:
        return self._destinations.get(outbox_type)


GuardChecker = Callable[
    [AsyncSession, OutboxEvent, dict[str, Any]], Awaitable[str | None]
]


@dataclass(frozen=True)
class DispatchRunResult:
    outcome: Literal[
        "delivered",
        "blocked",
        "paused",
        "retry_pending",
        "failed",
        "reconciliation_required",
        "operational_resolution_required",
        "reconciled_delivered",
        "reconciled_retry",
        "reconciled_blocked",
        "reconciled_failed",
        "already_completed",
        "leased_elsewhere",
        "superseded",
        "unknown_event",
        "no_destination",
    ]
    event_id: str
    status: str | None = None
    dispatch_identity: str | None = None
    reason: str | None = None


@dataclass
class OutboxReconcileReport:
    examined: int = 0
    delivered: int = 0
    retried: int = 0
    blocked: int = 0
    failed: int = 0
    operational_resolution: int = 0
    pending_reconciliation: int = 0
    event_ids: list[str] = field(default_factory=list)


def compute_action_hash(event: OutboxEvent) -> str:
    """Exact canonical hash binding identity, step, type, key and payload."""
    return hash_payload({
        "event_id": event.id,
        "task_id": event.task_id,
        "step_commit_id": event.step_commit_id,
        "type": event.type,
        "idempotency_key": event.idempotency_key,
        "payload_hash": event.payload_hash,
    })


def derive_dispatch_identity(event_id: str, action_hash: str) -> str:
    """Deterministic unique dispatch identity reused across every retry."""
    digest = hashlib.sha256(f"{event_id}:{action_hash}".encode()).hexdigest()[:24]
    return f"outbox-{event_id}-{digest}"


def _lease_seconds() -> int:
    return get_settings().worker_lease_seconds


def _parse_payload(event: OutboxEvent) -> dict[str, Any]:
    try:
        parsed = json.loads(event.payload)
    except (TypeError, ValueError) as exc:
        raise OutboxConflictError("outbox payload is not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise OutboxConflictError("outbox payload must be a JSON object")
    if hash_payload(parsed) != event.payload_hash:
        raise OutboxConflictError("outbox payload failed integrity check")
    return parsed


def _guards_from(payload: dict[str, Any]) -> dict[str, Any]:
    guards = payload.get("guards")
    if isinstance(guards, dict):
        return {**payload, **guards}
    return payload


@dataclass(frozen=True)
class _RecheckOutcome:
    allowed: bool
    block_status: Literal["cancelled", "paused"] | None = None
    reason: str | None = None
    deadlines: tuple[datetime, ...] = ()
    limit_error: task_service.TaskLimitError | None = None


async def _recheck_authority(
    session: AsyncSession,
    event: OutboxEvent,
    payload: dict[str, Any],
    *,
    now: datetime,
    guard_checker: GuardChecker | None = None,
) -> _RecheckOutcome:
    """Recheck permissions, policy, cancellation, takeover, screening,
    artifact/disclosure, review and input versions, and budget under locks."""
    guards = _guards_from(payload)
    deadlines: list[datetime] = []
    chain: list[DurableTask] = []

    if event.task_id is not None:
        try:
            chain = await task_service.task_chain(session, event.task_id, lock=True)
        except (task_service.TaskStateError, task_service.TaskOwnershipError) as exc:
            return _RecheckOutcome(False, "cancelled", f"task_invalid:{exc}")

        for task in chain:
            if task.state == "paused":
                return _RecheckOutcome(False, "paused", "task_paused")
            if task.budget_wait_id is not None:
                return _RecheckOutcome(False, "paused", "task_budget_wait")
            if task.cancel_requested or task.state not in task_service.EXECUTABLE:
                return _RecheckOutcome(
                    False, "cancelled", task.stop_reason or f"task_{task.state}",
                )
            if task.expires_at is not None:
                if task.expires_at <= now:
                    return _RecheckOutcome(
                        False,
                        "cancelled",
                        "task_lifetime_exhausted",
                        limit_error=task_service.TaskLimitError(
                            task.id, "Task lifetime exhausted", dimension="lifetime",
                        ),
                    )
                deadlines.append(task.expires_at)

        root = chain[0]
        if root.mandate_id is not None:
            try:
                await task_service.validate_permissions(session, chain, lock=True)
            except task_service.TaskPermissionError as exc:
                return _RecheckOutcome(False, "cancelled", f"permission_revoked:{exc}")

        # Budget recheck across the entire chain.
        req_msgs = int(guards.get("required_message_cost", 0) or 0)
        req_tokens = int(guards.get("required_tokens", 0) or 0)
        req_cost = int(guards.get("required_cost_usd_nanos", 0) or 0)
        for task in chain:
            if task.messages_used + req_msgs > task.max_messages:
                return _RecheckOutcome(False, "cancelled", "message_budget_exceeded")
            if task.tokens_used + task.tokens_reserved + req_tokens > task.max_tokens:
                return _RecheckOutcome(False, "cancelled", "token_budget_exceeded")
            if (task.cost_accounted_usd_nanos + task.cost_reserved_usd_nanos + req_cost
                    > task.max_cost_usd_nanos):
                return _RecheckOutcome(False, "cancelled", "cost_budget_exceeded")

    # Step & input version recheck.
    if event.step_commit_id is not None:
        step = await session.get(
            ApplicationStepCommit, event.step_commit_id, populate_existing=True,
        )
        if step is None or (event.task_id is not None and step.task_id != event.task_id):
            return _RecheckOutcome(False, "cancelled", "step_commit_missing")
        expected_input_hash = guards.get("expected_input_hash")
        if expected_input_hash is not None and step.input_hash != expected_input_hash:
            return _RecheckOutcome(False, "cancelled", "input_version_changed")

    # Policy (AgentConfiguration & LawyerProfile) recheck.
    config_id = guards.get("configuration_id")
    if config_id is not None:
        config = await session.get(AgentConfiguration, config_id, populate_existing=True)
        if config is None or config.status != "published":
            return _RecheckOutcome(False, "cancelled", "policy_not_published")
        expected_cfg_hash = guards.get("configuration_hash")
        if expected_cfg_hash is not None and config.content_hash != expected_cfg_hash:
            return _RecheckOutcome(False, "cancelled", "policy_hash_changed")
        expected_policy_rev = guards.get("policy_revision")
        if expected_policy_rev is not None and config.policy_revision != expected_policy_rev:
            return _RecheckOutcome(False, "cancelled", "policy_revision_changed")
        profile = await session.get(LawyerProfile, config.profile_id, populate_existing=True)
        if profile is None or profile.publication_state != "published":
            return _RecheckOutcome(False, "cancelled", "profile_not_published")

    # Human takeover recheck.
    thread_id = guards.get("thread_id")
    if thread_id is not None:
        control = await session.get(
            ProfessionalThreadControl, thread_id, populate_existing=True,
        )
        if control is not None:
            if control.mode == "human" and not guards.get("allow_under_takeover"):
                return _RecheckOutcome(False, "cancelled", "thread_taken_over")
            expected_ctrl_rev = guards.get("expected_thread_control_revision")
            if expected_ctrl_rev is not None and control.revision != expected_ctrl_rev:
                return _RecheckOutcome(False, "cancelled", "thread_control_revision_changed")

    # Recipient conflict screening recheck.
    screening_id = guards.get("screening_id")
    if screening_id is not None:
        screening = await session.get(
            ConflictScreening, screening_id, populate_existing=True,
        )
        if (screening is None or screening.state != CLEARED
                or screening.expires_at is None or screening.expires_at <= now):
            return _RecheckOutcome(False, "cancelled", "screening_not_cleared")
        expected_scr_rev = guards.get("screening_revision")
        if expected_scr_rev is not None and screening.revision != expected_scr_rev:
            return _RecheckOutcome(False, "cancelled", "screening_revision_changed")
        if screening.consent_id is not None:
            consent = await session.get(
                ScreeningConsent, screening.consent_id, populate_existing=True,
            )
            if consent is None or consent.revoked_at is not None:
                return _RecheckOutcome(False, "cancelled", "screening_consent_revoked")
    elif guards.get("require_screening"):
        matter_id = guards.get("matter_id") or (chain[-1].matter_id if chain else None)
        recipient_agent_id = guards.get("recipient_agent_id")
        if not matter_id or not recipient_agent_id:
            return _RecheckOutcome(False, "cancelled", "screening_binding_missing")
        cleared = (await session.execute(
            select(ConflictScreening).where(
                ConflictScreening.matter_id == matter_id,
                ConflictScreening.recipient_agent_id == recipient_agent_id,
                ConflictScreening.state == CLEARED,
                ConflictScreening.expires_at > now,
            ).order_by(ConflictScreening.decided_at.desc()).limit(1)
        )).scalar_one_or_none()
        if cleared is None:
            return _RecheckOutcome(False, "cancelled", "screening_not_cleared")
        if cleared.consent_id is not None:
            consent = await session.get(
                ScreeningConsent, cleared.consent_id, populate_existing=True,
            )
            if consent is None or consent.revoked_at is not None:
                return _RecheckOutcome(False, "cancelled", "screening_consent_revoked")

    # Review binding recheck.
    review_id = guards.get("review_id")
    if review_id is not None:
        review = await session.get(HumanReview, review_id, populate_existing=True)
        expected_review_state = guards.get("expected_review_state", "approved")
        if review is None or review.state != expected_review_state:
            return _RecheckOutcome(False, "cancelled", "review_not_valid")
        expected_content_hash = guards.get("review_content_hash")
        if expected_content_hash is not None and review.content_hash != expected_content_hash:
            return _RecheckOutcome(False, "cancelled", "review_content_changed")

    # Artifact / disclosure package version recheck.
    disclosure_request_id = guards.get("disclosure_request_id")
    if disclosure_request_id is not None:
        disc = await session.get(
            DisclosureRequest, disclosure_request_id, populate_existing=True,
        )
        if disc is None or disc.approved_at is None or disc.revoked_at is not None:
            return _RecheckOutcome(False, "cancelled", "disclosure_revoked_or_unapproved")
        expected_pkg_hash = guards.get("expected_package_hash")
        if expected_pkg_hash is not None and disc.package_hash != expected_pkg_hash:
            return _RecheckOutcome(False, "cancelled", "artifact_package_changed")

    # Optional domain-specific artifact/policy checker.
    if guard_checker is not None:
        denial = await guard_checker(session, event, payload)
        if denial:
            return _RecheckOutcome(False, "cancelled", denial)

    return _RecheckOutcome(True, deadlines=tuple(deadlines))


async def claim_outbox(
    session: AsyncSession,
    event_id: str,
    *,
    now: datetime | None = None,
    guard_checker: GuardChecker | None = None,
) -> OutboxClaim | None:
    """Recheck authority and claim one pending outbox row with a fenced lease.

    Respects canonical lock order (matter -> task chain -> outbox row). If a
    not-started row fails rechecks (revocation, cancellation, takeover,
    screening, policy, version or budget), it is blocked in the DB and None is
    returned. Commits the claim or block transaction before returning.
    """
    now = now or await task_service.database_time(session)
    event = await session.get(OutboxEvent, event_id, populate_existing=True)
    if event is None or event.status != "pending":
        await session.rollback()
        return None
    if event.attempts >= MAX_OUTBOX_ATTEMPTS:
        await session.rollback()
        return None

    try:
        payload = _parse_payload(event)
        action_hash = compute_action_hash(event)
        if event.action_hash is not None and event.action_hash != action_hash:
            raise OutboxConflictError("outbox action hash conflicts with recorded identity")
    except OutboxConflictError:
        await session.rollback()
        raise

    # Lock in canonical order: task chain (and matter) first, then outbox row.
    recheck = await _recheck_authority(
        session, event, payload, now=now, guard_checker=guard_checker,
    )
    if recheck.limit_error is not None:
        await session.rollback()
        await task_service.stop_for_limit(session, recheck.limit_error)
        return None

    # Lock the outbox row with SKIP LOCKED to prevent competing claims.
    locked = (await session.execute(
        select(OutboxEvent)
        .where(OutboxEvent.id == event_id, OutboxEvent.status == "pending")
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if locked is None:
        await session.rollback()
        return None

    if not recheck.allowed:
        target_status = recheck.block_status or "cancelled"
        await session.execute(
            text(
                "UPDATE outbox_events "
                "SET status = :status, lease_token = lease_token + 1, "
                "    revision = revision + 1, lease_expires_at = NULL, "
                "    last_error = :err, updated_at = now() "
                "WHERE id = :id AND status = 'pending'"
            ),
            {"id": event_id, "status": target_status, "err": recheck.reason},
        )
        await session.commit()
        return None

    dispatch_identity = locked.dispatch_identity or derive_dispatch_identity(
        locked.id, action_hash,
    )
    deadline = min(recheck.deadlines) if recheck.deadlines else None
    claimed = (await session.execute(
        text(
            "UPDATE outbox_events "
            "SET status = 'dispatching', "
            "    lease_token = lease_token + 1, "
            "    revision = revision + 1, "
            "    attempts = attempts + 1, "
            "    lease_expires_at = LEAST(:deadline, clock_timestamp() + "
            "        make_interval(secs => :seconds)), "
            "    action_hash = COALESCE(action_hash, :action_hash), "
            "    dispatch_identity = COALESCE(dispatch_identity, :dispatch_identity), "
            "    last_error = NULL, "
            "    reconciliation_reason = NULL, "
            "    updated_at = now() "
            "WHERE id = :id "
            "  AND status = 'pending' "
            "  AND attempts < :max_attempts "
            "  AND (action_hash IS NULL OR action_hash = :action_hash) "
            "  AND LEAST(:deadline, clock_timestamp() + "
            "      make_interval(secs => :seconds)) > clock_timestamp() "
            "RETURNING lease_token, revision, lease_expires_at, "
            "          action_hash, dispatch_identity, attempts"
        ),
        {
            "id": locked.id,
            "deadline": deadline,
            "seconds": _lease_seconds(),
            "action_hash": action_hash,
            "dispatch_identity": dispatch_identity,
            "max_attempts": MAX_OUTBOX_ATTEMPTS,
        },
    )).first()
    if claimed is None:
        await session.rollback()
        return None
    await session.commit()
    return OutboxClaim(
        event_id=locked.id,
        task_id=locked.task_id,
        outbox_type=locked.type,
        idempotency_key=locked.idempotency_key,
        payload=payload,
        action_hash=claimed[3],
        dispatch_identity=claimed[4],
        lease_token=claimed[0],
        revision=claimed[1],
        lease_expires_at=claimed[2],
        attempts=claimed[5],
    )


async def claim_next_outbox(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    guard_checker: GuardChecker | None = None,
) -> OutboxClaim | None:
    """Select one pending outbox row with FOR UPDATE SKIP LOCKED and claim it."""
    now = now or await task_service.database_time(session)
    candidate = (await session.execute(
        text(
            "SELECT id FROM outbox_events "
            "WHERE status = 'pending' AND attempts < :max_attempts "
            "ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED"
        ),
        {"max_attempts": MAX_OUTBOX_ATTEMPTS},
    )).first()
    # End the candidate-pick transaction so claim_outbox acquires locks in
    # canonical order (matter -> task chain -> outbox row).
    await session.rollback()
    if candidate is None:
        return None
    return await claim_outbox(session, candidate[0], now=now, guard_checker=guard_checker)


async def record_receipt(
    session: AsyncSession,
    claim: OutboxClaim,
    ack: DeliveryAck,
) -> int:
    """Write acknowledgment and mark delivered under the action lease & revision guard.

    Raises StaleOutboxLeaseError if the lease expired, was superseded, or the
    row moved out of dispatching (e.g. due to mid-flight cancellation/revocation).
    """
    receipt_body = {
        "dispatch_identity": claim.dispatch_identity,
        "action_hash": claim.action_hash,
        "provider_message_id": ack.provider_message_id,
        "receipt": ack.receipt,
    }
    receipt_json = json.dumps(receipt_body, sort_keys=True, allow_nan=False)
    receipt_hash = hash_payload(receipt_body)
    row = (await session.execute(
        text(
            "UPDATE outbox_events "
            "SET status = 'delivered', "
            "    revision = revision + 1, "
            "    lease_expires_at = NULL, "
            "    receipt = :receipt, "
            "    receipt_hash = :receipt_hash, "
            "    acknowledged_at = clock_timestamp(), "
            "    last_error = NULL, "
            "    reconciliation_reason = NULL, "
            "    updated_at = now() "
            "WHERE id = :id "
            "  AND status = 'dispatching' "
            "  AND lease_token = :lease_token "
            "  AND revision = :revision "
            "  AND action_hash = :action_hash "
            "  AND dispatch_identity = :dispatch_identity "
            "  AND lease_expires_at > clock_timestamp() "
            "RETURNING revision"
        ),
        {
            "id": claim.event_id,
            "lease_token": claim.lease_token,
            "revision": claim.revision,
            "action_hash": claim.action_hash,
            "dispatch_identity": claim.dispatch_identity,
            "receipt": receipt_json,
            "receipt_hash": receipt_hash,
        },
    )).first()
    if row is None:
        await session.rollback()
        raise StaleOutboxLeaseError(
            f"outbox {claim.event_id} lease or revision no longer permits receipt write",
        )
    await session.commit()
    return int(row[0])


async def release_not_sent(
    session: AsyncSession,
    claim: OutboxClaim,
    *,
    error: str,
    retryable: bool = True,
) -> str | None:
    """Release a definitively not-accepted send under the claim lease & revision.

    When retryable and attempts remain, returns to ``pending`` preserving the
    exact ``dispatch_identity`` and ``action_hash`` so retries reuse it.
    """
    exhausted = (not retryable) or claim.attempts >= MAX_OUTBOX_ATTEMPTS
    next_status = "failed" if exhausted else "pending"
    row = (await session.execute(
        text(
            "UPDATE outbox_events "
            "SET status = :next_status, "
            "    revision = revision + 1, "
            "    lease_expires_at = NULL, "
            "    last_error = :error, "
            "    dispatch_seq = CASE WHEN :requeue THEN dispatch_seq + 1 ELSE dispatch_seq END, "
            "    dispatched_at = CASE WHEN :requeue THEN NULL ELSE dispatched_at END, "
            "    updated_at = now() "
            "WHERE id = :id "
            "  AND status = 'dispatching' "
            "  AND lease_token = :lease_token "
            "  AND revision = :revision "
            "RETURNING status"
        ),
        {
            "id": claim.event_id,
            "next_status": next_status,
            "error": error[:512],
            "requeue": not exhausted,
            "lease_token": claim.lease_token,
            "revision": claim.revision,
        },
    )).first()
    if row is None:
        await session.rollback()
        return None
    await session.commit()
    return str(row[0])


async def mark_reconciliation_required(
    session: AsyncSession,
    claim: OutboxClaim,
    *,
    reason: str,
    error: str | None = None,
) -> bool:
    """Move an uncertain in-flight send to ``reconciliation_required`` under fence."""
    row = (await session.execute(
        text(
            "UPDATE outbox_events "
            "SET status = 'reconciliation_required', "
            "    revision = revision + 1, "
            "    lease_expires_at = NULL, "
            "    reconciliation_reason = :reason, "
            "    last_error = :error, "
            "    updated_at = now() "
            "WHERE id = :id "
            "  AND status = 'dispatching' "
            "  AND lease_token = :lease_token "
            "  AND revision = :revision "
            "RETURNING id"
        ),
        {
            "id": claim.event_id,
            "reason": reason[:256],
            "error": error[:512] if error else None,
            "lease_token": claim.lease_token,
            "revision": claim.revision,
        },
    )).first()
    if row is None:
        await session.rollback()
        return False
    await session.commit()
    return True


async def deliver_claimed(
    session: AsyncSession,
    claim: OutboxClaim,
    destination: OutboxDestination,
) -> DispatchRunResult:
    """Execute one claimed outbox send outside any DB transaction and record outcome."""
    request = DeliveryRequest(
        event_id=claim.event_id,
        outbox_type=claim.outbox_type,
        idempotency_key=claim.idempotency_key,
        dispatch_identity=claim.dispatch_identity,
        action_hash=claim.action_hash,
        payload=claim.payload,
    )
    try:
        ack = await destination.send(request)
    except DefinitiveNotSentError as exc:
        new_status = await release_not_sent(
            session, claim, error=str(exc) or exception_name(exc), retryable=exc.retryable,
        )
        if new_status is None:
            return DispatchRunResult(
                "superseded", claim.event_id, dispatch_identity=claim.dispatch_identity,
            )
        outcome: Literal["retry_pending", "failed"] = (
            "retry_pending" if new_status == "pending" else "failed"
        )
        return DispatchRunResult(
            outcome, claim.event_id, status=new_status,
            dispatch_identity=claim.dispatch_identity, reason=str(exc),
        )
    except Exception as exc:  # noqa: BLE001 - uncertain outcome must reconcile, never resend
        err_name = exception_name(exc)
        record_failure("outbox_send_uncertain", exc, record_id=claim.event_id)
        reason = (
            OPERATIONAL_RESOLUTION_REASON
            if not destination.supports_reconciliation
            else f"uncertain_delivery:{err_name}"
        )
        marked = await mark_reconciliation_required(
            session, claim, reason=reason, error=err_name,
        )
        if not marked:
            return DispatchRunResult(
                "superseded", claim.event_id, dispatch_identity=claim.dispatch_identity,
            )
        if not destination.supports_reconciliation:
            return DispatchRunResult(
                "operational_resolution_required",
                claim.event_id,
                status="reconciliation_required",
                dispatch_identity=claim.dispatch_identity,
                reason=OPERATIONAL_RESOLUTION_REASON,
            )
        return DispatchRunResult(
            "reconciliation_required",
            claim.event_id,
            status="reconciliation_required",
            dispatch_identity=claim.dispatch_identity,
            reason=reason,
        )

    try:
        await record_receipt(session, claim, ack)
    except StaleOutboxLeaseError:
        return DispatchRunResult(
            "superseded", claim.event_id, dispatch_identity=claim.dispatch_identity,
        )
    return DispatchRunResult(
        "delivered",
        claim.event_id,
        status="delivered",
        dispatch_identity=claim.dispatch_identity,
    )


async def reconcile_outbox_event(
    session: AsyncSession,
    event_id: str,
    registry: DestinationRegistry,
    *,
    now: datetime | None = None,
    guard_checker: GuardChecker | None = None,
) -> DispatchRunResult:
    """Reconcile one uncertain or lease-expired in-flight outbox row.

    Queries the destination under the original ``dispatch_identity``:
    - If the destination lacks idempotency/receipt lookup, parks the row in
      ``reconciliation_required`` for operational resolution without resending.
    - If the destination confirms delivery, writes the receipt under a fenced
      lease/revision check (never claiming false retraction even after a stop).
    - If the destination confirms the send did not land, rechecks authority:
      blocks as ``cancelled``/``paused`` if revoked/stopped, or re-queues to
      ``pending`` under the same ``dispatch_identity`` if allowed and attempts
      remain.
    """
    now = now or await task_service.database_time(session)
    event = await session.get(OutboxEvent, event_id, populate_existing=True)
    if event is None:
        await session.rollback()
        return DispatchRunResult("unknown_event", event_id)
    event_status = event.status
    event_dispatch_identity = event.dispatch_identity
    event_action_hash = event.action_hash
    event_type = event.type
    event_lease_expires_at = event.lease_expires_at
    if event_status in ("delivered", "failed", "cancelled"):
        await session.rollback()
        return DispatchRunResult("already_completed", event_id, status=event_status)
    if event_status == "dispatching" and (
        event_lease_expires_at is None or event_lease_expires_at > now
    ):
        await session.rollback()
        return DispatchRunResult("leased_elsewhere", event_id, status=event_status)
    if event_status not in ("reconciliation_required", "dispatching"):
        await session.rollback()
        return DispatchRunResult("superseded", event_id, status=event_status)

    if event_dispatch_identity is None or event_action_hash is None:
        # Never claimed with an identity; cannot reconcile an unknown send.
        await session.rollback()
        return DispatchRunResult(
            "operational_resolution_required",
            event_id,
            status="reconciliation_required",
            reason="missing_dispatch_identity",
        )

    destination = registry.get(event_type)
    if destination is None or not destination.supports_reconciliation:
        await session.execute(
            text(
                "UPDATE outbox_events "
                "SET status = 'reconciliation_required', "
                "    revision = revision + 1, "
                "    lease_token = lease_token + 1, "
                "    lease_expires_at = NULL, "
                "    reconciliation_reason = :reason, "
                "    updated_at = now() "
                "WHERE id = :id "
                "  AND (status = 'reconciliation_required' "
                "       OR (status = 'dispatching' AND lease_expires_at <= clock_timestamp()))"
            ),
            {"id": event_id, "reason": OPERATIONAL_RESOLUTION_REASON},
        )
        await session.commit()
        return DispatchRunResult(
            "operational_resolution_required",
            event_id,
            status="reconciliation_required",
            dispatch_identity=event_dispatch_identity,
            reason=OPERATIONAL_RESOLUTION_REASON,
        )

    # Acquire a fenced reconciliation lease before calling destination.lookup().
    taken = (await session.execute(
        text(
            "UPDATE outbox_events "
            "SET lease_token = lease_token + 1, "
            "    revision = revision + 1, "
            "    lease_expires_at = clock_timestamp() + make_interval(secs => :seconds), "
            "    updated_at = now() "
            "WHERE id = :id "
            "  AND (status = 'reconciliation_required' "
            "       OR (status = 'dispatching' AND lease_expires_at <= clock_timestamp())) "
            "  AND (lease_expires_at IS NULL OR lease_expires_at <= clock_timestamp()) "
            "RETURNING lease_token, revision, action_hash, dispatch_identity, attempts, status"
        ),
        {"id": event_id, "seconds": _lease_seconds()},
    )).first()
    if taken is None:
        await session.rollback()
        return DispatchRunResult("leased_elsewhere", event_id, status=event_status)
    lease_token = int(taken[0])
    revision = int(taken[1])
    action_hash = str(taken[2])
    dispatch_identity = str(taken[3])
    attempts = int(taken[4])
    await session.commit()

    try:
        lookup = await destination.lookup(dispatch_identity, action_hash=action_hash)
    except Exception as exc:  # noqa: BLE001 - transient lookup error keeps reconciliation_required
        err_name = exception_name(exc)
        record_failure("outbox_reconcile_lookup", exc, record_id=event_id)
        await session.execute(
            text(
                "UPDATE outbox_events "
                "SET status = 'reconciliation_required', "
                "    revision = revision + 1, "
                "    lease_expires_at = NULL, "
                "    last_error = :err, "
                "    updated_at = now() "
                "WHERE id = :id AND lease_token = :lease_token AND revision = :revision"
            ),
            {"id": event_id, "err": err_name, "lease_token": lease_token, "revision": revision},
        )
        await session.commit()
        return DispatchRunResult(
            "reconciliation_required",
            event_id,
            status="reconciliation_required",
            dispatch_identity=dispatch_identity,
            reason=err_name,
        )

    if lookup.status == "delivered":
        ack = lookup.ack or DeliveryAck()
        receipt_body = {
            "dispatch_identity": dispatch_identity,
            "action_hash": action_hash,
            "provider_message_id": ack.provider_message_id,
            "receipt": ack.receipt,
            "reconciled": True,
        }
        receipt_json = json.dumps(receipt_body, sort_keys=True, allow_nan=False)
        receipt_hash = hash_payload(receipt_body)
        updated = (await session.execute(
            text(
                "UPDATE outbox_events "
                "SET status = 'delivered', "
                "    revision = revision + 1, "
                "    lease_expires_at = NULL, "
                "    receipt = :receipt, "
                "    receipt_hash = :receipt_hash, "
                "    acknowledged_at = clock_timestamp(), "
                "    last_error = NULL, "
                "    updated_at = now() "
                "WHERE id = :id "
                "  AND lease_token = :lease_token "
                "  AND revision = :revision "
                "  AND action_hash = :action_hash "
                "  AND dispatch_identity = :dispatch_identity "
                "  AND lease_expires_at > clock_timestamp() "
                "RETURNING revision"
            ),
            {
                "id": event_id,
                "lease_token": lease_token,
                "revision": revision,
                "action_hash": action_hash,
                "dispatch_identity": dispatch_identity,
                "receipt": receipt_json,
                "receipt_hash": receipt_hash,
            },
        )).first()
        if updated is None:
            await session.rollback()
            return DispatchRunResult(
                "superseded", event_id, dispatch_identity=dispatch_identity,
            )
        await session.commit()
        return DispatchRunResult(
            "reconciled_delivered",
            event_id,
            status="delivered",
            dispatch_identity=dispatch_identity,
        )

    if lookup.status == "not_found":
        # Confirmed first attempt did NOT land. Recheck current authority before
        # allowing a retry under the original dispatch_identity.
        current = await session.get(OutboxEvent, event_id, populate_existing=True)
        if current is None:
            await session.rollback()
            return DispatchRunResult("unknown_event", event_id)
        payload = _parse_payload(current)
        check_now = await task_service.database_time(session)
        recheck = await _recheck_authority(
            session, current, payload, now=check_now, guard_checker=guard_checker,
        )
        if recheck.limit_error is not None:
            await session.rollback()
            await task_service.stop_for_limit(session, recheck.limit_error)
            # Ensure the row itself is cancelled if stop_for_limit did not cover it.
            await session.execute(
                text(
                    "UPDATE outbox_events "
                    "SET status = 'cancelled', revision = revision + 1, "
                    "    lease_expires_at = NULL, last_error = 'task_lifetime_exhausted', "
                    "    updated_at = now() "
                    "WHERE id = :id AND status IN ('reconciliation_required', 'dispatching')"
                ),
                {"id": event_id},
            )
            await session.commit()
            return DispatchRunResult(
                "reconciled_blocked",
                event_id,
                status="cancelled",
                dispatch_identity=dispatch_identity,
                reason="task_lifetime_exhausted",
            )

        if not recheck.allowed:
            target_status = recheck.block_status or "cancelled"
            updated = (await session.execute(
                text(
                    "UPDATE outbox_events "
                    "SET status = :target, "
                    "    revision = revision + 1, "
                    "    lease_expires_at = NULL, "
                    "    last_error = :err, "
                    "    updated_at = now() "
                    "WHERE id = :id "
                    "  AND lease_token = :lease_token "
                    "  AND revision = :revision "
                    "  AND lease_expires_at > clock_timestamp() "
                    "RETURNING status"
                ),
                {
                    "id": event_id,
                    "target": target_status,
                    "err": recheck.reason,
                    "lease_token": lease_token,
                    "revision": revision,
                },
            )).first()
            if updated is None:
                await session.rollback()
                return DispatchRunResult(
                    "superseded", event_id, dispatch_identity=dispatch_identity,
                )
            await session.commit()
            return DispatchRunResult(
                "reconciled_blocked",
                event_id,
                status=target_status,
                dispatch_identity=dispatch_identity,
                reason=recheck.reason,
            )

        if attempts >= MAX_OUTBOX_ATTEMPTS:
            updated = (await session.execute(
                text(
                    "UPDATE outbox_events "
                    "SET status = 'failed', "
                    "    revision = revision + 1, "
                    "    lease_expires_at = NULL, "
                    "    last_error = 'attempts_exhausted', "
                    "    updated_at = now() "
                    "WHERE id = :id "
                    "  AND lease_token = :lease_token "
                    "  AND revision = :revision "
                    "  AND lease_expires_at > clock_timestamp() "
                    "RETURNING status"
                ),
                {"id": event_id, "lease_token": lease_token, "revision": revision},
            )).first()
            if updated is None:
                await session.rollback()
                return DispatchRunResult(
                    "superseded", event_id, dispatch_identity=dispatch_identity,
                )
            await session.commit()
            return DispatchRunResult(
                "reconciled_failed",
                event_id,
                status="failed",
                dispatch_identity=dispatch_identity,
                reason="attempts_exhausted",
            )

        # Safe to retry under the exact original dispatch_identity.
        updated = (await session.execute(
            text(
                "UPDATE outbox_events "
                "SET status = 'pending', "
                "    revision = revision + 1, "
                "    lease_expires_at = NULL, "
                "    reconciliation_reason = NULL, "
                "    dispatch_seq = dispatch_seq + 1, "
                "    dispatched_at = NULL, "
                "    updated_at = now() "
                "WHERE id = :id "
                "  AND lease_token = :lease_token "
                "  AND revision = :revision "
                "  AND lease_expires_at > clock_timestamp() "
                "RETURNING status"
            ),
            {"id": event_id, "lease_token": lease_token, "revision": revision},
        )).first()
        if updated is None:
            await session.rollback()
            return DispatchRunResult(
                "superseded", event_id, dispatch_identity=dispatch_identity,
            )
        await session.commit()
        return DispatchRunResult(
            "reconciled_retry",
            event_id,
            status="pending",
            dispatch_identity=dispatch_identity,
        )

    # lookup.status == "unknown": leave in reconciliation_required, never resend.
    await session.execute(
        text(
            "UPDATE outbox_events "
            "SET status = 'reconciliation_required', "
            "    revision = revision + 1, "
            "    lease_expires_at = NULL, "
            "    last_error = :err, "
            "    updated_at = now() "
            "WHERE id = :id AND lease_token = :lease_token AND revision = :revision"
        ),
        {
            "id": event_id,
            "err": lookup.reason or "destination_status_unknown",
            "lease_token": lease_token,
            "revision": revision,
        },
    )
    await session.commit()
    return DispatchRunResult(
        "reconciliation_required",
        event_id,
        status="reconciliation_required",
        dispatch_identity=dispatch_identity,
        reason=lookup.reason or "destination_status_unknown",
    )


async def process_outbox_event(
    session: AsyncSession,
    event_id: str,
    registry: DestinationRegistry,
    *,
    guard_checker: GuardChecker | None = None,
) -> DispatchRunResult:
    """Process one outbox event wake end-to-end: claim/send or reconcile."""
    now = await task_service.database_time(session)
    event = await session.get(OutboxEvent, event_id, populate_existing=True)
    if event is None:
        return DispatchRunResult("unknown_event", event_id)
    if event.status in ("delivered", "failed", "cancelled"):
        return DispatchRunResult("already_completed", event_id, status=event.status)
    if event.status == "paused":
        return DispatchRunResult("paused", event_id, status="paused")
    if event.status == "reconciliation_required" or (
        event.status == "dispatching"
        and event.lease_expires_at is not None
        and event.lease_expires_at <= now
    ):
        return await reconcile_outbox_event(
            session, event_id, registry, now=now, guard_checker=guard_checker,
        )
    if event.status == "dispatching":
        return DispatchRunResult("leased_elsewhere", event_id, status="dispatching")

    destination = registry.get(event.type)
    if destination is None:
        return DispatchRunResult("no_destination", event_id, status=event.status)

    claim = await claim_outbox(session, event_id, now=now, guard_checker=guard_checker)
    if claim is None:
        refreshed = await session.get(OutboxEvent, event_id, populate_existing=True)
        if refreshed is None:
            return DispatchRunResult("unknown_event", event_id)
        if refreshed.status == "paused":
            return DispatchRunResult(
                "paused", event_id, status="paused", reason=refreshed.last_error,
            )
        if refreshed.status == "cancelled":
            return DispatchRunResult(
                "blocked", event_id, status="cancelled", reason=refreshed.last_error,
            )
        if refreshed.status in ("delivered", "failed"):
            return DispatchRunResult("already_completed", event_id, status=refreshed.status)
        return DispatchRunResult("leased_elsewhere", event_id, status=refreshed.status)

    return await deliver_claimed(session, claim, destination)


async def reconcile_outbox_rows(
    session: AsyncSession,
    registry: DestinationRegistry,
    *,
    limit: int = 50,
    now: datetime | None = None,
    guard_checker: GuardChecker | None = None,
) -> OutboxReconcileReport:
    """Bounded reconciliation pass for uncertain and lease-expired outbox rows."""
    now = now or await task_service.database_time(session)
    query_result = await session.execute(
        text(
            "SELECT id FROM outbox_events "
            "WHERE ("
            "  (status = 'reconciliation_required' "
            "   AND COALESCE(reconciliation_reason, '') <> :op_reason "
            "   AND (lease_expires_at IS NULL OR lease_expires_at <= :now)) "
            "  OR (status = 'dispatching' AND lease_expires_at <= :now)"
            ") "
            "ORDER BY created_at, id LIMIT :limit"
        ),
        {"op_reason": OPERATIONAL_RESOLUTION_REASON, "now": now, "limit": limit},
    )
    rows: list[str] = [str(row[0]) for row in query_result.all()]
    await session.commit()

    report = OutboxReconcileReport(examined=len(rows))
    for event_id in rows:
        report.event_ids.append(event_id)
        res = await reconcile_outbox_event(
            session, event_id, registry, now=now, guard_checker=guard_checker,
        )
        if res.outcome == "reconciled_delivered":
            report.delivered += 1
        elif res.outcome == "reconciled_retry":
            report.retried += 1
        elif res.outcome == "reconciled_blocked":
            report.blocked += 1
        elif res.outcome == "reconciled_failed":
            report.failed += 1
        elif res.outcome == "operational_resolution_required":
            report.operational_resolution += 1
        elif res.outcome == "reconciliation_required":
            report.pending_reconciliation += 1
    return report
