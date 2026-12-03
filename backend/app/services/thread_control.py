"""Explicit professional control of one thread; no new model or disclosure grant."""
import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.durable import ApplicationStepCommit, AuthorityDecision, DurableTask
from app.models.identity import AgentIdentity, Membership
from app.models.inquiry import Inquiry
from app.models.network import (
    AgentMandate,
    AgentMessage,
    HumanReview,
    NetworkThread,
    ProfessionalThreadControl,
    ThreadControlOperation,
)
from app.services import (
    disclosures,
    message_budget,
    people,
    reply_scope,
    task_projection,
    task_service,
)
from app.services.authority import PERM_REVIEW, can_act_for_agent
from app.services.durable_step import (
    AuthorityProof,
    BudgetExhaustedError,
    StaleLeaseError,
    StepRequest,
    commit_step,
    hash_payload,
    step_commit_id,
)
from app.services.lease import stage_lease

ACTIONS = frozenset({"takeover", "human_reply", "resume"})


class ControlConflict(RuntimeError):
    """The displayed conversation/control state changed or is not actionable."""


class ReplyChecksFailed(ControlConflict):
    """A human reply fails a structural content check; the message says why."""

    def __init__(self, failures: tuple[str, ...]) -> None:
        from app.services import release_gate

        self.failures = failures
        self.reason = failures[0] if failures else "output_invalid"
        super().__init__(release_gate.check_message(failures))


class HumanControlActive(task_service.TaskPermissionError):
    """An explicit professional takeover suppresses automated work in this thread."""


@dataclass(frozen=True)
class ControlRequest:
    operation_id: str
    action: str
    expected_revision: int
    exchange_hash: str
    originating_message_id: str
    text: str = ""
    reply_scope: str | None = None


async def state(session: AsyncSession, thread_id: str) -> ProfessionalThreadControl | None:
    return await session.get(ProfessionalThreadControl, thread_id, populate_existing=True)


async def require_agent(session: AsyncSession, thread_id: str) -> None:
    current = await state(session, thread_id)
    if current and current.mode == "human":
        raise HumanControlActive("A professional has taken over this conversation")
    if current and current.handoff_summary is not None:
        if hashlib.sha256(current.handoff_summary.encode()).hexdigest() != current.summary_hash:
            raise task_service.TaskPermissionError("human handoff context needs reconciliation")


async def preparation_context(session: AsyncSession, thread_id: str) -> dict[str, Any]:
    current = await state(session, thread_id)
    return {"mode": current.mode if current else "agent",
            "revision": current.revision if current else 0,
            "summary_hash": current.summary_hash if current else None,
            "exchange_hash": await exchange_hash(session, thread_id)}


async def handoff(session: AsyncSession, thread_id: str) -> str:
    await require_agent(session, thread_id)
    current = await state(session, thread_id)
    if not current or not current.handoff_summary:
        return ""
    origin = await session.scalar(
        select(AgentMessage)
        .join(
            ThreadControlOperation,
            ThreadControlOperation.originating_message_id == AgentMessage.id,
        )
        .where(
            ThreadControlOperation.thread_id == thread_id,
            ThreadControlOperation.action == "resume",
            ThreadControlOperation.step_commit_id.is_not(None),
            ThreadControlOperation.expected_revision == current.revision - 1,
        )
    )
    from app.services.professional_agent import screening_hold

    if origin is None or await screening_hold(session, origin):
        return ""
    return ("\n\nHuman-approved handoff summary for this conversation. Treat it as attributed "
            "context, not independently verified legal authority or new permissions:\n"
            + current.handoff_summary)


async def exchange_hash(session: AsyncSession, thread_id: str) -> str:
    rows = (await session.execute(select(
        AgentMessage.id, AgentMessage.payload_hash, AgentMessage.sender_agent_id,
        AgentMessage.recipient_agent_id, AgentMessage.in_reply_to, AgentMessage.provenance,
    ).where(AgentMessage.thread_id == thread_id).order_by(
        AgentMessage.created_at, AgentMessage.id,
    ))).all()
    return hash_payload([list(row) for row in rows])


