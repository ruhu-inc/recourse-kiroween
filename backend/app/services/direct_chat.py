"""Direct client-to-professional chat under an immutable entry grant (R26, Property 12).

A Direct-chat grant is disclosure authority for one bound workflow, never
substantive consent:
- Entry preview shows and hashes the exact Matter, Recipient, purpose,
  permitted fields, confirmed fact keys/values, selected files and excerpts,
  workflow version, and expiry.
- One confirmation creates an immutable ``DirectChatGrant`` bound to those
  exact values. Later message text cannot widen the grant or add a field, file,
  recipient, purpose, or action.
- Inside the unchanged bound workflow, messages do not require a fresh entry
  confirmation, but EVERY protected step revalidates both ``entry_grant_state``
  (not revoked, not expired by DB time) and the ``screening-and-consultation``
  Gate.
- Confidential direct-entry text, facts, and files stay under the client
  principal (``DirectChatHeldMessage``) until the Gate opens.
- Revoking or letting the grant expire stops pending protected work (cancelling
  held messages and the bound durable task) and requires a fresh confirmation
  for a new workflow without touching Screening or Substantive consent.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.direct_chat import (
    DirectChatGrant,
    DirectChatHeldMessage,
    DirectChatPreview,
)
from app.models.durable import DurableTask
from app.models.identity import AgentIdentity, User
from app.models.inquiry import Fact
from app.models.network import AgentInboxReceipt, AgentMessage, NetworkThread
from app.models.professional import AgentConfiguration, LawyerProfile, Verification
from app.services import disclosures, inquiry_service, screening, task_service
from app.services.durable_step import hash_payload
from app.services.inbox import PERSONAL_REQUEST_TYPES
from app.workers import processor

PERMITTED_FIELD_CLASSES = frozenset({"free_text", "facts", "files", "excerpts"})
# Purposes are codes shared with the clearance and consent (the Gate compares
# them exactly); the chat's goal reads in words.
PURPOSE_GOALS = {
    "consultation_request": "Asking about a consultation",
    "document_review": "Reviewing documents",
    "representation_request": "Asking them to act for the client",
}
_MIN_LEAK_LEN = 3
DEFAULT_GRANT_LIFETIME_HOURS = 48


class DirectChatOwnershipError(RuntimeError):
    """Caller does not own this matter, preview, or direct-chat grant (404)."""


class DirectChatPreviewError(RuntimeError):
    """Invalid preview parameters or unverified/unpublished recipient (409)."""


class StaleDirectChatPreviewError(RuntimeError):
    """The preview drifted or is no longer open (409 stale_preview)."""


class DirectChatAuthorityError(RuntimeError):
    """Grant revoked, expired, widened, or Gate closed for protected access (403)."""


class DirectChatConflictError(RuntimeError):
    """Duplicate client_message_id reused with different payload (409)."""


@dataclass(frozen=True)
class EntryGrantState:
    grant_id: str
    status: Literal["active", "revoked", "expired", "missing"]
    revision: int | None = None
    expires_at: datetime | None = None
    reason: str | None = None


@dataclass(frozen=True)
class DirectMessageOutcome:
    state: Literal["accepted", "held"]
    grant_id: str
    thread_id: str
    client_message_id: str
    message_id: str | None = None
    job_id: str | None = None
    held_message_id: str | None = None
    duplicate: bool = False


def _normalise_list(values: list[str] | tuple[str, ...]) -> list[str]:
    return sorted({v.strip() for v in values if v and v.strip()})


async def _verified_published_recipient(
    session: AsyncSession, recipient_agent_id: str,
) -> AgentIdentity:
    agent = await session.get(AgentIdentity, recipient_agent_id, populate_existing=True)
    if agent is None or agent.status != "active" or agent.agent_type not in ("lawyer", "firm"):
        raise DirectChatPreviewError("recipient is not an active professional agent")
    profile = (await session.execute(
        select(LawyerProfile).where(
            LawyerProfile.agent_id == agent.id,
            LawyerProfile.publication_state == "published",
        )
    )).scalar_one_or_none()
    if profile is None:
        raise DirectChatPreviewError("recipient profile is not published")
    verified = (await session.execute(
        select(Verification.id).where(
            Verification.profile_id == profile.id, Verification.state == "verified",
        ).limit(1)
    )).scalar_one_or_none()
    if verified is None:
        raise DirectChatPreviewError("recipient is not verified")
    published_cfg = (await session.execute(
        select(AgentConfiguration.id).where(
            AgentConfiguration.profile_id == profile.id,
            AgentConfiguration.status == "published",
        ).limit(1)
    )).scalar_one_or_none()
    if published_cfg is None:
        raise DirectChatPreviewError("recipient has no published configuration")
    return agent


async def _confirmed_facts_map(session: AsyncSession, matter_id: str) -> dict[str, str]:
    rows = (await session.execute(
        select(Fact).where(
            Fact.inquiry_id == matter_id,
            Fact.confirmation_state == inquiry_service.CONFIRMED,
        ).order_by(Fact.created_at, Fact.version)
    )).scalars().all()
    return {f.key: f.value for f in rows}


def _canonical_package(
    *,
    matter_id: str,
    recipient_agent_id: str,
    purpose: str,
    permitted_fields: list[str],
    permitted_fact_keys: list[str],
    confirmed_facts: dict[str, str],
    selected_file_ids: list[str],
    selected_excerpt_ids: list[str],
    workflow_version: str,
    expires_at: datetime,
    jurisdiction: str,
) -> tuple[dict[str, Any], str]:
    shared_facts = {k: confirmed_facts[k] for k in permitted_fact_keys if k in confirmed_facts}
    package = {
        "matter_id": matter_id,
        "recipient_agent_id": recipient_agent_id,
        "purpose": purpose,
        "permitted_fields": permitted_fields,
        "permitted_fact_keys": permitted_fact_keys,
        "shared_facts": shared_facts,
        "selected_file_ids": selected_file_ids,
        "selected_excerpt_ids": selected_excerpt_ids,
        "workflow_version": workflow_version,
        "expires_at": expires_at.astimezone(UTC).isoformat(),
        "jurisdiction": jurisdiction,
    }
    return package, hash_payload(package)


async def preview_direct_chat(
    session: AsyncSession,
    *,
    owner_user_id: str,
    matter_id: str,
    recipient_agent_id: str,
    purpose: str,
    permitted_fields: list[str] | tuple[str, ...] = ("free_text",),
    permitted_fact_keys: list[str] | tuple[str, ...] = (),
    selected_file_ids: list[str] | tuple[str, ...] = (),
    selected_excerpt_ids: list[str] | tuple[str, ...] = (),
    workflow_version: str = "direct-chat-v1",
    expires_at: datetime | None = None,
) -> DirectChatPreview:
    """Build and persist an exact entry preview for a direct chat (R26.1)."""
    try:
        matter = await inquiry_service._load_owned(session, matter_id, owner_user_id)
    except inquiry_service.OwnershipError as exc:
        raise DirectChatOwnershipError("matter not accessible") from exc

    jurisdiction = (matter.jurisdiction or "").strip()
    if not jurisdiction:
        raise DirectChatPreviewError("matter jurisdiction must be confirmed before direct chat")

    purpose_clean = purpose.strip()
    if not purpose_clean:
        raise DirectChatPreviewError("purpose is required")
    wf_version = workflow_version.strip()
    if not wf_version:
        raise DirectChatPreviewError("workflow_version is required")

    fields = _normalise_list(permitted_fields)
    if not fields or not set(fields) <= PERMITTED_FIELD_CLASSES:
        raise DirectChatPreviewError("invalid permitted_fields")
    fact_keys = _normalise_list(permitted_fact_keys)
    file_ids = _normalise_list(selected_file_ids)
    excerpt_ids = _normalise_list(selected_excerpt_ids)

    if fact_keys and "facts" not in fields:
        raise DirectChatPreviewError("permitted_fact_keys requires 'facts' in permitted_fields")
    if file_ids and "files" not in fields:
        raise DirectChatPreviewError("selected_file_ids requires 'files' in permitted_fields")
    if excerpt_ids and "excerpts" not in fields:
        raise DirectChatPreviewError("selected_excerpt_ids requires 'excerpts' in permitted_fields")

    await _verified_published_recipient(session, recipient_agent_id)
    now = await task_service.database_time(session)
    exp = expires_at or (now + timedelta(hours=DEFAULT_GRANT_LIFETIME_HOURS))
    if exp.tzinfo is None or exp <= now:
        raise DirectChatPreviewError("expires_at must be a future timezone-aware timestamp")

    confirmed = await _confirmed_facts_map(session, matter.id)
    missing_keys = [k for k in fact_keys if k not in confirmed]
    if missing_keys:
        raise DirectChatPreviewError(
            f"unconfirmed or unknown fact keys cannot be included: {missing_keys}"
        )

    package, digest = _canonical_package(
        matter_id=matter.id,
        recipient_agent_id=recipient_agent_id,
        purpose=purpose_clean,
        permitted_fields=fields,
        permitted_fact_keys=fact_keys,
        confirmed_facts=confirmed,
        selected_file_ids=file_ids,
        selected_excerpt_ids=excerpt_ids,
        workflow_version=wf_version,
        expires_at=exp,
        jurisdiction=jurisdiction,
    )
    preview = DirectChatPreview(
        owner_user_id=owner_user_id,
        matter_id=matter.id,
        recipient_agent_id=recipient_agent_id,
        purpose=purpose_clean,
        permitted_fields=json.dumps(fields),
        permitted_fact_keys=json.dumps(fact_keys),
        selected_file_ids=json.dumps(file_ids),
        selected_excerpt_ids=json.dumps(excerpt_ids),
        workflow_version=wf_version,
        expires_at=exp,
        jurisdiction=jurisdiction,
        package_snapshot=json.dumps(package, sort_keys=True),
        preview_hash=digest,
        state="open",
    )
    session.add(preview)
    await session.commit()
    return preview


async def _ensure_personal_agent(session: AsyncSession, owner_user_id: str) -> AgentIdentity:
    await session.execute(select(User.id).where(User.id == owner_user_id).with_for_update())
    await session.execute(
        pg_insert(AgentIdentity)
        .values(
            agent_type="personal",
            owner_user_id=owner_user_id,
            display_name="Personal agent",
        )
        .on_conflict_do_nothing(
            index_elements=[AgentIdentity.owner_user_id],
            index_where=text("agent_type = 'personal' AND owner_user_id IS NOT NULL"),
        )
    )
    return (await session.execute(
        select(AgentIdentity).where(
            AgentIdentity.owner_user_id == owner_user_id,
            AgentIdentity.agent_type == "personal",
        )
    )).scalar_one()


async def confirm_direct_chat(
    session: AsyncSession,
    *,
    owner_user_id: str,
    preview_id: str,
    expected_hash: str,
    max_messages: int = 20,
) -> DirectChatGrant:
    """Confirm one entry preview and create an immutable DirectChatGrant (R26.2)."""
    preview = await session.get(DirectChatPreview, preview_id, populate_existing=True)
    if preview is None or preview.owner_user_id != owner_user_id:
        raise DirectChatOwnershipError("direct chat preview not accessible")

    # Lock matter first (canonical lock order), then lock preview.
    try:
        matter = await inquiry_service._load_owned(
            session, preview.matter_id, owner_user_id, lock=True,
        )
    except inquiry_service.OwnershipError as exc:
        raise DirectChatOwnershipError("matter not accessible") from exc

    preview = (await session.execute(
        select(DirectChatPreview)
        .where(DirectChatPreview.id == preview_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one()
    if preview.state != "open":
        await session.rollback()
        raise StaleDirectChatPreviewError("preview is no longer open; request a fresh preview")

    now = await task_service.database_time(session)
    if preview.expires_at <= now:
        preview.state = "stale"
        await session.commit()
        raise StaleDirectChatPreviewError("preview has expired; request a fresh preview")

    try:
        await _verified_published_recipient(session, preview.recipient_agent_id)
    except DirectChatPreviewError as exc:
        preview.state = "stale"
        await session.commit()
        raise StaleDirectChatPreviewError(str(exc)) from exc

    fields = json.loads(preview.permitted_fields)
    fact_keys = json.loads(preview.permitted_fact_keys)
    file_ids = json.loads(preview.selected_file_ids)
    excerpt_ids = json.loads(preview.selected_excerpt_ids)
    confirmed = await _confirmed_facts_map(session, matter.id)
    jurisdiction = (matter.jurisdiction or "").strip()

    _, live_hash = _canonical_package(
        matter_id=matter.id,
        recipient_agent_id=preview.recipient_agent_id,
        purpose=preview.purpose,
        permitted_fields=fields,
        permitted_fact_keys=fact_keys,
        confirmed_facts=confirmed,
        selected_file_ids=file_ids,
        selected_excerpt_ids=excerpt_ids,
        workflow_version=preview.workflow_version,
        expires_at=preview.expires_at,
        jurisdiction=jurisdiction,
    )
    if live_hash != preview.preview_hash or expected_hash != preview.preview_hash:
        preview.state = "stale"
        await session.commit()
        raise StaleDirectChatPreviewError(
            "matter facts or scope changed since preview; confirm a new preview"
        )

    personal = await _ensure_personal_agent(session, owner_user_id)
    thread = NetworkThread(
        initiator_agent_id=personal.id,
        recipient_agent_id=preview.recipient_agent_id,
        matter_id=matter.id,
        purpose=preview.purpose,
    )
    session.add(thread)
    await session.flush()

    task = await task_service.create(
        session,
        owner_user_id=owner_user_id,
        agent_id=personal.id,
        matter_id=matter.id,
        goal=PURPOSE_GOALS.get(preview.purpose, preview.purpose),
        max_messages=max_messages,
        max_hop_depth=0,
        expires_at=preview.expires_at,
    )

    grant = DirectChatGrant(
        owner_user_id=owner_user_id,
        initiator_agent_id=personal.id,
        matter_id=matter.id,
        recipient_agent_id=preview.recipient_agent_id,
        thread_id=thread.id,
        preview_id=preview.id,
        task_id=task.id,
        purpose=preview.purpose,
        permitted_fields=preview.permitted_fields,
        permitted_fact_keys=preview.permitted_fact_keys,
        selected_file_ids=preview.selected_file_ids,
        selected_excerpt_ids=preview.selected_excerpt_ids,
        workflow_version=preview.workflow_version,
        expires_at=preview.expires_at,
        grant_hash=live_hash,
        revision=1,
        state="active",
        max_messages=max_messages,
        messages_used=0,
    )
    preview.state = "consumed"
    session.add(grant)
    await session.flush()

    await inquiry_service.add_turn(
        session,
        inquiry_id=matter.id,
        owner_user_id=owner_user_id,
        role="event",
        kind="direct_chat_granted",
        data={
            "grant_id": grant.id,
            "recipient_agent_id": grant.recipient_agent_id,
            "thread_id": thread.id,
            "workflow_version": grant.workflow_version,
            "grant_hash": grant.grant_hash,
            "recipient_display_name": (
                recipient.display_name if (recipient := await session.get(
                    AgentIdentity, grant.recipient_agent_id)) else None),
        },
        commit=False,
    )
    await session.commit()
    return grant


async def get_direct_chat_grant(
    session: AsyncSession, *, grant_id: str, owner_user_id: str,
) -> DirectChatGrant:
    grant = await session.get(DirectChatGrant, grant_id, populate_existing=True)
    if grant is None or grant.owner_user_id != owner_user_id:
        raise DirectChatOwnershipError("direct chat grant not accessible")
    return grant


async def entry_grant_state(
    session: AsyncSession,
    grant_id: str,
    *,
    now: datetime | None = None,
) -> EntryGrantState:
    """Authoritative live state of a DirectChatGrant checked against DB time (R26.4)."""
    grant = await session.get(DirectChatGrant, grant_id, populate_existing=True)
    if grant is None:
        return EntryGrantState(grant_id=grant_id, status="missing", reason="grant_not_found")
    now = now or await task_service.database_time(session)
    if grant.state == "revoked" or grant.revoked_at is not None:
        return EntryGrantState(
            grant_id=grant.id, status="revoked", revision=grant.revision,
            expires_at=grant.expires_at, reason="grant_revoked",
        )
    if grant.state == "expired" or grant.expires_at <= now:
        return EntryGrantState(
            grant_id=grant.id, status="expired", revision=grant.revision,
            expires_at=grant.expires_at, reason="grant_expired",
        )
    return EntryGrantState(
        grant_id=grant.id, status="active", revision=grant.revision,
        expires_at=grant.expires_at,
    )


async def authorize_protected_step(
    session: AsyncSession,
    *,
    grant_id: str,
    owner_user_id: str,
    attempted_action: str,
    requested_fields: tuple[str, ...] | list[str] = (),
    requested_fact_keys: tuple[str, ...] | list[str] = (),
    requested_file_ids: tuple[str, ...] | list[str] = (),
    requested_excerpt_ids: tuple[str, ...] | list[str] = (),
    requested_purpose: str | None = None,
    requested_recipient_agent_id: str | None = None,
    workflow_version: str | None = None,
    requires_gate: bool = True,
) -> DirectChatGrant:
    """Revalidate grant state, strict non-widening scope, and Gate before a protected step.

    Called before every protected read, model call, review, reply, or dispatch
    (Requirement 26.3, 26.4, Property 12). Never treats a DirectChatGrant as
    substantive consent.
    """
    grant = await get_direct_chat_grant(session, grant_id=grant_id, owner_user_id=owner_user_id)
    now = await task_service.database_time(session)
    state = await entry_grant_state(session, grant.id, now=now)
    if state.status != "active":
        raise DirectChatAuthorityError(
            f"direct chat grant is {state.status} for {attempted_action}; fresh confirmation needed"
        )

    # Strict non-widening checks (Property 12).
    if workflow_version is not None and workflow_version.strip() != grant.workflow_version:
        raise DirectChatAuthorityError(
            "workflow version differs from the confirmed grant; fresh confirmation required"
        )
    if requested_purpose is not None and requested_purpose.strip() != grant.purpose.strip():
        raise DirectChatAuthorityError("purpose exceeds the confirmed direct-chat grant")
    if (requested_recipient_agent_id is not None
            and requested_recipient_agent_id != grant.recipient_agent_id):
        raise DirectChatAuthorityError("recipient differs from the confirmed direct-chat grant")

    allowed_fields = set(json.loads(grant.permitted_fields))
    allowed_facts = set(json.loads(grant.permitted_fact_keys))
    allowed_files = set(json.loads(grant.selected_file_ids))
    allowed_excerpts = set(json.loads(grant.selected_excerpt_ids))

    if not set(_normalise_list(requested_fields)) <= allowed_fields:
        raise DirectChatAuthorityError("requested fields exceed the confirmed direct-chat grant")
    if not set(_normalise_list(requested_fact_keys)) <= allowed_facts:
        raise DirectChatAuthorityError("requested fact keys exceed the confirmed direct-chat grant")
    if not set(_normalise_list(requested_file_ids)) <= allowed_files:
        raise DirectChatAuthorityError("requested files exceed the confirmed direct-chat grant")
    if not set(_normalise_list(requested_excerpt_ids)) <= allowed_excerpts:
        raise DirectChatAuthorityError("requested excerpts exceed the confirmed direct-chat grant")

    # Separate Gate check: a DirectChatGrant NEVER substitutes for Screening Clearance.
    if requires_gate:
        gate_open = await screening._screening_ok(
            session, grant.matter_id, grant.recipient_agent_id, now,
        )
        if not gate_open:
            raise DirectChatAuthorityError(
                "conflict screening gate is closed; direct-chat grant is not substantive consent"
            )
    return grant


async def send_direct_message(
    session: AsyncSession,
    *,
    grant_id: str,
    owner_user_id: str,
    client_message_id: str,
    message_type: str = "service_query",
    text_body: str = "",
    disclosed_fact_keys: list[str] | tuple[str, ...] = (),
    selected_file_ids: list[str] | tuple[str, ...] = (),
    selected_excerpt_ids: list[str] | tuple[str, ...] = (),
    workflow_version: str | None = None,
) -> DirectMessageOutcome:
    """Send a typed message inside a bound direct-chat workflow (R26.3-R26.8).

    - No fresh entry confirmation is asked inside the unchanged workflow.
    - Non-widening and leak checks run on every message.
    - While the screening Gate is closed, confidential text/facts/files stay in
      owner-private ``DirectChatHeldMessage`` quarantine with zero Recipient
      storage or job.
    - When the Gate is open (or non-confidential public query), atomically
      reserves budget and writes Recipient ``AgentMessage``, receipt,
      ``ProcessingJob`` and ``request_sent`` event.
    """
    if message_type not in PERSONAL_REQUEST_TYPES:
        raise DirectChatAuthorityError(f"unsupported direct-chat message type: {message_type}")

    grant = await get_direct_chat_grant(session, grant_id=grant_id, owner_user_id=owner_user_id)
    matter = await inquiry_service._load_owned(
        session, grant.matter_id, owner_user_id, lock=True,
    )
    grant = (await session.execute(
        select(DirectChatGrant)
        .where(DirectChatGrant.id == grant_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one()

    req_fact_keys = _normalise_list(disclosed_fact_keys)
    req_file_ids = _normalise_list(selected_file_ids)
    req_excerpt_ids = _normalise_list(selected_excerpt_ids)
    req_fields: list[str] = []
    if text_body.strip():
        req_fields.append("free_text")
    if req_fact_keys:
        req_fields.append("facts")
    if req_file_ids:
        req_fields.append("files")
    if req_excerpt_ids:
        req_fields.append("excerpts")

    # Revalidate grant state and strict non-widening (Gate checked right below for hold vs accept).
    await authorize_protected_step(
        session,
        grant_id=grant.id,
        owner_user_id=owner_user_id,
        attempted_action="direct_chat_send",
        requested_fields=req_fields,
        requested_fact_keys=req_fact_keys,
        requested_file_ids=req_file_ids,
        requested_excerpt_ids=req_excerpt_ids,
        workflow_version=workflow_version,
        requires_gate=False,
    )

    # Leak check: free text must not disclose confirmed facts outside permitted_fact_keys.
    confirmed = await _confirmed_facts_map(session, matter.id)
    allowed_facts = set(json.loads(grant.permitted_fact_keys))
    haystack = text_body.lower()
    for key, val in confirmed.items():
        if key not in allowed_facts and len(val.strip()) >= _MIN_LEAK_LEN:
            if val.strip().lower() in haystack:
                raise DirectChatAuthorityError(
                    f"message text discloses unpermitted matter fact '{key}'"
                )

    shared_facts = {k: confirmed[k] for k in req_fact_keys if k in confirmed}
    payload_dict: dict[str, Any] = {
        "question": text_body.strip(),
        "facts": shared_facts,
        "file_ids": req_file_ids,
        "excerpt_ids": req_excerpt_ids,
        "grant_id": grant.id,
        "workflow_version": grant.workflow_version,
    }
    payload_json = json.dumps(payload_dict, sort_keys=True)
    # The same hash every peer request carries (inbox, message budget and the
    # professional agent recompute it from the stored message to detect changes).
    p_hash = hashlib.sha256(
        f"{message_type}\n{grant.purpose}\n{payload_json}".encode(),
    ).hexdigest()

    # Idempotency check across both accepted messages and held messages.
    existing_msg = (await session.execute(
        select(AgentMessage).where(
            AgentMessage.thread_id == grant.thread_id,
            AgentMessage.client_message_id == client_message_id,
        )
    )).scalar_one_or_none()
    if existing_msg is not None:
        if existing_msg.payload_hash != p_hash:
            await session.rollback()
            raise DirectChatConflictError("client_message_id reused with a different payload")
        from app.models.durable import ProcessingJob

        job = (await session.execute(
            select(ProcessingJob).where(ProcessingJob.message_id == existing_msg.id)
        )).scalar_one_or_none()
        await session.commit()
        return DirectMessageOutcome(
            state="accepted",
            grant_id=grant.id,
            thread_id=grant.thread_id,
            client_message_id=client_message_id,
            message_id=existing_msg.id,
            job_id=job.id if job else None,
            duplicate=True,
        )

    existing_held = (await session.execute(
        select(DirectChatHeldMessage).where(
            DirectChatHeldMessage.thread_id == grant.thread_id,
            DirectChatHeldMessage.client_message_id == client_message_id,
        )
    )).scalar_one_or_none()
    if existing_held is not None and existing_held.payload_hash != p_hash:
        await session.rollback()
        raise DirectChatConflictError("client_message_id reused with a different payload")
    if existing_held is not None and existing_held.state == "cancelled":
        await session.rollback()
        raise DirectChatAuthorityError("this held message was cancelled")

    # Determine whether this message carries protected/confidential content needing the Gate.
    is_protected = (
        bool(shared_facts)
        or bool(req_file_ids)
        or bool(req_excerpt_ids)
        or disclosures.protected(
            message_type,
            grant.purpose,
            json.dumps({"question": text_body.strip(), "facts": shared_facts}),
        )
    )
    if not is_protected:
        gate_open = True
    else:
        decision = await screening.evaluate_gate(
            session,
            screening.AttemptedAccess(
                matter_id=grant.matter_id,
                recipient_agent_id=grant.recipient_agent_id,
                purpose=grant.purpose,
                fact_keys=frozenset(shared_facts.keys()),
                file_ids=frozenset(req_file_ids),
                excerpt_ids=frozenset(req_excerpt_ids),
            ),
        )
        gate_open = decision.allowed

    if not gate_open and existing_held is not None:
        # Sending a held message again re-checks the Gate; it stays held while closed.
        await session.commit()
        return DirectMessageOutcome(
            state="held",
            grant_id=grant.id,
            thread_id=grant.thread_id,
            client_message_id=client_message_id,
            held_message_id=existing_held.id,
            duplicate=True,
        )
    if not gate_open:
        # Confidential direct-entry content stays under the client principal until Gate opens.
        held = DirectChatHeldMessage(
            grant_id=grant.id,
            owner_user_id=owner_user_id,
            matter_id=grant.matter_id,
            thread_id=grant.thread_id,
            recipient_agent_id=grant.recipient_agent_id,
            client_message_id=client_message_id,
            message_type=message_type,
            payload_json=payload_json,
            payload_hash=p_hash,
            state="held",
        )
        session.add(held)
        await session.commit()
        return DirectMessageOutcome(
            state="held",
            grant_id=grant.id,
            thread_id=grant.thread_id,
            client_message_id=client_message_id,
            held_message_id=held.id,
        )

    # Gate is open: the owner's daily message budget admits it like any other
    # sent message (an unadmitted message would withhold the owner's allowance).
    from app.services import message_budget

    budget = await message_budget.begin(session, grant.initiator_agent_id, grant.task_id)
    # Reserve the chat's own message count atomically, then stage message + receipt + job.
    reserved = (await session.execute(
        text(
            "UPDATE direct_chat_grants SET messages_used = messages_used + 1 "
            "WHERE id = :id AND state = 'active' AND revoked_at IS NULL "
            "  AND expires_at > clock_timestamp() AND messages_used < max_messages "
            "RETURNING messages_used"
        ),
        {"id": grant.id},
    )).first()
    if reserved is None:
        await session.rollback()
        raise DirectChatAuthorityError("direct-chat message budget exhausted or grant inactive")

    if existing_held is not None:
        # The Gate has opened since this message was held: it is sent now, once.
        existing_held.state = "released"

    allocation = await message_budget.allocate(session, budget)
    msg = AgentMessage(
        thread_id=grant.thread_id,
        client_message_id=client_message_id,
        sender_agent_id=grant.initiator_agent_id,
        recipient_agent_id=grant.recipient_agent_id,
        task_id=grant.task_id,
        message_type=message_type,
        purpose=grant.purpose,
        payload=payload_json,
        payload_hash=p_hash,
        created_at=allocation.checked_at,
    )
    session.add(msg)
    await session.flush()

    session.add(AgentInboxReceipt(
        message_id=msg.id,
        recipient_agent_id=grant.recipient_agent_id,
        status="received",
    ))
    await session.flush()
    await message_budget.record(session, msg, allocation)
    category = (matter.topic or "").strip() or None
    job = await processor.enqueue_for_message(
        session, msg, jurisdiction=matter.jurisdiction, category=category,
    )
    await inquiry_service.add_turn(
        session,
        inquiry_id=matter.id,
        owner_user_id=owner_user_id,
        role="event",
        kind="request_sent",
        data={
            "message_id": msg.id,
            "recipient_agent_id": grant.recipient_agent_id,
            "job_id": job.id if job else None,
            "grant_id": grant.id,
        },
        commit=False,
    )
    await session.commit()
    return DirectMessageOutcome(
        state="accepted",
        grant_id=grant.id,
        thread_id=grant.thread_id,
        client_message_id=client_message_id,
        message_id=msg.id,
        job_id=job.id if job else None,
    )


async def require_authority(session: AsyncSession, task: DurableTask) -> DirectChatGrant | None:
    """None when the task is not a direct chat's; otherwise its grant, still current.

    A direct chat's task has no disclosure mandate: what each message may carry
    was checked by the Gate when it was sent. Here the chat itself must still be
    open, unexpired and within the limits the person confirmed.
    """
    grant = (await session.execute(select(DirectChatGrant).where(
        DirectChatGrant.task_id == task.id,
    ).execution_options(populate_existing=True))).scalar_one_or_none()
    if grant is None:
        return None
    now = await task_service.database_time(session)
    if (grant.state != "active" or grant.revoked_at is not None or grant.expires_at <= now
            or task.owner_user_id != grant.owner_user_id or task.matter_id != grant.matter_id
            or task.mandate_id is not None or task.parent_task_id is not None
            or task.max_hop_depth != 0 or task.max_messages > grant.max_messages):
        raise task_service.TaskPermissionError("direct chat is no longer open")
    return grant


async def held_messages(
    session: AsyncSession, *, grant_id: str, owner_user_id: str,
) -> list[DirectChatHeldMessage]:
    """The owner's messages in this chat that are still held, oldest first."""
    return list((await session.execute(
        select(DirectChatHeldMessage).where(
            DirectChatHeldMessage.grant_id == grant_id,
            DirectChatHeldMessage.owner_user_id == owner_user_id,
            DirectChatHeldMessage.state == "held",
        ).order_by(DirectChatHeldMessage.created_at)
    )).scalars())


