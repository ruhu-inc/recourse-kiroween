"""Human review and takeover (R14).

Approval is bound to the exact review record:
- delivery goes to the review's own thread, in reply to its originating message
  (never "the first thread between these agents");
- the originating request must be unchanged (payload hash) and the configuration
  it was prepared under must still be the published one; otherwise the review is
  invalidated;
- the approved text must match the reviewed content hash; edits invalidate;
- only a user who may act for the reviewing agent with the 'review' permission
  may decide. Silence or timeout never approves.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.durable import ApplicationStepCommit
from app.models.identity import AgentIdentity, Membership
from app.models.network import AgentMessage, HumanReview, NetworkThread
from app.models.professional import AgentConfiguration, Verification
from app.services import inbox as inbox_svc
from app.services import message_budget, task_projection
from app.services import professional_agent as professional
from app.services import release_gate as gate
from app.services import reply_scope as scope_svc
from app.services import task_service as task_svc
from app.services.authority import PERM_REVIEW, can_act_for_agent
from app.services.durable_step import (
    AuthorityProof,
    BudgetExhaustedError,
    StaleLeaseError,
    StepRequest,
    commit_step,
    hash_payload,
)
from app.services.inquiry_service import _load_owned
from app.services.lease import LeaseUnavailableError, stage_lease

APPROVED = "approved"
REJECTED = "rejected"
INVALIDATED = "invalidated"
PENDING = "pending"
# Historic prepare_only draft: private to the owning professional, never decidable
# or sent. New prepare_only drafts open a pending review instead.
PREPARED_PRIVATE = "prepared_private"


class ReviewAuthorityError(RuntimeError):
    """Actor may not decide this review."""


class ReviewStateError(RuntimeError):
    """The review is not in a state that permits this action."""


class ReviewChecksFailed(ReviewStateError):
    """The draft fails a content check. The review stays pending: nothing is
    invalidated, and the reviewer can edit the reply by taking over."""

    def __init__(self, failures: tuple[str, ...]) -> None:
        self.failures = failures
        self.reason = failures[0] if failures else "output_invalid"
        super().__init__(gate.check_message(failures))


@dataclass(frozen=True)
class ReviewOutcome:
    review_id: str
    state: str
    sent_message_id: str | None


@dataclass(frozen=True)
class ReviewInboxEntry:
    review_id: str
    reviewer_agent_id: str
    recipient_agent_id: str
    state: str
    draft_content: str | None
    content_hash: str | None
    content_available: bool
    hold_reason: str | None
    approved_reply_scope: str | None


async def inbox_view(
    session: AsyncSession, review_id: str, user_id: str,
) -> ReviewInboxEntry | None:
    """Read current review content under its source permission, without approving it.

    Advisory and lock-free (Requirement 23.7/23.8): the same checks as a decision, taking no
    row locks and writing nothing. A decision re-checks everything under lock."""
    review = await _authorised_review(session, review_id, user_id, lock=False)
    try:
        await _reviewer(session, review, user_id, lock=False)
    except ReviewAuthorityError:
        return None
    if review.state != PENDING:
        return None
    reason = None
    if review.task_id is None:
        reason = "This response needs fresh permission and preparation."
    else:
        try:
            await task_svc.validate_task(session, review.task_id, lock=False, permissions=True)
        except (task_svc.TaskStateError, task_svc.TaskOwnershipError):
            reason = "Client access is paused, stopped or needs renewed permission."
        if (reason is None and await _approval_gap(
                session, review, review.draft_content, lock=False,
                content_checks=False) is not None):
            reason = "This response needs fresh preparation before review."
    from app.services import disclosures

    if reason is None:
        # A draft that fails a content check stays readable so the reviewer can
        # see why and edit it; approval is refused until it is fixed.
        failures = await _content_failures(session, review, review.draft_content, lock=False)
        if failures:
            return ReviewInboxEntry(
                review.id, review.reviewer_agent_id, review.recipient_agent_id, review.state,
                review.draft_content, review.content_hash, True, gate.check_message(failures),
                await disclosures.approved_reply_scope(
                    session, await session.get(AgentMessage, review.originating_message_id)),
            )

    origin = (
        await session.get(AgentMessage, review.originating_message_id) if reason is None else None
    )
    return ReviewInboxEntry(
        review.id, review.reviewer_agent_id, review.recipient_agent_id, review.state,
        review.draft_content if reason is None else None,
        review.content_hash if reason is None else None,
        reason is None, reason, await disclosures.approved_reply_scope(session, origin),
    )
async def _authorised_review(
    session: AsyncSession, review_id: str, reviewer_user_id: str, *, lock: bool = True,
) -> HumanReview:
    review = await session.get(HumanReview, review_id, populate_existing=not lock)
    if review is None:
        raise ReviewAuthorityError("review not accessible")
    agent = await session.get(AgentIdentity, review.reviewer_agent_id)
    if agent is None or not await can_act_for_agent(
        session, reviewer_user_id, agent, PERM_REVIEW
    ):
        raise ReviewAuthorityError("not authorised to review for this agent")
    if not lock:
        return review
    thread = await session.get(NetworkThread, review.thread_id)
    if thread is not None and thread.matter_id:
        initiator = await session.get(AgentIdentity, thread.initiator_agent_id)
        if initiator is not None and initiator.owner_user_id:
            await _load_owned(session, thread.matter_id, initiator.owner_user_id, lock=True)
    if review.task_id:
        await task_svc.task_chain(session, review.task_id, lock=True)
    review = (
        await session.execute(
            select(HumanReview).where(HumanReview.id == review_id)
            .with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one()
    return review
def _basis(review: HumanReview) -> str:
    return hash_payload({
        "review": review.id, "task": review.task_id, "thread": review.thread_id,
        "origin": [review.originating_message_id, review.originating_payload_hash],
        "configuration": [review.configuration_id, review.configuration_hash],
        "input_hash": review.input_hash, "content_hash": review.content_hash,
        "reviewer_agent_id": review.reviewer_agent_id, "recipient": review.recipient_agent_id,
    })


async def _reviewer(
    session: AsyncSession, review: HumanReview, user_id: str, *, lock: bool = True,
) -> AgentIdentity:
    agent = await session.get(AgentIdentity, review.reviewer_agent_id)
    if agent is None or not await can_act_for_agent(
        session, user_id, agent, PERM_REVIEW, lock=lock,
    ):
        raise ReviewAuthorityError("not authorised to review for this agent")
    from app.services.delegation_runtime import require_reviewer
    try:
        await require_reviewer(session, review, user_id, lock=lock)
    except task_svc.TaskPermissionError as exc:
        raise ReviewAuthorityError(str(exc)) from exc
    return agent


async def _content_failures(
    session: AsyncSession, review: HumanReview, content: str, *, lock: bool = True,
) -> tuple[str, ...]:
    """AI-output content checks for an agent's draft, against the firm's current
    published configuration (its confirmed fees and approved sources). Empty when
    the configuration or request is gone: _approval_gap reports that instead."""
    from app.services import professional_service as prof_svc

    origin = await session.get(AgentMessage, review.originating_message_id)
    status = await prof_svc.agent_may_act_now(
        session, review.reviewer_agent_id, config_id=review.configuration_id, lock=lock
    )
    if origin is None or not status.allowed or status.config is None:
        return ()
    return _content_check(origin, review, status.config, content)


def _content_check(
    origin: AgentMessage, review: HumanReview, config: AgentConfiguration, content: str,
) -> tuple[str, ...]:
    return gate.output_failures(gate.ReleaseContext(
        request_type=origin.message_type, jurisdiction=review.scope_jurisdiction,
        practice_area=review.scope_category, request_text=professional._request_text(origin),
        draft_text=content, cited_ids=gate.extract_cited_ids(content),
        available_ids=professional._available_ids(config),
        confirmed_fees=gate.confirmed_fee_amounts(config),
    ))


async def _approval_gap(
    session: AsyncSession, review: HumanReview, content: str, *, lock: bool = True,
    content_checks: bool = True,
) -> str | None:
    if (hashlib.sha256(content.encode()).hexdigest() != review.content_hash
            or hashlib.sha256(review.draft_content.encode()).hexdigest() != review.content_hash):
        return "content edited; create a new review"
    if review.configuration_hash is None or review.input_hash is None:
        return "legacy review lacks generation-time bindings; prepare a new review"
    origin = await session.get(AgentMessage, review.originating_message_id, populate_existing=True)
    thread = await session.get(NetworkThread, review.thread_id, populate_existing=True)
    if (origin is None or thread is None or origin.thread_id != thread.id
            or origin.task_id != review.task_id
            or origin.recipient_agent_id != review.reviewer_agent_id
            or thread.recipient_agent_id != review.reviewer_agent_id
            or thread.initiator_agent_id != review.recipient_agent_id):
        return "originating thread or request is missing"
    if await professional.screening_hold(session, origin):
        return "Client disclosure permission is no longer current."
    if origin.payload_hash != review.originating_payload_hash:
        return "originating request changed"
    try:
        await task_svc.validate_peer_request(session, origin, lock=lock)
    except (task_svc.TaskStateError, task_svc.TaskOwnershipError):
        return "originating request permission changed"
    from app.services import professional_service as prof_svc
    status = await prof_svc.agent_may_act_now(
        session, review.reviewer_agent_id, config_id=review.configuration_id, lock=lock
    )
    if not status.allowed or status.config is None:
        return status.reason or "configuration is no longer published"
    config = status.config
    decision = await professional.evaluate_current(session, config, origin, content,
                                     review.scope_jurisdiction, review.scope_category, lock=lock)
    prepared = professional.PreparedReply(
        config.id, review.configuration_hash, review.input_hash, content, None, decision,
        review.scope_jurisdiction, review.scope_category,
    )
    try:
        await professional.validate_prepared(session, origin, prepared,
                                             review.scope_jurisdiction, review.scope_category,
                                             lock=lock)
    except task_svc.TaskPermissionError as exc:
        return str(exc)
    mode = decision.mode
    if mode == gate.PROHIBITED:
        return "published policy prohibits this action"
    content_failures = _content_check(origin, review, config, content) if content_checks else ()
    if content_failures:
        return "content checks failed: " + ", ".join(content_failures)
    return None


async def _gate_scope(session: AsyncSession, review: HumanReview, scope: str) -> None:
    thread = await session.get(NetworkThread, review.thread_id)
    await scope_svc.require_for(
        session, scope, matter_id=thread.matter_id if thread else None,
        recipient_agent_id=review.reviewer_agent_id, origin_id=review.originating_message_id)


async def _stage_reply(
    session: AsyncSession, review: HumanReview, content: str, scope: str,
) -> str:
    msg, _ = await inbox_svc.stage_message(
        session, authenticated_agent_id=review.reviewer_agent_id,
        msg=inbox_svc.OutboundMessage(
            thread_id=review.thread_id, client_message_id=f"reviewed_{review.id}",
            recipient_agent_id=review.recipient_agent_id,
            message_type="result", purpose="lawyer-reviewed response",
            payload=json.dumps({"text": content}), in_reply_to=review.originating_message_id,
        ),
    )
    msg.provenance = "human_reviewed"
    msg.reply_scope = scope
    thread = await session.get(NetworkThread, review.thread_id)
    if thread is not None and thread.matter_id:
        from app.services import inquiry_service
        initiator = await session.get(AgentIdentity, thread.initiator_agent_id)
        if initiator is not None and initiator.owner_user_id:
            await inquiry_service.add_turn(
                session, inquiry_id=thread.matter_id, owner_user_id=initiator.owner_user_id,
                role="event", kind="reply", data={
                    "outcome": "answered", "provenance": "human_reviewed",
                    "reply_scope": scope, "recipient_agent_id": review.reviewer_agent_id,
                    "reply_message_id": msg.id,
                }, commit=False,
            )
    return msg.id


async def _decide(
    session: AsyncSession, *, review_id: str, user_id: str, state: str, content: str = "",
    scope: str | None = None,
) -> ReviewOutcome:
    review = await _authorised_review(session, review_id, user_id)
    if review.task_id is None:
        raise ReviewStateError("legacy review has no task binding; prepare a new review")
    task_id = review.task_id
    if review.state != PENDING:
        await _reviewer(session, review, user_id)
        if (review.state != state or review.decided_by_user_id != user_id
                or (state == APPROVED and hashlib.sha256(content.encode()).hexdigest()
                    != review.content_hash)
                or (state == APPROVED and await _sent_scope(session, review) != scope)):
            raise ReviewStateError(f"review is {review.state}, not pending")
        step = (await session.execute(select(ApplicationStepCommit).where(
            ApplicationStepCommit.review_id == review.id,
            ApplicationStepCommit.step_id == "human.review:" + review.id,
        ))).scalar_one_or_none()
        if step is None or step.state_revision is None:
            raise ReviewStateError("completed legacy review has no step receipt")
        request = StepRequest(
            task_id=task_id, step_id=step.step_id, fencing_token=step.fencing_token,
            expected_state_revision=step.state_revision - 1, input_hash=step.input_hash,
            next_state="waiting_for_user", result_hash=step.result_hash,
            review_id=review.id, review_actor_user_id=user_id, review_state=state,
        )
        result = await commit_step(session, request)
    else:
        try:
            lease = await stage_lease(session, task_id, permissions=state == APPROVED)
        except LeaseUnavailableError as exc:
            raise ReviewStateError("task is busy; retry this decision") from exc
        if state == APPROVED:
            await _gate_scope(session, review, str(scope))
            # A draft that fails a content check is refused, not invalidated: the
            # reviewer keeps it and can edit it by taking over the conversation.
            failures = await _content_failures(session, review, content)
            if failures:
                raise ReviewChecksFailed(failures)
        reason = await _approval_gap(session, review, content) if state == APPROVED else None
        final_state = INVALIDATED if reason else state
        input_hash = _basis(review)
        result_hash = hash_payload({"review_id": review.id, "actor_user_id": user_id,
                                    "state": final_state, "requested_content_hash":
                                    hashlib.sha256(content.encode()).hexdigest(), "reason": reason,
                                    **({"reply_scope": scope} if scope else {})})

        async def authorize() -> AuthorityProof:
            current = await session.get(HumanReview, review_id, populate_existing=True)
            assert current is not None
            agent = await _reviewer(session, current, user_id)
            if final_state == APPROVED:
                await _gate_scope(session, current, str(scope))
            if _basis(current) != input_hash:
                raise ReviewStateError("review changed before decision")
            if final_state == APPROVED:
                changed = await _approval_gap(session, current, content)
                if changed:
                    raise ReviewStateError(changed)
            task = await task_svc.load_task(session, task_id, lock=True)
            membership = (await session.execute(select(Membership).where(
                Membership.user_id == user_id, Membership.organisation_id == agent.owner_org_id,
            ))).scalar_one_or_none() if agent.owner_org_id else None
            config = await session.get(AgentConfiguration, current.configuration_id)
            verifications = list((await session.execute(select(Verification).where(
                Verification.profile_id == config.profile_id,
            ).order_by(Verification.id))).scalars()) if config else []
            return AuthorityProof(
                "human_review_decision", "allow" if final_state == APPROVED else "deny",
                ("explicit_human_decision", final_state),
                {"schema": "human-review-authority-v1", "task_id": task_id,
                 "owner_user_id": task.owner_user_id, "actor_agent_id": agent.id,
                 "actor_user_id": user_id, "review_id": review_id, "review_state": final_state,
                 "context_hash": input_hash, "result_hash": result_hash,
                 "configuration_id": current.configuration_id,
                 "configuration_version": config.version if config else None,
                 "configuration_hash": current.configuration_hash,
                 "verification_records": [{"id": v.id, "state": v.state,
                                           "checked_at": v.checked_at, "expires_at": v.expires_at}
                                          for v in verifications],
                 "prepared_input_hash": current.input_hash, "content_hash": current.content_hash,
                 "recipient_agent_id": current.recipient_agent_id,
                 "membership_id": membership.id if membership else None,
                 "membership_status": membership.status if membership else None,
                 "membership_permissions_hash": hash_payload(membership.permissions)
                 if membership else None,
                 "permitted_effects": ["record_reviewed_reply"] if final_state == APPROVED
                 else ["record_review_decision"],
                 "reason": reason, "state_revision": task.state_revision,
                 "fencing_token": task.lease_fencing_token,
                 "checked_at": (await task_svc.database_time(session)).isoformat()},
            )

        async def apply() -> dict[str, str | None]:
            current = await session.get(HumanReview, review_id)
            assert current is not None
            current.state, current.decided_by_user_id = final_state, user_id
            await session.flush()
            sent = (await _stage_reply(session, current, content, str(scope))
                    if final_state == APPROVED else None)
            current.sent_message_id = sent
            return {"schema": "human-review-commit-v1", "review_id": review_id,
                    "state": final_state, "sent_message_id": sent, "result_hash": result_hash}

        result = await commit_step(session, StepRequest(
            task_id=task_id, step_id="human.review:" + review_id,
            fencing_token=lease.fencing_token, expected_state_revision=lease.state_revision,
            input_hash=input_hash, next_state="waiting_for_user", result_hash=result_hash,
            review_id=review_id, review_actor_user_id=user_id, review_state=final_state,
        ), authorize=authorize, apply=apply)
    assert result.snapshot is not None
    snapshot = result.snapshot
    await task_projection.recover_review(session, review_id)
    if snapshot["state"] == INVALIDATED:
        raise ReviewStateError(f"review invalidated: {reason}")
    return ReviewOutcome(review_id, snapshot["state"], snapshot["sent_message_id"])


async def _sent_scope(session: AsyncSession, review: HumanReview) -> str | None:
    sent = (await session.get(AgentMessage, review.sent_message_id)
            if review.sent_message_id else None)
    return sent.reply_scope if sent is not None else None


async def approve(
    session: AsyncSession, *, review_id: str, reviewer_user_id: str, approved_content: str,
    reply_scope: str | None,
) -> ReviewOutcome:
    # The label must be allowlisted. A substantive label additionally needs a current
    # cleared screening plus separate client consent (task 8.10), checked against live
    # state once the reviewer is authorised and again inside the decision step. A
    # refusal leaves the review pending.
    scope = scope_svc.label(reply_scope)
    try:
        return await _decide(session, review_id=review_id, user_id=reviewer_user_id,
                             state=APPROVED, content=approved_content, scope=scope)
    except (StaleLeaseError, BudgetExhaustedError) as exc:
        await session.rollback()
        raise ReviewStateError("review task changed; reload before deciding") from exc
    except message_budget.MessageBudgetUnavailable as exc:
        await message_budget.latch_failure(session, exc)
        raise
    except BaseException:
        await session.rollback()
        raise


async def reject(
    session: AsyncSession, *, review_id: str, reviewer_user_id: str,
) -> ReviewOutcome:
    try:
        return await _decide(session, review_id=review_id, user_id=reviewer_user_id, state=REJECTED)
    except (StaleLeaseError, BudgetExhaustedError) as exc:
        await session.rollback()
        raise ReviewStateError("review task changed; reload before deciding") from exc
    except BaseException:
        await session.rollback()
        raise