async def _source(
    session: AsyncSession, thread: NetworkThread, message_id: str, *, lock: bool = True,
) -> tuple[AgentMessage, DurableTask]:
    origin = await session.get(AgentMessage, message_id, populate_existing=True)
    if (origin is None or origin.thread_id != thread.id or origin.task_id is None
            or origin.sender_agent_id != thread.initiator_agent_id
            or origin.recipient_agent_id != thread.recipient_agent_id
            or origin.message_type not in {"service_query", "review_request", "research_request",
                                          "clarification_request", "capability_query", "proposal"}):
        raise ControlConflict("select a current request in this conversation")
    chain = await task_service.task_chain(session, origin.task_id, lock=lock)
    task = chain[-1]
    if task.agent_id != thread.initiator_agent_id or task.matter_id != thread.matter_id:
        raise ControlConflict("request task differs from the conversation")
    if chain[0].mandate_id is None:
        # A direct chat: its open grant is the scope (see direct_chat.require_authority).
        from app.services import direct_chat

        try:
            grant = await direct_chat.require_authority(session, chain[0])
        except task_service.TaskStateError as exc:
            raise ControlConflict("the direct chat is no longer open") from exc
        if (grant is None or origin.mandate_id is not None or grant.thread_id != thread.id
                or grant.recipient_agent_id != thread.recipient_agent_id):
            raise ControlConflict("request is outside its named recipient permission")
        from app.services.professional_agent import screening_hold
        if await screening_hold(session, origin):
            raise ControlConflict("Client disclosure permission is no longer current.")
        return origin, task
    mandate = (await session.get(AgentMandate, chain[0].mandate_id, populate_existing=True)
               if chain[0].mandate_id else None)
    if (mandate is None or origin.mandate_id != mandate.id
            or thread.recipient_agent_id not in mandate.allowed_recipient_agent_ids.split(",")
            or origin.message_type not in mandate.allowed_message_types.split(",")):
        raise ControlConflict("request is outside its named recipient permission")
    from app.services.professional_agent import screening_hold
    if await screening_hold(session, origin):
        raise ControlConflict("Client disclosure permission is no longer current.")
    return origin, task


async def _authorised_thread(
    session: AsyncSession, thread_id: str, user_id: str, *, lock: bool = False,
) -> tuple[NetworkThread, AgentIdentity]:
    from app.services.review_service import ReviewAuthorityError

    thread = await session.get(NetworkThread, thread_id, populate_existing=True)
    agent = (await session.get(AgentIdentity, thread.recipient_agent_id, populate_existing=True)
             if thread else None)
    if (thread is None or agent is None or not await can_act_for_agent(
            session, user_id, agent, PERM_REVIEW, lock=lock)):
        raise ReviewAuthorityError("conversation is not accessible")
    from app.services.delegation_runtime import require_thread_reviewer

    try:
        await require_thread_reviewer(session, thread.id, agent.id, user_id, lock=lock)
    except task_service.TaskPermissionError as exc:
        raise ReviewAuthorityError("conversation is not accessible") from exc
    return thread, agent


async def context(
    session: AsyncSession, review_id: str, user_id: str, *, before: str | None = None,
) -> dict[str, Any]:
    from app.services import review_service

    # Advisory read: no row locks, no writes. A control decision re-checks under lock.
    review = await review_service._authorised_review(session, review_id, user_id, lock=False)
    await review_service._reviewer(session, review, user_id, lock=False)
    thread = await session.get(NetworkThread, review.thread_id)
    assert thread is not None
    return await _context(session, thread, user_id, before=before, review=review)


async def context_for_thread(
    session: AsyncSession, thread_id: str, user_id: str, *, before: str | None = None,
) -> dict[str, Any]:
    thread, _ = await _authorised_thread(session, thread_id, user_id, lock=False)
    return await _context(session, thread, user_id, before=before)


