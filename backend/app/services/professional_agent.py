"""Professional-agent operation (R09, R16, R23).

A firm/lawyer agent handles a request by consulting its PUBLISHED configuration
(never a draft) and an APPLICATION-CODE release gate (never the model, never a
planner label, never the message type alone). The gate decides the path:

  release_automatic -> generate a scoped reply, attributed 'automated_under_policy'
  route_to_review   -> draft internally but do not send; open an exact review gate
  decline           -> prohibited action; refuse and explain the permitted step

An automatic (no-human-review) release happens only when every gate check passes:
the activation flag is on, scope matches (jurisdiction + practice area + listed
automatic action), no escalation trigger fires against the request or the draft,
and the generated output validates (non-empty substantive text, cited IDs resolve, no
promise of representation / guaranteed outcome / invented fee). Otherwise the work
goes to human review. Prohibited always wins. See app/services/release_gate.py.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.llm.base import ChatMessage, ModelProvider, ModelRole
from app.models.identity import AgentIdentity
from app.models.network import AgentMessage, HumanReview, NetworkThread
from app.models.professional import AgentConfiguration
from app.services import inbox as inbox_svc
from app.services import professional_service as prof_svc
from app.services import release_gate as gate


class NoPublishedConfigError(RuntimeError):
    """The professional agent has no published configuration to act under."""


@dataclass(frozen=True)
class ProfessionalReply:
    message_id: str | None          # set when a reply was sent (automatic)
    review_id: str | None           # set when a review gate was opened
    outcome: str                    # answered | review_opened | declined
    provenance: str | None          # automated_under_policy when answered


_SYSTEM = (
    "You are a law firm's AI intake assistant. Identify yourself as AI acting for "
    "the firm. Answer ONLY from the approved services and FAQs provided. Do not "
    "promise representation, quote unapproved fees, guarantee outcomes, or give "
    "substantive legal advice beyond the approved scope. If the question needs "
    "professional judgment, say the lawyer needs to answer. When you rely on an "
    "approved service or FAQ, cite it as [[src:ID]] using only the provided IDs."
)


def _available_ids(config: AgentConfiguration) -> frozenset[str]:
    """IDs the agent was actually given: approved FAQ ids. Any citation outside
    this set is treated as unresolved by the gate (routes to review)."""
    ids: set[str] = set()
    try:
        faqs = json.loads(config.approved_faqs or "[]")
    except (json.JSONDecodeError, TypeError):
        faqs = []
    if isinstance(faqs, list):
        for i, item in enumerate(faqs):
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                ids.add(item["id"])
            else:
                ids.add(f"faq_{i}")
    return frozenset(ids)


def _request_body(inbound: AgentMessage) -> dict[str, Any]:
    """The structured request body. The inbox wraps the sender's payload as
    {"question": <raw>, "facts": {...}}; the raw question may itself be a JSON
    object carrying a structured intake ({"question", "category", ...}). Unwrap
    one level so structured intake survives transport."""
    try:
        body = json.loads(inbound.payload or "{}")
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(body, dict):
        return {}
    inner = body.get("question")
    if isinstance(inner, str):
        try:
            nested = json.loads(inner)
        except (json.JSONDecodeError, TypeError):
            nested = None
        if isinstance(nested, dict):
            merged = {k: v for k, v in body.items() if k != "question"}
            merged.update(nested)
            # Only the outer facts block was resolved by the inbox under consent.
            merged["facts"] = body.get("facts", {})
            return merged
    return body


async def handle_request(
    session: AsyncSession,
    provider: ModelProvider,
    *,
    inbound: AgentMessage,
    jurisdiction: str | None,
    category: str | None = None,
) -> ProfessionalReply:
    """Handle one inbound request under the recipient's PUBLISHED configuration.

    Does NOT commit: the caller (the durable worker) commits the outputs together
    with its fenced job completion. Everything produced is bound to `inbound`: an
    automatic reply is sent in_reply_to it, in the same thread; a review gate
    records the exact thread, originating message, its payload hash and the
    configuration version.
    """
    recipient = await session.get(AgentIdentity, inbound.recipient_agent_id)
    if recipient is None or recipient.agent_type not in ("lawyer", "firm"):
        raise NoPublishedConfigError("recipient is not a professional agent")
    config = await prof_svc.published_config_for_agent(session, recipient.id)
    if config is None:
        raise NoPublishedConfigError("no published configuration")
    if not await prof_svc.is_verified(session, config.profile_id):
        raise NoPublishedConfigError("profile verification is not current")
    thread = await session.get(NetworkThread, inbound.thread_id)
    if thread is None or thread.recipient_agent_id != recipient.id:
        raise NoPublishedConfigError("thread does not belong to this agent")

    question = _question_from(inbound)
    body = _request_body(inbound)
    facts = body.get("facts")
    facts = facts if isinstance(facts, dict) else {}
    request_text = question
    if facts:
        request_text += "\n\nShared facts (user assertions, not legal authority):\n" + json.dumps(
            facts, sort_keys=True
        )
    settings = get_settings()

    # A prohibited action is refused up front, before any draft is generated.
    mode = gate.resolve_mode(config, inbound.message_type)
    if mode == gate.PROHIBITED:
        return ProfessionalReply(None, None, "declined", None)

    # Generate the candidate draft (buffered; never streamed as advice).
    draft = await _generate_scoped_reply(provider, config, request_text)

    # The practice area/category used for scoping is the SERVER-resolved value
    # (from the matter), never a client-supplied body hint. When no server
    # category was resolved the gate fails closed on a category-scoped config.
    practice_area = category if (category and category.strip()) else None
    ctx = gate.ReleaseContext(
        request_type=inbound.message_type,
        jurisdiction=jurisdiction,
        practice_area=practice_area,
        request_text=request_text,
        draft_text=draft,
        cited_ids=gate.extract_cited_ids(draft),
        available_ids=_available_ids(config),
    )
    decision = gate.evaluate(
        config, ctx,
        autonomous_release_enabled=settings.autonomous_release_enabled,
    )

    if decision.decision == gate.DECLINE:
        return ProfessionalReply(None, None, "declined", None)

    if decision.decision == gate.RELEASE_AUTOMATIC:
        msg, _ = await inbox_svc.stage_message(
            session, authenticated_agent_id=recipient.id,
            msg=inbox_svc.OutboundMessage(
                thread_id=thread.id, client_message_id=f"reply_{inbound.id}",
                recipient_agent_id=thread.initiator_agent_id,
                message_type="result", purpose="service information",
                payload=json.dumps({"text": draft}), in_reply_to=inbound.id,
            ),
        )
        msg.provenance = "automated_under_policy"
        await session.flush()
        return ProfessionalReply(msg.id, None, "answered", "automated_under_policy")

    # route_to_review: open an exact-content review gate bound to this request.
    review = HumanReview(
        task_id=inbound.task_id, reviewer_agent_id=recipient.id,
        thread_id=thread.id, originating_message_id=inbound.id,
        originating_payload_hash=inbound.payload_hash, configuration_id=config.id,
        content_hash=hashlib.sha256(draft.encode()).hexdigest(),
        draft_content=draft, recipient_agent_id=thread.initiator_agent_id,
        state="pending",
    )
    session.add(review)
    await session.flush()
    return ProfessionalReply(None, review.id, "review_opened", None)


def _question_from(inbound: AgentMessage) -> str:
    body = _request_body(inbound)
    q = body.get("question")
    if isinstance(q, str) and q.strip():
        return q
    return inbound.purpose or ""


async def _generate_scoped_reply(
    provider: ModelProvider, config: AgentConfiguration, question: str
) -> str:
    context = (
        f"Approved services: {config.approved_services}\n"
        f"Approved FAQs (JSON): {config.approved_faqs}\n"
        f"Allowed jurisdictions: {config.allowed_jurisdictions}\n"
        f"Availability: {config.availability_message}"
    )
    result = await provider.complete(
        [
            ChatMessage(role="system", content=_SYSTEM),
            ChatMessage(
                role="user",
                content=f"Firm configuration:\n{context}\n\nIncoming question:\n{question}",
            ),
        ],
        role=ModelRole.PRIMARY,
    )
    return result.text