async def revoke_direct_chat(
    session: AsyncSession,
    *,
    grant_id: str,
    owner_user_id: str,
) -> DirectChatGrant:
    """Revoke a DirectChatGrant and stop pending protected work without touching Screening."""
    grant = await get_direct_chat_grant(session, grant_id=grant_id, owner_user_id=owner_user_id)
    await inquiry_service._load_owned(session, grant.matter_id, owner_user_id, lock=True)
    grant = (await session.execute(
        select(DirectChatGrant)
        .where(DirectChatGrant.id == grant_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one()
    if grant.state == "revoked":
        await session.commit()
        return grant

    now = await task_service.database_time(session)
    grant.state = "revoked"
    grant.revoked_at = now
    grant.revision += 1

    # Cancel all held messages belonging to this grant.
    held_rows = (await session.execute(
        select(DirectChatHeldMessage)
        .where(
            DirectChatHeldMessage.grant_id == grant.id,
            DirectChatHeldMessage.state == "held",
        )
        .with_for_update()
    )).scalars().all()
    for row in held_rows:
        row.state = "cancelled"

    # Stop pending durable task/jobs/reviews/outbox for this grant.
    if grant.task_id is not None:
        await task_service.cancel(
            session, task_id=grant.task_id, owner_user_id=owner_user_id, commit=False,
        )

    await inquiry_service.add_turn(
        session,
        inquiry_id=grant.matter_id,
        owner_user_id=owner_user_id,
        role="event",
        kind="direct_chat_revoked",
        data={"grant_id": grant.id, "recipient_agent_id": grant.recipient_agent_id},
        commit=False,
    )
    await session.commit()
    return grant