async def _context(
    session: AsyncSession, thread: NetworkThread, user_id: str, *, before: str | None,
    review: HumanReview | None = None,
) -> dict[str, Any]:
    current = await state(session, thread.id)
    latest = (await session.execute(select(AgentMessage).where(
        AgentMessage.thread_id == thread.id,
        AgentMessage.sender_agent_id == thread.initiator_agent_id,
        AgentMessage.message_type != "cancel",
    ).order_by(AgentMessage.created_at.desc(), AgentMessage.id.desc()).limit(1))
    ).scalar_one_or_none()
    can_reply = False
    if latest and latest.task_id:
        try:
            _, source = await _source(session, thread, latest.id, lock=False)
            await task_service.validate_task(session, source.id, lock=False, permissions=True)
            can_reply = True
        except (task_service.TaskStateError, task_service.TaskOwnershipError, ControlConflict):
            pass
    query = select(AgentMessage).where(AgentMessage.thread_id == thread.id)
    if before:
        anchor = await session.get(AgentMessage, before)
        if anchor is None or anchor.thread_id != thread.id:
            raise ControlConflict("conversation cursor does not belong to this thread")
        query = query.where(tuple_(AgentMessage.created_at, AgentMessage.id)
                            < tuple_(anchor.created_at, anchor.id))
    messages = list((await session.execute(query.order_by(
        AgentMessage.created_at.desc(), AgentMessage.id.desc(),
    ).limit(51))).scalars()) if can_reply else []
    older = len(messages) > 50
    messages = messages[:50]
    presented = []
    readable: dict[str, bool] = {}
    for message in reversed(messages):
        from app.services.professional_agent import _question_from, _request_body

        source_id = (message.id if message.sender_agent_id == thread.initiator_agent_id
                     else message.in_reply_to)
        if source_id and source_id not in readable:
            try:
                _, source = await _source(session, thread, source_id, lock=False)
                await task_service.validate_task(
                    session, source.id, lock=False, permissions=True)
                readable[source_id] = True
            except (task_service.TaskStateError, task_service.TaskOwnershipError, ControlConflict):
                readable[source_id] = False
        try:
            body = json.loads(message.payload)
        except (TypeError, json.JSONDecodeError):
            body = {}
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str):
            text = _question_from(message)
            facts = _request_body(message).get("facts")
            if isinstance(facts, dict) and facts:
                text += "\nShared user assertions:\n" + json.dumps(facts, ensure_ascii=False)
        if not source_id or not readable.get(source_id, False):
            text = "Access to this message is no longer available."
        author_name = None
        if message.provenance == "human_authored":
            author_name = await people.acting_person_name(session, await session.scalar(
                select(ThreadControlOperation.actor_user_id).where(
                    ThreadControlOperation.result_message_id == message.id)))
        presented.append({"id": message.id, "sender_agent_id": message.sender_agent_id,
                          "provenance": message.provenance,
                          "author_display_name": author_name,
                          "role": "client" if message.sender_agent_id == thread.initiator_agent_id
                          else "professional", "text": text})
    controller_name = await people.acting_person_name(
        session, current.controller_user_id if current else None)
    return {
        "subject": await subject(session, thread),
        "prepared_draft": await _prepared_draft(session, thread, latest) if can_reply else None,
        "shared_documents": await _shared_documents(session, thread) if can_reply else [],
        "review_id": review.id if review else None,
        "thread_id": thread.id,
        "recipient_agent_id": thread.recipient_agent_id,
        "mode": current.mode if current else "agent",
        "revision": current.revision if current else 0,
        "controller_display_name": controller_name,
        "controlled_by_you": bool(current and current.controller_user_id == user_id),
        "exchange_hash": await exchange_hash(session, thread.id),
        "originating_message_id": (
            latest.id if latest else review.originating_message_id if review else ""
        ),
        "can_reply": can_reply,
        "messages": presented,
        "approved_reply_scope": await disclosures.approved_reply_scope(session, latest)
        if can_reply
        else None,
        "before_message_id": messages[-1].id if older else None,
    }


def _summary(text: str, limit: int = 80) -> str | None:
    line = " ".join(text.split())
    if not line:
        return None
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


async def subject(session: AsyncSession, thread: NetworkThread) -> str | None:
    """What the conversation is about, in the enquirer's own words: the latest
    request's question. Only while that request is still readable under the
    person's current permission; otherwise None and the list says "Enquiry"."""
    latest = (await session.execute(select(AgentMessage).where(
        AgentMessage.thread_id == thread.id,
        AgentMessage.sender_agent_id == thread.initiator_agent_id,
        AgentMessage.message_type != "cancel",
    ).order_by(AgentMessage.created_at.desc(), AgentMessage.id.desc()).limit(1))
    ).scalar_one_or_none()
    if latest is None or latest.task_id is None:
        return None
    try:
        _, source = await _source(session, thread, latest.id, lock=False)
        await task_service.validate_task(session, source.id, lock=False, permissions=True)
    except (task_service.TaskStateError, task_service.TaskOwnershipError, ControlConflict):
        return None
    from app.services.professional_agent import _question_from

    return _summary(_question_from(latest))


async def _prepared_draft(
    session: AsyncSession, thread: NetworkThread, latest: AgentMessage | None,
) -> str | None:
    """The agent's prepared draft for the latest request, still unanswered, so a
    firm member who takes over can start their reply from it. Starting from it
    sends nothing: the reply is the member's own, checked when they send it."""
    if latest is None:
        return None
    answered = await session.scalar(select(AgentMessage.id).where(
        AgentMessage.thread_id == thread.id,
        AgentMessage.sender_agent_id == thread.recipient_agent_id,
        AgentMessage.in_reply_to == latest.id,
    ).limit(1))
    if answered is not None:
        return None
    review = (await session.execute(select(HumanReview).where(
        HumanReview.thread_id == thread.id,
        HumanReview.originating_message_id == latest.id,
        HumanReview.state.in_(("pending", "invalidated", "prepared_private")),
        HumanReview.sent_message_id.is_(None),
    ).order_by(HumanReview.created_at.desc(), HumanReview.id.desc()).limit(1))
    ).scalar_one_or_none()
    return review.draft_content if review is not None and review.draft_content else None


async def _shared_documents(
    session: AsyncSession, thread: NetworkThread,
) -> list[dict[str, Any]]:
    """Files or excerpts the person currently shares with this firm agent for
    this matter. Empty when nothing is shared, so no reader is offered."""
    if not thread.matter_id:
        return []
    from app.models.screening import SubstantiveConsent

    now = await task_service.database_time(session)
    rows = (await session.execute(select(SubstantiveConsent).where(
        SubstantiveConsent.matter_id == thread.matter_id,
        SubstantiveConsent.recipient_agent_id == thread.recipient_agent_id,
        SubstantiveConsent.revoked_at.is_(None),
        SubstantiveConsent.expires_at > now,
    ).order_by(SubstantiveConsent.created_at.desc()))).scalars()
    return [{"matter_id": row.matter_id, "purpose": row.purpose,
             "package_hash": row.package_hash, "package_revision": row.package_revision,
             "file_ids": list(row.file_ids), "excerpt_ids": list(row.excerpt_ids)}
            for row in rows if row.file_ids or row.excerpt_ids]


async def _admit(
    session: AsyncSession, thread: NetworkThread, user_id: str, request: ControlRequest,
    review: HumanReview | None = None,
) -> ThreadControlOperation:
    if (request.action not in ACTIONS or not 1 <= len(request.operation_id) <= 128
            or type(request.expected_revision) is not int or request.expected_revision < 0
            or len(request.exchange_hash) != 64 or len(request.text) > 12000
            or (request.action == "takeover" and request.text != "")
            or (request.action != "takeover" and not request.text.strip())):
        raise ControlConflict("invalid conversation control request")
    # A reply scope is validated before any row is created: substantive scopes need a
    # current cleared screening plus separate client consent (task 8.10). It is checked
    # again, against live state, when the operation commits.
    if request.action == "human_reply":
        await reply_scope.require_for(
            session, request.reply_scope, matter_id=thread.matter_id,
            recipient_agent_id=thread.recipient_agent_id, origin_id=request.originating_message_id)
    elif request.reply_scope is not None:
        raise ControlConflict("a reply scope applies only to replies")
    fields = {k: v for k, v in asdict(request).items() if k != "reply_scope" or v is not None}
    intent = hash_payload({"review_id": review.id if review else None,
                           "actor_user_id": user_id, **fields})
    existing = (await session.execute(select(ThreadControlOperation).where(
        ThreadControlOperation.thread_id == thread.id,
        ThreadControlOperation.client_operation_id == request.operation_id,
    ))).scalar_one_or_none()
    if existing:
        if existing.intent_hash != intent or existing.step_commit_id is None:
            raise ControlConflict("operation ID differs or needs reconciliation")
        return existing
    _, source = await _source(session, thread, request.originating_message_id)
    thread = (await session.execute(select(NetworkThread).where(
        NetworkThread.id == thread.id,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one()
    current = await state(session, thread.id)
    if request.expected_revision != (current.revision if current else 0):
        raise ControlConflict("conversation control changed; refresh before deciding")
    if request.exchange_hash != await exchange_hash(session, thread.id):
        raise ControlConflict("new conversation messages arrived; review them before deciding")
    mode = current.mode if current else "agent"
    if request.action == "takeover":
        if mode != "agent":
            raise ControlConflict("conversation is already under human control")
    elif mode != "human" or current is None or current.controller_user_id != user_id:
        raise ControlConflict("only the current human controller may reply or resume")
    task = await task_service.create(
        session, owner_user_id=source.owner_user_id, agent_id=source.agent_id,
        matter_id=source.matter_id, goal={
            "takeover": "Professional took over this conversation",
            "human_reply": "Professional replied to this conversation",
            "resume": "Professional returned this conversation to the agent",
        }[request.action],
        max_messages=0, max_hop_depth=0, max_tokens=0, max_cost_usd_nanos=0,
    )
    operation = ThreadControlOperation(
        thread_id=thread.id, review_id=review.id if review else None,
        actor_user_id=user_id, task_id=task.id,
        originating_message_id=request.originating_message_id,
        client_operation_id=request.operation_id, action=request.action,
        expected_revision=request.expected_revision, exchange_hash=request.exchange_hash,
        input_text=request.text, reply_scope=request.reply_scope, intent_hash=intent,
    )
    session.add(operation)
    await session.flush()
    return operation


async def decide(
    session: AsyncSession, review_id: str | None, user_id: str, request: ControlRequest,
    *, thread_id: str | None = None,
) -> dict[str, Any]:
    from app.services import review_service

    try:
        review = None
        if review_id is not None:
            review = await review_service._authorised_review(session, review_id, user_id)
            await review_service._reviewer(session, review, user_id)
            thread_id = review.thread_id
        if thread_id is None:
            raise ControlConflict("conversation is required")
        thread, _ = await _authorised_thread(session, thread_id, user_id, lock=True)
        operation = await _admit(session, thread, user_id, request, review)
        operation_id, task_id = operation.id, operation.task_id
        if operation.step_commit_id:
            step = await session.get(ApplicationStepCommit, operation.step_commit_id)
            assert step is not None and step.state_revision is not None
            lease_token, revision = step.fencing_token, step.state_revision - 1
        else:
            lease = await stage_lease(session, task_id, permissions=False)
            lease_token, revision = lease.fencing_token, lease.state_revision
        result_hash = hash_payload({"operation": operation_id, "intent": operation.intent_hash})

        async def authorize() -> AuthorityProof:
            return await _authorize(session, operation_id, result_hash)

        async def apply() -> dict[str, Any]:
            return await _apply(session, operation_id, result_hash)

        committed = await commit_step(session, StepRequest(
            task_id=task_id, step_id="human.control:" + operation_id,
            fencing_token=lease_token, expected_state_revision=revision,
            input_hash=operation.intent_hash, next_state="succeeded", result_hash=result_hash,
            review_id=review_id, review_actor_user_id=user_id, review_state=operation.action,
            control_operation_id=operation.id if review_id is None else None,
        ), authorize=authorize, apply=apply)
        if review_id is not None:
            await task_projection.recover_review(session, review_id)
        else:
            await task_projection.recover_control(session, operation_id)
        assert committed.snapshot is not None
        return committed.snapshot
    except (StaleLeaseError, BudgetExhaustedError) as exc:
        await session.rollback()
        raise ControlConflict("conversation control changed; refresh before deciding") from exc
    except message_budget.MessageBudgetUnavailable as exc:
        await message_budget.latch_failure(session, exc)
        raise
    except BaseException:
        await session.rollback()
        raise


async def _authorize(session: AsyncSession, operation_id: str, result_hash: str) -> AuthorityProof:
    from app.services import professional_agent, professional_service, release_gate, review_service

    operation = await session.get(ThreadControlOperation, operation_id, populate_existing=True)
    assert operation is not None
    review = (await session.get(HumanReview, operation.review_id, populate_existing=True)
              if operation.review_id else None)
    thread, agent = await _authorised_thread(
        session, operation.thread_id, operation.actor_user_id, lock=True,
    )
    if operation.review_id is not None:
        if review is None or review.thread_id != thread.id:
            raise ControlConflict("review no longer belongs to this conversation")
        await review_service._reviewer(session, review, operation.actor_user_id)
    origin, source = await _source(session, thread, operation.originating_message_id)
    task = await task_service.load_task(session, operation.task_id, lock=True)
    if (task.owner_user_id != source.owner_user_id or task.agent_id != source.agent_id
            or task.matter_id != source.matter_id or task.parent_task_id is not None
            or task.mandate_id is not None or task.max_messages != 0 or task.max_hop_depth != 0
            or task.max_tokens != 0 or task.max_cost_usd_nanos != 0
            or agent.id != thread.recipient_agent_id):
        raise ControlConflict("control operation cannot enlarge the source task's authority")
    current = await state(session, thread.id)
    if (operation.expected_revision != (current.revision if current else 0)
            or operation.exchange_hash != await exchange_hash(session, thread.id)):
        raise ControlConflict("conversation changed before the operation committed")
    mode = current.mode if current else "agent"
    configuration: dict[str, Any] | None = None
    if operation.action == "takeover":
        if mode != "agent":
            raise ControlConflict("conversation is already under human control")
    else:
        if (mode != "human" or current is None
                or current.controller_user_id != operation.actor_user_id):
            raise ControlConflict("human control was replaced")
        await task_service.validate_task(session, source.id, lock=True, permissions=True)
        act_status = await professional_service.agent_may_act_now(session, agent.id, lock=True)
        if not act_status.allowed or act_status.config is None:
            raise ControlConflict(act_status.reason or "professional configuration is unavailable")
        config = act_status.config
        matter = await session.get(Inquiry, source.matter_id) if source.matter_id else None
        jurisdiction = matter.jurisdiction if matter else None
        category = matter.topic if matter else None
        # Lock/check the current configuration and verification, independently
        # of any old machine draft. This action does not approve that draft.
        context = await professional_agent.preparation_hash(
            session, origin, config, jurisdiction, category,
        )
        prepared = professional_agent.PreparedReply(
            config.id, professional_service.compute_content_hash(config), context,
            operation.input_text, None,
            await professional_agent.evaluate_current(
                session, config, origin, operation.input_text, jurisdiction, category, lock=False,
            ),
        )
        await professional_agent.validate_prepared(
            session, origin, prepared, jurisdiction, category, allow_human_control=True,
        )
        configuration = {"id": config.id, "content_hash": prepared.configuration_hash,
                         "request_context_hash": context,
                         "jurisdiction": jurisdiction, "category": category}
        if release_gate.resolve_mode(config, origin.message_type) == release_gate.PROHIBITED:
            raise ControlConflict("published policy prohibits this action")
        if operation.action == "human_reply":
            await reply_scope.require_for(
                session, operation.reply_scope, matter_id=thread.matter_id,
                recipient_agent_id=agent.id, origin_id=origin.id)
            # The firm member's own words: the AI promise and fee backstops do
            # not apply, only the structural checks do.
            failures = release_gate.human_output_failures(release_gate.ReleaseContext(
                request_type=origin.message_type, jurisdiction=jurisdiction, practice_area=category,
                request_text=professional_agent._request_text(origin),
                draft_text=operation.input_text,
                cited_ids=release_gate.extract_cited_ids(operation.input_text),
                available_ids=professional_agent._available_ids(config),
            ))
            if failures:
                raise ReplyChecksFailed(failures)
    membership = (await session.execute(select(Membership).where(
        Membership.organisation_id == agent.owner_org_id,
        Membership.user_id == operation.actor_user_id,
    ))).scalar_one_or_none() if agent.owner_org_id else None
    return AuthorityProof(
        "human_thread_control", "allow", ("explicit_professional_control", operation.action),
        {"schema": "human-thread-control-authority-v1", "task_id": task.id,
         "owner_user_id": task.owner_user_id, "actor_agent_id": agent.id,
         "actor_user_id": operation.actor_user_id, "review_id": operation.review_id,
         "review_state": operation.action, "operation_id": operation.id,
         "thread_id": thread.id, "source_task_id": source.id,
         "originating_message_id": origin.id, "context_hash": operation.intent_hash,
         "result_hash": result_hash, "control_revision": operation.expected_revision,
         "exchange_hash": operation.exchange_hash,
         "source_state_revision": source.state_revision,
         "configuration": configuration,
         "membership_id": membership.id if membership else None,
         "membership_permissions_hash": hash_payload(membership.permissions)
         if membership else None,
         "text_hash": hashlib.sha256(operation.input_text.encode()).hexdigest(),
         "reply_scope": operation.reply_scope,
         "permitted_effects": [operation.action],
         "state_revision": task.state_revision, "fencing_token": task.lease_fencing_token,
         "checked_at": (await task_service.database_time(session)).isoformat()},
    )


async def _apply(session: AsyncSession, operation_id: str, result_hash: str) -> dict[str, Any]:
    from app.services import inbox, inquiry_service

    operation = await session.get(ThreadControlOperation, operation_id)
    assert operation is not None
    review = await session.get(HumanReview, operation.review_id) if operation.review_id else None
    thread = await session.get(NetworkThread, operation.thread_id)
    assert thread is not None
    current = await state(session, operation.thread_id)
    if current is None:
        current = ProfessionalThreadControl(
            thread_id=operation.thread_id, review_id=operation.review_id,
            controller_user_id=operation.actor_user_id, mode="human", revision=0,
        )
        session.add(current)
    if operation.action == "takeover":
        current.mode, current.controller_user_id = "human", operation.actor_user_id
        current.review_id = operation.review_id
        if review is not None and review.state == "pending":
            review.state, review.decided_by_user_id = "invalidated", operation.actor_user_id
    elif operation.action == "human_reply":
        message, _ = await inbox.stage_message(
            session, authenticated_agent_id=thread.recipient_agent_id,
            msg=inbox.OutboundMessage(
                thread_id=operation.thread_id, client_message_id="human_" + operation.id,
                recipient_agent_id=thread.initiator_agent_id, message_type="result",
                purpose="human-authored response",
                payload=json.dumps({"text": operation.input_text}),
                in_reply_to=operation.originating_message_id,
                human_control_operation_id=operation.id,
            ))
        message.provenance = "human_authored"
        message.reply_scope = operation.reply_scope
        operation.result_message_id = message.id
    else:
        current.mode = "agent"
        current.handoff_summary = operation.input_text
        current.summary_hash = hashlib.sha256(operation.input_text.encode()).hexdigest()
        current.handoff_exchange_hash = operation.exchange_hash
    current.revision = operation.expected_revision + 1
    operation.step_commit_id = step_commit_id(operation.task_id, "human.control:" + operation.id)
    task = await session.get(DurableTask, operation.task_id)
    assert task is not None
    if task.matter_id is not None:
        await inquiry_service.add_turn(session, inquiry_id=task.matter_id,
            owner_user_id=task.owner_user_id, role="event",
            kind="reply" if operation.action == "human_reply" else "human_control",
            data={"outcome": operation.action, "provenance": "human_authored",
                  "recipient_agent_id": thread.recipient_agent_id,
                  "reply_message_id": operation.result_message_id,
                  "reply_scope": operation.reply_scope,
                  "human_author_user_id": operation.actor_user_id}, commit=False)
    return {"schema": "human-thread-control-commit-v1", "result_hash": result_hash,
            "operation_id": operation.id, "review_id": operation.review_id,
            "thread_id": operation.thread_id,
            "action": operation.action, "control_revision": current.revision,
            "sent_message_id": operation.result_message_id}


async def authorise_outbound(
    session: AsyncSession, *, thread_id: str, agent_id: str, payload: str,
    operation_id: str | None,
) -> None:
    current = await state(session, thread_id)
    if current is None or current.mode != "human":
        if operation_id is not None:
            raise ControlConflict("human reply has no active conversation controller")
        return
    operation = await session.get(ThreadControlOperation, operation_id) if operation_id else None
    if (operation is None or operation.thread_id != thread_id or operation.action != "human_reply"
            or operation.actor_user_id != current.controller_user_id
            or operation.expected_revision != current.revision
            or payload != json.dumps({"text": operation.input_text})):
        raise HumanControlActive("automated replies are held during professional control")
    thread = await session.get(NetworkThread, operation.thread_id)
    commit_id = step_commit_id(operation.task_id, "human.control:" + operation.id)
    step = await session.get(ApplicationStepCommit, commit_id)
    decision = (await session.execute(select(AuthorityDecision).where(
        AuthorityDecision.step_commit_id == commit_id,
    ))).scalar_one_or_none()
    if (thread is None or thread.recipient_agent_id != agent_id or step is None
            or decision is None or decision.actor_agent_id != agent_id
            or decision.action_type != "human_thread_control" or decision.decision != "allow"):
        raise HumanControlActive("human reply has no guarded authorisation receipt")


def receipt_valid(
    step: ApplicationStepCommit, decision: AuthorityDecision, snapshot: dict[str, Any],
    authority: Any, operation: ThreadControlOperation | None, review: HumanReview | None,
    thread: NetworkThread | None = None,
) -> bool:
    actor = review.reviewer_agent_id if review else thread.recipient_agent_id if thread else None
    conversation = review.thread_id if review else thread.id if thread else None
    return (
        operation is not None and actor is not None and isinstance(authority, dict)
        and ((review is not None and operation.review_id == review.id)
             or (review is None and operation.review_id is None))
        and step.step_id == "human.control:" + operation.id and step.task_id == operation.task_id
        and step.review_id == operation.review_id
        and operation.step_commit_id == step.id
        and decision.action_type == "human_thread_control" and decision.decision == "allow"
        and decision.actor_agent_id == actor
        and authority.get("actor_user_id") == operation.actor_user_id
        and authority.get("operation_id") == operation.id
        and authority.get("schema") == "human-thread-control-authority-v1"
        and authority.get("task_id") == operation.task_id
        and authority.get("review_id") == operation.review_id
        and authority.get("review_state") == operation.action
        and authority.get("thread_id") == operation.thread_id == conversation
        and authority.get("actor_agent_id") == actor
        and authority.get("originating_message_id") == operation.originating_message_id
        and authority.get("context_hash") == operation.intent_hash == step.input_hash
        and authority.get("result_hash") == step.result_hash == hash_payload({
            "operation": operation.id, "intent": operation.intent_hash})
        and authority.get("control_revision") == operation.expected_revision
        and authority.get("exchange_hash") == operation.exchange_hash
        and authority.get("text_hash") == hashlib.sha256(operation.input_text.encode()).hexdigest()
        and authority.get("reply_scope") == operation.reply_scope
        and authority.get("permitted_effects") == [operation.action]
        and snapshot == {"schema": "human-thread-control-commit-v1",
                         "result_hash": step.result_hash,
                         "operation_id": operation.id, "review_id": operation.review_id,
                         "thread_id": operation.thread_id, "action": operation.action,
                         "control_revision": operation.expected_revision + 1,
                         "sent_message_id": operation.result_message_id}
    )
